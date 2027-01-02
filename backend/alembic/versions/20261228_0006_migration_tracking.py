"""Track resumable Firestore migration documents.

Revision ID: 20261228_0006
Revises: 20261228_0005
"""

from alembic import op
import sqlalchemy as sa


revision = "20261228_0006"
down_revision = "20261228_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create resumable Firestore migration tracking tables."""

    op.create_table(
        "firestore_migration_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_collection", sa.String(length=100), nullable=False),
        sa.Column("source_document_id", sa.String(length=128), nullable=False),
        sa.Column("target_table", sa.String(length=100), nullable=False),
        sa.Column("target_id", sa.String(length=128), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_collection",
            "source_document_id",
            name="uq_firestore_migration_source",
        ),
    )
    op.create_index(
        "ix_firestore_migration_status",
        "firestore_migration_documents",
        ["source_collection", "status"],
    )


def downgrade() -> None:
    """Remove Firestore migration tracking tables."""

    op.drop_index("ix_firestore_migration_status", table_name="firestore_migration_documents")
    op.drop_table("firestore_migration_documents")
