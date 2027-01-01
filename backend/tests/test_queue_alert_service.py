"""Provide test queue alert service functionality and tests."""

from unittest.mock import MagicMock

import pytest

from app.modules.queues import alert_service
from app.modules.queues.entry_schemas import PredictionSource


def setup_alert_dependencies(
    monkeypatch,
    *,
    estimated_wait=35,
    active_count=5,
    max_capacity=10,
    waiting_entries=None,
):
    """Perform the setup alert dependencies operation."""
    queue = {
        "id": "queue-123",
        "campus_id": "campus-123",
        "name": "Library Help Desk",
        "max_capacity": max_capacity,
    }

    live_status = {
        "queue_id": "queue-123",
        "waiting_count": len(waiting_entries or []),
        "serving_token_number": 2,
        "estimated_wait_minutes": estimated_wait,
        "prediction_source": PredictionSource.ML,
        "is_paused": False,
        "is_active": True,
    }

    monkeypatch.setattr(
        alert_service,
        "get_queue",
        lambda queue_id: queue,
    )
    monkeypatch.setattr(
        alert_service,
        "get_queue_status",
        lambda **kwargs: live_status,
    )

    counter_snapshot = MagicMock()
    counter_snapshot.exists = True
    counter_snapshot.to_dict.return_value = {
        "activeCount": active_count,
    }

    counter_document = MagicMock()
    counter_document.get.return_value = counter_snapshot

    counter_collection = MagicMock()
    counter_collection.document.return_value = counter_document

    entry_snapshots = []

    for entry_data in waiting_entries or []:
        snapshot = MagicMock()
        snapshot.to_dict.return_value = entry_data
        entry_snapshots.append(snapshot)

    entries_collection = MagicMock()
    entries_collection.where.return_value = entries_collection
    entries_collection.stream.return_value = entry_snapshots

    db = MagicMock()

    def get_collection(name):
        """Return collection."""
        if name == alert_service.QUEUE_COUNTERS_COLLECTION:
            return counter_collection
        return entries_collection

    db.collection.side_effect = get_collection

    monkeypatch.setattr(
        alert_service,
        "get_firestore_client",
        lambda: db,
    )

    notification_calls = []

    def fake_create_notification(notification_data):
        """Perform the fake create notification operation."""
        notification_calls.append(notification_data)
        return {"id": "notification-123"}

    monkeypatch.setattr(
        alert_service,
        "create_notification_safely",
        fake_create_notification,
    )

    monkeypatch.setattr(
        alert_service,
        "get_queue_insights",
        lambda **kwargs: {
            "average_wait_seconds": 420.0,
            "recommendations": ["Consider adding another staff member."],
        },
    )

    return notification_calls


def test_delay_alert_targets_only_waiting_students(monkeypatch):
    """Verify delay alert targets only waiting students."""
    notifications = setup_alert_dependencies(
        monkeypatch,
        estimated_wait=35,
        waiting_entries=[
            {"studentUid": "student-1"},
            {"studentUid": "student-2"},
            {"studentUid": "student-1"},
        ],
    )

    result = alert_service.evaluate_queue_alerts(
        queue_id="queue-123",
        campus_id="campus-123",
        delay_threshold_minutes=30,
    )

    assert result.triggered_alerts == ["QUEUE_DELAYED"]
    assert result.prediction_source == PredictionSource.ML
    assert result.recipients_targeted == 2
    assert len(notifications) == 2

    assert {notification.user_id for notification in notifications} == {
        "student-1",
        "student-2",
    }

    assert all(
        notification.type.value == "QUEUE_DELAYED" for notification in notifications
    )


def test_overload_alert_uses_capacity_utilization(monkeypatch):
    """Verify overload alert uses capacity utilization."""
    notifications = setup_alert_dependencies(
        monkeypatch,
        estimated_wait=5,
        active_count=8,
        max_capacity=10,
        waiting_entries=[
            {"studentUid": "student-1"},
        ],
    )

    result = alert_service.evaluate_queue_alerts(
        queue_id="queue-123",
        campus_id="campus-123",
        overload_threshold_percent=80,
    )

    assert result.triggered_alerts == ["QUEUE_OVERLOADED"]
    assert result.capacity_utilization_percent == 80
    assert len(notifications) == 1
    assert notifications[0].type.value == "QUEUE_OVERLOADED"


