"""Provide test fcm service functionality and tests."""

from unittest.mock import MagicMock, patch

import pytest
from firebase_admin import messaging
from firebase_admin.exceptions import FirebaseError

from app.core.config import settings
from app.core.device_tokens import encrypt_device_token
from app.modules.notifications.service import send_push_notification


def make_device(device_id, token):
    """Perform the make device operation."""
    device = MagicMock()
    device.id = device_id
    device.to_dict.return_value = {"token": token}
    return device


@pytest.fixture(autouse=True)
def enable_fcm(monkeypatch):
    """Perform the enable fcm operation."""
    monkeypatch.setattr(settings, "FCM_ENABLED", True)


@pytest.fixture(name="mock_fcm_firestore")
def _mock_fcm_firestore_fixture():
    """Perform the mock fcm firestore operation."""
    db = MagicMock()
    collection = MagicMock()
    query = MagicMock()
    document_ref = MagicMock()

    db.collection.return_value = collection
    collection.where.return_value = query
    query.where.return_value = query
    query.stream.return_value = []
    collection.document.return_value = document_ref

    with patch(
        "app.modules.notifications.service.get_firestore_client",
        return_value=db,
    ):
        yield db, collection, query, document_ref


def test_delivery_tracking_success_records_attempted_and_sent(mock_fcm_firestore):
    """Verify delivery tracking success records attempted and sent."""
    _, _, query, document_ref = mock_fcm_firestore
    query.stream.return_value = [
        make_device("device-1", "token-1"),
    ]

    with (
        patch(
            "app.modules.notifications.service.get_firebase_app",
            return_value="firebase-app",
        ),
        patch(
            "app.modules.notifications.service.messaging.send",
            return_value="message-id",
        ),
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Your turn is approaching.",
            notification_id="notification-123",
            notification_type="QUEUE_SERVING",
        )

    assert result["sent"] == 1
    assert document_ref.set.call_count >= 2
    statuses = [call.args[0]["status"] for call in document_ref.set.call_args_list]
    assert statuses == ["ATTEMPTED", "SENT"]
    for call in document_ref.set.call_args_list:
        assert "token-1" not in str(call.args[0])


def test_delivery_tracking_failure_records_stable_failure_code(
    mock_fcm_firestore,
):
    """Verify delivery tracking failure records stable failure code."""
    _, _, query, document_ref = mock_fcm_firestore
    query.stream.return_value = [
        make_device("device-1", "secret-token"),
    ]

    with (
        patch(
            "app.modules.notifications.service.get_firebase_app",
            return_value="firebase-app",
        ),
        patch(
            "app.modules.notifications.service.messaging.send",
            side_effect=FirebaseError(
                "internal",
                "Sensitive diagnostic text",
            ),
        ),
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Your turn is approaching.",
            notification_id="notification-123",
            notification_type="QUEUE_SERVING",
        )

    assert result == {
        "attempted": 1,
        "sent": 0,
        "failed": 1,
        "deactivated": 0,
    }
    records = [call.args[0] for call in document_ref.set.call_args_list]
    assert [record["status"] for record in records] == [
        "ATTEMPTED",
        "FAILED",
    ]
    assert records[-1]["failureCode"] == "FIREBASE_ERROR"
    assert "Sensitive diagnostic text" not in str(records)
    assert "secret-token" not in str(records)


def test_delivery_tracking_failure_does_not_interrupt_fcm_delivery(
    mock_fcm_firestore,
):
    """Verify delivery tracking failure does not interrupt fcm delivery."""
    _, _, query, document_ref = mock_fcm_firestore
    query.stream.return_value = [
        make_device("device-1", "token-1"),
    ]
    document_ref.set.side_effect = RuntimeError("Tracking storage unavailable")

    with (
        patch(
            "app.modules.notifications.service.get_firebase_app",
            return_value="firebase-app",
        ),
        patch(
            "app.modules.notifications.service.messaging.send",
            return_value="message-id",
        ) as mock_send,
        patch(
            "app.modules.notifications.service.logger.exception",
        ),
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Your turn is approaching.",
            notification_id="notification-123",
            notification_type="QUEUE_SERVING",
        )

    assert result == {
        "attempted": 1,
        "sent": 1,
        "failed": 0,
        "deactivated": 0,
    }
    mock_send.assert_called_once()


def test_send_push_notification_success(mock_fcm_firestore):
    """Verify send push notification success."""
    _, _, query, _ = mock_fcm_firestore
    query.stream.return_value = [
        make_device("device-1", "token-1"),
    ]

    with (
        patch(
            "app.modules.notifications.service.get_firebase_app",
            return_value="firebase-app",
        ),
        patch(
            "app.modules.notifications.service.messaging.send",
            return_value="message-id",
        ) as mock_send,
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Your turn is approaching.",
            {"queue_id": "queue-1", "position": 2},
        )

    assert result == {
        "attempted": 1,
        "sent": 1,
        "failed": 0,
        "deactivated": 0,
    }

    message = mock_send.call_args.args[0]
    assert message.token == "token-1"
    assert message.notification.title == "Queue Update"
    assert message.notification.body == "Your turn is approaching."
    assert message.data == {
        "queue_id": "queue-1",
        "position": "2",
    }
    mock_send.assert_called_once()


