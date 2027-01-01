"""Provide test events api functionality and tests."""

from datetime import datetime, timedelta, timezone
from functools import partial
from unittest.mock import patch

import pytest

from api_test_support import user_profile_patch
from app.main import app
from app.modules.events.service import (
    DuplicateRegistrationError,
    EventCampusMismatchError,
    EventCapacityReachedError,
    EventPermissionError,
    EventStateError,
    RegistrationClosedError,
)


TEST_USER = {
    "uid": "event-user",
    "email": "event-user@example.com",
    "email_verified": True,
}
AUTH_TEST_APPLICATION = app
HEADERS = {"Authorization": "Bearer test-token"}
NOW = datetime.now(timezone.utc)


def event_response(**overrides):
    """Perform the event response operation."""
    result = {
        "id": "event-1",
        "campus_id": "campus-1",
        "title": "AI Workshop",
        "description": "A practical AI workshop for students.",
        "category": "WORKSHOP",
        "location": "Main Auditorium",
        "starts_at": NOW + timedelta(days=2),
        "ends_at": NOW + timedelta(days=2, hours=2),
        "registration_deadline": NOW + timedelta(days=1),
        "capacity": 100,
        "target_roles": ["STUDENT", "FACULTY"],
        "status": "PUBLISHED",
        "created_by": "faculty-1",
        "registered_count": 0,
        "created_at": NOW,
        "updated_at": NOW,
    }
    result.update(overrides)
    return result


def event_payload(**overrides):
    """Perform the event payload operation."""
    result = {
        "title": "AI Workshop",
        "description": "A practical AI workshop for students.",
        "category": "WORKSHOP",
        "location": "Main Auditorium",
        "starts_at": (NOW + timedelta(days=2)).isoformat(),
        "ends_at": (NOW + timedelta(days=2, hours=2)).isoformat(),
        "registration_deadline": (NOW + timedelta(days=1)).isoformat(),
        "capacity": 100,
        "target_roles": ["STUDENT", "FACULTY"],
    }
    result.update(overrides)
    return result


authenticate_role = partial(
    user_profile_patch,
    TEST_USER,
    campus_id="campus-1",
    include_campus_id=True,
)


def test_events_require_authentication(authenticated_client):
    """Verify events require authentication."""
    response = authenticated_client.get("/api/v1/events")
    assert response.status_code == 401


def test_suspended_user_cannot_access_events(authenticated_client):
    """Verify suspended user cannot access events."""
    with (
        authenticate_role(status="SUSPENDED"),
        patch(
            "app.api.v1.events.list_events",
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/events",
            headers=HEADERS,
        )
    assert response.status_code == 403
    mock_list.assert_not_called()


def test_student_cannot_create_event(authenticated_client):
    """Verify student cannot create event."""
    with (
        authenticate_role("STUDENT"),
        patch("app.api.v1.events.create_event") as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/events",
            json=event_payload(),
            headers=HEADERS,
        )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "INSUFFICIENT_PERMISSIONS"
    mock_create.assert_not_called()


def test_faculty_can_create_event(authenticated_client):
    """Verify faculty can create event."""
    with (
        authenticate_role("FACULTY"),
        patch(
            "app.api.v1.events.create_event",
            return_value=event_response(
                status="DRAFT",
                created_by=TEST_USER["uid"],
                target_roles=["STUDENT", "FACULTY"],
            ),
        ) as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/events",
            json=event_payload(),
            headers=HEADERS,
        )
    assert response.status_code == 201
    assert response.json()["status"] == "DRAFT"
    mock_create.assert_called_once()
    assert mock_create.call_args.args[0]["firebase_user"]["uid"] == TEST_USER["uid"]


def test_create_event_rejects_invalid_payload(authenticated_client):
    """Verify create event rejects invalid payload."""
    with (
        authenticate_role("FACULTY"),
        patch("app.api.v1.events.create_event") as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/events",
            json=event_payload(ends_at=(NOW + timedelta(days=1)).isoformat()),
            headers=HEADERS,
        )
    assert response.status_code == 422
    mock_create.assert_not_called()


def test_event_feed_uses_current_user_and_validated_limit(authenticated_client):
    """Verify event feed uses current user and validated limit."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.events.list_events",
            return_value=[event_response()],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/events?limit=20",
            headers=HEADERS,
        )
    assert response.status_code == 200
    assert response.json()[0]["id"] == "event-1"
    mock_list.assert_called_once_with(
        mock_list.call_args.args[0],
        limit=20,
    )
    assert mock_list.call_args.args[0]["profile"]["role"] == "STUDENT"


def test_event_feed_rejects_out_of_range_limit(authenticated_client):
    """Verify event feed rejects out of range limit."""
    with (
        authenticate_role("STUDENT"),
        patch("app.api.v1.events.list_events") as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/events?limit=101",
            headers=HEADERS,
        )
    assert response.status_code == 422
    mock_list.assert_not_called()


def test_event_feed_accepts_cursor_id(authenticated_client):
    """Verify event feed accepts cursor id."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.events.list_events",
            return_value=[],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/events?limit=10&start_after=event-cursor",
            headers=HEADERS,
        )

    assert response.status_code == 200
    mock_list.assert_called_once_with(
        mock_list.call_args.args[0],
        limit=10,
        start_after="event-cursor",
    )


