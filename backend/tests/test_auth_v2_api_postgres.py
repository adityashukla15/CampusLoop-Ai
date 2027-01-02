"""Provide test auth v2 api postgres functionality and tests."""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.v1 import auth_v2
from app.core.auth_v2 import sha256_token
from app.main import app
from app.core.config import settings
from app.models.campus import Campus
from app.models.identity import User, UserRole, UserStatus
from app.models.password_reset import PasswordResetToken


RUN_AUTH_V2_TESTS = os.environ.get("RUN_AUTH_V2_TESTS") == "1"
pytestmark = pytest.mark.skipif(
    not RUN_AUTH_V2_TESTS,
    reason="Set RUN_AUTH_V2_TESTS=1 for disposable PostgreSQL auth-v2 tests.",
)


@pytest.fixture(name="client")
def _client_fixture():
    """Perform the client operation."""
    names = (
        "AUTH_V2_ENABLED",
        "AUTH_V2_COOKIE_SECURE",
        "AUTH_V2_ACCESS_TOKEN_SECRET",
        "AUTH_V2_REFRESH_TOKEN_SECRET",
        "AUTH_V2_PASSWORD_RESET_SECRET",
    )
    previous_settings = {name: getattr(settings, name) for name in names}
    test_settings = {
        "AUTH_V2_ENABLED": True,
        "AUTH_V2_COOKIE_SECURE": False,
        "AUTH_V2_ACCESS_TOKEN_SECRET": "test-access-secret-" + ("a" * 32),
        "AUTH_V2_REFRESH_TOKEN_SECRET": "test-refresh-secret-" + ("b" * 32),
        "AUTH_V2_PASSWORD_RESET_SECRET": "test-reset-secret-" + ("c" * 32),
    }
    for name, value in test_settings.items():
        setattr(settings, name, value)
    try:
        with TestClient(app, raise_server_exceptions=False) as test_client:
            yield test_client
    finally:
        for name, value in previous_settings.items():
            setattr(settings, name, value)


