"""Provide test queue analytics service functionality and tests."""

from datetime import datetime, timezone

import pytest

from app.modules.queues.analytics_service import get_queue_analytics
from app.modules.queues.service import (
    QueueCampusMismatchError,
    QueueNotFoundError,
)
from firestore_test_support import make_snapshot, mock_queue_firestore


NOW = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)


@pytest.fixture(name="mock_analytics_firestore")
def _mock_analytics_firestore_fixture():
    """Perform the mock analytics firestore operation."""
    entries = [
        make_snapshot(
            data={
                "joinedAt": NOW,
                "startedAt": datetime(2026, 11, 29, 10, 5, tzinfo=timezone.utc),
                "status": "COMPLETED",
                "serviceDurationSeconds": 300,
            }
        ),
        make_snapshot(data={"joinedAt": NOW, "status": "WAITING"}),
    ]
    with mock_queue_firestore(
        "app.modules.queues.analytics_service.get_firestore_client",
        {"campusId": "campus-123"},
        entries,
    ) as firestore:
        yield firestore


def test_get_queue_analytics_returns_campus_history(
    mock_analytics_firestore,
):
    """Verify get queue analytics returns campus history."""
    _, _, entries_collection = mock_analytics_firestore

    result = get_queue_analytics(
        queue_id="queue-123",
        campus_id="campus-123",
        days=7,
        now=NOW,
    )

    assert result["queue_id"] == "queue-123"
    assert result["campus_id"] == "campus-123"
    assert result["period_days"] == 7
    assert result["total_entries"] == 2
    assert result["completed_count"] == 1
    assert result["waiting_count"] == 1
    assert result["average_wait_seconds"] == 300
    assert result["average_service_seconds"] == 300

    entries_collection.where.assert_called_once_with("queueId", "==", "queue-123")


def test_get_queue_analytics_rejects_missing_queue(
    mock_analytics_firestore,
):
    """Verify get queue analytics rejects missing queue."""
    _, queue_ref, entries_collection = mock_analytics_firestore
    queue_ref.get.return_value = make_snapshot(exists=False)

    with pytest.raises(QueueNotFoundError):
        get_queue_analytics("missing-queue", "campus-123")

    entries_collection.stream.assert_not_called()


def test_get_queue_analytics_rejects_different_campus(
    mock_analytics_firestore,
):
    """Verify get queue analytics rejects different campus."""
    _, _, entries_collection = mock_analytics_firestore

    with pytest.raises(QueueCampusMismatchError):
        get_queue_analytics("queue-123", "another-campus")

    entries_collection.stream.assert_not_called()


@pytest.mark.usefixtures("mock_analytics_firestore")
def test_admin_can_get_queue_analytics_without_campus_filter():
    """Verify admin can get queue analytics without campus filter."""
    result = get_queue_analytics(
        queue_id="queue-123",
        campus_id=None,
        days=7,
        now=NOW,
    )

    assert result["queue_id"] == "queue-123"
    assert result["campus_id"] == "campus-123"
    assert result["total_entries"] == 2


@pytest.mark.parametrize("days", [0, 91, -1])
@pytest.mark.usefixtures("mock_analytics_firestore")
def test_get_queue_analytics_rejects_invalid_period(days):
    """Verify get queue analytics rejects invalid period."""
    with pytest.raises(ValueError):
        get_queue_analytics("queue-123", "campus-123", days=days)
