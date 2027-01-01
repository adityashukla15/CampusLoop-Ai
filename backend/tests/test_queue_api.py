"""Provide test queue api functionality and tests."""

from functools import partial
from unittest.mock import patch

import pytest

from api_test_support import (
    QUEUE_RESPONSE,
    user_profile_patch,
)
from app.main import app

TEST_USER = {
    "uid": "queue-test-user",
    "email": "queue@example.com",
    "email_verified": True,
}
AUTH_TEST_APPLICATION = app

QUEUE_PAYLOAD = {
    "name": "Library Queue",
    "description": "Library service counter",
    "estimated_service_minutes": 10,
    "max_capacity": 50,
}


authenticate_role = partial(
    user_profile_patch,
    TEST_USER,
    campus_id="campus-123",
    include_campus_id=True,
)


def test_admin_can_create_queue(authenticated_client):
    """Verify admin can create queue."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.create_queue",
            return_value=QUEUE_RESPONSE,
        ) as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/queues?campus_id=campus-123",
            json=QUEUE_PAYLOAD,
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 201
    assert response.json()["id"] == "queue-123"
    mock_create.assert_called_once_with(
        campus_id="campus-123",
        queue_data=QUEUE_PAYLOAD,
    )


def test_admin_must_provide_campus_id(authenticated_client):
    """Verify admin must provide campus id."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.create_queue",
        ) as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/queues",
            json=QUEUE_PAYLOAD,
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "CAMPUS_ID_REQUIRED"
    mock_create.assert_not_called()


def test_staff_can_create_queue_for_assigned_campus(authenticated_client):
    """Verify staff can create queue for assigned campus."""
    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.create_queue",
            return_value=QUEUE_RESPONSE,
        ) as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/queues",
            json=QUEUE_PAYLOAD,
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 201
    mock_create.assert_called_once_with(
        campus_id="campus-123",
        queue_data=QUEUE_PAYLOAD,
    )


def test_student_cannot_create_queue(authenticated_client):
    """Verify student cannot create queue."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.create_queue",
        ) as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/queues",
            json=QUEUE_PAYLOAD,
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    mock_create.assert_not_called()


def test_staff_without_campus_cannot_create_queue(authenticated_client):
    """Verify staff without campus cannot create queue."""
    with (
        user_profile_patch(
            TEST_USER,
            "STAFF",
            campus_id=None,
            include_campus_id=True,
        ),
        patch(
            "app.api.v1.queues.create_queue",
        ) as mock_create,
    ):
        response = authenticated_client.post(
            "/api/v1/queues",
            json=QUEUE_PAYLOAD,
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_ASSIGNED"
    mock_create.assert_not_called()


def test_student_can_list_own_campus_queues(authenticated_client):
    """Verify student can list own campus queues."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.list_queues",
            return_value=[QUEUE_RESPONSE],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/queues",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert len(response.json()) == 1
    mock_list.assert_called_once_with(
        campus_id="campus-123",
        active_only=True,
        limit=50,
    )


def test_admin_can_list_all_queues(authenticated_client):
    """Verify admin can list all queues."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.list_queues",
            return_value=[QUEUE_RESPONSE],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/queues?active_only=false",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    mock_list.assert_called_once_with(
        campus_id=None,
        active_only=False,
        limit=50,
    )


def test_student_cannot_request_inactive_queues(authenticated_client):
    """Verify student cannot request inactive queues."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.list_queues",
            return_value=[QUEUE_RESPONSE],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/queues?active_only=false",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    mock_list.assert_called_once_with(
        campus_id="campus-123",
        active_only=True,
        limit=50,
    )


