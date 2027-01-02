"""Add queue join-time ML features and actual wait tracking.

Revision ID: 20261228_0004
Revises: 20261225_0003
"""

from alembic import op
import sqlalchemy as sa


revision = "20261228_0004"
down_revision = "20261225_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add queue join-time features and actual wait measurements."""

    op.add_column(
        "queue_entries",
        sa.Column(
            "queue_load_at_join", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "queue_entries",
        sa.Column(
            "estimated_service_minutes_at_join",
            sa.Integer(),
            nullable=False,
            server_default="5",
        ),
    )
    op.add_column(
        "queue_entries",
        sa.Column("joined_hour_utc", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "queue_entries",
        sa.Column(
            "joined_day_of_week_utc", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "queue_entries", sa.Column("actual_wait_seconds", sa.Integer(), nullable=True)
    )
    op.create_check_constraint(
        "ck_queue_entries_join_hour",
        "queue_entries",
        "joined_hour_utc BETWEEN 0 AND 23",
    )
    op.create_check_constraint(
        "ck_queue_entries_join_weekday",
        "queue_entries",
        "joined_day_of_week_utc BETWEEN 0 AND 6",
    )
    op.create_check_constraint(
        "ck_queue_entries_join_load", "queue_entries", "queue_load_at_join >= 0"
    )
    op.create_check_constraint(
        "ck_queue_entries_join_service",
        "queue_entries",
        "estimated_service_minutes_at_join BETWEEN 1 AND 120",
    )
    op.create_check_constraint(
        "ck_queue_entries_actual_wait",
        "queue_entries",
        "actual_wait_seconds IS NULL OR actual_wait_seconds >= 0",
    )


def downgrade() -> None:
    """Remove queue join-time and actual wait ML columns."""

    op.drop_constraint("ck_queue_entries_actual_wait", "queue_entries", type_="check")
    op.drop_constraint("ck_queue_entries_join_service", "queue_entries", type_="check")
    op.drop_constraint("ck_queue_entries_join_load", "queue_entries", type_="check")
    op.drop_constraint("ck_queue_entries_join_weekday", "queue_entries", type_="check")
    op.drop_constraint("ck_queue_entries_join_hour", "queue_entries", type_="check")
    op.drop_column("queue_entries", "actual_wait_seconds")
    op.drop_column("queue_entries", "joined_day_of_week_utc")
    op.drop_column("queue_entries", "joined_hour_utc")
    op.drop_column("queue_entries", "estimated_service_minutes_at_join")
    op.drop_column("queue_entries", "queue_load_at_join")
