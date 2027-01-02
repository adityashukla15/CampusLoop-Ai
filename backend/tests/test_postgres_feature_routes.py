"""Integration tests for PostgreSQL-backed API endpoints."""

import asyncio
import base64
import json
import os
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.auth_v2 import create_access_token, decode_access_token
from app.core.config import settings
from app.core.device_tokens import decrypt_device_token
from app.database.session import get_db
from app.main import app
from app.models.audit import AuditLog
from app.models.campus import Campus
from app.models.content import Event, EventRegistration
from app.models.identity import AuthSession, User, UserRole, UserStatus
from app.models.notifications import UserDevice
from app.models.queues import QueueCounter
from app.modules.lost_found.image_service import ImageKitConfigurationError


RUN_POSTGRES_TESTS = os.environ.get("RUN_POSTGRES_MODEL_TESTS") == "1"
DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:55435/campusloop_test",
)
pytestmark = pytest.mark.skipif(
    not RUN_POSTGRES_TESTS,
    reason="Set RUN_POSTGRES_MODEL_TESTS=1 with a disposable PostgreSQL database.",
)


@pytest.fixture(scope="module", name="db_engine")
def _db_engine_fixture():
    """Perform the db engine operation."""
    original = (
        settings.AUTH_V2_ACCESS_TOKEN_SECRET,
        settings.AUTH_V2_REFRESH_TOKEN_SECRET,
        settings.AUTH_V2_PASSWORD_RESET_SECRET,
    )
    setattr(settings, "AUTH_V2_ACCESS_TOKEN_SECRET", "feature-access-" + ("a" * 32))
    setattr(settings, "AUTH_V2_REFRESH_TOKEN_SECRET", "feature-refresh-" + ("b" * 32))
    setattr(settings, "AUTH_V2_PASSWORD_RESET_SECRET", "feature-reset-" + ("c" * 32))
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool, pool_pre_ping=True)
    yield engine
    asyncio.run(engine.dispose())
    for name, value in zip(
        (
            "AUTH_V2_ACCESS_TOKEN_SECRET",
            "AUTH_V2_REFRESH_TOKEN_SECRET",
            "AUTH_V2_PASSWORD_RESET_SECRET",
        ),
        original,
    ):
        setattr(settings, name, value)


@pytest.fixture(scope="module", name="feature_client")
def _feature_client_fixture(db_engine):
    """Perform the feature client operation."""
    factory = async_sessionmaker(db_engine, expire_on_commit=False)

    async def override_db():
        """Perform the override db operation."""
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture(name="seeded")
def _seeded_fixture(db_engine, feature_client):
    """Perform the seeded operation."""
    del feature_client

    async def setup():
        """Perform the setup operation."""
        async with db_engine.begin() as connection:
            await connection.execute(
                text(
                    "TRUNCATE TABLE audit_logs, campus_assignments, auth_sessions, refresh_tokens, "
                    "lost_found_claims, lost_found_matches, lost_found_images, lost_found_reports, "
                    "queue_entries, queue_counters, queues, event_registrations, events, "
                    "announcements, notifications, notification_outbox, user_devices, "
                    "notification_preferences, users, campuses CASCADE"
                )
            )
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            campus = Campus(
                name="Feature Campus",
                code=f"F-{uuid4().hex[:8]}",
                address_line1="1 Test Road",
                city="Test City",
                state="Test State",
                postal_code="100001",
                country="Testland",
                is_active=True,
            )
            admin = User(
                email=f"admin-{uuid4().hex}@example.com",
                password_hash="unused",
                display_name="Feature Admin",
                role=UserRole.ADMIN,
                status=UserStatus.ACTIVE,
                campus_id=None,
            )
            student = User(
                email=f"student-{uuid4().hex}@example.com",
                password_hash="unused",
                display_name="Feature Student",
                role=UserRole.STUDENT,
                status=UserStatus.ACTIVE,
            )
            faculty = User(
                email=f"faculty-{uuid4().hex}@example.com",
                password_hash="unused",
                display_name="Feature Faculty",
                role=UserRole.FACULTY,
                status=UserStatus.ACTIVE,
            )
            unassigned_admin = User(
                email=f"unassigned-admin-{uuid4().hex}@example.com",
                password_hash="unused",
                display_name="Unassigned Admin",
                role=UserRole.ADMIN,
                status=UserStatus.ACTIVE,
                campus_id=None,
            )
            suspended_admin = User(
                email=f"suspended-admin-{uuid4().hex}@example.com",
                password_hash="unused",
                display_name="Suspended Admin",
                role=UserRole.ADMIN,
                status=UserStatus.SUSPENDED,
                campus_id=None,
            )
            session.add_all(
                [campus, admin, student, faculty, unassigned_admin, suspended_admin]
            )
            await session.flush()
            student.campus_id = campus.id
            admin.campus_id = campus.id
            faculty.campus_id = campus.id

            tokens = {}
            for user in (admin, student, faculty):
                auth_session = AuthSession(
                    user_id=user.id,
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                )
                session.add(auth_session)
                await session.flush()
                token = create_access_token(
                    user.id, user.role.value, auth_session.id, settings
                )
                tokens[user.role.value] = token
            for key, user in (
                ("ADMIN_UNASSIGNED", unassigned_admin),
                ("ADMIN_SUSPENDED", suspended_admin),
            ):
                auth_session = AuthSession(
                    user_id=user.id,
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                )
                session.add(auth_session)
                await session.flush()
                tokens[key] = create_access_token(
                    user.id,
                    user.role.value,
                    auth_session.id,
                    settings,
                )
            await session.commit()
            return {
                "campus": campus,
                "admin": admin,
                "student": student,
                "faculty": faculty,
                "tokens": tokens,
            }

    return asyncio.run(setup())


