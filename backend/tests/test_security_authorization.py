"""Provide test security authorization functionality and tests."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.core.security import get_active_campus_user


FIREBASE_USER = {
    "uid": "test-user-123",
    "email": "test@example.com",
    "email_verified": True,
}

ACTIVE_PROFILE = {
    "uid": "test-user-123",
    "role": "STUDENT",
    "status": "ACTIVE",
}

SUSPENDED_PROFILE = {
    "uid": "test-user-123",
    "role": "STUDENT",
    "status": "SUSPENDED",
}


def test_active_user_is_authorized():
    """Verify active user is authorized."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=ACTIVE_PROFILE,
    ) as mock_get:
        result = get_active_campus_user(FIREBASE_USER)

    assert result["firebase_user"] == FIREBASE_USER
    assert result["profile"] == ACTIVE_PROFILE
    mock_get.assert_called_once_with("test-user-123")


def test_suspended_user_is_blocked():
    """Verify suspended user is blocked."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=SUSPENDED_PROFILE,
    ):
        with pytest.raises(HTTPException) as exc_info:
            get_active_campus_user(FIREBASE_USER)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["code"] == "ACCOUNT_SUSPENDED"


def test_user_without_profile_is_blocked():
    """Verify user without profile is blocked."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=None,
    ):
        with pytest.raises(HTTPException) as exc_info:
            get_active_campus_user(FIREBASE_USER)

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["code"] == "PROFILE_NOT_FOUND"


def test_profile_lookup_uses_authenticated_firebase_uid():
    """Verify profile lookup uses authenticated firebase uid."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=ACTIVE_PROFILE,
    ) as mock_get:
        get_active_campus_user(FIREBASE_USER)

    mock_get.assert_called_once_with(FIREBASE_USER["uid"])
