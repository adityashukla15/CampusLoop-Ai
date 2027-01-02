"""Phase 2 PostgreSQL application schema.

Revision ID: 20261225_0002
Revises: 20261225_0001
Create Date: 2026-12-25
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261225_0002"
down_revision = "20261225_0001"
branch_labels = None
depends_on = None


def _timestamps():
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def upgrade() -> None:
    """Apply the main PostgreSQL application schema for CampusLoop domains."""

    op.create_table(
        "campuses",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("address_line1", sa.String(length=150), nullable=False),
        sa.Column("address_line2", sa.String(length=150)),
        sa.Column("city", sa.String(length=100), nullable=False),
        sa.Column("state", sa.String(length=100), nullable=False),
        sa.Column("postal_code", sa.String(length=15), nullable=False),
        sa.Column("country", sa.String(length=100), nullable=False),
        sa.Column("contact_email", sa.String(length=254)),
        sa.Column("contact_phone", sa.String(length=20)),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "char_length(name) >= 2", name="ck_campuses_campus_name_length"
        ),
        sa.CheckConstraint(
            "char_length(code) >= 2", name="ck_campuses_campus_code_length"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_campuses"),
        sa.UniqueConstraint("code", name="uq_campuses_code"),
    )
    op.create_index("ix_campuses_active_name", "campuses", ["is_active", "name"])
    op.create_index("ix_campuses_code", "campuses", ["code"])

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("legacy_firebase_uid", sa.String(length=128)),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("password_hash", sa.String(length=255)),
        sa.Column("display_name", sa.String(length=100)),
        sa.Column("photo_url", sa.String(length=2048)),
        sa.Column("department", sa.String(length=100)),
        sa.Column("year", sa.Integer()),
        sa.Column(
            "role",
            sa.Enum("STUDENT", "FACULTY", "STAFF", "ADMIN", name="userrole"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.Enum("ACTIVE", "SUSPENDED", name="userstatus"), nullable=False
        ),
        sa.Column("email_verified", sa.Boolean(), nullable=False),
        sa.Column("campus_id", postgresql.UUID(as_uuid=True)),
        *_timestamps(),
        sa.CheckConstraint(
            "year IS NULL OR year BETWEEN 1 AND 10", name="ck_users_valid_year"
        ),
        sa.ForeignKeyConstraint(
            ["campus_id"],
            ["campuses.id"],
            name="fk_users_campus_id_campuses",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.UniqueConstraint("legacy_firebase_uid", name="uq_users_legacy_firebase_uid"),
    )
    op.create_index("ix_users_role_status", "users", ["role", "status"])
    op.create_index("ix_users_email", "users", ["email"])

    op.create_table(
        "campus_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campus_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True)),
        sa.Column("previous_campus_id", postgresql.UUID(as_uuid=True)),
        sa.Column("reason", sa.String(length=500)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_campus_assignments_user_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["campus_id"],
            ["campuses.id"],
            ondelete="CASCADE",
            name="fk_campus_assignments_campus_id_campuses",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_campus_assignments_actor_user_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["previous_campus_id"],
            ["campuses.id"],
            ondelete="SET NULL",
            name="fk_campus_assignments_previous_campus_id_campuses",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_campus_assignments"),
    )
    op.create_index(
        "ix_campus_assignments_user_created",
        "campus_assignments",
        ["user_id", "created_at"],
    )

    op.create_table(
        "auth_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_name", sa.String(length=100)),
        sa.Column("ip_hash", sa.String(length=64)),
        sa.Column("user_agent_hash", sa.String(length=64)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_reason", sa.String(length=100)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_auth_sessions_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_auth_sessions"),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])

    op.create_table(
        "refresh_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("replaced_by_token_id", postgresql.UUID(as_uuid=True)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["auth_sessions.id"],
            ondelete="CASCADE",
            name="fk_refresh_tokens_session_id_auth_sessions",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_refresh_tokens_user_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["replaced_by_token_id"],
            ["refresh_tokens.id"],
            ondelete="SET NULL",
            name="fk_refresh_tokens_replaced_by_token_id_refresh_tokens",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_refresh_tokens"),
        sa.UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
    )
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"])
    op.create_index("ix_refresh_tokens_session_id", "refresh_tokens", ["session_id"])
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])

    op.create_table(
        "queues",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campus_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("estimated_service_minutes", sa.Integer(), nullable=False),
        sa.Column("max_capacity", sa.Integer()),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_paused", sa.Boolean(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "estimated_service_minutes BETWEEN 1 AND 120",
            name="ck_queues_queue_service_minutes",
        ),
        sa.CheckConstraint(
            "max_capacity IS NULL OR max_capacity BETWEEN 1 AND 500",
            name="ck_queues_queue_capacity",
        ),
        sa.ForeignKeyConstraint(
            ["campus_id"],
            ["campuses.id"],
            ondelete="CASCADE",
            name="fk_queues_campus_id_campuses",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_queues"),
    )
    op.create_index("ix_queues_campus_active", "queues", ["campus_id", "is_active"])

    op.create_table(
        "queue_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("queue_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_number", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "WAITING", "SERVING", "COMPLETED", "CANCELLED", name="queueentrystatus"
            ),
            nullable=False,
        ),
        sa.Column("estimated_wait_minutes", sa.Integer(), nullable=False),
        sa.Column("prediction_source", sa.String(length=20), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("service_duration_seconds", sa.Integer()),
        *_timestamps(),
        sa.CheckConstraint(
            "token_number >= 1", name="ck_queue_entries_queue_entry_token_positive"
        ),
        sa.CheckConstraint(
            "estimated_wait_minutes >= 0",
            name="ck_queue_entries_queue_entry_wait_positive",
        ),
        sa.CheckConstraint(
            "service_duration_seconds IS NULL OR service_duration_seconds >= 0",
            name="ck_queue_entries_queue_entry_duration_positive",
        ),
        sa.ForeignKeyConstraint(
            ["queue_id"],
            ["queues.id"],
            ondelete="CASCADE",
            name="fk_queue_entries_queue_id_queues",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_queue_entries_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_queue_entries"),
    )
    op.create_index(
        "uq_queue_entries_active_user",
        "queue_entries",
        ["queue_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('WAITING', 'SERVING')"),
    )
    op.create_index(
        "uq_queue_entries_token",
        "queue_entries",
        ["queue_id", "token_number"],
        unique=True,
    )
    op.create_index(
        "ix_queue_entries_queue_status_joined",
        "queue_entries",
        ["queue_id", "status", "joined_at"],
    )

    op.create_table(
        "queue_counters",
        sa.Column("queue_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("next_token", sa.Integer(), nullable=False),
        sa.Column("waiting_count", sa.Integer(), nullable=False),
        sa.Column("serving_count", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "next_token >= 1", name="ck_queue_counters_queue_counter_next_token"
        ),
        sa.CheckConstraint(
            "waiting_count >= 0 AND serving_count >= 0",
            name="ck_queue_counters_queue_counter_counts",
        ),
        sa.CheckConstraint(
            "version >= 1", name="ck_queue_counters_queue_counter_version"
        ),
        sa.ForeignKeyConstraint(
            ["queue_id"],
            ["queues.id"],
            ondelete="CASCADE",
            name="fk_queue_counters_queue_id_queues",
        ),
        sa.PrimaryKeyConstraint("queue_id", name="pk_queue_counters"),
    )

    op.create_table(
        "lost_found_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campus_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reporter_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "report_type", sa.Enum("LOST", "FOUND", name="reporttype"), nullable=False
        ),
        sa.Column("item_title", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "category",
            sa.Enum(
                "ELECTRONICS",
                "CLOTHING",
                "BOOKS",
                "ACCESSORIES",
                "DOCUMENTS",
                "KEYS",
                "BAGS",
                "WATER_BOTTLES",
                "OTHER",
                name="reportcategory",
            ),
            nullable=False,
        ),
        sa.Column("location", sa.String(length=300), nullable=False),
        sa.Column("lost_found_date", sa.Date(), nullable=False),
        sa.Column("item_characteristics", postgresql.JSONB(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "OPEN",
                "MATCHED",
                "CLAIM_PENDING",
                "RESOLVED",
                "CLOSED",
                name="reportstatus",
            ),
            nullable=False,
        ),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["campus_id"],
            ["campuses.id"],
            ondelete="CASCADE",
            name="fk_lost_found_reports_campus_id_campuses",
        ),
        sa.ForeignKeyConstraint(
            ["reporter_user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_lost_found_reports_reporter_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lost_found_reports"),
    )
    op.create_index(
        "ix_lost_found_reports_campus_status",
        "lost_found_reports",
        ["campus_id", "status", "created_at"],
    )
    op.create_index(
        "ix_lost_found_reports_type_category",
        "lost_found_reports",
        ["report_type", "category"],
    )

    op.create_table(
        "lost_found_images",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_file_id", sa.String(length=255), nullable=False),
        sa.Column("provider_file_path", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["lost_found_reports.id"],
            ondelete="CASCADE",
            name="fk_lost_found_images_report_id_lost_found_reports",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lost_found_images"),
        sa.UniqueConstraint(
            "provider_file_id", name="uq_lost_found_images_provider_file_id"
        ),
    )

    op.create_table(
        "lost_found_claims",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("claimant_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campus_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "APPROVED",
                "REJECTED",
                "CANCELLED",
                "DISPUTED",
                name="claimstatus",
            ),
            nullable=False,
        ),
        sa.Column("reviewer_user_id", postgresql.UUID(as_uuid=True)),
        sa.Column("review_note", sa.Text()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["lost_found_reports.id"],
            ondelete="CASCADE",
            name="fk_lost_found_claims_report_id_lost_found_reports",
        ),
        sa.ForeignKeyConstraint(
            ["claimant_user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_lost_found_claims_claimant_user_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["campus_id"],
            ["campuses.id"],
            ondelete="CASCADE",
            name="fk_lost_found_claims_campus_id_campuses",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_user_id"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_lost_found_claims_reviewer_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lost_found_claims"),
    )
    op.create_index(
        "uq_lost_found_claim_active",
        "lost_found_claims",
        ["report_id", "claimant_user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('PENDING', 'DISPUTED')"),
    )
    op.create_index(
        "ix_lost_found_claims_report_status",
        "lost_found_claims",
        ["report_id", "status", "created_at"],
    )

    op.create_table(
        "lost_found_matches",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("candidate_report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("similarity_score", sa.Float(), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("matching_factors", postgresql.JSONB(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "similarity_score >= 0 AND similarity_score <= 1",
            name="ck_lost_found_matches_similarity_range",
        ),
        sa.CheckConstraint(
            "confidence_score >= 0 AND confidence_score <= 1",
            name="ck_lost_found_matches_confidence_range",
        ),
        sa.ForeignKeyConstraint(
            ["source_report_id"],
            ["lost_found_reports.id"],
            ondelete="CASCADE",
            name="fk_lost_found_matches_source_report_id_lost_found_reports",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_report_id"],
            ["lost_found_reports.id"],
            ondelete="CASCADE",
            name="fk_lost_found_matches_candidate_report_id_lost_found_reports",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lost_found_matches"),
    )
    op.create_index(
        "uq_lost_found_match_pair",
        "lost_found_matches",
        ["source_report_id", "candidate_report_id"],
        unique=True,
    )

    op.create_table(
        "announcements",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campus_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "category",
            sa.Enum(
                "GENERAL",
                "ACADEMIC",
                "EXAM",
                "EVENT",
                "SAFETY",
                "MAINTENANCE",
                name="announcementcategory",
            ),
            nullable=False,
        ),
        sa.Column(
            "priority",
            sa.Enum("LOW", "NORMAL", "HIGH", "URGENT", name="announcementpriority"),
            nullable=False,
        ),
        sa.Column(
            "target_roles", postgresql.ARRAY(sa.String(length=20)), nullable=False
        ),
        sa.Column(
            "status",
            sa.Enum("DRAFT", "PUBLISHED", "ARCHIVED", name="announcementstatus"),
            nullable=False,
        ),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("updated_by_user_id", postgresql.UUID(as_uuid=True)),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["campus_id"],
            ["campuses.id"],
            ondelete="CASCADE",
            name="fk_announcements_campus_id_campuses",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_announcements_created_by_user_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_announcements_updated_by_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_announcements"),
    )
    op.create_index(
        "ix_announcements_campus_status_published",
        "announcements",
        ["campus_id", "status", "published_at"],
    )

    op.create_table(
        "events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campus_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "category",
            sa.Enum(
                "ACADEMIC",
                "WORKSHOP",
                "HACKATHON",
                "CULTURAL",
                "SPORTS",
                "SEMINAR",
                "OTHER",
                name="eventcategory",
            ),
            nullable=False,
        ),
        sa.Column("location", sa.String(length=250), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("registration_deadline", sa.DateTime(timezone=True)),
        sa.Column("capacity", sa.Integer()),
        sa.Column("registered_count", sa.Integer(), nullable=False),
        sa.Column(
            "target_roles", postgresql.ARRAY(sa.String(length=20)), nullable=False
        ),
        sa.Column(
            "status",
            sa.Enum("DRAFT", "PUBLISHED", "CANCELLED", "COMPLETED", name="eventstatus"),
            nullable=False,
        ),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "capacity IS NULL OR capacity BETWEEN 1 AND 100000",
            name="ck_events_event_capacity",
        ),
        sa.CheckConstraint(
            "registered_count >= 0", name="ck_events_event_registered_count"
        ),
        sa.CheckConstraint("ends_at > starts_at", name="ck_events_event_time_range"),
        sa.ForeignKeyConstraint(
            ["campus_id"],
            ["campuses.id"],
            ondelete="CASCADE",
            name="fk_events_campus_id_campuses",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_events_created_by_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_events"),
    )
    op.create_index(
        "ix_events_campus_status_starts", "events", ["campus_id", "status", "starts_at"]
    )

    op.create_table(
        "event_registrations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            ondelete="CASCADE",
            name="fk_event_registrations_event_id_events",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_event_registrations_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_event_registrations"),
    )
    op.create_index(
        "uq_event_registration_event_user",
        "event_registrations",
        ["event_id", "user_id"],
        unique=True,
    )

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "type",
            sa.Enum(
                "QUEUE_JOINED",
                "QUEUE_SERVING",
                "QUEUE_COMPLETED",
                "QUEUE_CANCELLED",
                "QUEUE_APPROACHING",
                "QUEUE_DELAYED",
                "QUEUE_OVERLOADED",
                "SYSTEM",
                name="notificationtype",
            ),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=150), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("event_key", sa.String(length=200), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_notifications_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notifications"),
        sa.UniqueConstraint("event_key", name="uq_notifications_event_key"),
    )
    op.create_index(
        "ix_notifications_user_read_created",
        "notifications",
        ["user_id", "is_read", "created_at"],
    )

    op.create_table(
        "user_devices",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "platform",
            sa.Enum("ANDROID", "IOS", "WEB", name="deviceplatform"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_user_devices_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_devices"),
        sa.UniqueConstraint("token_hash", name="uq_user_devices_token_hash"),
    )

    op.create_table(
        "notification_preferences",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("push_enabled", sa.Boolean(), nullable=False),
        sa.Column("enabled_types", postgresql.JSONB(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_notification_preferences_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notification_preferences"),
        sa.UniqueConstraint("user_id", name="uq_notification_preferences_user_id"),
    )

    op.create_table(
        "notification_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("notification_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("claimed_by", sa.String(length=100)),
        sa.Column("fence_token", sa.Integer(), nullable=False),
        sa.Column("last_error_code", sa.String(length=100)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.CheckConstraint(
            "attempts >= 0", name="ck_notification_outbox_notification_outbox_attempts"
        ),
        sa.CheckConstraint(
            "max_attempts >= 1",
            name="ck_notification_outbox_notification_outbox_max_attempts",
        ),
        sa.CheckConstraint(
            "fence_token >= 0", name="ck_notification_outbox_notification_outbox_fence"
        ),
        sa.ForeignKeyConstraint(
            ["notification_id"],
            ["notifications.id"],
            ondelete="CASCADE",
            name="fk_notification_outbox_notification_id_notifications",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notification_outbox"),
    )
    op.create_index(
        "ix_notification_outbox_status_attempt",
        "notification_outbox",
        ["status", "next_attempt_at", "attempts"],
    )

    op.create_table(
        "notification_deliveries",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("outbox_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("device_id", postgresql.UUID(as_uuid=True)),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("provider_status", sa.String(length=100)),
        sa.Column("provider_message_id", sa.String(length=255)),
        sa.Column("error_code", sa.String(length=100)),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["outbox_id"],
            ["notification_outbox.id"],
            ondelete="CASCADE",
            name="fk_notification_deliveries_outbox_id_notification_outbox",
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["user_devices.id"],
            ondelete="SET NULL",
            name="fk_notification_deliveries_device_id_user_devices",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notification_deliveries"),
    )
    op.create_index(
        "ix_notification_deliveries_outbox_status",
        "notification_deliveries",
        ["outbox_id", "status"],
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True)),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("entity_type", sa.String(length=100), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("campus_id", postgresql.UUID(as_uuid=True)),
        sa.Column("request_id", sa.String(length=64)),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_audit_logs_actor_user_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["campus_id"],
            ["campuses.id"],
            ondelete="SET NULL",
            name="fk_audit_logs_campus_id_campuses",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
    )
    op.create_index(
        "ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id", "created_at"]
    )
    op.create_index(
        "ix_audit_logs_actor_created", "audit_logs", ["actor_user_id", "created_at"]
    )


def downgrade() -> None:
    """Remove the main PostgreSQL application schema tables and enums."""

    for table in (
        "audit_logs",
        "notification_deliveries",
        "notification_outbox",
        "notification_preferences",
        "user_devices",
        "notifications",
        "event_registrations",
        "events",
        "announcements",
        "lost_found_matches",
        "lost_found_claims",
        "lost_found_images",
        "lost_found_reports",
        "queue_counters",
        "queue_entries",
        "queues",
        "refresh_tokens",
        "auth_sessions",
        "campus_assignments",
        "users",
        "campuses",
    ):
        op.drop_table(table)

    for enum_name in (
        "deviceplatform",
        "notificationtype",
        "eventstatus",
        "eventcategory",
        "announcementstatus",
        "announcementpriority",
        "announcementcategory",
        "claimstatus",
        "reportstatus",
        "reportcategory",
        "reporttype",
        "queueentrystatus",
        "userstatus",
        "userrole",
    ):
        sa.Enum(name=enum_name).drop(op.get_bind(), checkfirst=True)
