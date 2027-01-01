"""Provide test phase11 step5 security functionality and tests."""

import logging
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.core.config import settings
from app.main import app


@pytest.fixture
def authenticated_client(monkeypatch):
    """Perform the authenticated client operation."""
    monkeypatch.setattr(settings, "FCM_ENABLED", True)
    claims = {
        "uid": "maintenance-user",
        "email": "maintenance@example.com",
        "email_verified": True,
    }
    with (
        patch.object(
            security,
            "get_firebase_app",
            return_value=object(),
        ),
        patch.object(
            security.auth,
            "verify_id_token",
            return_value=claims,
        ),
    ):
        yield TestClient(app, raise_server_exceptions=False)


MAINTENANCE_PATHS = (
    "/api/v1/events/event-1/reconcile-registration-count",
    "/api/v1/notifications/admin/outbox/process",
)


@pytest.mark.parametrize("path", MAINTENANCE_PATHS)
def test_maintenance_endpoints_require_authentication(path):
    """Verify maintenance endpoints require authentication."""
    response = TestClient(app, raise_server_exceptions=False).post(path)

    assert response.status_code == 401


@pytest.mark.parametrize("path", MAINTENANCE_PATHS)
def test_maintenance_endpoints_reject_suspended_admin(
    authenticated_client,
    path,
):
    """Verify maintenance endpoints reject suspended admin."""
    with patch(
        "app.core.security.get_user_profile",
        return_value={
            "uid": "maintenance-user",
            "role": "ADMIN",
            "status": "SUSPENDED",
            "campusId": "campus-1",
        },
    ):
        response = authenticated_client.post(
            path,
            headers={"Authorization": "Bearer test-id-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"


@pytest.mark.parametrize("batch_size", ["0", "501", "not-a-number"])
def test_outbox_endpoint_rejects_invalid_batch_size(
    authenticated_client,
    batch_size,
):
    """Verify outbox endpoint rejects invalid batch size."""
    with (
        patch(
            "app.core.security.get_user_profile",
            return_value={
                "uid": "maintenance-user",
                "role": "ADMIN",
                "status": "ACTIVE",
                "campusId": "campus-1",
            },
        ),
        patch("app.api.v1.notifications.process_notification_outbox") as process,
    ):
        response = authenticated_client.post(
            f"/api/v1/notifications/admin/outbox/process?batch_size={batch_size}",
            headers={"Authorization": "Bearer test-id-token"},
        )

    assert response.status_code == 422
    process.assert_not_called()


@pytest.mark.parametrize(
    "batch_size",
    [1, settings.NOTIFICATION_OUTBOX_BATCH_SIZE],
)
def test_outbox_endpoint_accepts_batch_size_boundaries(
    authenticated_client,
    batch_size,
):
    """Verify outbox endpoint accepts batch size boundaries."""
    with (
        patch(
            "app.core.security.get_user_profile",
            return_value={
                "uid": "maintenance-user",
                "role": "ADMIN",
                "status": "ACTIVE",
                "campusId": "campus-1",
            },
        ),
        patch(
            "app.api.v1.notifications.process_notification_outbox",
            return_value={
                "processed": 0,
                "sent": 0,
                "suppressed": 0,
                "retried": 0,
                "failed": 0,
                "skipped": 0,
            },
        ) as process,
    ):
        response = authenticated_client.post(
            f"/api/v1/notifications/admin/outbox/process?batch_size={batch_size}",
            headers={"Authorization": "Bearer test-id-token"},
        )

    assert response.status_code == 200
    process.assert_called_once_with(batch_size)


def test_validation_error_does_not_echo_submitted_value(
    authenticated_client,
):
    """Verify validation error does not echo submitted value."""
    supplied_value = "firebase-secret-token-value"
    with patch(
        "app.core.security.get_user_profile",
        return_value={
            "uid": "maintenance-user",
            "role": "ADMIN",
            "status": "ACTIVE",
            "campusId": "campus-1",
        },
    ):
        response = authenticated_client.post(
            f"/api/v1/notifications/admin/outbox/process?batch_size={supplied_value}",
            headers={"Authorization": "Bearer test-id-token"},
        )

    assert response.status_code == 422
    assert supplied_value not in response.text
    assert "input" not in response.json()["detail"][0]


def test_unexpected_error_response_and_log_are_safe(
    authenticated_client,
    caplog,
):
    """Verify unexpected error response and log are safe."""
    secret = "password=private-value token=private-token"
    with (
        patch(
            "app.core.security.get_user_profile",
            side_effect=RuntimeError(secret),
        ),
        caplog.at_level(logging.ERROR),
    ):
        response = authenticated_client.get(
            "/api/v1/notifications",
            headers={"Authorization": "Bearer test-id-token"},
        )

    assert response.status_code == 500
    assert "INTERNAL_SERVER_ERROR" in response.text
    assert secret not in response.text
    assert "private-value" not in caplog.text
    assert "private-token" not in caplog.text
    assert "RuntimeError" in caplog.text


def test_event_reconciliation_api_maps_cross_campus_access_to_not_found(
    authenticated_client,
):
    """Verify event reconciliation api maps cross campus access to not found."""
    from app.modules.events.service import EventCampusMismatchError

    with (
        patch(
            "app.core.security.get_user_profile",
            return_value={
                "uid": "maintenance-user",
                "role": "ADMIN",
                "status": "ACTIVE",
                "campusId": "campus-1",
            },
        ),
        patch(
            "app.api.v1.events.reconcile_event_registration_count",
            side_effect=EventCampusMismatchError("Event belongs to another campus."),
        ),
    ):
        response = authenticated_client.post(
            MAINTENANCE_PATHS[0],
            headers={"Authorization": "Bearer test-id-token"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "EVENT_NOT_FOUND"
