"""Provide test queue counter reconciliation functionality and tests."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.main import app
from app.modules.queues import reconciliation_service as service
from app.modules.queues.reconciliation_service import (
    QueueCounterReconciliationConflictError,
    QueueCounterReconciliationPermissionError,
    reconcile_queue_counters,
)


class Snapshot:
    """Represent Snapshot data and behavior."""

    def __init__(self, data=None, exists=True, update_time="version-1"):
        self.exists = exists
        self._data = data or {}
        self.update_time = update_time

    def to_dict(self):
        """Perform the to dict operation."""
        return dict(self._data)


def admin_user(role="ADMIN", status="ACTIVE"):
    """Perform the admin user operation."""
    return {
        "firebase_user": {"uid": "admin-1"},
        "profile": {"uid": "admin-1", "role": role, "status": status},
    }


def reconciliation_db(
    *,
    counter_data=None,
    entries=None,
    counter_exists=True,
    transaction_counter_snapshot=None,
):
    """Perform the reconciliation db operation."""
    db = MagicMock()
    collections = {
        "queues": MagicMock(),
        "queue_counters": MagicMock(),
        "queue_entries": MagicMock(),
        "queue_audit_logs": MagicMock(),
    }
    db.collection.side_effect = lambda name: collections[name]
    queue_ref = collections["queues"].document.return_value
    queue_ref.get.return_value = Snapshot({"name": "Library"})
    counter_ref = collections["queue_counters"].document.return_value
    initial_counter = Snapshot(
        counter_data or {},
        exists=counter_exists,
        update_time="version-1",
    )
    counter_ref.get.side_effect = [
        initial_counter,
        transaction_counter_snapshot or initial_counter,
    ]
    entry_query = collections["queue_entries"].where.return_value
    entry_query.order_by.return_value = entry_query
    entry_query.limit.return_value = entry_query
    entry_query.stream.return_value = entries or []
    return db, collections, counter_ref, entry_query


def entry(status, token):
    """Perform the entry operation."""
    snapshot = MagicMock()
    snapshot.to_dict.return_value = {
        "status": status,
        "tokenNumber": token,
    }
    return snapshot


def test_queue_counter_reconciliation_dry_run_does_not_write():
    """Verify queue counter reconciliation dry run does not write."""
    db, collections, _, query = reconciliation_db(
        counter_data={"activeCount": 1, "lastTokenNumber": 3},
        entries=[entry("WAITING", 3), entry("SERVING", 4)],
    )

    with patch.object(service, "get_firestore_client", return_value=db):
        result = reconcile_queue_counters("queue-1", admin_user())

    assert result["stored_active_count"] == 1
    assert result["actual_active_count"] == 2
    assert result["stored_last_token_number"] == 3
    assert result["highest_token_number"] == 4
    assert result["complete"] is True
    assert result["needs_repair"] is True
    assert result["repaired"] is False
    query.limit.assert_called_once_with(service.MAX_QUEUE_RECONCILIATION_ENTRIES + 1)
    db.transaction.assert_not_called()
    collections["queue_audit_logs"].document.return_value.set.assert_not_called()


def test_explicit_repair_updates_counters_and_writes_audit():
    """Verify explicit repair updates counters and writes audit."""
    db, collections, counter_ref, _ = reconciliation_db(
        counter_data={"activeCount": 1, "lastTokenNumber": 3},
        entries=[entry("WAITING", 3), entry("SERVING", 4)],
    )

    with patch.object(service, "get_firestore_client", return_value=db):
        result = reconcile_queue_counters(
            "queue-1",
            admin_user(),
            apply=True,
        )

    assert result["repaired"] is True
    transaction = db.transaction.return_value
    transaction.update.assert_called_once()
    assert transaction.update.call_args.args[0] is counter_ref
    assert transaction.update.call_args.args[1]["activeCount"] == 2
    assert transaction.update.call_args.args[1]["lastTokenNumber"] == 4
    audit = transaction.set.call_args.args[1]
    assert audit["action"] == "QUEUE_COUNTERS_RECONCILED"
    assert audit["actorUid"] == "admin-1"
    assert "studentUid" not in repr(audit)
    assert collections["queue_audit_logs"].document.call_count == 1


def test_reconciliation_can_create_missing_counter_without_decreasing_token():
    """Verify reconciliation can create missing counter without decreasing token."""
    db, _, counter_ref, _ = reconciliation_db(
        counter_exists=False,
        entries=[entry("CANCELLED", 12), entry("WAITING", 11)],
    )

    with patch.object(service, "get_firestore_client", return_value=db):
        result = reconcile_queue_counters(
            "queue-1",
            admin_user(),
            apply=True,
        )

    assert result["repaired"] is True
    writes = db.transaction.return_value.set.call_args_list
    assert len(writes) == 2
    assert writes[0].args[0] is counter_ref
    updates = writes[0].args[1]
    assert updates["activeCount"] == 1
    assert updates["lastTokenNumber"] == 12


def test_reconciliation_refuses_counter_write_when_counter_changed():
    """Verify reconciliation refuses counter write when counter changed."""
    newer_snapshot = Snapshot(
        {"activeCount": 5, "lastTokenNumber": 5},
        update_time="version-2",
    )
    db, _, _, _ = reconciliation_db(
        counter_data={"activeCount": 1, "lastTokenNumber": 3},
        entries=[entry("WAITING", 3), entry("SERVING", 4)],
        transaction_counter_snapshot=newer_snapshot,
    )

    with patch.object(service, "get_firestore_client", return_value=db):
        with pytest.raises(QueueCounterReconciliationConflictError):
            reconcile_queue_counters("queue-1", admin_user(), apply=True)

    db.transaction.return_value.update.assert_not_called()
    db.transaction.return_value.set.assert_not_called()


def test_incomplete_scan_is_reported_but_never_repaired():
    """Verify incomplete scan is reported but never repaired."""
    db, _, _, _ = reconciliation_db(
        counter_data={"activeCount": 0, "lastTokenNumber": 0},
        entries=[
            entry("WAITING", index)
            for index in range(service.MAX_QUEUE_RECONCILIATION_ENTRIES + 1)
        ],
    )

    with patch.object(service, "get_firestore_client", return_value=db):
        result = reconcile_queue_counters(
            "queue-1",
            admin_user(),
            apply=True,
        )

    assert result["complete"] is False
    assert result["actual_active_count"] is None
    assert result["needs_repair"] is None
    assert result["repaired"] is False
    db.transaction.assert_not_called()


@pytest.mark.parametrize(
    "user",
    [admin_user(role="STAFF"), admin_user(status="SUSPENDED")],
)
def test_reconciliation_requires_active_admin_before_firestore(user):
    """Verify reconciliation requires active admin before firestore."""
    with patch.object(service, "get_firestore_client") as get_db:
        with pytest.raises(QueueCounterReconciliationPermissionError):
            reconcile_queue_counters("queue-1", user)
    get_db.assert_not_called()


def test_admin_reconciliation_endpoint_requires_admin_and_defaults_to_dry_run():
    """Verify admin reconciliation endpoint requires admin and defaults to dry run."""
    test_user = {
        "uid": "admin-1",
        "email": "admin@example.test",
        "email_verified": True,
    }
    client = TestClient(app)
    with (
        patch.object(security, "get_firebase_app", return_value=object()),
        patch.object(security.auth, "verify_id_token", return_value=test_user),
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
            "app.api.v1.queues.reconcile_queue_counters",
            return_value={
                "queue_id": "queue-1",
                "stored_active_count": 1,
                "actual_active_count": 2,
                "stored_last_token_number": 2,
                "highest_token_number": 2,
                "scanned_entries": 2,
                "scan_limit": 5000,
                "complete": True,
                "needs_repair": True,
                "repaired": False,
            },
        ) as reconcile,
    ):
        response = client.post(
            "/api/v1/queues/queue-1/reconcile-counters",
            headers={"Authorization": "Bearer p2-reconciliation-test-token"},
            json={},
        )

    assert response.status_code == 200
    assert response.json()["repaired"] is False
    reconcile.assert_called_once()
    assert reconcile.call_args.kwargs["apply"] is False


def test_admin_reconciliation_endpoint_requires_explicit_repair_flag():
    """Verify admin reconciliation endpoint requires explicit repair flag."""
    test_user = {
        "uid": "admin-1",
        "email": "admin@example.test",
        "email_verified": True,
    }
    client = TestClient(app)
    with (
        patch.object(security, "get_firebase_app", return_value=object()),
        patch.object(security.auth, "verify_id_token", return_value=test_user),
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
            "app.api.v1.queues.reconcile_queue_counters",
            return_value={
                "queue_id": "queue-1",
                "stored_active_count": 1,
                "actual_active_count": 1,
                "stored_last_token_number": 2,
                "highest_token_number": 2,
                "scanned_entries": 1,
                "scan_limit": 5000,
                "complete": True,
                "needs_repair": False,
                "repaired": False,
            },
        ) as reconcile,
    ):
        response = client.post(
            "/api/v1/queues/queue-1/reconcile-counters",
            headers={"Authorization": "Bearer p2-reconciliation-test-token"},
            json={"apply": True},
        )

    assert response.status_code == 200
    reconcile.assert_called_once()
    assert reconcile.call_args.kwargs["apply"] is True
