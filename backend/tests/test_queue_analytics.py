"""Provide test queue analytics functionality and tests."""

from datetime import datetime, timezone

import pytest

from app.modules.queues.analytics_service import aggregate_queue_analytics


NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def test_aggregates_queue_counts_and_durations():
    """Verify aggregates queue counts and durations."""
    entries = [
        {
            "joinedAt": datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc),
            "startedAt": datetime(2026, 11, 29, 8, 10, tzinfo=timezone.utc),
            "status": "COMPLETED",
            "serviceDurationSeconds": 300,
        },
        {
            "joinedAt": datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc),
            "startedAt": datetime(2026, 11, 29, 9, 5, tzinfo=timezone.utc),
            "status": "COMPLETED",
            "serviceDurationSeconds": 600,
        },
        {
            "joinedAt": datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc),
            "status": "CANCELLED",
        },
        {
            "joinedAt": datetime(2026, 11, 29, 11, 0, tzinfo=timezone.utc),
            "status": "WAITING",
        },
        {
            "joinedAt": datetime(2026, 11, 29, 11, 30, tzinfo=timezone.utc),
            "status": "SERVING",
        },
    ]

    result = aggregate_queue_analytics(entries, days=1, now=NOW)

    assert result["total_entries"] == 5
    assert result["completed_count"] == 2
    assert result["cancelled_count"] == 1
    assert result["waiting_count"] == 1
    assert result["serving_count"] == 1
    assert result["average_wait_seconds"] == 450
    assert result["average_service_seconds"] == 450
    assert result["completion_rate_percent"] == 40
    assert result["hourly_distribution"][8] == 1
    assert result["hourly_distribution"][9] == 1
    assert result["hourly_distribution"][10] == 1
    assert result["hourly_distribution"][11] == 2
    assert len(result["daily_stats"]) == 1
    assert result["daily_stats"][0]["date"] == "2026-11-29"


def test_excludes_entries_outside_calendar_date_window():
    """Verify excludes entries outside calendar date window."""
    entries = [
        {
            "joinedAt": datetime(2026, 11, 27, 23, 59, tzinfo=timezone.utc),
            "status": "COMPLETED",
            "serviceDurationSeconds": 100,
        },
        {
            "joinedAt": datetime(2026, 11, 28, 0, 0, tzinfo=timezone.utc),
            "status": "COMPLETED",
            "serviceDurationSeconds": 200,
        },
        {
            "joinedAt": datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
            "status": "WAITING",
        },
    ]

    result = aggregate_queue_analytics(entries, days=2, now=NOW)

    assert result["total_entries"] == 2
    assert result["completed_count"] == 1
    assert result["waiting_count"] == 1
    assert [day["date"] for day in result["daily_stats"]] == [
        "2026-11-28",
        "2026-11-29",
    ]


def test_handles_naive_utc_timestamps():
    """Verify handles naive utc timestamps."""
    entries = [
        {
            "joinedAt": datetime(2026, 11, 29, 8, 0),
            "startedAt": datetime(2026, 11, 29, 8, 2),
            "status": "COMPLETED",
            "serviceDurationSeconds": 120,
        }
    ]

    result = aggregate_queue_analytics(entries, days=1, now=NOW)

    assert result["total_entries"] == 1
    assert result["average_wait_seconds"] == 120
    assert result["average_service_seconds"] == 120


def test_ignores_missing_or_invalid_timestamps():
    """Verify ignores missing or invalid timestamps."""
    entries = [
        {"status": "COMPLETED", "serviceDurationSeconds": 100},
        {
            "joinedAt": "not-a-timestamp",
            "status": "WAITING",
        },
        {
            "joinedAt": datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc),
            "startedAt": datetime(2026, 11, 29, 7, 0, tzinfo=timezone.utc),
            "status": "COMPLETED",
            "serviceDurationSeconds": None,
        },
    ]

    result = aggregate_queue_analytics(entries, days=1, now=NOW)

    assert result["total_entries"] == 1
    assert result["average_wait_seconds"] is None
    assert result["average_service_seconds"] is None


def test_empty_history_returns_zero_counts_and_empty_averages():
    """Verify empty history returns zero counts and empty averages."""
    result = aggregate_queue_analytics([], days=7, now=NOW)

    assert result["total_entries"] == 0
    assert result["completion_rate_percent"] == 0
    assert result["average_wait_seconds"] is None
    assert result["average_service_seconds"] is None
    assert result["hourly_distribution"] == [0] * 24
    assert len(result["daily_stats"]) == 7


@pytest.mark.parametrize("days", [0, 91, -1])
def test_rejects_days_outside_supported_range(days):
    """Verify rejects days outside supported range."""
    with pytest.raises(ValueError):
        aggregate_queue_analytics([], days=days, now=NOW)


def test_rejects_boolean_days():
    """Verify rejects boolean days."""
    with pytest.raises(TypeError):
        aggregate_queue_analytics([], days=True, now=NOW)
