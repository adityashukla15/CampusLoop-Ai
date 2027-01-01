"""Shared fixtures and response data for API tests."""

from contextlib import contextmanager
from unittest.mock import patch

from fastapi.testclient import TestClient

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


@contextmanager
def authenticated_test_client(
    security_module,
    app,
    uid: str,
    email: str,
    *,
    raise_server_exceptions: bool = True,
):
    """Provide an authenticated client with deterministic Firebase claims."""
    claims = {
        "uid": uid,
        "email": email,
        "email_verified": True,
    }
    with (
        patch.object(
            security_module,
            "get_firebase_app",
            return_value=object(),
        ),
        patch.object(
            security_module.auth,
            "verify_id_token",
            return_value=claims,
        ),
    ):
        yield TestClient(app, raise_server_exceptions=raise_server_exceptions)


def user_profile_patch(
    test_user: dict[str, object],
    role: str = "STUDENT",
    status: str = "ACTIVE",
    campus_id: str | None = None,
    *,
    include_campus_id: bool = False,
):
    """Patch the legacy profile lookup with a test user's profile."""
    profile = {
        "uid": test_user["uid"],
        "role": role,
        "status": status,
    }
    if include_campus_id:
        profile["campusId"] = campus_id
    return patch(
        "app.core.security.get_user_profile",
        return_value=profile,
    )
