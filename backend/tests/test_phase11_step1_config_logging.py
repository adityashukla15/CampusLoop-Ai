"""Provide test phase11 step1 config logging functionality and tests."""

import io
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from google.auth.credentials import AnonymousCredentials
from google.auth.exceptions import DefaultCredentialsError
from pydantic import ValidationError

from app.core.config import Settings
from app.core.firebase import get_firebase_app
from app.core.logging_config import configure_logging, redact_sensitive


def production_settings(**values):
    """Perform the production settings operation."""
    configuration = {
        "APP_ENV": "production",
        "DATABASE_URL": "postgresql+asyncpg://localhost/campusloop",
        "FRONTEND_URL": "https://campus.example.com",
        "CORS_ORIGINS": ["https://campus.example.com"],
        "AUTH_V2_ENABLED": True,
        "AUTH_V2_ACCESS_TOKEN_SECRET": "a" * 40,
        "AUTH_V2_REFRESH_TOKEN_SECRET": "b" * 40,
        "AUTH_V2_PASSWORD_RESET_SECRET": "c" * 40,
        "AUTH_V2_COOKIE_SECURE": True,
        "SMTP_HOST": "smtp.example.com",
        "SMTP_FROM_EMAIL": "no-reply@example.com",
        "SMTP_STARTTLS": True,
        "FIREBASE_COMPATIBILITY_ROUTES_ENABLED": False,
        "_env_file": None,
    }
    configuration.update(values)
    return Settings(**configuration)


def test_development_configuration_defaults():
    """Verify development configuration defaults."""
    settings = Settings(
        APP_ENV="development",
        DEBUG=None,
        _env_file=None,
    )

    assert settings.APP_ENV == "development"
    assert settings.DEBUG is True
    assert settings.FCM_ENABLED is False
    assert settings.AUTH_V2_COOKIE_SAMESITE == "lax"


def test_testing_configuration_disables_debug():
    """Verify testing configuration disables debug."""
    settings = Settings(
        APP_ENV="testing",
        DEBUG=True,
        _env_file=None,
    )

    assert settings.APP_ENV == "testing"
    assert settings.DEBUG is False


def test_production_configuration_defaults_debug_disabled():
    """Verify production configuration defaults debug disabled."""
    settings = production_settings(DEBUG=None)

    assert settings.DEBUG is False
    assert settings.AUTH_V2_COOKIE_SECURE is True
    assert settings.AUTH_V2_COOKIE_SAMESITE == "none"


def test_development_rejects_wildcard_cors_origin():
    """Verify development rejects wildcard cors origin."""
    with pytest.raises(ValidationError, match="exact HTTP or HTTPS origins"):
        Settings(
            APP_ENV="development",
            CORS_ORIGINS=["*"],
            _env_file=None,
        )


def test_production_rejects_explicit_debug():
    """Verify production rejects explicit debug."""
    with pytest.raises(ValidationError, match="DEBUG must be false"):
        production_settings(DEBUG=True)


def test_invalid_environment_is_rejected():
    """Verify invalid environment is rejected."""
    with pytest.raises(ValidationError):
        Settings(APP_ENV="staging", _env_file=None)


def test_production_accepts_exact_https_preview_origins():
    """Verify production accepts exact https preview origins."""
    settings = production_settings(
        CORS_ORIGINS=["https://campus-loop.example.com"],
        CORS_PREVIEW_ORIGINS=["https://campus-loop-preview.vercel.app"],
    )

    assert settings.CORS_PREVIEW_ORIGINS == ["https://campus-loop-preview.vercel.app"]


def test_production_rejects_insecure_preview_origins():
    """Verify production rejects insecure preview origins."""
    with pytest.raises(ValidationError, match="HTTPS origins"):
        production_settings(
            CORS_ORIGINS=["https://campus-loop.example.com"],
            CORS_PREVIEW_ORIGINS=["http://campus-loop-preview.vercel.app"],
        )


def test_production_configuration_does_not_require_firebase_project():
    """Verify production configuration does not require firebase project."""
    configured = production_settings()

    assert configured.FIREBASE_PROJECT_ID is None
    assert configured.FCM_ENABLED is False


def test_production_notification_worker_can_be_disabled_without_firebase_or_api_secrets(
    monkeypatch,
):
    """Verify production notification worker can be disabled without firebase or api secrets."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.delenv("DEVELOPMENT_DATABASE_URL", raising=False)
    configured = Settings(
        APP_ENV="production",
        APP_COMPONENT="notification-worker",
        FCM_ENABLED=False,
        _env_file=None,
    )

    assert configured.FCM_ENABLED is False
    assert configured.get_database_url() is None


def test_production_notification_worker_requires_database_when_fcm_is_enabled(
    monkeypatch,
):
    """Verify production notification worker requires database when fcm is enabled."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.delenv("DEVELOPMENT_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="DATABASE_URL is required"):
        Settings(
            APP_ENV="production",
            APP_COMPONENT="notification-worker",
            FCM_ENABLED=True,
            _env_file=None,
        )


