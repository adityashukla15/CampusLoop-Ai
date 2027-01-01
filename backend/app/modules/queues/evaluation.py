"""Provide evaluation application functionality."""

from math import sqrt

from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


def evaluate_wait_time_model(
    model,
    test_features,
    actual_wait_seconds,
    baseline_predictions,
) -> dict:
    """
    Evaluate an ML model against the existing baseline prediction.

    The model is approved only when its MAE is strictly lower
    than the baseline MAE.
    """
    if len(test_features) == 0:
        raise ValueError("Evaluation dataset cannot be empty.")

    if len(test_features) != len(actual_wait_seconds):
        raise ValueError("Test features and targets must have equal lengths.")

    if len(actual_wait_seconds) != len(baseline_predictions):
        raise ValueError("Baseline predictions and targets must have equal lengths.")

    predictions = model.predict(test_features)

    ml_mae = float(mean_absolute_error(actual_wait_seconds, predictions))
    ml_rmse = float(sqrt(mean_squared_error(actual_wait_seconds, predictions)))

    baseline_mae = float(mean_absolute_error(actual_wait_seconds, baseline_predictions))

    r2 = (
        float(r2_score(actual_wait_seconds, predictions))
        if len(actual_wait_seconds) >= 2
        else None
    )

    return {
        "mae_seconds": ml_mae,
        "rmse_seconds": ml_rmse,
        "r2_score": r2,
        "baseline_mae_seconds": baseline_mae,
        "approved": ml_mae < baseline_mae,
    }
