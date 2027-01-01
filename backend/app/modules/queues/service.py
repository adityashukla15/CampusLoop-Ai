"""Provide service application functionality."""

from typing import Any

from firebase_admin import firestore

from app.database.firestore import get_firestore_client
from app.core.firestore_pagination import apply_document_id_cursor


QUEUES_COLLECTION = "queues"
CAMPUSES_COLLECTION = "campuses"


class QueueNotFoundError(Exception):
    """Represent QueueNotFoundError data and behavior."""

    pass


class QueueCampusMismatchError(Exception):
    """Represent QueueCampusMismatchError data and behavior."""

    pass


class CampusNotFoundError(Exception):
    """Represent CampusNotFoundError data and behavior."""

    pass


class CampusInactiveError(Exception):
    """Represent CampusInactiveError data and behavior."""

    pass


def serialize_queue(queue_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Convert a Firestore queue document into API-friendly data."""

    return {
        "id": queue_id,
        "campus_id": data["campusId"],
        "name": data["name"],
        "description": data.get("description"),
        "estimated_service_minutes": data["estimatedServiceMinutes"],
        "max_capacity": data.get("maxCapacity"),
        "is_active": data.get("isActive", True),
        "is_paused": data.get("isPaused", False),
        "created_at": data["createdAt"],
        "updated_at": data["updatedAt"],
    }


def create_queue(
    campus_id: str,
    queue_data: dict[str, Any],
) -> dict[str, Any]:
    """Create a queue only for an existing active campus."""

    db = get_firestore_client()

    campus_ref = db.collection(CAMPUSES_COLLECTION).document(campus_id)
    queue_ref = db.collection(QUEUES_COLLECTION).document()

    document_data = {
        "campusId": campus_id,
        "name": queue_data["name"],
        "description": queue_data.get("description"),
        "estimatedServiceMinutes": queue_data.get("estimated_service_minutes", 5),
        "maxCapacity": queue_data.get("max_capacity"),
        "isActive": True,
        "isPaused": False,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    }

    transaction = db.transaction()

    @firestore.transactional
    def create_transaction(transaction):
        """Create transaction."""
        campus_snapshot = campus_ref.get(transaction=transaction)

        if not campus_snapshot.exists:
            raise CampusNotFoundError("Campus does not exist.")

        if not campus_snapshot.to_dict().get("isActive", True):
            raise CampusInactiveError("Campus is inactive.")

        transaction.set(queue_ref, document_data)

    create_transaction(transaction)

    snapshot = queue_ref.get()

    if not snapshot.exists:
        raise RuntimeError("Queue creation could not be verified.")

    return serialize_queue(snapshot.id, snapshot.to_dict())


def get_queue(queue_id: str) -> dict[str, Any] | None:
    """Retrieve a queue by its document ID."""

    db = get_firestore_client()
    snapshot = db.collection(QUEUES_COLLECTION).document(queue_id).get()

    if not snapshot.exists:
        return None

    return serialize_queue(snapshot.id, snapshot.to_dict())


def list_queues(
    campus_id: str | None = None,
    active_only: bool = True,
    limit: int = 50,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """List queues with optional campus and active-status filters."""

    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Queue limit must be between 1 and 100.")

    db = get_firestore_client()
    query = db.collection(QUEUES_COLLECTION)

    if campus_id is not None:
        query = query.where("campusId", "==", campus_id)

    if active_only:
        query = query.where("isActive", "==", True)

    query = apply_document_id_cursor(
        query,
        db,
        QUEUES_COLLECTION,
        start_after,
        lambda data: (
            (campus_id is None or data.get("campusId") == campus_id)
            and (not active_only or data.get("isActive", True) is True)
        ),
    )

    snapshots = query.limit(limit).stream()

    return [serialize_queue(snapshot.id, snapshot.to_dict()) for snapshot in snapshots]


def update_queue(
    queue_id: str,
    update_data: dict[str, Any],
    campus_id: str | None = None,
) -> dict[str, Any]:
    """Update queue configuration with optional campus ownership check."""

    if not update_data:
        raise ValueError("At least one queue field must be provided.")

    db = get_firestore_client()
    queue_ref = db.collection(QUEUES_COLLECTION).document(queue_id)

    field_mapping = {
        "name": "name",
        "description": "description",
        "estimated_service_minutes": "estimatedServiceMinutes",
        "max_capacity": "maxCapacity",
        "is_active": "isActive",
    }

    payload = {field_mapping[key]: value for key, value in update_data.items()}
    payload["updatedAt"] = firestore.SERVER_TIMESTAMP

    transaction = db.transaction()

    @firestore.transactional
    def update_transaction(transaction):
        """Update transaction."""
        snapshot = queue_ref.get(transaction=transaction)

        if not snapshot.exists:
            raise QueueNotFoundError("Queue does not exist.")

        if campus_id is not None and snapshot.to_dict().get("campusId") != campus_id:
            raise QueueCampusMismatchError("Queue belongs to another campus.")

        transaction.update(queue_ref, payload)

    update_transaction(transaction)

    updated_snapshot = queue_ref.get()

    if not updated_snapshot.exists:
        raise RuntimeError("Updated queue could not be retrieved.")

    return serialize_queue(
        updated_snapshot.id,
        updated_snapshot.to_dict(),
    )


def set_queue_paused(
    queue_id: str,
    is_paused: bool,
    campus_id: str | None = None,
) -> dict[str, Any]:
    """Pause or resume a queue after checking ownership."""

    db = get_firestore_client()
    queue_ref = db.collection(QUEUES_COLLECTION).document(queue_id)

    transaction = db.transaction()

    @firestore.transactional
    def pause_transaction(transaction):
        """Perform the pause transaction operation."""
        snapshot = queue_ref.get(transaction=transaction)

        if not snapshot.exists:
            raise QueueNotFoundError("Queue does not exist.")

        if campus_id is not None and snapshot.to_dict().get("campusId") != campus_id:
            raise QueueCampusMismatchError("Queue belongs to another campus.")

        transaction.update(
            queue_ref,
            {
                "isPaused": is_paused,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )

    pause_transaction(transaction)

    updated_snapshot = queue_ref.get()

    if not updated_snapshot.exists:
        raise RuntimeError("Updated queue could not be retrieved.")

    return serialize_queue(
        updated_snapshot.id,
        updated_snapshot.to_dict(),
    )
