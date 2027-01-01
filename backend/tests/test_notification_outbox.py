"""Provide test notification outbox functionality and tests."""

from datetime import datetime, timedelta, timezone
from threading import Barrier, Lock, Thread
from typing import Any, cast
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.core import security
from app.core.config import Settings, settings
from app.main import app
from app.modules.events.service import _send_event_notification
from app.modules.notifications import service
from app.modules.notifications.schemas import (
    NotificationCreate,
    NotificationType,
)
from api_test_support import authenticated_test_client


NOW = datetime.now(timezone.utc)
HEADERS = {"Authorization": "Bearer test-token"}


@pytest.fixture(autouse=True)
def enable_fcm(monkeypatch):
    """Perform the enable fcm operation."""
    monkeypatch.setattr(settings, "FCM_ENABLED", True)


class Snapshot:
    """Represent Snapshot data and behavior."""

    def __init__(self, document_id, reference, data):
        self.id = document_id
        self.reference = reference
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        """Perform the to dict operation."""
        return self._data


class DocumentReference:
    """Represent DocumentReference data and behavior."""

    def __init__(self, document_id, data=None):
        self.id = document_id
        self.data = data

    def get(self, transaction=None):
        """Return the requested value."""
        if transaction is not None:
            return transaction.get(self)
        return Snapshot(self.id, self, self.data)

    def update(self, values):
        """Update the requested value."""
        self.data.update(values)

    def set(self, values, merge=False):
        """Perform the set operation."""
        if merge and self.data:
            self.data.update(values)
        else:
            self.data = dict(values)


class Query:
    """Represent Query data and behavior."""

    def __init__(self, collection, filters=(), limit=None):
        self.collection = collection
        self.filters = list(filters)
        self.result_limit = limit

    def where(self, field, operator, value):
        """Perform the where operation."""
        return Query(
            self.collection,
            self.filters + [(field, operator, value)],
            self.result_limit,
        )

    def order_by(self, _field, _direction=None):
        """Perform the order by operation."""
        return self

    def limit(self, value):
        """Perform the limit operation."""
        return Query(self.collection, self.filters, value)

    def stream(self):
        """Perform the stream operation."""
        results = []
        for document_id, reference in self.collection.documents.items():
            data = reference.data or {}
            matched = True
            for field, operator, expected in self.filters:
                actual = data.get(field)
                if operator == "==" and actual != expected:
                    matched = False
                elif operator == "<=" and (actual is None or actual > expected):
                    matched = False
            if matched:
                results.append(Snapshot(document_id, reference, reference.data))
        return results[: self.result_limit]


class Collection:
    """Represent Collection data and behavior."""

    def __init__(self):
        self.documents = {}

    def document(self, document_id):
        """Perform the document operation."""
        return self.documents.setdefault(
            document_id,
            DocumentReference(document_id),
        )

    def where(self, field, operator, value):
        """Perform the where operation."""
        return Query(self).where(field, operator, value)


class Transaction:
    """Represent Transaction data and behavior."""

    def get(self, reference):
        """Read a document through the transaction."""
        return Snapshot(reference.id, reference, reference.data)

    def update(self, reference, values):
        """Update the requested value."""
        reference.update(values)

    def set(self, reference, values):
        """Perform the set operation."""
        reference.set(values)


class Database:
    """Represent Database data and behavior."""

    def __init__(self):
        self.collections = {}

    def collection(self, name):
        """Perform the collection operation."""
        return self.collections.setdefault(name, Collection())

    def transaction(self):
        """Perform the transaction operation."""
        return Transaction()


@pytest.fixture(name="worker_db")
def _worker_db_fixture():
    """Perform the worker db operation."""
    return Database()


@pytest.fixture
def direct_transaction_callbacks():
    """Perform the direct transaction callbacks operation."""
    with patch(
        "app.modules.notifications.service.firestore.transactional",
        new=lambda function: function,
    ):
        yield


def make_notification_input():
    """Perform the make notification input operation."""
    return NotificationCreate(
        user_id="student-1",
        type=NotificationType.SYSTEM,
        title="Event update",
        body="An event was updated.",
        event_key="event-1:updated",
        data={"event_id": "event-1"},
    )


