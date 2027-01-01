"""Provide test queue ml prediction functionality and tests."""

from unittest.mock import MagicMock, patch

import pytest

from app.modules.queues.prediction_service import (
    _predict_with_approved_model,
)


@patch("app.modules.queues.prediction_service.datetime")
@patch("app.modules.queues.prediction_service.load_approved_model")
def test_approved_model_predicts_wait_minutes(mock_loader, mock_datetime):
    """Verify approved model predicts wait minutes."""
    mock_datetime.now.return_value.hour = 10
    mock_datetime.now.return_value.weekday.return_value = 2

    model = MagicMock()
    model.predict.return_value = [125.0]

    mock_loader.return_value = {"model": model}

    result = _predict_with_approved_model(
        "queue-123",
        queue_load=4,
        estimated_service_minutes=5,
    )

    assert result == 3
    model.predict.assert_called_once_with([[4, 5, 10, 2]])


@patch("app.modules.queues.prediction_service.load_approved_model")
def test_missing_model_returns_none(mock_loader):
    """Verify missing model returns none."""
    mock_loader.return_value = None

    result = _predict_with_approved_model("queue-123", 4, 5)

    assert result is None


@patch(
    "app.modules.queues.prediction_service.load_approved_model",
    side_effect=RuntimeError("artifact unavailable"),
)
def test_model_loading_failure_returns_none(mock_loader):
    """Verify model loading failure returns none."""
    result = _predict_with_approved_model("queue-123", 4, 5)

    assert result is None
    mock_loader.assert_called_once_with("queue-123")


@pytest.mark.parametrize(
    "prediction", [-10.0, float("nan"), float("inf"), float("-inf")]
)
@patch("app.modules.queues.prediction_service.load_approved_model")
def test_invalid_model_prediction_returns_none(mock_loader, prediction):
    """Verify invalid model prediction returns none."""
    model = MagicMock()
    model.predict.return_value = [prediction]
    mock_loader.return_value = {"model": model}

    result = _predict_with_approved_model("queue-123", 4, 5)

    assert result is None


@patch("app.modules.queues.prediction_service.load_approved_model")
def test_model_exception_returns_none(mock_loader):
    """Verify model exception returns none."""
    model = MagicMock()
    model.predict.side_effect = RuntimeError("Model prediction failed")
    mock_loader.return_value = {"model": model}

    result = _predict_with_approved_model("queue-123", 4, 5)

    assert result is None
