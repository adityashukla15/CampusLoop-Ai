"""Provide prediction service application functionality."""

from datetime import datetime, timezone
from math import ceil, isfinite

from app.core.observability import process_metrics
from app.modules.queues.model_registry import load_approved_model
from app.modules.queues.prediction import predict_wait_time
from app.modules.queues.entry_schemas import PredictionSource

QUEUE_ENTRIES_COLLECTION = "queue_entries"


def get_firestore_client():
    """Return firestore client."""
    from app.database.firestore import (  # pylint: disable=import-outside-toplevel
        get_firestore_client as get_client,
    )

    return get_client()


def _predict_with_approved_model(
    queue_id: str,
    queue_load: int,
    estimated_service_minutes: int,
) -> int | None:
    """Return an ML estimate in minutes, or None when unavailable."""

    try:
        artifact = load_approved_model(queue_id)
        if artifact is None:
            process_metrics.record_ml_prediction("fallback")
            return None
        now = datetime.now(timezone.utc)
        features = [
            [
                queue_load,
                estimated_service_minutes,
                now.hour,
                now.weekday(),
            ]
        ]
        prediction = artifact["model"].predict(features)[0]

        if (
            isinstance(prediction, bool)
            or not isinstance(prediction, (int, float))
            or not isfinite(prediction)
            or prediction < 0
        ):
            process_metrics.record_ml_prediction("fallback")
            return None

        process_metrics.record_ml_prediction("ml")
        return ceil(prediction / 60)

    except (
        AttributeError,
        ArithmeticError,
        ImportError,
        KeyError,
        RuntimeError,
        TypeError,
        ValueError,
    ):
        process_metrics.record_ml_prediction("fallback")
        return None


def predict_postgres_queue_wait(
    queue_id: str,
    queue_load: int,
    estimated_service_minutes: int,
) -> tuple[int | None, str]:
    """Reuse the existing registry and feature contract for PostgreSQL queues."""

    ml_wait = _predict_with_approved_model(
        queue_id=str(queue_id),
        queue_load=queue_load,
        estimated_service_minutes=estimated_service_minutes,
    )
    if ml_wait is not None:
        return ml_wait, "ml"
    return None, "fallback"


def get_queue_status(
    queue_id: str,
    campus_id: str | None = None,
) -> dict:
    """Return queue status with ML prediction and baseline fallback."""

    from app.modules.queues.service import (  # pylint: disable=import-outside-toplevel
        QUEUES_COLLECTION,
        QueueCampusMismatchError,
        QueueNotFoundError,
    )

    db = get_firestore_client()

    queue_snapshot = db.collection(QUEUES_COLLECTION).document(queue_id).get()

    if not queue_snapshot.exists:
        raise QueueNotFoundError("Queue does not exist.")

    queue_data = queue_snapshot.to_dict()

    if campus_id is not None and queue_data.get("campusId") != campus_id:
        raise QueueCampusMismatchError("Queue belongs to another campus.")

    entries_query = db.collection(QUEUE_ENTRIES_COLLECTION).where(
        "queueId", "==", queue_id
    )

    waiting_entries = entries_query.where("status", "==", "WAITING").stream()

    serving_entries = entries_query.where("status", "==", "SERVING").stream()

    waiting_count = sum(1 for _ in waiting_entries)

    serving_tokens = [
        entry.to_dict().get("tokenNumber")
        for entry in serving_entries
        if entry.to_dict().get("tokenNumber") is not None
    ]

    serving_token_number = min(serving_tokens) if serving_tokens else None

    serving_count = len(serving_tokens)

    estimated_service_minutes = queue_data.get("estimatedServiceMinutes", 5)

    baseline_wait_minutes = predict_wait_time(
        waiting_count=waiting_count,
        serving_count=serving_count,
        estimated_service_minutes=estimated_service_minutes,
    )

    queue_load = waiting_count + serving_count

    ml_wait_minutes = _predict_with_approved_model(
        queue_id=queue_id,
        queue_load=queue_load,
        estimated_service_minutes=estimated_service_minutes,
    )

    estimated_wait_minutes = (
        ml_wait_minutes if ml_wait_minutes is not None else baseline_wait_minutes
    )
    prediction_source = (
        PredictionSource.ML
        if ml_wait_minutes is not None
        else PredictionSource.FALLBACK
    )

    return {
        "queue_id": queue_id,
        "waiting_count": waiting_count,
        "serving_token_number": serving_token_number,
        "estimated_wait_minutes": estimated_wait_minutes,
        "prediction_source": prediction_source,
        "is_paused": queue_data.get("isPaused", False),
        "is_active": queue_data.get("isActive", True),
    }
