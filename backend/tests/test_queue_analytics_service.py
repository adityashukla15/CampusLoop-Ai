"""Provide test queue analytics service functionality and tests."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.modules.queues.analytics_service import get_queue_analytics
from app.modules.queues.service import (
    QueueCampusMismatchError,
    QueueNotFoundError,
)


NOW = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)


def make_snapshot(exists=True, data=None):
    """Perform the make snapshot operation."""
    snapshot = MagicMock()
    snapshot.exists = exists
    snapshot.to_dict.return_value = data or {}
    return snapshot


@pytest.fixture
def mock_analytics_firestore():
    """Perform the mock analytics firestore operation."""
    db = MagicMock()
    queue_collection = MagicMock()
    entries_collection = MagicMock()
    queue_ref = MagicMock()

    queue_collection.document.return_value = queue_ref

    def get_collection(name):
        """Return collection."""
        if name == "queues":
            return queue_collection
        if name == "queue_entries":
            return entries_collection
        raise ValueError(f"Unexpected collection: {name}")

    db.collection.side_effect = get_collection

    queue_ref.get.return_value = make_snapshot(data={"campusId": "campus-123"})

    entries_collection.where.return_value = entries_collection
    entries_collection.stream.return_value = [
        make_snapshot(
            data={
                "joinedAt": NOW,
                "startedAt": datetime(2026, 11, 29, 10, 5, tzinfo=timezone.utc),
                "status": "COMPLETED",
                "serviceDurationSeconds": 300,
            }
        ),
        make_snapshot(
            data={
                "joinedAt": NOW,
                "status": "WAITING",
            }
        ),
    ]

    with patch(
        "app.modules.queues.analytics_service.get_firestore_client",
        return_value=db,
    ):
        yield db, queue_ref, entries_collection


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


def test_admin_can_get_queue_analytics_without_campus_filter(
    mock_analytics_firestore,
):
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
def test_get_queue_analytics_rejects_invalid_period(
    mock_analytics_firestore,
    days,
):
    """Verify get queue analytics rejects invalid period."""
    with pytest.raises(ValueError):
        get_queue_analytics("queue-123", "campus-123", days=days)
