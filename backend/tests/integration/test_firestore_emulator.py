import os
from datetime import datetime, timedelta, timezone
import time
from urllib.parse import urlsplit
from uuid import uuid4
from unittest.mock import patch

import firebase_admin
import pytest
from google.auth.credentials import AnonymousCredentials

from app.core.config import Settings
from app.core import firebase as firebase_core
from app.database import firestore as firestore_database
from app.modules.auth.service import get_user_profile, sync_user_profile
from app.modules.events import service as event_service
from app.modules.events.schemas import EventResponse
from app.modules.notifications import service as notification_service
from app.modules.notifications.schemas import NotificationCreate, NotificationType


TEST_PROJECT_ID = "demo-campusloop-emulator"
RUN_EMULATOR_TESTS = (
    os.environ.get("RUN_FIRESTORE_EMULATOR_TESTS") == "1"
)

pytestmark = pytest.mark.skipif(
    not RUN_EMULATOR_TESTS,
    reason="Set RUN_FIRESTORE_EMULATOR_TESTS=1 to run Firestore emulator tests.",
)


@pytest.fixture
def emulator_firestore(monkeypatch):
    host = os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()
    if not host:
        pytest.fail(
            "FIRESTORE_EMULATOR_HOST is required when emulator tests are enabled."
        )

    parsed_host = urlsplit(f"//{host}")
    if parsed_host.hostname not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail(
            "Firestore emulator tests require a loopback emulator host."
        )

    configured_project = os.environ.get("FIREBASE_PROJECT_ID")
    if configured_project and configured_project != TEST_PROJECT_ID:
        pytest.fail(
            "FIREBASE_PROJECT_ID must be the dedicated emulator test project."
        )

    try:
        existing_app = firebase_admin.get_app()
    except ValueError:
        existing_app = None
    if (
        existing_app is not None
        and existing_app.project_id != TEST_PROJECT_ID
    ):
        pytest.fail(
            "Refusing to use a Firebase app outside the dedicated emulator test project."
        )

    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", host)
    monkeypatch.setenv("GCLOUD_PROJECT", TEST_PROJECT_ID)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    emulator_settings = Settings(
        APP_ENV="testing",
        FIREBASE_PROJECT_ID=TEST_PROJECT_ID,
        GOOGLE_APPLICATION_CREDENTIALS=None,
        FIRESTORE_EMULATOR_HOST=host,
        USE_FIREBASE_EMULATORS=True,
        _env_file=None,
    )
    monkeypatch.setattr(firebase_core, "settings", emulator_settings)

    firebase_core.get_firebase_app.cache_clear()
    firestore_database.get_firestore_client.cache_clear()
    firebase_app = firebase_core.get_firebase_app()
    firebase_credential = firebase_app.credential
    if (
        firebase_credential is None
        or not isinstance(
            firebase_credential.get_credential(),
            AnonymousCredentials,
        )
    ):
        pytest.fail(
            "Firestore emulator tests require anonymous Firebase credentials."
        )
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
    }
    try:
        yield data
    finally:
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

        for notification_id in data["notification_ids"]:
            db.collection(
                notification_service.NOTIFICATIONS_COLLECTION
            ).document(notification_id).delete()
            db.collection(
                notification_service.OUTBOX_COLLECTION
            ).document(notification_id).delete()

        firestore_database.get_firestore_client.cache_clear()
        firebase_core.get_firebase_app.cache_clear()
        if existing_app is None:
            firebase_admin.delete_app(firebase_app)


def _campus_user(uid: str, campus_id: str, role: str = "STUDENT"):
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


def test_event_listing_is_isolated_to_the_users_campus(emulator_firestore):
    db = emulator_firestore["db"]
    campus_id = f"step7-campus-{uuid4().hex}"
    other_campus_id = f"step7-campus-{uuid4().hex}"
    event_ids = [f"step7-event-{uuid4().hex}" for _ in range(2)]
    emulator_firestore["event_ids"].update(event_ids)

    db.collection(event_service.EVENTS_COLLECTION).document(
        event_ids[0]
    ).set(_event_document(campus_id, "campus-admin"))
    db.collection(event_service.EVENTS_COLLECTION).document(
        event_ids[1]
    ).set(_event_document(other_campus_id, "other-admin"))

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
    db = emulator_firestore["db"]
    event_id = f"step7-event-{uuid4().hex}"
    campus_id = f"step7-campus-{uuid4().hex}"
    first_uid = f"step7-user-{uuid4().hex}"
    second_uid = f"step7-user-{uuid4().hex}"
    emulator_firestore["event_ids"].add(event_id)
    event_ref = db.collection(event_service.EVENTS_COLLECTION).document(
        event_id
    )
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
    notification_data = NotificationCreate(
        user_id=f"step7-user-{uuid4().hex}",
        type=NotificationType.SYSTEM,
        title="Emulator retry test",
        body="Exercise the retry transition against Firestore.",
        event_key=f"step7-event-key-{uuid4().hex}",
        data={},
    )
    notification = notification_service.create_notification(
        notification_data
    )
    notification_id = notification["id"]
    emulator_firestore["notification_ids"].add(notification_id)
    job_ref = (
        emulator_firestore["db"]
        .collection(notification_service.OUTBOX_COLLECTION)
        .document(notification_id)
    )

    assert job_ref.get().to_dict()["status"] == (
        notification_service.OUTBOX_PENDING
    )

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
        result = notification_service.process_notification_outbox(
            batch_size=1
        )

    job = job_ref.get().to_dict()
    assert result["retried"] == 1
    assert job["status"] == notification_service.OUTBOX_PENDING
    assert job["attempts"] == 1
    assert job["lastErrorCode"] == "EMULATOR_TEST_RETRY"
    assert job["nextAttemptAt"] > datetime.now(timezone.utc)
