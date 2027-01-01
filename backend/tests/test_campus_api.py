"""Provide test campus api functionality and tests."""

from functools import partial
from unittest.mock import patch

import pytest

from api_test_support import user_profile_patch
from app.main import app

TEST_USER = {
    "uid": "campus-test-user",
    "email": "campus@example.com",
    "email_verified": True,
}
AUTH_TEST_APPLICATION = app


CAMPUS_PAYLOAD = {
    "name": "Techno India University",
    "code": "TIU-001",
    "description": "A university campus.",
    "address": {
        "address_line1": "EM 4, Sector V",
        "city": "Kolkata",
        "state": "West Bengal",
        "postal_code": "700091",
        "country": "India",
    },
    "contact_email": "contact@tiu.example",
    "contact_phone": "+919876543210",
}

CAMPUS_RESPONSE = {
    "id": "campus-123",
    **CAMPUS_PAYLOAD,
    "is_active": True,
    "created_at": "2026-11-25T10:00:00Z",
    "updated_at": "2026-11-25T10:00:00Z",
}


authenticate_role = partial(user_profile_patch, TEST_USER)


@pytest.mark.parametrize(
    "role",
    ["STUDENT", "FACULTY", "STAFF"],
)
def test_active_users_can_list_campuses(authenticated_client, role):
    """Verify active users can list campuses."""
    with (
        authenticate_role(role),
        patch(
            "app.api.v1.campuses.list_campuses",
            return_value=[CAMPUS_RESPONSE],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/campuses",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()[0]["id"] == "campus-123"
    mock_list.assert_called_once_with(active_only=True, limit=50)


def test_non_admin_cannot_list_inactive_campuses(authenticated_client):
    """Verify non admin cannot list inactive campuses."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.campuses.list_campuses",
            return_value=[CAMPUS_RESPONSE],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/campuses?active_only=false",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    mock_list.assert_called_once_with(active_only=True, limit=50)


def test_admin_can_list_inactive_campuses(authenticated_client):
    """Verify admin can list inactive campuses."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.campuses.list_campuses",
            return_value=[CAMPUS_RESPONSE],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/campuses?active_only=false",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    mock_list.assert_called_once_with(active_only=False, limit=50)


def test_admin_can_create_campus(authenticated_client):
    """Verify admin can create campus."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.campuses.create_campus",
            return_value=CAMPUS_RESPONSE,
        ) as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/campuses",
            json=CAMPUS_PAYLOAD,
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 201
    assert response.json()["id"] == "campus-123"
    mock_create.assert_called_once()


def test_student_cannot_create_campus(authenticated_client):
    """Verify student cannot create campus."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.campuses.create_campus",
        ) as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/campuses",
            json=CAMPUS_PAYLOAD,
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "INSUFFICIENT_PERMISSIONS"
    mock_create.assert_not_called()


def test_duplicate_campus_code_returns_409(authenticated_client):
    """Verify duplicate campus code returns 409."""
    from app.modules.campuses.service import CampusCodeAlreadyExistsError

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.campuses.create_campus",
            side_effect=CampusCodeAlreadyExistsError,
        ),
    ):
        response = authenticated_client.post(
            "/api/v1/campuses",
            json=CAMPUS_PAYLOAD,
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "CAMPUS_CODE_ALREADY_EXISTS"


def test_active_user_can_get_campus(authenticated_client):
    """Verify active user can get campus."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.campuses.get_campus",
            return_value=CAMPUS_RESPONSE,
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/campuses/campus-123",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["name"] == CAMPUS_PAYLOAD["name"]


def test_missing_campus_returns_404(authenticated_client):
    """Verify missing campus returns 404."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.campuses.get_campus",
            return_value=None,
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/campuses/missing-campus",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_FOUND"


def test_student_cannot_get_inactive_campus(authenticated_client):
    """Verify student cannot get inactive campus."""
    inactive_campus = {
        **CAMPUS_RESPONSE,
        "is_active": False,
    }

    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.campuses.get_campus",
            return_value=inactive_campus,
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/campuses/campus-123",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 404


def test_admin_can_get_inactive_campus(authenticated_client):
    """Verify admin can get inactive campus."""
    inactive_campus = {
        **CAMPUS_RESPONSE,
        "is_active": False,
    }

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.campuses.get_campus",
            return_value=inactive_campus,
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/campuses/campus-123",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200


def test_admin_can_update_campus(authenticated_client):
    """Verify admin can update campus."""
    updated_campus = {
        **CAMPUS_RESPONSE,
        "name": "Updated University",
    }

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.campuses.update_campus",
            return_value=updated_campus,
        ) as mock_update,
    ):
        response = authenticated_client.patch(
            "/api/v1/campuses/campus-123",
            json={"name": "Updated University"},
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["name"] == "Updated University"
    mock_update.assert_called_once_with(
        "campus-123",
        {"name": "Updated University"},
    )


def test_student_cannot_update_campus(authenticated_client):
    """Verify student cannot update campus."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.campuses.update_campus",
        ) as mock_update,
    ):
        response = authenticated_client.patch(
            "/api/v1/campuses/campus-123",
            json={"name": "Updated University"},
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    mock_update.assert_not_called()


def test_suspended_admin_cannot_create_campus(authenticated_client):
    """Verify suspended admin cannot create campus."""
    with (
        authenticate_role("ADMIN", "SUSPENDED"),
        patch(
            "app.api.v1.campuses.create_campus",
        ) as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/campuses",
            json=CAMPUS_PAYLOAD,
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"
    mock_create.assert_not_called()


def test_unauthenticated_user_cannot_list_campuses(authenticated_client):
    """Verify unauthenticated user cannot list campuses."""
    response = authenticated_client.get("/api/v1/campuses")

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "MISSING_TOKEN"


def test_invalid_campus_limit_returns_422(authenticated_client):
    """Verify invalid campus limit returns 422."""
    with authenticate_role("STUDENT"):
        response = authenticated_client.get(
            "/api/v1/campuses?limit=500",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 422


def test_admin_can_assign_user_to_campus(authenticated_client):
    """Verify admin can assign user to campus."""
    expected_response = {
        "uid": "student-456",
        "campus_id": "campus-123",
        "campus_name": "Techno India University",
    }

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.campuses.assign_user_to_campus",
            return_value=expected_response,
        ) as mock_assign,
    ):
        response = authenticated_client.put(
            "/api/v1/campuses/campus-123/members/student-456",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json() == expected_response
    mock_assign.assert_called_once_with(
        campus_id="campus-123",
        uid="student-456",
        actor_uid="campus-test-user",
    )


def test_student_cannot_assign_user_to_campus(authenticated_client):
    """Verify student cannot assign user to campus."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.campuses.assign_user_to_campus",
        ) as mock_assign,
    ):
        response = authenticated_client.put(
            "/api/v1/campuses/campus-123/members/student-456",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "INSUFFICIENT_PERMISSIONS"
    mock_assign.assert_not_called()


def test_assign_user_to_missing_campus_returns_404(authenticated_client):
    """Verify assign user to missing campus returns 404."""
    from app.modules.campuses.service import CampusNotFoundError

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.campuses.assign_user_to_campus",
            side_effect=CampusNotFoundError,
        ),
    ):
        response = authenticated_client.put(
            "/api/v1/campuses/missing-campus/members/student-456",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_FOUND"


def test_assign_missing_user_returns_404(authenticated_client):
    """Verify assign missing user returns 404."""
    from app.modules.campuses.service import UserNotFoundError

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.campuses.assign_user_to_campus",
            side_effect=UserNotFoundError,
        ),
    ):
        response = authenticated_client.put(
            "/api/v1/campuses/campus-123/members/missing-user",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "USER_NOT_FOUND"


def test_assign_user_to_inactive_campus_returns_409(authenticated_client):
    """Verify assign user to inactive campus returns 409."""
    from app.modules.campuses.service import CampusInactiveError

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.campuses.assign_user_to_campus",
            side_effect=CampusInactiveError,
        ),
    ):
        response = authenticated_client.put(
            "/api/v1/campuses/campus-123/members/student-456",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "CAMPUS_INACTIVE"
