"""Provide test firestore emulator functionality and tests."""

import os
from datetime import date, datetime, timedelta, timezone
import time
from urllib.parse import urlsplit
from uuid import uuid4
from unittest.mock import patch

import firebase_admin
import httpx
import pytest
from firebase_admin import auth as firebase_auth
from google.auth.credentials import AnonymousCredentials
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.config import settings as app_settings
from app.core.device_tokens import decrypt_device_token
from app.core import firebase as firebase_core
from app.database import firestore as firestore_database
from app.main import app
from app.modules.auth.service import get_user_profile, sync_user_profile
from app.modules.campuses import service as campus_service
from app.modules.campuses.schemas import CampusCreate
from app.modules.events import service as event_service
from app.modules.events.schemas import EventResponse
from app.modules.lost_found import service as lost_found_service
from app.modules.lost_found.schemas import ReportCreate
from app.modules.lost_found.enums import ReportCategory, ReportType
from app.modules.notifications import service as notification_service
from app.modules.notifications.schemas import (
    DevicePlatform,
    DeviceRegisterRequest,
    NotificationCreate,
    NotificationType,
)
from app.modules.queues import entry_service as queue_entry_service
from app.modules.queues import prediction_service as queue_prediction_service
from app.modules.queues import service as queue_service
from app.modules.queues.schemas import QueueCreate


TEST_PROJECT_ID = "demo-campusloop-emulator"
RUN_EMULATOR_TESTS = os.environ.get("RUN_FIRESTORE_EMULATOR_TESTS") == "1"

pytestmark = pytest.mark.skipif(
    not RUN_EMULATOR_TESTS,
    reason="Set RUN_FIRESTORE_EMULATOR_TESTS=1 to run Firestore emulator tests.",
)


