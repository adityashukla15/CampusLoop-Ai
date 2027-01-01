"""Provide notifications application functionality."""

from datetime import datetime
from enum import Enum
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.base import TimestampMixin, UUIDMixin


class NotificationType(str, Enum):
    """Represent NotificationType data and behavior."""

    QUEUE_JOINED = "QUEUE_JOINED"
    QUEUE_SERVING = "QUEUE_SERVING"
    QUEUE_COMPLETED = "QUEUE_COMPLETED"
    QUEUE_CANCELLED = "QUEUE_CANCELLED"
    QUEUE_APPROACHING = "QUEUE_APPROACHING"
    QUEUE_DELAYED = "QUEUE_DELAYED"
    QUEUE_OVERLOADED = "QUEUE_OVERLOADED"
    SYSTEM = "SYSTEM"


class DevicePlatform(str, Enum):
    """Represent DevicePlatform data and behavior."""

    ANDROID = "ANDROID"
    IOS = "IOS"
    WEB = "WEB"


class DeviceProvider(str, Enum):
    """Represent DeviceProvider data and behavior."""

    FCM = "FCM"
    WEB_PUSH = "WEB_PUSH"


class Notification(UUIDMixin, TimestampMixin, Base):
    """Represent Notification data and behavior."""

    __tablename__ = "notifications"

    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    type: Mapped[NotificationType] = mapped_column(nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    event_key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_notifications_user_read_created", "user_id", "is_read", "created_at"),
    )


class UserDevice(UUIDMixin, TimestampMixin, Base):
    """Represent UserDevice data and behavior."""

    __tablename__ = "user_devices"

    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    encrypted_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_subscription: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str] = mapped_column(
        String(20),
        default=DeviceProvider.FCM.value,
        server_default=DeviceProvider.FCM.value,
        nullable=False,
    )
    platform: Mapped[DevicePlatform] = mapped_column(nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NotificationPreferences(UUIDMixin, TimestampMixin, Base):
    """Represent NotificationPreferences data and behavior."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    push_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    enabled_types: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)


class NotificationOutbox(UUIDMixin, TimestampMixin, Base):
    """Represent NotificationOutbox data and behavior."""

    __tablename__ = "notification_outbox"

    notification_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("notifications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_by: Mapped[str | None] = mapped_column(String(100))
    fence_token: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error_code: Mapped[str | None] = mapped_column(String(100))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("attempts >= 0", name="notification_outbox_attempts"),
        CheckConstraint("max_attempts >= 1", name="notification_outbox_max_attempts"),
        CheckConstraint("fence_token >= 0", name="notification_outbox_fence"),
        Index(
            "ix_notification_outbox_status_attempt",
            "status",
            "next_attempt_at",
            "attempts",
        ),
    )