def test_fcm_disabled_does_not_query_devices_or_initialize_provider(
    monkeypatch,
):
    """Verify fcm disabled does not query devices or initialize provider."""
    monkeypatch.setattr(settings, "FCM_ENABLED", False)
    with (
        patch(
            "app.modules.notifications.service.get_firestore_client",
            side_effect=AssertionError(
                "FCM-disabled delivery must not access Firestore."
            ),
        ) as firestore_client,
        patch(
            "app.modules.notifications.service.get_firebase_app",
            side_effect=AssertionError(
                "FCM-disabled delivery must not initialize Firebase."
            ),
        ) as firebase_app,
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Your queue status changed.",
        )

    assert result == {
        "attempted": 0,
        "sent": 0,
        "failed": 0,
        "deactivated": 0,
    }
    firestore_client.assert_not_called()
    firebase_app.assert_not_called()


def test_send_push_notification_decrypts_stored_device_token(
    mock_fcm_firestore,
    monkeypatch,
):
    """Verify send push notification decrypts stored device token."""
    _, _, query, _ = mock_fcm_firestore
    raw_token = "encrypted-fcm-test-token"
    monkeypatch.setattr(
        settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "test-device-encryption-key-with-at-least-32-bytes",
    )
    device = make_device("device-1", raw_token)
    device.to_dict.return_value = {
        "encryptedToken": encrypt_device_token(raw_token, settings),
    }
    query.stream.return_value = [device]

    with (
        patch(
            "app.modules.notifications.service.get_firebase_app",
            return_value="firebase-app",
        ),
        patch(
            "app.modules.notifications.service.messaging.send",
            return_value="message-id",
        ) as mock_send,
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Your turn is approaching.",
        )

    assert result["sent"] == 1
    assert mock_send.call_args.args[0].token == raw_token


def test_retry_skips_device_already_marked_sent(mock_fcm_firestore):
    """Verify retry skips device already marked sent."""
    _, _, query, _ = mock_fcm_firestore
    query.stream.return_value = [
        make_device("device-1", "private-token"),
    ]

    with (
        patch(
            "app.modules.notifications.service._delivery_was_sent",
            return_value=True,
        ),
        patch(
            "app.modules.notifications.service.messaging.send",
        ) as mock_send,
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Queue status changed.",
            notification_id="notification-123",
        )

    assert result == {
        "attempted": 0,
        "sent": 0,
        "failed": 0,
        "deactivated": 0,
    }
    mock_send.assert_not_called()


def test_send_push_notification_multiple_devices(mock_fcm_firestore):
    """Verify send push notification multiple devices."""
    _, _, query, _ = mock_fcm_firestore
    query.stream.return_value = [
        make_device("device-1", "token-1"),
        make_device("device-2", "token-2"),
    ]

    with (
        patch(
            "app.modules.notifications.service.get_firebase_app",
            return_value="firebase-app",
        ),
        patch(
            "app.modules.notifications.service.messaging.send",
            side_effect=["message-1", Exception("Delivery failed")],
        ) as mock_send,
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Queue status changed.",
        )

    assert result == {
        "attempted": 2,
        "sent": 1,
        "failed": 1,
        "deactivated": 0,
    }
    assert mock_send.call_count == 2


def test_invalid_token_is_deactivated(mock_fcm_firestore):
    """Verify invalid token is deactivated."""
    _, collection, query, document_ref = mock_fcm_firestore
    query.stream.return_value = [
        make_device("device-1", "invalid-token"),
    ]

    with (
        patch(
            "app.modules.notifications.service.get_firebase_app",
            return_value="firebase-app",
        ),
        patch(
            "app.modules.notifications.service.messaging.send",
            side_effect=messaging.UnregisteredError("Token is unregistered"),
        ),
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Your queue has changed.",
            notification_id="notification-123",
            notification_type="QUEUE_SERVING",
        )

    assert result == {
        "attempted": 1,
        "sent": 0,
        "failed": 1,
        "deactivated": 1,
    }

    collection.document.assert_any_call("device-1")
    document_ref.update.assert_called_once()
    assert document_ref.update.call_args.args[0]["isActive"] is False
    records = [call.args[0] for call in document_ref.set.call_args_list]
    assert [record["status"] for record in records] == [
        "ATTEMPTED",
        "FAILED",
    ]
    assert records[-1]["failureCode"] == "UNREGISTERED"
    assert "invalid-token" not in str(records)


def test_firebase_error_does_not_break_delivery(mock_fcm_firestore):
    """Verify firebase error does not break delivery."""
    _, _, query, _ = mock_fcm_firestore
    query.stream.return_value = [
        make_device("device-1", "token-1"),
    ]

    with (
        patch(
            "app.modules.notifications.service.get_firebase_app",
            return_value="firebase-app",
        ),
        patch(
            "app.modules.notifications.service.messaging.send",
            side_effect=FirebaseError("internal", "Temporary Firebase failure"),
        ),
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Queue status changed.",
        )

    assert result == {
        "attempted": 1,
        "sent": 0,
        "failed": 1,
        "deactivated": 0,
    }


def test_firestore_lookup_failure_returns_zero_counts():
    """Verify firestore lookup failure returns zero counts."""
    with patch(
        "app.modules.notifications.service.get_firestore_client",
        side_effect=RuntimeError("Firestore unavailable"),
    ):
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Queue status changed.",
        )

    assert result == {
        "attempted": 0,
        "sent": 0,
        "failed": 0,
        "deactivated": 0,
    }


def test_device_without_token_is_skipped(mock_fcm_firestore):
    """Verify device without token is skipped."""
    _, _, query, _ = mock_fcm_firestore

    device = MagicMock()
    device.id = "device-1"
    device.to_dict.return_value = {}

    query.stream.return_value = [device]

    with patch("app.modules.notifications.service.messaging.send") as mock_send:
        result = send_push_notification(
            "student-123",
            "Queue Update",
            "Queue status changed.",
        )

    assert result == {
        "attempted": 0,
        "sent": 0,
        "failed": 1,
        "deactivated": 0,
    }
    mock_send.assert_not_called()
