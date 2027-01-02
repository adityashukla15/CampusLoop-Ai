"""Store encrypted FCM device tokens.

Revision ID: 20261228_0005
Revises: 20261228_0004
"""

from alembic import op
import sqlalchemy as sa


revision = "20261228_0005"
down_revision = "20261228_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add encrypted device-token storage to notification devices."""

    op.add_column("user_devices", sa.Column("encrypted_token", sa.Text(), nullable=True))


def downgrade() -> None:
    """Remove encrypted device-token storage columns."""

    op.drop_column("user_devices", "encrypted_token")
