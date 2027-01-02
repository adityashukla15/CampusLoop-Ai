"""Store migration projections and preserve source image metadata.

Revision ID: 20261228_0007
Revises: 02c5f37b09b9
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261228_0007"
down_revision = "02c5f37b09b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve migration parity for source identity and image metadata."""

    op.alter_column(
        "firestore_migration_documents",
        "source_document_id",
        existing_type=sa.String(length=128),
        type_=sa.Text(),
        existing_nullable=False,
    )
    op.add_column(
        "firestore_migration_documents",
        sa.Column("target_checksum", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "firestore_migration_documents",
        sa.Column("transformations", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    op.alter_column(
        "lost_found_images",
        "provider_file_path",
        existing_type=sa.String(length=255),
        nullable=True,
    )
    op.add_column(
        "lost_found_images",
        sa.Column("source_image_id", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "lost_found_images",
        sa.Column("source_file_name", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "lost_found_images",
        sa.Column("source_url", sa.Text(), nullable=True),
    )
    op.add_column(
        "lost_found_images",
        sa.Column("uploaded_by_user_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "lost_found_images",
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_lost_found_images_uploaded_by_user_id_users",
        "lost_found_images",
        "users",
        ["uploaded_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "uq_lost_found_images_source_image",
        "lost_found_images",
        ["report_id", "source_image_id"],
        unique=True,
        postgresql_where=sa.text("source_image_id IS NOT NULL"),
    )

    op.add_column(
        "user_devices",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "notification_deliveries",
        sa.Column("notification_type", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "notification_deliveries",
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Remove Firestore migration parity metadata."""

    op.drop_column("notification_deliveries", "sent_at")
    op.drop_column("notification_deliveries", "notification_type")
    op.drop_column("user_devices", "last_seen_at")
    op.drop_index("uq_lost_found_images_source_image", table_name="lost_found_images")
    op.drop_constraint(
        "fk_lost_found_images_uploaded_by_user_id_users",
        "lost_found_images",
        type_="foreignkey",
    )
    op.drop_column("lost_found_images", "uploaded_at")
    op.drop_column("lost_found_images", "uploaded_by_user_id")
    op.drop_column("lost_found_images", "source_url")
    op.drop_column("lost_found_images", "source_file_name")
    op.drop_column("lost_found_images", "source_image_id")
    op.alter_column(
        "lost_found_images",
        "provider_file_path",
        existing_type=sa.String(length=255),
        nullable=False,
    )
    op.drop_column("firestore_migration_documents", "transformations")
    op.drop_column("firestore_migration_documents", "target_checksum")
    op.alter_column(
        "firestore_migration_documents",
        "source_document_id",
        existing_type=sa.Text(),
        type_=sa.String(length=128),
        existing_nullable=False,
    )