@pytest.fixture(name="emulator_firestore")
def _emulator_firestore_fixture(monkeypatch):
    """Perform the emulator firestore operation."""
    monkeypatch.setattr(app_settings, "FCM_ENABLED", True)
    host = os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()
    if not host:
        pytest.fail(
            "FIRESTORE_EMULATOR_HOST is required when emulator tests are enabled."
        )
    auth_host = os.environ.get(
        "FIREBASE_AUTH_EMULATOR_HOST",
        "127.0.0.1:9099",
    ).strip()
    if not auth_host:
        pytest.fail("FIREBASE_AUTH_EMULATOR_HOST is required for emulator tests.")

    parsed_host = urlsplit(f"//{host}")
    if parsed_host.hostname not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Firestore emulator tests require a loopback emulator host.")
    parsed_auth_host = urlsplit(f"//{auth_host}")
    if parsed_auth_host.hostname not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Firebase Auth emulator tests require a loopback emulator host.")

    configured_project = os.environ.get("FIREBASE_PROJECT_ID")
    if configured_project and configured_project != TEST_PROJECT_ID:
        pytest.fail("FIREBASE_PROJECT_ID must be the dedicated emulator test project.")

    try:
        existing_app = firebase_admin.get_app()
    except ValueError:
        existing_app = None
    if existing_app is not None and existing_app.project_id != TEST_PROJECT_ID:
        pytest.fail(
            "Refusing to use a Firebase app outside the dedicated emulator test project."
        )

    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", host)
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", auth_host)
    monkeypatch.setenv("GCLOUD_PROJECT", TEST_PROJECT_ID)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    emulator_settings = Settings(
        APP_ENV="testing",
        FIREBASE_PROJECT_ID=TEST_PROJECT_ID,
        GOOGLE_APPLICATION_CREDENTIALS=None,
        FIRESTORE_EMULATOR_HOST=host,
        FIREBASE_AUTH_EMULATOR_HOST=auth_host,
        USE_FIREBASE_EMULATORS=True,
        _env_file=None,
    )
    monkeypatch.setattr(firebase_core, "settings", emulator_settings)

    firebase_core.get_firebase_app.cache_clear()
    firestore_database.get_firestore_client.cache_clear()
    firebase_app = firebase_core.get_firebase_app()
    firebase_credential = firebase_app.credential
    if firebase_credential is None or not isinstance(
        firebase_credential.get_credential(),
        AnonymousCredentials,
    ):
        pytest.fail("Firestore emulator tests require anonymous Firebase credentials.")
    db = firestore_database.get_firestore_client()
    if db.project != TEST_PROJECT_ID:
        pytest.fail(
            "Refusing to run emulator tests with an unexpected Firestore project."
        )

    data = {
        "db": db,
        "user_ids": set(),
        "event_ids": set(),
        "notification_ids": set(),
        "auth_user_ids": set(),
        "campus_ids": set(),
        "queue_ids": set(),
        "entry_ids": set(),
        "lost_report_ids": set(),
        "device_ids": set(),
        "firebase_app": firebase_app,
    }
    try:
        yield data
    finally:
        for auth_user_id in data["auth_user_ids"]:
            try:
                firebase_auth.delete_user(
                    auth_user_id,
                    app=firebase_app,
                )
            except firebase_auth.UserNotFoundError:
                pass

        for report_id in data["lost_report_ids"]:
            for claim in (
                db.collection(lost_found_service.CLAIMS_COLLECTION)
                .where("reportId", "==", report_id)
                .stream()
            ):
                claim.reference.delete()
            for audit in (
                db.collection(lost_found_service.AUDIT_COLLECTION)
                .where("reportId", "==", report_id)
                .stream()
            ):
                audit.reference.delete()
            db.collection(lost_found_service.REPORTS_COLLECTION).document(
                report_id
            ).delete()

        for queue_id in data["queue_ids"]:
            for entry in (
                db.collection(queue_entry_service.QUEUE_ENTRIES_COLLECTION)
                .where("queueId", "==", queue_id)
                .stream()
            ):
                entry.reference.delete()
                active_id = entry.to_dict().get(
                    "studentUid"
                ) and queue_entry_service._active_entry_document_id(
                    queue_id,
                    entry.to_dict()["studentUid"],
                )
                if active_id:
                    db.collection(
                        queue_entry_service.QUEUE_ACTIVE_ENTRIES_COLLECTION
                    ).document(active_id).delete()
            db.collection(queue_entry_service.QUEUE_COUNTERS_COLLECTION).document(
                queue_id
            ).delete()
            db.collection(queue_service.QUEUES_COLLECTION).document(queue_id).delete()

        for campus_id in data["campus_ids"]:
            campus_ref = db.collection(campus_service.CAMPUSES_COLLECTION).document(
                campus_id
            )
            campus_snapshot = campus_ref.get()
            if campus_snapshot.exists:
                campus_data = campus_snapshot.to_dict()
                code = campus_data.get("code")
                if code:
                    db.collection(campus_service.CAMPUS_CODES_COLLECTION).document(
                        code
                    ).delete()
            campus_ref.delete()
            for audit in (
                db.collection(campus_service.AUDIT_COLLECTION)
                .where("campusId", "==", campus_id)
                .stream()
            ):
                audit.reference.delete()

        for event_id in data["event_ids"]:
            event_ref = db.collection(event_service.EVENTS_COLLECTION).document(
                event_id
            )
            for registration in event_ref.collection("registrations").stream():
                registration.reference.delete()
            event_ref.delete()
            for audit in (
                db.collection(event_service.EVENT_AUDIT_COLLECTION)
                .where("eventId", "==", event_id)
                .stream()
            ):
                audit.reference.delete()

        for user_id in data["user_ids"]:
            db.collection("users").document(user_id).delete()
            for notification in (
                db.collection(notification_service.NOTIFICATIONS_COLLECTION)
                .where("userId", "==", user_id)
                .stream()
            ):
                notification.reference.delete()
                db.collection(notification_service.OUTBOX_COLLECTION).document(
                    notification.id
                ).delete()

        for device_id in data["device_ids"]:
            db.collection(notification_service.DEVICES_COLLECTION).document(
                device_id
            ).delete()

        for notification_id in data["notification_ids"]:
            db.collection(notification_service.NOTIFICATIONS_COLLECTION).document(
                notification_id
            ).delete()
            db.collection(notification_service.OUTBOX_COLLECTION).document(
                notification_id
            ).delete()

        firestore_database.get_firestore_client.cache_clear()
        firebase_core.get_firebase_app.cache_clear()
        if existing_app is None:
            firebase_admin.delete_app(firebase_app)


