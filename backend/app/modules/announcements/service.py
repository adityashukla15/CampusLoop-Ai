"""Provide service application functionality."""

from datetime import datetime, timezone
from typing import Any

from firebase_admin import firestore

from app.core.firestore_pagination import InvalidPaginationCursorError
from app.database.firestore import get_firestore_client
from app.modules.announcements.enums import (
    AnnouncementStatus,
)


ANNOUNCEMENTS_COLLECTION = "announcements"
ANNOUNCEMENT_AUDIT_COLLECTION = "announcement_audit_logs"

MAX_ANNOUNCEMENT_LIMIT = 100
ANNOUNCEMENT_PAGE_SIZE = 100
MANAGER_ROLES = {"ADMIN", "FACULTY", "STAFF"}


class AnnouncementError(Exception):
    """Base exception for announcement operations."""


class AnnouncementNotFoundError(AnnouncementError):
    """Represent AnnouncementNotFoundError data and behavior."""

    pass


class AnnouncementCampusMismatchError(AnnouncementError):
    """Represent AnnouncementCampusMismatchError data and behavior."""

    pass


class AnnouncementPermissionError(AnnouncementError):
    """Represent AnnouncementPermissionError data and behavior."""

    pass


class AnnouncementStateError(AnnouncementError):
    """Represent AnnouncementStateError data and behavior."""

    pass


class AnnouncementCampusRequiredError(AnnouncementError):
    """Represent AnnouncementCampusRequiredError data and behavior."""

    pass


def _enum_value(value: Any) -> Any:
    """Perform the enum value operation."""
    return value.value if hasattr(value, "value") else value


def _campus_context(campus_user: dict[str, Any]) -> tuple[str, str, str]:
    """Perform the campus context operation."""
    profile = campus_user["profile"]
    campus_id = profile.get("campusId")
    uid = campus_user["firebase_user"]["uid"]
    role = profile.get("role")

    if not campus_id:
        raise AnnouncementCampusRequiredError("Campus is not assigned to this profile.")

    if role not in MANAGER_ROLES:
        raise AnnouncementPermissionError(
            "Only campus faculty, staff, or administrators can manage announcements."
        )

    return campus_id, uid, role


def _can_manage(data: dict[str, Any], uid: str, role: str) -> bool:
    """Perform the can manage operation."""
    return role == "ADMIN" or data.get("createdBy") == uid