def test_no_alert_when_thresholds_are_not_reached(monkeypatch):
    """Verify no alert when thresholds are not reached."""
    notifications = setup_alert_dependencies(
        monkeypatch,
        estimated_wait=10,
        active_count=2,
        max_capacity=10,
        waiting_entries=[
            {"studentUid": "student-1"},
        ],
    )

    result = alert_service.evaluate_queue_alerts(
        queue_id="queue-123",
        campus_id="campus-123",
        delay_threshold_minutes=30,
        overload_threshold_percent=80,
    )

    assert result.triggered_alerts == []
    assert result.notifications_processed == 0
    assert notifications == []


def test_no_overload_alert_when_capacity_is_unlimited(monkeypatch):
    """Verify no overload alert when capacity is unlimited."""
    notifications = setup_alert_dependencies(
        monkeypatch,
        estimated_wait=5,
        active_count=100,
        max_capacity=None,
        waiting_entries=[
            {"studentUid": "student-1"},
        ],
    )

    result = alert_service.evaluate_queue_alerts(
        queue_id="queue-123",
        campus_id="campus-123",
        overload_threshold_percent=80,
    )

    assert result.capacity_utilization_percent is None
    assert "QUEUE_OVERLOADED" not in result.triggered_alerts
    assert notifications == []


def test_historical_insights_are_included(monkeypatch):
    """Verify historical insights are included."""
    setup_alert_dependencies(monkeypatch)

    result = alert_service.evaluate_queue_alerts(
        queue_id="queue-123",
        campus_id="campus-123",
    )

    assert result.historical_average_wait_seconds == 420.0
    assert result.historical_recommendations == [
        "Consider adding another staff member."
    ]


def test_historical_insights_failure_does_not_break_evaluation(
    monkeypatch,
):
    """Verify historical insights failure does not break evaluation."""
    setup_alert_dependencies(monkeypatch)

    def fail_to_get_insights(**kwargs):
        """Perform the fail to get insights operation."""
        raise RuntimeError("Analytics temporarily unavailable")

    monkeypatch.setattr(
        alert_service,
        "get_queue_insights",
        fail_to_get_insights,
    )

    result = alert_service.evaluate_queue_alerts(
        queue_id="queue-123",
        campus_id="campus-123",
    )

    assert result.queue_id == "queue-123"
    assert result.historical_average_wait_seconds is None
    assert result.historical_recommendations == []


@pytest.mark.parametrize(
    "delay_threshold, overload_threshold",
    [
        (0, 80),
        (30, 0),
        (30, 101),
    ],
)
def test_invalid_thresholds_are_rejected(
    monkeypatch,
    delay_threshold,
    overload_threshold,
):
    """Verify invalid thresholds are rejected."""
    setup_alert_dependencies(monkeypatch)

    with pytest.raises(ValueError):
        alert_service.evaluate_queue_alerts(
            queue_id="queue-123",
            delay_threshold_minutes=delay_threshold,
            overload_threshold_percent=overload_threshold,
        )


def test_missing_queue_is_rejected(monkeypatch):
    """Verify missing queue is rejected."""
    setup_alert_dependencies(monkeypatch)

    monkeypatch.setattr(
        alert_service,
        "get_queue",
        lambda queue_id: None,
    )

    with pytest.raises(ValueError, match="Queue does not exist"):
        alert_service.evaluate_queue_alerts(
            queue_id="missing-queue",
        )


def test_campus_mismatch_is_rejected(monkeypatch):
    """Verify campus mismatch is rejected."""
    setup_alert_dependencies(monkeypatch)

    with pytest.raises(PermissionError):
        alert_service.evaluate_queue_alerts(
            queue_id="queue-123",
            campus_id="another-campus",
        )
