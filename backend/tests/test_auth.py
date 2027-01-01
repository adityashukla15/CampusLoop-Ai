"""Provide test auth functionality and tests."""

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.core import security


client = TestClient(app)


def test_missing_token():
    """Verify missing token."""
    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "MISSING_TOKEN"


def test_invalid_token():
    """Verify invalid token."""
    with (
        patch.object(
            security,
            "get_firebase_app",
            return_value=object(),
        ),
        patch.object(
            security.auth,
            "verify_id_token",
            side_effect=security.auth.InvalidIdTokenError("Invalid token"),
        ),
    ):
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer invalid-token"},
        )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_TOKEN"


def test_valid_token_get_me():
    """Verify valid token get me."""
    claims = {
        "uid": "test-user-123",
        "email": "test@example.com",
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
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "uid": "test-user-123",
        "email": "test@example.com",
        "email_verified": True,
        "authenticated": True,
    }


def test_valid_token_verify_endpoint():
    """Verify valid token verify endpoint."""
    claims = {
        "uid": "test-user-123",
        "email": "test@example.com",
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
        response = client.post(
            "/api/v1/auth/verify",
            headers={"Authorization": "Bearer valid-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["message"] == "Authentication successful."
    assert response.json()["uid"] == "test-user-123"


def test_expired_token():
    """Verify expired token."""
    with (
        patch.object(
            security,
            "get_firebase_app",
            return_value=object(),
        ),
        patch.object(
            security.auth,
            "verify_id_token",
            side_effect=security.auth.ExpiredIdTokenError(
                "Token expired",
                None,
            ),
        ),
    ):
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer expired-token"},
        )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "TOKEN_EXPIRED"


def test_revoked_token():
    """Verify revoked token."""
    with (
        patch.object(
            security,
            "get_firebase_app",
            return_value=object(),
        ),
        patch.object(
            security.auth,
            "verify_id_token",
            side_effect=security.auth.RevokedIdTokenError("Token revoked"),
        ),
    ):
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer revoked-token"},
        )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "TOKEN_REVOKED"


def test_disabled_user():
    """Verify disabled user."""
    with (
        patch.object(
            security,
            "get_firebase_app",
            return_value=object(),
        ),
        patch.object(
            security.auth,
            "verify_id_token",
            side_effect=security.auth.UserDisabledError("User disabled"),
        ),
    ):
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer disabled-user-token"},
        )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "USER_DISABLED"


def test_health_endpoint_is_public():
    """Verify health endpoint is public."""
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