def auth(token):
    """Perform the auth operation."""
    return {"Authorization": f"Bearer {token}"}


def test_queue_join_status_cancel_is_atomic(feature_client, seeded, monkeypatch):
    """Verify queue join status cancel is atomic."""
    monkeypatch.setattr(
        "app.api.v1.postgres_features.predict_postgres_queue_wait",
        lambda queue_id, queue_load, estimated_service_minutes: (7, "ml"),
    )
    admin_token = seeded["tokens"]["ADMIN"]
    student_token = seeded["tokens"]["STUDENT"]
    created = feature_client.post(
        "/api/v1/auth-v2/queues",
        headers=auth(admin_token),
        json={"name": "Admissions", "estimated_service_minutes": 5, "max_capacity": 10},
    )
    assert created.status_code == 201
    queue_id = created.json()["id"]

    joined = feature_client.post(
        f"/api/v1/auth-v2/queues/{queue_id}/entries",
        headers=auth(student_token),
    )
    assert joined.status_code == 201
    entry_id = joined.json()["id"]
    assert joined.json()["token_number"] == 1
    assert joined.json()["prediction_source"] == "ml"
    assert joined.json()["estimated_wait_minutes"] == 7
    assert joined.json()["queue_load_at_join"] == 1
    student_notifications = feature_client.get(
        "/api/v1/auth-v2/notifications",
        headers=auth(student_token),
    )
    assert student_notifications.status_code == 200
    assert student_notifications.json()["items"][0]["type"] == "QUEUE_JOINED"

    duplicate = feature_client.post(
        f"/api/v1/auth-v2/queues/{queue_id}/entries",
        headers=auth(student_token),
    )
    assert duplicate.status_code == 409

    status = feature_client.get(
        f"/api/v1/auth-v2/queues/{queue_id}/status",
        headers=auth(student_token),
    )
    assert status.status_code == 200
    assert status.json()["waiting_count"] == 1
    assert status.json()["my_token"] == 1
    active_entries = feature_client.get(
        "/api/v1/auth-v2/queues/my-entries",
        headers=auth(student_token),
    )
    assert active_entries.status_code == 200
    assert len(active_entries.json()) == 1

    faculty_cancel = feature_client.patch(
        f"/api/v1/auth-v2/queues/entries/{entry_id}/cancel",
        headers=auth(seeded["tokens"]["FACULTY"]),
    )
    assert faculty_cancel.status_code == 404
    assert (
        len(
            feature_client.get(
                "/api/v1/auth-v2/queues/my-entries",
                headers=auth(student_token),
            ).json()
        )
        == 1
    )

    cancelled = feature_client.patch(
        f"/api/v1/auth-v2/queues/entries/{entry_id}/cancel",
        headers=auth(student_token),
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert (
        feature_client.get(
            "/api/v1/auth-v2/queues/my-entries",
            headers=auth(student_token),
        ).json()
        == []
    )

    rejoined = feature_client.post(
        f"/api/v1/auth-v2/queues/{queue_id}/entries",
        headers=auth(student_token),
    )
    assert rejoined.status_code == 201
    admin_cancelled = feature_client.patch(
        f"/api/v1/auth-v2/queues/entries/{rejoined.json()['id']}/cancel",
        headers=auth(admin_token),
    )
    assert admin_cancelled.status_code == 200
    assert admin_cancelled.json()["status"] == "CANCELLED"
    assert (
        feature_client.get(
            "/api/v1/auth-v2/queues/my-entries",
            headers=auth(student_token),
        ).json()
        == []
    )


def test_fcm_device_token_is_encrypted_and_not_exposed_in_api_or_logs(
    feature_client,
    seeded,
    db_engine,
    monkeypatch,
    caplog,
):
    """Verify fcm device token is encrypted and not exposed in api or logs."""
    monkeypatch.setattr(
        settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "local-worker-encryption-key-with-at-least-32-bytes",
    )
    monkeypatch.setattr(settings, "DEVICE_SUBSCRIPTION_ENCRYPTION_KEY", None)
    monkeypatch.setattr(settings, "FCM_ENABLED", True)
    raw_token = f"synthetic-fcm-token-{uuid4().hex}"
    registered = feature_client.post(
        "/api/v1/auth-v2/notifications/devices",
        headers=auth(seeded["tokens"]["STUDENT"]),
        json={"token": raw_token, "platform": "WEB"},
    )
    assert registered.status_code == 201
    assert raw_token not in registered.text

    listed = feature_client.get(
        "/api/v1/auth-v2/notifications/devices",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert listed.status_code == 200
    assert raw_token not in listed.text
    assert raw_token not in caplog.text
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["device_id"] == registered.json()["device_id"]

    async def read_device():
        """Perform the read device operation."""
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            device = await session.get(
                UserDevice,
                UUID(registered.json()["device_id"]),
            )
            assert device is not None
            assert device.encrypted_token is not None
            assert raw_token not in device.encrypted_token
            assert decrypt_device_token(device.encrypted_token) == raw_token

    asyncio.run(read_device())

    rotated_token = f"synthetic-fcm-token-rotated-{uuid4().hex}"
    rotated = feature_client.post(
        "/api/v1/auth-v2/notifications/devices",
        headers=auth(seeded["tokens"]["STUDENT"]),
        json={
            "device_id": registered.json()["device_id"],
            "token": rotated_token,
            "platform": "WEB",
        },
    )
    assert rotated.status_code == 201
    assert rotated.json()["device_id"] == registered.json()["device_id"]
    assert rotated_token not in rotated.text

    async def verify_rotated_token():
        """Perform the verify rotated token operation."""
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            device = await session.get(
                UserDevice,
                UUID(rotated.json()["device_id"]),
            )
            assert device is not None
            assert decrypt_device_token(device.encrypted_token) == rotated_token

    asyncio.run(verify_rotated_token())


def test_push_disabled_keeps_in_app_notifications_available(
    feature_client,
    seeded,
    monkeypatch,
):
    """Verify push disabled keeps in app notifications available."""
    monkeypatch.setattr(settings, "FCM_ENABLED", False)
    monkeypatch.setattr(settings, "WEB_PUSH_ENABLED", False)
    monkeypatch.setattr(settings, "WEB_PUSH_PUBLIC_KEY", None)
    status_response = feature_client.get(
        "/api/v1/auth-v2/notifications/push-status",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert status_response.status_code == 200
    assert status_response.json()["enabled"] is False
    assert status_response.json()["providers"]["web_push"]["status"] == "disabled"

    listed = feature_client.get(
        "/api/v1/auth-v2/notifications",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert listed.status_code == 200

    registration = feature_client.post(
        "/api/v1/auth-v2/notifications/devices",
        headers=auth(seeded["tokens"]["STUDENT"]),
        json={"token": "synthetic-token-disabled", "platform": "WEB"},
    )
    assert registration.status_code == 503
    assert registration.json()["detail"]["code"] == "FCM_DISABLED"


def _web_push_subscription(endpoint="https://fcm.googleapis.com/fcm/send/synthetic"):
    """Perform the web push subscription operation."""
    public_key = (
        base64.urlsafe_b64encode(b"\x04" + (b"p" * 64)).decode("ascii").rstrip("=")
    )
    auth_key = base64.urlsafe_b64encode(b"a" * 16).decode("ascii").rstrip("=")
    return {
        "endpoint": endpoint,
        "expirationTime": None,
        "keys": {"p256dh": public_key, "auth": auth_key},
    }


def test_web_push_registration_encrypts_subscription_and_checks_ownership(
    feature_client,
    seeded,
    db_engine,
    monkeypatch,
    caplog,
):
    """Verify web push registration encrypts subscription and checks ownership."""
    encryption_key = "synthetic-web-push-encryption-key-at-least-32-bytes"
    monkeypatch.setattr(settings, "WEB_PUSH_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_PUBLIC_KEY", "synthetic-public-vapid-key")
    monkeypatch.setattr(settings, "DEVICE_SUBSCRIPTION_ENCRYPTION_KEY", encryption_key)
    subscription = _web_push_subscription()
    endpoint = subscription["endpoint"]
    public_key = subscription["keys"]["p256dh"]
    payload = {"platform": "WEB", "subscription": subscription}

    registered = feature_client.post(
        "/api/v1/auth-v2/notifications/devices",
        headers=auth(seeded["tokens"]["STUDENT"]),
        json=payload,
    )
    assert registered.status_code == 201
    assert registered.json()["provider"] == "WEB_PUSH"
    assert endpoint not in registered.text
    assert public_key not in registered.text
    assert endpoint not in caplog.text
    assert public_key not in caplog.text

    async def read_device():
        """Perform the read device operation."""
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            device = await session.get(
                UserDevice,
                UUID(registered.json()["device_id"]),
            )
            assert device is not None
            assert device.provider == "WEB_PUSH"
            assert device.encrypted_token is None
            assert device.encrypted_subscription is not None
            assert endpoint not in device.encrypted_subscription
            assert public_key not in device.encrypted_subscription
            stored = decrypt_device_token(device.encrypted_subscription)
            assert json.loads(stored) == subscription

    asyncio.run(read_device())

    updated_subscription = _web_push_subscription(
        "https://updates.push.services.mozilla.com/wpush/v2/rotated"
    )
    updated = feature_client.post(
        "/api/v1/auth-v2/notifications/devices",
        headers=auth(seeded["tokens"]["STUDENT"]),
        json={
            "device_id": registered.json()["device_id"],
            "platform": "WEB",
            "subscription": updated_subscription,
        },
    )
    assert updated.status_code == 201
    assert updated.json()["device_id"] == registered.json()["device_id"]

    account_switch = feature_client.post(
        "/api/v1/auth-v2/notifications/devices",
        headers=auth(seeded["tokens"]["FACULTY"]),
        json={
            "platform": "WEB",
            "subscription": updated_subscription,
        },
    )
    assert account_switch.status_code == 409
    assert account_switch.json()["detail"]["code"] == "DEVICE_TOKEN_IN_USE"

    forbidden_delete = feature_client.delete(
        f"/api/v1/auth-v2/notifications/devices/{registered.json()['device_id']}",
        headers=auth(seeded["tokens"]["FACULTY"]),
    )
    assert forbidden_delete.status_code == 404

    removed = feature_client.delete(
        f"/api/v1/auth-v2/notifications/devices/{registered.json()['device_id']}",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert removed.status_code == 200
    assert removed.json()["deleted"] is True


def test_web_push_registration_rejects_untrusted_endpoint_and_missing_provider(
    feature_client,
    seeded,
    monkeypatch,
):
    """Verify web push registration rejects untrusted endpoint and missing provider."""
    headers = auth(seeded["tokens"]["STUDENT"])
    monkeypatch.setattr(settings, "WEB_PUSH_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_PUBLIC_KEY", "synthetic-vapid-public")

    invalid_endpoint = feature_client.post(
        "/api/v1/auth-v2/notifications/devices",
        headers=headers,
        json={
            "platform": "WEB",
            "subscription": _web_push_subscription("https://127.0.0.1/push"),
        },
    )
    assert invalid_endpoint.status_code == 422

    monkeypatch.setattr(settings, "WEB_PUSH_ENABLED", False)
    not_configured = feature_client.post(
        "/api/v1/auth-v2/notifications/devices",
        headers=headers,
        json={"platform": "WEB", "subscription": _web_push_subscription()},
    )
    assert not_configured.status_code == 503
    assert not_configured.json()["detail"]["code"] == "WEB_PUSH_NOT_CONFIGURED"


def test_auth_v2_notifications_match_frontend_contract(feature_client, seeded):
    """Verify auth v2 notifications match frontend contract."""
    title = f"Notification {uuid4().hex}"
    created = feature_client.post(
        "/api/v1/auth-v2/notifications",
        headers=auth(seeded["tokens"]["ADMIN"]),
        json={
            "user_id": str(seeded["student"].id),
            "type": "SYSTEM",
            "title": title,
            "body": "Verify notification list and read state.",
            "data": {},
        },
    )
    assert created.status_code == 201

    listed = feature_client.get(
        "/api/v1/auth-v2/notifications",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["unread_count"] == 1
    assert [item["title"] for item in listed.json()["items"]] == [title]

    notification_id = listed.json()["items"][0]["id"]
    marked_read = feature_client.patch(
        f"/api/v1/auth-v2/notifications/{notification_id}/read",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert marked_read.status_code == 200
    assert marked_read.json()["is_read"] is True

    unread_count = feature_client.get(
        "/api/v1/auth-v2/notifications/unread-count",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert unread_count.status_code == 200
    assert unread_count.json() == {"unread_count": 0}


def test_lost_found_claim_review_and_campus_isolation(feature_client, seeded):
    """Verify lost found claim review and campus isolation."""
    student_token = seeded["tokens"]["STUDENT"]
    admin_token = seeded["tokens"]["ADMIN"]
    report = feature_client.post(
        "/api/v1/auth-v2/lost-found/reports",
        headers=auth(student_token),
        json={
            "report_type": "FOUND",
            "item_title": "Black wallet",
            "description": "A black leather wallet found near the library.",
            "category": "ACCESSORIES",
            "location": "Main Library",
            "lost_found_date": str(date.today()),
            "item_characteristics": {"color": "black"},
        },
    )
    assert report.status_code == 201
    report_id = report.json()["id"]
    report_details = feature_client.get(
        f"/api/v1/auth-v2/lost-found/reports/{report_id}",
        headers=auth(student_token),
    )
    assert report_details.status_code == 200
    assert report_details.json()["reporter_uid"] == str(seeded["student"].id)
    images = feature_client.get(
        f"/api/v1/auth-v2/lost-found/reports/{report_id}/images",
        headers=auth(student_token),
    )
    assert images.status_code == 200
    assert images.json() == {"items": []}

    claim = feature_client.post(
        f"/api/v1/auth-v2/lost-found/reports/{report_id}/claims",
        headers=auth(admin_token),
        json={
            "message": "This wallet belongs to the administrator.",
            "evidence": {"receipt": "visible"},
        },
    )
    assert claim.status_code == 201
    review = feature_client.patch(
        f"/api/v1/auth-v2/lost-found/claims/{claim.json()['id']}/review",
        headers=auth(admin_token),
        json={"decision": "APPROVED"},
    )
    assert review.status_code == 200
    assert review.json()["status"] == "APPROVED"
    claims = feature_client.get(
        f"/api/v1/auth-v2/lost-found/reports/{report_id}/claims",
        headers=auth(student_token),
    )
    assert claims.status_code == 200
    assert claims.json()[0]["claimant_uid"] == str(seeded["admin"].id)
    student_notifications = feature_client.get(
        "/api/v1/auth-v2/notifications",
        headers=auth(student_token),
    )
    assert any(
        item["title"] == "New Lost & Found claim"
        for item in student_notifications.json()["items"]
    )
    admin_notifications = feature_client.get(
        "/api/v1/auth-v2/notifications",
        headers=auth(admin_token),
    )
    assert any(
        item["title"] == "Lost & Found claim reviewed"
        for item in admin_notifications.json()["items"]
    )

    matches = feature_client.get(
        f"/api/v1/auth-v2/lost-found/reports/{report_id}/matches",
        headers=auth(student_token),
    )
    assert matches.status_code == 200


def test_image_upload_hides_provider_configuration_details(
    feature_client,
    seeded,
):
    """Keep image-provider configuration details out of API responses."""
    report = feature_client.post(
        "/api/v1/auth-v2/lost-found/reports",
        headers=auth(seeded["tokens"]["STUDENT"]),
        json={
            "report_type": "FOUND",
            "item_title": "Umbrella",
            "description": "A black umbrella found near the library.",
            "category": "OTHER",
            "location": "Main Library",
            "lost_found_date": str(date.today()),
        },
    )
    assert report.status_code == 201

    with patch(
        "app.api.v1.postgres_features.get_imagekit_client",
        side_effect=ImageKitConfigurationError(
            "private provider configuration details"
        ),
    ):
        response = feature_client.post(
            f"/api/v1/auth-v2/lost-found/reports/{report.json()['id']}/images",
            headers=auth(seeded["tokens"]["STUDENT"]),
            files={"file": ("umbrella.png", b"\x89PNG\r\n\x1a\n", "image/png")},
        )

    assert response.status_code == 503
    assert response.json()["detail"]["message"] == "Image storage is not configured."
    assert "private provider configuration details" not in response.text


def test_announcement_event_and_notification_routes(feature_client, seeded):
    """Verify announcement event and notification routes."""
    admin_token = seeded["tokens"]["ADMIN"]
    faculty_token = seeded["tokens"]["FACULTY"]
    student_token = seeded["tokens"]["STUDENT"]

    admin_draft = feature_client.post(
        "/api/v1/auth-v2/announcements",
        headers=auth(admin_token),
        json={
            "title": "Private Admin Draft",
            "body": "This unpublished draft belongs to the administrator.",
            "category": "GENERAL",
            "priority": "NORMAL",
            "target_roles": ["STUDENT"],
        },
    )
    assert admin_draft.status_code == 201

    faculty_draft = feature_client.post(
        "/api/v1/auth-v2/announcements",
        headers=auth(faculty_token),
        json={
            "title": "Faculty Draft",
            "body": "This unpublished draft belongs to faculty.",
            "category": "ACADEMIC",
            "priority": "NORMAL",
            "target_roles": ["STUDENT"],
        },
    )
    assert faculty_draft.status_code == 201
    faculty_drafts = feature_client.get(
        "/api/v1/auth-v2/announcements?status=DRAFT",
        headers=auth(faculty_token),
    )
    assert faculty_drafts.status_code == 200
    assert {item["title"] for item in faculty_drafts.json()} == {"Faculty Draft"}
    student_drafts = feature_client.get(
        "/api/v1/auth-v2/announcements?status=DRAFT",
        headers=auth(student_token),
    )
    assert student_drafts.status_code == 200
    assert student_drafts.json() == []

    announcement = feature_client.post(
        "/api/v1/auth-v2/announcements",
        headers=auth(admin_token),
        json={
            "title": "Exam Notice",
            "body": "Exams begin next week.",
            "category": "EXAM",
            "priority": "HIGH",
            "target_roles": ["STUDENT"],
        },
    )
    assert announcement.status_code == 201
    announcement_id = announcement.json()["id"]
    published = feature_client.post(
        f"/api/v1/auth-v2/announcements/{announcement_id}/publish",
        headers=auth(admin_token),
    )
    assert published.status_code == 200
    listed = feature_client.get(
        "/api/v1/auth-v2/announcements",
        headers=auth(student_token),
    )
    assert listed.status_code == 200
    assert any(item["id"] == announcement_id for item in listed.json())

    now = datetime.now(timezone.utc)
    event = feature_client.post(
        "/api/v1/auth-v2/events",
        headers=auth(admin_token),
        json={
            "title": "Campus Workshop",
            "description": "A practical PostgreSQL workshop.",
            "category": "WORKSHOP",
            "location": "Lab 1",
            "starts_at": (now + timedelta(days=1)).isoformat(),
            "ends_at": (now + timedelta(days=1, hours=2)).isoformat(),
            "capacity": 2,
            "target_roles": ["STUDENT"],
        },
    )
    assert event.status_code == 201
    event_id = event.json()["id"]
    faculty_event = feature_client.post(
        "/api/v1/auth-v2/events",
        headers=auth(faculty_token),
        json={
            "title": "Faculty Draft Event",
            "description": "Unpublished event owned by faculty.",
            "category": "WORKSHOP",
            "location": "Lab 2",
            "starts_at": (now + timedelta(days=2)).isoformat(),
            "ends_at": (now + timedelta(days=2, hours=2)).isoformat(),
            "target_roles": ["STUDENT"],
        },
    )
    assert faculty_event.status_code == 201
    faculty_events = feature_client.get(
        "/api/v1/auth-v2/events?status=DRAFT",
        headers=auth(faculty_token),
    )
    assert faculty_events.status_code == 200
    assert {item["title"] for item in faculty_events.json()} == {"Faculty Draft Event"}
    student_events = feature_client.get(
        "/api/v1/auth-v2/events?status=DRAFT",
        headers=auth(student_token),
    )
    assert student_events.status_code == 200
    assert student_events.json() == []
    feature_client.post(
        f"/api/v1/auth-v2/events/{event_id}/publish", headers=auth(admin_token)
    )
    registered = feature_client.post(
        f"/api/v1/auth-v2/events/{event_id}/register",
        headers=auth(student_token),
    )
    assert registered.status_code == 201
    duplicate = feature_client.post(
        f"/api/v1/auth-v2/events/{event_id}/register",
        headers=auth(student_token),
    )
    assert duplicate.status_code == 409
    admin_notifications = feature_client.get(
        "/api/v1/auth-v2/notifications",
        headers=auth(admin_token),
    )
    assert any(
        item["title"] == "New event registration"
        for item in admin_notifications.json()["items"]
    )
    cancelled_event = feature_client.post(
        f"/api/v1/auth-v2/events/{event_id}/cancel",
        headers=auth(admin_token),
    )
    assert cancelled_event.status_code == 200
    student_notifications = feature_client.get(
        "/api/v1/auth-v2/notifications",
        headers=auth(student_token),
    )
    assert any(
        item["title"] == "Event cancelled"
        for item in student_notifications.json()["items"]
    )

    preferences = feature_client.patch(
        "/api/v1/auth-v2/notifications/preferences",
        headers=auth(student_token),
        json={"push_enabled": True, "enabled_types": {"SYSTEM": True}},
    )
    assert preferences.status_code == 200
    unread = feature_client.get(
        "/api/v1/auth-v2/notifications/unread-count",
        headers=auth(student_token),
    )
    assert unread.status_code == 200


def test_announcement_categories_crud_filters_and_validates_payloads(
    feature_client,
    seeded,
):
    """Verify announcement categories crud filters and validates payloads."""
    admin_token = seeded["tokens"]["ADMIN"]
    categories = [
        "GENERAL",
        "ACADEMIC",
        "EXAMINATION",
        "PLACEMENT",
        "HOLIDAY",
        "EMERGENCY",
        "OTHER",
        "EXAM",
        "EVENT",
        "SAFETY",
        "MAINTENANCE",
    ]
    priorities = ["LOW", "NORMAL", "HIGH", "URGENT"]
    expires_at = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    announcement_ids = {}

    for index, category in enumerate(categories):
        created = feature_client.post(
            "/api/v1/auth-v2/announcements",
            headers=auth(admin_token),
            json={
                "title": f"Notice {category}",
                "body": f"Details for the {category} announcement.",
                "category": category,
                "priority": priorities[index % len(priorities)],
                "target_roles": ["ADMIN", "FACULTY"],
                "expires_at": expires_at,
            },
        )
        assert created.status_code == 201, created.text
        assert created.json()["category"] == category
        assert created.json()["priority"] == priorities[index % len(priorities)]
        assert created.json()["target_roles"] == ["ADMIN", "FACULTY"]
        assert datetime.fromisoformat(created.json()["expires_at"]).tzinfo is not None
        announcement_ids[category] = created.json()["id"]

        filtered = feature_client.get(
            f"/api/v1/auth-v2/announcements?category={category}",
            headers=auth(admin_token),
        )
        assert filtered.status_code == 200
        assert any(item["id"] == announcement_ids[category] for item in filtered.json())

    detail = feature_client.get(
        f"/api/v1/auth-v2/announcements/{announcement_ids['EXAM']}",
        headers=auth(admin_token),
    )
    assert detail.status_code == 200
    assert detail.json()["category"] == "EXAM"

    updated_expiry = (datetime.now(timezone.utc) + timedelta(days=4)).isoformat()
    updated = feature_client.patch(
        f"/api/v1/auth-v2/announcements/{announcement_ids['EXAM']}",
        headers=auth(admin_token),
        json={
            "category": "PLACEMENT",
            "priority": "URGENT",
            "target_roles": ["ADMIN", "STAFF"],
            "expires_at": updated_expiry,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["category"] == "PLACEMENT"
    assert updated.json()["priority"] == "URGENT"
    assert updated.json()["target_roles"] == ["ADMIN", "STAFF"]
    assert datetime.fromisoformat(updated.json()["expires_at"]).tzinfo is not None

    placement_filter = feature_client.get(
        "/api/v1/auth-v2/announcements?category=PLACEMENT&priority=URGENT",
        headers=auth(admin_token),
    )
    assert placement_filter.status_code == 200
    assert announcement_ids["EXAM"] in {item["id"] for item in placement_filter.json()}

    cleared_expiry = feature_client.patch(
        f"/api/v1/auth-v2/announcements/{announcement_ids['EXAM']}",
        headers=auth(admin_token),
        json={"expires_at": None},
    )
    assert cleared_expiry.status_code == 200
    assert cleared_expiry.json()["expires_at"] is None

    invalid_payloads = [
        {"category": "UNKNOWN"},
        {"priority": "CRITICAL"},
        {"target_roles": []},
        {"target_roles": ["SUPERUSER"]},
        {"expires_at": datetime.now().isoformat()},
        {"expires_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()},
    ]
    for invalid_field in invalid_payloads:
        response = feature_client.post(
            "/api/v1/auth-v2/announcements",
            headers=auth(admin_token),
            json={
                "title": "Invalid Notice",
                "body": "This payload should be rejected.",
                **invalid_field,
            },
        )
        assert response.status_code == 422

    for invalid_update in (
        {"priority": None},
        {"target_roles": []},
        {"category": "UNKNOWN"},
        {"expires_at": datetime.now().isoformat()},
    ):
        response = feature_client.patch(
            f"/api/v1/auth-v2/announcements/{announcement_ids['EXAM']}",
            headers=auth(admin_token),
            json=invalid_update,
        )
        assert response.status_code == 422


def test_admin_lists_do_not_require_campus_but_suspended_accounts_are_rejected(
    feature_client,
    seeded,
):
    """Verify admin lists do not require campus but suspended accounts are rejected."""
    endpoints = (
        "/api/v1/auth-v2/queues",
        "/api/v1/auth-v2/events",
        "/api/v1/auth-v2/announcements",
        "/api/v1/auth-v2/lost-found/reports",
    )
    unassigned_admin = auth(seeded["tokens"]["ADMIN_UNASSIGNED"])
    suspended_admin = auth(seeded["tokens"]["ADMIN_SUSPENDED"])

    for endpoint in endpoints:
        response = feature_client.get(endpoint, headers=unassigned_admin)
        assert response.status_code == 200, (endpoint, response.text)

        suspended_response = feature_client.get(endpoint, headers=suspended_admin)
        assert suspended_response.status_code == 403
        assert suspended_response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"


def test_database_admin_role_is_used_even_if_access_token_claim_is_stale(
    feature_client,
    seeded,
    db_engine,
):
    """Verify database admin role is used even if access token claim is stale."""
    token = seeded["tokens"]["STUDENT"]
    assert decode_access_token(token, settings)["role"] == "STUDENT"

    async def promote_user():
        """Perform the promote user operation."""
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            student = await session.get(User, seeded["student"].id)
            student.role = UserRole.ADMIN
            await session.commit()

    asyncio.run(promote_user())
    response = feature_client.post(
        "/api/v1/auth-v2/queues",
        headers=auth(token),
        json={"name": "Promoted Admin Queue"},
    )
    assert response.status_code == 201


def test_admin_queue_counter_reconciliation_is_explicit_and_audited(
    feature_client,
    seeded,
    db_engine,
):
    """Verify admin queue counter reconciliation is explicit and audited."""
    queue = feature_client.post(
        "/api/v1/auth-v2/queues",
        headers=auth(seeded["tokens"]["ADMIN"]),
        json={"name": "Reconciliation Queue"},
    )
    assert queue.status_code == 201
    queue_id = UUID(queue.json()["id"])
    joined = feature_client.post(
        f"/api/v1/auth-v2/queues/{queue_id}/entries",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert joined.status_code == 201

    async def corrupt_counter():
        """Perform the corrupt counter operation."""
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            counter = await session.get(QueueCounter, queue_id)
            counter.waiting_count = 0
            counter.next_token = 1
            await session.commit()

    asyncio.run(corrupt_counter())
    report = feature_client.post(
        f"/api/v1/auth-v2/queues/{queue_id}/reconcile",
        headers=auth(seeded["tokens"]["ADMIN"]),
        json={"apply": False},
    )
    assert report.status_code == 200
    assert report.json()["needs_repair"] is True
    assert report.json()["repaired"] is False
    assert report.json()["actual_active_count"] == 1

    forbidden = feature_client.post(
        f"/api/v1/auth-v2/queues/{queue_id}/reconcile",
        headers=auth(seeded["tokens"]["STUDENT"]),
        json={"apply": True},
    )
    assert forbidden.status_code == 403

    repaired = feature_client.post(
        f"/api/v1/auth-v2/queues/{queue_id}/reconcile",
        headers=auth(seeded["tokens"]["ADMIN"]),
        json={"apply": True},
    )
    assert repaired.status_code == 200
    assert repaired.json()["repaired"] is True

    async def check_repair_and_audit():
        """Perform the check repair and audit operation."""
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            counter = await session.get(QueueCounter, queue_id)
            audit = await session.scalar(
                select(AuditLog).where(
                    AuditLog.entity_type == "queue",
                    AuditLog.entity_id == str(queue_id),
                    AuditLog.action == "QUEUE_COUNTERS_RECONCILED",
                )
            )
            assert counter.waiting_count == 1
            assert counter.next_token == 2
            assert audit is not None
            assert audit.actor_user_id == seeded["admin"].id

    asyncio.run(check_repair_and_audit())


def test_admin_event_registration_reconciliation_is_audited(
    feature_client,
    seeded,
    db_engine,
):
    """Verify admin event registration reconciliation is audited."""
    now = datetime.now(timezone.utc)
    event = feature_client.post(
        "/api/v1/auth-v2/events",
        headers=auth(seeded["tokens"]["ADMIN"]),
        json={
            "title": "Reconcile Registration Count",
            "description": "Ensure stored counts match active registrations.",
            "category": "WORKSHOP",
            "location": "Lab 1",
            "starts_at": (now + timedelta(days=1)).isoformat(),
            "ends_at": (now + timedelta(days=1, hours=1)).isoformat(),
            "capacity": 2,
            "target_roles": ["STUDENT"],
        },
    )
    assert event.status_code == 201
    event_id = UUID(event.json()["id"])
    published = feature_client.post(
        f"/api/v1/auth-v2/events/{event_id}/publish",
        headers=auth(seeded["tokens"]["ADMIN"]),
    )
    assert published.status_code == 200
    registered = feature_client.post(
        f"/api/v1/auth-v2/events/{event_id}/register",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert registered.status_code == 201

    async def corrupt_count():
        """Perform the corrupt count operation."""
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            item = await session.get(Event, event_id)
            item.registered_count = 0
            await session.commit()

    asyncio.run(corrupt_count())
    forbidden = feature_client.post(
        f"/api/v1/auth-v2/events/{event_id}/reconcile-registration-count",
        headers=auth(seeded["tokens"]["STUDENT"]),
    )
    assert forbidden.status_code == 403

    reconciled = feature_client.post(
        f"/api/v1/auth-v2/events/{event_id}/reconcile-registration-count",
        headers=auth(seeded["tokens"]["ADMIN"]),
    )
    assert reconciled.status_code == 200
    assert reconciled.json()["stored_count"] == 0
    assert reconciled.json()["actual_count"] == 1
    assert reconciled.json()["changed"] is True

    async def check_event_and_audit():
        """Perform the check event and audit operation."""
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            item = await session.get(Event, event_id)
            registrations = (
                (
                    await session.execute(
                        select(EventRegistration).where(
                            EventRegistration.event_id == event_id,
                            EventRegistration.cancelled_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            audit = await session.scalar(
                select(AuditLog).where(
                    AuditLog.entity_type == "event",
                    AuditLog.entity_id == str(event_id),
                    AuditLog.action == "EVENT_REGISTRATION_COUNT_RECONCILED",
                )
            )
            assert item.registered_count == len(registrations) == 1
            assert audit is not None
            assert audit.actor_user_id == seeded["admin"].id

    asyncio.run(check_event_and_audit())


def test_admin_outbox_route_uses_postgres_worker_and_rejects_students(
    feature_client,
    seeded,
    monkeypatch,
):
    """Verify admin outbox route uses postgres worker and rejects students."""
    monkeypatch.setattr(settings, "FCM_ENABLED", True)
    calls = []

    async def fake_processor(batch_size):
        """Perform the fake processor operation."""
        calls.append(batch_size)
        return {
            "processed": 2,
            "sent": 1,
            "suppressed": 0,
            "retried": 1,
            "failed": 0,
            "skipped": 0,
        }

    monkeypatch.setattr(
        "app.api.v1.postgres_features.process_postgres_notification_outbox",
        fake_processor,
    )
    forbidden = feature_client.post(
        "/api/v1/auth-v2/notifications/admin/outbox/process",
        headers=auth(seeded["tokens"]["STUDENT"]),
        params={"batch_size": 5},
    )
    assert forbidden.status_code == 403
    assert not calls

    processed = feature_client.post(
        "/api/v1/auth-v2/notifications/admin/outbox/process",
        headers=auth(seeded["tokens"]["ADMIN"]),
        params={"batch_size": 5},
    )
    assert processed.status_code == 200
    assert processed.json()["retried"] == 1
    assert calls == [5]