def test_register_login_profile_and_duplicate_email(client):
    """Verify register login profile and duplicate email."""
    email = f"api-{uuid4().hex}@example.com"

    registered = client.post(
        "/api/v1/auth-v2/register",
        headers={"Origin": "http://localhost:5173"},
        json={
            "name": "API Student",
            "email": email,
            "password": "Strong-Password-123",
            "password_confirmation": "Strong-Password-123",
        },
    )

    assert registered.status_code == 201
    assert registered.json()["profile"]["role"] == "STUDENT"
    assert registered.json()["access_token"]
    assert "campusloop_refresh" in registered.cookies
    assert "campusloop_csrf" in registered.cookies
    assert registered.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert registered.headers["access-control-allow-credentials"] == "true"

    duplicate = client.post(
        "/api/v1/auth-v2/register",
        json={
            "name": "Duplicate Student",
            "email": email,
            "password": "Another-Password-123",
            "password_confirmation": "Another-Password-123",
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "EMAIL_ALREADY_EXISTS"

    failed = client.post(
        "/api/v1/auth-v2/login",
        json={
            "email": email,
            "password": "Wrong-Password-123",
        },
    )
    assert failed.status_code == 401
    assert failed.json()["detail"]["code"] == "INVALID_CREDENTIALS"

    logged_in = client.post(
        "/api/v1/auth-v2/login",
        json={
            "email": email,
            "password": "Strong-Password-123",
        },
    )
    assert logged_in.status_code == 200

    profile = client.get(
        "/api/v1/auth-v2/profile",
        headers={"Authorization": f"Bearer {logged_in.json()['access_token']}"},
    )
    assert profile.status_code == 200
    assert profile.json()["email"] == email

    csrf = client.cookies.get(settings.AUTH_V2_CSRF_COOKIE_NAME)
    refreshed = client.post(
        "/api/v1/auth-v2/refresh",
        headers={"X-CSRF-Token": csrf},
    )
    assert refreshed.status_code == 200


def test_profile_update_rbac_and_refresh_cookies(client):
    """Verify profile update rbac and refresh cookies."""
    email = f"rbac-{uuid4().hex}@example.com"
    registered = client.post(
        "/api/v1/auth-v2/register",
        json={
            "name": "RBAC Student",
            "email": email,
            "password": "Strong-Password-123",
            "password_confirmation": "Strong-Password-123",
        },
    )
    token = registered.json()["access_token"]

    updated = client.patch(
        "/api/v1/auth-v2/profile",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "display_name": "Updated Student",
            "department": "Computer Science",
            "year": 3,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["display_name"] == "Updated Student"

    denied = client.get(
        "/api/v1/auth-v2/admin/guard-check",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "INSUFFICIENT_PERMISSIONS"

    csrf = client.cookies.get("campusloop_csrf")
    invalid_csrf = client.post(
        "/api/v1/auth-v2/refresh",
        headers={"X-CSRF-Token": "invalid-csrf-token"},
    )
    assert invalid_csrf.status_code == 403
    assert invalid_csrf.json()["detail"]["code"] == "CSRF_TOKEN_INVALID"

    refreshed = client.post(
        "/api/v1/auth-v2/refresh",
        headers={"X-CSRF-Token": csrf},
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"]


def test_refresh_without_refresh_cookie_returns_unauthorized(client):
    """Verify refresh without refresh cookie returns unauthorized."""
    csrf = "valid-csrf-token"
    client.cookies.set(settings.AUTH_V2_CSRF_COOKIE_NAME, csrf, path="/")

    response = client.post(
        "/api/v1/auth-v2/refresh",
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_REFRESH_TOKEN"


def test_refresh_rejects_missing_csrf_and_password_reset_is_explicit(client):
    """Verify refresh rejects missing csrf and password reset is explicit."""
    email = f"csrf-{uuid4().hex}@example.com"
    registered = client.post(
        "/api/v1/auth-v2/register",
        json={
            "name": "CSRF Student",
            "email": email,
            "password": "Strong-Password-123",
            "password_confirmation": "Strong-Password-123",
        },
    )
    assert registered.status_code == 201

    rejected = client.post("/api/v1/auth-v2/refresh")
    assert rejected.status_code == 403
    assert rejected.json()["detail"]["code"] == "CSRF_TOKEN_INVALID"

    reset_request = client.post(
        "/api/v1/auth-v2/password-reset/request", json={"email": email}
    )
    assert reset_request.status_code == 200
    assert reset_request.json()["message"] == (
        "If an account exists, password reset instructions will be sent."
    )
    unknown_reset_request = client.post(
        "/api/v1/auth-v2/password-reset/request",
        json={"email": f"missing-{uuid4().hex}@example.com"},
    )
    assert unknown_reset_request.status_code == reset_request.status_code
    assert unknown_reset_request.json() == reset_request.json()


def test_imported_user_recovers_password_without_losing_identity(
    client,
    monkeypatch,
    caplog,
):
    """Verify imported user recovers password without losing identity."""
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.fail("TEST_DATABASE_URL is required for disposable PostgreSQL.")

    campus_id = uuid4()
    user_id = uuid4()
    legacy_uid = f"firebase-{uuid4().hex}"
    email = f"imported-{uuid4().hex}@example.com"

    async def seed_imported_user():
        """Perform the seed imported user operation."""
        engine = create_async_engine(database_url, poolclass=NullPool)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as db:
                db.add(
                    Campus(
                        id=campus_id,
                        name="Recovery Test Campus",
                        code=f"REC-{uuid4().hex[:8]}",
                        address_line1="1 Test Road",
                        city="Test City",
                        state="Test State",
                        postal_code="100001",
                        country="Testland",
                    )
                )
                db.add(
                    User(
                        id=user_id,
                        legacy_firebase_uid=legacy_uid,
                        email=email,
                        password_hash=None,
                        display_name="Imported Faculty",
                        role=UserRole.FACULTY,
                        status=UserStatus.ACTIVE,
                        email_verified=True,
                        campus_id=campus_id,
                    )
                )
                await db.commit()
        finally:
            await engine.dispose()

    asyncio.run(seed_imported_user())

    delivered_tokens = []

    async def capture_email(recipient, token):
        """Perform the capture email operation."""
        delivered_tokens.append((recipient, token))

    monkeypatch.setattr(auth_v2, "send_password_reset_email", capture_email)

    cannot_login_before_recovery = client.post(
        "/api/v1/auth-v2/login",
        json={"email": email, "password": "Strong-Password-123"},
    )
    assert cannot_login_before_recovery.status_code == 401

    requested = client.post(
        "/api/v1/auth-v2/password-reset/request",
        json={"email": email},
    )
    unknown = client.post(
        "/api/v1/auth-v2/password-reset/request",
        json={"email": f"unknown-{uuid4().hex}@example.com"},
    )
    assert requested.status_code == unknown.status_code == 200
    assert requested.json() == unknown.json()
    assert len(delivered_tokens) == 1
    recipient, token = delivered_tokens[0]
    assert recipient == email
    assert token not in caplog.text
    assert email not in caplog.text

    async def read_reset_record():
        """Perform the read reset record operation."""
        engine = create_async_engine(database_url, poolclass=NullPool)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as db:
                return await db.scalar(
                    select(PasswordResetToken).where(
                        PasswordResetToken.user_id == user_id,
                    )
                )
        finally:
            await engine.dispose()

    reset_record = asyncio.run(read_reset_record())
    assert reset_record is not None
    assert reset_record.token_hash == sha256_token(token)
    assert reset_record.token_hash != token

    completed = client.post(
        "/api/v1/auth-v2/password-reset/confirm",
        json={
            "token": token,
            "password": "New-Imported-Password-123",
            "password_confirmation": "New-Imported-Password-123",
        },
    )
    assert completed.status_code == 200
    reused = client.post(
        "/api/v1/auth-v2/password-reset/confirm",
        json={
            "token": token,
            "password": "Another-Imported-Password-123",
            "password_confirmation": "Another-Imported-Password-123",
        },
    )
    assert reused.status_code == 400

    login = client.post(
        "/api/v1/auth-v2/login",
        json={"email": email, "password": "New-Imported-Password-123"},
    )
    assert login.status_code == 200
    profile = login.json()["profile"]
    assert profile["id"] == str(user_id)
    assert profile["role"] == UserRole.FACULTY.value
    assert profile["campus_id"] == str(campus_id)
    assert profile["display_name"] == "Imported Faculty"

    delivered_tokens.clear()
    client.post(
        "/api/v1/auth-v2/password-reset/request",
        json={"email": email},
    )
    expired_token = delivered_tokens[0][1]

    async def expire_reset_record():
        """Perform the expire reset record operation."""
        engine = create_async_engine(database_url, poolclass=NullPool)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as db:
                record = await db.scalar(
                    select(PasswordResetToken).where(
                        PasswordResetToken.token_hash == sha256_token(expired_token),
                    )
                )
                assert record is not None
                record.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                await db.commit()
        finally:
            await engine.dispose()

    asyncio.run(expire_reset_record())
    expired = client.post(
        "/api/v1/auth-v2/password-reset/confirm",
        json={
            "token": expired_token,
            "password": "Another-Imported-Password-123",
            "password_confirmation": "Another-Imported-Password-123",
        },
    )
    assert expired.status_code == 400


def test_logout_all_revokes_sessions_and_logout_requires_csrf(client):
    """Verify logout all revokes sessions and logout requires csrf."""
    email = f"logout-{uuid4().hex}@example.com"
    registered = client.post(
        "/api/v1/auth-v2/register",
        json={
            "name": "Logout Student",
            "email": email,
            "password": "Strong-Password-123",
            "password_confirmation": "Strong-Password-123",
        },
    )
    token = registered.json()["access_token"]

    missing_csrf = client.post("/api/v1/auth-v2/logout")
    assert missing_csrf.status_code == 403

    logout_all = client.post(
        "/api/v1/auth-v2/logout-all",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert logout_all.status_code == 200
    assert logout_all.json()["revoked_sessions"] >= 1

    revoked_profile = client.get(
        "/api/v1/auth-v2/profile",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert revoked_profile.status_code == 401
