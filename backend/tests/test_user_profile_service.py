from unittest.mock import MagicMock, patch

import pytest
from google.api_core.exceptions import AlreadyExists

from app.modules.auth.service import (
    sync_user_profile,
    get_user_profile,
    update_user_profile,
)


@pytest.fixture
def mock_firestore():
    db = MagicMock()
    collection = db.collection.return_value
    user_ref = collection.document.return_value

    with patch(
        "app.modules.auth.service.get_firestore_client",
        return_value=db,
    ):
        yield db, user_ref


def test_sync_creates_new_student_profile(mock_firestore):
    _, user_ref = mock_firestore

    expected_profile = {
        "uid": "test-uid",
        "email": "student@example.com",
        "role": "STUDENT",
        "status": "ACTIVE",
    }

    user_ref.create.return_value = None

    snapshot = MagicMock()
    snapshot.exists = True
    snapshot.to_dict.return_value = expected_profile
    user_ref.get.return_value = snapshot

    result = sync_user_profile({
        "uid": "test-uid",
        "email": "student@example.com",
        "email_verified": True,
    })

    user_ref.create.assert_called_once()
    assert result == expected_profile


def test_sync_does_not_overwrite_existing_profile(mock_firestore):
    _, user_ref = mock_firestore

    existing_profile = {
        "uid": "test-uid",
        "email": "student@example.com",
        "role": "FACULTY",
        "status": "ACTIVE",
    }

    user_ref.create.side_effect = AlreadyExists("Already exists")

    snapshot = MagicMock()
    snapshot.exists = True
    snapshot.to_dict.return_value = existing_profile
    user_ref.get.return_value = snapshot

    result = sync_user_profile({
        "uid": "test-uid",
        "email": "student@example.com",
    })

    user_ref.create.assert_called_once()
    assert result["role"] == "FACULTY"


def test_sync_raises_when_profile_cannot_be_retrieved(mock_firestore):
    _, user_ref = mock_firestore

    user_ref.create.return_value = None

    snapshot = MagicMock()
    snapshot.exists = False
    user_ref.get.return_value = snapshot

    with pytest.raises(RuntimeError):
        sync_user_profile({"uid": "test-uid"})


def test_get_existing_profile(mock_firestore):
    _, user_ref = mock_firestore

    expected_profile = {"uid": "test-uid", "role": "STUDENT"}

    snapshot = MagicMock()
    snapshot.exists = True
    snapshot.to_dict.return_value = expected_profile
    user_ref.get.return_value = snapshot

    result = get_user_profile("test-uid")

    assert result == expected_profile


def test_get_missing_profile(mock_firestore):
    _, user_ref = mock_firestore

    snapshot = MagicMock()
    snapshot.exists = False
    user_ref.get.return_value = snapshot

    assert get_user_profile("missing-uid") is None


def test_update_existing_profile(mock_firestore):
    _, user_ref = mock_firestore

    existing_snapshot = MagicMock()
    existing_snapshot.exists = True

    updated_snapshot = MagicMock()
    updated_snapshot.to_dict.return_value = {
        "uid": "test-uid",
        "displayName": "Aditya",
    }

    user_ref.get.side_effect = [existing_snapshot, updated_snapshot]

    result = update_user_profile(
        "test-uid",
        {"displayName": "Aditya"},
    )

    user_ref.update.assert_called_once()
    assert result["displayName"] == "Aditya"


def test_update_missing_profile(mock_firestore):
    _, user_ref = mock_firestore

    snapshot = MagicMock()
    snapshot.exists = False
    user_ref.get.return_value = snapshot

    result = update_user_profile(
        "missing-uid",
        {"displayName": "Aditya"},
    )

    assert result is None
    user_ref.update.assert_not_called()


def test_update_rejects_empty_data():
    with pytest.raises(ValueError):
        update_user_profile("test-uid", {})
