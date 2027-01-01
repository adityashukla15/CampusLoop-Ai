"""Provide test events reconciliation functionality and tests."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.main import app
from app.modules.events import service


NOW = datetime.now(timezone.utc)
HEADERS = {"Authorization": "Bearer test-token"}


def campus_user(role="ADMIN", campus_id="campus-1", status="ACTIVE"):
    """Perform the campus user operation."""
    uid = "admin-1" if role == "ADMIN" else "student-1"
    return {
        "firebase_user": {"uid": uid},
        "profile": {
            "uid": uid,
            "role": role,
            "campusId": campus_id,
            "status": status,
        },
    }


def snapshot(data=None, exists=True, document_id="event-1"):
    """Perform the snapshot operation."""
    item = MagicMock()
    item.exists = exists
    item.id = document_id
    item.to_dict.return_value = data
    return item


def reconciliation_firestore(
    *,
    event_data=None,
    registrations=None,
    event_exists=True,
):
    """Perform the reconciliation firestore operation."""
    db = MagicMock()
    event_ref = MagicMock()
    registrations_ref = MagicMock()
    audit_ref = MagicMock()

    event_ref.collection.return_value = registrations_ref
    event_ref.get.return_value = snapshot(
        event_data,
        exists=event_exists,
    )
    registrations_ref.stream.return_value = registrations or []

    db.collection.side_effect = lambda name: (
        db.events_collection if name == "events" else db.audit_collection
    )
    db.events_collection = MagicMock()
    db.events_collection.document.return_value = event_ref
    db.audit_collection = MagicMock()
    db.audit_collection.document.return_value = audit_ref

    return db, event_ref, registrations_ref, audit_ref


def test_reconciliation_repairs_wrong_count():
    """Verify reconciliation repairs wrong count."""
    event_data = {
        "campusId": "campus-1",
        "registeredCount": 1,
    }
    registrations = [
        snapshot({"campusId": "campus-1"}),
        snapshot({"campusId": "campus-1"}),
    ]
    db, event_ref, registrations_ref, audit_ref = reconciliation_firestore(
        event_data=event_data,
        registrations=registrations,
    )

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.reconcile_event_registration_count(
            "event-1",
            campus_user(),
        )

    tx = db.transaction.return_value
    tx.update.assert_called_once_with(
        event_ref,
        {
            "registeredCount": 2,
            "updatedAt": service.firestore.SERVER_TIMESTAMP,
        },
    )
    tx.set.assert_called_once()
    assert tx.set.call_args.args[0] is audit_ref
    assert tx.set.call_args.args[1]["action"] == ("EVENT_REGISTRATION_COUNT_RECONCILED")
    assert result == {
        "event_id": "event-1",
        "campus_id": "campus-1",
        "stored_count": 1,
        "actual_count": 2,
        "changed": True,
    }
    registrations_ref.stream.assert_called_once()


def test_reconciliation_handles_zero_registrations():
    """Verify reconciliation handles zero registrations."""
    db, event_ref, _, _ = reconciliation_firestore(
        event_data={
            "campusId": "campus-1",
            "registeredCount": 4,
        },
        registrations=[],
    )

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.reconcile_event_registration_count(
            "event-1",
            campus_user(),
        )

    assert result["actual_count"] == 0
    assert result["changed"] is True
    db.transaction.return_value.update.assert_called_once_with(
        event_ref,
        {
            "registeredCount": 0,
            "updatedAt": service.firestore.SERVER_TIMESTAMP,
        },
    )


def test_reconciliation_excludes_cancelled_registration_documents():
    """Verify reconciliation excludes cancelled registration documents."""
    db, _, _, _ = reconciliation_firestore(
        event_data={
            "campusId": "campus-1",
            "registeredCount": 2,
        },
        registrations=[
            snapshot({"status": "ACTIVE"}),
            snapshot({"status": "CANCELLED"}),
        ],
    )

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.reconcile_event_registration_count(
            "event-1",
            campus_user(),
        )

    assert result["actual_count"] == 1


def test_reconciliation_is_idempotent():
    """Verify reconciliation is idempotent."""
    event_data = {
        "campusId": "campus-1",
        "registeredCount": 2,
    }
    db, event_ref, registrations_ref, _ = reconciliation_firestore(
        event_data=event_data,
        registrations=[
            snapshot({"campusId": "campus-1"}),
            snapshot({"campusId": "campus-1"}),
        ],
    )

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        first = service.reconcile_event_registration_count(
            "event-1",
            campus_user(),
        )
        second = service.reconcile_event_registration_count(
            "event-1",
            campus_user(),
        )

    assert first["actual_count"] == 2
    assert second["actual_count"] == 2
    assert db.transaction.return_value.update.call_count == 0


def test_reconciliation_rejects_non_admin():
    """Verify reconciliation rejects non admin."""
    with (
        patch("app.modules.events.service.get_firestore_client") as get_db,
        pytest.raises(
            service.EventPermissionError,
            match="administrators",
        ),
    ):
        service.reconcile_event_registration_count(
            "event-1",
            campus_user(role="STAFF"),
        )
    get_db.assert_not_called()


def test_reconciliation_missing_event():
    """Verify reconciliation missing event."""
    db, _, _, _ = reconciliation_firestore(
        event_data=None,
        event_exists=False,
    )

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventNotFoundError),
    ):
        service.reconcile_event_registration_count(
            "event-missing",
            campus_user(),
        )


def test_reconciliation_rejects_another_campus():
    """Verify reconciliation rejects another campus."""
    db, _, _, _ = reconciliation_firestore(
        event_data={
            "campusId": "campus-2",
            "registeredCount": 1,
        },
        registrations=[snapshot({"campusId": "campus-2"})],
    )

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventCampusMismatchError),
    ):
        service.reconcile_event_registration_count(
            "event-1",
            campus_user(campus_id="campus-1"),
        )

    db.transaction.return_value.update.assert_not_called()


@pytest.fixture
def authenticated_client():
    """Perform the authenticated client operation."""
    claims = {
        "uid": "event-user",
        "email": "event-user@example.com",
        "email_verified": True,
    }
    with (
        patch.object(
            security,
            "get_firebase_app",
            return_value=object(),
        ),
        patch.object(
            security.auth,
            "verify_id_token",
            return_value=claims,
        ),
    ):
        yield TestClient(app)


def test_reconciliation_api_rejects_unauthorized_role(authenticated_client):
    """Verify reconciliation api rejects unauthorized role."""
    with (
        patch(
            "app.core.security.get_user_profile",
            return_value={
                "uid": "event-user",
                "role": "STUDENT",
                "status": "ACTIVE",
                "campusId": "campus-1",
            },
        ),
        patch("app.api.v1.events.reconcile_event_registration_count") as reconcile,
    ):
        response = authenticated_client.post(
            "/api/v1/events/event-1/reconcile-registration-count",
            headers=HEADERS,
        )

    assert response.status_code == 403
    reconcile.assert_not_called()


def test_reconciliation_api_accepts_admin(authenticated_client):
    """Verify reconciliation api accepts admin."""
    with (
        patch(
            "app.core.security.get_user_profile",
            return_value={
                "uid": "event-user",
                "role": "ADMIN",
                "status": "ACTIVE",
                "campusId": "campus-1",
            },
        ),
        patch(
            "app.api.v1.events.reconcile_event_registration_count",
            return_value={
                "event_id": "event-1",
                "campus_id": "campus-1",
                "stored_count": 1,
                "actual_count": 2,
                "changed": True,
            },
        ) as reconcile,
    ):
        response = authenticated_client.post(
            "/api/v1/events/event-1/reconcile-registration-count",
            headers=HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["actual_count"] == 2
    reconcile.assert_called_once()
