"""Provide test queue entry service functionality and tests."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.modules.queues.entry_service import (
    DuplicateActiveQueueEntryError,
    QueueCapacityReachedError,
    QueueInactiveError,
    QueuePausedError,
    join_queue,
)
from app.modules.queues.service import QueueNotFoundError


NOW = datetime.now(timezone.utc)


def make_snapshot(
    exists=True,
    data=None,
    document_id="entry-123",
):
    """Perform the make snapshot operation."""
    snapshot = MagicMock()
    snapshot.exists = exists
    snapshot.id = document_id
    snapshot.to_dict.return_value = data or {}
    return snapshot


@pytest.fixture
def mock_entry_firestore():
    """Perform the mock entry firestore operation."""
    db = MagicMock()

    collections = {
        "queues": MagicMock(),
        "queue_counters": MagicMock(),
        "queue_active_entries": MagicMock(),
        "queue_entries": MagicMock(),
    }

    references = {
        "queues": MagicMock(),
        "queue_counters": MagicMock(),
        "queue_active_entries": MagicMock(),
        "queue_entries": MagicMock(),
    }

    for name, collection in collections.items():
        collection.document.return_value = references[name]

    references["queue_entries"].id = "entry-123"

    db.collection.side_effect = lambda name: collections[name]

    references["queues"].get.return_value = make_snapshot(
        data={
            "campusId": "campus-123",
            "isActive": True,
            "isPaused": False,
            "maxCapacity": 10,
            "estimatedServiceMinutes": 5,
        },
        document_id="queue-123",
    )

    references["queue_active_entries"].get.return_value = make_snapshot(exists=False)

    references["queue_counters"].get.return_value = make_snapshot(exists=False)

    references["queue_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "tokenNumber": 1,
            "status": "WAITING",
            "estimatedWaitMinutes": 0,
            "joinedAt": NOW,
        }
    )

    with (
        patch(
            "app.modules.queues.entry_service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.queues.entry_service.firestore.transactional",
            new=lambda function: function,
        ),
        patch(
            "app.modules.queues.entry_service.firestore.SERVER_TIMESTAMP",
            NOW,
        ),
    ):
        yield db, collections, references


def test_join_queue_successfully(mock_entry_firestore):
    """Verify join queue successfully."""
    (
        db,
        _,
        _,
    ) = mock_entry_firestore

    result = join_queue(
        "queue-123",
        "student-123",
        "campus-123",
    )

    assert result["id"] == "entry-123"
    assert result["queue_id"] == "queue-123"
    assert result["token_number"] == 1
    assert result["status"] == "WAITING"

    transaction = db.transaction.return_value

    assert transaction.set.call_count == 3

    counter_write = transaction.set.call_args_list[0]

    assert counter_write.args[1]["lastTokenNumber"] == 1
    assert counter_write.args[1]["activeCount"] == 1


def test_join_queue_rejects_missing_queue(mock_entry_firestore):
    """Verify join queue rejects missing queue."""
    _, _, references = mock_entry_firestore

    references["queues"].get.return_value = make_snapshot(exists=False)

    with pytest.raises(QueueNotFoundError):
        join_queue(
            "missing-queue",
            "student-123",
            "campus-123",
        )


def test_join_queue_rejects_different_campus(mock_entry_firestore):
    """Verify join queue rejects different campus."""
    with pytest.raises(ValueError, match="another campus"):
        join_queue(
            "queue-123",
            "student-123",
            "campus-456",
        )


def test_join_queue_rejects_inactive_queue(mock_entry_firestore):
    """Verify join queue rejects inactive queue."""
    _, _, references = mock_entry_firestore

    references["queues"].get.return_value = make_snapshot(
        data={
            "campusId": "campus-123",
            "isActive": False,
            "isPaused": False,
        }
    )

    with pytest.raises(QueueInactiveError):
        join_queue(
            "queue-123",
            "student-123",
            "campus-123",
        )


def test_join_queue_rejects_paused_queue(mock_entry_firestore):
    """Verify join queue rejects paused queue."""
    _, _, references = mock_entry_firestore

    references["queues"].get.return_value = make_snapshot(
        data={
            "campusId": "campus-123",
            "isActive": True,
            "isPaused": True,
        }
    )

    with pytest.raises(QueuePausedError):
        join_queue(
            "queue-123",
            "student-123",
            "campus-123",
        )


def test_join_queue_rejects_duplicate_active_entry(mock_entry_firestore):
    """Verify join queue rejects duplicate active entry."""
    _, _, references = mock_entry_firestore

    references["queue_active_entries"].get.return_value = make_snapshot(
        data={
            "status": "WAITING",
            "entryId": "existing-entry",
        }
    )

    with pytest.raises(DuplicateActiveQueueEntryError):
        join_queue(
            "queue-123",
            "student-123",
            "campus-123",
        )


def test_join_queue_rejects_full_queue(mock_entry_firestore):
    """Verify join queue rejects full queue."""
    _, _, references = mock_entry_firestore

    references["queues"].get.return_value = make_snapshot(
        data={
            "campusId": "campus-123",
            "isActive": True,
            "isPaused": False,
            "maxCapacity": 2,
            "estimatedServiceMinutes": 5,
        }
    )

    references["queue_counters"].get.return_value = make_snapshot(
        data={
            "lastTokenNumber": 5,
            "activeCount": 2,
        }
    )

    with pytest.raises(QueueCapacityReachedError):
        join_queue(
            "queue-123",
            "student-123",
            "campus-123",
        )


def test_join_queue_increments_existing_token_counter(
    mock_entry_firestore,
):
    """Verify join queue increments existing token counter."""
    db, _, references = mock_entry_firestore

    references["queue_counters"].get.return_value = make_snapshot(
        data={
            "lastTokenNumber": 7,
            "activeCount": 2,
        }
    )

    join_queue(
        "queue-123",
        "student-456",
        "campus-123",
    )

    transaction = db.transaction.return_value

    counter_write = transaction.set.call_args_list[0]
    entry_write = transaction.set.call_args_list[1]

    assert counter_write.args[1]["lastTokenNumber"] == 8
    assert counter_write.args[1]["activeCount"] == 3
    assert entry_write.args[1]["tokenNumber"] == 8


def test_join_queue_calculates_wait_from_active_count(
    mock_entry_firestore,
):
    """Verify join queue calculates wait from active count."""
    db, _, references = mock_entry_firestore

    references["queue_counters"].get.return_value = make_snapshot(
        data={
            "lastTokenNumber": 5,
            "activeCount": 3,
        }
    )

    join_queue(
        "queue-123",
        "student-456",
        "campus-123",
    )

    transaction = db.transaction.return_value

    entry_write = transaction.set.call_args_list[1]

    assert entry_write.args[1]["estimatedWaitMinutes"] == 15
    assert entry_write.args[1]["tokenNumber"] == 6


def test_join_queue_captures_ml_training_features(
    mock_entry_firestore,
):
    """Verify join queue captures ml training features."""
    db, _, _ = mock_entry_firestore

    with patch("app.modules.queues.entry_service.datetime") as mock_datetime:
        mock_datetime.now.return_value = NOW

        join_queue(
            "queue-123",
            "student-789",
            "campus-123",
        )

    entry_write = db.transaction.return_value.set.call_args_list[1]
    entry_data = entry_write.args[1]

    assert entry_data["queueLoadAtJoin"] == 0
    assert entry_data["estimatedServiceMinutesAtJoin"] == 5
    assert entry_data["joinedHourUtc"] == NOW.hour
    assert entry_data["joinedDayOfWeekUtc"] == NOW.weekday()
    assert entry_data["joinedAt"] == NOW


def test_join_queue_creates_joined_notification(mock_entry_firestore):
    """Verify join queue creates joined notification."""
    _, _, references = mock_entry_firestore

    references["queue_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "campusId": "campus-123",
            "studentUid": "student-123",
            "tokenNumber": 1,
            "status": "WAITING",
            "estimatedWaitMinutes": 0,
            "joinedAt": NOW,
        }
    )

    with patch(
        "app.modules.queues.entry_service.create_notification_safely"
    ) as mock_notify:
        result = join_queue("queue-123", "student-123", "campus-123")

    assert result["status"] == "WAITING"
    mock_notify.assert_called_once()

    notification = mock_notify.call_args.args[0]
    assert notification.user_id == "student-123"
    assert notification.type.value == "QUEUE_JOINED"
    assert notification.event_key == "queue-entry:entry-123:queue_joined"
