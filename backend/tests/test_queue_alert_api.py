from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core import security
from app.modules.queues.entry_schemas import PredictionSource


TEST_USER = {
    "uid": "queue-alert-test-user",
    "email": "alerts@example.com",
    "email_verified": True,
}

QUEUE_RESPONSE = {
    "id": "queue-123",
    "campus_id": "campus-123",
    "name": "Library Queue",
    "description": "Library service counter",
    "estimated_service_minutes": 10,
    "max_capacity": 50,
    "is_active": True,
    "is_paused": False,
    "created_at": "2026-11-25T10:00:00Z",
    "updated_at": "2026-11-25T10:00:00Z",
}

ALERT_RESPONSE = {
    "queue_id": "queue-123",
    "queue_name": "Library Queue",
    "evaluated_at": "2026-11-29T12:00:00Z",
    "waiting_count": 12,
    "active_count": 15,
    "max_capacity": 50,
    "estimated_wait_minutes": 35,
    "prediction_source": PredictionSource.ML,
    "capacity_utilization_percent": 30.0,
    "triggered_alerts": ["QUEUE_DELAYED"],
    "recipients_targeted": 12,
    "notifications_processed": 12,
    "historical_average_wait_seconds": 420.0,
    "historical_recommendations": [
        "Consider adding another staff member."
    ],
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


def make_profile(role, status="ACTIVE", campus_id="campus-123"):
    return {
        "uid": TEST_USER["uid"],
        "role": role,
        "status": status,
        "campusId": campus_id,
    }


def authenticate_role(role, status="ACTIVE", campus_id="campus-123"):
    return patch(
        "app.core.security.get_user_profile",
        return_value=make_profile(role, status, campus_id),
    )


AUTH_HEADERS = {
    "Authorization": "Bearer valid-test-token",
}


def test_staff_can_evaluate_alerts_for_own_campus(authenticated_client):
    with authenticate_role("STAFF"), patch(
        "app.api.v1.queues.get_queue",
        return_value=QUEUE_RESPONSE,
    ), patch(
        "app.api.v1.queues.evaluate_queue_alerts",
        return_value=ALERT_RESPONSE,
    ) as mock_evaluate:
        response = authenticated_client.post(
            "/api/v1/queues/queue-123/alerts/evaluate",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["queue_id"] == "queue-123"
    assert response.json()["triggered_alerts"] == ["QUEUE_DELAYED"]
    assert response.json()["prediction_source"] == "ml"

    mock_evaluate.assert_called_once_with(
        queue_id="queue-123",
        campus_id="campus-123",
        delay_threshold_minutes=30,
        overload_threshold_percent=80,
    )


def test_admin_can_evaluate_alerts_globally(authenticated_client):
    with authenticate_role("ADMIN"), patch(
        "app.api.v1.queues.get_queue",
        return_value=QUEUE_RESPONSE,
    ), patch(
        "app.api.v1.queues.evaluate_queue_alerts",
        return_value=ALERT_RESPONSE,
    ) as mock_evaluate:
        response = authenticated_client.post(
            "/api/v1/queues/queue-123/alerts/evaluate",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200

    mock_evaluate.assert_called_once_with(
        queue_id="queue-123",
        campus_id=None,
        delay_threshold_minutes=30,
        overload_threshold_percent=80,
    )


def test_custom_alert_thresholds_are_passed_to_service(authenticated_client):
    with authenticate_role("STAFF"), patch(
        "app.api.v1.queues.get_queue",
        return_value=QUEUE_RESPONSE,
    ), patch(
        "app.api.v1.queues.evaluate_queue_alerts",
        return_value=ALERT_RESPONSE,
    ) as mock_evaluate:
        response = authenticated_client.post(
            "/api/v1/queues/queue-123/alerts/evaluate"
            "?delay_threshold_minutes=45"
            "&overload_threshold_percent=90",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200

    mock_evaluate.assert_called_once_with(
        queue_id="queue-123",
        campus_id="campus-123",
        delay_threshold_minutes=45,
        overload_threshold_percent=90,
    )


def test_student_cannot_evaluate_queue_alerts(authenticated_client):
    with authenticate_role("STUDENT"), patch(
        "app.api.v1.queues.evaluate_queue_alerts",
    ) as mock_evaluate:
        response = authenticated_client.post(
            "/api/v1/queues/queue-123/alerts/evaluate",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 403
    mock_evaluate.assert_not_called()


def test_staff_cannot_evaluate_alerts_for_another_campus(
    authenticated_client,
):
    other_campus_queue = {
        **QUEUE_RESPONSE,
        "campus_id": "another-campus",
    }

    with authenticate_role("STAFF"), patch(
        "app.api.v1.queues.get_queue",
        return_value=other_campus_queue,
    ), patch(
        "app.api.v1.queues.evaluate_queue_alerts",
    ) as mock_evaluate:
        response = authenticated_client.post(
            "/api/v1/queues/queue-123/alerts/evaluate",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    mock_evaluate.assert_not_called()


def test_missing_queue_returns_404(authenticated_client):
    with authenticate_role("STAFF"), patch(
        "app.api.v1.queues.get_queue",
        return_value=None,
    ), patch(
        "app.api.v1.queues.evaluate_queue_alerts",
    ) as mock_evaluate:
        response = authenticated_client.post(
            "/api/v1/queues/missing-queue/alerts/evaluate",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "QUEUE_NOT_FOUND"
    mock_evaluate.assert_not_called()


@pytest.mark.parametrize(
    "query",
    [
        "?delay_threshold_minutes=0",
        "?delay_threshold_minutes=241",
        "?overload_threshold_percent=0",
        "?overload_threshold_percent=101",
    ],
)
def test_invalid_alert_thresholds_return_422(
    authenticated_client,
    query,
):
    with authenticate_role("STAFF"):
        response = authenticated_client.post(
            f"/api/v1/queues/queue-123/alerts/evaluate{query}",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 422


def test_unauthenticated_user_cannot_evaluate_alerts(authenticated_client):
    response = authenticated_client.post(
        "/api/v1/queues/queue-123/alerts/evaluate",
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "MISSING_TOKEN"
