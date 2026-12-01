from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.main import app
from app.modules.announcements.service import AnnouncementCampusMismatchError


TEST_USER = {
    "uid": "announcement-user",
    "email": "announcement@example.com",
    "email_verified": True,
}

HEADERS = {"Authorization": "Bearer valid-test-token"}

NOW = datetime.now(timezone.utc)

ANNOUNCEMENT_RESPONSE = {
    "id": "announcement-1",
    "campus_id": "campus-1",
    "title": "Exam schedule released",
    "body": "The examination schedule is now available.",
    "category": "ACADEMIC",
    "priority": "NORMAL",
    "target_roles": ["STUDENT"],
    "status": "PUBLISHED",
    "created_by": "faculty-1",
    "updated_by": "faculty-1",
    "published_at": NOW,
    "expires_at": None,
    "created_at": NOW,
    "updated_at": NOW,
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


def authenticate_role(role="STUDENT", status="ACTIVE", campus="campus-1"):
    return patch(
        "app.core.security.get_user_profile",
        return_value={
            "uid": TEST_USER["uid"],
            "role": role,
            "status": status,
            "campusId": campus,
        },
    )


def test_announcements_require_authentication(authenticated_client):
    response = authenticated_client.get("/api/v1/announcements")

    assert response.status_code == 401


def test_student_feed_filters_by_student_audience(authenticated_client):
    with authenticate_role("STUDENT"), patch(
        "app.api.v1.announcements.list_announcements",
        return_value=[],
    ) as mock_list:
        response = authenticated_client.get(
            "/api/v1/announcements",
            headers=HEADERS,
        )

    assert response.status_code == 200
    assert response.json() == []
    mock_list.assert_called_once_with(
        campus_id="campus-1",
        audience_role="STUDENT",
        limit=50,
    )


def test_admin_feed_requests_all_campus_announcements(authenticated_client):
    with authenticate_role("ADMIN"), patch(
        "app.api.v1.announcements.list_announcements",
        return_value=[],
    ) as mock_list:
        response = authenticated_client.get(
            "/api/v1/announcements",
            headers=HEADERS,
        )

    assert response.status_code == 200
    assert response.json() == []
    mock_list.assert_called_once_with(
        campus_id="campus-1",
        audience_role=None,
        limit=50,
    )


def test_staff_feed_filters_by_staff_audience(authenticated_client):
    with authenticate_role("STAFF"), patch(
        "app.api.v1.announcements.list_announcements",
        return_value=[],
    ) as mock_list:
        response = authenticated_client.get(
            "/api/v1/announcements",
            headers=HEADERS,
        )

    assert response.status_code == 200
    mock_list.assert_called_once_with(
        campus_id="campus-1",
        audience_role="STAFF",
        limit=50,
    )


def test_student_cannot_create_announcement(authenticated_client):
    payload = {
        "title": "Important notice",
        "body": "This is an important campus announcement.",
    }

    with authenticate_role("STUDENT"), patch(
        "app.api.v1.announcements.create_announcement",
    ) as mock_create:
        response = authenticated_client.post(
            "/api/v1/announcements",
            json=payload,
            headers=HEADERS,
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "INSUFFICIENT_PERMISSIONS"
    mock_create.assert_not_called()


def test_faculty_can_create_announcement(authenticated_client):
    payload = {
        "title": "Important notice",
        "body": "This is an important campus announcement.",
        "target_roles": ["STUDENT"],
    }

    with authenticate_role("FACULTY"), patch(
        "app.api.v1.announcements.create_announcement",
        return_value={
            **ANNOUNCEMENT_RESPONSE,
            "status": "DRAFT",
            "published_at": None,
            "created_by": TEST_USER["uid"],
            "updated_by": TEST_USER["uid"],
        },
    ) as mock_create:
        response = authenticated_client.post(
            "/api/v1/announcements",
            json=payload,
            headers=HEADERS,
        )

    assert response.status_code == 201
    assert response.json()["status"] == "DRAFT"
    mock_create.assert_called_once()


def test_admin_can_view_published_announcement_outside_target_audience(
    authenticated_client,
):
    with authenticate_role("ADMIN"), patch(
        "app.api.v1.announcements.get_announcement",
        return_value=ANNOUNCEMENT_RESPONSE,
    ):
        response = authenticated_client.get(
            "/api/v1/announcements/announcement-1",
            headers=HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["target_roles"] == ["STUDENT"]


def test_student_cannot_view_announcement_outside_target_audience(
    authenticated_client,
):
    with authenticate_role("FACULTY"), patch(
        "app.api.v1.announcements.get_announcement",
        return_value=ANNOUNCEMENT_RESPONSE,
    ):
        response = authenticated_client.get(
            "/api/v1/announcements/announcement-1",
            headers=HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "ANNOUNCEMENT_NOT_FOUND"


def test_cross_campus_announcement_hides_existence(authenticated_client):
    with authenticate_role("STUDENT", campus="campus-2"), patch(
        "app.api.v1.announcements.get_announcement",
        side_effect=AnnouncementCampusMismatchError(
            "Announcement belongs to another campus."
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/announcements/announcement-1",
            headers=HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "ANNOUNCEMENT_NOT_FOUND"


def test_cross_campus_announcement_update_hides_existence(
    authenticated_client,
):
    with authenticate_role("FACULTY", campus="campus-2"), patch(
        "app.api.v1.announcements.update_announcement",
        side_effect=AnnouncementCampusMismatchError(
            "Announcement belongs to another campus."
        ),
    ):
        response = authenticated_client.patch(
            "/api/v1/announcements/announcement-1",
            json={"title": "Changed title"},
            headers=HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"] == {
        "code": "ANNOUNCEMENT_NOT_FOUND",
        "message": "Announcement does not exist.",
    }


def test_suspended_user_cannot_access_announcements(authenticated_client):
    with authenticate_role(status="SUSPENDED"), patch(
        "app.api.v1.announcements.list_announcements",
    ) as mock_list:
        response = authenticated_client.get(
            "/api/v1/announcements",
            headers=HEADERS,
        )

    assert response.status_code == 403
    mock_list.assert_not_called()
