import pytest
from pydantic import ValidationError

from app.modules.notifications.schemas import (
    NotificationCreate,
    NotificationType,
    NotificationPreferencesUpdate,
    NotificationPreferencesResponse,
)


def test_valid_notification_creation():
    notification = NotificationCreate(
        user_id="student-123",
        type=NotificationType.QUEUE_JOINED,
        title="Queue joined",
        body="You have successfully joined the queue.",
        event_key="entry-123-joined",
    )

    assert notification.user_id == "student-123"
    assert notification.type == NotificationType.QUEUE_JOINED
    assert notification.data == {}


def test_notification_rejects_empty_user_id():
    with pytest.raises(ValidationError):
        NotificationCreate(
            user_id="",
            type=NotificationType.SYSTEM,
            title="Notice",
            body="System notice",
            event_key="event-1",
        )


def test_notification_rejects_invalid_type():
    with pytest.raises(ValidationError):
        NotificationCreate(
            user_id="student-123",
            type="INVALID_TYPE",
            title="Notice",
            body="System notice",
            event_key="event-1",
        )


def test_notification_rejects_extra_fields():
    with pytest.raises(ValidationError):
        NotificationCreate(
            user_id="student-123",
            type=NotificationType.SYSTEM,
            title="Notice",
            body="System notice",
            event_key="event-1",
            unknown_field="not allowed",
        )


def test_notification_rejects_empty_event_key():
    with pytest.raises(ValidationError):
        NotificationCreate(
            user_id="student-123",
            type=NotificationType.SYSTEM,
            title="Notice",
            body="System notice",
            event_key="",
        )


def test_notification_rejects_long_title():
    with pytest.raises(ValidationError):
        NotificationCreate(
            user_id="student-123",
            type=NotificationType.SYSTEM,
            title="A" * 151,
            body="System notice",
            event_key="event-1",
        )


def test_notification_accepts_data_payload():
    notification = NotificationCreate(
        user_id="student-123",
        type=NotificationType.QUEUE_SERVING,
        title="Your turn",
        body="Your token is now being served.",
        event_key="entry-123-serving",
        data={
            "queue_id": "queue-123",
            "token_number": 7,
        },
    )

    assert notification.data["queue_id"] == "queue-123"
    assert notification.data["token_number"] == 7



def test_notification_preferences_update_accepts_push_setting():
    preferences = NotificationPreferencesUpdate(push_enabled=False)

    assert preferences.push_enabled is False
    assert preferences.enabled_types is None


def test_notification_preferences_update_accepts_type_settings():
    preferences = NotificationPreferencesUpdate(
        enabled_types={
            NotificationType.QUEUE_JOINED: False,
            NotificationType.QUEUE_DELAYED: True,
        }
    )

    assert preferences.enabled_types is not None
    assert preferences.enabled_types[NotificationType.QUEUE_JOINED] is False
    assert preferences.enabled_types[NotificationType.QUEUE_DELAYED] is True


def test_notification_preferences_update_rejects_empty_payload():
    with pytest.raises(ValidationError):
        NotificationPreferencesUpdate()


def test_notification_preferences_update_rejects_null_values():
    with pytest.raises(ValidationError):
        NotificationPreferencesUpdate(push_enabled=None)


def test_notification_preferences_update_rejects_invalid_type():
    with pytest.raises(ValidationError):
        NotificationPreferencesUpdate(
            enabled_types={"INVALID_TYPE": True}
        )


def test_notification_preferences_response():
    response = NotificationPreferencesResponse(
        push_enabled=True,
        enabled_types={
            notification_type: True
            for notification_type in NotificationType
        },
    )

    assert response.push_enabled is True
    assert len(response.enabled_types) == len(NotificationType)
    assert response.updated_at is None
