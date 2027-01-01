"""Provide queues application functionality."""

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
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.base import TimestampMixin, UUIDMixin


class QueueEntryStatus(str, Enum):
    """Represent QueueEntryStatus data and behavior."""

    WAITING = "WAITING"
    SERVING = "SERVING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class Queue(UUIDMixin, TimestampMixin, Base):
    """Represent Queue data and behavior."""

    __tablename__ = "queues"

    campus_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("campuses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    estimated_service_minutes: Mapped[int] = mapped_column(
        Integer, default=5, nullable=False
    )
    max_capacity: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_paused: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    entries: Mapped[list["QueueEntry"]] = relationship(
        back_populates="queue", cascade="all, delete-orphan"
    )
    counter: Mapped["QueueCounter | None"] = relationship(
        back_populates="queue", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "estimated_service_minutes BETWEEN 1 AND 120", name="queue_service_minutes"
        ),
        CheckConstraint(
            "max_capacity IS NULL OR max_capacity BETWEEN 1 AND 500",
            name="queue_capacity",
        ),
        Index("ix_queues_campus_active", "campus_id", "is_active"),
    )


class QueueEntry(UUIDMixin, TimestampMixin, Base):
    """Represent QueueEntry data and behavior."""

    __tablename__ = "queue_entries"

    queue_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("queues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[QueueEntryStatus] = mapped_column(
        default=QueueEntryStatus.WAITING, nullable=False
    )
    estimated_wait_minutes: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    prediction_source: Mapped[str] = mapped_column(
        String(20), default="fallback", nullable=False
    )
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    service_duration_seconds: Mapped[int | None] = mapped_column(Integer)
    queue_load_at_join: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_service_minutes_at_join: Mapped[int] = mapped_column(
        Integer, default=5, nullable=False
    )
    joined_hour_utc: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    joined_day_of_week_utc: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    actual_wait_seconds: Mapped[int | None] = mapped_column(Integer)

    queue: Mapped["Queue"] = relationship(back_populates="entries")

    __table_args__ = (
        CheckConstraint("token_number >= 1", name="queue_entry_token_positive"),
        CheckConstraint(
            "estimated_wait_minutes >= 0", name="queue_entry_wait_positive"
        ),
        CheckConstraint(
            "service_duration_seconds IS NULL OR service_duration_seconds >= 0",
            name="queue_entry_duration_positive",
        ),
        Index(
            "uq_queue_entries_active_user",
            "queue_id",
            "user_id",
            unique=True,
            postgresql_where="status IN ('WAITING', 'SERVING')",
        ),
        Index("uq_queue_entries_token", "queue_id", "token_number", unique=True),
        Index(
            "ix_queue_entries_queue_status_joined", "queue_id", "status", "joined_at"
        ),
    )


class QueueCounter(TimestampMixin, Base):
    """Represent QueueCounter data and behavior."""

    __tablename__ = "queue_counters"

    queue_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("queues.id", ondelete="CASCADE"),
        primary_key=True,
    )
    next_token: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    waiting_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    serving_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    queue: Mapped["Queue"] = relationship(back_populates="counter")

    __table_args__ = (
        CheckConstraint("next_token >= 1", name="queue_counter_next_token"),
        CheckConstraint(
            "waiting_count >= 0 AND serving_count >= 0", name="queue_counter_counts"
        ),
        CheckConstraint("version >= 1", name="queue_counter_version"),
    )