@pytest.mark.parametrize(
    "origin",
    [
        "http://campus.example.com",
        "*",
        "https://campus.example.com/path",
        "https://campus.example.com:70000",
        "https://",
    ],
)
def test_production_rejects_non_https_or_non_origin_cors_values(origin):
    """Verify production rejects non https or non origin cors values."""
    with pytest.raises(ValidationError, match="HTTPS origins"):
        production_settings(CORS_ORIGINS=[origin])


@pytest.mark.parametrize(
    "emulator_configuration",
    [
        {"USE_FIREBASE_EMULATORS": True},
        {"FIRESTORE_EMULATOR_HOST": "127.0.0.1:8080"},
        {"FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:9099"},
    ],
)
def test_production_rejects_firebase_emulator_configuration(
    emulator_configuration,
):
    """Verify production rejects firebase emulator configuration."""
    with pytest.raises(ValidationError, match="emulators"):
        production_settings(**emulator_configuration)


def test_adc_configuration(monkeypatch):
    """Verify adc configuration."""
    get_firebase_app.cache_clear()
    settings_values = production_settings(
        FIREBASE_PROJECT_ID="example-project",
        GOOGLE_APPLICATION_CREDENTIALS=None,
    )

    with (
        patch("app.core.firebase.settings", settings_values),
        patch(
            "app.core.firebase.credentials.ApplicationDefault",
            return_value=object(),
        ) as adc,
        patch(
            "app.core.firebase.firebase_admin.get_app",
            side_effect=ValueError("not initialized"),
        ),
        patch(
            "app.core.firebase.firebase_admin.initialize_app",
            return_value=object(),
        ) as initialize,
    ):
        get_firebase_app()

    adc.assert_called_once_with()
    initialize.assert_called_once()


def test_existing_firebase_app_rejects_project_mismatch():
    """Verify existing firebase app rejects project mismatch."""
    get_firebase_app.cache_clear()
    settings_values = production_settings(
        FIREBASE_PROJECT_ID="configured-project",
        GOOGLE_APPLICATION_CREDENTIALS=None,
    )
    existing_app = SimpleNamespace(project_id="different-project")

    with (
        patch("app.core.firebase.settings", settings_values),
        patch(
            "app.core.firebase.firebase_admin.get_app",
            return_value=existing_app,
        ),
    ):
        with pytest.raises(RuntimeError, match="different project"):
            get_firebase_app()


def test_service_account_project_mismatch_fails_clearly():
    """Verify service account project mismatch fails clearly."""
    get_firebase_app.cache_clear()
    settings_values = production_settings(
        FIREBASE_PROJECT_ID="configured-project",
        GOOGLE_APPLICATION_CREDENTIALS="firebase.json",
    )

    with (
        patch("app.core.firebase.settings", settings_values),
        patch("app.core.firebase.Path.is_file", return_value=True),
        patch("app.core.firebase.os.access", return_value=True),
        patch(
            "app.core.firebase.credentials.Certificate",
            return_value=SimpleNamespace(project_id="different-project"),
        ),
    ):
        with pytest.raises(RuntimeError, match="does not match"):
            get_firebase_app()


def test_invalid_service_account_json_fails_clearly_without_secrets():
    """Verify invalid service account json fails clearly without secrets."""
    get_firebase_app.cache_clear()
    settings_values = production_settings(
        FIREBASE_PROJECT_ID="configured-project",
        GOOGLE_APPLICATION_CREDENTIALS="firebase.json",
    )

    with (
        patch("app.core.firebase.settings", settings_values),
        patch("app.core.firebase.Path.is_file", return_value=True),
        patch(
            "app.core.firebase.credentials.Certificate",
            side_effect=ValueError("private key material"),
        ),
    ):
        with pytest.raises(RuntimeError, match="invalid or unreadable"):
            get_firebase_app()


def test_missing_adc_configuration_fails_clearly():
    """Verify missing adc configuration fails clearly."""
    get_firebase_app.cache_clear()
    settings_values = production_settings(
        FIREBASE_PROJECT_ID="example-project",
        GOOGLE_APPLICATION_CREDENTIALS=None,
    )

    with (
        patch("app.core.firebase.settings", settings_values),
        patch(
            "app.core.firebase.credentials.ApplicationDefault",
            side_effect=DefaultCredentialsError("missing ADC"),
        ),
    ):
        with pytest.raises(RuntimeError, match="Firebase ADC credentials"):
            get_firebase_app()


