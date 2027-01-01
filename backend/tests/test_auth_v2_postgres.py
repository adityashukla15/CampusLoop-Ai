"""Provide test auth v2 postgres functionality and tests."""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.deps_auth_v2 import get_auth_v2_user
from app.core.auth_v2 import (
    create_access_token,
    create_password_reset_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.core.config import Settings
from app.models.identity import AuthSession, RefreshToken, User, UserRole, UserStatus
from app.models.password_reset import PasswordResetToken
from app.core.config import settings as global_settings
from app.modules.auth_v2.service import AuthV2Error, AuthV2Service


DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/campusloop_test",
)
RUN_AUTH_V2_TESTS = os.environ.get("RUN_AUTH_V2_TESTS") == "1"
AUTH_V2_POSTGRES_SKIP = pytest.mark.skipif(
    not RUN_AUTH_V2_TESTS,
    reason="Set RUN_AUTH_V2_TESTS=1 for disposable PostgreSQL auth-v2 tests.",
)


def test_settings_require_strong_production_secrets():
    """Verify settings require strong production secrets."""
    with pytest.raises(ValueError, match="AUTH_V2_ACCESS_TOKEN_SECRET"):
        Settings(
            APP_ENV="production",
            DATABASE_URL="postgresql+asyncpg://localhost/campusloop",
            FRONTEND_URL="https://campus.example.com",
            CORS_ORIGINS=["https://campus.example.com"],
            AUTH_V2_ENABLED=True,
            AUTH_V2_ACCESS_TOKEN_SECRET="short",
            AUTH_V2_REFRESH_TOKEN_SECRET="x" * 32,
            AUTH_V2_PASSWORD_RESET_SECRET="x" * 32,
            AUTH_V2_COOKIE_SECURE=True,
            SMTP_HOST="smtp.example.com",
            SMTP_FROM_EMAIL="no-reply@example.com",
            SMTP_STARTTLS=True,
            _env_file=None,
        )


def test_argon2_hash_is_verified_and_never_plaintext():
    """Verify argon2 hash is verified and never plaintext."""
    password = "Strong-Password-123"
    password_hash = hash_password(password)

    assert password_hash != password
    assert password_hash.startswith("$argon2")
    assert verify_password(password_hash, password)
    assert not verify_password(password_hash, "Wrong-Password-123")


@AUTH_V2_POSTGRES_SKIP
def test_registration_duplicate_login_hash_and_profile():
    """Verify registration duplicate login hash and profile."""

    async def exercise():
        """Perform the exercise operation."""
        engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(
            APP_ENV="testing",
            DATABASE_URL=DATABASE_URL,
            AUTH_V2_ACCESS_TOKEN_SECRET="a" * 32,
            AUTH_V2_REFRESH_TOKEN_SECRET="b" * 32,
            AUTH_V2_PASSWORD_RESET_SECRET="c" * 32,
            _env_file=None,
        )

        async with factory() as db:
            service = AuthV2Service(db, settings)
            email = f"register-{uuid4().hex}@example.test"
            user, session, access_token, refresh_token = await service.register(
                "Test Student", email, "Strong-Password-123"
            )

            assert user.role == UserRole.STUDENT
            assert user.password_hash.startswith("$argon2")
            assert access_token
            assert refresh_token

            payload = decode_access_token(access_token, settings)
            assert payload["sub"] == str(user.id)

            with pytest.raises(AuthV2Error) as duplicate:
                await service.register("Duplicate", email, "Strong-Password-456")
            assert duplicate.value.code == "EMAIL_ALREADY_EXISTS"

            logged_in, login_session, login_access, login_refresh = await service.login(
                email, "Strong-Password-123"
            )
            assert logged_in.id == user.id
            assert login_session.id != session.id

            with pytest.raises(AuthV2Error) as invalid:
                await service.login(email, "Wrong-Password-123")
            assert invalid.value.code == "INVALID_CREDENTIALS"

            imported_admin = User(
                email=f"imported-admin-{uuid4().hex}@example.test",
                password_hash=None,
                display_name="Imported Admin",
                role=UserRole.ADMIN,
                status=UserStatus.ACTIVE,
            )
            db.add(imported_admin)
            await db.commit()
            with pytest.raises(AuthV2Error) as missing_password:
                await service.login(imported_admin.email, "Any-Password-123")
            assert missing_password.value.status_code == 401
            assert missing_password.value.code == "INVALID_CREDENTIALS"

        await engine.dispose()

    asyncio.run(exercise())


