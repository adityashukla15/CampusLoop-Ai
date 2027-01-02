"""Provide model registry application functionality."""

import hashlib
import importlib
import json
import os
import pickle
import re
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib

from app.core.config import settings
from app.modules.queues.feature_contract import FEATURE_COLUMNS


_MANIFEST_SCHEMA_VERSION = 1
_MODEL_SCHEMA_VERSION = 2
_VERSION_PATTERN = re.compile(r"^\d{8}T\d{12}Z-[0-9a-f]{12}$")
_CHECKSUM_PATTERN = re.compile(r"^[0-9a-f]{64}$")
msvcrt = importlib.import_module("msvcrt") if os.name == "nt" else None


def _queue_hash(queue_id: str) -> str:
    """Perform the queue hash operation."""
    if not isinstance(queue_id, str) or not queue_id.strip():
        raise ValueError("Queue ID must be a non-empty string.")

    return hashlib.sha256(queue_id.encode("utf-8")).hexdigest()


def _artifact_directory(artifact_dir: Path | None = None) -> Path:
    """Perform the artifact directory operation."""
    if artifact_dir is not None:
        return Path(artifact_dir)
    return Path(settings.ML_ARTIFACTS_DIR)


def _get_artifact_path(
    queue_id: str,
    artifact_dir: Path | None = None,
) -> Path:
    """Return the legacy unversioned path for backward compatibility."""

    return _artifact_directory(artifact_dir) / (
        f"queue_wait_{_queue_hash(queue_id)}.joblib"
    )


def _get_manifest_path(
    queue_id: str,
    artifact_dir: Path | None = None,
) -> Path:
    """Return manifest path."""
    return _artifact_directory(artifact_dir) / (
        f"queue_wait_{_queue_hash(queue_id)}.json"
    )


def _get_versioned_artifact_path(
    queue_id: str,
    model_version: str,
    artifact_dir: Path | None = None,
) -> Path:
    """Return versioned artifact path."""
    if not _VERSION_PATTERN.fullmatch(model_version):
        raise ValueError("Model version is invalid.")

    return _artifact_directory(artifact_dir) / (
        f"queue_wait_{_queue_hash(queue_id)}_{model_version}.joblib"
    )


def _file_sha256(path: Path) -> str:
    """Perform the file sha256 operation."""
    digest = hashlib.sha256()
    with path.open("rb") as artifact_file:
        for chunk in iter(lambda: artifact_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json_atomically(path: Path, contents: dict[str, Any]) -> None:
    """Perform the write json atomically operation."""
    temporary_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=f"{path.stem}_",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(contents, temporary_file, sort_keys=True, separators=(",", ":"))
            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        temporary_path.replace(path)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


@contextmanager
def _manifest_write_lock(manifest_path: Path) -> Iterator[None]:
    """Perform the manifest write lock operation."""
    lock_path = manifest_path.with_suffix(".lock")
    with lock_path.open("a+b") as lock_file:
        if msvcrt is not None:
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl = importlib.import_module("fcntl")
            flock = getattr(fcntl, "flock")
            lock_ex = getattr(fcntl, "LOCK_EX")
            lock_un = getattr(fcntl, "LOCK_UN")
            flock(lock_file.fileno(), lock_ex)
            try:
                yield
            finally:
                flock(lock_file.fileno(), lock_un)


def _read_manifest(path: Path, queue_id: str) -> dict[str, Any] | None:
    """Perform the read manifest operation."""
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None

    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != _MANIFEST_SCHEMA_VERSION
        or manifest.get("queue_hash") != _queue_hash(queue_id)
        or not isinstance(manifest.get("versions"), list)
    ):
        return None

    seen_versions: set[str] = set()
    for version_record in manifest["versions"]:
        if not isinstance(version_record, dict):
            return None

        version = version_record.get("model_version")
        filename = version_record.get("filename")
        checksum = version_record.get("sha256")

        if version == "legacy":
            expected_filename = _get_artifact_path(queue_id, path.parent).name
        elif isinstance(version, str) and _VERSION_PATTERN.fullmatch(version):
            expected_filename = _get_versioned_artifact_path(
                queue_id, version, path.parent
            ).name
        else:
            return None

        if (
            version in seen_versions
            or filename != expected_filename
            or not isinstance(checksum, str)
            or not _CHECKSUM_PATTERN.fullmatch(checksum)
        ):
            return None
        seen_versions.add(version)

    current_version = manifest.get("current_version")
    if not isinstance(current_version, str) or current_version not in seen_versions:
        return None

    return manifest