def test_outbox_limits_are_validated():
    """Verify outbox limits are validated."""
    test_settings = Settings(_env_file=None)
    assert test_settings.NOTIFICATION_OUTBOX_MAX_ATTEMPTS == 5
    assert test_settings.NOTIFICATION_OUTBOX_BATCH_SIZE == 50
    assert test_settings.NOTIFICATION_OUTBOX_POLL_INTERVAL_SECONDS == 5

    with pytest.raises(ValidationError):
        Settings(
            NOTIFICATION_OUTBOX_MAX_ATTEMPTS=0,
            _env_file=None,
        )
    with pytest.raises(ValidationError, match="MAX_BACKOFF_SECONDS"):
        Settings(
            NOTIFICATION_OUTBOX_BASE_BACKOFF_SECONDS=20,
            NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS=10,
            _env_file=None,
        )
    with pytest.raises(ValidationError):
        Settings(
            NOTIFICATION_OUTBOX_POLL_INTERVAL_SECONDS=0,
            _env_file=None,
        )


def make_pending_job(db, *, attempts=0, status="PENDING", claimed_at=None):
    """Perform the make pending job operation."""
    notification_id = service._notification_document_id(
        "student-1",
        "event-1:updated",
    )
    db.collection(service.NOTIFICATIONS_COLLECTION).document(notification_id).data = {
        "userId": "student-1",
        "type": "SYSTEM",
        "title": "Event update",
        "body": "An event was updated.",
        "data": {"event_id": "event-1"},
    }
    job = db.collection(service.OUTBOX_COLLECTION).document(notification_id)
    job.data = {
        "notificationId": notification_id,
        "userId": "student-1",
        "status": status,
        "attempts": attempts,
        "nextAttemptAt": NOW - timedelta(seconds=10),
        "claimedAt": claimed_at,
    }
    return job


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_notification_and_outbox_are_created_atomically_and_minimally(worker_db):
    """Verify notification and outbox are created atomically and minimally."""
    notification_id = service._notification_document_id(
        "student-1",
        "event-1:updated",
    )
    outbox_ref = worker_db.collection(service.OUTBOX_COLLECTION).document(
        notification_id
    )

    with patch(
        "app.modules.notifications.service.get_firestore_client",
        return_value=worker_db,
    ):
        result, created = service.create_notification_with_status(
            make_notification_input()
        )

    assert created is True
    assert result["id"] == notification_id
    assert outbox_ref.data["status"] == service.OUTBOX_PENDING
    assert outbox_ref.data["attempts"] == 0
    assert outbox_ref.data["userId"] == "student-1"
    assert not {
        "title",
        "body",
        "data",
        "token",
    }.intersection(outbox_ref.data)


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_event_notification_trigger_persists_outbox_job(worker_db):
    """Verify event notification trigger persists outbox job."""

    with patch(
        "app.modules.notifications.service.get_firestore_client",
        return_value=worker_db,
    ):
        _send_event_notification(
            user_id="event-owner",
            event_id="event-1",
            event_key="event-registration:event-1:student-1",
            title="New event registration",
            body="A user registered for a campus event.",
            action="EVENT_REGISTERED",
        )

    notification_id = service._notification_document_id(
        "event-owner",
        "event-registration:event-1:student-1",
    )
    outbox_job = worker_db.collection(service.OUTBOX_COLLECTION).document(
        notification_id
    )
    assert outbox_job.data["notificationId"] == notification_id
    assert outbox_job.data["status"] == service.OUTBOX_PENDING


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_duplicate_idempotency_key_does_not_create_another_job(worker_db):
    """Verify duplicate idempotency key does not create another job."""
    notification_id = service._notification_document_id(
        "student-1",
        "event-1:updated",
    )
    notification_ref = worker_db.collection(service.NOTIFICATIONS_COLLECTION).document(
        notification_id
    )
    outbox_ref = worker_db.collection(service.OUTBOX_COLLECTION).document(
        notification_id
    )
    notification_ref.data = {
        "userId": "student-1",
        "type": "SYSTEM",
        "title": "Event update",
        "body": "An event was updated.",
        "data": {},
        "isRead": False,
        "createdAt": NOW,
    }
    outbox_ref.data = {"status": service.OUTBOX_PENDING}

    with patch(
        "app.modules.notifications.service.get_firestore_client",
        return_value=worker_db,
    ):
        _, created = service.create_notification_with_status(make_notification_input())

    assert created is False
    assert outbox_ref.data == {"status": service.OUTBOX_PENDING}


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_worker_marks_successful_delivery_sent(worker_db):
    """Verify worker marks successful delivery sent."""
    job = make_pending_job(worker_db)
    with (
        patch(
            "app.modules.notifications.service.get_firestore_client",
            return_value=worker_db,
        ),
        patch(
            "app.modules.notifications.service.get_notification_preferences",
            return_value={
                "push_enabled": True,
                "enabled_types": {"SYSTEM": True},
            },
        ),
        patch("app.modules.notifications.service.send_push_notification") as send,
    ):
        result = service.process_notification_outbox(batch_size=1)

    assert result["sent"] == 1
    assert job.data["status"] == service.OUTBOX_SENT
    assert job.data["attempts"] == 1
    send.assert_called_once()
    assert send.call_args.kwargs["notification_id"] == job.id


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_temporary_failure_schedules_exponential_retry(worker_db):
    """Verify temporary failure schedules exponential retry."""
    job = make_pending_job(worker_db)
    with (
        patch(
            "app.modules.notifications.service.get_firestore_client",
            return_value=worker_db,
        ),
        patch(
            "app.modules.notifications.service.get_notification_preferences",
            return_value={
                "push_enabled": True,
                "enabled_types": {"SYSTEM": True},
            },
        ),
        patch(
            "app.modules.notifications.service.send_push_notification",
            side_effect=service.PushDeliveryError(
                retryable=True,
                code="PUSH_TEMPORARY_FAILURE",
            ),
        ),
    ):
        result = service.process_notification_outbox(batch_size=1)

    assert result["retried"] == 1
    assert job.data["status"] == service.OUTBOX_PENDING
    assert job.data["lastErrorCode"] == "PUSH_TEMPORARY_FAILURE"
    assert job.data["nextAttemptAt"] > NOW


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_permanent_failure_is_terminal(worker_db):
    """Verify permanent failure is terminal."""
    job = make_pending_job(worker_db)
    with (
        patch(
            "app.modules.notifications.service.get_firestore_client",
            return_value=worker_db,
        ),
        patch(
            "app.modules.notifications.service.get_notification_preferences",
            return_value={
                "push_enabled": True,
                "enabled_types": {"SYSTEM": True},
            },
        ),
        patch(
            "app.modules.notifications.service.send_push_notification",
            side_effect=service.PushDeliveryError(
                retryable=False,
                code="PUSH_PERMANENT_FAILURE",
            ),
        ),
    ):
        result = service.process_notification_outbox(batch_size=1)

    assert result["failed"] == 1
    assert job.data["status"] == service.OUTBOX_FAILED


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_worker_preserves_disabled_push_preferences(worker_db):
    """Verify worker preserves disabled push preferences."""
    job = make_pending_job(worker_db)
    with (
        patch(
            "app.modules.notifications.service.get_firestore_client",
            return_value=worker_db,
        ),
        patch(
            "app.modules.notifications.service.get_notification_preferences",
            return_value={
                "push_enabled": False,
                "enabled_types": {"SYSTEM": True},
            },
        ),
        patch("app.modules.notifications.service.send_push_notification") as send,
    ):
        result = service.process_notification_outbox(batch_size=1)

    assert result["suppressed"] == 1
    assert job.data["status"] == service.OUTBOX_SUPPRESSED
    send.assert_not_called()


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_max_attempts_prevents_another_delivery(worker_db):
    """Verify max attempts prevents another delivery."""
    job = make_pending_job(
        worker_db,
        attempts=service.settings.NOTIFICATION_OUTBOX_MAX_ATTEMPTS - 1,
    )
    with (
        patch(
            "app.modules.notifications.service.get_firestore_client",
            return_value=worker_db,
        ),
        patch(
            "app.modules.notifications.service.get_notification_preferences",
            return_value={
                "push_enabled": True,
                "enabled_types": {"SYSTEM": True},
            },
        ),
        patch(
            "app.modules.notifications.service.send_push_notification",
            side_effect=service.PushDeliveryError(
                retryable=True,
                code="PUSH_TEMPORARY_FAILURE",
            ),
        ) as send,
    ):
        result = service.process_notification_outbox(batch_size=1)

    assert result["failed"] == 1
    assert job.data["status"] == service.OUTBOX_FAILED
    assert job.data["lastErrorCode"] == "MAX_ATTEMPTS_EXCEEDED"
    send.assert_called_once()


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_second_worker_cannot_claim_current_processing_job(worker_db):
    """Verify second worker cannot claim current processing job."""
    job = make_pending_job(worker_db)
    stale_before = NOW - timedelta(
        seconds=service.settings.NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS
    )
    with patch(
        "app.modules.notifications.service.get_firestore_client",
        return_value=worker_db,
    ):
        first, exhausted = service._claim_outbox_job(
            job,
            now=NOW,
            stale_before=stale_before,
        )
        second, second_exhausted = service._claim_outbox_job(
            job,
            now=NOW,
            stale_before=stale_before,
        )

    assert first is not None
    assert first["attempts"] == 1
    assert exhausted is False
    assert second is None
    assert second_exhausted is False
    assert job.data["attempts"] == 1


