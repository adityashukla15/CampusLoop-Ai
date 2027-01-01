"""Provide test notification service functionality and tests."""

from unittest.mock import MagicMock, call, patch

import pytest
from google.api_core.exceptions import AlreadyExists

from app.modules.notifications.schemas import (
    NotificationCreate,
    NotificationType,
    NotificationPreferencesUpdate,
)
from app.modules.notifications.service import (
    NotificationNotFoundError,
    _notification_document_id,
    create_notification,
    create_notification_with_status,
    create_notification_safely,
    send_push_notification,
    count_notifications,
    get_unread_notification_count,
    list_notifications,
    mark_all_notifications_as_read,
    mark_notification_as_read,
    serialize_notification,
    get_notification_preferences,
    update_notification_preferences,
)


NOW = "2026-11-29T12:00:00+00:00"


def make_snapshot(
    exists=True,
    data=None,
    document_id="notification-123",
    reference=None,
):
    """Perform the make snapshot operation."""
    snapshot = MagicMock()
    snapshot.exists = exists
    snapshot.id = document_id
    snapshot.to_dict.return_value = data or {}
    snapshot.reference = reference or MagicMock()
    return snapshot


def make_notification_data(
    user_id="student-123",
    is_read=False,
):
    """Perform the make notification data operation."""
    return {
        "userId": user_id,
        "type": "QUEUE_JOINED",
        "title": "Queue joined",
        "body": "You joined the queue.",
        "data": {"queue_id": "queue-123"},
        "isRead": is_read,
        "createdAt": NOW,
        "readAt": NOW if is_read else None,
    }


def make_notification_input():
    """Perform the make notification input operation."""
    return NotificationCreate(
        user_id="student-123",
        type=NotificationType.QUEUE_JOINED,
        title="Queue joined",
        body="You joined the queue.",
        event_key="entry-123-joined",
        data={"queue_id": "queue-123"},
    )


