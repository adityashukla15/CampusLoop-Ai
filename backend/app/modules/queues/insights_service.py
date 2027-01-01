"""Provide insights service application functionality."""

from typing import Any

from app.modules.queues.analytics_service import get_queue_analytics
from app.modules.queues.service import list_queues


def _validate_days(days: int) -> None:
    """Validate days."""
    if isinstance(days, bool) or not isinstance(days, int):
        raise TypeError("days must be an integer.")

    if not 1 <= days <= 90:
        raise ValueError("days must be between 1 and 90.")


def _get_peak_hour(hourly_distribution: list[int]) -> tuple[int | None, int]:
    """Return the busiest UTC hour and its entry count."""

    if not hourly_distribution or max(hourly_distribution) == 0:
        return None, 0

    peak_hour = max(
        range(len(hourly_distribution)),
        key=hourly_distribution.__getitem__,
    )

    return peak_hour, hourly_distribution[peak_hour]


def _build_recommendations(analytics: dict[str, Any]) -> list[str]:
    """Generate simple, explainable recommendations from queue metrics."""

    if analytics["total_entries"] == 0:
        return []

    recommendations = []

    peak_hour, peak_count = _get_peak_hour(analytics["hourly_distribution"])

    if peak_hour is not None and peak_count / analytics["total_entries"] >= 0.25:
        recommendations.append(
            f"Consider additional staffing around {peak_hour:02d}:00 UTC, "
            "when queue traffic is highest."
        )

    average_wait = analytics["average_wait_seconds"]

    if average_wait is not None and average_wait >= 1800:
        recommendations.append(
            "Average waiting time is at least 30 minutes. "
            "Consider increasing service capacity."
        )

    if analytics["completion_rate_percent"] < 70:
        recommendations.append(
            "Completion rate is below 70%. Review queue handling "
            "and cancellation patterns."
        )

    average_service = analytics["average_service_seconds"]

    if average_service is not None and average_service >= 900:
        recommendations.append(
            "Average service time is at least 15 minutes. "
            "Review the service process for possible improvements."
        )

    return recommendations


def get_queue_insights(
    queue_id: str,
    campus_id: str | None,
    days: int = 7,
) -> dict[str, Any]:
    """Build actionable insights for a single queue."""

    _validate_days(days)

    analytics = get_queue_analytics(
        queue_id=queue_id,
        campus_id=campus_id,
        days=days,
    )

    peak_hour, peak_count = _get_peak_hour(analytics["hourly_distribution"])

    return {
        "queue_id": analytics["queue_id"],
        "campus_id": analytics["campus_id"],
        "period_days": analytics["period_days"],
        "total_entries": analytics["total_entries"],
        "peak_hour_utc": peak_hour,
        "peak_hour_entries": peak_count,
        "average_wait_seconds": analytics["average_wait_seconds"],
        "average_service_seconds": analytics["average_service_seconds"],
        "completion_rate_percent": analytics["completion_rate_percent"],
        "recommendations": _build_recommendations(analytics),
    }


def get_campus_queue_insights(
    campus_id: str,
    days: int = 7,
) -> dict[str, Any]:
    """Compare all queues belonging to one campus."""

    _validate_days(days)

    queues = list_queues(
        campus_id=campus_id,
        active_only=False,
        limit=None,
    )

    queue_analytics = []

    for queue in queues:
        analytics = get_queue_analytics(
            queue_id=queue["id"],
            campus_id=campus_id,
            days=days,
        )

        queue_analytics.append(
            {
                "queue": queue,
                "analytics": analytics,
            }
        )

    summaries = []

    for item in queue_analytics:
        queue = item["queue"]
        analytics = item["analytics"]

        summaries.append(
            {
                "queue_id": queue["id"],
                "name": queue["name"],
                "total_entries": analytics["total_entries"],
                "completed_count": analytics["completed_count"],
                "average_wait_seconds": analytics["average_wait_seconds"],
                "average_service_seconds": analytics["average_service_seconds"],
                "completion_rate_percent": analytics["completion_rate_percent"],
            }
        )

    total_entries = sum(item["analytics"]["total_entries"] for item in queue_analytics)

    completed_count = sum(
        item["analytics"]["completed_count"] for item in queue_analytics
    )

    busiest = max(
        summaries,
        key=lambda item: item["total_entries"],
        default=None,
    )

    combined_hourly = [0] * 24

    for item in queue_analytics:
        for hour, count in enumerate(item["analytics"]["hourly_distribution"]):
            combined_hourly[hour] += count

    peak_hour, peak_count = _get_peak_hour(combined_hourly)

    total_wait_seconds = sum(
        item["analytics"]["total_wait_seconds"] for item in queue_analytics
    )
    wait_sample_count = sum(
        item["analytics"]["wait_sample_count"] for item in queue_analytics
    )

    total_service_seconds = sum(
        item["analytics"]["total_service_seconds"] for item in queue_analytics
    )
    service_sample_count = sum(
        item["analytics"]["service_sample_count"] for item in queue_analytics
    )

    campus_average_wait = (
        round(total_wait_seconds / wait_sample_count, 2) if wait_sample_count else None
    )
    campus_average_service = (
        round(total_service_seconds / service_sample_count, 2)
        if service_sample_count
        else None
    )

    completion_rate = (
        round(completed_count / total_entries * 100, 2) if total_entries else 0.0
    )

    recommendations = []

    if total_entries:
        if peak_hour is not None and peak_count / total_entries >= 0.25:
            recommendations.append(
                f"Campus traffic peaks around {peak_hour:02d}:00 UTC. "
                "Consider distributing staff across nearby service queues."
            )

        if busiest and busiest["total_entries"] > 0:
            recommendations.append(
                f"{busiest['name']} has the highest historical traffic "
                f"with {busiest['total_entries']} entries."
            )

        if completion_rate < 70:
            recommendations.append(
                "Campus-wide completion rate is below 70%. "
                "Review queue operations and cancellation patterns."
            )

    return {
        "campus_id": campus_id,
        "period_days": days,
        "total_queues": len(summaries),
        "total_entries": total_entries,
        "busiest_queue_id": busiest["queue_id"] if busiest else None,
        "busiest_queue_name": busiest["name"] if busiest else None,
        "busiest_queue_entries": busiest["total_entries"] if busiest else 0,
        "peak_hour_utc": peak_hour,
        "peak_hour_entries": peak_count,
        "average_wait_seconds": campus_average_wait,
        "average_service_seconds": campus_average_service,
        "completion_rate_percent": completion_rate,
        "queues": summaries,
        "recommendations": recommendations,
    }
