"""Provide migration application functionality."""

from sqlalchemy import Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.base import TimestampMixin, UUIDMixin


class FirestoreMigrationDocument(UUIDMixin, TimestampMixin, Base):
    """Represent FirestoreMigrationDocument data and behavior."""

    __tablename__ = "firestore_migration_documents"

    source_collection: Mapped[str] = mapped_column(String(100), nullable=False)
    source_document_id: Mapped[str] = mapped_column(Text, nullable=False)
    target_table: Mapped[str] = mapped_column(String(100), nullable=False)
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    target_checksum: Mapped[str | None] = mapped_column(String(64))
    transformations: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "source_collection",
            "source_document_id",
            name="uq_firestore_migration_source",
        ),
        Index("ix_firestore_migration_status", "source_collection", "status"),
    )
