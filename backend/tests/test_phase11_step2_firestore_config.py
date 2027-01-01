"""Provide test phase11 step2 firestore config functionality and tests."""

import json
import os
from pathlib import Path
from unittest.mock import patch

from app.core.config import Settings
from app.core.firebase import get_firebase_app


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_firestore_index_manifest_is_valid():
    """Verify firestore index manifest is valid."""
    manifest_path = BACKEND_ROOT / "firestore.indexes.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert isinstance(manifest["indexes"], list)
    assert manifest["indexes"]
    assert manifest["fieldOverrides"] == []


def test_firebase_cli_config_references_index_manifest():
    """Verify firebase cli config references index manifest."""
    config = json.loads((BACKEND_ROOT / "firebase.json").read_text(encoding="utf-8"))

    assert config["firestore"]["indexes"] == "firestore.indexes.json"
    assert config["emulators"]["firestore"]["port"] == 8080
    assert config["emulators"]["auth"]["port"] == 9099


def test_indexed_collection_groups_cover_real_query_collections():
    """Verify indexed collection groups cover real query collections."""
    manifest = json.loads(
        (BACKEND_ROOT / "firestore.indexes.json").read_text(encoding="utf-8")
    )
    groups = {index["collectionGroup"] for index in manifest["indexes"]}

    assert {
        "announcements",
        "events",
        "lost_found_reports",
        "lost_found_claims",
        "notifications",
        "user_devices",
        "queue_entries",
        "queues",
    }.issubset(groups)


def test_outbox_indexes_cover_retry_and_stale_lease_queries():
    """Verify outbox indexes cover retry and stale lease queries."""
    manifest = json.loads(
        (BACKEND_ROOT / "firestore.indexes.json").read_text(encoding="utf-8")
    )
    index_fields = {
        tuple(
            (
                field["fieldPath"],
                field.get("order", field.get("arrayConfig")),
            )
            for field in index["fields"]
        )
        for index in manifest["indexes"]
        if index["collectionGroup"] == "notification_outbox"
    }

    assert (
        ("status", "ASCENDING"),
        ("nextAttemptAt", "ASCENDING"),
    ) in index_fields
    assert (
        ("status", "ASCENDING"),
        ("claimedAt", "ASCENDING"),
    ) in index_fields


def test_emulator_environment_is_configured_before_initialization():
    """Verify emulator environment is configured before initialization."""
    get_firebase_app.cache_clear()
    settings_values = Settings(
        APP_ENV="testing",
        USE_FIREBASE_EMULATORS=True,
        FIRESTORE_EMULATOR_HOST="127.0.0.1:8080",
        FIREBASE_AUTH_EMULATOR_HOST="127.0.0.1:9099",
        _env_file=None,
    )

    previous_firestore = os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
    previous_auth = os.environ.pop("FIREBASE_AUTH_EMULATOR_HOST", None)
    try:
        with (
            patch("app.core.firebase.settings", settings_values),
            patch(
                "app.core.firebase.firebase_admin.get_app",
                side_effect=ValueError("not initialized"),
            ),
            patch(
                "app.core.firebase.firebase_admin.initialize_app",
                return_value=object(),
            ),
        ):
            get_firebase_app()

        assert os.environ["FIRESTORE_EMULATOR_HOST"] == "127.0.0.1:8080"
        assert os.environ["FIREBASE_AUTH_EMULATOR_HOST"] == "127.0.0.1:9099"
    finally:
        if previous_firestore is not None:
            os.environ["FIRESTORE_EMULATOR_HOST"] = previous_firestore
        else:
            os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
        if previous_auth is not None:
            os.environ["FIREBASE_AUTH_EMULATOR_HOST"] = previous_auth
        else:
            os.environ.pop("FIREBASE_AUTH_EMULATOR_HOST", None)
        get_firebase_app.cache_clear()