def test_user_can_get_queue_from_own_campus(authenticated_client):
    """Verify user can get queue from own campus."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue",
            return_value=QUEUE_RESPONSE,
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["id"] == "queue-123"


def test_user_cannot_get_queue_from_another_campus(authenticated_client):
    """Verify user cannot get queue from another campus."""
    other_campus_queue = {
        **QUEUE_RESPONSE,
        "campus_id": "another-campus",
    }

    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue",
            return_value=other_campus_queue,
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "QUEUE_NOT_FOUND"


def test_staff_can_update_own_campus_queue(authenticated_client):
    """Verify staff can update own campus queue."""
    updated_queue = {
        **QUEUE_RESPONSE,
        "name": "Updated Library Queue",
    }

    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.update_queue",
            return_value=updated_queue,
        ) as mock_update,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/queue-123",
            json={"name": "Updated Library Queue"},
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    mock_update.assert_called_once_with(
        queue_id="queue-123",
        update_data={"name": "Updated Library Queue"},
        campus_id="campus-123",
    )


def test_student_cannot_update_queue(authenticated_client):
    """Verify student cannot update queue."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.update_queue",
        ) as mock_update,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/queue-123",
            json={"name": "Updated Library Queue"},
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    mock_update.assert_not_called()


def test_admin_can_update_queue_globally(authenticated_client):
    """Verify admin can update queue globally."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.update_queue",
            return_value=QUEUE_RESPONSE,
        ) as mock_update,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/queue-123",
            json={"is_active": False},
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    mock_update.assert_called_once_with(
        queue_id="queue-123",
        update_data={"is_active": False},
        campus_id=None,
    )


def test_staff_can_pause_own_campus_queue(authenticated_client):
    """Verify staff can pause own campus queue."""
    paused_queue = {
        **QUEUE_RESPONSE,
        "is_paused": True,
    }

    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.set_queue_paused",
            return_value=paused_queue,
        ) as mock_pause,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/queue-123/pause?is_paused=true",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["is_paused"] is True
    mock_pause.assert_called_once_with(
        queue_id="queue-123",
        is_paused=True,
        campus_id="campus-123",
    )


def test_student_cannot_pause_queue(authenticated_client):
    """Verify student cannot pause queue."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.set_queue_paused",
        ) as mock_pause,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/queue-123/pause?is_paused=true",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    mock_pause.assert_not_called()


