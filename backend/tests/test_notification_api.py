from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core import security


TEST_USER = {
    "uid": "notification-test-user",
    "email": "notification@example.com",
    "email_verified": True,
}

NOTIFICATION_RESPONSE = {
    "id": "notification-123",
    "type": "QUEUE_JOINED",
    "title": "Queue joined",
    "body": "You joined the queue.",
    "data": {"queue_id": "queue-123"},
    "is_read": False,
    "created_at": "2026-11-29T12:00:00Z",
    "read_at": None,
}


@pytest.fixture
def authenticated_client():
    with patch.object(
        security,
        "get_firebase_app",
        return_value=object(),
    ), patch.object(
        security.auth,
        "verify_id_token",
        return_value=TEST_USER,
    ):
        yield TestClient(app)


def make_profile(status="ACTIVE"):
    return {
        "uid": TEST_USER["uid"],
        "role": "STUDENT",
        "status": status,
        "campusId": "campus-123",
    }


def authenticate_profile(status="ACTIVE"):
    return patch(
        "app.core.security.get_user_profile",
        return_value=make_profile(status),
    )


def test_list_my_notifications(authenticated_client):
    with authenticate_profile(), patch(
        "app.api.v1.notifications.list_notifications",
        return_value=[NOTIFICATION_RESPONSE],
    ) as mock_list, patch(
        "app.api.v1.notifications.get_unread_notification_count",
        return_value=3,
    ) as mock_unread, patch(
        "app.api.v1.notifications.count_notifications",
        return_value=42,
    ) as mock_count:
        response = authenticated_client.get(
            "/api/v1/notifications?limit=10",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["total"] == 42
    assert response.json()["unread_count"] == 3
    assert response.json()["items"][0]["id"] == "notification-123"

    mock_list.assert_called_once_with(
        user_id=TEST_USER["uid"],
        limit=10,
    )
    mock_unread.assert_called_once_with(TEST_USER["uid"])
    mock_count.assert_called_once_with(TEST_USER["uid"])


def test_list_notifications_uses_default_limit(authenticated_client):
    with authenticate_profile(), patch(
        "app.api.v1.notifications.list_notifications",
        return_value=[],
    ) as mock_list, patch(
        "app.api.v1.notifications.get_unread_notification_count",
        return_value=0,
    ), patch(
        "app.api.v1.notifications.count_notifications",
        return_value=0,
    ):
        response = authenticated_client.get(
            "/api/v1/notifications",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    mock_list.assert_called_once_with(
        user_id=TEST_USER["uid"],
        limit=20,
    )


@pytest.mark.parametrize("limit", [0, 101])
def test_list_notifications_rejects_invalid_limit(
    authenticated_client,
    limit,
):
    with authenticate_profile():
        response = authenticated_client.get(
            f"/api/v1/notifications?limit={limit}",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 422


def test_get_unread_notification_count(authenticated_client):
    with authenticate_profile(), patch(
        "app.api.v1.notifications.get_unread_notification_count",
        return_value=5,
    ) as mock_unread:
        response = authenticated_client.get(
            "/api/v1/notifications/unread-count",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json() == {"unread_count": 5}
    mock_unread.assert_called_once_with(TEST_USER["uid"])


def test_mark_all_notifications_as_read(authenticated_client):
    with authenticate_profile(), patch(
        "app.api.v1.notifications.mark_all_notifications_as_read",
        return_value=4,
    ) as mock_mark_all:
        response = authenticated_client.patch(
            "/api/v1/notifications/read-all",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json() == {"updated_count": 4}
    mock_mark_all.assert_called_once_with(TEST_USER["uid"])


def test_mark_one_notification_as_read(authenticated_client):
    read_notification = {
        **NOTIFICATION_RESPONSE,
        "is_read": True,
        "read_at": "2026-11-29T12:05:00Z",
    }

    with authenticate_profile(), patch(
        "app.api.v1.notifications.mark_notification_as_read",
        return_value=read_notification,
    ) as mock_mark:
        response = authenticated_client.patch(
            "/api/v1/notifications/notification-123/read",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["is_read"] is True
    mock_mark.assert_called_once_with(
        user_id=TEST_USER["uid"],
        notification_id="notification-123",
    )


def test_mark_notification_returns_404_when_not_owned(
    authenticated_client,
):
    from app.modules.notifications.service import NotificationNotFoundError

    with authenticate_profile(), patch(
        "app.api.v1.notifications.mark_notification_as_read",
        side_effect=NotificationNotFoundError(),
    ):
        response = authenticated_client.patch(
            "/api/v1/notifications/other-users-notification/read",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "NOTIFICATION_NOT_FOUND"


def test_notifications_require_authentication(authenticated_client):
    response = authenticated_client.get(
        "/api/v1/notifications",
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "MISSING_TOKEN"


def test_notifications_require_active_profile(authenticated_client):
    with authenticate_profile(status="SUSPENDED"), patch(
        "app.api.v1.notifications.list_notifications",
    ) as mock_list:
        response = authenticated_client.get(
            "/api/v1/notifications",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"
    mock_list.assert_not_called()



def test_get_my_notification_preferences(authenticated_client):
    expected = {
        "push_enabled": True,
        "enabled_types": {
            "QUEUE_JOINED": True,
            "QUEUE_SERVING": True,
            "QUEUE_COMPLETED": True,
            "QUEUE_CANCELLED": True,
            "QUEUE_APPROACHING": True,
            "QUEUE_DELAYED": True,
            "QUEUE_OVERLOADED": True,
            "SYSTEM": True,
        },
        "updated_at": None,
    }

    with authenticate_profile(), patch(
        "app.api.v1.notifications.get_notification_preferences",
        return_value=expected,
    ) as mock_get:
        response = authenticated_client.get(
            "/api/v1/notifications/preferences",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["push_enabled"] is True
    assert len(response.json()["enabled_types"]) == 8
    mock_get.assert_called_once_with(TEST_USER["uid"])


def test_update_my_notification_preferences(authenticated_client):
    expected = {
        "push_enabled": False,
        "enabled_types": {
            "QUEUE_JOINED": False,
            "QUEUE_SERVING": True,
            "QUEUE_COMPLETED": True,
            "QUEUE_CANCELLED": True,
            "QUEUE_APPROACHING": True,
            "QUEUE_DELAYED": True,
            "QUEUE_OVERLOADED": True,
            "SYSTEM": True,
        },
        "updated_at": None,
    }

    with authenticate_profile(), patch(
        "app.api.v1.notifications.update_notification_preferences",
        return_value=expected,
    ) as mock_update:
        response = authenticated_client.patch(
            "/api/v1/notifications/preferences",
            json={
                "push_enabled": False,
                "enabled_types": {"QUEUE_JOINED": False},
            },
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["push_enabled"] is False
    assert response.json()["enabled_types"]["QUEUE_JOINED"] is False

    mock_update.assert_called_once()
    assert mock_update.call_args.kwargs["user_id"] == TEST_USER["uid"]


def test_update_preferences_rejects_empty_payload(authenticated_client):
    with authenticate_profile():
        response = authenticated_client.patch(
            "/api/v1/notifications/preferences",
            json={},
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 422


def test_preferences_require_authentication(authenticated_client):
    response = authenticated_client.get(
        "/api/v1/notifications/preferences",
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "MISSING_TOKEN"


def test_preferences_require_active_profile(authenticated_client):
    with authenticate_profile(status="SUSPENDED"), patch(
        "app.api.v1.notifications.get_notification_preferences",
    ) as mock_get:
        response = authenticated_client.get(
            "/api/v1/notifications/preferences",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"
    mock_get.assert_not_called()
