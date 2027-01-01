"""Provide test health functionality and tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from app.api.v1.auth_v2 import clear_auth_cookies, set_auth_cookies
from app.core.config import Settings, settings
from app.core.cors import configure_cors
from app.core.exception_handlers import configure_exception_handlers
from app.main import app


client = TestClient(app, raise_server_exceptions=False)


def test_liveness_is_independent_of_postgres_and_external_services():
    """Verify liveness is independent of postgres and external services."""
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "application": settings.APP_NAME,
    }


def test_request_size_error_keeps_credentialed_vite_cors_headers():
    """Verify request size error keeps credentialed vite cors headers."""
    response = client.post(
        "/",
        headers={
            "Origin": "http://localhost:5173",
            "Content-Length": str(11 * 1024 * 1024),
        },
    )

    assert response.status_code == 413
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["access-control-allow-credentials"] == "true"


def test_readiness_checks_postgres_when_enabled(monkeypatch):
    """Verify readiness checks postgres when enabled."""
    monkeypatch.setattr(settings, "POSTGRES_READY_CHECK_ENABLED", True)
    with patch(
        "app.api.v1.health.check_database_connection",
        new_callable=AsyncMock,
    ) as check_database:
        response = client.get("/api/v1/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    check_database.assert_awaited_once_with(settings)


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("private database URL"),
        TimeoutError("private connection detail"),
    ],
)
def test_readiness_fails_safely_when_postgres_is_unavailable(
    monkeypatch,
    failure,
):
    """Verify readiness fails safely when postgres is unavailable."""
    monkeypatch.setattr(settings, "POSTGRES_READY_CHECK_ENABLED", True)
    with patch(
        "app.api.v1.health.check_database_connection",
        new_callable=AsyncMock,
        side_effect=failure,
    ):
        response = client.get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {
        "detail": {
            "status": "unavailable",
            "code": "DEPENDENCY_UNAVAILABLE",
            "message": "A required service is temporarily unavailable.",
        }
    }
    assert str(failure) not in response.text


def test_production_readiness_checks_postgres_even_when_optional_flag_is_off(
    monkeypatch,
):
    """Verify production readiness checks postgres even when optional flag is off."""
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "POSTGRES_READY_CHECK_ENABLED", False)
    with patch(
        "app.api.v1.health.check_database_connection",
        new_callable=AsyncMock,
    ) as check_database:
        response = client.get("/api/v1/ready")

    assert response.status_code == 200
    check_database.assert_awaited_once_with(settings)


def test_production_settings_do_not_require_firebase_configuration(monkeypatch):
    """Verify production settings do not require firebase configuration."""
    for variable in (
        "FIREBASE_PROJECT_ID",
        "FIRESTORE_EMULATOR_HOST",
        "FIREBASE_AUTH_EMULATOR_HOST",
        "USE_FIREBASE_EMULATORS",
    ):
        monkeypatch.delenv(variable, raising=False)

    configured = Settings(
        APP_ENV="production",
        DATABASE_URL="postgresql+asyncpg://localhost/campusloop",
        FRONTEND_URL="https://campus.example.com",
        CORS_ORIGINS=["https://campus.example.com"],
        AUTH_V2_ENABLED=True,
        AUTH_V2_ACCESS_TOKEN_SECRET="a" * 40,
        AUTH_V2_REFRESH_TOKEN_SECRET="b" * 40,
        AUTH_V2_PASSWORD_RESET_SECRET="c" * 40,
        AUTH_V2_COOKIE_SECURE=True,
        SMTP_HOST="smtp.example.com",
        SMTP_FROM_EMAIL="no-reply@example.com",
        SMTP_STARTTLS=True,
        _env_file=None,
    )

    assert configured.FIREBASE_PROJECT_ID is None
    assert configured.GOOGLE_APPLICATION_CREDENTIALS is None
    assert configured.FIRESTORE_EMULATOR_HOST is None


def test_existing_health_endpoint_response_remains_compatible():
    """Verify existing health endpoint response remains compatible."""
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
    assert response.json()["application"] == settings.APP_NAME


@pytest.mark.parametrize(
    "origin",
    ["http://localhost:5173", "http://127.0.0.1:5173"],
)
def test_vite_origins_allow_auth_v2_cookie_and_csrf_preflight(origin):
    """Verify vite origins allow auth v2 cookie and csrf preflight."""
    response = client.options(
        "/api/v1/auth-v2/refresh",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-csrf-token",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers
    assert "content-type" in allowed_headers
    assert "x-csrf-token" in allowed_headers
    assert "POST" in response.headers["access-control-allow-methods"]
    assert response.headers["access-control-allow-credentials"] == "true"


def test_unconfigured_development_origin_is_rejected():
    """Verify unconfigured development origin is rejected."""
    response = client.options(
        "/api/v1/auth-v2/profile",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_production_origin_preflight_allows_credentials_and_csrf_header(monkeypatch):
    """Verify production origin preflight allows credentials and csrf header."""
    monkeypatch.setattr(
        "app.core.cors.settings",
        SimpleNamespace(
            CORS_ORIGINS=["https://campus-loop-ai-eta.vercel.app"],
            CORS_PREVIEW_ORIGINS=[],
        ),
    )
    cors_app = FastAPI()
    configure_cors(cors_app)
    cors_client = TestClient(cors_app)

    response = cors_client.options(
        "/api/v1/auth-v2/refresh",
        headers={
            "Origin": "https://campus-loop-ai-eta.vercel.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token",
        },
    )

    assert response.status_code == 200
    assert (
        response.headers["access-control-allow-origin"]
        == "https://campus-loop-ai-eta.vercel.app"
    )
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "x-csrf-token" in response.headers["access-control-allow-headers"].lower()


@pytest.mark.parametrize(
    ("secure", "samesite"),
    [(False, "lax"), (True, "none")],
)
def test_auth_cookies_use_environment_compatible_flags(
    monkeypatch,
    secure,
    samesite,
):
    """Verify auth cookies use environment compatible flags."""
    monkeypatch.setattr(settings, "AUTH_V2_COOKIE_SECURE", secure)
    monkeypatch.setattr(settings, "AUTH_V2_COOKIE_SAMESITE", samesite)
    response = Response()

    set_auth_cookies(response, "synthetic-refresh-token")

    cookie_headers = response.headers.getlist("set-cookie")
    assert len(cookie_headers) == 2
    for cookie in cookie_headers:
        assert f"samesite={samesite}" in cookie.lower()
        assert ("; secure" in cookie.lower()) is secure


def test_auth_cookies_are_host_only_and_have_intended_paths(monkeypatch):
    """Verify auth cookies are host only and have intended paths."""
    monkeypatch.setattr(settings, "AUTH_V2_COOKIE_SECURE", True)
    monkeypatch.setattr(settings, "AUTH_V2_COOKIE_SAMESITE", "none")
    response = Response()

    set_auth_cookies(response, "synthetic-refresh-token")

    cookies = [cookie.lower() for cookie in response.headers.getlist("set-cookie")]
    refresh_cookie = next(
        cookie for cookie in cookies if "campusloop_refresh=" in cookie
    )
    csrf_cookie = next(cookie for cookie in cookies if "campusloop_csrf=" in cookie)
    assert "; httponly" in refresh_cookie
    assert "; path=/api/v1/auth-v2" in refresh_cookie
    assert "; secure" in refresh_cookie and "; samesite=none" in refresh_cookie
    assert "; httponly" not in csrf_cookie
    assert "; path=/" in csrf_cookie
    assert "; secure" in csrf_cookie and "; samesite=none" in csrf_cookie
    assert "domain=" not in refresh_cookie
    assert "domain=" not in csrf_cookie


def test_auth_cookie_deletion_clears_refresh_and_csrf_paths():
    """Verify auth cookie deletion clears refresh and csrf paths."""
    response = Response()

    clear_auth_cookies(response)

    cookie_headers = response.headers.getlist("set-cookie")
    normalized_headers = [cookie.lower() for cookie in cookie_headers]
    assert any(
        "campusloop_refresh=" in cookie and "path=/api/v1/auth-v2" in cookie
        for cookie in normalized_headers
    )
    assert any(
        "campusloop_csrf=" in cookie and "path=/" in cookie
        for cookie in normalized_headers
    )
    assert all("max-age=0" in cookie.lower() for cookie in cookie_headers)


def test_unhandled_profile_sync_error_keeps_vite_cors_header():
    """Verify unhandled profile sync error keeps vite cors header."""
    error_app = FastAPI()
    configure_exception_handlers(error_app)

    @error_app.get("/boom")
    async def raise_unhandled_error():
        """Perform the raise unhandled error operation."""
        raise RuntimeError("test failure")

    configure_cors(error_app)
    error_client = TestClient(error_app, raise_server_exceptions=False)
    response = error_client.get(
        "/boom",
        headers={"Origin": "http://127.0.0.1:5173"},
    )

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    assert response.headers["access-control-allow-credentials"] == "true"
