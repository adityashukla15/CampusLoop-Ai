"""Provide content application functionality."""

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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.base import TimestampMixin, UUIDMixin


class AnnouncementCategory(str, Enum):
    """Represent AnnouncementCategory data and behavior."""

    GENERAL = "GENERAL"
    ACADEMIC = "ACADEMIC"
    EXAMINATION = "EXAMINATION"
    PLACEMENT = "PLACEMENT"
    HOLIDAY = "HOLIDAY"
    EMERGENCY = "EMERGENCY"
    OTHER = "OTHER"
    EXAM = "EXAM"
    EVENT = "EVENT"
    SAFETY = "SAFETY"
    MAINTENANCE = "MAINTENANCE"


class AnnouncementPriority(str, Enum):
    """Represent AnnouncementPriority data and behavior."""

    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    URGENT = "URGENT"


class AnnouncementStatus(str, Enum):
    """Represent AnnouncementStatus data and behavior."""

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


class AudienceRole(str, Enum):
    """Represent AudienceRole data and behavior."""

    STUDENT = "STUDENT"
    FACULTY = "FACULTY"
    STAFF = "STAFF"


class Announcement(UUIDMixin, TimestampMixin, Base):
    """Represent Announcement data and behavior."""

    __tablename__ = "announcements"

    campus_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("campuses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[AnnouncementCategory] = mapped_column(nullable=False)
    priority: Mapped[AnnouncementPriority] = mapped_column(nullable=False)
    target_roles: Mapped[list[str]] = mapped_column(ARRAY(String(20)), nullable=False)
    status: Mapped[AnnouncementStatus] = mapped_column(
        default=AnnouncementStatus.DRAFT, nullable=False
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "ix_announcements_campus_status_published",
            "campus_id",
            "status",
            "published_at",
        ),
    )


class EventStatus(str, Enum):
    """Represent EventStatus data and behavior."""

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"


class EventCategory(str, Enum):
    """Represent EventCategory data and behavior."""

    ACADEMIC = "ACADEMIC"
    WORKSHOP = "WORKSHOP"
    HACKATHON = "HACKATHON"
    CULTURAL = "CULTURAL"
    SPORTS = "SPORTS"
    SEMINAR = "SEMINAR"
    OTHER = "OTHER"


class Event(UUIDMixin, TimestampMixin, Base):
    """Represent Event data and behavior."""

    __tablename__ = "events"

    campus_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("campuses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[EventCategory] = mapped_column(nullable=False)
    location: Mapped[str] = mapped_column(String(250), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    registration_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    capacity: Mapped[int | None] = mapped_column(Integer)
    registered_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    target_roles: Mapped[list[str]] = mapped_column(ARRAY(String(20)), nullable=False)
    status: Mapped[EventStatus] = mapped_column(
        default=EventStatus.DRAFT, nullable=False
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "capacity IS NULL OR capacity BETWEEN 1 AND 100000", name="event_capacity"
        ),
        CheckConstraint("registered_count >= 0", name="event_registered_count"),
        CheckConstraint("ends_at > starts_at", name="event_time_range"),
        Index("ix_events_campus_status_starts", "campus_id", "status", "starts_at"),
    )


class EventRegistration(UUIDMixin, TimestampMixin, Base):
    """Represent EventRegistration data and behavior."""

    __tablename__ = "event_registrations"

    event_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_event_registration_event_user", "event_id", "user_id", unique=True),
        Index("ix_event_registrations_event_registered", "event_id", "registered_at"),
    )