def test_suspended_staff_cannot_access_queues(authenticated_client):
    """Verify suspended staff cannot access queues."""
    with (
        authenticate_role("STAFF", status="SUSPENDED"),
        patch(
            "app.api.v1.queues.list_queues",
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/queues",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"
    mock_list.assert_not_called()


def test_queue_list_accepts_cursor_and_keeps_list_response_compatibility(
    authenticated_client,
):
    """Verify queue list accepts cursor and keeps list response compatibility."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.list_queues",
            return_value=[QUEUE_RESPONSE],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/queues?limit=10&start_after=queue-previous",
            headers={"Authorization": "Bearer queue-test-token"},
        )

    assert response.status_code == 200
    assert isinstance(response.json(), list)
    mock_list.assert_called_once_with(
        campus_id="campus-123",
        active_only=True,
        limit=10,
        start_after="queue-previous",
    )


def test_queue_list_rejects_cursor_outside_current_query(authenticated_client):
    """Verify queue list rejects cursor outside current query."""
    from app.core.firestore_pagination import InvalidPaginationCursorError

    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.list_queues",
            side_effect=InvalidPaginationCursorError("invalid cursor"),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/queues?start_after=other-campus-queue",
            headers={"Authorization": "Bearer queue-test-token"},
        )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_PAGINATION_CURSOR"


def test_unauthenticated_user_cannot_list_queues(authenticated_client):
    """Verify unauthenticated user cannot list queues."""
    response = authenticated_client.get("/api/v1/queues")

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "MISSING_TOKEN"


def test_missing_queue_returns_404(authenticated_client):
    """Verify missing queue returns 404."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue",
            return_value=None,
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/queues/missing-queue",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "QUEUE_NOT_FOUND"


# Queue entry lifecycle API tests

ENTRY_RESPONSE = {
    "id": "entry-123",
    "queue_id": "queue-123",
    "token_number": 7,
    "status": "WAITING",
    "estimated_wait_minutes": 20,
    "joined_at": "2026-11-27T10:00:00Z",
}

AUTH_HEADERS = {"Authorization": "Bearer valid-test-token"}


def test_student_can_list_own_active_entries(authenticated_client):
    """Verify student can list own active entries."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.list_my_active_entries",
            return_value=[ENTRY_RESPONSE],
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/my-entries",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["prediction_source"] == "fallback"
    mock_list.assert_called_once_with(student_uid=TEST_USER["uid"])


def test_staff_cannot_list_student_entries(authenticated_client):
    """Verify staff cannot list student entries."""
    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.list_my_active_entries",
        ) as mock_list,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/my-entries",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    mock_list.assert_not_called()


def test_student_can_cancel_own_entry(authenticated_client):
    """Verify student can cancel own entry."""
    cancelled_entry = {**ENTRY_RESPONSE, "status": "CANCELLED"}

    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.cancel_queue_entry",
            return_value=cancelled_entry,
        ) as mock_cancel,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/entry-123/cancel",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"
    mock_cancel.assert_called_once_with(
        entry_id="entry-123",
        student_uid=TEST_USER["uid"],
    )


def test_staff_cannot_cancel_student_entry(authenticated_client):
    """Verify staff cannot cancel student entry."""
    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.cancel_queue_entry",
        ) as mock_cancel,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/entry-123/cancel",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    mock_cancel.assert_not_called()


def test_staff_can_start_serving_own_campus_entry(authenticated_client):
    """Verify staff can start serving own campus entry."""
    serving_entry = {**ENTRY_RESPONSE, "status": "SERVING"}

    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.start_serving",
            return_value=serving_entry,
        ) as mock_serve,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/entry-123/serve",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["status"] == "SERVING"
    mock_serve.assert_called_once_with(
        entry_id="entry-123",
        campus_id="campus-123",
    )


def test_admin_can_start_serving_entry_globally(authenticated_client):
    """Verify admin can start serving entry globally."""
    serving_entry = {**ENTRY_RESPONSE, "status": "SERVING"}

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.start_serving",
            return_value=serving_entry,
        ) as mock_serve,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/entry-123/serve",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    mock_serve.assert_called_once_with(
        entry_id="entry-123",
        campus_id=None,
    )


def test_staff_without_campus_cannot_start_serving(authenticated_client):
    """Verify staff without campus cannot start serving."""
    with (
        user_profile_patch(
            TEST_USER,
            "STAFF",
            campus_id=None,
            include_campus_id=True,
        ),
        patch(
            "app.api.v1.queues.start_serving",
        ) as mock_serve,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/entry-123/serve",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_ASSIGNED"
    mock_serve.assert_not_called()


def test_student_cannot_start_serving(authenticated_client):
    """Verify student cannot start serving."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.start_serving",
        ) as mock_serve,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/entry-123/serve",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    mock_serve.assert_not_called()


def test_staff_can_complete_serving_entry(authenticated_client):
    """Verify staff can complete serving entry."""
    completed_entry = {**ENTRY_RESPONSE, "status": "COMPLETED"}

    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.complete_queue_entry",
            return_value=completed_entry,
        ) as mock_complete,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/entry-123/complete",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["status"] == "COMPLETED"
    mock_complete.assert_called_once_with(
        entry_id="entry-123",
        campus_id="campus-123",
    )


def test_admin_can_complete_entry_globally(authenticated_client):
    """Verify admin can complete entry globally."""
    completed_entry = {**ENTRY_RESPONSE, "status": "COMPLETED"}

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.complete_queue_entry",
            return_value=completed_entry,
        ) as mock_complete,
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/entry-123/complete",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    mock_complete.assert_called_once_with(
        entry_id="entry-123",
        campus_id=None,
    )


def test_serving_missing_entry_returns_404(authenticated_client):
    """Verify serving missing entry returns 404."""
    from app.modules.queues.entry_service import QueueEntryNotFoundError

    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.start_serving",
            side_effect=QueueEntryNotFoundError(),
        ),
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/missing-entry/serve",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "ENTRY_NOT_FOUND"


