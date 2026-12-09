import hashlib
from datetime import datetime, timezone
from typing import Any

from firebase_admin import firestore

from app.core.firestore_pagination import apply_document_id_cursor
from app.database.firestore import get_firestore_client
from app.modules.notifications.schemas import (
    NotificationCreate,
    NotificationType,
)
from app.modules.notifications.service import create_notification_safely
from app.modules.queues.service import (
    QUEUES_COLLECTION,
    QueueNotFoundError,
)


QUEUE_ENTRIES_COLLECTION = "queue_entries"
QUEUE_COUNTERS_COLLECTION = "queue_counters"
QUEUE_ACTIVE_ENTRIES_COLLECTION = "queue_active_entries"


def _notify_queue_entry_event(
    entry_id: str,
    entry_data: dict[str, Any],
    notification_type: NotificationType,
    title: str,
    body: str,
) -> None:
    """Create an in-app notification and attempt push delivery safely."""

    student_uid = entry_data.get("studentUid")

    if not student_uid:
        return

    queue_id = entry_data.get("queueId", "")
    token_number = entry_data.get("tokenNumber", 0)

    notification_data = NotificationCreate(
        user_id=student_uid,
        type=notification_type,
        title=title,
        body=body,
        event_key=f"queue-entry:{entry_id}:{notification_type.value.lower()}",
        data={
            "entry_id": entry_id,
            "queue_id": queue_id,
            "token_number": token_number,
        },
    )

    create_notification_safely(notification_data)


class QueueInactiveError(Exception):
    pass


class QueuePausedError(Exception):
    pass


class QueueCapacityReachedError(Exception):
    pass


class DuplicateActiveQueueEntryError(Exception):
    pass


def _active_entry_document_id(
    queue_id: str,
    student_uid: str,
) -> str:
    value = f"{queue_id}:{student_uid}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def serialize_queue_entry(
    entry_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    return {
        "id": entry_id,
        "queue_id": data["queueId"],
        "token_number": data["tokenNumber"],
        "status": data["status"],
        "estimated_wait_minutes": data["estimatedWaitMinutes"],
        "prediction_source": "fallback",
        "joined_at": data["joinedAt"],
        "started_at": data.get("startedAt"),
        "completed_at": data.get("completedAt"),
        "service_duration_seconds": data.get("serviceDurationSeconds"),
    }


def _calculate_service_duration_seconds(
    started_at: datetime | None,
    completed_at: datetime,
) -> int | None:
    """Calculate actual service duration, if a valid start time exists."""

    if not isinstance(started_at, datetime):
        return None

    # Firestore timestamps are normally timezone-aware.
    # Treat legacy naive timestamps as UTC for safe comparison.
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)

    if completed_at.tzinfo is None:
        completed_at = completed_at.replace(tzinfo=timezone.utc)

    duration = int((completed_at - started_at).total_seconds())

    # Protect against negative durations caused by clock inconsistencies.
    return max(0, duration)


