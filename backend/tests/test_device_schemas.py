"""Provide test device schemas functionality and tests."""

import pytest
from pydantic import ValidationError

from app.modules.notifications.schemas import (
    DeviceDeleteResponse,
    DeviceListResponse,
    DevicePlatform,
    DeviceRegisterRequest,
    DeviceResponse,
)


@pytest.mark.parametrize(
    "platform",
    [
        DevicePlatform.ANDROID,
        DevicePlatform.IOS,
        DevicePlatform.WEB,
    ],
)
def test_device_register_accepts_supported_platforms(platform):
    """Verify device register accepts supported platforms."""
    request = DeviceRegisterRequest(
        token="valid-fcm-registration-token",
        platform=platform,
    )

    assert request.platform == platform
    assert request.token == "valid-fcm-registration-token"


def test_device_register_rejects_empty_token():
    """Verify device register rejects empty token."""
    with pytest.raises(ValidationError):
        DeviceRegisterRequest(
            token="",
            platform=DevicePlatform.ANDROID,
        )


def test_device_register_rejects_invalid_platform():
    """Verify device register rejects invalid platform."""
    with pytest.raises(ValidationError):
        DeviceRegisterRequest(
            token="valid-fcm-registration-token",
            platform="WINDOWS",
        )


def test_device_register_rejects_extra_fields():
    """Verify device register rejects extra fields."""
    with pytest.raises(ValidationError):
        DeviceRegisterRequest(
            token="valid-fcm-registration-token",
            platform=DevicePlatform.ANDROID,
            user_id="someone-else",
        )


def test_device_register_rejects_oversized_token():
    """Verify device register rejects oversized token."""
    with pytest.raises(ValidationError):
        DeviceRegisterRequest(
            token="x" * 4097,
            platform=DevicePlatform.WEB,
        )


def test_device_response_schema():
    """Verify device response schema."""
    response = DeviceResponse(
        device_id="device-hash",
        platform=DevicePlatform.ANDROID,
        is_active=True,
    )

    assert response.device_id == "device-hash"
    assert response.is_active is True


def test_device_list_response_schema():
    """Verify device list response schema."""
    response = DeviceListResponse(
        items=[
            DeviceResponse(
                device_id="device-hash",
                platform=DevicePlatform.IOS,
                is_active=True,
            )
        ],
        total=1,
    )

    assert response.total == 1
    assert len(response.items) == 1


def test_device_delete_response_schema():
    """Verify device delete response schema."""
    response = DeviceDeleteResponse(message="Device removed.")

    assert response.message == "Device removed."


def test_device_list_rejects_negative_total():
    """Verify device list rejects negative total."""
    with pytest.raises(ValidationError):
        DeviceListResponse(items=[], total=-1)
