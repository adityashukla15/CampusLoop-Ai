from app.database.firestore import get_firestore_client
from app.modules.queues.prediction import predict_wait_time
from app.modules.queues.service import (
    QUEUES_COLLECTION,
    QueueCampusMismatchError,
    QueueNotFoundError,
)

QUEUE_ENTRIES_COLLECTION = "queue_entries"


def get_queue_status(
    queue_id: str,
    campus_id: str | None = None,
) -> dict:
    """
    Return current queue status and a baseline wait-time estimate.

    The estimate is for a new student joining at the back of the queue.
    """

    db = get_firestore_client()

    queue_snapshot = (
        db.collection(QUEUES_COLLECTION)
        .document(queue_id)
        .get()
    )

    if not queue_snapshot.exists:
        raise QueueNotFoundError("Queue does not exist.")

    queue_data = queue_snapshot.to_dict()

    if (
        campus_id is not None
        and queue_data.get("campusId") != campus_id
    ):
        raise QueueCampusMismatchError(
            "Queue belongs to another campus."
        )

    entries_query = db.collection(QUEUE_ENTRIES_COLLECTION).where(
        "queueId", "==", queue_id
    )

    waiting_entries = entries_query.where(
        "status", "==", "WAITING"
    ).stream()

    serving_entries = entries_query.where(
        "status", "==", "SERVING"
    ).stream()

    waiting_count = sum(1 for _ in waiting_entries)

    serving_tokens = [
        entry.to_dict().get("tokenNumber")
        for entry in serving_entries
        if entry.to_dict().get("tokenNumber") is not None
    ]

    serving_token_number = (
        min(serving_tokens) if serving_tokens else None
    )

    estimated_service_minutes = queue_data.get(
        "estimatedServiceMinutes", 5
    )

    estimated_wait_minutes = predict_wait_time(
        waiting_count=waiting_count,
        serving_count=len(serving_tokens),
        estimated_service_minutes=estimated_service_minutes,
    )

    return {
        "queue_id": queue_id,
        "waiting_count": waiting_count,
        "serving_token_number": serving_token_number,
        "estimated_wait_minutes": estimated_wait_minutes,
        "is_paused": queue_data.get("isPaused", False),
        "is_active": queue_data.get("isActive", True),
    }
