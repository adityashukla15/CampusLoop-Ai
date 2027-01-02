"""Add provider identity and encrypted Web Push subscriptions.

Revision ID: 20261230_0009
Revises: 20261228_0008
"""

from alembic import op
import sqlalchemy as sa


revision = "20261230_0009"
down_revision = "20261228_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add provider-independent push delivery identifiers and subscriptions."""

    op.add_column(
        "user_devices",
        sa.Column(
            "provider",
            sa.String(length=20),
            server_default="FCM",
            nullable=False,
        ),
    )
    op.add_column(
        "user_devices",
        sa.Column("encrypted_subscription", sa.Text(), nullable=True),
    )
    op.add_column(
        "notification_deliveries",
        sa.Column("provider", sa.String(length=20), nullable=True),
    )


def downgrade() -> None:
    """Remove provider-independent push delivery identifiers."""

    op.drop_column("notification_deliveries", "provider")
    op.drop_column("user_devices", "encrypted_subscription")
    op.drop_column("user_devices", "provider")
