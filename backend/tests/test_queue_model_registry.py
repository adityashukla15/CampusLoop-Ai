import joblib
import pytest

from app.modules.queues.model_registry import (
    _get_artifact_path,
    load_approved_model,
    save_approved_model,
)
from app.modules.queues.training import FEATURE_COLUMNS


class FakeModel:
    def predict(self, features):
        return [100.0 for _ in features]


def make_approved_result(queue_id="queue-123"):
    return {
        "status": "approved",
        "queue_id": queue_id,
        "model": FakeModel(),
        "evaluation": {
            "mae_seconds": 50.0,
            "rmse_seconds": 60.0,
            "r2_score": 0.8,
            "baseline_mae_seconds": 100.0,
            "approved": True,
        },
        "total_records": 30,
        "training_records": 24,
        "testing_records": 6,
    }


def test_artifact_path_hashes_queue_id(tmp_path):
    first = _get_artifact_path("queue-123", tmp_path)
    second = _get_artifact_path("queue-456", tmp_path)

    assert first.parent == second.parent
    assert first.name != second.name
    assert "queue-123" not in first.name


def test_artifact_path_rejects_empty_queue_id(tmp_path):
    with pytest.raises(ValueError):
        _get_artifact_path("", tmp_path)


def test_save_and_load_approved_model(tmp_path):
    result = make_approved_result()

    artifact_path = save_approved_model(result, tmp_path)
    loaded = load_approved_model("queue-123", tmp_path)

    assert artifact_path.is_file()
    assert loaded is not None
    assert loaded["queue_id"] == "queue-123"
    assert loaded["status"] == "approved"
    assert loaded["feature_columns"] == FEATURE_COLUMNS
    assert loaded["evaluation"]["approved"] is True
    assert loaded["model"].predict([[1, 5, 10, 2]]) == [100.0]
    assert loaded["trained_at_utc"]


def test_save_rejects_unapproved_model(tmp_path):
    result = make_approved_result()
    result["status"] = "rejected"

    with pytest.raises(ValueError):
        save_approved_model(result, tmp_path)


def test_save_rejects_missing_model(tmp_path):
    result = make_approved_result()
    result["model"] = None

    with pytest.raises(ValueError):
        save_approved_model(result, tmp_path)


def test_load_returns_none_when_artifact_is_missing(tmp_path):
    assert load_approved_model("missing-queue", tmp_path) is None


def test_load_returns_none_for_corrupted_artifact(tmp_path):
    artifact_path = _get_artifact_path("queue-123", tmp_path)
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_path.write_text("not a valid joblib artifact", encoding="utf-8")

    assert load_approved_model("queue-123", tmp_path) is None


def test_load_rejects_artifact_with_mismatched_queue_id(tmp_path):
    artifact_path = _get_artifact_path("queue-123", tmp_path)
    artifact_path.parent.mkdir(parents=True, exist_ok=True)

    artifact = {
        "status": "approved",
        "queue_id": "another-queue",
        "model": FakeModel(),
        "feature_columns": FEATURE_COLUMNS.copy(),
    }

    joblib.dump(artifact, artifact_path)

    assert load_approved_model("queue-123", tmp_path) is None


def test_load_rejects_artifact_with_wrong_feature_columns(tmp_path):
    result = make_approved_result()
    artifact_path = save_approved_model(result, tmp_path)

    artifact = joblib.load(artifact_path)
    artifact["feature_columns"] = ["unexpected_feature"]
    joblib.dump(artifact, artifact_path)

    assert load_approved_model("queue-123", tmp_path) is None
