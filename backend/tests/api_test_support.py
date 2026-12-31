"""Shared fixtures and response data for API tests."""

from unittest.mock import patch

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
