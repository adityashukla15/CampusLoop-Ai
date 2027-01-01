"""Provide test queue prediction service functionality and tests."""

from functools import partial
from unittest.mock import MagicMock, patch

import pytest

from app.modules.queues.prediction_service import get_queue_status
from app.modules.queues.entry_schemas import PredictionSource
from app.modules.queues.service import (
    QueueCampusMismatchError,
    QueueNotFoundError,
)
from firestore_test_support import make_snapshot as _make_snapshot
from firestore_test_support import mock_queue_firestore

make_snapshot = partial(_make_snapshot, document_id="queue-123")


@pytest.fixture(name="mock_prediction_firestore")
def _mock_prediction_firestore_fixture():
    """Perform the mock prediction firestore operation."""
    with mock_queue_firestore(
        "app.modules.queues.prediction_service.get_firestore_client",
        {
            "campusId": "campus-123",
            "estimatedServiceMinutes": 5,
            "isActive": True,
            "isPaused": False,
        },
        [],
    ) as firestore:
        yield firestore


def test_get_queue_status_with_waiting_and_serving_entries(
    mock_prediction_firestore,
):
    """Verify get queue status with waiting and serving entries."""
    _, _, entries_collection = mock_prediction_firestore

    waiting_query = MagicMock()
    serving_query = MagicMock()

    entries_collection.where.side_effect = [
        entries_collection,
        waiting_query,
        serving_query,
    ]

    waiting_query.stream.return_value = [
        make_snapshot(data={"tokenNumber": 3}),
        make_snapshot(data={"tokenNumber": 4}),
        make_snapshot(data={"tokenNumber": 5}),
    ]

    serving_query.stream.return_value = [
        make_snapshot(data={"tokenNumber": 2}),
    ]

    result = get_queue_status("queue-123", "campus-123")

    assert result == {
        "queue_id": "queue-123",
        "waiting_count": 3,
        "serving_token_number": 2,
        "estimated_wait_minutes": 20,
        "prediction_source": PredictionSource.FALLBACK,
        "is_paused": False,
        "is_active": True,
    }


@pytest.mark.usefixtures("mock_prediction_firestore")
def test_get_queue_status_with_empty_queue():
    """Verify get queue status with empty queue."""
    result = get_queue_status("queue-123", "campus-123")

    assert result["waiting_count"] == 0
    assert result["serving_token_number"] is None
    assert result["estimated_wait_minutes"] == 0
    assert result["prediction_source"] == PredictionSource.FALLBACK


def test_get_queue_status_rejects_missing_queue(
    mock_prediction_firestore,
):
    """Verify get queue status rejects missing queue."""
    _, queue_ref, _ = mock_prediction_firestore
    queue_ref.get.return_value = make_snapshot(exists=False)

    with pytest.raises(QueueNotFoundError):
        get_queue_status("missing-queue", "campus-123")


@pytest.mark.usefixtures("mock_prediction_firestore")
def test_get_queue_status_rejects_different_campus():
    """Verify get queue status rejects different campus."""
    with pytest.raises(QueueCampusMismatchError):
        get_queue_status("queue-123", "another-campus")


@pytest.mark.usefixtures("mock_prediction_firestore")
def test_get_queue_status_allows_admin_without_campus_filter():
    """Verify get queue status allows admin without campus filter."""
    result = get_queue_status("queue-123", campus_id=None)

    assert result["queue_id"] == "queue-123"


def test_get_queue_status_uses_default_service_time(
    mock_prediction_firestore,
):
    """Verify get queue status uses default service time."""
    _, queue_ref, _ = mock_prediction_firestore
    queue_ref.get.return_value = make_snapshot(
        data={
            "campusId": "campus-123",
            "isActive": True,
            "isPaused": True,
        }
    )

    result = get_queue_status("queue-123", "campus-123")

    assert result["estimated_wait_minutes"] == 0
    assert result["is_paused"] is True


@patch("app.modules.queues.prediction_service._predict_with_approved_model")
@pytest.mark.usefixtures("mock_prediction_firestore")
def test_get_queue_status_uses_ml_prediction(mock_ml_prediction):
    """Verify get queue status uses ml prediction."""
    mock_ml_prediction.return_value = 3

    result = get_queue_status("queue-123", "campus-123")

    assert result["estimated_wait_minutes"] == 3
    assert result["prediction_source"] == PredictionSource.ML
    mock_ml_prediction.assert_called_once_with(
        queue_id="queue-123",
        queue_load=0,
        estimated_service_minutes=5,
    )


@patch("app.modules.queues.prediction_service._predict_with_approved_model")
@pytest.mark.usefixtures("mock_prediction_firestore")
def test_get_queue_status_falls_back_when_ml_unavailable(mock_ml_prediction):
    """Verify get queue status falls back when ml unavailable."""
    mock_ml_prediction.return_value = None

    result = get_queue_status("queue-123", "campus-123")

    assert result["estimated_wait_minutes"] == 0
    assert result["prediction_source"] == PredictionSource.FALLBACK


@patch("app.modules.queues.prediction_service._predict_with_approved_model")
def test_get_queue_status_uses_ml_with_active_queue_entries(
    mock_ml_prediction,
    mock_prediction_firestore,
):
    """Verify get queue status uses ml with active queue entries."""
    _, _, entries_collection = mock_prediction_firestore

    waiting_query = MagicMock()
    serving_query = MagicMock()

    entries_collection.where.side_effect = [
        entries_collection,
        waiting_query,
        serving_query,
    ]

    waiting_query.stream.return_value = [
        make_snapshot(data={"tokenNumber": 3}),
        make_snapshot(data={"tokenNumber": 4}),
    ]

    serving_query.stream.return_value = [
        make_snapshot(data={"tokenNumber": 2}),
    ]

    mock_ml_prediction.return_value = 8

    result = get_queue_status("queue-123", "campus-123")

    assert result["waiting_count"] == 2
    assert result["serving_token_number"] == 2
    assert result["estimated_wait_minutes"] == 8
    assert result["prediction_source"] == PredictionSource.ML

    mock_ml_prediction.assert_called_once_with(
        queue_id="queue-123",
        queue_load=3,
        estimated_service_minutes=5,
    )
