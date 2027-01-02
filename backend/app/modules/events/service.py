"""Provide service application functionality."""

from datetime import datetime, timezone
import logging
from typing import Any

from firebase_admin import firestore
from pydantic import ValidationError

from app.database.firestore import get_firestore_client
from app.modules.events.enums import EventStatus
from app.modules.events.schemas import EventCreate, EventResponse, EventUpdate
from app.modules.notifications.schemas import (
    NotificationCreate,
    NotificationType,
)
from app.modules.notifications.service import create_notification_safely


EVENTS_COLLECTION = "events"
EVENT_AUDIT_COLLECTION = "event_audit_logs"

MAX_EVENT_LIMIT = 100
DEFAULT_EVENT_LIMIT = 50
EVENT_NOTIFICATION_PAGE_SIZE = 100
MANAGER_ROLES = {"ADMIN", "FACULTY", "STAFF"}
USER_ROLES = {"ADMIN", "FACULTY", "STAFF", "STUDENT"}
logger = logging.getLogger(__name__)


class EventError(Exception):
    """Base exception for event operations."""


class EventNotFoundError(EventError):
    """Represent EventNotFoundError data and behavior."""



class EventCampusMismatchError(EventError):
    """Represent EventCampusMismatchError data and behavior."""



class EventPermissionError(EventError):
    """Represent EventPermissionError data and behavior."""



class EventStateError(EventError):
    """Represent EventStateError data and behavior."""



class EventCampusRequiredError(EventError):
    """Represent EventCampusRequiredError data and behavior."""



class DuplicateRegistrationError(EventError):
    """Represent DuplicateRegistrationError data and behavior."""



class EventCapacityReachedError(EventError):
    """Represent EventCapacityReachedError data and behavior."""



class RegistrationClosedError(EventError):
    """Represent RegistrationClosedError data and behavior."""



class InvalidEventStateError(EventStateError):
    """Represent InvalidEventStateError data and behavior."""



class RegistrationNotFoundError(EventError):
    """Represent RegistrationNotFoundError data and behavior."""



def _enum_value(value: Any) -> Any:
    """Perform the enum value operation."""
    return value.value if hasattr(value, "value") else value


def _registration_context(
    campus_user: dict[str, Any],
) -> tuple[str, str, str]:
    """Perform the registration context operation."""
    campus_id, uid, role = _campus_context(campus_user)
    if campus_user["profile"].get("status") != "ACTIVE":
        raise EventPermissionError("Only active campus users can register for events.")
    return campus_id, uid, role


def _campus_context(
    campus_user: dict[str, Any],
    *,
    require_manager: bool = False,
) -> tuple[str, str, str]:
    """Perform the campus context operation."""
    profile = campus_user["profile"]
    campus_id = profile.get("campusId")
    uid = campus_user["firebase_user"]["uid"]
    role = profile.get("role")

    if not campus_id:
        raise EventCampusRequiredError("Campus is not assigned to this profile.")

    if role not in USER_ROLES or (require_manager and role not in MANAGER_ROLES):
        raise EventPermissionError(
            "You do not have permission to access this event operation."
        )

    return campus_id, uid, role


def _can_manage(data: dict[str, Any], uid: str, role: str) -> bool:
    """Perform the can manage operation."""
    return role == "ADMIN" or data.get("createdBy") == uid


def _response_datetime(value: Any) -> Any:
    """Perform the response datetime operation."""
    if isinstance(value, datetime) and (
        value.tzinfo is None or value.utcoffset() is None
    ):
        return value.replace(tzinfo=timezone.utc)
    return value


def _aware_utc(value: Any, field_name: str) -> datetime:
    """Perform the aware utc operation."""
    if not isinstance(value, datetime):
        raise InvalidEventStateError(f"Event {field_name} must be a valid datetime.")
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _ensure_registration_open(
    event_data: dict[str, Any],
    *,
    now: datetime,
    require_published: bool = True,
) -> None:
    """Ensure registration open."""
    if event_data.get("status") != EventStatus.PUBLISHED.value:
        error = InvalidEventStateError if require_published else RegistrationClosedError
        raise error("Event is not open for registration.")

    starts_at = _aware_utc(event_data.get("startsAt"), "start time")
    if starts_at <= now:
        raise RegistrationClosedError(
            "Registration is closed because the event has started."
        )

    deadline = event_data.get("registrationDeadline")
    if (
        deadline is not None
        and _aware_utc(
            deadline,
            "registration deadline",
        )
        <= now
    ):
        raise RegistrationClosedError("The event registration deadline has passed.")