def test_serving_invalid_entry_state_returns_409(authenticated_client):
    """Verify serving invalid entry state returns 409."""
    from app.modules.queues.entry_service import QueueEntryStateError

    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.start_serving",
            side_effect=QueueEntryStateError(),
        ),
    ):
        response = authenticated_client.patch(
            "/api/v1/queues/entries/entry-123/serve",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "INVALID_ENTRY_STATE"


# Queue status and prediction API tests

QUEUE_STATUS_RESPONSE = {
    "queue_id": "queue-123",
    "waiting_count": 4,
    "serving_token_number": 5,
    "estimated_wait_minutes": 25,
    "prediction_source": "ml",
    "is_paused": False,
    "is_active": True,
}


def test_student_can_get_own_campus_queue_status(authenticated_client):
    """Verify student can get own campus queue status."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_status",
            return_value=QUEUE_STATUS_RESPONSE,
        ) as mock_status,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/status",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json() == QUEUE_STATUS_RESPONSE

    mock_status.assert_called_once_with(
        queue_id="queue-123",
        campus_id="campus-123",
    )


def test_admin_can_get_queue_status_globally(authenticated_client):
    """Verify admin can get queue status globally."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.get_queue_status",
            return_value=QUEUE_STATUS_RESPONSE,
        ) as mock_status,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/status",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    mock_status.assert_called_once_with(
        queue_id="queue-123",
        campus_id=None,
    )


def test_staff_without_campus_cannot_get_queue_status(authenticated_client):
    """Verify staff without campus cannot get queue status."""
    with (
        user_profile_patch(
            TEST_USER,
            "STAFF",
            campus_id=None,
            include_campus_id=True,
        ),
        patch(
            "app.api.v1.queues.get_queue_status",
        ) as mock_status,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/status",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_ASSIGNED"
    mock_status.assert_not_called()


def test_queue_status_from_another_campus_returns_404(authenticated_client):
    """Verify queue status from another campus returns 404."""
    from app.modules.queues.service import QueueCampusMismatchError

    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_status",
            side_effect=QueueCampusMismatchError(),
        ) as mock_status,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/status",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "QUEUE_NOT_FOUND"
    mock_status.assert_called_once_with(
        queue_id="queue-123",
        campus_id="campus-123",
    )


def test_missing_queue_status_returns_404(authenticated_client):
    """Verify missing queue status returns 404."""
    from app.modules.queues.service import QueueNotFoundError

    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_status",
            side_effect=QueueNotFoundError(),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/queues/missing-queue/status",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "QUEUE_NOT_FOUND"


def test_unauthenticated_user_cannot_get_queue_status(authenticated_client):
    """Verify unauthenticated user cannot get queue status."""
    with patch(
        "app.api.v1.queues.get_queue_status",
    ) as mock_status:
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/status",
        )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "MISSING_TOKEN"
    mock_status.assert_not_called()


# Queue analytics API tests

QUEUE_ANALYTICS_RESPONSE = {
    "queue_id": "queue-123",
    "campus_id": "campus-123",
    "period_days": 7,
    "total_entries": 10,
    "completed_count": 7,
    "cancelled_count": 1,
    "waiting_count": 1,
    "serving_count": 1,
    "average_wait_seconds": 300.0,
    "average_service_seconds": 240.0,
    "completion_rate_percent": 70.0,
    "hourly_distribution": [0] * 24,
    "daily_stats": [
        {
            "date": "2026-11-29",
            "total_entries": 10,
            "completed_count": 7,
            "cancelled_count": 1,
            "average_wait_seconds": 300.0,
            "average_service_seconds": 240.0,
        }
    ],
}


def test_student_can_get_own_campus_queue_analytics(authenticated_client):
    """Verify student can get own campus queue analytics."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_analytics",
            return_value=QUEUE_ANALYTICS_RESPONSE,
        ) as mock_analytics,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/analytics?days=7",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json() == QUEUE_ANALYTICS_RESPONSE
    mock_analytics.assert_called_once_with(
        queue_id="queue-123",
        campus_id="campus-123",
        days=7,
    )


def test_admin_can_get_queue_analytics_globally(authenticated_client):
    """Verify admin can get queue analytics globally."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.get_queue_analytics",
            return_value=QUEUE_ANALYTICS_RESPONSE,
        ) as mock_analytics,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/analytics",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    mock_analytics.assert_called_once_with(
        queue_id="queue-123",
        campus_id=None,
        days=7,
    )


