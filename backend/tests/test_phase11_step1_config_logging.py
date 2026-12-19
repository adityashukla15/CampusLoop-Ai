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


def test_development_configuration_defaults():
    settings = Settings(
        APP_ENV="development",
        DEBUG=None,
        _env_file=None,
    )

    assert settings.APP_ENV == "development"
    assert settings.DEBUG is True


def test_testing_configuration_disables_debug():
    settings = Settings(
        APP_ENV="testing",
        DEBUG=True,
        _env_file=None,
    )

    assert settings.APP_ENV == "testing"
    assert settings.DEBUG is False


def test_production_configuration_defaults_debug_disabled():
    settings = Settings(
        APP_ENV="production",
        DEBUG=None,
        FIREBASE_PROJECT_ID="example-project",
        CORS_ORIGINS=["https://campus.example.com"],
        _env_file=None,
    )

    assert settings.DEBUG is False


def test_production_rejects_explicit_debug():
    with pytest.raises(ValidationError, match="DEBUG must be false"):
        Settings(
            APP_ENV="production",
            DEBUG=True,
            FIREBASE_PROJECT_ID="example-project",
            CORS_ORIGINS=["https://campus.example.com"],
            _env_file=None,
        )


def test_invalid_environment_is_rejected():
    with pytest.raises(ValidationError):
        Settings(APP_ENV="staging", _env_file=None)


def test_production_accepts_exact_https_preview_origins():
    settings = Settings(
        APP_ENV="production",
        FIREBASE_PROJECT_ID="example-project",
        CORS_ORIGINS=["https://campus-loop.example.com"],
        CORS_PREVIEW_ORIGINS=["https://campus-loop-preview.vercel.app"],
        _env_file=None,
    )

    assert settings.CORS_PREVIEW_ORIGINS == [
        "https://campus-loop-preview.vercel.app"
    ]


def test_production_rejects_insecure_preview_origins():
    with pytest.raises(ValidationError, match="HTTPS origins"):
        Settings(
            APP_ENV="production",
            FIREBASE_PROJECT_ID="example-project",
            CORS_ORIGINS=["https://campus-loop.example.com"],
            CORS_PREVIEW_ORIGINS=["http://campus-loop-preview.vercel.app"],
            _env_file=None,
        )


def test_missing_production_project_is_rejected():
    with pytest.raises(ValidationError, match="FIREBASE_PROJECT_ID"):
        Settings(
            APP_ENV="production",
            CORS_ORIGINS=["https://campus.example.com"],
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
    with pytest.raises(ValidationError, match="HTTPS origins"):
        Settings(
            APP_ENV="production",
            FIREBASE_PROJECT_ID="example-project",
            CORS_ORIGINS=[origin],
            _env_file=None,
        )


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
    with pytest.raises(ValidationError, match="emulators"):
        Settings(
            APP_ENV="production",
            FIREBASE_PROJECT_ID="example-project",
            CORS_ORIGINS=["https://campus.example.com"],
            _env_file=None,
            **emulator_configuration,
        )


def test_adc_configuration(monkeypatch):
    get_firebase_app.cache_clear()
    settings_values = Settings(
        APP_ENV="production",
        FIREBASE_PROJECT_ID="example-project",
        CORS_ORIGINS=["https://campus.example.com"],
        GOOGLE_APPLICATION_CREDENTIALS=None,
        _env_file=None,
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
    get_firebase_app.cache_clear()
    settings_values = Settings(
        APP_ENV="production",
        FIREBASE_PROJECT_ID="configured-project",
        CORS_ORIGINS=["https://campus.example.com"],
        _env_file=None,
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
    get_firebase_app.cache_clear()
    settings_values = Settings(
        APP_ENV="production",
        FIREBASE_PROJECT_ID="configured-project",
        CORS_ORIGINS=["https://campus.example.com"],
        GOOGLE_APPLICATION_CREDENTIALS="firebase.json",
        _env_file=None,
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
    get_firebase_app.cache_clear()
    settings_values = Settings(
        APP_ENV="production",
        FIREBASE_PROJECT_ID="configured-project",
        CORS_ORIGINS=["https://campus.example.com"],
        GOOGLE_APPLICATION_CREDENTIALS="firebase.json",
        _env_file=None,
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
    get_firebase_app.cache_clear()
    settings_values = Settings(
        APP_ENV="production",
        FIREBASE_PROJECT_ID="example-project",
        CORS_ORIGINS=["https://campus.example.com"],
        GOOGLE_APPLICATION_CREDENTIALS=None,
        _env_file=None,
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
    stream = io.StringIO()
    monkeypatch.setattr("app.core.logging_config.sys.stderr", stream)

    configure_logging(app_env="production", log_level="WARNING")
    logging.getLogger("phase11.test").warning("Test message")

    payload = json.loads(stream.getvalue())
    assert payload["severity"] == "WARNING"
    assert payload["logger"] == "phase11.test"
    assert payload["message"] == "Test message"


def test_development_logging_is_readable(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr("app.core.logging_config.sys.stderr", stream)

    configure_logging(app_env="development", log_level="INFO")
    logging.getLogger("phase11.test").info("Readable message")

    output = stream.getvalue()
    assert "INFO" in output
    assert "phase11.test" in output
    assert "Readable message" in output


def test_json_exception_logging(monkeypatch):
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
    assert redact_sensitive("Bearer secret-token") == "Bearer [REDACTED]"
    assert redact_sensitive({"password": "open sesame"})["password"] == "[REDACTED]"
    assert redact_sensitive({"api_key": "abc"})["api_key"] == "[REDACTED]"


def test_sensitive_assignment_values_are_redacted():
    assert redact_sensitive("password=abc token: secret-value") == (
        "password=[REDACTED] token: [REDACTED]"
    )
    assert redact_sensitive('"fcm_token":"private-value"') == (
        '"fcm_token":[REDACTED]'
    )
    assert redact_sensitive("device_id=device-123 event_id=event-456") == (
        "device_id=[REDACTED] event_id=[REDACTED]"
    )


def test_development_exception_logging_redacts_credentials(monkeypatch):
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
