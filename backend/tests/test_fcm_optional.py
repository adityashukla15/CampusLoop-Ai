"""Provide test fcm optional functionality and tests."""

import asyncio
import os
import subprocess
import sys
import tempfile
from threading import Event
from unittest.mock import patch

import pytest

from app.core.config import Settings, settings
from app.modules.notifications.fcm_provider import (
    FCMDisabledError,
    FCMProviderUnavailable,
    create_fcm_provider,
)
from app.workers import notification_outbox_worker as worker


def test_fcm_defaults_to_disabled():
    """Verify fcm defaults to disabled."""
    assert Settings(APP_ENV="development", _env_file=None).FCM_ENABLED is False


def test_disabled_provider_does_not_import_firebase_admin(monkeypatch):
    """Verify disabled provider does not import firebase admin."""
    import builtins

    monkeypatch.setattr(settings, "FCM_ENABLED", False)
    original_import = builtins.__import__

    def reject_firebase_admin(name, *args, **kwargs):
        """Perform the reject firebase admin operation."""
        if name == "firebase_admin" or name.startswith("firebase_admin."):
            raise AssertionError("Firebase Admin must not be imported.")
        return original_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=reject_firebase_admin):
        with pytest.raises(FCMDisabledError):
            create_fcm_provider()


def test_enabled_provider_reports_missing_optional_sdk_without_startup_failure(
    monkeypatch,
):
    """Verify enabled provider reports missing optional sdk without startup failure."""
    import builtins

    monkeypatch.setattr(settings, "FCM_ENABLED", True)
    original_import = builtins.__import__

    def reject_firebase_admin(name, *args, **kwargs):
        """Perform the reject firebase admin operation."""
        if name == "firebase_admin" or name.startswith("firebase_admin."):
            raise ModuleNotFoundError("optional SDK unavailable")
        return original_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=reject_firebase_admin):
        with pytest.raises(FCMProviderUnavailable):
            create_fcm_provider()


def test_disabled_postgres_outbox_does_not_access_database(monkeypatch):
    """Verify disabled postgres outbox does not access database."""
    monkeypatch.setattr(settings, "FCM_ENABLED", False)
    monkeypatch.setattr(settings, "WEB_PUSH_ENABLED", False)
    monkeypatch.setattr(
        worker,
        "get_configured_database_url",
        lambda _settings: pytest.fail("Disabled FCM must not resolve the database."),
    )
    monkeypatch.setattr(
        worker,
        "get_async_session_factory",
        lambda _url: pytest.fail("Disabled FCM must not connect to PostgreSQL."),
    )

    result = asyncio.run(worker.process_postgres_notification_outbox(5))

    assert result == {
        "processed": 0,
        "sent": 0,
        "suppressed": 0,
        "retried": 0,
        "failed": 0,
        "skipped": 1,
    }


def test_disabled_worker_waits_without_calling_processor(monkeypatch, caplog):
    """Verify disabled worker waits without calling processor."""
    monkeypatch.setattr(settings, "FCM_ENABLED", False)
    monkeypatch.setattr(settings, "WEB_PUSH_ENABLED", False)
    stop_event = Event()
    stop_event.set()

    worker.run_worker(
        stop_event,
        process_batch=lambda _batch_size: pytest.fail(
            "The disabled worker must not process outbox jobs."
        ),
    )

    assert "No notification provider is configured" in caplog.text


def test_core_api_starts_without_firebase_admin_or_firebase_configuration():
    """Verify core api starts without firebase admin or firebase configuration."""
    backend_dir = os.path.dirname(os.path.dirname(__file__))
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": backend_dir,
        "APP_ENV": "development",
        "FCM_ENABLED": "false",
        "FIREBASE_COMPATIBILITY_ROUTES_ENABLED": "false",
        "POSTGRES_READY_CHECK_ENABLED": "false",
    }
    for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
        if key in os.environ:
            env[key] = os.environ[key]

    script = """
import builtins
import sys

original_import = builtins.__import__

def reject_firebase_admin(name, *args, **kwargs):
    if name == "firebase_admin" or name.startswith("firebase_admin."):
        raise AssertionError("Core API imported Firebase Admin.")
    return original_import(name, *args, **kwargs)

builtins.__import__ = reject_firebase_admin

from fastapi.testclient import TestClient
from app.main import app

with TestClient(app) as client:
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/ready").status_code == 200

assert not any(name == "firebase_admin" or name.startswith("firebase_admin.")
               for name in sys.modules)
"""
    with tempfile.TemporaryDirectory() as working_dir:
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=working_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    assert result.returncode == 0, "Core API subprocess failed."
