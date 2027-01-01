"""Provide test queue entry lifecycle functionality and tests."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.modules.queues.entry_service import (
    QueueEntryCampusMismatchError,
    QueueEntryNotFoundError,
    QueueEntryOwnershipError,
    QueueEntryStateError,
    cancel_queue_entry,
    complete_queue_entry,
    list_my_active_entries,
    start_serving,
)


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


def configure_approaching_query(collection, snapshots):
    """Perform the configure approaching query operation."""
    queue_query = MagicMock()
    status_query = MagicMock()
    ordered_query = MagicMock()
    limited_query = MagicMock()

    collection.where.return_value = queue_query
    queue_query.where.return_value = status_query
    status_query.order_by.return_value = ordered_query
    ordered_query.limit.return_value = limited_query
    limited_query.stream.return_value = snapshots

    return queue_query, status_query, ordered_query, limited_query


def make_waiting_entry_snapshot(
    entry_id,
    student_uid,
    token_number,
):
    """Perform the make waiting entry snapshot operation."""
    return make_snapshot(
        data={
            "queueId": "queue-123",
            "campusId": "campus-123",
            "studentUid": student_uid,
            "tokenNumber": token_number,
            "status": "WAITING",
            "estimatedWaitMinutes": token_number,
            "joinedAt": NOW,
        },
        document_id=entry_id,
    )


@pytest.fixture
def mock_lifecycle_firestore():
    """Perform the mock lifecycle firestore operation."""
    db = MagicMock()

    collections = {
        "queue_entries": MagicMock(),
        "queues": MagicMock(),
        "queue_counters": MagicMock(),
        "queue_active_entries": MagicMock(),
    }

    references = {name: MagicMock() for name in collections}

    for name, collection in collections.items():
        collection.document.return_value = references[name]

    db.collection.side_effect = lambda name: collections[name]

    entry_data = {
        "queueId": "queue-123",
        "campusId": "campus-123",
        "studentUid": "student-123",
        "tokenNumber": 7,
        "status": "WAITING",
        "estimatedWaitMinutes": 10,
        "joinedAt": NOW,
    }

    references["queue_entries"].get.return_value = make_snapshot(data=entry_data)

    references["queues"].get.return_value = make_snapshot(
        data={
            "campusId": "campus-123",
            "isActive": True,
        },
        document_id="queue-123",
    )

    references["queue_counters"].get.return_value = make_snapshot(
        data={
            "lastTokenNumber": 7,
            "activeCount": 1,
        }
    )

    references["queue_active_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "studentUid": "student-123",
            "entryId": "entry-123",
            "status": "WAITING",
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


def test_start_serving_transitions_waiting_entry(
    mock_lifecycle_firestore,
):
    """Verify start serving transitions waiting entry."""
    db, _, _ = mock_lifecycle_firestore

    result = start_serving(
        "entry-123",
        "campus-123",
    )

    assert result["status"] == "SERVING"

    transaction = db.transaction.return_value

    assert transaction.update.call_count == 2

    for call in transaction.update.call_args_list:
        assert call.args[1]["status"] == "SERVING"

    # Starting service must not decrement activeCount.
    assert transaction.update.call_count == 2


def test_cancel_queue_entry_decrements_active_count(
    mock_lifecycle_firestore,
):
    """Verify cancel queue entry decrements active count."""
    db, _, _ = mock_lifecycle_firestore

    result = cancel_queue_entry(
        "entry-123",
        "student-123",
    )

    assert result["status"] == "CANCELLED"

    transaction = db.transaction.return_value

    assert transaction.update.call_count == 3

    counter_write = transaction.update.call_args_list[2]

    assert counter_write.args[1]["activeCount"] == 0


def test_complete_queue_entry_decrements_active_count(
    mock_lifecycle_firestore,
):
    """Verify complete queue entry decrements active count."""
    db, _, references = mock_lifecycle_firestore

    references["queue_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "campusId": "campus-123",
            "studentUid": "student-123",
            "tokenNumber": 7,
            "status": "SERVING",
            "estimatedWaitMinutes": 10,
            "joinedAt": NOW,
        }
    )

    references["queue_active_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "studentUid": "student-123",
            "entryId": "entry-123",
            "status": "SERVING",
        }
    )

    result = complete_queue_entry(
        "entry-123",
        "campus-123",
    )

    assert result["status"] == "COMPLETED"

    transaction = db.transaction.return_value

    assert transaction.update.call_count == 3

    counter_write = transaction.update.call_args_list[2]

    assert counter_write.args[1]["activeCount"] == 0


def test_cancel_rejects_another_students_entry(
    mock_lifecycle_firestore,
):
    """Verify cancel rejects another students entry."""
    db, _, _ = mock_lifecycle_firestore

    with pytest.raises(QueueEntryOwnershipError):
        cancel_queue_entry(
            "entry-123",
            "another-student",
        )

    db.transaction.return_value.update.assert_not_called()


def test_staff_cannot_manage_another_campus_entry(
    mock_lifecycle_firestore,
):
    """Verify staff cannot manage another campus entry."""
    db, _, _ = mock_lifecycle_firestore

    with pytest.raises(QueueEntryCampusMismatchError):
        start_serving(
            "entry-123",
            "another-campus",
        )

    db.transaction.return_value.update.assert_not_called()


def test_cannot_cancel_entry_that_is_already_serving(
    mock_lifecycle_firestore,
):
    """Verify cannot cancel entry that is already serving."""
    db, _, references = mock_lifecycle_firestore

    references["queue_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "campusId": "campus-123",
            "studentUid": "student-123",
            "tokenNumber": 7,
            "status": "SERVING",
            "estimatedWaitMinutes": 10,
            "joinedAt": NOW,
        }
    )

    with pytest.raises(QueueEntryStateError):
        cancel_queue_entry(
            "entry-123",
            "student-123",
        )

    db.transaction.return_value.update.assert_not_called()


def test_cannot_complete_waiting_entry(
    mock_lifecycle_firestore,
):
    """Verify cannot complete waiting entry."""
    db, _, _ = mock_lifecycle_firestore

    with pytest.raises(QueueEntryStateError):
        complete_queue_entry(
            "entry-123",
            "campus-123",
        )

    db.transaction.return_value.update.assert_not_called()


def test_rejects_missing_queue_entry(
    mock_lifecycle_firestore,
):
    """Verify rejects missing queue entry."""
    db, _, references = mock_lifecycle_firestore

    references["queue_entries"].get.return_value = make_snapshot(exists=False)

    with pytest.raises(QueueEntryNotFoundError):
        cancel_queue_entry(
            "entry-123",
            "student-123",
        )

    db.transaction.return_value.update.assert_not_called()


def test_rejects_inconsistent_active_entry_mapping(
    mock_lifecycle_firestore,
):
    """Verify rejects inconsistent active entry mapping."""
    db, _, references = mock_lifecycle_firestore

    references["queue_active_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "studentUid": "student-123",
            "entryId": "different-entry",
            "status": "WAITING",
        }
    )

    with pytest.raises(QueueEntryStateError):
        cancel_queue_entry(
            "entry-123",
            "student-123",
        )

    db.transaction.return_value.update.assert_not_called()


def test_list_my_active_entries(mock_lifecycle_firestore):
    """Verify list my active entries."""
    _, collections, _ = mock_lifecycle_firestore

    snapshot = make_snapshot(
        data={
            "queueId": "queue-123",
            "tokenNumber": 7,
            "status": "WAITING",
            "estimatedWaitMinutes": 10,
            "joinedAt": NOW,
        },
        document_id="entry-123",
    )

    query = collections["queue_entries"].where.return_value
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.stream.return_value = [snapshot]

    result = list_my_active_entries("student-123")

    assert len(result) == 1
    assert result[0]["id"] == "entry-123"
    assert result[0]["status"] == "WAITING"

    collections["queue_entries"].where.assert_called_once_with(
        "studentUid",
        "==",
        "student-123",
    )


def test_start_serving_records_started_at(mock_lifecycle_firestore):
    """Verify start serving records started at."""
    db, _, _ = mock_lifecycle_firestore

    result = start_serving("entry-123", "campus-123")

    assert result["status"] == "SERVING"
    assert isinstance(result["started_at"], datetime)
    assert result["started_at"].tzinfo is not None

    entry_updates = db.transaction.return_value.update.call_args_list[0].args[1]
    assert isinstance(entry_updates["startedAt"], datetime)


def test_complete_records_service_duration(mock_lifecycle_firestore):
    """Verify complete records service duration."""
    db, _, references = mock_lifecycle_firestore

    references["queue_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "campusId": "campus-123",
            "studentUid": "student-123",
            "tokenNumber": 7,
            "status": "SERVING",
            "estimatedWaitMinutes": 10,
            "joinedAt": NOW,
            "startedAt": NOW,
        }
    )

    references["queue_active_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "studentUid": "student-123",
            "entryId": "entry-123",
            "status": "SERVING",
        }
    )

    result = complete_queue_entry("entry-123", "campus-123")

    assert result["status"] == "COMPLETED"
    assert isinstance(result["completed_at"], datetime)
    assert result["service_duration_seconds"] is not None
    assert result["service_duration_seconds"] >= 0

    expected_duration = int((result["completed_at"] - NOW).total_seconds())
    assert result["service_duration_seconds"] == expected_duration

    entry_updates = db.transaction.return_value.update.call_args_list[0].args[1]
    assert entry_updates["completedAt"] == result["completed_at"]
    assert entry_updates["serviceDurationSeconds"] == result["service_duration_seconds"]


def test_complete_legacy_entry_without_started_at_has_no_duration(
    mock_lifecycle_firestore,
):
    """Verify complete legacy entry without started at has no duration."""
    _, _, references = mock_lifecycle_firestore

    references["queue_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "campusId": "campus-123",
            "studentUid": "student-123",
            "tokenNumber": 7,
            "status": "SERVING",
            "estimatedWaitMinutes": 10,
            "joinedAt": NOW,
        }
    )

    references["queue_active_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "studentUid": "student-123",
            "entryId": "entry-123",
            "status": "SERVING",
        }
    )

    result = complete_queue_entry("entry-123", "campus-123")

    assert result["status"] == "COMPLETED"
    assert isinstance(result["completed_at"], datetime)
    assert result["service_duration_seconds"] is None


def test_cancel_does_not_record_service_completion_metrics(
    mock_lifecycle_firestore,
):
    """Verify cancel does not record service completion metrics."""
    db, _, _ = mock_lifecycle_firestore

    result = cancel_queue_entry("entry-123", "student-123")

    assert result["status"] == "CANCELLED"
    assert result["completed_at"] is None
    assert result["service_duration_seconds"] is None

    entry_updates = db.transaction.return_value.update.call_args_list[0].args[1]
    assert "startedAt" not in entry_updates
    assert "completedAt" not in entry_updates
    assert "serviceDurationSeconds" not in entry_updates


def test_start_serving_creates_notification(mock_lifecycle_firestore):
    """Verify start serving creates notification."""
    with patch(
        "app.modules.queues.entry_service.create_notification_safely"
    ) as mock_notify:
        result = start_serving("entry-123", "campus-123")

    assert result["status"] == "SERVING"
    mock_notify.assert_called_once()

    notification = mock_notify.call_args.args[0]
    assert notification.user_id == "student-123"
    assert notification.type.value == "QUEUE_SERVING"


def test_cancel_creates_notification(mock_lifecycle_firestore):
    """Verify cancel creates notification."""
    with patch(
        "app.modules.queues.entry_service.create_notification_safely"
    ) as mock_notify:
        result = cancel_queue_entry("entry-123", "student-123")

    assert result["status"] == "CANCELLED"
    mock_notify.assert_called_once()

    notification = mock_notify.call_args.args[0]
    assert notification.user_id == "student-123"
    assert notification.type.value == "QUEUE_CANCELLED"


def test_complete_creates_notification(mock_lifecycle_firestore):
    """Verify complete creates notification."""
    _, _, references = mock_lifecycle_firestore

    references["queue_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "campusId": "campus-123",
            "studentUid": "student-123",
            "tokenNumber": 7,
            "status": "SERVING",
            "estimatedWaitMinutes": 10,
            "joinedAt": NOW,
        }
    )

    references["queue_active_entries"].get.return_value = make_snapshot(
        data={
            "queueId": "queue-123",
            "studentUid": "student-123",
            "entryId": "entry-123",
            "status": "SERVING",
        }
    )

    with patch(
        "app.modules.queues.entry_service.create_notification_safely"
    ) as mock_notify:
        result = complete_queue_entry("entry-123", "campus-123")

    assert result["status"] == "COMPLETED"
    mock_notify.assert_called_once()

    notification = mock_notify.call_args.args[0]
    assert notification.user_id == "student-123"
    assert notification.type.value == "QUEUE_COMPLETED"


def test_failed_transition_does_not_create_notification(
    mock_lifecycle_firestore,
):
    """Verify failed transition does not create notification."""
    with patch(
        "app.modules.queues.entry_service.create_notification_safely"
    ) as mock_notify:
        with pytest.raises(QueueEntryOwnershipError):
            cancel_queue_entry("entry-123", "another-student")

    mock_notify.assert_not_called()


def test_start_serving_notifies_only_next_waiting_student(
    mock_lifecycle_firestore,
):
    """Verify start serving notifies only next waiting student."""
    _, collections, _ = mock_lifecycle_firestore
    queue_query, status_query, ordered_query, limited_query = (
        configure_approaching_query(
            collections["queue_entries"],
            [
                make_waiting_entry_snapshot(
                    "entry-next",
                    "student-next",
                    8,
                ),
                make_waiting_entry_snapshot(
                    "entry-after-next",
                    "student-after-next",
                    9,
                ),
            ],
        )
    )

    with patch(
        "app.modules.queues.entry_service.create_notification_safely"
    ) as mock_notify:
        result = start_serving("entry-123", "campus-123")

    assert result["status"] == "SERVING"
    collections["queue_entries"].where.assert_called_once_with(
        "queueId",
        "==",
        "queue-123",
    )
    queue_query.where.assert_called_once_with(
        "status",
        "==",
        "WAITING",
    )
    status_query.order_by.assert_called_once_with("tokenNumber")
    ordered_query.limit.assert_called_once_with(1)

    notifications = [call.args[0] for call in mock_notify.call_args_list]
    approaching_notifications = [
        notification
        for notification in notifications
        if notification.type.value == "QUEUE_APPROACHING"
    ]

    assert len(approaching_notifications) == 1
    approaching = approaching_notifications[0]
    assert approaching.user_id == "student-next"
    assert approaching.data == {
        "entry_id": "entry-next",
        "queue_id": "queue-123",
        "token_number": 8,
    }


def test_start_serving_does_not_notify_when_no_student_is_waiting(
    mock_lifecycle_firestore,
):
    """Verify start serving does not notify when no student is waiting."""
    _, collections, _ = mock_lifecycle_firestore
    _, _, _, limited_query = configure_approaching_query(
        collections["queue_entries"],
        [],
    )

    with patch(
        "app.modules.queues.entry_service.create_notification_safely"
    ) as mock_notify:
        result = start_serving("entry-123", "campus-123")

    assert result["status"] == "SERVING"
    limited_query.stream.assert_called_once_with()
    assert [call.args[0].type.value for call in mock_notify.call_args_list] == [
        "QUEUE_SERVING"
    ]


def test_approaching_query_failure_does_not_break_serving_transition(
    mock_lifecycle_firestore,
):
    """Verify approaching query failure does not break serving transition."""
    _, collections, _ = mock_lifecycle_firestore
    _, _, _, limited_query = configure_approaching_query(
        collections["queue_entries"],
        [],
    )
    limited_query.stream.side_effect = RuntimeError("Firestore unavailable")

    with patch(
        "app.modules.queues.entry_service.create_notification_safely"
    ) as mock_notify:
        result = start_serving("entry-123", "campus-123")

    assert result["status"] == "SERVING"
    assert [call.args[0].type.value for call in mock_notify.call_args_list] == [
        "QUEUE_SERVING"
    ]


def test_approaching_notification_failure_does_not_break_serving_transition(
    mock_lifecycle_firestore,
):
    """Verify approaching notification failure does not break serving transition."""
    _, collections, _ = mock_lifecycle_firestore
    configure_approaching_query(
        collections["queue_entries"],
        [
            make_waiting_entry_snapshot(
                "entry-next",
                "student-next",
                8,
            ),
        ],
    )

    with patch(
        "app.modules.queues.entry_service.create_notification_safely",
        side_effect=[None, RuntimeError("Notification service unavailable")],
    ) as mock_notify:
        result = start_serving("entry-123", "campus-123")

    assert result["status"] == "SERVING"
    assert mock_notify.call_count == 2
    assert [call.args[0].type.value for call in mock_notify.call_args_list] == [
        "QUEUE_SERVING",
        "QUEUE_APPROACHING",
    ]
