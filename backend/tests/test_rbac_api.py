from unittest.mock import patch

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import security
from app.core.security import require_roles
from app.modules.auth.enums import UserRole


TEST_USER = {
    "uid": "test-user-123",
    "email": "test@example.com",
    "email_verified": True,
}

# Test-only application. These endpoints are never registered
# in the actual CampusLoop production application.
rbac_test_application = FastAPI()
rbac_test_router = APIRouter(prefix="/rbac")


@rbac_test_router.get("/admin-check")
async def admin_check(
    campus_user: dict = Depends(require_roles(UserRole.ADMIN)),
):
    return {
        "message": "Admin access granted.",
        "uid": campus_user["firebase_user"]["uid"],
        "role": campus_user["profile"]["role"],
    }


@rbac_test_router.get("/staff-check")
async def staff_check(
    campus_user: dict = Depends(
        require_roles(UserRole.ADMIN, UserRole.STAFF)
    ),
):
    return {
        "message": "Staff access granted.",
        "uid": campus_user["firebase_user"]["uid"],
        "role": campus_user["profile"]["role"],
    }


rbac_test_application.include_router(rbac_test_router)
client = TestClient(rbac_test_application)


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
        yield client


def make_profile(role, status="ACTIVE"):
    return {
        "uid": TEST_USER["uid"],
        "role": role,
        "status": status,
    }


def test_admin_can_access_admin_endpoint(authenticated_client):
    with patch(
        "app.core.security.get_user_profile",
        return_value=make_profile("ADMIN"),
    ):
        response = authenticated_client.get(
            "/rbac/admin-check",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["role"] == "ADMIN"
    assert response.json()["message"] == "Admin access granted."


def test_student_cannot_access_admin_endpoint(authenticated_client):
    with patch(
        "app.core.security.get_user_profile",
        return_value=make_profile("STUDENT"),
    ):
        response = authenticated_client.get(
            "/rbac/admin-check",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "INSUFFICIENT_PERMISSIONS"


def test_staff_can_access_staff_endpoint(authenticated_client):
    with patch(
        "app.core.security.get_user_profile",
        return_value=make_profile("STAFF"),
    ):
        response = authenticated_client.get(
            "/rbac/staff-check",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["role"] == "STAFF"


def test_admin_can_access_staff_endpoint(authenticated_client):
    with patch(
        "app.core.security.get_user_profile",
        return_value=make_profile("ADMIN"),
    ):
        response = authenticated_client.get(
            "/rbac/staff-check",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200


def test_faculty_cannot_access_staff_endpoint(authenticated_client):
    with patch(
        "app.core.security.get_user_profile",
        return_value=make_profile("FACULTY"),
    ):
        response = authenticated_client.get(
            "/rbac/staff-check",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "INSUFFICIENT_PERMISSIONS"


def test_suspended_admin_cannot_access_admin_endpoint(authenticated_client):
    with patch(
        "app.core.security.get_user_profile",
        return_value=make_profile("ADMIN", "SUSPENDED"),
    ):
        response = authenticated_client.get(
            "/rbac/admin-check",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"


def test_unauthenticated_user_cannot_access_admin_endpoint():
    response = client.get("/rbac/admin-check")

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "MISSING_TOKEN"