def _campus_user(uid: str, campus_id: str, role: str = "STUDENT"):
    """Perform the campus user operation."""
    return {
        "firebase_user": {"uid": uid},
        "profile": {
            "uid": uid,
            "role": role,
            "status": "ACTIVE",
            "campusId": campus_id,
        },
    }


def _event_document(campus_id: str, created_by: str) -> dict:
    """Perform the event document operation."""
    starts_at = datetime.now(timezone.utc) + timedelta(hours=2)
    created_at = datetime.now(timezone.utc)
    return {
        "campusId": campus_id,
        "title": "Emulator integration event",
        "description": "Event used by the Firestore emulator test.",
        "category": "OTHER",
        "location": "Campus test location",
        "startsAt": starts_at,
        "endsAt": starts_at + timedelta(hours=1),
        "registrationDeadline": None,
        "capacity": 1,
        "targetRoles": ["STUDENT"],
        "status": "PUBLISHED",
        "createdBy": created_by,
        "registeredCount": 0,
        "createdAt": created_at,
        "updatedAt": created_at,
    }


def test_user_profile_persists_and_can_be_retrieved(emulator_firestore):
    """Verify user profile persists and can be retrieved."""
    db = emulator_firestore["db"]
    uid = f"step7-user-{uuid4().hex}"
    emulator_firestore["user_ids"].add(uid)

    profile = sync_user_profile(
        {
            "uid": uid,
            "email": f"{uid}@example.invalid",
            "name": "Emulator Test User",
            "email_verified": True,
        }
    )

    assert profile["uid"] == uid
    assert profile["role"] == "STUDENT"
    assert get_user_profile(uid)["email"] == f"{uid}@example.invalid"
    assert db.collection("users").document(uid).get().exists


def test_firebase_auth_emulator_creates_and_deletes_user(emulator_firestore):
    """Verify firebase auth emulator creates and deletes user."""
    firebase_app = emulator_firestore["firebase_app"]
    uid = f"step7-auth-{uuid4().hex}"
    emulator_firestore["auth_user_ids"].add(uid)

    created = firebase_auth.create_user(
        uid=uid,
        email=f"{uid}@example.invalid",
        app=firebase_app,
    )
    retrieved = firebase_auth.get_user(created.uid, app=firebase_app)

    assert retrieved.uid == uid
    assert retrieved.email == f"{uid}@example.invalid"

    firebase_auth.delete_user(uid, app=firebase_app)
    emulator_firestore["auth_user_ids"].discard(uid)

    with pytest.raises(firebase_auth.UserNotFoundError):
        firebase_auth.get_user(uid, app=firebase_app)


