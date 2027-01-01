"""Provide auth v2 application functionality."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import Settings, get_settings


password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)


class AuthV2ConfigurationError(RuntimeError):
    """Represent AuthV2ConfigurationError data and behavior."""

    pass


def _secret(settings: Settings, name: str) -> str:
    """Perform the secret operation."""
    value = getattr(settings, name)
    if not value:
        raise AuthV2ConfigurationError(f"{name} is not configured.")
    if settings.APP_ENV == "production" and len(value) < 32:
        raise AuthV2ConfigurationError(f"{name} is too weak.")
    return value


def hash_password(password: str) -> str:
    """Perform the hash password operation."""
    return password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Perform the verify password operation."""
    try:
        password_hasher.verify(password_hash, password)
        if password_hasher.check_needs_rehash(password_hash):
            return True
        return True
    except (VerifyMismatchError, InvalidHashError, ValueError):
        return False


def sha256_token(token: str) -> str:
    """Perform the sha256 token operation."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_token() -> str:
    """Perform the generate token operation."""
    return secrets.token_urlsafe(48)


def create_access_token(
    user_id: UUID,
    role: str,
    session_id: UUID,
    settings: Settings | None = None,
) -> str:
    """Create access token."""
    active_settings = settings or get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "sid": str(session_id),
        "role": role,
        "iss": active_settings.AUTH_V2_ISSUER,
        "aud": active_settings.AUTH_V2_AUDIENCE,
        "iat": now,
        "exp": now + timedelta(minutes=active_settings.AUTH_V2_ACCESS_TOKEN_MINUTES),
        "jti": str(uuid4()),
    }
    return jwt.encode(
        payload,
        _secret(active_settings, "AUTH_V2_ACCESS_TOKEN_SECRET"),
        algorithm="HS256",
    )


def decode_access_token(token: str, settings: Settings | None = None) -> dict:
    """Perform the decode access token operation."""
    active_settings = settings or get_settings()
    return jwt.decode(
        token,
        _secret(active_settings, "AUTH_V2_ACCESS_TOKEN_SECRET"),
        algorithms=["HS256"],
        issuer=active_settings.AUTH_V2_ISSUER,
        audience=active_settings.AUTH_V2_AUDIENCE,
        options={"require": ["sub", "sid", "role", "exp", "iat", "iss", "aud"]},
    )


def create_password_reset_token(
    user_id: UUID,
    settings: Settings | None = None,
) -> str:
    """Create password reset token."""
    active_settings = settings or get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "purpose": "password-reset",
        "iss": active_settings.AUTH_V2_ISSUER,
        "aud": active_settings.AUTH_V2_AUDIENCE,
        "iat": now,
        "exp": now + timedelta(minutes=active_settings.AUTH_V2_PASSWORD_RESET_MINUTES),
        "jti": str(uuid4()),
    }
    return jwt.encode(
        payload,
        _secret(active_settings, "AUTH_V2_PASSWORD_RESET_SECRET"),
        algorithm="HS256",
    )


def decode_password_reset_token(token: str, settings: Settings | None = None) -> dict:
    """Perform the decode password reset token operation."""
    active_settings = settings or get_settings()
    payload = jwt.decode(
        token,
        _secret(active_settings, "AUTH_V2_PASSWORD_RESET_SECRET"),
        algorithms=["HS256"],
        issuer=active_settings.AUTH_V2_ISSUER,
        audience=active_settings.AUTH_V2_AUDIENCE,
        options={"require": ["sub", "purpose", "exp", "iat", "jti"]},
    )
    if payload.get("purpose") != "password-reset":
        raise jwt.InvalidTokenError("Invalid password reset purpose.")
    return payload
