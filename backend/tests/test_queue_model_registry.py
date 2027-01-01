"""Provide test queue model registry functionality and tests."""

from concurrent.futures import ThreadPoolExecutor

import joblib
import pytest

from app.core.config import Settings, settings
from app.modules.queues import model_registry
from app.modules.queues.model_registry import (
    _get_artifact_path,
    load_approved_model,
    save_approved_model,
)
from app.modules.queues.training import FEATURE_COLUMNS


class FakeModel:
    """Represent FakeModel data and behavior."""

    def __init__(self, prediction=100.0):
        self.prediction = prediction

    def predict(self, features):
        """Predict the requested value."""
        return [self.prediction for _ in features]


def make_approved_result(queue_id="queue-123"):
    """Perform the make approved result operation."""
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
    """Verify artifact path hashes queue id."""
    first = _get_artifact_path("queue-123", tmp_path)
    second = _get_artifact_path("queue-456", tmp_path)

    assert first.parent == second.parent
    assert first.name != second.name
    assert "queue-123" not in first.name


def test_artifact_path_rejects_empty_queue_id(tmp_path):
    """Verify artifact path rejects empty queue id."""
    with pytest.raises(ValueError):
        _get_artifact_path("", tmp_path)


def test_default_artifact_directory_is_inside_backend():
    """Verify default artifact directory is inside backend."""
    artifact_dir = settings.ML_ARTIFACTS_DIR

    assert artifact_dir.name == ".artifacts"
    assert artifact_dir.parent.name == "backend"


def test_artifact_directory_can_be_configured_and_rejects_empty_value(tmp_path):
    """Verify artifact directory can be configured and rejects empty value."""
    configured = Settings(
        APP_ENV="testing",
        ML_ARTIFACTS_DIR=tmp_path,
        _env_file=None,
    )

    assert configured.ML_ARTIFACTS_DIR == tmp_path
    with pytest.raises(ValueError, match="non-empty path"):
        Settings(ML_ARTIFACTS_DIR="")


def test_save_and_load_approved_model(tmp_path):
    """Verify save and load approved model."""
    result = make_approved_result()

    artifact_path = save_approved_model(result, tmp_path)
    loaded = load_approved_model("queue-123", tmp_path)

    assert artifact_path.is_file()
    assert loaded is not None
    assert loaded["queue_id"] == "queue-123"
    assert loaded["status"] == "approved"
    assert loaded["feature_columns"] == FEATURE_COLUMNS
    assert loaded["evaluation"]["approved"] is True
    assert loaded["training_info"]["training_records"] == 24
    assert loaded["algorithm"].endswith(".FakeModel")
    assert loaded["model_version"] in artifact_path.name
    assert loaded["created_at_utc"] == loaded["trained_at_utc"]
    assert loaded["model"].predict([[1, 5, 10, 2]]) == [100.0]
    assert loaded["trained_at_utc"]


def test_saves_and_selects_immutable_model_versions(tmp_path):
    """Verify saves and selects immutable model versions."""
    first_path = save_approved_model(make_approved_result(), tmp_path)
    first = load_approved_model("queue-123", tmp_path)
    second_result = make_approved_result()
    second_result["model"] = FakeModel(250.0)
    second_path = save_approved_model(second_result, tmp_path)

    current = load_approved_model("queue-123", tmp_path)
    selected_first = load_approved_model(
        "queue-123",
        tmp_path,
        model_version=first["model_version"],
    )

    assert first_path != second_path
    assert current["model_version"] != first["model_version"]
    assert current["model"].predict([[1, 5, 10, 2]]) == [250.0]
    assert selected_first["model_version"] == first["model_version"]
    assert selected_first["model"].predict([[1, 5, 10, 2]]) == [100.0]
    assert load_approved_model("queue-123", tmp_path, model_version="unknown") is None
    assert load_approved_model("queue-123", tmp_path, model_version="") is None


def test_save_rejects_unapproved_model(tmp_path):
    """Verify save rejects unapproved model."""
    result = make_approved_result()
    result["status"] = "rejected"

    with pytest.raises(ValueError):
        save_approved_model(result, tmp_path)


def test_save_rejects_missing_model(tmp_path):
    """Verify save rejects missing model."""
    result = make_approved_result()
    result["model"] = None

    with pytest.raises(ValueError):
        save_approved_model(result, tmp_path)


def test_load_returns_none_when_artifact_is_missing(tmp_path):
    """Verify load returns none when artifact is missing."""
    assert load_approved_model("missing-queue", tmp_path) is None


def test_load_returns_none_for_corrupted_artifact(tmp_path):
    """Verify load returns none for corrupted artifact."""
    artifact_path = _get_artifact_path("queue-123", tmp_path)
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_path.write_text("not a valid joblib artifact", encoding="utf-8")

    assert load_approved_model("queue-123", tmp_path) is None


