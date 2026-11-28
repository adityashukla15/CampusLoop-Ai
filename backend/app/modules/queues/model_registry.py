import hashlib
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib

from app.modules.queues.training import FEATURE_COLUMNS


def _get_artifact_path(
    queue_id: str,
    artifact_dir: Path | None = None,
) -> Path:
    if not isinstance(queue_id, str) or not queue_id.strip():
        raise ValueError("Queue ID must be a non-empty string.")

    if artifact_dir is None:
        artifact_dir = Path(__file__).resolve().parents[3] / ".artifacts"

    queue_hash = hashlib.sha256(queue_id.encode("utf-8")).hexdigest()

    return Path(artifact_dir) / f"queue_wait_{queue_hash}.joblib"


def save_approved_model(
    training_result: dict[str, Any],
    artifact_dir: Path | None = None,
) -> Path:
    """Persist an approved model using an atomic file replacement."""

    if training_result.get("status") != "approved":
        raise ValueError("Only approved models can be saved.")

    queue_id = training_result.get("queue_id")
    model = training_result.get("model")

    if not isinstance(queue_id, str) or not queue_id.strip():
        raise ValueError("Training result must contain a valid queue ID.")

    if model is None or not callable(getattr(model, "predict", None)):
        raise ValueError("Training result must contain a valid model.")

    artifact_path = _get_artifact_path(queue_id, artifact_dir)
    artifact_path.parent.mkdir(parents=True, exist_ok=True)

    artifact = {
        "status": "approved",
        "queue_id": queue_id,
        "model": model,
        "feature_columns": FEATURE_COLUMNS.copy(),
        "evaluation": training_result.get("evaluation", {}),
        "total_records": training_result.get("total_records"),
        "training_records": training_result.get("training_records"),
        "testing_records": training_result.get("testing_records"),
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            prefix="queue_wait_",
            suffix=".tmp",
            dir=artifact_path.parent,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

        joblib.dump(artifact, temporary_path)
        temporary_path.replace(artifact_path)

    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise

    return artifact_path


def load_approved_model(
    queue_id: str,
    artifact_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Load a matching approved model, returning None if unavailable."""

    artifact_path = _get_artifact_path(queue_id, artifact_dir)

    if not artifact_path.is_file():
        return None

    try:
        artifact = joblib.load(artifact_path)

        if not isinstance(artifact, dict):
            return None

        if artifact.get("status") != "approved":
            return None

        if artifact.get("queue_id") != queue_id:
            return None

        if artifact.get("feature_columns") != FEATURE_COLUMNS:
            return None

        model = artifact.get("model")

        if model is None or not callable(getattr(model, "predict", None)):
            return None

        return artifact

    except Exception:
        return None
