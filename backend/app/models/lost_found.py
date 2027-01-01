"""Provide lost found application functionality."""

from datetime import date, datetime
from enum import Enum
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.base import TimestampMixin, UUIDMixin


class ReportType(str, Enum):
    """Represent ReportType data and behavior."""

    LOST = "LOST"
    FOUND = "FOUND"


class ReportCategory(str, Enum):
    """Represent ReportCategory data and behavior."""

    ELECTRONICS = "ELECTRONICS"
    CLOTHING = "CLOTHING"
    BOOKS = "BOOKS"
    ACCESSORIES = "ACCESSORIES"
    DOCUMENTS = "DOCUMENTS"
    KEYS = "KEYS"
    BAGS = "BAGS"
    WATER_BOTTLES = "WATER_BOTTLES"
    OTHER = "OTHER"


class ReportStatus(str, Enum):
    """Represent ReportStatus data and behavior."""

    OPEN = "OPEN"
    MATCHED = "MATCHED"
    CLAIM_PENDING = "CLAIM_PENDING"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class ClaimStatus(str, Enum):
    """Represent ClaimStatus data and behavior."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    DISPUTED = "DISPUTED"


class LostFoundReport(UUIDMixin, TimestampMixin, Base):
    """Represent LostFoundReport data and behavior."""

    __tablename__ = "lost_found_reports"

    campus_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("campuses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reporter_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    report_type: Mapped[ReportType] = mapped_column(nullable=False)
    item_title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[ReportCategory] = mapped_column(nullable=False)
    location: Mapped[str] = mapped_column(String(300), nullable=False)
    lost_found_date: Mapped[date] = mapped_column(nullable=False)
    item_characteristics: Mapped[dict] = mapped_column(
        JSONB, default=dict, nullable=False
    )
    status: Mapped[ReportStatus] = mapped_column(
        default=ReportStatus.OPEN, nullable=False
    )

    __table_args__ = (
        Index(
            "ix_lost_found_reports_campus_status", "campus_id", "status", "created_at"
        ),
        Index("ix_lost_found_reports_type_category", "report_type", "category"),
    )


class LostFoundImage(UUIDMixin, TimestampMixin, Base):
    """Represent LostFoundImage data and behavior."""

    __tablename__ = "lost_found_images"

    report_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("lost_found_reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider_file_id: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False
    )
    provider_file_path: Mapped[str | None] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    source_image_id: Mapped[str | None] = mapped_column(String(128))
    source_file_name: Mapped[str | None] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(Text)
    uploaded_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "uq_lost_found_images_source_image",
            "report_id",
            "source_image_id",
            unique=True,
            postgresql_where="source_image_id IS NOT NULL",
        ),
    )


class LostFoundClaim(UUIDMixin, TimestampMixin, Base):
    """Represent LostFoundClaim data and behavior."""

    __tablename__ = "lost_found_claims"

    report_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("lost_found_reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    claimant_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    campus_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("campuses.id", ondelete="CASCADE"),
        nullable=False,
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    status: Mapped[ClaimStatus] = mapped_column(
        default=ClaimStatus.PENDING, nullable=False
    )
    reviewer_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "uq_lost_found_claim_active",
            "report_id",
            "claimant_user_id",
            unique=True,
            postgresql_where="status IN ('PENDING', 'DISPUTED')",
        ),
        Index(
            "ix_lost_found_claims_report_status", "report_id", "status", "created_at"
        ),
    )


class LostFoundMatch(UUIDMixin, TimestampMixin, Base):
    """Represent LostFoundMatch data and behavior."""

    __tablename__ = "lost_found_matches"

    source_report_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("lost_found_reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    candidate_report_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("lost_found_reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    similarity_score: Mapped[float] = mapped_column(nullable=False)
    confidence_score: Mapped[float] = mapped_column(nullable=False)
    matching_factors: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index(
            "uq_lost_found_match_pair",
            "source_report_id",
            "candidate_report_id",
            unique=True,
        ),
        Index(
            "ix_lost_found_matches_source_score", "source_report_id", "similarity_score"
        ),
    )
