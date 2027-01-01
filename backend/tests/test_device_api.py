"""Provide test device api functionality and tests."""

from functools import partial
from unittest.mock import patch

import pytest

from api_test_support import user_profile_patch
from app.main import app
from app.core.device_tokens import DeviceTokenEncryptionError
from app.modules.notifications.service import DeviceNotFoundError


TEST_USER = {
    "uid": "device-test-user",
    "email": "device@example.com",
    "email_verified": True,
}
AUTH_TEST_APPLICATION = app

DEVICE_RESPONSE = {
    "device_id": "hashed-device-token-123",
    "platform": "ANDROID",
    "is_active": True,
}

DEVICE_TOKEN = "test-fcm-token-do-not-expose"


@pytest.fixture(autouse=True)
def enable_fcm_for_device_tests(monkeypatch):
    """Enable the mocked FCM integration for this test module."""
    monkeypatch.setattr("app.core.config.settings.FCM_ENABLED", True)


authenticate_profile = partial(
    user_profile_patch,
    TEST_USER,
    "STUDENT",
    campus_id="campus-123",
    include_campus_id=True,
)


def auth_headers():
    """Perform the auth headers operation."""
    return {"Authorization": "Bearer valid-test-token"}


def test_register_device(authenticated_client):
    """Verify register device."""
    with (
        authenticate_profile(),
        patch(
            "app.api.v1.notifications.register_device",
            return_value=DEVICE_RESPONSE,
        ) as mock_register,
    ):
        response = authenticated_client.post(
            "/api/v1/notifications/devices",
            json={
                "token": DEVICE_TOKEN,
                "platform": "ANDROID",
            },
            headers=auth_headers(),
        )

    assert response.status_code == 201
    assert response.json() == DEVICE_RESPONSE
    assert DEVICE_TOKEN not in response.text

    mock_register.assert_called_once()
    args = mock_register.call_args.kwargs
    assert args["user_id"] == TEST_USER["uid"]
    assert args["device_data"].token == DEVICE_TOKEN
    assert args["device_data"].platform.value == "ANDROID"


def test_register_device_returns_disabled_when_fcm_is_off(
    authenticated_client,
    monkeypatch,
):
    """Verify register device returns disabled when fcm is off."""
    monkeypatch.setattr("app.core.config.settings.FCM_ENABLED", False)
    with authenticate_profile():
        response = authenticated_client.post(
            "/api/v1/notifications/devices",
            json={"token": DEVICE_TOKEN, "platform": "ANDROID"},
            headers=auth_headers(),
        )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "FCM_DISABLED"
    assert DEVICE_TOKEN not in response.text


def test_register_device_returns_409_for_token_owned_by_another_user(
    authenticated_client,
):
    """Verify register device returns 409 for token owned by another user."""
    with (
        authenticate_profile(),
        patch(
            "app.api.v1.notifications.register_device",
            side_effect=ValueError("This device token is already registered."),
        ),
    ):
        response = authenticated_client.post(
            "/api/v1/notifications/devices",
            json={
                "token": DEVICE_TOKEN,
                "platform": "ANDROID",
            },
            headers=auth_headers(),
        )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == ("DEVICE_TOKEN_ALREADY_REGISTERED")


def test_register_device_returns_503_when_token_encryption_is_unavailable(
    authenticated_client,
):
    """Verify register device returns 503 when token encryption is unavailable."""
    with (
        authenticate_profile(),
        patch(
            "app.api.v1.notifications.register_device",
            side_effect=DeviceTokenEncryptionError("Encryption key is missing."),
        ),
    ):
        response = authenticated_client.post(
            "/api/v1/notifications/devices",
            json={
                "token": DEVICE_TOKEN,
                "platform": "ANDROID",
            },
            headers=auth_headers(),
        )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "DEVICE_TOKEN_STORAGE_UNAVAILABLE"
    assert DEVICE_TOKEN not in response.text


def test_list_my_devices(authenticated_client):
    """Verify list my devices."""
    devices = [
        DEVICE_RESPONSE,
        {
            "device_id": "hashed-device-token-456",
            "platform": "WEB",
            "is_active": True,
        },
    ]

    with (
        authenticate_profile(),
        patch(
            "app.api.v1.notifications.list_user_devices",
            return_value=devices,
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/notifications/devices",
            headers=auth_headers(),
        )

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert len(response.json()["items"]) == 2

    mock_list.assert_called_once_with(TEST_USER["uid"])


def test_list_devices_does_not_expose_tokens(authenticated_client):
    """Verify list devices does not expose tokens."""
    with (
        authenticate_profile(),
        patch(
            "app.api.v1.notifications.list_user_devices",
            return_value=[DEVICE_RESPONSE],
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/notifications/devices",
            headers=auth_headers(),
        )

    assert response.status_code == 200
    assert "token" not in response.json()["items"][0]
    assert DEVICE_TOKEN not in response.text


def test_delete_my_device(authenticated_client):
    """Verify delete my device."""
    with (
        authenticate_profile(),
        patch(
            "app.api.v1.notifications.remove_device",
        ) as mock_remove,
    ):
        response = authenticated_client.delete(
            "/api/v1/notifications/devices/device-123",
            headers=auth_headers(),
        )

    assert response.status_code == 200
    assert response.json() == {"message": "Device removed successfully."}

    mock_remove.assert_called_once_with(
        user_id=TEST_USER["uid"],
        device_id="device-123",
    )


def test_delete_device_returns_404_when_not_owned(authenticated_client):
    """Verify delete device returns 404 when not owned."""
    with (
        authenticate_profile(),
        patch(
            "app.api.v1.notifications.remove_device",
            side_effect=DeviceNotFoundError(),
        ),
    ):
        response = authenticated_client.delete(
            "/api/v1/notifications/devices/other-users-device",
            headers=auth_headers(),
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "DEVICE_NOT_FOUND"


def test_device_endpoints_require_authentication(authenticated_client):
    """Verify device endpoints require authentication."""
    response = authenticated_client.get(
        "/api/v1/notifications/devices",
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "MISSING_TOKEN"


def test_device_endpoints_require_active_profile(authenticated_client):
    """Verify device endpoints require active profile."""
    with (
        authenticate_profile(status="SUSPENDED"),
        patch(
            "app.api.v1.notifications.list_user_devices",
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/notifications/devices",
            headers=auth_headers(),
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"
    mock_list.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {"token": "", "platform": "ANDROID"},
        {"token": DEVICE_TOKEN, "platform": "INVALID"},
        {"token": DEVICE_TOKEN},
        {"token": DEVICE_TOKEN, "platform": "ANDROID", "user_id": "other-user"},
    ],
)
def test_register_device_rejects_invalid_payload(
    authenticated_client,
    payload,
):
    """Verify register device rejects invalid payload."""
    with authenticate_profile():
        response = authenticated_client.post(
            "/api/v1/notifications/devices",
            json=payload,
            headers=auth_headers(),
        )

    assert response.status_code == 422