def serialize_announcement(
    announcement_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    """Perform the serialize announcement operation."""
    return {
        "id": announcement_id,
        "campus_id": data["campusId"],
        "title": data["title"],
        "body": data["body"],
        "category": data["category"],
        "priority": data["priority"],
        "target_roles": data["targetRoles"],
        "status": data["status"],
        "created_by": data["createdBy"],
        "updated_by": data.get("updatedBy"),
        "published_at": data.get("publishedAt"),
        "expires_at": data.get("expiresAt"),
        "created_at": data["createdAt"],
        "updated_at": data["updatedAt"],
    }


def create_announcement(
    campus_user: dict[str, Any],
    announcement_data: dict[str, Any],
) -> dict[str, Any]:
    """Create announcement."""
    campus_id, uid, _ = _campus_context(campus_user)

    db = get_firestore_client()
    announcement_ref = db.collection(ANNOUNCEMENTS_COLLECTION).document()
    audit_ref = db.collection(ANNOUNCEMENT_AUDIT_COLLECTION).document()

    document_data = {
        "campusId": campus_id,
        "title": announcement_data["title"].strip(),
        "body": announcement_data["body"].strip(),
        "category": _enum_value(announcement_data["category"]),
        "priority": _enum_value(announcement_data["priority"]),
        "targetRoles": [
            _enum_value(role) for role in announcement_data["target_roles"]
        ],
        "status": AnnouncementStatus.DRAFT.value,
        "createdBy": uid,
        "updatedBy": uid,
        "publishedAt": None,
        "expiresAt": announcement_data.get("expires_at"),
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    }

    transaction = db.transaction()

    @firestore.transactional
    def create_transaction(tx):
        """Create transaction."""
        tx.set(announcement_ref, document_data)
        tx.set(
            audit_ref,
            {
                "announcementId": announcement_ref.id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": "ANNOUNCEMENT_CREATED",
                "details": {"status": AnnouncementStatus.DRAFT.value},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    create_transaction(transaction)

    snapshot = announcement_ref.get()
    if not snapshot.exists:
        raise RuntimeError("Announcement creation could not be verified.")

    return serialize_announcement(snapshot.id, snapshot.to_dict())


def get_announcement(
    announcement_id: str,
    campus_id: str,
) -> dict[str, Any]:
    """Return announcement."""
    db = get_firestore_client()
    snapshot = db.collection(ANNOUNCEMENTS_COLLECTION).document(announcement_id).get()

    if not snapshot.exists:
        raise AnnouncementNotFoundError("Announcement does not exist.")

    data = snapshot.to_dict()
    if data.get("campusId") != campus_id:
        raise AnnouncementCampusMismatchError("Announcement belongs to another campus.")

    return serialize_announcement(snapshot.id, data)


def list_announcements(
    campus_id: str,
    audience_role: str | None,
    limit: int = 50,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """List announcements."""
    if not 1 <= limit <= MAX_ANNOUNCEMENT_LIMIT:
        raise ValueError(f"Limit must be between 1 and {MAX_ANNOUNCEMENT_LIMIT}.")

    db = get_firestore_client()
    base_query = (
        db.collection(ANNOUNCEMENTS_COLLECTION)
        .where("campusId", "==", campus_id)
        .where("status", "==", AnnouncementStatus.PUBLISHED.value)
    )

    # ADMIN passes None to view all published announcements in their campus.
    # Other roles receive only announcements targeted to their role.
    if audience_role is not None:
        base_query = base_query.where(
            "targetRoles",
            "array_contains",
            audience_role,
        )

    now = datetime.now(timezone.utc)
    results = []
    cursor = None
    if start_after is not None:
        cursor = db.collection(ANNOUNCEMENTS_COLLECTION).document(start_after).get()
        cursor_data = cursor.to_dict() if cursor.exists else None
        if (
            cursor_data is None
            or cursor_data.get("campusId") != campus_id
            or cursor_data.get("status") != AnnouncementStatus.PUBLISHED.value
            or (
                audience_role is not None
                and audience_role not in cursor_data.get("targetRoles", [])
            )
        ):
            raise InvalidPaginationCursorError(
                "Pagination cursor is invalid for this query."
            )

    while len(results) < limit:
        query = (
            base_query.order_by(
                "publishedAt",
                direction=firestore.Query.DESCENDING,
            )
            .order_by(
                "__name__",
                direction=firestore.Query.ASCENDING,
            )
            .limit(ANNOUNCEMENT_PAGE_SIZE)
        )

        if cursor is not None:
            query = query.start_after(cursor)

        page = list(query.stream())

        if not page:
            break

        for snapshot in page:
            data = snapshot.to_dict()
            expires_at = data.get("expiresAt")

            if expires_at is not None:
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                if expires_at <= now:
                    continue

            results.append(serialize_announcement(snapshot.id, data))

            if len(results) >= limit:
                break

        # Continue only when the current page was exhausted and more
        # valid announcements are still needed.
        if len(results) >= limit or len(page) < ANNOUNCEMENT_PAGE_SIZE:
            break

        cursor = page[-1]

    return results[:limit]


def update_announcement(
    announcement_id: str,
    campus_user: dict[str, Any],
    update_data: dict[str, Any],
) -> dict[str, Any]:
    """Update announcement."""
    campus_id, uid, role = _campus_context(campus_user)

    if not update_data:
        raise ValueError("At least one update field must be provided.")

    field_map = {
        "title": "title",
        "body": "body",
        "category": "category",
        "priority": "priority",
        "target_roles": "targetRoles",
        "expires_at": "expiresAt",
    }

    document_update = {}
    for key, value in update_data.items():
        if key not in field_map:
            raise ValueError(f"Unsupported announcement field: {key}")

        if key in {"category", "priority"}:
            value = _enum_value(value)
        elif key == "target_roles":
            value = [_enum_value(item) for item in value]
        elif key in {"title", "body"}:
            value = value.strip()

        document_update[field_map[key]] = value

    document_update["updatedBy"] = uid
    document_update["updatedAt"] = firestore.SERVER_TIMESTAMP

    db = get_firestore_client()
    announcement_ref = db.collection(ANNOUNCEMENTS_COLLECTION).document(announcement_id)
    audit_ref = db.collection(ANNOUNCEMENT_AUDIT_COLLECTION).document()
    transaction = db.transaction()

    @firestore.transactional
    def update_transaction(tx):
        """Update transaction."""
        snapshot = announcement_ref.get(transaction=tx)

        if not snapshot.exists:
            raise AnnouncementNotFoundError("Announcement does not exist.")

        current = snapshot.to_dict()

        if current.get("campusId") != campus_id:
            raise AnnouncementCampusMismatchError(
                "Announcement belongs to another campus."
            )

        if not _can_manage(current, uid, role):
            raise AnnouncementPermissionError(
                "You cannot update another user's announcement."
            )

        if current.get("status") != AnnouncementStatus.DRAFT.value:
            raise AnnouncementStateError("Only draft announcements can be edited.")

        tx.update(announcement_ref, document_update)
        tx.set(
            audit_ref,
            {
                "announcementId": announcement_id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": "ANNOUNCEMENT_UPDATED",
                "details": {"fields": sorted(update_data.keys())},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    update_transaction(transaction)

    updated = announcement_ref.get()
    if not updated.exists:
        raise RuntimeError("Announcement update could not be verified.")

    return serialize_announcement(updated.id, updated.to_dict())


def _change_announcement_status(
    announcement_id: str,
    campus_user: dict[str, Any],
    expected_status: str,
    new_status: str,
    action: str,
) -> dict[str, Any]:
    """Perform the change announcement status operation."""
    campus_id, uid, role = _campus_context(campus_user)

    db = get_firestore_client()
    announcement_ref = db.collection(ANNOUNCEMENTS_COLLECTION).document(announcement_id)
    audit_ref = db.collection(ANNOUNCEMENT_AUDIT_COLLECTION).document()
    transaction = db.transaction()

    @firestore.transactional
    def status_transaction(tx):
        """Perform the status transaction operation."""
        snapshot = announcement_ref.get(transaction=tx)

        if not snapshot.exists:
            raise AnnouncementNotFoundError("Announcement does not exist.")

        current = snapshot.to_dict()

        if current.get("campusId") != campus_id:
            raise AnnouncementCampusMismatchError(
                "Announcement belongs to another campus."
            )

        if not _can_manage(current, uid, role):
            raise AnnouncementPermissionError(
                "You cannot manage another user's announcement."
            )

        if current.get("status") != expected_status:
            raise AnnouncementStateError(
                f"Announcement must be {expected_status.lower()} before this action."
            )

        update = {
            "status": new_status,
            "updatedBy": uid,
            "updatedAt": firestore.SERVER_TIMESTAMP,
        }

        if new_status == AnnouncementStatus.PUBLISHED.value:
            expires_at = current.get("expiresAt")
            if expires_at is not None:
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                if expires_at <= datetime.now(timezone.utc):
                    raise AnnouncementStateError(
                        "An expired announcement cannot be published."
                    )
            update["publishedAt"] = firestore.SERVER_TIMESTAMP

        tx.update(announcement_ref, update)
        tx.set(
            audit_ref,
            {
                "announcementId": announcement_id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": action,
                "details": {
                    "previousStatus": expected_status,
                    "newStatus": new_status,
                },
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    status_transaction(transaction)

    updated = announcement_ref.get()
    if not updated.exists:
        raise RuntimeError("Announcement status change could not be verified.")

    return serialize_announcement(updated.id, updated.to_dict())


def publish_announcement(
    announcement_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Perform the publish announcement operation."""
    return _change_announcement_status(
        announcement_id=announcement_id,
        campus_user=campus_user,
        expected_status=AnnouncementStatus.DRAFT.value,
        new_status=AnnouncementStatus.PUBLISHED.value,
        action="ANNOUNCEMENT_PUBLISHED",
    )


def archive_announcement(
    announcement_id: str,
    campus_user: dict[str, Any],
) -> dict[str, Any]:
    """Perform the archive announcement operation."""
    campus_id, uid, role = _campus_context(campus_user)

    db = get_firestore_client()
    announcement_ref = db.collection(ANNOUNCEMENTS_COLLECTION).document(announcement_id)
    audit_ref = db.collection(ANNOUNCEMENT_AUDIT_COLLECTION).document()
    transaction = db.transaction()

    @firestore.transactional
    def archive_transaction(tx):
        """Perform the archive transaction operation."""
        snapshot = announcement_ref.get(transaction=tx)

        if not snapshot.exists:
            raise AnnouncementNotFoundError("Announcement does not exist.")

        current = snapshot.to_dict()

        if current.get("campusId") != campus_id:
            raise AnnouncementCampusMismatchError(
                "Announcement belongs to another campus."
            )

        if not _can_manage(current, uid, role):
            raise AnnouncementPermissionError(
                "You cannot manage another user's announcement."
            )

        if current.get("status") not in {
            AnnouncementStatus.DRAFT.value,
            AnnouncementStatus.PUBLISHED.value,
        }:
            raise AnnouncementStateError(
                "Only draft or published announcements can be archived."
            )

        previous_status = current["status"]

        tx.update(
            announcement_ref,
            {
                "status": AnnouncementStatus.ARCHIVED.value,
                "updatedBy": uid,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        tx.set(
            audit_ref,
            {
                "announcementId": announcement_id,
                "campusId": campus_id,
                "actorUid": uid,
                "action": "ANNOUNCEMENT_ARCHIVED",
                "details": {
                    "previousStatus": previous_status,
                    "newStatus": AnnouncementStatus.ARCHIVED.value,
                },
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    archive_transaction(transaction)

    updated = announcement_ref.get()
    if not updated.exists:
        raise RuntimeError("Announcement archive could not be verified.")

    return serialize_announcement(updated.id, updated.to_dict())