def _ensure_legacy_manifest(
    queue_id: str,
    directory: Path,
    manifest_path: Path,
) -> bool:
    """Ensure legacy manifest."""
    legacy_path = _get_artifact_path(queue_id, directory)
    if not legacy_path.is_file():
        return False

    try:
        with _manifest_write_lock(manifest_path):
            if not manifest_path.exists():
                _write_json_atomically(
                    manifest_path,
                    {
                        "schema_version": _MANIFEST_SCHEMA_VERSION,
                        "queue_hash": _queue_hash(queue_id),
                        "current_version": "legacy",
                        "versions": [
                            {
                                "model_version": "legacy",
                                "filename": legacy_path.name,
                                "sha256": _file_sha256(legacy_path),
                                "created_at_utc": datetime.fromtimestamp(
                                    legacy_path.stat().st_mtime,
                                    timezone.utc,
                                ).isoformat(),
                            }
                        ],
                    },
                )
    except OSError:
        return False

    return True


def _validate_loaded_artifact(
    artifact: Any,
    queue_id: str,
    model_version: str | None,
) -> dict[str, Any] | None:
    """Validate loaded artifact."""
    if not isinstance(artifact, dict):
        return None

    if (
        artifact.get("status") != "approved"
        or artifact.get("queue_id") != queue_id
        or artifact.get("feature_columns") != FEATURE_COLUMNS
    ):
        return None

    model = artifact.get("model")
    if model is None or not callable(getattr(model, "predict", None)):
        return None

    if model_version != "legacy":
        created_at_utc = artifact.get("created_at_utc")
        try:
            datetime.fromisoformat(created_at_utc)
        except (TypeError, ValueError):
            return None

        if (
            artifact.get("schema_version") != _MODEL_SCHEMA_VERSION
            or artifact.get("model_version") != model_version
            or not isinstance(artifact.get("algorithm"), str)
            or not artifact["algorithm"]
            or not isinstance(artifact.get("training_info"), dict)
        ):
            return None

    return artifact


@lru_cache(maxsize=32)
def _deserialize_artifact(
    artifact_path: str,
    queue_id: str,
    model_version: str,
) -> dict[str, Any] | None:
    """Perform the deserialize artifact operation."""
    try:
        artifact = joblib.load(artifact_path)
    except (
        OSError,
        EOFError,
        ImportError,
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
        pickle.UnpicklingError,
    ):
        return None

    return _validate_loaded_artifact(artifact, queue_id, model_version)


def _load_verified_artifact(
    artifact_path: str,
    expected_checksum: str,
    queue_id: str,
    model_version: str,
) -> dict[str, Any] | None:
    """Load verified artifact."""
    path = Path(artifact_path)

    try:
        if not path.is_file() or _file_sha256(path) != expected_checksum:
            return None
    except OSError:
        return None

    return _deserialize_artifact(
        str(path),
        queue_id,
        model_version,
    )