@AUTH_V2_POSTGRES_SKIP
def test_refresh_rotation_reuse_logout_and_session_revocation():
    """Verify refresh rotation reuse logout and session revocation."""

    async def exercise():
        """Perform the exercise operation."""
        engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(
            APP_ENV="testing",
            DATABASE_URL=DATABASE_URL,
            AUTH_V2_ACCESS_TOKEN_SECRET="a" * 32,
            AUTH_V2_REFRESH_TOKEN_SECRET="b" * 32,
            AUTH_V2_PASSWORD_RESET_SECRET="c" * 32,
            _env_file=None,
        )

        async with factory() as db:
            service = AuthV2Service(db, settings)
            email = f"rotation-{uuid4().hex}@example.test"
            user, session, _, original_refresh = await service.register(
                "Rotation User", email, "Strong-Password-123"
            )

            (
                rotated_user,
                rotated_session,
                _,
                next_refresh,
            ) = await service.rotate_refresh(original_refresh)
            assert rotated_user.id == user.id
            assert rotated_session.id == session.id

            with pytest.raises(AuthV2Error) as reuse:
                await service.rotate_refresh(original_refresh)
            assert reuse.value.code == "REFRESH_TOKEN_REUSE"

            refreshed_session = await db.get(AuthSession, session.id)
            assert refreshed_session is not None
            assert refreshed_session.revoked_at is not None

            with pytest.raises(AuthV2Error):
                await service.rotate_refresh(next_refresh)

            user2, session2, _, logout_refresh = await service.register(
                "Logout User",
                f"logout-{uuid4().hex}@example.test",
                "Strong-Password-123",
            )
            await service.logout(logout_refresh)
            revoked_session = await db.get(AuthSession, session2.id)
            assert revoked_session is not None
            assert revoked_session.revoked_at is not None

            all_user, _, _, all_refresh = await service.register(
                "All User", f"all-{uuid4().hex}@example.test", "Strong-Password-123"
            )
            revoked_count = await service.logout_all(all_user.id)
            assert revoked_count >= 1

        await engine.dispose()

    asyncio.run(exercise())


@AUTH_V2_POSTGRES_SKIP
def test_expired_access_token_and_password_reset_are_single_use():
    """Verify expired access token and password reset are single use."""

    async def exercise():
        """Perform the exercise operation."""
        engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(
            APP_ENV="testing",
            DATABASE_URL=DATABASE_URL,
            AUTH_V2_ACCESS_TOKEN_SECRET="a" * 32,
            AUTH_V2_REFRESH_TOKEN_SECRET="b" * 32,
            AUTH_V2_PASSWORD_RESET_SECRET="c" * 32,
            _env_file=None,
        )

        expired_payload = {
            "sub": str(uuid4()),
            "sid": str(uuid4()),
            "role": "STUDENT",
            "iss": settings.AUTH_V2_ISSUER,
            "aud": settings.AUTH_V2_AUDIENCE,
            "iat": datetime.now(timezone.utc) - timedelta(minutes=2),
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        }
        expired_token = jwt.encode(expired_payload, "a" * 32, algorithm="HS256")
        with pytest.raises(jwt.ExpiredSignatureError):
            decode_access_token(expired_token, settings)

        async with factory() as db:
            service = AuthV2Service(db, settings)
            email = f"reset-{uuid4().hex}@example.test"
            user, session, _, refresh_token = await service.register(
                "Reset User", email, "Old-Password-123"
            )

            reset_token = create_password_reset_token(user.id, settings)
            reset_record = PasswordResetToken(
                user_id=user.id,
                token_hash=__import__(
                    "app.core.auth_v2", fromlist=["sha256_token"]
                ).sha256_token(reset_token),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
            )
            db.add(reset_record)
            await db.commit()

            await service.confirm_password_reset(reset_token, "New-Password-123")

            with pytest.raises(AuthV2Error) as reuse:
                await service.confirm_password_reset(
                    reset_token, "Another-Password-123"
                )
            assert reuse.value.code == "INVALID_RESET_TOKEN"

            refreshed_user = await db.get(User, user.id)
            assert refreshed_user is not None
            assert refreshed_user.password_hash is not None
            assert verify_password(refreshed_user.password_hash, "New-Password-123")
            assert not verify_password(refreshed_user.password_hash, "Old-Password-123")

            revoked_session = await db.get(AuthSession, session.id)
            assert revoked_session is not None
            assert revoked_session.revoked_at is not None

        await engine.dispose()

    asyncio.run(exercise())


@AUTH_V2_POSTGRES_SKIP
def test_suspended_users_and_revoked_sessions_are_rejected():
    """Verify suspended users and revoked sessions are rejected."""

    async def exercise():
        """Perform the exercise operation."""
        engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(
            APP_ENV="testing",
            DATABASE_URL=DATABASE_URL,
            AUTH_V2_ACCESS_TOKEN_SECRET="a" * 32,
            AUTH_V2_REFRESH_TOKEN_SECRET="b" * 32,
            AUTH_V2_PASSWORD_RESET_SECRET="c" * 32,
            _env_file=None,
        )

        async with factory() as db:
            service = AuthV2Service(db, settings)
            global_settings.AUTH_V2_ACCESS_TOKEN_SECRET = "a" * 32
            global_settings.AUTH_V2_REFRESH_TOKEN_SECRET = "b" * 32
            global_settings.AUTH_V2_PASSWORD_RESET_SECRET = "c" * 32

            user, session, _, _ = await service.register(
                "Suspended User",
                f"suspended-{uuid4().hex}@example.test",
                "Strong-Password-123",
            )
            access_token = create_access_token(
                user.id, user.role.value, session.id, settings
            )

            credentials = HTTPAuthorizationCredentials(
                scheme="Bearer", credentials=access_token
            )
            assert await get_auth_v2_user(credentials, db) is not None

            session.revoked_at = datetime.now(timezone.utc)
            await db.commit()

            with pytest.raises(HTTPException) as revoked:
                await get_auth_v2_user(credentials, db)
            assert revoked.value.status_code == 401

            user.status = UserStatus.SUSPENDED
            await db.commit()

            with pytest.raises(AuthV2Error) as login:
                await service.login(user.email, "Strong-Password-123")
            assert login.value.code == "ACCOUNT_SUSPENDED"

        await engine.dispose()

    asyncio.run(exercise())