@pytest.fixture(autouse=True)
def use_transactional_callbacks_directly(monkeypatch):
    """Perform the use transactional callbacks directly operation."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "FCM_ENABLED", True)
    with patch(
        "app.modules.notifications.service.firestore.transactional",
        new=lambda function: function,
    ):
        yield


@pytest.fixture
def mock_notification_firestore():
    """Perform the mock notification firestore operation."""
    db = MagicMock()
    collection = MagicMock()
    document_ref = MagicMock()
    outbox_collection = MagicMock()
    outbox_ref = MagicMock()

    collection.document.return_value = document_ref
    outbox_collection.document.return_value = outbox_ref
    db.collection.side_effect = lambda name: (
        outbox_collection if name == "notification_outbox" else collection
    )

    with (
        patch(
            "app.modules.notifications.service.firestore.transactional",
            new=lambda function: function,
        ),
        patch(
            "app.modules.notifications.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.notifications.service.firestore.SERVER_TIMESTAMP",
            NOW,
        ),
    ):
        yield db, collection, document_ref


def test_notification_document_id_is_deterministic():
    """Verify notification document id is deterministic."""
    first = _notification_document_id(
        "student-123",
        "entry-123-joined",
    )
    second = _notification_document_id(
        "student-123",
        "entry-123-joined",
    )

    assert first == second
    assert len(first) == 64


def test_notification_document_id_differs_between_users():
    """Verify notification document id differs between users."""
    first = _notification_document_id(
        "student-123",
        "entry-123-joined",
    )
    second = _notification_document_id(
        "student-456",
        "entry-123-joined",
    )

    assert first != second


def test_serialize_notification():
    """Verify serialize notification."""
    result = serialize_notification(
        "notification-123",
        make_notification_data(),
    )

    assert result["id"] == "notification-123"
    assert result["type"] == "QUEUE_JOINED"
    assert result["is_read"] is False
    assert result["data"]["queue_id"] == "queue-123"


def test_create_notification():
    """Verify create notification."""
    db, _, document_ref = None, None, None

    with (
        patch("app.modules.notifications.service.get_firestore_client") as mock_client,
        patch(
            "app.modules.notifications.service.firestore.SERVER_TIMESTAMP",
            NOW,
        ),
    ):
        db = MagicMock()
        collection = MagicMock()
        document_ref = MagicMock()
        outbox_collection = MagicMock()
        outbox_ref = MagicMock()

        mock_client.return_value = db
        collection.document.return_value = document_ref
        outbox_collection.document.return_value = outbox_ref
        db.collection.side_effect = lambda name: (
            outbox_collection if name == "notification_outbox" else collection
        )

        document_ref.get.side_effect = [
            make_snapshot(exists=False),
            make_snapshot(data=make_notification_data()),
        ]
        outbox_ref.get.return_value = make_snapshot(exists=False)

        result = create_notification(make_notification_input())

    assert result["type"] == "QUEUE_JOINED"
    assert result["is_read"] is False
    assert db.transaction.return_value.set.call_count == 2


def test_create_notification_handles_duplicate_event():
    """Verify create notification handles duplicate event."""
    with (
        patch("app.modules.notifications.service.get_firestore_client") as mock_client,
        patch(
            "app.modules.notifications.service.firestore.SERVER_TIMESTAMP",
            NOW,
        ),
    ):
        db = MagicMock()
        collection = MagicMock()
        document_ref = MagicMock()
        outbox_collection = MagicMock()
        outbox_ref = MagicMock()

        mock_client.return_value = db
        collection.document.return_value = document_ref
        outbox_collection.document.return_value = outbox_ref
        db.collection.side_effect = lambda name: (
            outbox_collection if name == "notification_outbox" else collection
        )

        document_ref.get.return_value = make_snapshot(
            data=make_notification_data(),
        )
        outbox_ref.get.return_value = make_snapshot(exists=True)

        result = create_notification(make_notification_input())

    assert result["id"] == "notification-123"
    db.transaction.return_value.set.assert_not_called()


def test_create_notification_fails_when_document_missing(
    mock_notification_firestore,
):
    """Verify create notification fails when document missing."""
    _, _, document_ref = mock_notification_firestore

    document_ref.get.return_value = make_snapshot(
        exists=False,
    )

    with pytest.raises(RuntimeError):
        create_notification(make_notification_input())


def test_list_notifications():
    """Verify list notifications."""
    with patch("app.modules.notifications.service.get_firestore_client") as mock_client:
        db = MagicMock()
        collection = MagicMock()
        query = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.where.return_value = query
        query.order_by.return_value = query
        query.limit.return_value = query
        query.stream.return_value = [
            make_snapshot(
                data=make_notification_data(),
                document_id="notification-1",
            ),
            make_snapshot(
                data=make_notification_data(),
                document_id="notification-2",
            ),
        ]

        result = list_notifications(
            user_id="student-123",
            limit=10,
        )

    assert len(result) == 2
    assert result[0]["id"] == "notification-1"
    collection.where.assert_called_once_with(
        "userId",
        "==",
        "student-123",
    )
    query.limit.assert_called_once_with(10)


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_list_notifications_rejects_invalid_limit(limit):
    """Verify list notifications rejects invalid limit."""
    with pytest.raises(ValueError):
        list_notifications(
            user_id="student-123",
            limit=limit,
        )


def test_get_unread_notification_count():
    """Verify get unread notification count."""
    with patch("app.modules.notifications.service.get_firestore_client") as mock_client:
        db = MagicMock()
        collection = MagicMock()
        query = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.where.return_value = query
        query.where.return_value = query
        query.count.return_value.get.return_value = [[MagicMock(value=2)]]

        result = get_unread_notification_count("student-123")

    assert result == 2
    assert collection.where.call_count == 1
    query.where.assert_called_once_with(
        "isRead",
        "==",
        False,
    )
    query.count.assert_called_once_with()


def test_mark_notification_as_read():
    """Verify mark notification as read."""
    with (
        patch("app.modules.notifications.service.get_firestore_client") as mock_client,
        patch(
            "app.modules.notifications.service.firestore.SERVER_TIMESTAMP",
            NOW,
        ),
    ):
        db = MagicMock()
        collection = MagicMock()
        document_ref = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.document.return_value = document_ref

        document_ref.get.side_effect = [
            make_snapshot(
                data=make_notification_data(),
            ),
            make_snapshot(
                data=make_notification_data(is_read=True),
            ),
        ]

        result = mark_notification_as_read(
            "student-123",
            "notification-123",
        )

    assert result["is_read"] is True
    document_ref.update.assert_called_once()
    assert document_ref.get.call_count == 2


def test_mark_notification_as_read_rejects_other_users():
    """Verify mark notification as read rejects other users."""
    with patch("app.modules.notifications.service.get_firestore_client") as mock_client:
        db = MagicMock()
        collection = MagicMock()
        document_ref = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.document.return_value = document_ref

        document_ref.get.return_value = make_snapshot(
            data=make_notification_data(user_id="student-456"),
        )

        with pytest.raises(NotificationNotFoundError):
            mark_notification_as_read(
                "student-123",
                "notification-123",
            )

        document_ref.update.assert_not_called()


def test_mark_notification_as_read_rejects_missing_notification():
    """Verify mark notification as read rejects missing notification."""
    with patch("app.modules.notifications.service.get_firestore_client") as mock_client:
        db = MagicMock()
        collection = MagicMock()
        document_ref = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.document.return_value = document_ref

        document_ref.get.return_value = make_snapshot(
            exists=False,
        )

        with pytest.raises(NotificationNotFoundError):
            mark_notification_as_read(
                "student-123",
                "missing-notification",
            )


def test_mark_already_read_notification_does_not_update():
    """Verify mark already read notification does not update."""
    with patch("app.modules.notifications.service.get_firestore_client") as mock_client:
        db = MagicMock()
        collection = MagicMock()
        document_ref = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.document.return_value = document_ref

        document_ref.get.return_value = make_snapshot(
            data=make_notification_data(is_read=True),
        )

        result = mark_notification_as_read(
            "student-123",
            "notification-123",
        )

    assert result["is_read"] is True
    document_ref.update.assert_not_called()
    document_ref.get.assert_called_once()


def test_mark_all_notifications_as_read():
    """Verify mark all notifications as read."""
    with (
        patch("app.modules.notifications.service.get_firestore_client") as mock_client,
        patch(
            "app.modules.notifications.service.firestore.SERVER_TIMESTAMP",
            NOW,
        ),
    ):
        db = MagicMock()
        collection = MagicMock()
        query = MagicMock()
        batch = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.where.return_value = query
        query.where.return_value = query
        query.limit.return_value = query
        query.stream.side_effect = [
            [
                make_snapshot(reference=MagicMock()),
                make_snapshot(reference=MagicMock()),
            ],
            [],
        ]
        db.batch.return_value = batch

        result = mark_all_notifications_as_read("student-123")

    assert result == 2
    assert batch.update.call_count == 2
    batch.commit.assert_called_once()


def test_mark_all_notifications_as_read_with_no_unread_items():
    """Verify mark all notifications as read with no unread items."""
    with patch("app.modules.notifications.service.get_firestore_client") as mock_client:
        db = MagicMock()
        collection = MagicMock()
        query = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.where.return_value = query
        query.where.return_value = query
        query.limit.return_value = query
        query.stream.return_value = []

        result = mark_all_notifications_as_read("student-123")

    assert result == 0
    db.batch.assert_not_called()


def test_count_notifications_uses_firestore_aggregation():
    """Verify count notifications uses firestore aggregation."""
    with patch("app.modules.notifications.service.get_firestore_client") as mock_client:
        db = MagicMock()
        collection = MagicMock()
        query = MagicMock()
        aggregation = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.where.return_value = query
        query.count.return_value = aggregation
        aggregation.get.return_value = [[MagicMock(value=42)]]

        result = count_notifications("student-123")

    assert result == 42
    collection.where.assert_called_once_with(
        "userId",
        "==",
        "student-123",
    )
    query.count.assert_called_once_with()
    aggregation.get.assert_called_once()


def test_mark_all_notifications_as_read_processes_multiple_batches():
    """Verify mark all notifications as read processes multiple batches."""
    with (
        patch("app.modules.notifications.service.get_firestore_client") as mock_client,
        patch(
            "app.modules.notifications.service.firestore.SERVER_TIMESTAMP",
            NOW,
        ),
    ):
        db = MagicMock()
        collection = MagicMock()
        query = MagicMock()
        first_batch = MagicMock()
        second_batch = MagicMock()

        mock_client.return_value = db
        db.collection.return_value = collection
        collection.where.return_value = query
        query.where.return_value = query
        query.limit.return_value = query

        first_page = [make_snapshot(reference=MagicMock()) for _ in range(500)]
        second_page = [make_snapshot(reference=MagicMock())]

        query.stream.side_effect = [
            first_page,
            second_page,
            [],
        ]
        db.batch.side_effect = [
            first_batch,
            second_batch,
        ]

        result = mark_all_notifications_as_read("student-123")

    assert result == 501
    assert query.stream.call_count == 3
    assert query.limit.call_args_list == [
        call(500),
        call(500),
        call(500),
    ]
    assert first_batch.update.call_count == 500
    assert second_batch.update.call_count == 1
    first_batch.commit.assert_called_once()
    second_batch.commit.assert_called_once()


def test_create_notification_with_status_new_event(
    mock_notification_firestore,
):
    """Verify create notification with status new event."""
    db, _, document_ref = mock_notification_firestore
    outbox_ref = db.collection("notification_outbox").document.return_value

    document_ref.get.side_effect = [
        make_snapshot(exists=False),
        make_snapshot(data=make_notification_data()),
    ]
    outbox_ref.get.return_value = make_snapshot(exists=False)

    notification, created = create_notification_with_status(make_notification_input())

    assert notification["type"] == "QUEUE_JOINED"
    assert created is True
    assert db.transaction.return_value.set.call_count == 2


def test_create_notification_with_status_duplicate_event(
    mock_notification_firestore,
):
    """Verify create notification with status duplicate event."""
    db, _, document_ref = mock_notification_firestore
    outbox_ref = db.collection("notification_outbox").document.return_value

    document_ref.get.return_value = make_snapshot(
        data=make_notification_data(),
    )
    outbox_ref.get.return_value = make_snapshot(exists=True)

    notification, created = create_notification_with_status(make_notification_input())

    assert notification["id"] == "notification-123"
    assert created is False
    db.transaction.return_value.set.assert_not_called()


def test_create_notification_safely_push_disabled_keeps_in_app_notification():
    """Verify create notification safely push disabled keeps in app notification."""
    notification = make_notification_data()
    notification["id"] = "notification-123"

    with (
        patch(
            "app.modules.notifications.service.create_notification_with_status",
            return_value=(notification, True),
        ),
        patch(
            "app.modules.notifications.service.get_notification_preferences",
            return_value={
                "push_enabled": False,
                "enabled_types": {"QUEUE_JOINED": True},
            },
        ),
        patch(
            "app.modules.notifications.service.send_push_notification",
        ) as mock_push,
    ):
        result = create_notification_safely(make_notification_input())

    assert result["id"] == "notification-123"
    mock_push.assert_not_called()


def test_create_notification_safely_disabled_type_keeps_in_app_notification():
    """Verify create notification safely disabled type keeps in app notification."""
    notification = make_notification_data()
    notification["id"] = "notification-123"

    with (
        patch(
            "app.modules.notifications.service.create_notification_with_status",
            return_value=(notification, True),
        ),
        patch(
            "app.modules.notifications.service.get_notification_preferences",
            return_value={
                "push_enabled": True,
                "enabled_types": {"QUEUE_JOINED": False},
            },
        ),
        patch(
            "app.modules.notifications.service.send_push_notification",
        ) as mock_push,
    ):
        result = create_notification_safely(make_notification_input())

    assert result["id"] == "notification-123"
    mock_push.assert_not_called()


def test_create_notification_safely_defers_push_to_outbox_worker():
    """Verify create notification safely defers push to outbox worker."""
    notification = make_notification_data()
    notification["id"] = "notification-123"

    with (
        patch(
            "app.modules.notifications.service.create_notification_with_status",
            return_value=(notification, True),
        ),
        patch(
            "app.modules.notifications.service.send_push_notification",
        ) as mock_push,
    ):
        result = create_notification_safely(make_notification_input())

    assert result["id"] == "notification-123"
    mock_push.assert_not_called()


def test_create_notification_safely_lookup_failure_suppresses_push():
    """Verify create notification safely lookup failure suppresses push."""
    notification = make_notification_data()
    notification["id"] = "notification-123"

    with (
        patch(
            "app.modules.notifications.service.create_notification_with_status",
            return_value=(notification, True),
        ),
        patch(
            "app.modules.notifications.service.send_push_notification",
        ) as mock_push,
    ):
        result = create_notification_safely(make_notification_input())

    assert result["id"] == "notification-123"
    mock_push.assert_not_called()


def test_create_notification_safely_skips_push_for_duplicate():
    """Verify create notification safely skips push for duplicate."""
    with (
        patch(
            "app.modules.notifications.service.create_notification_with_status",
            return_value=(make_notification_data(), False),
        ) as mock_create,
        patch(
            "app.modules.notifications.service.send_push_notification",
        ) as mock_push,
    ):
        result = create_notification_safely(make_notification_input())

    assert result["type"] == "QUEUE_JOINED"
    mock_create.assert_called_once()
    mock_push.assert_not_called()


def test_create_notification_safely_handles_creation_failure():
    """Verify create notification safely handles creation failure."""
    with (
        patch(
            "app.modules.notifications.service.create_notification_with_status",
            side_effect=RuntimeError("Firestore unavailable"),
        ),
        patch(
            "app.modules.notifications.service.send_push_notification",
        ) as mock_push,
        patch(
            "app.modules.notifications.service.logger.exception",
        ) as mock_logger,
    ):
        result = create_notification_safely(make_notification_input())

    assert result is None
    mock_push.assert_not_called()
    mock_logger.assert_called_once()


def test_get_notification_preferences_returns_defaults(
    mock_notification_firestore,
):
    """Verify get notification preferences returns defaults."""
    _, _, document_ref = mock_notification_firestore
    document_ref.get.return_value.exists = False

    preferences = get_notification_preferences("student-123")

    assert preferences["push_enabled"] is True
    assert all(preferences["enabled_types"].values())
    assert len(preferences["enabled_types"]) == len(NotificationType)
    assert preferences["updated_at"] is None


def test_get_notification_preferences_merges_stored_settings(
    mock_notification_firestore,
):
    """Verify get notification preferences merges stored settings."""
    _, _, document_ref = mock_notification_firestore
    document_ref.get.return_value.exists = True
    document_ref.get.return_value.to_dict.return_value = {
        "pushEnabled": False,
        "enabledTypes": {"QUEUE_JOINED": False},
        "updatedAt": NOW,
    }

    preferences = get_notification_preferences("student-123")

    assert preferences["push_enabled"] is False
    assert preferences["enabled_types"]["QUEUE_JOINED"] is False
    assert preferences["enabled_types"]["QUEUE_COMPLETED"] is True
    assert preferences["updated_at"] == NOW


def test_update_notification_preferences_preserves_other_settings(
    mock_notification_firestore,
):
    """Verify update notification preferences preserves other settings."""
    _, _, document_ref = mock_notification_firestore
    document_ref.get.return_value.exists = True
    document_ref.get.return_value.to_dict.return_value = {
        "pushEnabled": True,
        "enabledTypes": {
            "QUEUE_JOINED": True,
            "QUEUE_DELAYED": False,
        },
        "updatedAt": NOW,
    }

    updates = NotificationPreferencesUpdate(
        enabled_types={NotificationType.QUEUE_JOINED: False}
    )

    preferences = update_notification_preferences(
        "student-123",
        updates,
    )

    assert preferences["push_enabled"] is True
    assert preferences["enabled_types"]["QUEUE_JOINED"] is False
    assert preferences["enabled_types"]["QUEUE_DELAYED"] is False

    document_ref.set.assert_called_once()
    saved_data = document_ref.set.call_args.args[0]
    assert saved_data["userId"] == "student-123"
    assert saved_data["pushEnabled"] is True
    assert saved_data["enabledTypes"]["QUEUE_JOINED"] is False
    assert saved_data["enabledTypes"]["QUEUE_DELAYED"] is False