def test_staff_without_campus_cannot_get_queue_analytics(authenticated_client):
    """Verify staff without campus cannot get queue analytics."""
    with (
        user_profile_patch(
            TEST_USER,
            "STAFF",
            campus_id=None,
            include_campus_id=True,
        ),
        patch(
            "app.api.v1.queues.get_queue_analytics",
        ) as mock_analytics,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/analytics",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_ASSIGNED"
    mock_analytics.assert_not_called()


def test_queue_analytics_from_another_campus_returns_404(authenticated_client):
    """Verify queue analytics from another campus returns 404."""
    from app.modules.queues.service import QueueCampusMismatchError

    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_analytics",
            side_effect=QueueCampusMismatchError(),
        ) as mock_analytics,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/analytics",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "QUEUE_NOT_FOUND"
    mock_analytics.assert_called_once_with(
        queue_id="queue-123",
        campus_id="campus-123",
        days=7,
    )


def test_missing_queue_analytics_returns_404(authenticated_client):
    """Verify missing queue analytics returns 404."""
    from app.modules.queues.service import QueueNotFoundError

    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_analytics",
            side_effect=QueueNotFoundError(),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/queues/missing-queue/analytics",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "QUEUE_NOT_FOUND"


@pytest.mark.parametrize("days", [0, 91, -1])
def test_queue_analytics_rejects_invalid_period(authenticated_client, days):
    """Verify queue analytics rejects invalid period."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_analytics",
        ) as mock_analytics,
    ):
        response = authenticated_client.get(
            f"/api/v1/queues/queue-123/analytics?days={days}",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 422
    mock_analytics.assert_not_called()


# Queue ML model training API tests


def test_student_cannot_train_queue_model(authenticated_client):
    """Verify student cannot train queue model."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.train_wait_time_model",
        ) as mock_train,
    ):
        response = authenticated_client.post(
            "/api/v1/queues/queue-123/train-model",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    mock_train.assert_not_called()


def test_staff_cannot_train_queue_model(authenticated_client):
    """Verify staff cannot train queue model."""
    with (
        authenticate_role("STAFF"),
        patch(
            "app.api.v1.queues.train_wait_time_model",
        ) as mock_train,
    ):
        response = authenticated_client.post(
            "/api/v1/queues/queue-123/train-model",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    mock_train.assert_not_called()


def test_missing_queue_training_returns_404(authenticated_client):
    """Verify missing queue training returns 404."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.get_queue",
            return_value=None,
        ),
        patch(
            "app.api.v1.queues.train_wait_time_model",
        ) as mock_train,
    ):
        response = authenticated_client.post(
            "/api/v1/queues/missing-queue/train-model",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "QUEUE_NOT_FOUND"
    mock_train.assert_not_called()


@pytest.mark.parametrize(
    "training_status",
    ["insufficient_data", "rejected"],
)
def test_unapproved_model_is_not_saved(
    authenticated_client,
    training_status,
):
    """Verify unapproved model is not saved."""
    training_result = {
        "status": training_status,
        "queue_id": "queue-123",
        "valid_records": 12,
        "minimum_required": 30,
    }

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.get_queue",
            return_value=QUEUE_RESPONSE,
        ),
        patch(
            "app.api.v1.queues.train_wait_time_model",
            return_value=training_result,
        ) as mock_train,
        patch(
            "app.api.v1.queues.save_approved_model",
        ) as mock_save,
    ):
        response = authenticated_client.post(
            "/api/v1/queues/queue-123/train-model",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["status"] == training_status
    assert response.json()["artifact_saved"] is False
    mock_train.assert_called_once_with("queue-123")
    mock_save.assert_not_called()


def test_approved_model_is_saved_and_returned_without_model_object(
    authenticated_client,
):
    """Verify approved model is saved and returned without model object."""
    model = object()
    training_result = {
        "status": "approved",
        "queue_id": "queue-123",
        "total_records": 100,
        "training_records": 80,
        "testing_records": 20,
        "evaluation": {
            "mae_seconds": 120.0,
            "rmse_seconds": 150.0,
            "r2_score": 0.75,
            "baseline_mae_seconds": 200.0,
            "approved": True,
        },
        "model": model,
    }

    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.get_queue",
            return_value=QUEUE_RESPONSE,
        ),
        patch(
            "app.api.v1.queues.train_wait_time_model",
            return_value=training_result,
        ) as mock_train,
        patch(
            "app.api.v1.queues.save_approved_model",
        ) as mock_save,
    ):
        response = authenticated_client.post(
            "/api/v1/queues/queue-123/train-model",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert response.json()["artifact_saved"] is True
    assert response.json()["evaluation"]["approved"] is True
    assert "model" not in response.json()

    mock_train.assert_called_once_with("queue-123")
    mock_save.assert_called_once_with(training_result)


# Queue insights API tests

QUEUE_INSIGHTS_RESPONSE = {
    "queue_id": "queue-123",
    "campus_id": "campus-123",
    "period_days": 7,
    "total_entries": 10,
    "peak_hour_utc": 10,
    "peak_hour_entries": 5,
    "average_wait_seconds": 300.0,
    "average_service_seconds": 240.0,
    "completion_rate_percent": 70.0,
    "recommendations": ["Consider additional staffing around 10:00 UTC."],
}

CAMPUS_INSIGHTS_RESPONSE = {
    "campus_id": "campus-123",
    "period_days": 7,
    "total_queues": 1,
    "total_entries": 10,
    "busiest_queue_id": "queue-123",
    "busiest_queue_name": "Library Queue",
    "busiest_queue_entries": 10,
    "peak_hour_utc": 10,
    "peak_hour_entries": 5,
    "average_wait_seconds": 300.0,
    "average_service_seconds": 240.0,
    "completion_rate_percent": 70.0,
    "queues": [
        {
            "queue_id": "queue-123",
            "name": "Library Queue",
            "total_entries": 10,
            "completed_count": 7,
            "average_wait_seconds": 300.0,
            "average_service_seconds": 240.0,
            "completion_rate_percent": 70.0,
        }
    ],
    "recommendations": ["Review the busiest queue's staffing."],
}


def test_student_can_get_own_queue_insights(authenticated_client):
    """Verify student can get own queue insights."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_insights",
            return_value=QUEUE_INSIGHTS_RESPONSE,
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/insights?days=7",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json() == QUEUE_INSIGHTS_RESPONSE
    mock_insights.assert_called_once_with(
        queue_id="queue-123",
        campus_id="campus-123",
        days=7,
    )


def test_admin_can_get_queue_insights_globally(authenticated_client):
    """Verify admin can get queue insights globally."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.get_queue_insights",
            return_value=QUEUE_INSIGHTS_RESPONSE,
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/insights",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    mock_insights.assert_called_once_with(
        queue_id="queue-123",
        campus_id=None,
        days=7,
    )


def test_queue_insights_from_another_campus_returns_404(authenticated_client):
    """Verify queue insights from another campus returns 404."""
    from app.modules.queues.service import QueueCampusMismatchError

    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_insights",
            side_effect=QueueCampusMismatchError(),
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/insights",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "QUEUE_NOT_FOUND"
    mock_insights.assert_called_once_with(
        queue_id="queue-123",
        campus_id="campus-123",
        days=7,
    )


def test_staff_without_campus_cannot_get_queue_insights(authenticated_client):
    """Verify staff without campus cannot get queue insights."""
    with (
        user_profile_patch(
            TEST_USER,
            "STAFF",
            campus_id=None,
            include_campus_id=True,
        ),
        patch(
            "app.api.v1.queues.get_queue_insights",
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/queue-123/insights",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_ASSIGNED"
    mock_insights.assert_not_called()


@pytest.mark.parametrize("days", [0, 91, -1])
def test_queue_insights_reject_invalid_period(authenticated_client, days):
    """Verify queue insights reject invalid period."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_queue_insights",
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            f"/api/v1/queues/queue-123/insights?days={days}",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 422
    mock_insights.assert_not_called()


def test_student_can_get_own_campus_queue_insights(authenticated_client):
    """Verify student can get own campus queue insights."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_campus",
            return_value={"id": "campus-123"},
        ) as mock_get_campus,
        patch(
            "app.api.v1.queues.get_campus_queue_insights",
            return_value=CAMPUS_INSIGHTS_RESPONSE,
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/insights/campus?days=7",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json() == CAMPUS_INSIGHTS_RESPONSE
    mock_get_campus.assert_called_once_with("campus-123")
    mock_insights.assert_called_once_with(
        campus_id="campus-123",
        days=7,
    )


def test_student_cannot_override_campus_for_campus_insights(
    authenticated_client,
):
    """Verify student cannot override campus for campus insights."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_campus",
        ) as mock_get_campus,
        patch(
            "app.api.v1.queues.get_campus_queue_insights",
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/insights/campus?campus_id=another-campus",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_FOUND"
    mock_get_campus.assert_not_called()
    mock_insights.assert_not_called()


def test_admin_must_provide_campus_id_for_campus_insights(
    authenticated_client,
):
    """Verify admin must provide campus id for campus insights."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.get_campus",
        ) as mock_get_campus,
        patch(
            "app.api.v1.queues.get_campus_queue_insights",
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/insights/campus",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "CAMPUS_ID_REQUIRED"
    mock_get_campus.assert_not_called()
    mock_insights.assert_not_called()


def test_admin_can_get_insights_for_requested_campus(authenticated_client):
    """Verify admin can get insights for requested campus."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.get_campus",
            return_value={"id": "campus-456"},
        ) as mock_get_campus,
        patch(
            "app.api.v1.queues.get_campus_queue_insights",
            return_value={
                **CAMPUS_INSIGHTS_RESPONSE,
                "campus_id": "campus-456",
                "period_days": 14,
            },
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/insights/campus?campus_id=campus-456&days=14",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["campus_id"] == "campus-456"
    assert response.json()["period_days"] == 14
    mock_get_campus.assert_called_once_with("campus-456")
    mock_insights.assert_called_once_with(
        campus_id="campus-456",
        days=14,
    )


def test_admin_getting_insights_for_missing_campus_returns_404(
    authenticated_client,
):
    """Verify admin getting insights for missing campus returns 404."""
    with (
        authenticate_role("ADMIN"),
        patch(
            "app.api.v1.queues.get_campus",
            return_value=None,
        ) as mock_get_campus,
        patch(
            "app.api.v1.queues.get_campus_queue_insights",
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/insights/campus?campus_id=missing-campus",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_FOUND"
    mock_get_campus.assert_called_once_with("missing-campus")
    mock_insights.assert_not_called()


def test_staff_without_campus_cannot_get_campus_insights(authenticated_client):
    """Verify staff without campus cannot get campus insights."""
    with (
        user_profile_patch(
            TEST_USER,
            "STAFF",
            campus_id=None,
            include_campus_id=True,
        ),
        patch(
            "app.api.v1.queues.get_campus",
        ) as mock_get_campus,
        patch(
            "app.api.v1.queues.get_campus_queue_insights",
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            "/api/v1/queues/insights/campus",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAMPUS_NOT_ASSIGNED"
    mock_get_campus.assert_not_called()
    mock_insights.assert_not_called()


@pytest.mark.parametrize("days", [0, 91, -1])
def test_campus_insights_reject_invalid_period(authenticated_client, days):
    """Verify campus insights reject invalid period."""
    with (
        authenticate_role("STUDENT"),
        patch(
            "app.api.v1.queues.get_campus",
        ) as mock_get_campus,
        patch(
            "app.api.v1.queues.get_campus_queue_insights",
        ) as mock_insights,
    ):
        response = authenticated_client.get(
            f"/api/v1/queues/insights/campus?days={days}",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 422
    mock_get_campus.assert_not_called()
    mock_insights.assert_not_called()
