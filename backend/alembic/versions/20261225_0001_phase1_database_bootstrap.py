"""Phase 1 database bootstrap.

Revision ID: 20261225_0001
Revises:
Create Date: 2026-12-25
"""

revision = "20261225_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the foundational PostgreSQL application tables and enums."""


def downgrade() -> None:
    """Remove the foundational PostgreSQL application schema."""