def test_concurrent_workers_atomically_claim_job_once(worker_db):
    """Verify concurrent workers atomically claim job once."""
    job = make_pending_job(worker_db)
    transaction_lock = Lock()
    start_barrier = Barrier(2)

    def serialize_transaction(function):
        """Perform the serialize transaction operation."""

        def serialized(transaction):
            """Perform the serialized operation."""
            with transaction_lock:
                return function(transaction)

        return serialized

    claims = []

    def claim():
        """Perform the claim operation."""
        start_barrier.wait()
        claims.append(
            service._claim_outbox_job(
                job,
                now=NOW,
                stale_before=NOW - timedelta(seconds=300),
            )
        )

    with (
        patch(
            "app.modules.notifications.service.firestore.transactional",
            new=serialize_transaction,
        ),
        patch(
            "app.modules.notifications.service.get_firestore_client",
            return_value=worker_db,
        ),
    ):
        workers = [Thread(target=claim), Thread(target=claim)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=5)

    assert all(not worker.is_alive() for worker in workers)
    assert sum(claim is not None for claim, _ in claims) == 1
    assert job.data["attempts"] == 1


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_stale_processing_job_is_recovered(worker_db):
    """Verify stale processing job is recovered."""
    job = make_pending_job(
        worker_db,
        attempts=1,
        status="PROCESSING",
        claimed_at=NOW - timedelta(hours=1),
    )
    with (
        patch(
            "app.modules.notifications.service.get_firestore_client",
            return_value=worker_db,
        ),
        patch(
            "app.modules.notifications.service.get_notification_preferences",
            return_value={
                "push_enabled": True,
                "enabled_types": {"SYSTEM": True},
            },
        ),
        patch("app.modules.notifications.service.send_push_notification"),
    ):
        result = service.process_notification_outbox(batch_size=1)

    assert result["sent"] == 1
    assert job.data["status"] == service.OUTBOX_SENT
    assert job.data["attempts"] == 2