def test_authentication_and_rbac_use_emulator_token_and_profile(
    emulator_firestore,
):
    """Verify authentication and rbac use emulator token and profile."""
    auth_host = os.environ["FIREBASE_AUTH_EMULATOR_HOST"]
    email = f"step7-auth-{uuid4().hex}@example.invalid"
    password = f"Emulator-{uuid4().hex}-Password"

    response = httpx.post(
        "http://"
        f"{auth_host}/identitytoolkit.googleapis.com/v1/"
        "accounts:signUp?key=emulator-api-key",
        json={
            "email": email,
            "password": password,
            "returnSecureToken": True,
        },
        timeout=10,
    )
    assert response.status_code == 200, response.text

    auth_data = response.json()
    uid = auth_data["localId"]
    emulator_firestore["auth_user_ids"].add(uid)
    emulator_firestore["user_ids"].add(uid)
    sync_user_profile(
        {
            "uid": uid,
            "email": email,
            "name": "RBAC Emulator User",
            "email_verified": False,
        }
    )

    client = TestClient(app)
    token = auth_data["idToken"]

    authenticated = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert authenticated.status_code == 200
    assert authenticated.json()["uid"] == uid

    denied = client.get(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "INSUFFICIENT_PERMISSIONS"

    user_ref = emulator_firestore["db"].collection("users").document(uid)
    user_ref.update({"role": "ADMIN"})

    allowed = client.get(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert allowed.status_code == 200
    assert isinstance(allowed.json(), list)

    invalid = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalid-emulator-token"},
    )
    assert invalid.status_code == 401


def test_campus_assignment_updates_profile_and_writes_audit(
    emulator_firestore,
):
    """Verify campus assignment updates profile and writes audit."""
    db = emulator_firestore["db"]
    uid = f"step7-user-{uuid4().hex}"
    emulator_firestore["user_ids"].add(uid)

    sync_user_profile(
        {
            "uid": uid,
            "email": f"{uid}@example.invalid",
            "name": "Campus Assignment Test",
            "email_verified": True,
        }
    )

    first = campus_service.create_campus(
        CampusCreate(
            name="Emulator Campus A",
            code=f"EMA{uuid4().hex[:8]}",
            address={
                "address_line1": "1 Emulator Way",
                "city": "Test City",
                "state": "Test State",
                "postal_code": "12345",
                "country": "Test Country",
            },
        ).model_dump()
    )
    second = campus_service.create_campus(
        CampusCreate(
            name="Emulator Campus B",
            code=f"EMB{uuid4().hex[:8]}",
            address={
                "address_line1": "2 Emulator Way",
                "city": "Test City",
                "state": "Test State",
                "postal_code": "12346",
                "country": "Test Country",
            },
        ).model_dump()
    )
    emulator_firestore["campus_ids"].update({first["id"], second["id"]})

    result = campus_service.assign_user_to_campus(
        campus_id=first["id"],
        uid=uid,
        actor_uid="step7-admin",
    )

    assert result["campus_id"] == first["id"]
    assert get_user_profile(uid)["campusId"] == first["id"]

    audits = list(
        db.collection(campus_service.AUDIT_COLLECTION)
        .where("targetUid", "==", uid)
        .stream()
    )
    assert len(audits) == 1
    assert audits[0].to_dict()["newCampusId"] == first["id"]

    reassignment = campus_service.assign_user_to_campus(
        campus_id=second["id"],
        uid=uid,
        actor_uid="step7-admin",
    )
    assert reassignment["campus_id"] == second["id"]
    assert get_user_profile(uid)["campusId"] == second["id"]


def test_queue_join_status_and_lifecycle_persist_in_emulator(
    emulator_firestore,
):
    """Verify queue join status and lifecycle persist in emulator."""
    db = emulator_firestore["db"]
    campus_id = f"step7-campus-{uuid4().hex}"
    student_uid = f"step7-user-{uuid4().hex}"
    emulator_firestore["campus_ids"].add(campus_id)
    emulator_firestore["user_ids"].add(student_uid)

    db.collection(campus_service.CAMPUSES_COLLECTION).document(campus_id).set(
        {
            "name": "Queue Emulator Campus",
            "code": f"Q{uuid4().hex[:8]}",
            "isActive": True,
        }
    )

    queue = queue_service.create_queue(
        campus_id,
        QueueCreate(
            name="Emulator Queue",
            estimated_service_minutes=5,
            max_capacity=10,
        ).model_dump(),
    )
    queue_id = queue["id"]
    emulator_firestore["queue_ids"].add(queue_id)

    entry = queue_entry_service.join_queue(
        queue_id=queue_id,
        student_uid=student_uid,
        student_campus_id=campus_id,
    )
    entry_id = entry["id"]
    emulator_firestore["entry_ids"].add(entry_id)

    assert entry["status"] == "WAITING"
    assert (
        db.collection(queue_entry_service.QUEUE_COUNTERS_COLLECTION)
        .document(queue_id)
        .get()
        .to_dict()["activeCount"]
        == 1
    )

    status = queue_prediction_service.get_queue_status(
        queue_id,
        campus_id,
    )
    assert status["waiting_count"] == 1
    assert status["prediction_source"].value in {"ml", "fallback"}

    serving = queue_entry_service.start_serving(
        entry_id,
        campus_id,
    )
    assert serving["status"] == "SERVING"

    completed = queue_entry_service.complete_queue_entry(
        entry_id,
        campus_id,
    )
    assert completed["status"] == "COMPLETED"
    assert (
        db.collection(queue_entry_service.QUEUE_COUNTERS_COLLECTION)
        .document(queue_id)
        .get()
        .to_dict()["activeCount"]
        == 0
    )


def test_lost_found_report_isolated_by_campus(emulator_firestore):
    """Verify lost found report isolated by campus."""
    db = emulator_firestore["db"]
    campus_id = f"step7-campus-{uuid4().hex}"
    other_campus_id = f"step7-campus-{uuid4().hex}"
    reporter_uid = f"step7-user-{uuid4().hex}"
    emulator_firestore["campus_ids"].update({campus_id, other_campus_id})
    emulator_firestore["user_ids"].add(reporter_uid)

    for campus in (campus_id, other_campus_id):
        db.collection(campus_service.CAMPUSES_COLLECTION).document(campus).set(
            {"name": "Lost Found Campus", "isActive": True}
        )

    report = lost_found_service.create_report(
        reporter_uid,
        campus_id,
        ReportCreate(
            report_type=ReportType.LOST,
            item_title="Emulator keys",
            description="Keys used only by emulator testing.",
            category=ReportCategory.KEYS,
            location="Test library",
            lost_found_date=date.today(),
            item_characteristics={"color": "blue"},
        ).model_dump(),
    )
    emulator_firestore["lost_report_ids"].add(report["id"])

    assert (
        lost_found_service.get_report(
            report["id"],
            campus_id,
        )["id"]
        == report["id"]
    )

    with pytest.raises(lost_found_service.ReportCampusMismatchError):
        lost_found_service.get_report(
            report["id"],
            other_campus_id,
        )


def test_event_listing_is_isolated_to_the_users_campus(emulator_firestore):
    """Verify event listing is isolated to the users campus."""
    db = emulator_firestore["db"]
    campus_id = f"step7-campus-{uuid4().hex}"
    other_campus_id = f"step7-campus-{uuid4().hex}"
    event_ids = [f"step7-event-{uuid4().hex}" for _ in range(2)]
    emulator_firestore["event_ids"].update(event_ids)

    db.collection(event_service.EVENTS_COLLECTION).document(event_ids[0]).set(
        _event_document(campus_id, "campus-admin")
    )
    db.collection(event_service.EVENTS_COLLECTION).document(event_ids[1]).set(
        _event_document(other_campus_id, "other-admin")
    )

    visible = event_service.list_events(
        _campus_user("step7-student", campus_id),
        limit=10,
    )

    assert [event["id"] for event in visible] == [event_ids[0]]
    listed_event = EventResponse.model_validate(visible[0])
    stored_event = (
        db.collection(event_service.EVENTS_COLLECTION)
        .document(event_ids[0])
        .get()
        .to_dict()
    )
    for timestamp in (
        listed_event.created_at,
        listed_event.updated_at,
        stored_event["createdAt"],
        stored_event["updatedAt"],
    ):
        assert isinstance(timestamp, datetime)
        assert timestamp.tzinfo is not None
        assert timestamp.utcoffset() == timedelta(0)
    assert listed_event.created_at == stored_event["createdAt"]
    assert listed_event.updated_at == stored_event["updatedAt"]

    with pytest.raises(event_service.EventCampusMismatchError):
        event_service.get_event(
            event_ids[1],
            _campus_user("step7-student", campus_id),
        )


def test_event_creation_and_update_persist_utc_timestamps(emulator_firestore):
    """Verify event creation and update persist utc timestamps."""
    db = emulator_firestore["db"]
    campus_id = f"step7-campus-{uuid4().hex}"
    uid = f"step7-user-{uuid4().hex}"
    starts_at = datetime.now(timezone.utc) + timedelta(hours=2)

    created = event_service.create_event(
        _campus_user(uid, campus_id, role="FACULTY"),
        {
            "title": "Timestamp integration event",
            "description": "Check event timestamp persistence.",
            "category": "OTHER",
            "location": "Campus test location",
            "starts_at": starts_at,
            "ends_at": starts_at + timedelta(hours=1),
            "registration_deadline": None,
            "capacity": 2,
            "target_roles": ["STUDENT"],
        },
    )
    event_id = created["id"]
    emulator_firestore["event_ids"].add(event_id)

    created_response = EventResponse.model_validate(created)
    created_document = (
        db.collection(event_service.EVENTS_COLLECTION)
        .document(event_id)
        .get()
        .to_dict()
    )
    for timestamp in (
        created_response.created_at,
        created_response.updated_at,
        created_document["createdAt"],
        created_document["updatedAt"],
    ):
        assert isinstance(timestamp, datetime)
        assert timestamp.tzinfo is not None
        assert timestamp.utcoffset() == timedelta(0)
    original_created_at = created_document["createdAt"]

    time.sleep(0.01)
    updated = event_service.update_event(
        event_id,
        _campus_user(uid, campus_id, role="FACULTY"),
        {"title": "Updated timestamp integration event"},
    )

    updated_response = EventResponse.model_validate(updated)
    updated_document = (
        db.collection(event_service.EVENTS_COLLECTION)
        .document(event_id)
        .get()
        .to_dict()
    )
    assert updated_response.created_at == original_created_at
    assert updated_document["createdAt"] == original_created_at
    assert updated_response.updated_at > created_response.updated_at
    assert updated_document["updatedAt"] > created_document["updatedAt"]
    for timestamp in (
        updated_response.created_at,
        updated_response.updated_at,
        updated_document["createdAt"],
        updated_document["updatedAt"],
    ):
        assert isinstance(timestamp, datetime)
        assert timestamp.tzinfo is not None
        assert timestamp.utcoffset() == timedelta(0)


def test_event_registration_transaction_enforces_capacity(
    emulator_firestore,
):
    """Verify event registration transaction enforces capacity."""
    db = emulator_firestore["db"]
    event_id = f"step7-event-{uuid4().hex}"
    campus_id = f"step7-campus-{uuid4().hex}"
    first_uid = f"step7-user-{uuid4().hex}"
    second_uid = f"step7-user-{uuid4().hex}"
    emulator_firestore["event_ids"].add(event_id)
    event_ref = db.collection(event_service.EVENTS_COLLECTION).document(event_id)
    event_ref.set(_event_document(campus_id, first_uid))

    registration = event_service.register_for_event(
        event_id,
        _campus_user(first_uid, campus_id),
    )

    assert registration["registered"] is True
    assert event_ref.get().to_dict()["registeredCount"] == 1
    assert event_ref.collection("registrations").document(first_uid).get().exists
    with pytest.raises(event_service.EventCapacityReachedError):
        event_service.register_for_event(
            event_id,
            _campus_user(second_uid, campus_id),
        )

    assert event_ref.get().to_dict()["registeredCount"] == 1
    assert not event_ref.collection("registrations").document(second_uid).get().exists


def test_notification_outbox_persists_and_schedules_retry(
    emulator_firestore,
):
    """Verify notification outbox persists and schedules retry."""
    notification_data = NotificationCreate(
        user_id=f"step7-user-{uuid4().hex}",
        type=NotificationType.SYSTEM,
        title="Emulator retry test",
        body="Exercise the retry transition against Firestore.",
        event_key=f"step7-event-key-{uuid4().hex}",
        data={},
    )
    notification = notification_service.create_notification(notification_data)
    notification_id = notification["id"]
    emulator_firestore["notification_ids"].add(notification_id)
    job_ref = (
        emulator_firestore["db"]
        .collection(notification_service.OUTBOX_COLLECTION)
        .document(notification_id)
    )

    assert job_ref.get().to_dict()["status"] == (notification_service.OUTBOX_PENDING)

    with (
        patch(
            "app.modules.notifications.service.get_notification_preferences",
            return_value={
                "push_enabled": True,
                "enabled_types": {"SYSTEM": True},
            },
        ),
        patch(
            "app.modules.notifications.service.send_push_notification",
            side_effect=notification_service.PushDeliveryError(
                retryable=True,
                code="EMULATOR_TEST_RETRY",
            ),
        ),
    ):
        result = notification_service.process_notification_outbox(batch_size=1)

    job = job_ref.get().to_dict()
    assert result["retried"] == 1
    assert job["status"] == notification_service.OUTBOX_PENDING
    assert job["attempts"] == 1
    assert job["lastErrorCode"] == "EMULATOR_TEST_RETRY"
    assert job["nextAttemptAt"] > datetime.now(timezone.utc)


def test_firestore_device_tokens_are_encrypted_and_legacy_tokens_remain_deliverable(
    emulator_firestore,
    monkeypatch,
    caplog,
):
    """Verify firestore device tokens are encrypted and legacy tokens remain deliverable."""
    user_id = f"step7-user-{uuid4().hex}"
    emulator_firestore["user_ids"].add(user_id)
    monkeypatch.setattr(
        notification_service.settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "local-emulator-encryption-key-with-at-least-32-bytes",
    )
    raw_token = f"emulator-device-token-{uuid4().hex}"
    device_data = DeviceRegisterRequest(
        token=raw_token,
        platform=DevicePlatform.WEB,
    )

    registered = notification_service.register_device(user_id, device_data)
    device_id = registered["device_id"]
    emulator_firestore["device_ids"].add(device_id)
    stored = (
        emulator_firestore["db"]
        .collection(notification_service.DEVICES_COLLECTION)
        .document(device_id)
        .get()
        .to_dict()
    )
    assert "token" not in stored
    assert raw_token not in str(stored)
    assert decrypt_device_token(stored["encryptedToken"]) == raw_token
    assert raw_token not in str(registered)
    assert raw_token not in str(notification_service.list_user_devices(user_id))

    legacy_token = f"legacy-device-token-{uuid4().hex}"
    legacy_device_id = notification_service._device_document_id(legacy_token)
    emulator_firestore["device_ids"].add(legacy_device_id)
    (
        emulator_firestore["db"]
        .collection(notification_service.DEVICES_COLLECTION)
        .document(legacy_device_id)
        .set(
            {
                "userId": user_id,
                "token": legacy_token,
                "platform": "ANDROID",
                "isActive": True,
            }
        )
    )

    captured_tokens = []
    monkeypatch.setattr(
        notification_service,
        "get_firebase_app",
        object,
    )
    monkeypatch.setattr(
        notification_service.messaging,
        "send",
        lambda message, app: captured_tokens.append(message.token) or "mock-id",
    )
    result = notification_service.send_push_notification(
        user_id,
        "Test notification",
        "Mocked delivery only.",
    )
    assert result["sent"] == 2
    assert set(captured_tokens) == {raw_token, legacy_token}

    notification_service.register_device(
        user_id,
        DeviceRegisterRequest(
            token=legacy_token,
            platform=DevicePlatform.ANDROID,
        ),
    )
    upgraded_legacy = (
        emulator_firestore["db"]
        .collection(notification_service.DEVICES_COLLECTION)
        .document(legacy_device_id)
        .get()
        .to_dict()
    )
    assert "token" not in upgraded_legacy
    assert decrypt_device_token(upgraded_legacy["encryptedToken"]) == legacy_token
    assert raw_token not in caplog.text
    assert legacy_token not in caplog.text