def test_explicit_service_account_configuration(tmp_path: Path):
    """Verify explicit service account configuration."""
    get_firebase_app.cache_clear()
    credential_file = tmp_path / "firebase.json"
    credential_file.write_text("{}", encoding="utf-8")
    settings_values = Settings(
        APP_ENV="development",
        FIREBASE_PROJECT_ID="example-project",
        GOOGLE_APPLICATION_CREDENTIALS=str(credential_file),
        _env_file=None,
    )

    with (
        patch("app.core.firebase.settings", settings_values),
        patch(
            "app.core.firebase.credentials.Certificate",
            return_value=object(),
        ) as certificate,
        patch(
            "app.core.firebase.firebase_admin.get_app",
            side_effect=ValueError("not initialized"),
        ),
        patch(
            "app.core.firebase.firebase_admin.initialize_app",
            return_value=object(),
        ) as initialize,
    ):
        get_firebase_app()

    certificate.assert_called_once_with(str(credential_file))
    initialize.assert_called_once()


def test_emulator_configuration_uses_anonymous_credentials():
    """Verify emulator configuration uses anonymous credentials."""
    get_firebase_app.cache_clear()
    settings_values = Settings(
        APP_ENV="testing",
        FIRESTORE_EMULATOR_HOST="127.0.0.1:8080",
        _env_file=None,
    )

    with (
        patch("app.core.firebase.settings", settings_values),
        patch(
            "app.core.firebase.firebase_admin.get_app",
            side_effect=ValueError("not initialized"),
        ),
        patch(
            "app.core.firebase.firebase_admin.initialize_app",
            return_value=object(),
        ) as initialize,
    ):
        get_firebase_app()

    credential = initialize.call_args.args[0]
    assert isinstance(credential.get_credential(), AnonymousCredentials)
    _, options = initialize.call_args.args
    assert options["projectId"] == "demo-campusloop-emulator"


def test_production_logging_is_json(monkeypatch):
    """Verify production logging is json."""
    stream = io.StringIO()
    monkeypatch.setattr("app.core.logging_config.sys.stderr", stream)

    configure_logging(app_env="production", log_level="WARNING")
    logging.getLogger("phase11.test").warning("Test message")

    payload = json.loads(stream.getvalue())
    assert payload["severity"] == "WARNING"
    assert payload["logger"] == "phase11.test"
    assert payload["message"] == "Test message"


def test_development_logging_is_readable(monkeypatch):
    """Verify development logging is readable."""
    stream = io.StringIO()
    monkeypatch.setattr("app.core.logging_config.sys.stderr", stream)

    configure_logging(app_env="development", log_level="INFO")
    logging.getLogger("phase11.test").info("Readable message")

    output = stream.getvalue()
    assert "INFO" in output
    assert "phase11.test" in output
    assert "Readable message" in output


def test_json_exception_logging(monkeypatch):
    """Verify json exception logging."""
    stream = io.StringIO()
    monkeypatch.setattr("app.core.logging_config.sys.stderr", stream)

    configure_logging(app_env="production", log_level="ERROR")
    try:
        raise RuntimeError("example failure")
    except RuntimeError:
        logging.getLogger("phase11.test").exception("Operation failed")

    payload = json.loads(stream.getvalue())
    assert payload["severity"] == "ERROR"
    assert "RuntimeError" in payload["exception"]
    assert "example failure" not in payload["exception"]


def test_sensitive_values_are_redacted():
    """Verify sensitive values are redacted."""
    assert redact_sensitive("Bearer secret-token") == "Bearer [REDACTED]"
    assert redact_sensitive({"password": "open sesame"})["password"] == "[REDACTED]"
    assert redact_sensitive({"api_key": "abc"})["api_key"] == "[REDACTED]"


def test_sensitive_assignment_values_are_redacted():
    """Verify sensitive assignment values are redacted."""
    assert redact_sensitive("password=abc token: secret-value") == (
        "password=[REDACTED] token: [REDACTED]"
    )
    assert redact_sensitive('"fcm_token":"private-value"') == ('"fcm_token":[REDACTED]')
    assert redact_sensitive("device_id=device-123 event_id=event-456") == (
        "device_id=[REDACTED] event_id=[REDACTED]"
    )


def test_development_exception_logging_redacts_credentials(monkeypatch):
    """Verify development exception logging redacts credentials."""
    stream = io.StringIO()
    monkeypatch.setattr("app.core.logging_config.sys.stderr", stream)
    configure_logging(app_env="development", log_level="ERROR")

    try:
        raise RuntimeError("api_key=private-value email=private@example.com")
    except RuntimeError:
        logging.getLogger("phase11.test").exception("Operation failed")

    assert "private-value" not in stream.getvalue()
    assert "private@example.com" not in stream.getvalue()
    assert "RuntimeError" in stream.getvalue()


def test_logging_configuration_has_no_duplicate_handlers(monkeypatch):
    """Verify logging configuration has no duplicate handlers."""
    stream = io.StringIO()
    monkeypatch.setattr("app.core.logging_config.sys.stderr", stream)

    configure_logging(app_env="production", log_level="INFO")
    configure_logging(app_env="production", log_level="INFO")

    owned = [
        handler
        for handler in logging.getLogger().handlers
        if getattr(handler, "_campusloop_structured_handler", False)
    ]
    assert len(owned) == 1
