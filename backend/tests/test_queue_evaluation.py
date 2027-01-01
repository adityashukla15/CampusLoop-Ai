"""Provide test queue evaluation functionality and tests."""

import pytest

from app.modules.queues.evaluation import evaluate_wait_time_model


class FakeModel:
    """Represent FakeModel data and behavior."""

    def __init__(self, predictions):
        self.predictions = predictions

    def predict(self, _features):
        """Predict the requested value."""
        return self.predictions


def test_evaluation_approves_model_better_than_baseline():
    """Verify evaluation approves model better than baseline."""
    model = FakeModel([100, 200, 300])

    result = evaluate_wait_time_model(
        model,
        [[1], [2], [3]],
        [110, 190, 310],
        [200, 300, 400],
    )

    assert result["approved"] is True
    assert result["mae_seconds"] == pytest.approx(10)
    assert result["baseline_mae_seconds"] == pytest.approx(96.6666666667)
    assert result["rmse_seconds"] == pytest.approx(10)
    assert result["r2_score"] is not None


def test_evaluation_rejects_model_worse_than_baseline():
    """Verify evaluation rejects model worse than baseline."""
    model = FakeModel([300, 400, 500])

    result = evaluate_wait_time_model(
        model,
        [[1], [2], [3]],
        [100, 200, 300],
        [110, 210, 310],
    )

    assert result["approved"] is False
    assert result["mae_seconds"] > result["baseline_mae_seconds"]


def test_evaluation_rejects_model_with_equal_baseline_mae():
    """Verify evaluation rejects model with equal baseline mae."""
    model = FakeModel([110, 190])

    result = evaluate_wait_time_model(
        model,
        [[1], [2]],
        [100, 200],
        [110, 190],
    )

    assert result["approved"] is False


def test_evaluation_supports_single_test_record():
    """Verify evaluation supports single test record."""
    model = FakeModel([100])

    result = evaluate_wait_time_model(
        model,
        [[1]],
        [110],
        [200],
    )

    assert result["approved"] is True
    assert result["r2_score"] is None


def test_evaluation_rejects_empty_dataset():
    """Verify evaluation rejects empty dataset."""
    model = FakeModel([])

    with pytest.raises(ValueError, match="cannot be empty"):
        evaluate_wait_time_model(model, [], [], [])


def test_evaluation_rejects_mismatched_feature_count():
    """Verify evaluation rejects mismatched feature count."""
    model = FakeModel([100])

    with pytest.raises(ValueError, match="equal lengths"):
        evaluate_wait_time_model(
            model,
            [[1], [2]],
            [100],
            [200],
        )


def test_evaluation_rejects_mismatched_baseline_count():
    """Verify evaluation rejects mismatched baseline count."""
    model = FakeModel([110, 190])

    with pytest.raises(ValueError, match="equal lengths"):
        evaluate_wait_time_model(
            model,
            [[1], [2]],
            [100, 200],
            [300],
        )