def _event_registered_count(event_data: dict[str, Any]) -> int:
    """Perform the event registered count operation."""
    count = event_data.get("registeredCount", 0)
    if (
        not isinstance(count, int)
        or isinstance(count, bool)
        or count < 0
    ):
        raise InvalidEventStateError("Event registration count is invalid.")
    return count


def _registration_collection(event_ref: Any) -> Any:
    """Perform the registration collection operation."""
    return event_ref.collection("registrations")


def _send_event_notification(
    *,
    user_id: str,
    event_id: str,
    event_key: str,
    title: str,
    body: str,
    action: str,
) -> None:
    """Perform the send event notification operation."""
    try:
        create_notification_safely(
            NotificationCreate(
                user_id=user_id,
                type=NotificationType.SYSTEM,
                title=title,
                body=body,
                event_key=event_key,
                data={
                    "event_id": event_id,
                    "action": action,
                },
            )
        )
    except Exception as exc:  # pylint: disable=broad-exception-caught
        # Notification failures must not roll back registration or cancellation.
        logger.exception(
            "Event notification delivery failed (%s).",
            type(exc).__name__,
        )


def _notify_event_registrants(
    event_id: str,
    event_data: dict[str, Any],
    registrations: Any,
) -> None:
    """Notify attendees after cancellation using bounded Firestore pages."""
    try:
        cursor = None
        title = str(event_data.get("title") or "Campus event")
        while True:
            query = registrations.order_by(
                "__name__",
                direction=firestore.Query.ASCENDING,
            ).limit(EVENT_NOTIFICATION_PAGE_SIZE)
            if cursor is not None:
                query = query.start_after(cursor)

            page = list(query.stream())
            if not page:
                return

            for registration in page:
                uid = registration.id
                _send_event_notification(
                    user_id=uid,
                    event_id=event_id,
                    event_key=f"event-cancelled:{event_id}:{uid}",
                    title="Event cancelled",
                    body=f"{title} has been cancelled.",
                    action="EVENT_CANCELLED",
                )

            if len(page) < EVENT_NOTIFICATION_PAGE_SIZE:
                return
            cursor = page[-1]
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.exception(
            "Could not enumerate event registrants after cancellation (%s).",
            type(exc).__name__,
        )