def test_student_cannot_retrieve_event_outside_audience(authenticated_client):
    """Verify student cannot retrieve event outside audience."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.events.get_event",
            return_value=event_response(target_roles=["FACULTY"]),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/events/event-1",
            headers=HEADERS,
        )
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "EVENT_NOT_FOUND"


def test_cross_campus_event_retrieval_hides_existence(authenticated_client):
    """Verify cross campus event retrieval hides existence."""
    with (
        user_profile_patch(
            TEST_USER,
            "STUDENT",
            campus_id="campus-2",
            include_campus_id=True,
        ),
        patch(
            "app.api.v1.events.get_event",
            side_effect=EventCampusMismatchError("belongs to another campus"),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/events/event-1",
            headers=HEADERS,
        )
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "EVENT_NOT_FOUND"


@pytest.mark.parametrize(
    ("method", "path", "service_function", "kwargs"),
    [
        (
            "patch",
            "/api/v1/events/event-1",
            "update_event",
            {"json": {"title": "Changed workshop"}},
        ),
        (
            "post",
            "/api/v1/events/event-1/register",
            "register_for_event",
            {},
        ),
    ],
)
def test_cross_campus_event_actions_hide_existence(
    authenticated_client,
    method,
    path,
    service_function,
    kwargs,
):
    """Verify cross campus event actions hide existence."""
    with (
        user_profile_patch(
            TEST_USER,
            "FACULTY",
            campus_id="campus-2",
            include_campus_id=True,
        ),
        patch(
            f"app.api.v1.events.{service_function}",
            side_effect=EventCampusMismatchError("Event belongs to another campus."),
        ),
    ):
        response = getattr(authenticated_client, method)(
            path,
            headers=HEADERS,
            **kwargs,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "EVENT_NOT_FOUND"


def test_student_cannot_view_unpublished_draft(authenticated_client):
    """Verify student cannot view unpublished draft."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.events.get_event",
            return_value=event_response(
                status="DRAFT",
                created_by="someone-else",
            ),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/events/event-1",
            headers=HEADERS,
        )
    assert response.status_code == 404


def test_event_creator_can_retrieve_own_draft(authenticated_client):
    """Verify event creator can retrieve own draft."""
    with (
        authenticate_role("FACULTY"),
        patch(
            "app.api.v1.events.get_event",
            return_value=event_response(
                status="DRAFT",
                created_by=TEST_USER["uid"],
            ),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/events/event-1",
            headers=HEADERS,
        )
    assert response.status_code == 200
    assert response.json()["status"] == "DRAFT"


def test_creator_can_patch_event(authenticated_client):
    """Verify creator can patch event."""
    with (
        authenticate_role("FACULTY"),
        patch(
            "app.api.v1.events.update_event",
            return_value=event_response(
                status="DRAFT",
                title="Updated workshop",
            ),
        ) as mock_update,
    ):
        response = authenticated_client.patch(
            "/api/v1/events/event-1",
            json={"title": "Updated workshop"},
            headers=HEADERS,
        )
    assert response.status_code == 200
    assert response.json()["title"] == "Updated workshop"
    mock_update.assert_called_once()
    assert mock_update.call_args.args[2] == {"title": "Updated workshop"}


def test_non_manager_cannot_patch_event(authenticated_client):
    """Verify non manager cannot patch event."""
    with (
        authenticate_role("STUDENT"),
        patch("app.api.v1.events.update_event") as mock_update,
    ):
        response = authenticated_client.patch(
            "/api/v1/events/event-1",
            json={"title": "Updated workshop"},
            headers=HEADERS,
        )
    assert response.status_code == 403
    mock_update.assert_not_called()


@pytest.mark.parametrize(
    ("path", "service_function", "result_status"),
    [
        ("publish", "publish_event", "PUBLISHED"),
        ("cancel", "cancel_event", "CANCELLED"),
        ("complete", "complete_event", "COMPLETED"),
    ],
)
def test_manager_state_transitions(
    authenticated_client,
    path,
    service_function,
    result_status,
):
    """Verify manager state transitions."""
    with (
        authenticate_role("ADMIN"),
        patch(
            f"app.api.v1.events.{service_function}",
            return_value=event_response(status=result_status),
        ) as mock_transition,
    ):
        response = authenticated_client.post(
            f"/api/v1/events/event-1/{path}",
            headers=HEADERS,
        )
    assert response.status_code == 200
    assert response.json()["status"] == result_status
    mock_transition.assert_called_once()


def test_invalid_state_transition_maps_to_conflict(authenticated_client):
    """Verify invalid state transition maps to conflict."""
    with (
        authenticate_role("FACULTY"),
        patch(
            "app.api.v1.events.publish_event",
            side_effect=EventStateError("invalid transition"),
        ),
    ):
        response = authenticated_client.post(
            "/api/v1/events/event-1/publish",
            headers=HEADERS,
        )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "EVENT_INVALID_STATE"


def test_current_user_can_register_and_uid_is_from_auth_context(
    authenticated_client,
):
    """Verify current user can register and uid is from auth context."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.events.register_for_event",
            return_value={
                "event_id": "event-1",
                "registered": True,
                "user_id": TEST_USER["uid"],
                "registered_at": NOW,
            },
        ) as mock_register,
    ):
        response = authenticated_client.post(
            "/api/v1/events/event-1/register",
            headers=HEADERS,
        )
    assert response.status_code == 201
    assert response.json()["user_id"] == TEST_USER["uid"]
    mock_register.assert_called_once()
    assert mock_register.call_args.args[1]["firebase_user"]["uid"] == TEST_USER["uid"]


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (DuplicateRegistrationError("duplicate"), 409),
        (EventCapacityReachedError("full"), 409),
        (RegistrationClosedError("closed"), 409),
        (EventPermissionError("audience mismatch"), 403),
    ],
)
def test_registration_errors_map_to_expected_status(
    authenticated_client,
    error,
    expected_status,
):
    """Verify registration errors map to expected status."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.events.register_for_event",
            side_effect=error,
        ),
    ):
        response = authenticated_client.post(
            "/api/v1/events/event-1/register",
            headers=HEADERS,
        )
    assert response.status_code == expected_status


