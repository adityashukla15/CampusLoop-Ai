"""Provide test queue service functionality and tests."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.modules.queues.service import (
    CampusInactiveError,
    CampusNotFoundError,
    QueueCampusMismatchError,
    QueueNotFoundError,
    create_queue,
    get_queue,
    list_queues,
    set_queue_paused,
    update_queue,
)


NOW = datetime.now(timezone.utc)

VALID_QUEUE = {
    "name": "Library Queue",
    "description": "Library service counter",
    "estimated_service_minutes": 10,
    "max_capacity": 50,
}


def make_queue_document():
    """Perform the make queue document operation."""
    return {
        "campusId": "campus-123",
        "name": "Library Queue",
        "description": "Library service counter",
        "estimatedServiceMinutes": 10,
        "maxCapacity": 50,
        "isActive": True,
        "isPaused": False,
        "createdAt": NOW,
        "updatedAt": NOW,
    }


def make_snapshot(exists=True, data=None, document_id="queue-123"):
    """Perform the make snapshot operation."""
    snapshot = MagicMock()
    snapshot.exists = exists
    snapshot.id = document_id
    snapshot.to_dict.return_value = data or make_queue_document()
    return snapshot


@pytest.fixture(name="mock_firestore")
def _mock_firestore_fixture():
    """Perform the mock firestore operation."""
    db = MagicMock()

    queue_collection = MagicMock()
    campus_collection = MagicMock()

    queue_ref = MagicMock()
    queue_ref.id = "queue-123"

    campus_ref = MagicMock()

    queue_collection.document.return_value = queue_ref
    campus_collection.document.return_value = campus_ref

    def get_collection(name):
        """Return collection."""
        if name == "queues":
            return queue_collection
        if name == "campuses":
            return campus_collection
        raise ValueError(f"Unexpected collection: {name}")

    db.collection.side_effect = get_collection

    with (
        patch(
            "app.modules.queues.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.queues.service.firestore.transactional",
            new=lambda function: function,
        ),
    ):
        yield db, queue_collection, campus_collection, queue_ref, campus_ref


def test_create_queue_successfully(mock_firestore):
    """Verify create queue successfully."""
    db, _, _, queue_ref, campus_ref = mock_firestore

    campus_ref.get.return_value = make_snapshot(
        data={"name": "Techno India University", "isActive": True}
    )
    queue_ref.get.return_value = make_snapshot()

    result = create_queue("campus-123", VALID_QUEUE)

    assert result["id"] == "queue-123"
    assert result["campus_id"] == "campus-123"
    assert result["name"] == "Library Queue"
    assert result["is_active"] is True

    transaction = db.transaction.return_value
    transaction.set.assert_called_once()


def test_create_queue_rejects_missing_campus(mock_firestore):
    """Verify create queue rejects missing campus."""
    _, _, _, _, campus_ref = mock_firestore
    campus_ref.get.return_value = make_snapshot(exists=False)

    with pytest.raises(CampusNotFoundError):
        create_queue("missing-campus", VALID_QUEUE)


def test_create_queue_rejects_inactive_campus(mock_firestore):
    """Verify create queue rejects inactive campus."""
    _, _, _, _, campus_ref = mock_firestore
    campus_ref.get.return_value = make_snapshot(
        data={"name": "Inactive Campus", "isActive": False}
    )

    with pytest.raises(CampusInactiveError):
        create_queue("campus-123", VALID_QUEUE)


def test_get_existing_queue(mock_firestore):
    """Verify get existing queue."""
    _, _, _, queue_ref, _ = mock_firestore
    queue_ref.get.return_value = make_snapshot()

    result = get_queue("queue-123")

    assert result["id"] == "queue-123"
    assert result["name"] == "Library Queue"


def test_get_missing_queue(mock_firestore):
    """Verify get missing queue."""
    _, _, _, queue_ref, _ = mock_firestore
    queue_ref.get.return_value = make_snapshot(exists=False)

    assert get_queue("missing-queue") is None


def test_list_queues_filters_by_campus(mock_firestore):
    """Verify list queues filters by campus."""
    _, queue_collection, _, _, _ = mock_firestore

    queue_collection.where.return_value = queue_collection
    queue_collection.order_by.return_value = queue_collection
    queue_collection.limit.return_value = queue_collection

    queue_collection.stream.return_value = [make_snapshot()]

    result = list_queues(campus_id="campus-123", limit=10)

    assert len(result) == 1
    assert result[0]["campus_id"] == "campus-123"

    queue_collection.where.assert_any_call("campusId", "==", "campus-123")
    queue_collection.where.assert_any_call("isActive", "==", True)


def test_update_queue_successfully(mock_firestore):
    """Verify update queue successfully."""
    db, _, _, queue_ref, _ = mock_firestore

    updated_data = make_queue_document()
    updated_data["name"] = "Updated Library"

    queue_ref.get.side_effect = [
        make_snapshot(),
        make_snapshot(data=updated_data),
    ]

    result = update_queue(
        "queue-123",
        {"name": "Updated Library"},
        campus_id="campus-123",
    )

    assert result["name"] == "Updated Library"

    transaction = db.transaction.return_value
    transaction.update.assert_called_once()


def test_update_queue_rejects_different_campus(mock_firestore):
    """Verify update queue rejects different campus."""
    db, _, _, queue_ref, _ = mock_firestore

    queue_ref.get.return_value = make_snapshot()

    with pytest.raises(QueueCampusMismatchError):
        update_queue(
            "queue-123",
            {"name": "Updated Library"},
            campus_id="another-campus",
        )

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()


def test_update_queue_rejects_missing_queue(mock_firestore):
    """Verify update queue rejects missing queue."""
    _, _, _, queue_ref, _ = mock_firestore

    queue_ref.get.return_value = make_snapshot(exists=False)

    with pytest.raises(QueueNotFoundError):
        update_queue(
            "missing-queue",
            {"name": "Updated Library"},
        )


def test_pause_queue_successfully(mock_firestore):
    """Verify pause queue successfully."""
    db, _, _, queue_ref, _ = mock_firestore

    updated_data = make_queue_document()
    updated_data["isPaused"] = True

    queue_ref.get.side_effect = [
        make_snapshot(),
        make_snapshot(data=updated_data),
    ]

    result = set_queue_paused(
        "queue-123",
        True,
        campus_id="campus-123",
    )

    assert result["is_paused"] is True

    transaction = db.transaction.return_value
    transaction.update.assert_called_once()


def test_pause_queue_rejects_different_campus(mock_firestore):
    """Verify pause queue rejects different campus."""
    db, _, _, queue_ref, _ = mock_firestore

    queue_ref.get.return_value = make_snapshot()

    with pytest.raises(QueueCampusMismatchError):
        set_queue_paused(
            "queue-123",
            True,
            campus_id="another-campus",
        )

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()


def test_list_queues_rejects_unbounded_limit():
    """Verify list queues rejects unbounded limit."""
    with pytest.raises(ValueError, match="between 1 and 100"):
        list_queues(campus_id="campus-123", limit=None)
