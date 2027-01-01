"""Provide deps auth v2 application functionality."""

from datetime import datetime, timezone
from secrets import compare_digest
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_v2 import decode_access_token
from app.core.config import settings
from app.database.session import get_db
from app.models.identity import AuthSession, User, UserRole, UserStatus


bearer = HTTPBearer(auto_error=False)


def auth_error(status_code: int, code: str, message: str) -> HTTPException:
    """Perform the auth error operation."""
    return HTTPException(
        status_code=status_code, detail={"code": code, "message": message}
    )


async def get_auth_v2_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Return auth v2 user."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise auth_error(401, "MISSING_TOKEN", "Authentication token is required.")
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = UUID(payload["sub"])
        session_id = UUID(payload["sid"])
    except jwt.ExpiredSignatureError:
        raise auth_error(
            401,
            "TOKEN_EXPIRED",
            "Access token has expired.",
        ) from None
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise auth_error(
            401,
            "INVALID_TOKEN",
            "Access token is invalid.",
        ) from None

    user = await db.get(User, user_id)
    session = await db.get(AuthSession, session_id)
    now = datetime.now(timezone.utc)
    if user is None:
        raise auth_error(401, "INVALID_TOKEN", "Access token is invalid.")
    if user.status != UserStatus.ACTIVE:
        raise auth_error(403, "ACCOUNT_SUSPENDED", "This account is not active.")
    if (
        session is None
        or session.user_id != user.id
        or session.revoked_at is not None
        or session.expires_at <= now
    ):
        raise auth_error(401, "SESSION_REVOKED", "Session is revoked or expired.")
    return user


def require_auth_v2_roles(*roles: UserRole):
    """Perform the require auth v2 roles operation."""

    async def guard(user: User = Depends(get_auth_v2_user)) -> User:
        """Perform the guard operation."""
        if user.role not in roles:
            raise auth_error(
                403,
                "INSUFFICIENT_PERMISSIONS",
                "You do not have permission to access this resource.",
            )
        return user

    return guard


def require_auth_v2_csrf(request: Request) -> None:
    """Perform the require auth v2 csrf operation."""
    cookie = request.cookies.get(settings.AUTH_V2_CSRF_COOKIE_NAME)
    header = request.headers.get("x-csrf-token")
    if not cookie or not header or not compare_digest(cookie, header):
        raise auth_error(403, "CSRF_TOKEN_INVALID", "A valid CSRF token is required.")
