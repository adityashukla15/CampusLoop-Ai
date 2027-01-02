"""Add stable Firestore source identity to imported audit events.

Revision ID: 20261228_0008
Revises: 20261228_0007
"""

from alembic import op
import sqlalchemy as sa


revision = "20261228_0008"
down_revision = "20261228_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add stable source identity fields to migrated audit events."""

    op.add_column(
        "audit_logs",
        sa.Column("source_collection", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("source_document_id", sa.Text(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_audit_logs_source_document",
        "audit_logs",
        ["source_collection", "source_document_id"],
    )


def downgrade() -> None:
    """Remove stable source identity fields from migrated audit events."""

    op.drop_constraint(
        "uq_audit_logs_source_document",
        "audit_logs",
        type_="unique",
    )
    op.drop_column("audit_logs", "source_document_id")
    op.drop_column("audit_logs", "source_collection")