@pytest.mark.usefixtures("direct_transaction_callbacks")
def test_stale_worker_cannot_finish_job_after_reclaim(worker_db):
    """Verify stale worker cannot finish job after reclaim."""
    job = make_pending_job(worker_db)
    with patch(
        "app.modules.notifications.service.get_firestore_client",
        return_value=worker_db,
    ):
        first_claim, _ = service._claim_outbox_job(
            job,
            now=NOW,
            stale_before=NOW - timedelta(seconds=300),
        )
        second_claim, exhausted = service._claim_outbox_job(
            job,
            now=NOW + timedelta(hours=1),
            stale_before=NOW + timedelta(minutes=55),
        )
        if not isinstance(first_claim, dict):
            raise AssertionError("First claim must be available.")
        if not isinstance(second_claim, dict):
            raise AssertionError("Second claim must be available.")
        first_claim_data = cast(dict[str, Any], first_claim)
        second_claim_data = cast(dict[str, Any], second_claim)
        old_worker_finished = service._finish_outbox_job(
            job,
            service.OUTBOX_SENT,
            claim_token=first_claim_data["claimToken"],
            sentAt=NOW,
        )

    assert exhausted is False
    assert second_claim_data["claimToken"] != first_claim_data["claimToken"]
    assert old_worker_finished is False
    assert job.data["status"] == service.OUTBOX_PROCESSING
    assert job.data["claimToken"] == second_claim_data["claimToken"]


@pytest.fixture(name="authenticated_client")
def _authenticated_client_fixture():
    """Perform the authenticated client operation."""
    with authenticated_test_client(
        security,
        app,
        "admin-1",
        "admin@example.com",
    ) as client:
        yield client


def test_outbox_worker_requires_admin(authenticated_client):
    """Verify outbox worker requires admin."""
    with (
        patch(
            "app.core.security.get_user_profile",
            return_value={
                "uid": "student-1",
                "role": "STUDENT",
                "status": "ACTIVE",
                "campusId": "campus-1",
            },
        ),
        patch("app.api.v1.notifications.process_notification_outbox") as process,
    ):
        response = authenticated_client.post(
            "/api/v1/notifications/admin/outbox/process",
            headers=HEADERS,
        )

    assert response.status_code == 403
    process.assert_not_called()


def test_worker_storage_failure_returns_safe_service_error(authenticated_client):
    """Verify worker storage failure returns safe service error."""
    with (
        patch(
            "app.core.security.get_user_profile",
            return_value={
                "uid": "admin-1",
                "role": "ADMIN",
                "status": "ACTIVE",
                "campusId": "campus-1",
            },
        ),
        patch(
            "app.api.v1.notifications.process_notification_outbox",
            side_effect=RuntimeError("private storage details"),
        ),
    ):
        response = authenticated_client.post(
            "/api/v1/notifications/admin/outbox/process",
            headers=HEADERS,
        )

    assert response.status_code == 503
    assert "private storage details" not in response.text
