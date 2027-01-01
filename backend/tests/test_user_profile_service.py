"""Tests for Firebase-backed user profile synchronization."""

from unittest.mock import MagicMock, patch

import pytest
from google.api_core.exceptions import AlreadyExists

from app.modules.auth.service import (
    sync_user_profile,
    get_user_profile,
    update_user_profile,
)


@pytest.fixture(name="mock_firestore")
def _mock_firestore_fixture():
    """Perform the mock firestore operation."""
    db = MagicMock()
    collection = db.collection.return_value
    user_ref = collection.document.return_value

    with patch(
        "app.modules.auth.service.get_firestore_client",
        return_value=db,
    ):
        yield db, user_ref


def _snapshot(*, exists: bool, data: dict | None = None) -> MagicMock:
    """Create a Firestore snapshot mock with controlled existence and data."""
    snapshot = MagicMock()
    snapshot.exists = exists
    snapshot.to_dict.return_value = data
    return snapshot


def test_sync_creates_new_student_profile(mock_firestore):
    """Verify a missing student profile is created from synced identity data."""
    _, user_ref = mock_firestore

    expected_profile = {
        "uid": "test-uid",
        "email": "student@example.com",
        "role": "STUDENT",
        "status": "ACTIVE",
    }

    user_ref.create.return_value = None

    snapshot = _snapshot(exists=True, data=expected_profile)
    user_ref.get.return_value = snapshot

    result = sync_user_profile(
        {
            "uid": "test-uid",
            "email": "student@example.com",
            "email_verified": True,
        }
    )

    user_ref.create.assert_called_once()
    assert result == expected_profile


def test_sync_does_not_overwrite_existing_profile(mock_firestore):
    """Verify an existing profile is preserved when creation conflicts."""
    _, user_ref = mock_firestore

    existing_profile = {
        "uid": "test-uid",
        "email": "student@example.com",
        "role": "FACULTY",
        "status": "ACTIVE",
    }

    user_ref.create.side_effect = AlreadyExists("Already exists")

    snapshot = _snapshot(exists=True, data=existing_profile)
    user_ref.get.return_value = snapshot

    result = sync_user_profile(
        {
            "uid": "test-uid",
            "email": "student@example.com",
        }
    )

    user_ref.create.assert_called_once()
    assert result["role"] == "FACULTY"


def test_sync_raises_when_profile_cannot_be_retrieved(mock_firestore):
    """Verify synchronization fails when the source snapshot is missing."""
    _, user_ref = mock_firestore

    user_ref.create.return_value = None

    user_ref.get.return_value = _snapshot(exists=False)

    with pytest.raises(RuntimeError):
        sync_user_profile({"uid": "test-uid"})


def test_get_existing_profile(mock_firestore):
    """Verify retrieving an existing profile returns its stored data."""
    _, user_ref = mock_firestore

    expected_profile = {"uid": "test-uid", "role": "STUDENT"}

    snapshot = _snapshot(exists=True, data=expected_profile)
    user_ref.get.return_value = snapshot

    result = get_user_profile("test-uid")

    assert result == expected_profile


def test_get_missing_profile(mock_firestore):
    """Verify retrieving a missing profile returns None."""
    _, user_ref = mock_firestore

    user_ref.get.return_value = _snapshot(exists=False)

    assert get_user_profile("missing-uid") is None


def test_update_existing_profile(mock_firestore):
    """Verify updating an existing profile returns the updated data."""
    _, user_ref = mock_firestore

    existing_snapshot = _snapshot(exists=True)
    updated_snapshot = _snapshot(
        exists=True,
        data={"uid": "test-uid", "displayName": "Aditya"},
    )

    user_ref.get.side_effect = [existing_snapshot, updated_snapshot]

    result = update_user_profile(
        "test-uid",
        {"displayName": "Aditya"},
    )

    user_ref.update.assert_called_once()
    assert result["displayName"] == "Aditya"


def test_update_missing_profile(mock_firestore):
    """Verify updating a missing profile does not modify Firestore."""
    _, user_ref = mock_firestore

    snapshot = _snapshot(exists=False)
    user_ref.get.return_value = snapshot

    result = update_user_profile(
        "missing-uid",
        {"displayName": "Aditya"},
    )

    assert result is None
    user_ref.update.assert_not_called()


def test_update_rejects_empty_data():
    """Verify profile updates reject an empty payload."""
    with pytest.raises(ValueError):
        update_user_profile("test-uid", {})
