"""Provide test queue insights service functionality and tests."""

from unittest.mock import patch

import pytest

from app.modules.queues.insights_service import (
    _build_recommendations,
    _get_peak_hour,
    get_campus_queue_insights,
    get_queue_insights,
)


def make_analytics(
    total_entries=4,
    completed_count=4,
    hourly_distribution=None,
    average_wait_seconds=300,
    average_service_seconds=300,
    completion_rate_percent=100.0,
):
    """Perform the make analytics operation."""
    return {
        "queue_id": "queue-123",
        "campus_id": "campus-123",
        "period_days": 7,
        "total_entries": total_entries,
        "completed_count": completed_count,
        "cancelled_count": 0,
        "waiting_count": 0,
        "serving_count": 0,
        "average_wait_seconds": average_wait_seconds,
        "average_service_seconds": average_service_seconds,
        "wait_sample_count": total_entries,
        "service_sample_count": completed_count,
        "total_wait_seconds": (
            average_wait_seconds * total_entries
            if average_wait_seconds is not None
            else 0
        ),
        "total_service_seconds": (
            average_service_seconds * completed_count
            if average_service_seconds is not None
            else 0
        ),
        "completion_rate_percent": completion_rate_percent,
        "hourly_distribution": hourly_distribution or [0] * 24,
        "daily_stats": [],
    }


def test_get_peak_hour_returns_busiest_hour():
    """Verify get peak hour returns busiest hour."""
    distribution = [0] * 24
    distribution[10] = 3
    distribution[14] = 5

    assert _get_peak_hour(distribution) == (14, 5)


def test_get_peak_hour_returns_first_hour_on_tie():
    """Verify get peak hour returns first hour on tie."""
    distribution = [0] * 24
    distribution[8] = 4
    distribution[12] = 4

    assert _get_peak_hour(distribution) == (8, 4)


def test_get_peak_hour_returns_none_for_empty_distribution():
    """Verify get peak hour returns none for empty distribution."""
    assert _get_peak_hour([0] * 24) == (None, 0)


def test_recommendations_are_empty_without_entries():
    """Verify recommendations are empty without entries."""
    analytics = make_analytics(total_entries=0)

    assert _build_recommendations(analytics) == []


def test_recommendations_include_high_wait_service_and_completion():
    """Verify recommendations include high wait service and completion."""
    distribution = [0] * 24
    distribution[11] = 4

    analytics = make_analytics(
        hourly_distribution=distribution,
        average_wait_seconds=2400,
        average_service_seconds=1000,
        completion_rate_percent=50,
    )

    recommendations = _build_recommendations(analytics)

    assert len(recommendations) == 4
    assert any("staffing" in item for item in recommendations)
    assert any("30 minutes" in item for item in recommendations)
    assert any("below 70%" in item for item in recommendations)
    assert any("15 minutes" in item for item in recommendations)


def test_get_queue_insights_returns_peak_and_recommendations():
    """Verify get queue insights returns peak and recommendations."""
    analytics = make_analytics()
    analytics["hourly_distribution"][13] = 2

    with patch(
        "app.modules.queues.insights_service.get_queue_analytics",
        return_value=analytics,
    ):
        result = get_queue_insights("queue-123", "campus-123", 7)

    assert result["queue_id"] == "queue-123"
    assert result["peak_hour_utc"] == 13
    assert result["peak_hour_entries"] == 2
    assert result["period_days"] == 7


@pytest.mark.parametrize("days", [0, 91, -1, True, 7.5, "7"])
def test_get_queue_insights_rejects_invalid_period(days):
    """Verify get queue insights rejects invalid period."""
    with patch("app.modules.queues.insights_service.get_queue_analytics") as analytics:
        with pytest.raises((TypeError, ValueError)):
            get_queue_insights("queue-123", "campus-123", days)

    analytics.assert_not_called()


def test_campus_insights_aggregates_queues_and_finds_busiest():
    """Verify campus insights aggregates queues and finds busiest."""
    first = make_analytics(
        total_entries=3,
        completed_count=3,
        hourly_distribution=[0] * 10 + [2] + [0] * 13,
        average_wait_seconds=100,
        average_service_seconds=200,
        completion_rate_percent=100,
    )

    second = make_analytics(
        total_entries=5,
        completed_count=3,
        hourly_distribution=[0] * 15 + [4] + [0] * 8,
        average_wait_seconds=300,
        average_service_seconds=400,
        completion_rate_percent=60,
    )

    queues = [
        {"id": "queue-1", "name": "Library"},
        {"id": "queue-2", "name": "Cafeteria"},
    ]

    with (
        patch(
            "app.modules.queues.insights_service.list_queues",
            return_value=queues,
        ),
        patch(
            "app.modules.queues.insights_service.get_queue_analytics",
            side_effect=[first, second],
        ),
    ):
        result = get_campus_queue_insights("campus-123", 7)

    assert result["total_queues"] == 2
    assert result["total_entries"] == 8
    assert result["busiest_queue_id"] == "queue-2"
    assert result["busiest_queue_name"] == "Cafeteria"
    assert result["busiest_queue_entries"] == 5
    assert result["peak_hour_utc"] == 15
    assert result["peak_hour_entries"] == 4
    assert result["completion_rate_percent"] == 75
    assert result["average_wait_seconds"] == 225
    assert result["average_service_seconds"] == 300
    assert len(result["queues"]) == 2


def test_campus_insights_handles_no_queues():
    """Verify campus insights handles no queues."""
    with patch(
        "app.modules.queues.insights_service.list_queues",
        return_value=[],
    ):
        result = get_campus_queue_insights("campus-123", 7)

    assert result["total_queues"] == 0
    assert result["total_entries"] == 0
    assert result["busiest_queue_id"] is None
    assert result["peak_hour_utc"] is None
    assert result["average_wait_seconds"] is None
    assert result["recommendations"] == []


@pytest.mark.parametrize("days", [0, 91, -1, True, 7.5, "7"])
def test_campus_insights_rejects_invalid_period(days):
    """Verify campus insights rejects invalid period."""
    with patch("app.modules.queues.insights_service.list_queues") as queues:
        with pytest.raises((TypeError, ValueError)):
            get_campus_queue_insights("campus-123", days)

    queues.assert_not_called()
