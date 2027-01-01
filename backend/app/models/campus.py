"""Provide campus application functionality."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.base import TimestampMixin, UUIDMixin


class Campus(UUIDMixin, TimestampMixin, Base):
    """Represent Campus data and behavior."""

    __tablename__ = "campuses"

    name: Mapped[str] = mapped_column(String(150), nullable=False)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    address_line1: Mapped[str] = mapped_column(String(150), nullable=False)
    address_line2: Mapped[str | None] = mapped_column(String(150))
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    state: Mapped[str] = mapped_column(String(100), nullable=False)
    postal_code: Mapped[str] = mapped_column(String(15), nullable=False)
    country: Mapped[str] = mapped_column(String(100), nullable=False)
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    users: Mapped[list["User"]] = relationship(back_populates="campus")
    assignments: Mapped[list["CampusAssignment"]] = relationship(
        back_populates="campus",
        foreign_keys="CampusAssignment.campus_id",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint("char_length(name) >= 2", name="campus_name_length"),
        CheckConstraint("char_length(code) >= 2", name="campus_code_length"),
        Index("ix_campuses_active_name", "is_active", "name"),
        Index("ix_campuses_code", "code"),
    )


class CampusAssignment(UUIDMixin, TimestampMixin, Base):
    """Represent CampusAssignment data and behavior."""

    __tablename__ = "campus_assignments"

    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    campus_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("campuses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    previous_campus_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("campuses.id", ondelete="SET NULL")
    )
    reason: Mapped[str | None] = mapped_column(String(500))

    campus: Mapped["Campus"] = relationship(
        back_populates="assignments",
        foreign_keys="CampusAssignment.campus_id",
    )

    __table_args__ = (
        Index("ix_campus_assignments_user_created", "user_id", "created_at"),
    )
