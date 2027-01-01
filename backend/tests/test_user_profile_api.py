"""Provide test user profile api functionality and tests."""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.service import AdminSelfRoleChangeError


client = TestClient(app)
AUTH_TEST_APPLICATION = client

TEST_USER = {
    "uid": "test-user-123",
    "email": "test@example.com",
    "email_verified": True,
}

TEST_TIMESTAMP = datetime.now(timezone.utc)

ACTIVE_PROFILE = {
    "uid": "test-user-123",
    "email": "test@example.com",
    "displayName": "Test Student",
    "photoURL": None,
    "role": "STUDENT",
    "status": "ACTIVE",
    "emailVerified": True,
    "department": "CSE",
    "year": 3,
    "createdAt": TEST_TIMESTAMP,
    "updatedAt": TEST_TIMESTAMP,
}

SUSPENDED_PROFILE = {
    **ACTIVE_PROFILE,
    "status": "SUSPENDED",
}


def test_sync_creates_and_returns_student_profile(authenticated_client):
    """Verify sync creates and returns student profile."""
    with patch(
        "app.api.v1.auth.sync_user_profile",
        return_value=ACTIVE_PROFILE,
    ) as mock_sync:
        response = authenticated_client.post(
            "/api/v1/auth/profile/sync",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["uid"] == TEST_USER["uid"]
    assert response.json()["role"] == "STUDENT"
    assert response.json()["status"] == "ACTIVE"
    mock_sync.assert_called_once()


def test_sync_blocks_suspended_profile(authenticated_client):
    """Verify sync blocks suspended profile."""
    with patch(
        "app.api.v1.auth.sync_user_profile",
        return_value=SUSPENDED_PROFILE,
    ):
        response = authenticated_client.post(
            "/api/v1/auth/profile/sync",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"


def test_get_profile_returns_existing_profile(authenticated_client):
    """Verify get profile returns existing profile."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=ACTIVE_PROFILE,
    ) as mock_get:
        response = authenticated_client.get(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["uid"] == TEST_USER["uid"]
    assert response.json()["display_name"] == "Test Student"
    assert response.json()["role"] == "STUDENT"
    mock_get.assert_called_once_with(TEST_USER["uid"])


def test_get_profile_returns_404_when_missing(authenticated_client):
    """Verify get profile returns 404 when missing."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=None,
    ):
        response = authenticated_client.get(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "PROFILE_NOT_FOUND"


def test_get_profile_blocks_suspended_account(authenticated_client):
    """Verify get profile blocks suspended account."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=SUSPENDED_PROFILE,
    ):
        response = authenticated_client.get(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"


def test_update_profile_successfully(authenticated_client):
    """Verify update profile successfully."""
    updated_profile = {
        **ACTIVE_PROFILE,
        "displayName": "Updated Student",
        "department": "IT",
        "year": 4,
    }

    with (
        patch(
            "app.core.security.get_user_profile",
            return_value=ACTIVE_PROFILE,
        ),
        patch(
            "app.api.v1.auth.update_user_profile",
            return_value=updated_profile,
        ) as mock_update,
    ):
        response = authenticated_client.put(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer valid-test-token"},
            json={
                "display_name": "Updated Student",
                "department": "IT",
                "year": 4,
            },
        )

    assert response.status_code == 200
    assert response.json()["display_name"] == "Updated Student"
    assert response.json()["department"] == "IT"
    assert response.json()["year"] == 4

    mock_update.assert_called_once_with(
        TEST_USER["uid"],
        {
            "displayName": "Updated Student",
            "department": "IT",
            "year": 4,
        },
    )


def test_update_profile_rejects_role_assignment(authenticated_client):
    """Verify update profile rejects role assignment."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=ACTIVE_PROFILE,
    ):
        response = authenticated_client.put(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer valid-test-token"},
            json={"role": "ADMIN"},
        )

    assert response.status_code == 422


def test_profile_refresh_returns_assigned_campus_name(authenticated_client):
    """Verify profile refresh returns assigned campus name."""
    assigned_profile = {
        **ACTIVE_PROFILE,
        "campusId": "campus-1",
    }

    with (
        patch(
            "app.core.security.get_user_profile",
            return_value=assigned_profile,
        ),
        patch(
            "app.api.v1.auth.get_campus",
            return_value={"name": "Techno India University", "is_active": True},
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["campus_id"] == "campus-1"
    assert response.json()["campus_name"] == "Techno India University"
    assert response.json()["campus_is_active"] is True


def test_update_profile_rejects_client_campus_assignment(authenticated_client):
    """Verify update profile rejects client campus assignment."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=ACTIVE_PROFILE,
    ):
        response = authenticated_client.put(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer valid-test-token"},
            json={"campus_id": "campus-1"},
        )

    assert response.status_code == 422


def test_update_profile_rejects_empty_payload(authenticated_client):
    """Verify update profile rejects empty payload."""
    with patch(
        "app.core.security.get_user_profile",
        return_value=ACTIVE_PROFILE,
    ):
        response = authenticated_client.put(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer valid-test-token"},
            json={},
        )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "EMPTY_PROFILE_UPDATE"


def test_update_profile_blocks_suspended_account(authenticated_client):
    """Verify update profile blocks suspended account."""
    with (
        patch(
            "app.core.security.get_user_profile",
            return_value=SUSPENDED_PROFILE,
        ),
        patch(
            "app.api.v1.auth.update_user_profile",
        ) as mock_update,
    ):
        response = authenticated_client.put(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer valid-test-token"},
            json={"display_name": "Updated Student"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"
    mock_update.assert_not_called()


def test_admin_user_list_requires_admin_and_returns_bounded_profiles(
    authenticated_client,
):
    """Verify admin user list requires admin and returns bounded profiles."""
    admin_profile = {
        **ACTIVE_PROFILE,
        "uid": "admin-1",
        "role": "ADMIN",
        "campusId": "campus-1",
    }

    with (
        patch(
            "app.core.security.get_user_profile",
            return_value=admin_profile,
        ),
        patch(
            "app.api.v1.auth.list_admin_users",
            return_value=[admin_profile],
        ) as mock_list,
        patch(
            "app.api.v1.auth.get_campus",
            return_value={"name": "Techno India University", "is_active": True},
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/admin/users?limit=25",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()[0]["role"] == "ADMIN"
    mock_list.assert_called_once_with(
        limit=25,
        role=None,
        status=None,
        search=None,
        unassigned=False,
        start_after=None,
    )


def test_admin_cannot_change_own_role(authenticated_client):
    """Verify admin cannot change own role."""
    admin_profile = {
        **ACTIVE_PROFILE,
        "uid": "test-user-123",
        "role": "ADMIN",
        "campusId": "campus-1",
    }

    with (
        patch(
            "app.core.security.get_user_profile",
            return_value=admin_profile,
        ),
        patch(
            "app.api.v1.auth.update_admin_user",
            side_effect=AdminSelfRoleChangeError("cannot change"),
        ),
    ):
        response = authenticated_client.patch(
            "/api/v1/admin/users/test-user-123",
            headers={"Authorization": "Bearer valid-test-token"},
            json={"role": "STUDENT"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "SELF_ROLE_CHANGE"
