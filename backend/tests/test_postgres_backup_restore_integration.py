"""Provide test postgres backup restore integration functionality and tests."""

import asyncio
import os
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import ArgumentError
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.audit import AuditLog
from app.models.campus import Campus, CampusAssignment
from app.models.content import (
    Announcement,
    AnnouncementCategory,
    AnnouncementPriority,
    AnnouncementStatus,
    AudienceRole,
    Event,
    EventCategory,
    EventRegistration,
    EventStatus,
)
from app.models.identity import User, UserRole, UserStatus
from app.models.lost_found import (
    LostFoundMatch,
    LostFoundReport,
    ReportCategory,
    ReportStatus,
    ReportType,
)
from app.models.notifications import Notification, NotificationType
from app.models.queues import Queue, QueueCounter, QueueEntry, QueueEntryStatus
from scripts.postgres_backup_common import verify_manifest_and_archive


BACKEND_ROOT = Path(__file__).resolve().parents[1]
RUN_INTEGRATION = os.environ.get("RUN_POSTGRES_BACKUP_RESTORE_TESTS") == "1"
pytestmark = pytest.mark.skipif(
    not RUN_INTEGRATION,
    reason=(
        "Set RUN_POSTGRES_BACKUP_RESTORE_TESTS=1 for disposable PostgreSQL "
        "backup/restore coverage."
    ),
)

SNAPSHOT_MODELS = (
    Campus,
    User,
    CampusAssignment,
    Queue,
    QueueCounter,
    QueueEntry,
    LostFoundReport,
    LostFoundMatch,
    Announcement,
    Event,
    EventRegistration,
    Notification,
    AuditLog,
)


def _database_url(admin_url: str, database: str) -> str:
    """Perform the database url operation."""
    return (
        make_url(admin_url).set(database=database).render_as_string(hide_password=False)
    )


def _assert_loopback_testing_target(admin_url: str) -> None:
    """Perform the assert loopback testing target operation."""
    parsed = make_url(admin_url)
    if os.environ.get("APP_ENV") != "testing":
        pytest.fail("Integration test requires APP_ENV=testing.")
    if parsed.host not in {"127.0.0.1", "::1", "localhost"}:
        pytest.fail("Integration test requires a loopback PostgreSQL host.")
    if parsed.database != "campusloop_backup_admin_test":
        pytest.fail(
            "Integration test requires the dedicated backup admin test database."
        )