def save_approved_model(
    training_result: dict[str, Any],
    artifact_dir: Path | None = None,
) -> Path:
    """Persist an approved model as an immutable, checksummed version."""

    if training_result.get("status") != "approved":
        raise ValueError("Only approved models can be saved.")

    queue_id = training_result.get("queue_id")
    model = training_result.get("model")

    if not isinstance(queue_id, str) or not queue_id.strip():
        raise ValueError("Training result must contain a valid queue ID.")

    if model is None or not callable(getattr(model, "predict", None)):
        raise ValueError("Training result must contain a valid model.")

    directory = _artifact_directory(artifact_dir)
    directory.mkdir(parents=True, exist_ok=True)

    manifest_path = _get_manifest_path(queue_id, directory)

    created_at = datetime.now(timezone.utc)
    created_at_utc = created_at.isoformat()
    model_version = (
        created_at.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:12]
    )
    artifact_path = _get_versioned_artifact_path(queue_id, model_version, directory)
    model_type = type(model)
    artifact = {
        "schema_version": _MODEL_SCHEMA_VERSION,
        "status": "approved",
        "queue_id": queue_id,
        "model_version": model_version,
        "created_at_utc": created_at_utc,
        "trained_at_utc": created_at_utc,
        "algorithm": f"{model_type.__module__}.{model_type.__qualname__}",
        "model": model,
        "feature_columns": FEATURE_COLUMNS.copy(),
        "evaluation": training_result.get("evaluation", {}),
        "training_info": {
            "total_records": training_result.get("total_records"),
            "training_records": training_result.get("training_records"),
            "testing_records": training_result.get("testing_records"),
            "evaluation": training_result.get("evaluation", {}),
        },
        "total_records": training_result.get("total_records"),
        "training_records": training_result.get("training_records"),
        "testing_records": training_result.get("testing_records"),
    }

    temporary_path: Path | None = None
    artifact_published = False

    try:
        with tempfile.NamedTemporaryFile(
            prefix="queue_wait_",
            suffix=".tmp",
            dir=directory,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

        joblib.dump(artifact, temporary_path)
        checksum = _file_sha256(temporary_path)
        temporary_path.replace(artifact_path)
        temporary_path = None
        artifact_published = True

        with _manifest_write_lock(manifest_path):
            manifest_exists = manifest_path.exists()
            manifest = (
                _read_manifest(manifest_path, queue_id) if manifest_exists else None
            )
            if manifest_exists and manifest is None:
                raise ValueError(
                    "Existing model manifest is invalid; refusing to overwrite it."
                )

            versions = list(manifest["versions"]) if manifest is not None else []

            if manifest is None:
                legacy_path = _get_artifact_path(queue_id, directory)
                if legacy_path.is_file():
                    versions.append(
                        {
                            "model_version": "legacy",
                            "filename": legacy_path.name,
                            "sha256": _file_sha256(legacy_path),
                            "created_at_utc": datetime.fromtimestamp(
                                legacy_path.stat().st_mtime,
                                timezone.utc,
                            ).isoformat(),
                        }
                    )

            versions.append(
                {
                    "model_version": model_version,
                    "filename": artifact_path.name,
                    "sha256": checksum,
                    "created_at_utc": created_at_utc,
                }
            )
            _write_json_atomically(
                manifest_path,
                {
                    "schema_version": _MANIFEST_SCHEMA_VERSION,
                    "queue_hash": _queue_hash(queue_id),
                    "current_version": model_version,
                    "versions": versions,
                },
            )
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        if artifact_published:
            artifact_path.unlink(missing_ok=True)
        raise

    return artifact_path


def load_approved_model(
    queue_id: str,
    artifact_dir: Path | None = None,
    model_version: str | None = None,
) -> dict[str, Any] | None:
    """Load the selected approved model only after verifying its checksum."""

    directory = _artifact_directory(artifact_dir)
    manifest_path = _get_manifest_path(queue_id, directory)

    if manifest_path.exists():
        manifest = _read_manifest(manifest_path, queue_id)
        if manifest is None:
            return None

        selected_version = (
            model_version if model_version is not None else manifest["current_version"]
        )
        record = next(
            (
                version_record
                for version_record in manifest["versions"]
                if version_record["model_version"] == selected_version
            ),
            None,
        )
        if record is None:
            return None

        artifact_path = directory / record["filename"]
        return _load_verified_artifact(
            str(artifact_path),
            record["sha256"],
            queue_id,
            selected_version,
        )

    if not _ensure_legacy_manifest(queue_id, directory, manifest_path):
        return None

    return load_approved_model(queue_id, directory, model_version)
