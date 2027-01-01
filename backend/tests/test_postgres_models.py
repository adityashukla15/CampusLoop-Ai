"""Provide test postgres models functionality and tests."""

import asyncio
import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import models
from app.database.base import Base


BACKEND_ROOT = Path(__file__).resolve().parents[1]
DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:55432/campusloop_test",
)
RUN_POSTGRES_MODEL_TESTS = os.environ.get("RUN_POSTGRES_MODEL_TESTS") == "1"

pytestmark = pytest.mark.skipif(
    not RUN_POSTGRES_MODEL_TESTS,
    reason="Set RUN_POSTGRES_MODEL_TESTS=1 for disposable PostgreSQL model tests.",
)


def alembic_config() -> Config:
    """Perform the alembic config operation."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", DATABASE_URL)
    config.attributes["configure_logger"] = False
    return config


def test_latest_migration_has_one_head_and_declares_reversal():
    """Verify latest migration has one head and declares reversal."""
    config = alembic_config()
    scripts = ScriptDirectory.from_config(config)

    head = scripts.get_current_head()
    assert head == "20261231_0010"
    revision = scripts.get_revision(head)
    assert revision.down_revision == "20261230_0009"
    assert callable(revision.module.downgrade)


def test_phase2_metadata_contains_expected_tables():
    """Verify phase2 metadata contains expected tables."""
    expected = {
        "users",
        "campuses",
        "campus_assignments",
        "auth_sessions",
        "refresh_tokens",
        "queues",
        "queue_entries",
        "queue_counters",
        "lost_found_reports",
        "lost_found_images",
        "lost_found_claims",
        "lost_found_matches",
        "announcements",
        "events",
        "event_registrations",
        "notifications",
        "notification_preferences",
        "user_devices",
        "password_reset_tokens",
        "notification_outbox",
        "notification_deliveries",
        "audit_logs",
    }
    assert expected.issubset(set(Base.metadata.tables))
    assert models.User.__table__.metadata is Base.metadata


def test_disposable_postgres_schema_and_unique_queue_entry_constraint():
    """Verify disposable postgres schema and unique queue entry constraint."""

    async def exercise():
        """Perform the exercise operation."""
        engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)

        async with factory() as session:
            campus_id = uuid4()
            user_id = uuid4()
            queue_id = uuid4()

            await session.execute(
                text("""
                    INSERT INTO campuses (
                        id, name, code, address_line1, city, state,
                        postal_code, country, is_active, created_at, updated_at
                    ) VALUES (
                        :campus_id, 'Phase 2 Campus', 'P2', '1 Test Road',
                        'Test City', 'Test State', '100001', 'Testland',
                        true, NOW(), NOW()
                    )
                """),
                {"campus_id": campus_id},
            )
            await session.execute(
                text("""
                    INSERT INTO users (
                        id, email, role, status, email_verified,
                        campus_id, created_at, updated_at
                    ) VALUES (
                        :user_id, :email, 'STUDENT', 'ACTIVE', false,
                        :campus_id, NOW(), NOW()
                    )
                """),
                {
                    "user_id": user_id,
                    "campus_id": campus_id,
                    "email": f"phase2-{uuid4().hex}@example.test",
                },
            )
            await session.execute(
                text("""
                    INSERT INTO queues (
                        id, campus_id, name, estimated_service_minutes,
                        is_active, is_paused, created_at, updated_at
                    ) VALUES (
                        :queue_id, :campus_id, 'Phase 2 Queue', 5,
                        true, false, NOW(), NOW()
                    )
                """),
                {"queue_id": queue_id, "campus_id": campus_id},
            )

            await session.execute(
                text("""
                    INSERT INTO queue_entries (
                        id, queue_id, user_id, token_number, status,
                        estimated_wait_minutes, prediction_source, joined_at,
                        created_at, updated_at
                    ) VALUES (
                        :entry_id, :queue_id, :user_id, 1, 'WAITING',
                        5, 'fallback', NOW(), NOW(), NOW()
                    )
                """),
                {"entry_id": uuid4(), "queue_id": queue_id, "user_id": user_id},
            )

            with pytest.raises(IntegrityError):
                await session.execute(
                    text("""
                        INSERT INTO queue_entries (
                            id, queue_id, user_id, token_number, status,
                            estimated_wait_minutes, prediction_source, joined_at,
                            created_at, updated_at
                        ) VALUES (
                            :entry_id, :queue_id, :user_id, 2, 'WAITING',
                            5, 'fallback', NOW(), NOW(), NOW()
                        )
                    """),
                    {"entry_id": uuid4(), "queue_id": queue_id, "user_id": user_id},
                )

            await session.rollback()

        await engine.dispose()

    asyncio.run(exercise())


def test_disposable_postgres_checks_event_capacity_and_registered_count():
    """Verify disposable postgres checks event capacity and registered count."""

    async def exercise():
        """Perform the exercise operation."""
        engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)

        async with factory() as session:
            campus_id = uuid4()
            user_id = uuid4()

            await session.execute(
                text("""
                    INSERT INTO campuses (
                        id, name, code, address_line1, city, state,
                        postal_code, country, is_active, created_at, updated_at
                    ) VALUES (
                        :campus_id, 'Event Campus', 'EVENTP2', '1 Event Road',
                        'Test City', 'Test State', '100002', 'Testland',
                        true, NOW(), NOW()
                    )
                """),
                {"campus_id": campus_id},
            )
            await session.execute(
                text("""
                    INSERT INTO users (
                        id, email, role, status, email_verified,
                        campus_id, created_at, updated_at
                    ) VALUES (
                        :user_id, :email, 'STUDENT', 'ACTIVE', false,
                        :campus_id, NOW(), NOW()
                    )
                """),
                {
                    "user_id": user_id,
                    "campus_id": campus_id,
                    "email": f"event-{uuid4().hex}@example.test",
                },
            )

            with pytest.raises(IntegrityError):
                await session.execute(
                    text("""
                        INSERT INTO events (
                            id, campus_id, title, description, category,
                            location, starts_at, ends_at, capacity,
                            registered_count, target_roles, status,
                            created_by_user_id, created_at, updated_at
                        ) VALUES (
                            :event_id, :campus_id, 'Invalid event', 'Test description',
                            'OTHER', 'Test hall', NOW() + INTERVAL '1 day',
                            NOW() + INTERVAL '2 days', 0, 0,
                            ARRAY['STUDENT'], 'DRAFT', :user_id, NOW(), NOW()
                        )
                    """),
                    {"event_id": uuid4(), "campus_id": campus_id, "user_id": user_id},
                )

            await session.rollback()

        await engine.dispose()

    asyncio.run(exercise())