async def _create_database(admin_url: str, database: str) -> None:
    """Create database."""
    engine = create_async_engine(admin_url, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            connection = await connection.execution_options(
                isolation_level="AUTOCOMMIT"
            )
            await connection.exec_driver_sql(f'CREATE DATABASE "{database}"')
    finally:
        await engine.dispose()


def _subprocess_env(**overrides: str) -> dict[str, str]:
    """Perform the subprocess env operation."""
    environment = os.environ.copy()
    environment.update(overrides)
    environment["APP_ENV"] = "testing"
    return environment


def _run_without_secret_output(
    arguments: list[str], *, cwd: Path, env: dict[str, str]
) -> None:
    """Perform the run without secret output operation."""
    result = subprocess.run(
        arguments,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        command = " ".join(arguments[1:])
        detail = result.stderr.strip()
        for name, value in env.items():
            if name.endswith("_URL") and value:
                detail = detail.replace(value, "[redacted connection]")
                try:
                    password = make_url(value).password
                except ArgumentError:
                    password = None
                if password:
                    detail = detail.replace(password, "[redacted]")
        if len(detail) > 1600:
            detail = detail[-1600:]
        pytest.fail(
            f"Disposable PostgreSQL operation failed ({Path(arguments[0]).name} {command}); "
            f"sanitized error: {detail or 'no diagnostic output'}"
        )


def _normalize(value):
    """Perform the normalize operation."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {key: _normalize(item) for key, item in sorted(value.items())}
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    return value


async def _snapshot(database_url: str) -> tuple[dict[str, list[dict]], list[str]]:
    """Perform the snapshot operation."""
    engine = create_async_engine(database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            snapshot = {}
            for model in SNAPSHOT_MODELS:
                primary_keys = [
                    getattr(model, column.name)
                    for column in model.__table__.primary_key
                ]
                result = await session.execute(select(model).order_by(*primary_keys))
                rows = result.scalars().all()
                snapshot[model.__tablename__] = [
                    {
                        column.name: _normalize(getattr(row, column.name))
                        for column in model.__table__.columns
                    }
                    for row in rows
                ]
            revisions = (
                (
                    await session.execute(
                        text(
                            "SELECT version_num FROM alembic_version ORDER BY version_num"
                        )
                    )
                )
                .scalars()
                .all()
            )
            return snapshot, list(revisions)
    finally:
        await engine.dispose()


async def _seed_application_rows(database_url: str) -> None:
    """Perform the seed application rows operation."""
    moment = datetime(2026, 12, 29, 12, 15, tzinfo=timezone.utc)
    campus_one_id, campus_two_id = uuid4(), uuid4()
    student_id, faculty_id, staff_id, admin_id = (uuid4() for _ in range(4))
    queue_id = uuid4()
    lost_id, found_id = uuid4(), uuid4()
    announcement_id, event_id = uuid4(), uuid4()
    registration_id, notification_id, audit_id = (uuid4() for _ in range(3))

    campuses = [
        Campus(
            id=campus_one_id,
            name="Synthetic North Campus",
            code=f"N-{uuid4().hex[:8]}",
            address_line1="1 Synthetic Way",
            city="Test City",
            state="Test State",
            postal_code="10001",
            country="Testland",
            is_active=True,
            created_at=moment,
            updated_at=moment,
        ),
        Campus(
            id=campus_two_id,
            name="Synthetic South Campus",
            code=f"S-{uuid4().hex[:8]}",
            address_line1="2 Synthetic Way",
            city="Test City",
            state="Test State",
            postal_code="10002",
            country="Testland",
            is_active=True,
            created_at=moment,
            updated_at=moment,
        ),
    ]
    user_rows = [
        (student_id, "student", UserRole.STUDENT, campus_one_id),
        (faculty_id, "faculty", UserRole.FACULTY, campus_two_id),
        (staff_id, "staff", UserRole.STAFF, campus_two_id),
        (admin_id, "admin", UserRole.ADMIN, campus_one_id),
    ]
    users = [
        User(
            id=user_id,
            email=f"backup-{label}-{uuid4().hex}@example.test",
            display_name=f"Synthetic {label.title()}",
            role=role,
            status=UserStatus.ACTIVE,
            email_verified=True,
            campus_id=campus_id,
            created_at=moment,
            updated_at=moment,
        )
        for user_id, label, role, campus_id in user_rows
    ]
    assignments = [
        CampusAssignment(
            id=uuid4(),
            user_id=student_id,
            campus_id=campus_one_id,
            actor_user_id=admin_id,
            reason="synthetic restore verification",
            created_at=moment,
            updated_at=moment,
        ),
        CampusAssignment(
            id=uuid4(),
            user_id=faculty_id,
            campus_id=campus_two_id,
            actor_user_id=admin_id,
            previous_campus_id=campus_one_id,
            reason="synthetic transfer history",
            created_at=moment,
            updated_at=moment,
        ),
    ]
    queue = Queue(
        id=queue_id,
        campus_id=campus_one_id,
        name="Synthetic queue",
        estimated_service_minutes=7,
        max_capacity=20,
        is_active=True,
        is_paused=False,
        created_at=moment,
        updated_at=moment,
    )
    counter = QueueCounter(
        queue_id=queue_id,
        next_token=2,
        waiting_count=1,
        serving_count=0,
        version=3,
        created_at=moment,
        updated_at=moment,
    )
    queue_entry = QueueEntry(
        id=uuid4(),
        queue_id=queue_id,
        user_id=student_id,
        token_number=1,
        status=QueueEntryStatus.WAITING,
        estimated_wait_minutes=7,
        prediction_source="synthetic",
        joined_at=moment,
        queue_load_at_join=0,
        estimated_service_minutes_at_join=7,
        joined_hour_utc=12,
        joined_day_of_week_utc=1,
        created_at=moment,
        updated_at=moment,
    )
    reports = [
        LostFoundReport(
            id=lost_id,
            campus_id=campus_one_id,
            reporter_user_id=student_id,
            report_type=ReportType.LOST,
            item_title="Synthetic lost notebook",
            description="Synthetic backup verification record",
            category=ReportCategory.BOOKS,
            location="North library",
            lost_found_date=date(2026, 12, 28),
            item_characteristics={"color": "blue", "test_fixture": True},
            status=ReportStatus.MATCHED,
            created_at=moment,
            updated_at=moment,
        ),
        LostFoundReport(
            id=found_id,
            campus_id=campus_two_id,
            reporter_user_id=faculty_id,
            report_type=ReportType.FOUND,
            item_title="Synthetic found notebook",
            description="Synthetic matching candidate",
            category=ReportCategory.BOOKS,
            location="South hall",
            lost_found_date=date(2026, 12, 28),
            item_characteristics={"color": "blue", "test_fixture": True},
            status=ReportStatus.OPEN,
            created_at=moment,
            updated_at=moment,
        ),
    ]
    match = LostFoundMatch(
        id=uuid4(),
        source_report_id=lost_id,
        candidate_report_id=found_id,
        similarity_score=0.91,
        confidence_score=0.88,
        matching_factors={"title": 0.9, "category": 1.0},
        explanation="Synthetic matching relationship",
        created_at=moment,
        updated_at=moment,
    )
    announcement = Announcement(
        id=announcement_id,
        campus_id=campus_one_id,
        title="Synthetic announcement",
        body="Backup restore verification",
        category=AnnouncementCategory.GENERAL,
        priority=AnnouncementPriority.NORMAL,
        target_roles=[AudienceRole.STUDENT.value],
        status=AnnouncementStatus.PUBLISHED,
        created_by_user_id=admin_id,
        published_at=moment,
        created_at=moment,
        updated_at=moment,
    )
    event = Event(
        id=event_id,
        campus_id=campus_two_id,
        title="Synthetic event",
        description="Backup restore verification",
        category=EventCategory.WORKSHOP,
        location="South hall",
        starts_at=moment + timedelta(days=2),
        ends_at=moment + timedelta(days=2, hours=1),
        capacity=30,
        registered_count=1,
        target_roles=[AudienceRole.STUDENT.value, AudienceRole.STAFF.value],
        status=EventStatus.PUBLISHED,
        created_by_user_id=faculty_id,
        created_at=moment,
        updated_at=moment,
    )
    registration = EventRegistration(
        id=registration_id,
        event_id=event_id,
        user_id=student_id,
        registered_at=moment,
        created_at=moment,
        updated_at=moment,
    )
    notification = Notification(
        id=notification_id,
        user_id=student_id,
        type=NotificationType.SYSTEM,
        title="Synthetic notification",
        body="Backup restore verification",
        event_key=f"backup-test-{uuid4().hex}",
        data={"event_id": str(event_id), "fixture": True},
        is_read=False,
        created_at=moment,
        updated_at=moment,
    )
    audit = AuditLog(
        id=audit_id,
        actor_user_id=admin_id,
        action="BACKUP_TEST",
        entity_type="event",
        entity_id=str(event_id),
        campus_id=campus_two_id,
        request_id="synthetic-backup-restore",
        details={"event_id": str(event_id), "source": "synthetic"},
        created_at=moment,
        updated_at=moment,
    )

    engine = create_async_engine(database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory.begin() as session:
            session.add_all(campuses)
            await session.flush()
            session.add_all(users)
            await session.flush()
            session.add_all(assignments + [queue, counter, queue_entry])
            await session.flush()
            session.add_all(reports)
            await session.flush()
            session.add_all([match, announcement, event, notification, audit])
            await session.flush()
            session.add(registration)
    finally:
        await engine.dispose()


def test_postgresql_custom_backup_restores_application_data_and_relationships(
    tmp_path,
):
    """Verify postgresql custom backup restores application data and relationships."""
    admin_url = os.environ.get("BACKUP_TEST_ADMIN_URL", "")
    if not admin_url:
        pytest.fail(
            "BACKUP_TEST_ADMIN_URL is required for the disposable integration test."
        )
    _assert_loopback_testing_target(admin_url)

    suffix = uuid4().hex[:12]
    source_name = f"campusloop_backup_test_source_{suffix}"
    target_name = f"campusloop_backup_test_restore_{suffix}"
    asyncio.run(_create_database(admin_url, source_name))
    asyncio.run(_create_database(admin_url, target_name))
    source_url = _database_url(admin_url, source_name)
    target_url = _database_url(admin_url, target_name)
    backup_directory = tmp_path / "verified-backups"
    backup_directory.mkdir(mode=0o700)

    source_env = _subprocess_env(
        DATABASE_URL=source_url,
        TEST_DATABASE_URL=source_url,
    )
    _run_without_secret_output(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            "alembic.ini",
            "upgrade",
            "head",
        ],
        cwd=BACKEND_ROOT,
        env=source_env,
    )
    asyncio.run(_seed_application_rows(source_url))
    source_snapshot, source_revisions = asyncio.run(_snapshot(source_url))
    assert source_revisions == ["20261231_0010"]
    assert len(source_snapshot["users"]) == 4
    assert {row["role"] for row in source_snapshot["users"]} == {
        UserRole.STUDENT.value,
        UserRole.FACULTY.value,
        UserRole.STAFF.value,
        UserRole.ADMIN.value,
    }
    assert len(source_snapshot["campuses"]) == 2
    assert len(source_snapshot["campus_assignments"]) == 2
    assert len(source_snapshot["queue_entries"]) == 1
    assert len(source_snapshot["lost_found_reports"]) == 2
    assert len(source_snapshot["announcements"]) == 1
    assert len(source_snapshot["events"]) == 1
    assert len(source_snapshot["event_registrations"]) == 1
    assert len(source_snapshot["notifications"]) == 1
    assert len(source_snapshot["audit_logs"]) == 1

    backup_env = _subprocess_env(
        BACKUP_DATABASE_URL=source_url,
        DATABASE_URL=source_url,
        TEST_DATABASE_URL=source_url,
    )
    _run_without_secret_output(
        [
            sys.executable,
            "scripts/postgres_backup.py",
            "create",
            "--destination",
            str(backup_directory),
        ],
        cwd=BACKEND_ROOT,
        env=backup_env,
    )
    archives = list(backup_directory.glob("*.dump"))
    assert len(archives) == 1
    archive = archives[0]
    manifest = verify_manifest_and_archive(archive)
    assert manifest["database"]["name"] == source_name
    assert manifest["alembic_revision"] == "20261231_0010"
    assert manifest["file_size_bytes"] == archive.stat().st_size

    restore_env = _subprocess_env(
        RESTORE_DATABASE_URL=admin_url,
        DATABASE_URL=source_url,
        TEST_DATABASE_URL=source_url,
    )
    _run_without_secret_output(
        [
            sys.executable,
            "scripts/postgres_restore.py",
            "--backup",
            str(archive),
            "--target-database",
            target_name,
            "--confirm-target",
            target_name,
            "--target-class",
            "disposable",
        ],
        cwd=BACKEND_ROOT,
        env=restore_env,
    )

    restored_snapshot, restored_revisions = asyncio.run(_snapshot(target_url))
    assert restored_snapshot == source_snapshot
    assert restored_revisions == source_revisions
    assert len(restored_snapshot["queue_entries"]) == 1
    assert (
        restored_snapshot["queue_entries"][0]["queue_id"]
        == source_snapshot["queue_entries"][0]["queue_id"]
    )
    assert (
        restored_snapshot["campus_assignments"][0]["actor_user_id"]
        == source_snapshot["campus_assignments"][0]["actor_user_id"]
    )

    _run_without_secret_output(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            "alembic.ini",
            "check",
        ],
        cwd=BACKEND_ROOT,
        env=_subprocess_env(DATABASE_URL=target_url),
    )

    # Query the restored database through the same SQLAlchemy async stack used by the app.
    async def verify_application_queries():
        """Perform the verify application queries operation."""
        engine = create_async_engine(target_url, poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                return (
                    await connection.execute(
                        select(User.role, User.campus_id).order_by(User.role)
                    )
                ).all()
        finally:
            await engine.dispose()

    assert len(asyncio.run(verify_application_queries())) == 4

    unavailable_directory = tmp_path / "unavailable-database"
    unavailable_directory.mkdir()
    unavailable_url = (
        make_url(source_url).set(port=1).render_as_string(hide_password=False)
    )
    unavailable_result = subprocess.run(
        [
            sys.executable,
            "scripts/postgres_backup.py",
            "create",
            "--destination",
            str(unavailable_directory),
        ],
        cwd=BACKEND_ROOT,
        env=_subprocess_env(
            BACKUP_DATABASE_URL=unavailable_url,
            DATABASE_URL=source_url,
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert unavailable_result.returncode != 0, (
        "Backup unexpectedly succeeded while the configured database port was closed."
    )
    assert not list(unavailable_directory.iterdir()), (
        "Failed backup left an archive or manifest that could appear complete."
    )