def join_queue(
    queue_id: str,
    student_uid: str,
    student_campus_id: str,
) -> dict[str, Any]:
    """Atomically create a queue entry and allocate a token."""

    db = get_firestore_client()

    queue_ref = (
        db.collection(QUEUES_COLLECTION).document(queue_id)
    )

    counter_ref = (
        db.collection(QUEUE_COUNTERS_COLLECTION).document(queue_id)
    )

    active_id = _active_entry_document_id(
        queue_id,
        student_uid,
    )

    active_ref = (
        db.collection(QUEUE_ACTIVE_ENTRIES_COLLECTION)
        .document(active_id)
    )

    entry_ref = (
        db.collection(QUEUE_ENTRIES_COLLECTION).document()
    )

    transaction = db.transaction()

    @firestore.transactional
    def join_transaction(transaction):

        # All Firestore reads happen before writes.

        queue_snapshot = queue_ref.get(
            transaction=transaction
        )

        if not queue_snapshot.exists:
            raise QueueNotFoundError(
                "Queue does not exist."
            )

        queue_data = queue_snapshot.to_dict()

        if queue_data.get("campusId") != student_campus_id:
            raise ValueError(
                "Queue belongs to another campus."
            )

        if not queue_data.get("isActive", True):
            raise QueueInactiveError(
                "Queue is inactive."
            )

        if queue_data.get("isPaused", False):
            raise QueuePausedError(
                "Queue is paused."
            )

        active_snapshot = active_ref.get(
            transaction=transaction
        )

        if active_snapshot.exists:
            active_data = active_snapshot.to_dict()

            if active_data.get("status") in (
                "WAITING",
                "SERVING",
            ):
                raise DuplicateActiveQueueEntryError(
                    "Student already has an active entry in this queue."
                )

        counter_snapshot = counter_ref.get(
            transaction=transaction
        )

        counter_data = (
            counter_snapshot.to_dict()
            if counter_snapshot.exists
            else {}
        )

        last_token = counter_data.get(
            "lastTokenNumber", 0
        )

        active_count = counter_data.get(
            "activeCount", 0
        )

        max_capacity = queue_data.get("maxCapacity")

        if (
            max_capacity is not None
            and active_count >= max_capacity
        ):
            raise QueueCapacityReachedError(
                "Queue has reached its capacity."
            )

        # Calculate next token and estimated waiting time.

        token_number = last_token + 1

        service_minutes = queue_data.get(
            "estimatedServiceMinutes", 5
        )

        estimated_wait = active_count * service_minutes

        # Capture features available at the exact time of joining.
        joined_at_utc = datetime.now(timezone.utc)

        entry_data = {
            "queueId": queue_id,
            "campusId": student_campus_id,
            "studentUid": student_uid,
            "tokenNumber": token_number,
            "status": "WAITING",
            "estimatedWaitMinutes": estimated_wait,
            "queueLoadAtJoin": active_count,
            "estimatedServiceMinutesAtJoin": service_minutes,
            "joinedHourUtc": joined_at_utc.hour,
            "joinedDayOfWeekUtc": joined_at_utc.weekday(),
            "joinedAt": firestore.SERVER_TIMESTAMP,
        }

        # Perform writes only after all reads are complete.

        transaction.set(
            counter_ref,
            {
                "lastTokenNumber": token_number,
                "activeCount": active_count + 1,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )

        transaction.set(
            entry_ref,
            entry_data,
        )

        transaction.set(
            active_ref,
            {
                "queueId": queue_id,
                "studentUid": student_uid,
                "entryId": entry_ref.id,
                "status": "WAITING",
            },
        )

    join_transaction(transaction)

    entry_snapshot = entry_ref.get()

    if not entry_snapshot.exists:
        raise RuntimeError(
            "Queue entry creation could not be verified."
        )

    entry_data = entry_snapshot.to_dict()

    _notify_queue_entry_event(
        entry_id=entry_snapshot.id,
        entry_data=entry_data,
        notification_type=NotificationType.QUEUE_JOINED,
        title="Queue joined successfully",
        body=f"You joined the queue with token #{entry_data.get('tokenNumber', 0)}.",
    )

    return serialize_queue_entry(
        entry_snapshot.id,
        entry_data,
    )

class QueueEntryNotFoundError(Exception):
    pass


class QueueEntryStateError(Exception):
    pass


class QueueEntryOwnershipError(Exception):
    pass


class QueueEntryCampusMismatchError(Exception):
    pass



def _notify_next_waiting_student(queue_id: str) -> None:
    """Notify the next waiting student after a queue entry starts serving."""

    try:
        db = get_firestore_client()

        next_waiting_entries = (
            db.collection(QUEUE_ENTRIES_COLLECTION)
            .where("queueId", "==", queue_id)
            .where("status", "==", "WAITING")
            .order_by("tokenNumber")
            .limit(1)
            .stream()
        )

        next_entry = next(iter(next_waiting_entries), None)

        if next_entry is None:
            return

        entry_data = next_entry.to_dict() or {}

        _notify_queue_entry_event(
            entry_id=next_entry.id,
            entry_data=entry_data,
            notification_type=NotificationType.QUEUE_APPROACHING,
            title="You're next in line",
            body=(
                f"Your queue token #{entry_data.get('tokenNumber', 0)} "
                "is approaching. Please be ready."
            ),
        )

    except Exception:
        # An approaching alert must never interrupt queue operations.
        return


def _transition_queue_entry(
    entry_id: str,
    target_status: str,
    allowed_statuses: tuple[str, ...],
    student_uid: str | None = None,
    campus_id: str | None = None,
) -> dict[str, Any]:
    """Atomically transition an entry and maintain queue counters."""

    db = get_firestore_client()

    entry_ref = (
        db.collection(QUEUE_ENTRIES_COLLECTION)
        .document(entry_id)
    )

    transaction = db.transaction()

    @firestore.transactional
    def transition_transaction(transaction):
        # Read the entry first to identify its queue and student.
        entry_snapshot = entry_ref.get(
            transaction=transaction
        )

        if not entry_snapshot.exists:
            raise QueueEntryNotFoundError(
                "Queue entry does not exist."
            )

        entry_data = entry_snapshot.to_dict()

        queue_id = entry_data["queueId"]
        entry_student_uid = entry_data["studentUid"]

        if (
            student_uid is not None
            and entry_student_uid != student_uid
        ):
            raise QueueEntryOwnershipError(
                "You can only manage your own queue entries."
            )

        queue_ref = (
            db.collection(QUEUES_COLLECTION)
            .document(queue_id)
        )

        counter_ref = (
            db.collection(QUEUE_COUNTERS_COLLECTION)
            .document(queue_id)
        )

        active_id = _active_entry_document_id(
            queue_id,
            entry_student_uid,
        )

        active_ref = (
            db.collection(QUEUE_ACTIVE_ENTRIES_COLLECTION)
            .document(active_id)
        )

        # Complete all remaining reads before performing writes.
        queue_snapshot = queue_ref.get(
            transaction=transaction
        )

        counter_snapshot = counter_ref.get(
            transaction=transaction
        )

        active_snapshot = active_ref.get(
            transaction=transaction
        )

        if not queue_snapshot.exists:
            raise QueueNotFoundError(
                "Queue does not exist."
            )

        queue_data = queue_snapshot.to_dict()

        if (
            campus_id is not None
            and queue_data.get("campusId") != campus_id
        ):
            raise QueueEntryCampusMismatchError(
                "Queue belongs to another campus."
            )

        current_status = entry_data.get("status")

        if current_status not in allowed_statuses:
            raise QueueEntryStateError(
                f"Cannot transition entry from {current_status} "
                f"to {target_status}."
            )

        if not counter_snapshot.exists:
            raise QueueEntryStateError(
                "Queue counter does not exist."
            )

        if not active_snapshot.exists:
            raise QueueEntryStateError(
                "Active queue entry mapping does not exist."
            )

        active_data = active_snapshot.to_dict()

        if (
            active_data.get("entryId") != entry_id
            or active_data.get("status") != current_status
        ):
            raise QueueEntryStateError(
                "Queue entry mapping is inconsistent."
            )

        counter_data = counter_snapshot.to_dict()
        active_count = counter_data.get("activeCount", 0)

        is_terminal = target_status in (
            "COMPLETED",
            "CANCELLED",
        )

        if is_terminal and active_count < 1:
            raise QueueEntryStateError(
                "Queue active count is inconsistent."
            )

        # All reads are complete. Prepare lifecycle timestamps.
        completed_at = None
        transition_updates = {
            "status": target_status,
            "updatedAt": firestore.SERVER_TIMESTAMP,
        }

        if target_status == "SERVING":
            transition_updates["startedAt"] = datetime.now(timezone.utc)

        elif target_status == "COMPLETED":
            completed_at = datetime.now(timezone.utc)
            started_at = entry_data.get("startedAt")

            transition_updates["completedAt"] = completed_at
            transition_updates["serviceDurationSeconds"] = (
                _calculate_service_duration_seconds(
                    started_at,
                    completed_at,
                )
            )

        # Perform atomic writes.
        transaction.update(
            entry_ref,
            transition_updates,
        )

        transaction.update(
            active_ref,
            {
                "status": target_status,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )

        if is_terminal:
            transaction.update(
                counter_ref,
                {
                    "activeCount": active_count - 1,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                },
            )

        return entry_data, transition_updates

    original_data, transition_updates = transition_transaction(transaction)

    updated_data = {
        **original_data,
        **transition_updates,
    }

    notification_config = {
        "SERVING": (
            NotificationType.QUEUE_SERVING,
            "Your turn has arrived",
            f"Your queue token #{original_data.get('tokenNumber', 0)} is now being served.",
        ),
        "COMPLETED": (
            NotificationType.QUEUE_COMPLETED,
            "Service completed",
            f"Your service for token #{original_data.get('tokenNumber', 0)} has been completed.",
        ),
        "CANCELLED": (
            NotificationType.QUEUE_CANCELLED,
            "Queue entry cancelled",
            f"Your queue token #{original_data.get('tokenNumber', 0)} has been cancelled.",
        ),
    }

    notification_config_for_status = notification_config.get(target_status)

    if notification_config_for_status:
        notification_type, title, body = notification_config_for_status

        _notify_queue_entry_event(
            entry_id=entry_id,
            entry_data=updated_data,
            notification_type=notification_type,
            title=title,
            body=body,
        )

    if target_status == "SERVING":
        _notify_next_waiting_student(
            queue_id=original_data["queueId"],
        )

    return serialize_queue_entry(
        entry_id,
        updated_data,
    )


def start_serving(
    entry_id: str,
    campus_id: str | None,
) -> dict[str, Any]:
    """Staff moves a waiting entry into service."""

    return _transition_queue_entry(
        entry_id=entry_id,
        target_status="SERVING",
        allowed_statuses=("WAITING",),
        campus_id=campus_id,
    )


def cancel_queue_entry(
    entry_id: str,
    student_uid: str,
) -> dict[str, Any]:
    """A student cancels their own waiting entry."""

    return _transition_queue_entry(
        entry_id=entry_id,
        target_status="CANCELLED",
        allowed_statuses=("WAITING",),
        student_uid=student_uid,
    )


def complete_queue_entry(
    entry_id: str,
    campus_id: str | None,
) -> dict[str, Any]:
    """Staff completes an entry currently being served."""

    return _transition_queue_entry(
        entry_id=entry_id,
        target_status="COMPLETED",
        allowed_statuses=("SERVING",),
        campus_id=campus_id,
    )


def list_my_active_entries(
    student_uid: str,
    limit: int = 50,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """Return the student's currently active queue entries."""

    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= 100
    ):
        raise ValueError("Active queue entry limit must be between 1 and 100.")

    db = get_firestore_client()

    query = (
        db.collection(QUEUE_ENTRIES_COLLECTION)
        .where("studentUid", "==", student_uid)
        .where("status", "in", ["WAITING", "SERVING"])
    )
    query = apply_document_id_cursor(
        query,
        db,
        QUEUE_ENTRIES_COLLECTION,
        start_after,
        lambda data: (
            data.get("studentUid") == student_uid
            and data.get("status") in {"WAITING", "SERVING"}
        ),
    )
    snapshots = query.limit(limit).stream()

    return [
        serialize_queue_entry(
            snapshot.id,
            snapshot.to_dict(),
        )
        for snapshot in snapshots
    ]
