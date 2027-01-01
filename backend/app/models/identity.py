"""Provide identity application functionality."""

from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.base import TimestampMixin, UUIDMixin


class UserRole(str, Enum):
    """Represent UserRole data and behavior."""

    STUDENT = "STUDENT"
    FACULTY = "FACULTY"
    STAFF = "STAFF"
    ADMIN = "ADMIN"


class UserStatus(str, Enum):
    """Represent UserStatus data and behavior."""

    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class User(UUIDMixin, TimestampMixin, Base):
    """Represent User data and behavior."""

    __tablename__ = "users"

    legacy_firebase_uid: Mapped[str | None] = mapped_column(String(128), unique=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str | None] = mapped_column(String(100))
    photo_url: Mapped[str | None] = mapped_column(String(2048))
    department: Mapped[str | None] = mapped_column(String(100))
    year: Mapped[int | None]
    role: Mapped[UserRole] = mapped_column(default=UserRole.STUDENT, nullable=False)
    status: Mapped[UserStatus] = mapped_column(
        default=UserStatus.ACTIVE, nullable=False
    )
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    campus_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("campuses.id", ondelete="SET NULL")
    )

    campus: Mapped[Optional["Campus"]] = relationship(back_populates="users")

    __table_args__ = (
        CheckConstraint("year IS NULL OR year BETWEEN 1 AND 10", name="valid_year"),
        Index("ix_users_role_status", "role", "status"),
        Index("ix_users_email", "email"),
    )


class AuthSession(UUIDMixin, TimestampMixin, Base):
    """Represent AuthSession data and behavior."""

    __tablename__ = "auth_sessions"

    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_name: Mapped[str | None] = mapped_column(String(100))
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    user_agent_hash: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(100))

    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class RefreshToken(UUIDMixin, TimestampMixin, Base):
    """Represent RefreshToken data and behavior."""

    __tablename__ = "refresh_tokens"

    session_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("auth_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    family_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_token_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("refresh_tokens.id", ondelete="SET NULL")
    )

    session: Mapped["AuthSession"] = relationship(back_populates="refresh_tokens")

    __table_args__ = (Index("ix_refresh_tokens_token_hash", "token_hash"),)