def test_load_rejects_artifact_that_fails_checksum_validation(tmp_path):
    """Verify load rejects artifact that fails checksum validation."""
    artifact_path = save_approved_model(make_approved_result(), tmp_path)
    artifact_path.write_bytes(b"corrupted after save")

    assert load_approved_model("queue-123", tmp_path) is None


def test_load_returns_none_for_corrupted_manifest(tmp_path):
    """Verify load returns none for corrupted manifest."""
    save_approved_model(make_approved_result(), tmp_path)
    manifest_path = tmp_path / (
        f"{_get_artifact_path('queue-123', tmp_path).stem}.json"
    )
    manifest_path.write_text("{invalid json", encoding="utf-8")

    assert load_approved_model("queue-123", tmp_path) is None


def test_load_rechecks_artifact_integrity_after_cache_hit(tmp_path):
    """Verify load rechecks artifact integrity after cache hit."""
    artifact_path = save_approved_model(make_approved_result(), tmp_path)

    assert load_approved_model("queue-123", tmp_path) is not None
    artifact_path.unlink()

    assert load_approved_model("queue-123", tmp_path) is None


def test_load_supports_existing_legacy_artifact(tmp_path):
    """Verify load supports existing legacy artifact."""
    legacy_path = _get_artifact_path("queue-123", tmp_path)
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "status": "approved",
            "queue_id": "queue-123",
            "model": FakeModel(),
            "feature_columns": FEATURE_COLUMNS.copy(),
            "trained_at_utc": "2026-01-01T00:00:00+00:00",
        },
        legacy_path,
    )

    loaded = load_approved_model("queue-123", tmp_path)

    assert loaded is not None
    assert loaded["model"].predict([[1, 5, 10, 2]]) == [100.0]


def test_legacy_artifact_is_integrity_checked_after_migration(tmp_path):
    """Verify legacy artifact is integrity checked after migration."""
    legacy_path = _get_artifact_path("queue-123", tmp_path)
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "status": "approved",
            "queue_id": "queue-123",
            "model": FakeModel(),
            "feature_columns": FEATURE_COLUMNS.copy(),
        },
        legacy_path,
    )

    assert load_approved_model("queue-123", tmp_path) is not None
    legacy_path.write_bytes(b"corrupted after migration")

    assert load_approved_model("queue-123", tmp_path) is None


def test_new_version_keeps_legacy_artifact_selectable(tmp_path):
    """Verify new version keeps legacy artifact selectable."""
    legacy_path = _get_artifact_path("queue-123", tmp_path)
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "status": "approved",
            "queue_id": "queue-123",
            "model": FakeModel(75.0),
            "feature_columns": FEATURE_COLUMNS.copy(),
        },
        legacy_path,
    )

    save_approved_model(make_approved_result(), tmp_path)
    legacy = load_approved_model("queue-123", tmp_path, model_version="legacy")

    assert legacy is not None
    assert legacy["model"].predict([[1, 5, 10, 2]]) == [75.0]


def test_failed_manifest_publish_preserves_current_version(tmp_path, monkeypatch):
    """Verify failed manifest publish preserves current version."""
    first_path = save_approved_model(make_approved_result(), tmp_path)
    first = load_approved_model("queue-123", tmp_path)

    def fail_manifest_write(_path, _contents):
        """Perform the fail manifest write operation."""
        raise OSError("manifest write failed")

    monkeypatch.setattr(
        model_registry,
        "_write_json_atomically",
        fail_manifest_write,
    )
    with pytest.raises(OSError, match="manifest write failed"):
        save_approved_model(make_approved_result(), tmp_path)

    current = load_approved_model("queue-123", tmp_path)

    assert current["model_version"] == first["model_version"]
    assert first_path.is_file()
    assert len(list(tmp_path.glob("queue_wait_*.joblib"))) == 1


def test_concurrent_saves_keep_all_versions_selectable(tmp_path):
    """Verify concurrent saves keep all versions selectable."""
    results = [
        make_approved_result(),
        make_approved_result(),
    ]
    results[1]["model"] = FakeModel(200.0)

    with ThreadPoolExecutor(max_workers=2) as executor:
        paths = list(
            executor.map(
                lambda result: save_approved_model(result, tmp_path),
                results,
            )
        )

    versions = [
        load_approved_model(
            "queue-123",
            tmp_path,
            model_version=path.stem.split("_")[-1],
        )
        for path in paths
    ]

    assert all(version is not None for version in versions)
    assert len({version["model_version"] for version in versions}) == 2


def test_load_rejects_artifact_with_mismatched_queue_id(tmp_path):
    """Verify load rejects artifact with mismatched queue id."""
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
    """Verify load rejects artifact with wrong feature columns."""
    result = make_approved_result()
    artifact_path = save_approved_model(result, tmp_path)

    artifact = joblib.load(artifact_path)
    artifact["feature_columns"] = ["unexpected_feature"]
    joblib.dump(artifact, artifact_path)

    assert load_approved_model("queue-123", tmp_path) is None
