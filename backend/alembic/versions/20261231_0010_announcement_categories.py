"""Add frontend announcement categories to PostgreSQL enum.

Revision ID: 20261231_0010
Revises: 20261230_0009
"""

from alembic import op


revision = "20261231_0010"
down_revision = "20261230_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add announcement category values to the PostgreSQL enum."""

    for category in (
        "EXAMINATION",
        "PLACEMENT",
        "HOLIDAY",
        "EMERGENCY",
        "OTHER",
    ):
        op.execute(
            "ALTER TYPE announcementcategory "
            f"ADD VALUE IF NOT EXISTS '{category}'"
        )


def downgrade() -> None:
    """Restore the announcement category enum before category expansion."""

    raise RuntimeError(
        "Announcement enum values cannot be removed safely; migrate data first."
    )