def test_current_user_can_cancel_registration(authenticated_client):
    """Verify current user can cancel registration."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.events.cancel_event_registration",
            return_value={
                "event_id": "event-1",
                "registered": False,
                "user_id": TEST_USER["uid"],
            },
        ) as mock_cancel,
    ):
        response = authenticated_client.delete(
            "/api/v1/events/event-1/register",
            headers=HEADERS,
        )
    assert response.status_code == 200
    assert response.json()["registered"] is False
    mock_cancel.assert_called_once()


def test_registration_status_returns_current_users_state(authenticated_client):
    """Verify registration status returns current users state."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.events.get_event_registration_status",
            return_value={"event_id": "event-1", "registered": True},
        ) as mock_status,
    ):
        response = authenticated_client.get(
            "/api/v1/events/event-1/registration",
            headers=HEADERS,
        )
    assert response.status_code == 200
    assert response.json() == {"event_id": "event-1", "registered": True}
    mock_status.assert_called_once()


def test_student_cannot_list_attendees(authenticated_client):
    """Verify student cannot list attendees."""
    with (
        authenticate_role("STUDENT"),
        patch("app.api.v1.events.list_event_attendees") as mock_attendees,
    ):
        response = authenticated_client.get(
            "/api/v1/events/event-1/attendees",
            headers=HEADERS,
        )
    assert response.status_code == 403
    mock_attendees.assert_not_called()


def test_manager_can_list_attendees(authenticated_client):
    """Verify manager can list attendees."""
    with (
        authenticate_role("FACULTY"),
        patch(
            "app.api.v1.events.list_event_attendees",
            return_value=[{"user_id": "student-1", "registered_at": NOW}],
        ) as mock_attendees,
    ):
        response = authenticated_client.get(
            "/api/v1/events/event-1/attendees?limit=5",
            headers=HEADERS,
        )
    assert response.status_code == 200
    attendee = response.json()[0]
    assert attendee["user_id"] == "student-1"
    assert (
        datetime.fromisoformat(attendee["registered_at"].replace("Z", "+00:00")) == NOW
    )
    mock_attendees.assert_called_once()
    assert mock_attendees.call_args.kwargs["limit"] == 5


def test_attendee_listing_accepts_cursor_id(authenticated_client):
    """Verify attendee listing accepts cursor id."""
    with (
        authenticate_role("FACULTY"),
        patch(
            "app.api.v1.events.list_event_attendees",
            return_value=[],
        ) as mock_attendees,
    ):
        response = authenticated_client.get(
            "/api/v1/events/event-1/attendees?start_after=attendee-cursor",
            headers=HEADERS,
        )

    assert response.status_code == 200
    mock_attendees.assert_called_once()
    assert mock_attendees.call_args.kwargs["start_after"] == "attendee-cursor"


def test_api_openapi_contains_required_event_routes(authenticated_client):
    """Verify api openapi contains required event routes."""
    del authenticated_client
    routes = app.openapi()["paths"]
    expected = {
        "/api/v1/events": {"get", "post"},
        "/api/v1/events/{event_id}": {"get", "patch"},
        "/api/v1/events/{event_id}/publish": {"post"},
        "/api/v1/events/{event_id}/cancel": {"post"},
        "/api/v1/events/{event_id}/complete": {"post"},
        "/api/v1/events/{event_id}/register": {"post", "delete"},
        "/api/v1/events/{event_id}/registration": {"get"},
        "/api/v1/events/{event_id}/attendees": {"get"},
    }
    for path, methods in expected.items():
        assert methods <= routes[path].keys()
