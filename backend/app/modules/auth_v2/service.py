"""Provide service application functionality."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_v2 import (
    create_access_token,
    create_password_reset_token,
    decode_password_reset_token,
    generate_token,
    hash_password,
    sha256_token,
    verify_password,
)
from app.core.config import Settings, get_settings
from app.models.identity import AuthSession, RefreshToken, User, UserRole, UserStatus
from app.models.password_reset import PasswordResetToken


class AuthV2Error(Exception):
    """Represent AuthV2Error data and behavior."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class AuthV2Service:
    """Represent AuthV2Service data and behavior."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()

    async def register(
        self, name: str, email: str, password: str
    ) -> tuple[User, AuthSession, str, str]:
        """Perform the register operation."""
        existing = await self.session.scalar(select(User).where(User.email == email))
        if existing:
            raise AuthV2Error(
                409,
                "EMAIL_ALREADY_EXISTS",
                "An account with this email already exists.",
            )

        user = User(
            email=email,
            password_hash=hash_password(password),
            display_name=name,
            role=UserRole.STUDENT,
            status=UserStatus.ACTIVE,
            email_verified=False,
        )
        self.session.add(user)
        await self.session.flush()

        session, refresh_token = await self._create_session(user)
        access_token = create_access_token(
            user.id, user.role.value, session.id, self.settings
        )
        return user, session, access_token, refresh_token

    async def login(
        self, email: str, password: str
    ) -> tuple[User, AuthSession, str, str]:
        """Perform the login operation."""
        user = await self.session.scalar(select(User).where(User.email == email))
        if user is None or user.password_hash is None:
            raise AuthV2Error(
                401, "INVALID_CREDENTIALS", "Email or password is incorrect."
            )
        if not verify_password(user.password_hash, password):
            raise AuthV2Error(
                401, "INVALID_CREDENTIALS", "Email or password is incorrect."
            )
        if user.status != UserStatus.ACTIVE:
            raise AuthV2Error(403, "ACCOUNT_SUSPENDED", "This account is not active.")

        session, refresh_token = await self._create_session(user)
        access_token = create_access_token(
            user.id, user.role.value, session.id, self.settings
        )
        return user, session, access_token, refresh_token

    async def _create_session(self, user: User) -> tuple[AuthSession, str]:
        """Create session."""
        now = datetime.now(timezone.utc)
        session = AuthSession(
            user_id=user.id,
            expires_at=now + timedelta(days=self.settings.AUTH_V2_REFRESH_TOKEN_DAYS),
        )
        self.session.add(session)
        await self.session.flush()

        raw_refresh = generate_token()
        family_id = uuid4()
        refresh = RefreshToken(
            session_id=session.id,
            user_id=user.id,
            token_hash=sha256_token(raw_refresh),
            family_id=family_id,
            expires_at=session.expires_at,
        )
        self.session.add(refresh)
        await self.session.flush()
        await self.session.commit()
        return session, raw_refresh

    async def rotate_refresh(
        self, raw_refresh: str
    ) -> tuple[User, AuthSession, str, str]:
        """Perform the rotate refresh operation."""
        token_hash = sha256_token(raw_refresh)
        refresh = await self.session.scalar(
            select(RefreshToken)
            .where(RefreshToken.token_hash == token_hash)
            .with_for_update()
        )
        if refresh is None:
            raise AuthV2Error(
                401, "INVALID_REFRESH_TOKEN", "Refresh token is invalid or expired."
            )

        now = datetime.now(timezone.utc)
        session = await self.session.get(AuthSession, refresh.session_id)
        user = await self.session.get(User, refresh.user_id)

        if refresh.revoked_at is not None or refresh.consumed_at is not None:
            await self._revoke_family(refresh.family_id, now)
            await self.session.commit()
            raise AuthV2Error(
                401,
                "REFRESH_TOKEN_REUSE",
                "Refresh token reuse detected. The session was revoked.",
            )

        if (
            session is None
            or session.revoked_at is not None
            or session.expires_at <= now
        ):
            raise AuthV2Error(401, "SESSION_REVOKED", "Session is revoked or expired.")
        if refresh.expires_at <= now:
            raise AuthV2Error(
                401, "REFRESH_TOKEN_EXPIRED", "Refresh token has expired."
            )
        if user is None or user.status != UserStatus.ACTIVE:
            raise AuthV2Error(403, "ACCOUNT_SUSPENDED", "This account is not active.")

        refresh.consumed_at = now

        raw_next = generate_token()
        replacement = RefreshToken(
            session_id=session.id,
            user_id=user.id,
            token_hash=sha256_token(raw_next),
            family_id=refresh.family_id,
            expires_at=session.expires_at,
        )
        self.session.add(replacement)
        await self.session.flush()
        refresh.replaced_by_token_id = replacement.id

        access_token = create_access_token(
            user.id, user.role.value, session.id, self.settings
        )
        await self.session.commit()
        return user, session, access_token, raw_next

    async def _revoke_family(self, family_id: UUID, now: datetime) -> None:
        """Perform the revoke family operation."""
        result = await self.session.execute(
            select(RefreshToken)
            .where(RefreshToken.family_id == family_id)
            .with_for_update()
        )
        family_tokens = result.scalars().all()
        for token in family_tokens:
            token.revoked_at = now
        session_ids = {token.session_id for token in family_tokens}
        if session_ids:
            for session_id in session_ids:
                session = await self.session.get(AuthSession, session_id)
                if session:
                    session.revoked_at = now
                    session.revoked_reason = "refresh_token_reuse"

    async def logout(self, raw_refresh: str) -> None:
        """Perform the logout operation."""
        refresh = await self.session.scalar(
            select(RefreshToken)
            .where(RefreshToken.token_hash == sha256_token(raw_refresh))
            .with_for_update()
        )
        if refresh is None:
            raise AuthV2Error(401, "INVALID_REFRESH_TOKEN", "Refresh token is invalid.")
        now = datetime.now(timezone.utc)
        await self._revoke_family(refresh.family_id, now)
        await self.session.commit()

    async def logout_all(self, user_id: UUID) -> int:
        """Perform the logout all operation."""
        now = datetime.now(timezone.utc)
        result = await self.session.execute(
            select(AuthSession)
            .where(
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
            )
            .with_for_update()
        )
        sessions = result.scalars().all()
        for session in sessions:
            session.revoked_at = now
            session.revoked_reason = "logout_all"
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await self.session.commit()
        return len(sessions)

    async def request_password_reset(self, email: str) -> str | None:
        """Perform the request password reset operation."""
        user = await self.session.scalar(select(User).where(User.email == email))
        if user is None:
            return None
        now = datetime.now(timezone.utc)
        await self.session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.expires_at > now,
            )
            .values(expires_at=now)
        )
        raw_token = create_password_reset_token(user.id, self.settings)
        record = PasswordResetToken(
            user_id=user.id,
            token_hash=sha256_token(raw_token),
            expires_at=now
            + timedelta(minutes=self.settings.AUTH_V2_PASSWORD_RESET_MINUTES),
        )
        self.session.add(record)
        await self.session.commit()
        return raw_token

    async def invalidate_password_reset_token(self, raw_token: str) -> None:
        """Perform the invalidate password reset token operation."""
        await self.session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.token_hash == sha256_token(raw_token),
                PasswordResetToken.used_at.is_(None),
            )
            .values(expires_at=datetime.now(timezone.utc))
        )
        await self.session.commit()

    async def confirm_password_reset(self, raw_token: str, new_password: str) -> None:
        """Perform the confirm password reset operation."""
        try:
            payload = decode_password_reset_token(raw_token, self.settings)
            user_id = UUID(payload["sub"])
        except (jwt.InvalidTokenError, ValueError):
            raise AuthV2Error(
                400,
                "INVALID_RESET_TOKEN",
                "Password reset token is invalid or expired.",
            ) from None

        token_hash = sha256_token(raw_token)
        record = await self.session.scalar(
            select(PasswordResetToken)
            .where(PasswordResetToken.token_hash == token_hash)
            .with_for_update()
        )
        now = datetime.now(timezone.utc)
        if (
            record is None
            or record.used_at is not None
            or record.expires_at <= now
            or record.user_id != user_id
        ):
            raise AuthV2Error(
                400,
                "INVALID_RESET_TOKEN",
                "Password reset token is invalid or expired.",
            )

        user = await self.session.get(User, user_id)
        if user is None:
            raise AuthV2Error(
                400,
                "INVALID_RESET_TOKEN",
                "Password reset token is invalid or expired.",
            )

        record.used_at = now
        user.password_hash = hash_password(new_password)

        session_result = await self.session.execute(
            select(AuthSession)
            .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
            .with_for_update()
        )
        for session in session_result.scalars().all():
            session.revoked_at = now
            session.revoked_reason = "password_reset"
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await self.session.commit()
