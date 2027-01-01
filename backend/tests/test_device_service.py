"""Provide test device service functionality and tests."""

import hashlib
from unittest.mock import MagicMock, patch

import pytest
from firebase_admin import firestore
from google.api_core.exceptions import AlreadyExists

from app.core.config import settings
from app.core.device_tokens import decrypt_device_token
from app.modules.notifications.schemas import (
    DevicePlatform,
    DeviceRegisterRequest,
)
from app.modules.notifications.service import (
    DeviceNotFoundError,
    _device_document_id,
    list_user_devices,
    register_device,
    remove_device,
    serialize_device,
)


NOW = "2026-11-29T12:00:00+00:00"


def make_snapshot(
    exists=True,
    data=None,
    document_id="device-123",
):
    """Perform the make snapshot operation."""
    snapshot = MagicMock()
    snapshot.exists = exists
    snapshot.id = document_id
    snapshot.to_dict.return_value = data or {}
    return snapshot


def make_device_input(
    token="valid-fcm-token",
    platform=DevicePlatform.ANDROID,
):
    """Perform the make device input operation."""
    return DeviceRegisterRequest(
        token=token,
        platform=platform,
    )


@pytest.fixture
def mock_device_firestore(monkeypatch):
    """Perform the mock device firestore operation."""
    monkeypatch.setattr(settings, "FCM_ENABLED", True)
    monkeypatch.setattr(
        settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "test-device-encryption-key-with-at-least-32-bytes",
    )
    db = MagicMock()
    collection = MagicMock()
    document_ref = MagicMock()

    db.collection.return_value = collection
    collection.document.return_value = document_ref

    with (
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


def test_device_document_id_is_deterministic():
    """Verify device document id is deterministic."""
    token = "valid-fcm-token"

    expected = hashlib.sha256(token.encode("utf-8")).hexdigest()

    assert _device_document_id(token) == expected
    assert _device_document_id(token) == _device_document_id(token)
    assert len(_device_document_id(token)) == 64


def test_serialize_device_does_not_expose_token():
    """Verify serialize device does not expose token."""
    result = serialize_device(
        "device-123",
        {
            "token": "secret-fcm-token",
            "platform": "ANDROID",
            "isActive": True,
        },
    )

    assert result == {
        "device_id": "device-123",
        "platform": "ANDROID",
        "is_active": True,
    }
    assert "token" not in result


def test_register_new_device(mock_device_firestore, caplog):
    """Verify register new device."""
    _, collection, document_ref = mock_device_firestore

    document_ref.get.side_effect = [
        make_snapshot(exists=False),
        make_snapshot(
            data={
                "userId": "student-123",
                "encryptedToken": "encrypted-token",
                "platform": "ANDROID",
                "isActive": True,
            },
        ),
    ]

    result = register_device(
        "student-123",
        make_device_input(),
    )

    assert result["platform"] == "ANDROID"
    assert result["is_active"] is True

    document_ref.create.assert_called_once()
    stored_data = document_ref.create.call_args.args[0]

    assert stored_data["userId"] == "student-123"
    assert stored_data["tokenHash"] == _device_document_id("valid-fcm-token")
    assert "token" not in stored_data
    assert decrypt_device_token(stored_data["encryptedToken"]) == "valid-fcm-token"
    assert stored_data["isActive"] is True
    assert stored_data["platform"] == "ANDROID"
    assert "token" not in result
    assert "valid-fcm-token" not in caplog.text

    collection.document.assert_called_once_with(_device_document_id("valid-fcm-token"))


def test_register_existing_device_updates_metadata(
    mock_device_firestore,
):
    """Verify register existing device updates metadata."""
    _, _, document_ref = mock_device_firestore

    document_ref.get.side_effect = [
        make_snapshot(
            data={
                "userId": "student-123",
                "token": "valid-fcm-token",
                "platform": "ANDROID",
                "isActive": False,
            },
        ),
        make_snapshot(
            data={
                "userId": "student-123",
                "token": "valid-fcm-token",
                "platform": "IOS",
                "isActive": True,
            },
        ),
    ]

    result = register_device(
        "student-123",
        make_device_input(platform=DevicePlatform.IOS),
    )

    assert result["platform"] == "IOS"
    assert result["is_active"] is True
    document_ref.update.assert_called_once()
    updated_data = document_ref.update.call_args.args[0]
    assert updated_data["token"] is firestore.DELETE_FIELD
    assert decrypt_device_token(updated_data["encryptedToken"]) == "valid-fcm-token"
    document_ref.create.assert_not_called()


def test_register_device_rejects_another_users_token(
    mock_device_firestore,
):
    """Verify register device rejects another users token."""
    _, _, document_ref = mock_device_firestore

    document_ref.get.return_value = make_snapshot(
        data={
            "userId": "another-student",
            "token": "valid-fcm-token",
            "platform": "ANDROID",
            "isActive": True,
        },
    )

    with pytest.raises(ValueError, match="already registered"):
        register_device(
            "student-123",
            make_device_input(),
        )

    document_ref.create.assert_not_called()
    document_ref.update.assert_not_called()


def test_register_same_user_race_reactivates_device(
    mock_device_firestore,
):
    """Verify register same user race reactivates device."""
    _, _, document_ref = mock_device_firestore

    document_ref.get.side_effect = [
        make_snapshot(exists=False),
        make_snapshot(
            data={
                "userId": "student-123",
                "token": "valid-fcm-token",
                "platform": "ANDROID",
                "isActive": False,
            },
        ),
        make_snapshot(
            data={
                "userId": "student-123",
                "token": "valid-fcm-token",
                "platform": "IOS",
                "isActive": True,
            },
        ),
    ]
    document_ref.create.side_effect = AlreadyExists("Device document already exists.")

    result = register_device(
        "student-123",
        make_device_input(platform=DevicePlatform.IOS),
    )

    assert result["platform"] == "IOS"
    document_ref.update.assert_called_once()
    assert document_ref.update.call_args.args[0]["isActive"] is True


def test_register_other_user_race_rejects_conflict(
    mock_device_firestore,
):
    """Verify register other user race rejects conflict."""
    _, _, document_ref = mock_device_firestore

    document_ref.get.side_effect = [
        make_snapshot(exists=False),
        make_snapshot(
            data={
                "userId": "another-student",
                "token": "valid-fcm-token",
                "platform": "ANDROID",
                "isActive": True,
            },
        ),
    ]
    document_ref.create.side_effect = AlreadyExists("Device document already exists.")

    with pytest.raises(ValueError, match="already registered"):
        register_device(
            "student-123",
            make_device_input(),
        )

    document_ref.update.assert_not_called()


def test_register_device_fails_when_creation_cannot_be_verified(
    mock_device_firestore,
):
    """Verify register device fails when creation cannot be verified."""
    _, _, document_ref = mock_device_firestore

    document_ref.get.side_effect = [
        make_snapshot(exists=False),
        make_snapshot(exists=False),
    ]

    with pytest.raises(RuntimeError, match="could not be verified"):
        register_device(
            "student-123",
            make_device_input(),
        )


def test_list_user_devices(mock_device_firestore):
    """Verify list user devices."""
    _, collection, _ = mock_device_firestore

    query = MagicMock()
    collection.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query

    query.stream.return_value = [
        make_snapshot(
            data={
                "userId": "student-123",
                "token": "secret-token",
                "platform": "ANDROID",
                "isActive": True,
            },
            document_id="device-1",
        ),
        make_snapshot(
            data={
                "userId": "student-123",
                "token": "another-secret-token",
                "platform": "WEB",
                "isActive": False,
            },
            document_id="device-2",
        ),
    ]

    result = list_user_devices("student-123")

    assert len(result) == 2
    assert result[0]["device_id"] == "device-1"
    assert result[1]["is_active"] is False
    assert all("token" not in device for device in result)

    collection.where.assert_called_once_with(
        "userId",
        "==",
        "student-123",
    )


def test_remove_device_when_owned(mock_device_firestore):
    """Verify remove device when owned."""
    _, _, document_ref = mock_device_firestore

    document_ref.get.return_value = make_snapshot(
        data={"userId": "student-123"},
    )

    assert remove_device("student-123", "device-123") is None
    document_ref.delete.assert_called_once()


@pytest.mark.parametrize(
    "snapshot",
    [
        make_snapshot(exists=False),
        make_snapshot(
            data={"userId": "another-student"},
        ),
    ],
)
def test_remove_device_rejects_missing_or_unowned_device(
    mock_device_firestore,
    snapshot,
):
    """Verify remove device rejects missing or unowned device."""
    _, _, document_ref = mock_device_firestore
    document_ref.get.return_value = snapshot

    with pytest.raises(DeviceNotFoundError):
        remove_device("student-123", "device-123")

    document_ref.delete.assert_not_called()
