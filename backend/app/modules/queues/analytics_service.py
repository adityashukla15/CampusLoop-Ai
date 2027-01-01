"""Provide analytics service application functionality."""

from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from typing import Any

from app.database.firestore import get_firestore_client
from app.modules.queues.service import (
    QUEUES_COLLECTION,
    QueueCampusMismatchError,
    QueueNotFoundError,
)


QUEUE_ENTRIES_COLLECTION = "queue_entries"


def _as_utc_datetime(value: Any) -> datetime | None:
    """Perform the as utc datetime operation."""
    if not isinstance(value, datetime):
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def _average(values: list[float]) -> float | None:
    """Perform the average operation."""
    if not values:
        return None

    return round(sum(values) / len(values), 2)


def aggregate_queue_analytics(
    entries: list[dict[str, Any]],
    days: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Aggregate queue history using joinedAt as the reporting date."""

    if isinstance(days, bool) or not isinstance(days, int):
        raise TypeError("days must be an integer.")

    if not 1 <= days <= 90:
        raise ValueError("days must be between 1 and 90.")

    current_time = _as_utc_datetime(now or datetime.now(timezone.utc))
    start_date = current_time.date() - timedelta(days=days - 1)
    start_time = datetime.combine(
        start_date,
        time.min,
        tzinfo=timezone.utc,
    )

    filtered_entries = []

    for entry in entries:
        joined_at = _as_utc_datetime(entry.get("joinedAt"))

        if joined_at is None:
            continue

        if start_time <= joined_at <= current_time:
            filtered_entries.append((entry, joined_at))

    hourly_distribution = [0] * 24
    daily_buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "total_entries": 0,
            "completed_count": 0,
            "cancelled_count": 0,
            "wait_durations": [],
            "service_durations": [],
        }
    )

    wait_durations = []
    service_durations = []

    completed_count = 0
    cancelled_count = 0
    waiting_count = 0
    serving_count = 0

    for entry, joined_at in filtered_entries:
        status = entry.get("status")
        day_key = joined_at.date().isoformat()
        bucket = daily_buckets[day_key]

        bucket["total_entries"] += 1
        hourly_distribution[joined_at.hour] += 1

        if status == "COMPLETED":
            completed_count += 1
            bucket["completed_count"] += 1

            service_duration = entry.get("serviceDurationSeconds")
            if (
                isinstance(service_duration, (int, float))
                and not isinstance(service_duration, bool)
                and service_duration >= 0
            ):
                service_value = float(service_duration)
                service_durations.append(service_value)
                bucket["service_durations"].append(service_value)

        elif status == "CANCELLED":
            cancelled_count += 1
            bucket["cancelled_count"] += 1

        elif status == "WAITING":
            waiting_count += 1

        elif status == "SERVING":
            serving_count += 1

        started_at = _as_utc_datetime(entry.get("startedAt"))

        if started_at is not None and started_at >= joined_at:
            wait_seconds = (started_at - joined_at).total_seconds()
            wait_durations.append(wait_seconds)
            bucket["wait_durations"].append(wait_seconds)

    daily_stats = []

    for offset in range(days - 1, -1, -1):
        day = (current_time.date() - timedelta(days=offset)).isoformat()
        bucket = daily_buckets[day]

        daily_stats.append(
            {
                "date": day,
                "total_entries": bucket["total_entries"],
                "completed_count": bucket["completed_count"],
                "cancelled_count": bucket["cancelled_count"],
                "average_wait_seconds": _average(bucket["wait_durations"]),
                "average_service_seconds": _average(bucket["service_durations"]),
            }
        )

    total_entries = len(filtered_entries)

    return {
        "total_entries": total_entries,
        "completed_count": completed_count,
        "cancelled_count": cancelled_count,
        "waiting_count": waiting_count,
        "serving_count": serving_count,
        "average_wait_seconds": _average(wait_durations),
        "average_service_seconds": _average(service_durations),
        # Internal aggregation metadata for accurate campus-wide averages.
        "wait_sample_count": len(wait_durations),
        "service_sample_count": len(service_durations),
        "total_wait_seconds": sum(wait_durations),
        "total_service_seconds": sum(service_durations),
        "completion_rate_percent": round(
            completed_count / total_entries * 100,
            2,
        )
        if total_entries
        else 0.0,
        "hourly_distribution": hourly_distribution,
        "daily_stats": daily_stats,
    }


def get_queue_analytics(
    queue_id: str,
    campus_id: str | None,
    days: int = 7,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Load queue history and return campus-scoped analytics."""

    if isinstance(days, bool) or not isinstance(days, int):
        raise TypeError("days must be an integer.")

    if not 1 <= days <= 90:
        raise ValueError("days must be between 1 and 90.")

    db = get_firestore_client()

    queue_snapshot = db.collection(QUEUES_COLLECTION).document(queue_id).get()

    if not queue_snapshot.exists:
        raise QueueNotFoundError("Queue does not exist.")

    queue_data = queue_snapshot.to_dict()
    queue_campus_id = queue_data.get("campusId")

    if campus_id is not None and queue_campus_id != campus_id:
        raise QueueCampusMismatchError("Queue belongs to another campus.")

    entries = (
        db.collection(QUEUE_ENTRIES_COLLECTION)
        .where("queueId", "==", queue_id)
        .stream()
    )

    analytics = aggregate_queue_analytics(
        entries=[snapshot.to_dict() or {} for snapshot in entries],
        days=days,
        now=now,
    )

    return {
        "queue_id": queue_id,
        "campus_id": queue_campus_id,
        "period_days": days,
        **analytics,
    }