def serialize_event_registration(
    uid: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    """Perform the serialize event registration operation."""
    return {
        "user_id": uid,
        "registered_at": _response_datetime(data.get("registeredAt")),
    }


def serialize_event(event_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Perform the serialize event operation."""
    response = {
        "id": event_id,
        "campus_id": data.get("campusId"),
        "title": data.get("title"),
        "description": data.get("description"),
        "category": data.get("category"),
        "location": data.get("location"),
        "starts_at": _response_datetime(data.get("startsAt")),
        "ends_at": _response_datetime(data.get("endsAt")),
        "registration_deadline": _response_datetime(data.get("registrationDeadline")),
        "capacity": data.get("capacity"),
        "target_roles": data.get("targetRoles"),
        "status": data.get("status"),
        "created_by": data.get("createdBy"),
        "registered_count": data.get("registeredCount"),
        "created_at": _response_datetime(data.get("createdAt")),
        "updated_at": _response_datetime(data.get("updatedAt")),
    }
    return EventResponse.model_validate(response).model_dump()


def _event_document(event: EventCreate, campus_id: str, uid: str) -> dict[str, Any]:
    """Perform the event document operation."""
    values = event.model_dump()
    return {
        "campusId": campus_id,
        "title": values["title"],
        "description": values["description"],
        "category": _enum_value(values["category"]),
        "location": values["location"],
        "startsAt": values["starts_at"],
        "endsAt": values["ends_at"],
        "registrationDeadline": values["registration_deadline"],
        "capacity": values["capacity"],
        "targetRoles": [_enum_value(role) for role in values["target_roles"]],
        "status": EventStatus.DRAFT.value,
        "createdBy": uid,
        "registeredCount": 0,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    }


def create_event(
    campus_user: dict[str, Any],
    event_data: EventCreate | dict[str, Any],
) -> dict[str, Any]:
    """Create event."""
    campus_id, uid, _ = _campus_context(
        campus_user,
        require_manager=True,
    )
    event = (
        event_data
        if isinstance(event_data, EventCreate)
        else EventCreate.model_validate(event_data)
    )

    db = get_firestore_client()
    event_ref = db.collection(EVENTS_COLLECTION).document()
    audit_ref = db.collection(EVENT_AUDIT_COLLECTION).document()
    document_data = _event_document(event, campus_id, uid)

    transaction = db.transaction()

    @firestore.transactional
    def create_transaction(tx):
        """Create transaction."""
        tx.set(event_ref, document_data)
        tx.set(
            audit_ref,
            {
                "eventId": event_ref.id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": "EVENT_CREATED",
                "details": {"status": EventStatus.DRAFT.value},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    create_transaction(transaction)

    snapshot = event_ref.get()
    if not snapshot.exists:
        raise RuntimeError("Event creation could not be verified.")
    return serialize_event(snapshot.id, snapshot.to_dict())


def get_event(
    event_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Return event."""
    campus_id, _, _ = _campus_context(campus_user)
    snapshot = (
        get_firestore_client().collection(EVENTS_COLLECTION).document(event_id).get()
    )

    if not snapshot.exists:
        raise EventNotFoundError("Event does not exist.")

    data = snapshot.to_dict()
    if data.get("campusId") != campus_id:
        raise EventCampusMismatchError("Event belongs to another campus.")
    return serialize_event(snapshot.id, data)


def list_events(
    campus_user: dict[str, Any],
    limit: int = DEFAULT_EVENT_LIMIT,
    start_after: Any | None = None,
) -> list[dict[str, Any]]:
    """List events."""
    campus_id, _, role = _campus_context(campus_user)
    if not 1 <= limit <= MAX_EVENT_LIMIT:
        raise ValueError(f"Limit must be between 1 and {MAX_EVENT_LIMIT}.")

    db = get_firestore_client()
    now = datetime.now(timezone.utc)
    query = (
        db.collection(EVENTS_COLLECTION)
        .where("campusId", "==", campus_id)
        .where("status", "==", EventStatus.PUBLISHED.value)
        .where("endsAt", ">", now)
    )
    if role != "ADMIN":
        query = query.where(
            "targetRoles",
            "array_contains",
            role,
        )

    query = (
        query.order_by(
            "endsAt",
            direction=firestore.Query.ASCENDING,
        )
        .order_by(
            "__name__",
            direction=firestore.Query.ASCENDING,
        )
        .limit(limit)
    )
    if start_after is not None:
        cursor = start_after
        if isinstance(start_after, str):
            cursor = db.collection(EVENTS_COLLECTION).document(start_after).get()
            if not cursor.exists:
                raise EventNotFoundError("Event does not exist.")
            cursor_data = cursor.to_dict()
            if (
                cursor_data.get("campusId") != campus_id
                or cursor_data.get("status") != EventStatus.PUBLISHED.value
                or not isinstance(cursor_data.get("endsAt"), datetime)
                or (role != "ADMIN" and role not in cursor_data.get("targetRoles", []))
            ):
                raise EventNotFoundError("Event does not exist.")
            cursor_end = _response_datetime(cursor_data["endsAt"])
            if cursor_end <= now:
                raise EventNotFoundError("Event does not exist.")
        query = query.start_after(cursor)

    return [
        serialize_event(snapshot.id, snapshot.to_dict()) for snapshot in query.stream()
    ]


def update_event(
    event_id: str,
    campus_user: dict[str, Any],
    update_data: EventUpdate | dict[str, Any],
) -> dict[str, Any]:
    """Update event."""
    campus_id, uid, role = _campus_context(
        campus_user,
        require_manager=True,
    )
    update = (
        update_data
        if isinstance(update_data, EventUpdate)
        else EventUpdate.model_validate(update_data)
    )
    changed_fields = update.model_dump(exclude_unset=True)

    db = get_firestore_client()
    event_ref = db.collection(EVENTS_COLLECTION).document(event_id)
    audit_ref = db.collection(EVENT_AUDIT_COLLECTION).document()
    transaction = db.transaction()
    field_map = {
        "title": "title",
        "description": "description",
        "category": "category",
        "location": "location",
        "starts_at": "startsAt",
        "ends_at": "endsAt",
        "registration_deadline": "registrationDeadline",
        "capacity": "capacity",
        "target_roles": "targetRoles",
    }

    @firestore.transactional
    def update_transaction(tx):
        """Update transaction."""
        snapshot = event_ref.get(transaction=tx)
        if not snapshot.exists:
            raise EventNotFoundError("Event does not exist.")

        current = snapshot.to_dict()
        if current.get("campusId") != campus_id:
            raise EventCampusMismatchError("Event belongs to another campus.")
        if not _can_manage(current, uid, role):
            raise EventPermissionError("You cannot update another user's event.")
        if current.get("status") != EventStatus.DRAFT.value:
            raise EventStateError("Only draft events can be edited.")

        merged = {
            "title": current.get("title"),
            "description": current.get("description"),
            "category": current.get("category"),
            "location": current.get("location"),
            "starts_at": current.get("startsAt"),
            "ends_at": current.get("endsAt"),
            "registration_deadline": current.get("registrationDeadline"),
            "capacity": current.get("capacity"),
            "target_roles": current.get("targetRoles"),
        }
        merged.update(changed_fields)
        try:
            validated = EventCreate.model_validate(merged)
        except ValidationError as exc:
            raise EventStateError(
                f"The complete updated event is invalid: {exc}"
            ) from exc

        validated_values = validated.model_dump()
        document_update = {
            field_map[key]: _enum_value(validated_values[key])
            if key == "category"
            else (
                [_enum_value(item) for item in validated_values[key]]
                if key == "target_roles"
                else validated_values[key]
            )
            for key in changed_fields
        }
        document_update["updatedAt"] = firestore.SERVER_TIMESTAMP

        tx.update(event_ref, document_update)
        tx.set(
            audit_ref,
            {
                "eventId": event_id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": "EVENT_UPDATED",
                "details": {"fields": sorted(changed_fields)},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    update_transaction(transaction)
    updated = event_ref.get()
    if not updated.exists:
        raise RuntimeError("Event update could not be verified.")
    return serialize_event(updated.id, updated.to_dict())


def transition_event_status(
    event_id: str,
    campus_user: dict[str, Any],
    new_status: EventStatus | str,
) -> dict[str, Any]:
    """Perform the transition event status operation."""
    campus_id, uid, role = _campus_context(
        campus_user,
        require_manager=True,
    )
    target_status = _enum_value(new_status)
    if target_status not in {status.value for status in EventStatus}:
        raise EventStateError("The requested event status is invalid.")

    db = get_firestore_client()
    event_ref = db.collection(EVENTS_COLLECTION).document(event_id)
    audit_ref = db.collection(EVENT_AUDIT_COLLECTION).document()
    transaction = db.transaction()
    event_data_for_notification: dict[str, Any] = {}

    @firestore.transactional
    def status_transaction(tx):
        """Perform the status transaction operation."""
        snapshot = event_ref.get(transaction=tx)
        if not snapshot.exists:
            raise EventNotFoundError("Event does not exist.")

        current = snapshot.to_dict()
        if current.get("campusId") != campus_id:
            raise EventCampusMismatchError("Event belongs to another campus.")
        if not _can_manage(current, uid, role):
            raise EventPermissionError("You cannot manage another user's event.")

        if target_status == EventStatus.CANCELLED.value:
            event_data_for_notification.clear()
            event_data_for_notification.update(current)

        previous_status = current.get("status")
        allowed_transitions = {
            EventStatus.DRAFT.value: {
                EventStatus.PUBLISHED.value,
                EventStatus.CANCELLED.value,
            },
            EventStatus.PUBLISHED.value: {
                EventStatus.CANCELLED.value,
                EventStatus.COMPLETED.value,
            },
        }
        if target_status not in allowed_transitions.get(previous_status, set()):
            raise EventStateError(
                f"Cannot transition an event from {previous_status} to {target_status}."
            )

        if target_status == EventStatus.COMPLETED.value:
            ends_at = current.get("endsAt")
            if (
                not isinstance(ends_at, datetime)
                or ends_at.tzinfo is None
                or ends_at.utcoffset() is None
            ):
                raise EventStateError(
                    "Event end time must be timezone-aware to complete it."
                )
            if ends_at > datetime.now(timezone.utc):
                raise EventStateError(
                    "An event cannot be completed before it has ended."
                )

        tx.update(
            event_ref,
            {
                "status": target_status,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        tx.set(
            audit_ref,
            {
                "eventId": event_id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": f"EVENT_{target_status}",
                "details": {
                    "previousStatus": previous_status,
                    "newStatus": target_status,
                },
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    status_transaction(transaction)
    if target_status == EventStatus.CANCELLED.value:
        _notify_event_registrants(
            event_id,
            event_data_for_notification,
            _registration_collection(event_ref),
        )
    updated = event_ref.get()
    if not updated.exists:
        raise RuntimeError("Event status change could not be verified.")
    updated_data = updated.to_dict()
    return serialize_event(updated.id, updated_data)


def publish_event(
    event_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Perform the publish event operation."""
    return transition_event_status(
        event_id,
        campus_user,
        EventStatus.PUBLISHED,
    )


def cancel_event(
    event_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Perform the cancel event operation."""
    return transition_event_status(
        event_id,
        campus_user,
        EventStatus.CANCELLED,
    )


def complete_event(
    event_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Perform the complete event operation."""
    return transition_event_status(
        event_id,
        campus_user,
        EventStatus.COMPLETED,
    )


def register_for_event(
    event_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Atomically register the authenticated campus user for an event."""
    campus_id, uid, role = _registration_context(campus_user)
    db = get_firestore_client()
    event_ref = db.collection(EVENTS_COLLECTION).document(event_id)
    registration_ref = _registration_collection(event_ref).document(uid)
    audit_ref = db.collection(EVENT_AUDIT_COLLECTION).document()
    transaction = db.transaction()
    event_data_for_notification: dict[str, Any] = {}

    @firestore.transactional
    def register_transaction(tx):
        """Perform the register transaction operation."""
        event_snapshot = event_ref.get(transaction=tx)
        if not event_snapshot.exists:
            raise EventNotFoundError("Event does not exist.")
        event_data = event_snapshot.to_dict()

        if event_data.get("campusId") != campus_id:
            raise EventCampusMismatchError("Event belongs to another campus.")
        event_data_for_notification.update(event_data)

        registration_snapshot = registration_ref.get(transaction=tx)
        if registration_snapshot.exists:
            raise DuplicateRegistrationError(
                "You are already registered for this event."
            )

        _ensure_registration_open(
            event_data,
            now=datetime.now(timezone.utc),
        )

        if role not in event_data.get("targetRoles", []):
            raise EventPermissionError(
                "Your role is not included in this event's audience."
            )

        registered_count = _event_registered_count(event_data)
        capacity = event_data.get("capacity")
        if (
            capacity is not None
            and (
                not isinstance(capacity, int)
                or isinstance(capacity, bool)
                or capacity < 1
            )
        ):
            raise InvalidEventStateError("Event registration capacity is invalid.")
        if capacity is not None and registered_count >= capacity:
            raise EventCapacityReachedError(
                "Event registration capacity has been reached."
            )

        tx.set(
            registration_ref,
            {
                "campusId": campus_id,
                "registeredAt": firestore.SERVER_TIMESTAMP,
            },
        )
        tx.update(
            event_ref,
            {
                "registeredCount": registered_count + 1,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        tx.set(
            audit_ref,
            {
                "eventId": event_id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": "EVENT_REGISTERED",
                "details": {},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    register_transaction(transaction)
    event_data = event_data_for_notification
    event_creator_uid = event_data.get("createdBy")
    if event_creator_uid and event_creator_uid != uid:
        event_title = str(event_data.get("title") or "Campus event")
        _send_event_notification(
            user_id=event_creator_uid,
            event_id=event_id,
            event_key=f"event-registration:{event_id}:{uid}",
            title="New event registration",
            body=f"A user registered for {event_title}.",
            action="EVENT_REGISTERED",
        )
    registration_snapshot = registration_ref.get()
    if not registration_snapshot.exists:
        raise RuntimeError("Event registration could not be verified.")
    return {
        "event_id": event_id,
        "registered": True,
        **serialize_event_registration(
            uid,
            registration_snapshot.to_dict(),
        ),
    }


def cancel_event_registration(
    event_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Atomically cancel the authenticated user's event registration."""
    campus_id, uid, _ = _registration_context(campus_user)
    db = get_firestore_client()
    event_ref = db.collection(EVENTS_COLLECTION).document(event_id)
    registration_ref = _registration_collection(event_ref).document(uid)
    audit_ref = db.collection(EVENT_AUDIT_COLLECTION).document()
    transaction = db.transaction()
    event_data_for_notification: dict[str, Any] = {}

    @firestore.transactional
    def cancel_registration_transaction(tx):
        """Perform the cancel registration transaction operation."""
        event_snapshot = event_ref.get(transaction=tx)
        if not event_snapshot.exists:
            raise EventNotFoundError("Event does not exist.")
        event_data = event_snapshot.to_dict()

        if event_data.get("campusId") != campus_id:
            raise EventCampusMismatchError("Event belongs to another campus.")
        event_data_for_notification.update(event_data)

        registration_snapshot = registration_ref.get(transaction=tx)
        if not registration_snapshot.exists:
            raise RegistrationNotFoundError("You are not registered for this event.")

        _ensure_registration_open(
            event_data,
            now=datetime.now(timezone.utc),
            require_published=False,
        )

        registered_count = _event_registered_count(event_data)
        if registered_count == 0:
            raise InvalidEventStateError("Event registration count is inconsistent.")

        tx.delete(registration_ref)
        tx.update(
            event_ref,
            {
                "registeredCount": registered_count - 1,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        tx.set(
            audit_ref,
            {
                "eventId": event_id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": "EVENT_REGISTRATION_CANCELLED",
                "details": {},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    cancel_registration_transaction(transaction)
    event_data = event_data_for_notification
    event_creator_uid = event_data.get("createdBy")
    if event_creator_uid and event_creator_uid != uid:
        event_title = str(event_data.get("title") or "Campus event")
        _send_event_notification(
            user_id=event_creator_uid,
            event_id=event_id,
            event_key=f"event-registration-cancelled:{event_id}:{uid}",
            title="Event registration cancelled",
            body=f"A user cancelled their registration for {event_title}.",
            action="EVENT_REGISTRATION_CANCELLED",
        )
    return {
        "event_id": event_id,
        "user_id": uid,
        "registered": False,
    }


def reconcile_event_registration_count(
    event_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Set an event count to the number of active registration documents."""
    campus_id, uid, role = _campus_context(campus_user)
    if campus_user["profile"].get("status") != "ACTIVE":
        raise EventPermissionError(
            "Only active campus users can reconcile event registrations."
        )
    if role != "ADMIN":
        raise EventPermissionError(
            "Only administrators can reconcile event registrations."
        )

    db = get_firestore_client()
    event_ref = db.collection(EVENTS_COLLECTION).document(event_id)
    registrations_ref = _registration_collection(event_ref)
    audit_ref = db.collection(EVENT_AUDIT_COLLECTION).document()
    transaction = db.transaction()
    result: dict[str, Any] = {}

    @firestore.transactional
    def reconciliation_transaction(tx):
        """Perform the reconciliation transaction operation."""
        event_snapshot = event_ref.get(transaction=tx)
        if not event_snapshot.exists:
            raise EventNotFoundError("Event does not exist.")

        event_data = event_snapshot.to_dict() or {}
        if event_data.get("campusId") != campus_id:
            raise EventCampusMismatchError("Event belongs to another campus.")

        registration_snapshots = registrations_ref.stream(transaction=tx)
        actual_count = sum(
            1
            for registration in registration_snapshots
            if (
                getattr(registration, "exists", True)
                and (
                    (registration.to_dict() or {}).get("status")
                    not in {"CANCELLED", "CANCELED"}
                )
            )
        )

        raw_stored_count = event_data.get("registeredCount")
        stored_count = (
            raw_stored_count
            if (
                isinstance(raw_stored_count, int)
                and not isinstance(raw_stored_count, bool)
                and raw_stored_count >= 0
            )
            else None
        )
        changed = stored_count != actual_count

        if changed:
            tx.update(
                event_ref,
                {
                    "registeredCount": actual_count,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                },
            )

        tx.set(
            audit_ref,
            {
                "eventId": event_id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": "EVENT_REGISTRATION_COUNT_RECONCILED",
                "details": {
                    "storedCount": stored_count,
                    "actualCount": actual_count,
                    "changed": changed,
                },
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

        result.update(
            {
                "event_id": event_id,
                "campus_id": campus_id,
                "stored_count": stored_count,
                "actual_count": actual_count,
                "changed": changed,
            }
        )

    reconciliation_transaction(transaction)
    return result


def get_event_registration_status(
    event_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Return event registration status."""
    campus_id, uid, _ = _registration_context(campus_user)
    event_ref = get_firestore_client().collection(EVENTS_COLLECTION).document(event_id)
    event_snapshot = event_ref.get()
    if not event_snapshot.exists:
        raise EventNotFoundError("Event does not exist.")
    if event_snapshot.to_dict().get("campusId") != campus_id:
        raise EventCampusMismatchError("Event belongs to another campus.")

    registration_snapshot = _registration_collection(event_ref).document(uid).get()
    return {
        "event_id": event_id,
        "registered": registration_snapshot.exists,
    }


def list_event_attendees(
    event_id: str,
    campus_user: dict[str, Any],
    limit: int = DEFAULT_EVENT_LIMIT,
    start_after: Any | None = None,
) -> list[dict[str, Any]]:
    """List event attendees."""
    campus_id, uid, role = _campus_context(
        campus_user,
        require_manager=True,
    )
    if not 1 <= limit <= MAX_EVENT_LIMIT:
        raise ValueError(f"Limit must be between 1 and {MAX_EVENT_LIMIT}.")

    event_ref = get_firestore_client().collection(EVENTS_COLLECTION).document(event_id)
    event_snapshot = event_ref.get()
    if not event_snapshot.exists:
        raise EventNotFoundError("Event does not exist.")

    event_data = event_snapshot.to_dict()
    if event_data.get("campusId") != campus_id:
        raise EventCampusMismatchError("Event belongs to another campus.")
    if not _can_manage(event_data, uid, role):
        raise EventPermissionError(
            "Only the event creator or an administrator can view attendees."
        )

    query = (
        _registration_collection(event_ref)
        .order_by(
            "registeredAt",
            direction=firestore.Query.ASCENDING,
        )
        .order_by(
            "__name__",
            direction=firestore.Query.ASCENDING,
        )
        .limit(limit)
    )
    if start_after is not None:
        cursor = start_after
        if isinstance(start_after, str):
            cursor = _registration_collection(event_ref).document(start_after).get()
            if not cursor.exists:
                raise RegistrationNotFoundError("Attendee registration does not exist.")
        query = query.start_after(cursor)

    return [
        {
            "user_id": snapshot.id,
            "registered_at": _response_datetime(snapshot.to_dict().get("registeredAt")),
        }
        for snapshot in query.stream()
    ]
