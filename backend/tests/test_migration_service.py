"""Provide test migration service functionality and tests."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.device_tokens import decrypt_device_token as decrypt_with_settings
from app.core.device_tokens import encrypt_device_token as encrypt_with_settings
from app.migration import firestore_postgres as migration_service
from app.migration import offline_export
from app.migration.service import (
    reconcile_domain_documents,
    reconcile_firestore,
    reconcile_users,
)
from app.models.audit import NotificationDelivery
from app.models.campus import Campus
from app.models.content import Announcement, Event, EventRegistration
from app.models.identity import User, UserRole
from app.models.lost_found import (
    LostFoundClaim,
    LostFoundImage,
    LostFoundMatch,
    LostFoundReport,
)
from app.models.migration import FirestoreMigrationDocument
from app.models.notifications import (
    Notification,
    NotificationOutbox,
    NotificationPreferences,
    UserDevice,
)
from app.models.queues import Queue, QueueCounter, QueueEntry


class FakeDocument:
    """Represent FakeDocument data and behavior."""

    def __init__(self, document_id, data, subcollections=None, update_time=None):
        self.id = document_id
        self.data = data
        self.subcollections = subcollections or {}
        self.update_time = update_time
        self.reference = self

    def to_dict(self):
        """Perform the to dict operation."""
        return self.data

    def collection(self, name):
        """Perform the collection operation."""
        return FakeCollection(self.subcollections.get(name, []))


class FakeCollection:
    """Represent FakeCollection data and behavior."""

    def __init__(self, documents):
        self.documents = documents

    def stream(self):
        """Perform the stream operation."""
        return iter(self.documents)


class FakeFirestore:
    """Represent FakeFirestore data and behavior."""

    def __init__(self, collections):
        self.collections = collections

    def collection(self, name):
        """Perform the collection operation."""
        return FakeCollection(self.collections.get(name, []))


def _write_offline_export(path, source):
    """Perform the write offline export operation."""
    collection_counts = {}
    rows = []

    def append_collection(collection_path, documents):
        """Perform the append collection operation."""
        collection_counts[collection_path] = len(documents)
        for document in documents:
            row = {
                "record_type": "document",
                "collection": collection_path,
                "document_id": str(document.id),
                "fields": document.to_dict() or {},
            }
            if document.update_time is not None:
                row["update_time"] = document.update_time.isoformat()
            rows.append(row)
            for subcollection_name, subdocuments in sorted(
                document.subcollections.items()
            ):
                append_collection(
                    f"{collection_path}/{document.id}/{subcollection_name}",
                    subdocuments,
                )

    for collection_path, documents in sorted(source.collections.items()):
        append_collection(collection_path, documents)

    manifest = {
        "record_type": "manifest",
        "format": offline_export.EXPORT_FORMAT,
        "version": offline_export.EXPORT_VERSION,
        "complete": True,
        "document_count": len(rows),
        "collection_counts": collection_counts,
    }

    def encode(value):
        """Perform the encode operation."""
        if isinstance(value, datetime):
            return value.isoformat()
        raise TypeError(f"Unsupported synthetic export value: {type(value).__name__}")

    path.write_text(
        "\n".join(
            json.dumps(row, sort_keys=True, default=encode) for row in [manifest, *rows]
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def test_migration_mode_defaults_to_postgres_source_of_truth():
    """Verify migration mode defaults to postgres source of truth."""
    settings = Settings(APP_ENV="development", _env_file=None)
    assert settings.MIGRATION_MODE == "postgres"
    assert settings.MIGRATION_FEATURES == [
        "auth",
        "campuses",
        "queues",
        "lost-found",
        "announcements",
        "events",
        "notifications",
    ]


def test_migration_mode_rejects_unknown_feature():
    """Verify migration mode rejects unknown feature."""
    try:
        Settings(
            APP_ENV="development",
            MIGRATION_FEATURES=["auth", "unknown"],
            _env_file=None,
        )
    except ValueError as exc:
        assert "Unsupported MIGRATION_FEATURES" in str(exc)
    else:
        raise AssertionError("Unknown migration feature was accepted.")


def test_firestore_collection_inventory_is_fully_classified():
    """Verify firestore collection inventory is fully classified."""
    assert set(migration_service.MIGRATION_COLLECTIONS) == set(
        migration_service.COLLECTION_CLASSIFICATIONS
    )
    assert migration_service.COLLECTION_CLASSIFICATIONS["campus_codes"] == "DERIVED"
    assert (
        migration_service.COLLECTION_CLASSIFICATIONS["queue_active_entries"]
        == "DERIVED"
    )
    assert migration_service.COLLECTION_CLASSIFICATIONS["lostFoundImages"] == "DERIVED"
    for collection in (
        "audit_logs",
        "campus_assignment_audit",
        "queue_audit_logs",
        "lost_found_audit_logs",
        "event_audit_logs",
        "announcement_audit_logs",
    ):
        assert migration_service.COLLECTION_CLASSIFICATIONS[collection] == "MIGRATED"


def test_duplicate_document_ids_across_aliases_are_marked_failed():
    """Verify duplicate document ids across aliases are marked failed."""
    duplicate_id = "same-source-id"
    source = FakeFirestore(
        {
            "queue_entries": [FakeDocument(duplicate_id, {"status": "WAITING"})],
            "queueEntries": [FakeDocument(duplicate_id, {"status": "WAITING"})],
        }
    )

    records = migration_service.source_records(source)["queue_entries"]

    assert len(records) == 2
    assert {record.error_code for record in records} == {
        "DUPLICATE_DOCUMENT_ID_ACROSS_COLLECTION_ALIASES"
    }


def test_postgres_mode_requires_auth_feature():
    """Verify postgres mode requires auth feature."""
    try:
        Settings(
            APP_ENV="development",
            MIGRATION_MODE="postgres",
            MIGRATION_FEATURES=["campuses"],
            _env_file=None,
        )
    except ValueError as exc:
        assert "requires auth" in str(exc)
    else:
        raise AssertionError("PostgreSQL mode was accepted without auth.")


@pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_MODEL_TESTS") != "1",
    reason="Set RUN_POSTGRES_MODEL_TESTS=1 with a disposable PostgreSQL database.",
)
def test_selected_firestore_imports_are_mapped_resumable_and_failure_isolated(tmp_path):
    """Verify selected firestore imports are mapped resumable and failure isolated."""
    configured_database_url = os.environ.get("TEST_DATABASE_URL")
    if not configured_database_url:
        pytest.fail("TEST_DATABASE_URL is required for the disposable migration test.")
    if "test" not in (make_url(configured_database_url).database or "").lower():
        pytest.fail("The migration test must use a disposable PostgreSQL database.")

    run_id = uuid4().hex
    isolated_database = f"campusloop_migration_test_{run_id}"
    admin_url = make_url(configured_database_url).set(database="postgres")
    database_url = (
        make_url(configured_database_url)
        .set(database=isolated_database)
        .render_as_string(hide_password=False)
    )

    async def create_database():
        """Create database."""
        engine = create_async_engine(admin_url.render_as_string(hide_password=False))
        try:
            async with engine.connect() as connection:
                connection = await connection.execution_options(
                    isolation_level="AUTOCOMMIT"
                )
                await connection.exec_driver_sql(
                    f'CREATE DATABASE "{isolated_database}"'
                )
        finally:
            await engine.dispose()

    async def drop_database():
        """Perform the drop database operation."""
        engine = create_async_engine(admin_url.render_as_string(hide_password=False))
        try:
            async with engine.connect() as connection:
                connection = await connection.execution_options(
                    isolation_level="AUTOCOMMIT"
                )
                await connection.exec_driver_sql(
                    f'DROP DATABASE "{isolated_database}" WITH (FORCE)'
                )
        finally:
            await engine.dispose()

    asyncio.run(create_database())
    backend_root = Path(__file__).resolve().parents[1]
    migration_env = os.environ.copy()
    migration_env.update(
        {
            "APP_ENV": "testing",
            "APP_COMPONENT": "api",
            "MIGRATION_MODE": "postgres",
            "DATABASE_URL": database_url,
            "TEST_DATABASE_URL": database_url,
            "DEVELOPMENT_DATABASE_URL": database_url,
        }
    )
    migration = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_root,
        env=migration_env,
        capture_output=True,
        text=True,
        check=False,
    )
    if migration.returncode != 0:
        asyncio.run(drop_database())
        pytest.fail("Disposable migration database upgrade failed.")

    campus_document_id = f"campus-{uuid4().hex}"
    second_campus_document_id = f"campus-{uuid4().hex}"
    creator_uid = f"user-{uuid4().hex}"
    new_user_uid = f"user-{uuid4().hex}"
    faculty_uid = f"user-{uuid4().hex}"
    admin_uid = f"user-{uuid4().hex}"
    campus_code = f"MIG-{uuid4().hex[:8]}"
    second_campus_code = f"MIG2-{uuid4().hex[:8]}"
    new_user_email = f"new-{uuid4().hex}@example.com"
    faculty_email = f"faculty-{uuid4().hex}@example.com"
    admin_email = f"admin-{uuid4().hex}@example.com"
    queue_document_id = f"queue-{uuid4().hex}"
    report_document_id = f"report-{uuid4().hex}"
    found_report_document_id = f"report-{uuid4().hex}"
    event_document_id = f"event-{uuid4().hex}"
    announcement_document_id = f"announcement-{uuid4().hex}"
    notification_document_id = f"notification-{uuid4().hex}"
    processing_notification_document_id = f"notification-{uuid4().hex}"
    processing_claim_token = f"synthetic-claim-{uuid4().hex}"
    queue_entry_prefix = f"entry-{uuid4().hex}"
    queue_entry_document_id = f"{queue_entry_prefix}-a"
    queue_active_document_id = hashlib.sha256(
        f"{queue_document_id}:{creator_uid}".encode("utf-8")
    ).hexdigest()
    queue_active_document = FakeDocument(
        queue_active_document_id,
        {
            "queueId": queue_document_id,
            "studentUid": creator_uid,
            "entryId": queue_entry_document_id,
            "status": "WAITING",
        },
    )
    migration_time = datetime(2026, 1, 5, 9, tzinfo=timezone.utc)
    constraint_failed_entry_document = FakeDocument(
        f"{queue_entry_prefix}-b",
        {
            "queueId": queue_document_id,
            "campusId": campus_document_id,
            "studentUid": creator_uid,
            "tokenNumber": 2,
            "status": "CANCELLED",
            "predictionSource": "synthetic-source-value-too-long",
            "estimatedWaitMinutes": 7,
            "queueLoadAtJoin": 0,
            "estimatedServiceMinutesAtJoin": 7,
            "joinedHourUtc": 9,
            "joinedDayOfWeekUtc": 0,
            "joinedAt": migration_time,
            "createdAt": migration_time,
            "updatedAt": migration_time,
        },
    )
    image_document_id = f"image-{uuid4().hex}"
    image_file_id = f"file-{uuid4().hex}"
    device_token = f"test-only-device-token-{uuid4().hex}"
    device_token_hash = hashlib.sha256(device_token.encode("utf-8")).hexdigest()
    failed_queue_document = FakeDocument(
        f"queue-{uuid4().hex}",
        {
            "campusId": campus_document_id,
            "name": "Invalid Queue",
            "estimatedServiceMinutes": 0,
            "createdAt": migration_time,
            "updatedAt": migration_time,
        },
    )
    event_start = datetime(2026, 1, 10, 12, tzinfo=timezone.utc)
    source = FakeFirestore(
        {
            "campuses": [
                FakeDocument(
                    campus_document_id,
                    {
                        "name": "Migration Test Campus",
                        "code": campus_code,
                        "address": {
                            "addressLine1": "1 Test Road",
                            "city": "Test City",
                            "state": "Test State",
                            "postalCode": "100001",
                            "country": "Testland",
                        },
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
                FakeDocument(
                    second_campus_document_id,
                    {
                        "name": "Second Migration Campus",
                        "code": second_campus_code,
                        "address": {
                            "addressLine1": "2 Test Road",
                            "city": "Second Test City",
                            "state": "Test State",
                            "postalCode": "100002",
                            "country": "Testland",
                        },
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
            ],
            "users": [
                FakeDocument(
                    creator_uid,
                    {
                        "email": f"current-{uuid4().hex}@example.com",
                        "displayName": "Migration Creator",
                        "role": "STUDENT",
                        "status": "ACTIVE",
                        "campusId": campus_document_id,
                        "emailVerified": True,
                        "photoURL": "https://profiles.example.test/creator.png",
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
                FakeDocument(
                    new_user_uid,
                    {
                        "email": new_user_email,
                        "displayName": "New Migration User",
                        "role": "STAFF",
                        "status": "ACTIVE",
                        "campusId": second_campus_document_id,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
                FakeDocument(
                    faculty_uid,
                    {
                        "email": faculty_email,
                        "displayName": "Migration Faculty User",
                        "role": "FACULTY",
                        "status": "ACTIVE",
                        "campusId": second_campus_document_id,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
                FakeDocument(
                    admin_uid,
                    {
                        "email": admin_email,
                        "displayName": "Migration Admin User",
                        "role": "ADMIN",
                        "status": "ACTIVE",
                        "campusId": second_campus_document_id,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
            ],
            "queues": [
                FakeDocument(
                    queue_document_id,
                    {
                        "campusId": campus_document_id,
                        "name": "Admissions",
                        "estimatedServiceMinutes": 7,
                        "maxCapacity": 20,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
                failed_queue_document,
            ],
            "queue_entries": [
                FakeDocument(
                    queue_entry_document_id,
                    {
                        "queueId": queue_document_id,
                        "campusId": campus_document_id,
                        "studentUid": creator_uid,
                        "tokenNumber": 1,
                        "status": "WAITING",
                        "estimatedWaitMinutes": 7,
                        "queueLoadAtJoin": 0,
                        "estimatedServiceMinutesAtJoin": 7,
                        "joinedHourUtc": 9,
                        "joinedDayOfWeekUtc": 0,
                        "joinedAt": migration_time,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
                constraint_failed_entry_document,
            ],
            "queue_counters": [
                FakeDocument(
                    queue_document_id,
                    {
                        "activeCount": 1,
                        "lastTokenNumber": 1,
                        "updatedAt": migration_time,
                    },
                ),
            ],
            "campus_codes": [
                FakeDocument(campus_code, {"campus_id": campus_document_id}),
                FakeDocument(
                    second_campus_code, {"campus_id": second_campus_document_id}
                ),
            ],
            "queue_active_entries": [
                queue_active_document,
            ],
            "announcements": [
                FakeDocument(
                    announcement_document_id,
                    {
                        "campusId": campus_document_id,
                        "createdByUid": creator_uid,
                        "title": "Migration Notice",
                        "body": "Announcement body",
                        "category": "GENERAL",
                        "priority": "NORMAL",
                        "targetRoles": ["STUDENT"],
                        "status": "PUBLISHED",
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
            ],
            "events": [
                FakeDocument(
                    event_document_id,
                    {
                        "campusId": campus_document_id,
                        "createdByUid": creator_uid,
                        "title": "Migration Event",
                        "description": "Event description",
                        "category": "OTHER",
                        "location": "Main Hall",
                        "startsAt": event_start,
                        "endsAt": event_start + timedelta(hours=2),
                        "targetRoles": ["STUDENT"],
                        "status": "PUBLISHED",
                        "registeredCount": 1,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                    subcollections={
                        "registrations": [
                            FakeDocument(
                                creator_uid,
                                {
                                    "campusId": campus_document_id,
                                    "registeredAt": event_start - timedelta(days=1),
                                },
                            ),
                        ],
                    },
                ),
            ],
            "lostFoundReports": [
                FakeDocument(
                    report_document_id,
                    {
                        "campusId": campus_document_id,
                        "reporterUid": creator_uid,
                        "reportType": "LOST",
                        "itemTitle": "Blue Notebook",
                        "description": "A blue notebook",
                        "category": "BOOKS",
                        "location": "Library",
                        "lostFoundDate": "2026-01-09",
                        "itemCharacteristics": {"color": "blue"},
                        "images": [
                            {
                                "image_id": image_document_id,
                                "file_id": image_file_id,
                                "file_name": "blue-notebook.jpg",
                                "url": (
                                    "https://images.example.test/blue.png?"
                                    "signature=not-retained#synthetic-fragment"
                                ),
                                "file_size": 1024,
                                "mime_type": "image/jpeg",
                                "uploaded_by": creator_uid,
                                "uploaded_at": migration_time,
                            }
                        ],
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
                FakeDocument(
                    found_report_document_id,
                    {
                        "campusId": campus_document_id,
                        "reporterUid": creator_uid,
                        "reportType": "FOUND",
                        "itemTitle": "Blue Notebook Found",
                        "description": "Found near the library",
                        "category": "BOOKS",
                        "location": "Library",
                        "lostFoundDate": "2026-01-09",
                        "itemCharacteristics": {"color": "blue"},
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
            ],
            "lost_found_claims": [
                FakeDocument(
                    f"claim-{uuid4().hex}",
                    {
                        "reportId": report_document_id,
                        "claimantUid": new_user_uid,
                        "campusId": campus_document_id,
                        "message": "This is my notebook.",
                        "evidence": {"detail": "blue cover"},
                        "status": "PENDING",
                        "reviewerUid": None,
                        "reviewNote": None,
                        "reviewedAt": None,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
            ],
            "lost_found_matches": [
                FakeDocument(
                    f"match-{uuid4().hex}",
                    {
                        "sourceReportId": report_document_id,
                        "candidateReportId": found_report_document_id,
                        "similarityScore": 0.8,
                        "confidenceScore": 0.75,
                        "matchingFactors": {"title": 0.8},
                        "explanation": "Fixture match.",
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
            ],
            "notifications": [
                FakeDocument(
                    notification_document_id,
                    {
                        "userUid": creator_uid,
                        "type": "SYSTEM",
                        "title": "Migration Notification",
                        "body": "Notification body",
                        "isRead": True,
                        "readAt": migration_time + timedelta(minutes=1),
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                        "data": {"kind": "migration-test"},
                    },
                ),
                FakeDocument(
                    processing_notification_document_id,
                    {
                        "userUid": new_user_uid,
                        "type": "SYSTEM",
                        "title": "Processing Outbox Notification",
                        "body": "Processing notification body",
                        "isRead": False,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                        "data": {"kind": "processing-outbox-test"},
                    },
                ),
            ],
            "notification_preferences": [
                FakeDocument(
                    creator_uid,
                    {
                        "userId": creator_uid,
                        "pushEnabled": False,
                        "enabledTypes": {"SYSTEM": False},
                        "updatedAt": migration_time,
                    },
                ),
            ],
            "user_devices": [
                FakeDocument(
                    device_token_hash,
                    {
                        "userId": creator_uid,
                        "token": device_token,
                        "tokenHash": device_token_hash,
                        "platform": "WEB",
                        "isActive": True,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                        "lastSeenAt": migration_time,
                    },
                ),
            ],
            "notification_outbox": [
                FakeDocument(
                    notification_document_id,
                    {
                        "notificationId": notification_document_id,
                        "userId": creator_uid,
                        "status": "PENDING",
                        "attempts": 0,
                        "maxAttempts": 5,
                        "nextAttemptAt": migration_time,
                        "claimedAt": None,
                        "claimToken": None,
                        "lastErrorCode": None,
                        "createdAt": migration_time,
                        "updatedAt": migration_time,
                    },
                ),
                FakeDocument(
                    processing_notification_document_id,
                    {
                        "notificationId": processing_notification_document_id,
                        "userId": new_user_uid,
                        "status": "PROCESSING",
                        "attempts": 2,
                        "maxAttempts": 5,
                        "nextAttemptAt": migration_time,
                        "claimedAt": migration_time + timedelta(minutes=1),
                        "claimToken": processing_claim_token,
                        "fenceToken": 0,
                        "lastErrorCode": "TRANSIENT_PROVIDER_FAILURE",
                        "createdAt": migration_time,
                        "updatedAt": migration_time + timedelta(minutes=1),
                    },
                ),
            ],
            "notification_deliveries": [
                FakeDocument(
                    f"delivery-{uuid4().hex}",
                    {
                        "notificationId": notification_document_id,
                        "userId": creator_uid,
                        "deviceId": device_token_hash,
                        "notificationType": "SYSTEM",
                        "status": "SENT",
                        "attemptedAt": migration_time,
                        "sentAt": migration_time + timedelta(seconds=2),
                        "updatedAt": migration_time + timedelta(seconds=2),
                    },
                ),
            ],
            "audit_logs": [
                FakeDocument(
                    "audit-user",
                    {
                        "actorUid": creator_uid,
                        "targetUid": creator_uid,
                        "action": "USER_UPDATED",
                        "createdAt": migration_time,
                        "details": {"field": "displayName"},
                    },
                    update_time=migration_time + timedelta(minutes=2),
                ),
            ],
            "campus_assignment_audit": [
                FakeDocument(
                    "audit-campus-assignment",
                    {
                        "actorUid": creator_uid,
                        "targetUid": new_user_uid,
                        "action": "CAMPUS_ASSIGNED",
                        "previousCampusId": campus_document_id,
                        "newCampusId": second_campus_document_id,
                        "createdAt": migration_time,
                    },
                ),
            ],
            "queue_audit_logs": [
                FakeDocument(
                    "audit-queue",
                    {
                        "actorUid": creator_uid,
                        "queueId": queue_document_id,
                        "action": "QUEUE_UPDATED",
                        "createdAt": migration_time,
                    },
                ),
            ],
            "lost_found_audit_logs": [
                FakeDocument(
                    "audit-lost-found",
                    {
                        "actorUid": creator_uid,
                        "reportId": report_document_id,
                        "campusId": campus_document_id,
                        "action": "IMAGE_ADDED",
                        "createdAt": migration_time,
                    },
                ),
            ],
            "event_audit_logs": [
                FakeDocument(
                    "audit-event",
                    {
                        "actorUid": creator_uid,
                        "eventId": event_document_id,
                        "campusId": campus_document_id,
                        "action": "EVENT_CREATED",
                        "createdAt": migration_time,
                    },
                ),
            ],
            "announcement_audit_logs": [
                FakeDocument(
                    "audit-announcement",
                    {
                        "actorUid": creator_uid,
                        "announcementId": announcement_document_id,
                        "campusId": campus_document_id,
                        "action": "ANNOUNCEMENT_CREATED",
                        "createdAt": migration_time,
                    },
                ),
            ],
        }
    )
    source_inventory = migration_service.source_records(source)
    assert sum(len(records) for records in source_inventory.values()) == 32
    assert sum(bool(records) for records in source_inventory.values()) == 23

    async def exercise():
        """Perform the exercise operation."""
        engine = create_async_engine(database_url, pool_pre_ping=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as session:
                existing_user = User(
                    legacy_firebase_uid=creator_uid,
                    email=f"previous-{uuid4().hex}@example.com",
                    display_name="Existing Creator",
                    role=UserRole.STUDENT,
                )
                unlinked_target_user = User(
                    email=f"unlinked-{uuid4().hex}@example.com",
                    display_name="Unlinked Synthetic Target",
                    role=UserRole.STUDENT,
                )
                session.add_all([existing_user, unlinked_target_user])
                await session.commit()
                existing_user_id = existing_user.id

                identity_counts = await reconcile_users(session, source)
                assert identity_counts.campuses == 2
                assert identity_counts.users == 4
                assert identity_counts.errors == 0

                test_settings = Settings(
                    FCM_DEVICE_TOKEN_ENCRYPTION_KEY="test-only-migration-encryption-key",
                    _env_file=None,
                )
                with (
                    patch.object(
                        migration_service, "get_settings", return_value=test_settings
                    ),
                    patch.object(
                        migration_service,
                        "encrypt_device_token",
                        lambda token: encrypt_with_settings(token, test_settings),
                    ),
                    patch.object(
                        migration_service,
                        "decrypt_device_token",
                        lambda encrypted: decrypt_with_settings(
                            encrypted, test_settings
                        ),
                    ),
                ):
                    domain_counts = await reconcile_domain_documents(session, source)
                assert domain_counts.queues == 1
                assert domain_counts.queue_entries == 1
                assert domain_counts.queue_counters == 1
                assert domain_counts.announcements == 1
                assert domain_counts.events == 1
                assert domain_counts.lost_found == 2
                assert domain_counts.lost_found_claims == 1
                assert domain_counts.lost_found_matches == 1
                assert domain_counts.lost_found_images == 1
                assert domain_counts.event_registrations == 1
                assert domain_counts.notifications == 2
                assert domain_counts.notification_preferences == 1
                assert domain_counts.user_devices == 1
                assert domain_counts.notification_outbox == 2
                assert domain_counts.notification_deliveries == 1
                assert domain_counts.audit_logs == 6
                assert domain_counts.errors == 2

                migrated_campus = await session.scalar(
                    select(Campus).where(Campus.code == campus_code)
                )
                creator = await session.get(User, existing_user_id)
                new_user = await session.scalar(
                    select(User).where(User.email == new_user_email)
                )
                assert migrated_campus is not None
                second_campus = await session.scalar(
                    select(Campus).where(Campus.code == second_campus_code)
                )
                assert creator is not None
                assert second_campus is not None
                assert creator.id == existing_user_id
                assert creator.legacy_firebase_uid == creator_uid
                assert creator.role == UserRole.STUDENT
                assert creator.campus_id == migrated_campus.id
                assert creator.photo_url == "https://profiles.example.test/creator.png"
                assert new_user is not None and new_user.role == UserRole.STAFF
                assert new_user.legacy_firebase_uid == new_user_uid
                assert new_user.password_hash is None
                assert new_user.display_name == "New Migration User"
                assert new_user.campus_id == second_campus.id
                faculty = await session.scalar(
                    select(User).where(User.email == faculty_email)
                )
                admin = await session.scalar(
                    select(User).where(User.email == admin_email)
                )
                assert faculty is not None and faculty.role == UserRole.FACULTY
                assert admin is not None and admin.role == UserRole.ADMIN
                assert faculty.campus_id == second_campus.id
                assert admin.campus_id == second_campus.id

                queue = await session.scalar(
                    select(Queue).where(
                        Queue.campus_id == migrated_campus.id,
                        Queue.name == "Admissions",
                    )
                )
                counter = await session.get(QueueCounter, queue.id)
                queue_entry = await session.scalar(
                    select(QueueEntry).where(QueueEntry.queue_id == queue.id)
                )
                announcement = await session.scalar(
                    select(Announcement).where(
                        Announcement.campus_id == migrated_campus.id
                    )
                )
                event = await session.scalar(
                    select(Event).where(Event.campus_id == migrated_campus.id)
                )
                report = await session.scalar(
                    select(LostFoundReport).where(
                        LostFoundReport.campus_id == migrated_campus.id
                    )
                )
                notification = await session.scalar(
                    select(Notification).where(Notification.user_id == creator.id)
                )
                claim = await session.scalar(
                    select(LostFoundClaim).where(
                        LostFoundClaim.message == "This is my notebook."
                    )
                )
                match = await session.scalar(
                    select(LostFoundMatch).where(
                        LostFoundMatch.explanation == "Fixture match."
                    )
                )
                outbox = await session.scalar(
                    select(NotificationOutbox).where(
                        NotificationOutbox.notification_id == notification.id
                    )
                )
                assert queue is not None and queue.estimated_service_minutes == 7
                assert counter is not None and counter.next_token == 2
                assert counter.waiting_count == 1
                assert queue_entry is not None and queue_entry.token_number == 1
                assert queue_entry.joined_at == migration_time
                assert (
                    announcement is not None
                    and announcement.body == "Announcement body"
                )
                assert event is not None and event.starts_at == event_start
                report = await session.scalar(
                    select(LostFoundReport).where(
                        LostFoundReport.item_title == "Blue Notebook"
                    )
                )
                assert report is not None and report.item_characteristics == {
                    "color": "blue"
                }
                assert report.created_at == migration_time
                assert notification is not None and notification.is_read is True
                assert notification.read_at == migration_time + timedelta(minutes=1)
                assert claim is not None and claim.status.value == "PENDING"
                assert match is not None and match.similarity_score == 0.8
                assert outbox is not None and outbox.status == "PENDING"
                processing_notification = await session.scalar(
                    select(Notification).where(Notification.user_id == new_user.id)
                )
                assert processing_notification is not None
                processing_outbox = await session.scalar(
                    select(NotificationOutbox).where(
                        NotificationOutbox.notification_id == processing_notification.id
                    )
                )
                assert processing_outbox is not None
                assert processing_outbox.status == "PENDING"
                assert processing_outbox.claimed_at is None
                assert processing_outbox.claimed_by is None
                assert processing_outbox.attempts == 2
                assert processing_outbox.next_attempt_at == migration_time
                assert processing_outbox.fence_token == 0
                processing_outbox_ledger = await session.scalar(
                    select(FirestoreMigrationDocument).where(
                        FirestoreMigrationDocument.source_document_id
                        == processing_notification_document_id,
                        FirestoreMigrationDocument.source_collection
                        == "notification_outbox",
                    )
                )
                assert processing_outbox_ledger is not None
                assert "PROCESSING_OUTBOX_REQUEUED_FOR_POSTGRES" in (
                    processing_outbox_ledger.transformations
                )
                assert "SOURCE_CLAIM_TOKEN_NOT_TRANSFERRED" in (
                    processing_outbox_ledger.transformations
                )
                preference = await session.scalar(
                    select(NotificationPreferences).where(
                        NotificationPreferences.user_id == creator.id
                    )
                )
                device = await session.scalar(
                    select(UserDevice).where(UserDevice.user_id == creator.id)
                )
                assert preference is not None and preference.push_enabled is False
                assert device is not None and device.encrypted_token is not None
                assert device.encrypted_token != device_token
                assert (
                    decrypt_with_settings(device.encrypted_token, test_settings)
                    == device_token
                )
                assert device.last_seen_at == migration_time
                image = await session.scalar(
                    select(LostFoundImage).where(
                        LostFoundImage.source_image_id == image_document_id
                    )
                )
                assert image is not None
                assert image.source_url == "https://images.example.test/blue.png"
                assert image.uploaded_at == migration_time
                registration = await session.scalar(
                    select(EventRegistration).where(
                        EventRegistration.event_id == event.id
                    )
                )
                assert registration is not None
                assert registration.registered_at == event_start - timedelta(days=1)
                delivery = await session.scalar(
                    select(NotificationDelivery).where(
                        NotificationDelivery.outbox_id == outbox.id
                    )
                )
                assert delivery is not None
                assert delivery.attempted_at == migration_time
                assert delivery.sent_at == migration_time + timedelta(seconds=2)
                migrated_audit = await session.scalar(
                    select(migration_service.AuditLog).where(
                        migration_service.AuditLog.source_document_id == "audit-user"
                    )
                )
                assert migrated_audit is not None
                assert migrated_audit.created_at == migration_time
                assert migrated_audit.updated_at == migration_time + timedelta(
                    minutes=2
                )
                assert migrated_audit.details["targetUid"] == creator_uid

                failed_record = await session.scalar(
                    select(FirestoreMigrationDocument).where(
                        FirestoreMigrationDocument.source_document_id
                        == failed_queue_document.id
                    )
                )
                assert failed_record is not None
                assert failed_record.status == "FAILED"
                failed_entry_record = await session.scalar(
                    select(FirestoreMigrationDocument).where(
                        FirestoreMigrationDocument.source_document_id
                        == constraint_failed_entry_document.id
                    )
                )
                assert failed_entry_record is not None
                assert failed_entry_record.status == "FAILED"
                assert failed_entry_record.error_message is not None
                assert failed_entry_record.error_message == "TARGET_DATA_FAILURE"
                report_before_repair = await reconcile_firestore(session, source)
                assert (
                    report_before_repair["entities"]["queues"]["missing_target_records"]
                    == 1
                )
                assert (
                    report_before_repair["entities"]["queues"]["could_not_be_migrated"]
                    == 1
                )
                assert (
                    report_before_repair["entities"]["queue_entries"][
                        "missing_target_records"
                    ]
                    == 1
                )
                assert (
                    report_before_repair["entities"]["queue_entries"][
                        "could_not_be_migrated"
                    ]
                    == 1
                )
                assert device_token not in str(report_before_repair)
                assert new_user_email not in str(report_before_repair)
                assert processing_claim_token not in str(report_before_repair)

                failed_queue_document.data["estimatedServiceMinutes"] = 5
                constraint_failed_entry_document.data["predictionSource"] = "fallback"
                retry_counts = await reconcile_domain_documents(session, source)
                assert retry_counts.queues == 1
                assert retry_counts.queue_entries == 1
                assert retry_counts.errors == 0
                repaired_record = await session.scalar(
                    select(FirestoreMigrationDocument).where(
                        FirestoreMigrationDocument.source_document_id
                        == failed_queue_document.id
                    )
                )
                assert repaired_record is not None
                assert repaired_record.status == "MIGRATED"

                final_queue_count = len(
                    list(
                        await session.scalars(
                            select(Queue).where(Queue.campus_id == migrated_campus.id)
                        )
                    )
                )
                assert final_queue_count == 2

                final_report = await reconcile_firestore(session, source)
                for entity, result in final_report["entities"].items():
                    assert (
                        result["successfully_matched_records"] == result["source_count"]
                    ), entity
                    assert result["missing_target_records"] == 0, entity
                    assert result["could_not_be_migrated"] == 0, entity
                    assert result["relationship_reference_mismatches"] == 0, entity
                    assert result["timestamp_read_state_mismatches"] == 0, entity
                    assert result["record_data_mismatches"] == 0, entity
                for collection, result in final_report["derived_collections"].items():
                    assert result["missing_target_records"] == 0, collection
                    assert result["relationship_reference_mismatches"] == 0, collection
                    assert result["could_not_be_migrated"] == 0, collection
                assert (
                    final_report["derived_collections"]["campus_codes"][
                        "successfully_matched_records"
                    ]
                    == 2
                )
                assert (
                    final_report["derived_collections"]["queue_active_entries"][
                        "active_source_count"
                    ]
                    == 1
                )

                unknown_document_id = f"synthetic-private-{uuid4().hex}"
                source.collections["unmapped_synthetic_collection"] = [
                    FakeDocument(unknown_document_id, {"email": new_user_email}),
                ]
                export_path = _write_offline_export(
                    tmp_path / "synthetic-source.jsonl",
                    source,
                )
                offline_snapshot = offline_export.load_jsonl_export(export_path)
                offline_report = await offline_export.reconcile_jsonl_export(
                    session,
                    offline_snapshot,
                )
                repeated_report = await offline_export.reconcile_jsonl_export(
                    session,
                    offline_snapshot,
                )
                assert offline_report == repeated_report
                assert offline_report["export_document_count"] > 0
                assert offline_report["source_sha256"] == offline_snapshot.source_sha256
                assert offline_report["target_alembic_revision"] == "20261231_0010"
                assert any(
                    item["collection"] == "unmapped_synthetic_collection"
                    and item["classification"].startswith("UNSUPPORTED")
                    for item in offline_report["collection_inventory"]
                )
                assert new_user_email not in json.dumps(offline_report)
                assert unknown_document_id not in json.dumps(offline_report)
                assert offline_report["unsupported_collections"]
                assert offline_report["missing_required_fields"] == []
                assert offline_report["missing_target_records"] == []
                assert offline_report["missing_source_records"] == []
                assert (
                    offline_report["entities"]["users"]["unexpected_target_records"]
                    >= 1
                )
                unexpected_target = next(
                    item
                    for item in offline_report["discrepancies"]
                    if item["category"] == "UNEXPECTED_TARGET_RECORD"
                    and item["collection"] == "users"
                )
                assert unexpected_target["intentional"] is False
                assert unexpected_target["manual_intervention_required"] is True
                assert unexpected_target["source_value"] is None
                assert unexpected_target["target_value"] == "[redacted]"
                assert offline_report["unsupported_fields"] == []
                assert offline_report["unresolved_references"] == []
                assert offline_report["relationship_mismatches"] == []
                assert offline_report["timestamp_mismatches"] == []
                assert offline_report["unclassified_ledger_transformations"] == []
                registration_document = next(
                    document
                    for document in offline_snapshot.firestore.documents[
                        f"events/{event_document_id}/registrations"
                    ]
                    if document.id == creator_uid
                )
                relationship_cases = [
                    (
                        "queue entry campus",
                        next(
                            document
                            for document in offline_snapshot.firestore.documents[
                                "queue_entries"
                            ]
                            if document.id == queue_entry_document_id
                        ),
                        "campusId",
                        second_campus_document_id,
                        queue_entry_document_id,
                    ),
                    (
                        "event registration campus",
                        registration_document,
                        "campusId",
                        second_campus_document_id,
                        f"{event_document_id}/{creator_uid}",
                    ),
                    (
                        "notification outbox user",
                        next(
                            document
                            for document in offline_snapshot.firestore.documents[
                                "notification_outbox"
                            ]
                            if document.id == notification_document_id
                        ),
                        "userId",
                        new_user_uid,
                        notification_document_id,
                    ),
                    (
                        "notification delivery user",
                        next(
                            document
                            for document in offline_snapshot.firestore.documents[
                                "notification_deliveries"
                            ]
                            if document.id
                            == source.collections["notification_deliveries"][0].id
                        ),
                        "userId",
                        new_user_uid,
                        source.collections["notification_deliveries"][0].id,
                    ),
                ]
                for (
                    case_name,
                    source_document,
                    field_path,
                    incorrect_reference,
                    source_identity_id,
                ) in relationship_cases:
                    original_reference = source_document.fields[field_path]
                    source_document.fields[field_path] = incorrect_reference
                    relationship_report = await offline_export.reconcile_jsonl_export(
                        session,
                        offline_snapshot,
                    )
                    relationship_matches = [
                        item
                        for item in relationship_report["relationship_mismatches"]
                        if item["source_identity"]["document_id_hash"]
                        == migration_service.redact_migration_identifier(
                            source_identity_id
                        )
                        and item["field_path"] == field_path
                    ]
                    assert relationship_matches, (
                        f"Expected a relationship mismatch for {case_name}"
                    )
                    relationship_mismatch = relationship_matches[0]
                    assert relationship_mismatch["category"] == "RELATIONSHIP_MISMATCH"
                    assert incorrect_reference not in json.dumps(relationship_report)
                    source_document.fields[field_path] = original_reference

                offline_campus = next(
                    document
                    for document in offline_snapshot.firestore.documents["campuses"]
                    if document.id == campus_document_id
                )
                original_source_city = offline_campus.fields["address"]["city"]
                offline_campus.fields["address"]["city"] = "Changed synthetic city"
                nested_field_report = await offline_export.reconcile_jsonl_export(
                    session,
                    offline_snapshot,
                )
                nested_mismatch = next(
                    item
                    for item in nested_field_report["field_mismatches"]
                    if item["source_identity"]["document_id_hash"]
                    == migration_service.redact_migration_identifier(
                        campus_document_id
                    )
                    and item["field_path"] == "address.city"
                )
                assert nested_mismatch["category"] == "VALUE_MISMATCH"
                assert nested_mismatch["source_value"] == "[redacted]"
                assert "Changed synthetic city" not in json.dumps(nested_field_report)
                offline_campus.fields["address"]["city"] = original_source_city

                unexplained_mismatches = [
                    f"{item['target_path']}:{item['category']}"
                    for item in offline_report["field_mismatches"]
                    if item["category"] != "UNSUPPORTED_COLLECTION"
                ]
                assert not unexplained_mismatches, sorted(set(unexplained_mismatches))
                offline_rules = {
                    item["rule_id"]
                    for item in offline_report["intentional_transformations"]
                }
                assert "PHOTO_URL_ALIAS" in offline_rules
                assert "SIGNED_URL_QUERY_FRAGMENT_REMOVED" in offline_rules
                assert "DEVICE_TOKEN_HASHED_AND_ENCRYPTED" in offline_rules
                assert "PROCESSING_OUTBOX_REQUEUED_FOR_POSTGRES" in offline_rules
                assert "SOURCE_CLAIM_TOKEN_NOT_TRANSFERRED" in offline_rules
                assert "AUTH_PASSWORD_RECOVERY_REQUIRED" in offline_rules
                assert "CAMPUS_ASSIGNMENT_HISTORY_AS_AUDIT" in offline_rules
                assert "LEGACY_FCM_PROVIDER_DEFAULTED" in offline_rules

                offline_user = next(
                    document
                    for document in offline_snapshot.firestore.documents["users"]
                    if document.id == new_user_uid
                )
                original_campus_id = offline_user.fields["campusId"]
                offline_user.fields["campusId"] = "missing-synthetic-campus"
                broken_reference_report = await offline_export.reconcile_jsonl_export(
                    session,
                    offline_snapshot,
                )
                broken_references = [
                    item
                    for item in broken_reference_report["unresolved_references"]
                    if item["source_identity"]["document_id_hash"]
                    == migration_service.redact_migration_identifier(new_user_uid)
                ]
                assert len(broken_references) == 1
                assert broken_references[0]["field_path"] == "campusId"
                assert "missing-synthetic-campus" not in json.dumps(
                    broken_reference_report
                )
                offline_user.fields["campusId"] = original_campus_id

                original_email = offline_user.fields.pop("email")
                missing_required_report = await offline_export.reconcile_jsonl_export(
                    session,
                    offline_snapshot,
                )
                assert any(
                    item["field_path"] == "email"
                    and item["source_identity"]["document_id_hash"]
                    == migration_service.redact_migration_identifier(new_user_uid)
                    for item in missing_required_report["missing_required_fields"]
                )
                offline_user.fields["email"] = original_email

                original_display_name = creator.display_name
                creator.display_name = "synthetic field mismatch value"
                await session.flush()
                field_mismatch_report = await offline_export.reconcile_jsonl_export(
                    session,
                    offline_snapshot,
                )
                display_name_mismatch = next(
                    item
                    for item in field_mismatch_report["field_mismatches"]
                    if item["source_identity"]["document_id_hash"]
                    == migration_service.redact_migration_identifier(creator_uid)
                    and item["field_path"] == "displayName"
                )
                assert display_name_mismatch["category"] == "VALUE_MISMATCH"
                assert display_name_mismatch["source_value"] == "[redacted]"
                assert display_name_mismatch["target_value"] == "[redacted]"
                report_discrepancy = next(
                    item
                    for item in field_mismatch_report["discrepancies"]
                    if item.get("source_identity", {}).get("document_id_hash")
                    == migration_service.redact_migration_identifier(creator_uid)
                    and item["field_path"] == "displayName"
                )
                assert report_discrepancy["expected_value"] == "[redacted]"
                assert report_discrepancy["actual_value"] == "[redacted]"
                assert report_discrepancy["intentional"] is False
                assert report_discrepancy["manual_intervention_required"] is True
                assert "synthetic field mismatch value" not in json.dumps(
                    field_mismatch_report
                )
                creator.display_name = original_display_name
                await session.flush()

                original_starts_at = event.starts_at
                event.starts_at = original_starts_at + timedelta(minutes=5)
                await session.flush()
                timestamp_mismatch_report = await offline_export.reconcile_jsonl_export(
                    session,
                    offline_snapshot,
                )
                timestamp_mismatch = next(
                    item
                    for item in timestamp_mismatch_report["timestamp_mismatches"]
                    if item["source_identity"]["document_id_hash"]
                    == migration_service.redact_migration_identifier(
                        event_document_id
                    )
                    and item["field_path"] == "startsAt"
                )
                assert timestamp_mismatch["category"] == "TIMESTAMP_MISMATCH"
                event.starts_at = original_starts_at
                await session.flush()

                identity_again = await reconcile_users(session, source)
                domain_again = await reconcile_domain_documents(session, source)
                assert identity_again.campuses == 0
                assert identity_again.users == 0
                assert identity_again.skipped == 6
                assert domain_again.queues == 0
                assert domain_again.announcements == 0
                assert domain_again.events == 0
                assert domain_again.lost_found == 0
                assert domain_again.notifications == 0
                assert domain_again.queue_entries == 0
                assert domain_again.queue_counters == 0
                assert domain_again.errors == 0
                assert domain_again.audit_logs == 0

                source.collections["audit_logs"][0].update_time = (
                    migration_time + timedelta(minutes=3)
                )
                updated_audit_counts = await reconcile_domain_documents(session, source)
                assert updated_audit_counts.audit_logs == 1
                updated_audit = await session.scalar(
                    select(migration_service.AuditLog).where(
                        migration_service.AuditLog.source_document_id == "audit-user"
                    )
                )
                assert updated_audit is not None
                assert updated_audit.updated_at == migration_time + timedelta(minutes=3)

                source.collections["campus_codes"][0].data["campus_id"] = (
                    "missing-campus"
                )
                queue_active_document.data["status"] = "CANCELLED"
                malformed_active_document = FakeDocument("malformed-active-entry", {})
                source.collections["queue_active_entries"].extend(
                    [
                        FakeDocument(
                            queue_active_document_id, dict(queue_active_document.data)
                        ),
                        malformed_active_document,
                    ]
                )
                broken_derived_report = await reconcile_firestore(session, source)
                campus_code_report = broken_derived_report["derived_collections"][
                    "campus_codes"
                ]
                queue_active_report = broken_derived_report["derived_collections"][
                    "queue_active_entries"
                ]
                assert campus_code_report["relationship_reference_mismatches"] == 1
                assert queue_active_report["duplicate_records"] == 1
                assert queue_active_report["could_not_be_migrated"] >= 1
                assert queue_active_report["relationship_reference_mismatches"] >= 1
        finally:
            await engine.dispose()

    try:
        asyncio.run(exercise())
    finally:
        asyncio.run(drop_database())
