from unittest.mock import MagicMock, patch

import pytest
from google.api_core.exceptions import PermissionDenied
from fastapi.testclient import TestClient

from app.core import security
from app.core.config import Settings, settings
from app.main import app


client = TestClient(app, raise_server_exceptions=False)


def test_liveness_succeeds_when_firestore_is_unavailable():
    with patch(
        "app.api.v1.health.get_firestore_client",
        side_effect=RuntimeError("firestore credentials are private"),
    ):
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "application": settings.APP_NAME,
    }


def test_readiness_succeeds_when_firestore_is_reachable():
    with patch(
        "app.api.v1.health.get_firestore_client"
    ) as get_client:
        response = client.get("/api/v1/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    get_client.return_value.collection.assert_called_once_with("campuses")
    get_client.return_value.collection.return_value.limit.assert_called_once_with(1)
    get_client.return_value.collection.return_value.limit.return_value.get.assert_called_once_with(
        timeout=2
    )


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("private project details and credentials"),
        TimeoutError("private connection details"),
    ],
)
def test_readiness_fails_safely_when_firestore_is_unavailable(error):
    with patch(
        "app.api.v1.health.get_firestore_client",
        side_effect=error,
    ):
        response = client.get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {
        "detail": {
            "status": "unavailable",
            "code": "DEPENDENCY_UNAVAILABLE",
            "message": "A required service is temporarily unavailable.",
        }
    }
    assert str(error) not in response.text


def test_existing_health_endpoint_response_remains_compatible():
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
    assert response.json()["application"] == settings.APP_NAME


@pytest.mark.parametrize(
    "origin",
    ["http://localhost:5173", "http://127.0.0.1:5173"],
)
def test_vite_origins_allow_bearer_auth_preflight_without_cookie_credentials(
    origin,
):
    response = client.options(
        "/api/v1/auth/profile",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "authorization" in response.headers["access-control-allow-headers"].lower()
    assert "content-type" in response.headers["access-control-allow-headers"].lower()
    assert "GET" in response.headers["access-control-allow-methods"]
    assert "access-control-allow-credentials" not in response.headers


def test_unconfigured_development_origin_is_rejected():
    response = client.options(
        "/api/v1/auth/profile",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_unhandled_profile_sync_error_keeps_vite_cors_header():
    claims = {"uid": "cors-test-user", "email": "cors@example.test"}
    with patch.object(
        security,
        "get_firebase_app",
        return_value=object(),
    ), patch.object(
        security.auth,
        "verify_id_token",
        return_value=claims,
    ), patch(
        "app.api.v1.auth.sync_user_profile",
        side_effect=RuntimeError("Firestore unavailable"),
    ):
        response = client.post(
            "/api/v1/auth/profile/sync",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Authorization": "Bearer valid-test-token",
            },
        )

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"


def test_readiness_distinguishes_firebase_initialization_failure(caplog):
    with patch(
        "app.api.v1.health.get_firestore_client",
        side_effect=RuntimeError(
            "Firebase credential project does not match configuration."
        ),
    ):
        response = client.get("/api/v1/ready")

    assert response.status_code == 503
    assert "configured-project" not in response.text
    assert "firebase_project_mismatch" in caplog.text


def test_readiness_distinguishes_firestore_permission_failure(caplog):
    firestore_client = MagicMock()
    firestore_client.collection.return_value.limit.return_value.get.side_effect = (
        PermissionDenied("private IAM detail")
    )

    with patch(
        "app.api.v1.health.get_firestore_client",
        return_value=firestore_client,
    ):
        response = client.get("/api/v1/ready")

    assert response.status_code == 503
    assert "private IAM detail" not in response.text
    assert "firestore_permission_denied" in caplog.text


def test_readiness_distinguishes_firebase_initialization_failure(caplog):
    with patch(
        "app.api.v1.health.get_firestore_client",
        side_effect=RuntimeError(
            "Firebase credential project does not match configuration."
        ),
    ):
        response = client.get("/api/v1/ready")

    assert response.status_code == 503
    assert "configured-project" not in response.text
    assert "firebase_project_mismatch" in caplog.text


def test_readiness_distinguishes_firestore_permission_failure(caplog):
    firestore_client = MagicMock()
    firestore_client.collection.return_value.limit.return_value.get.side_effect = (
        PermissionDenied("private IAM detail")
    )

    with patch(
        "app.api.v1.health.get_firestore_client",
        return_value=firestore_client,
    ):
        response = client.get("/api/v1/ready")

    assert response.status_code == 503
    assert "private IAM detail" not in response.text
    assert "firestore_permission_denied" in caplog.text


@pytest.mark.parametrize("environment", ["testing", "production"])
def test_readiness_route_is_registered_for_supported_environments(
    environment,
):
    values = {"APP_ENV": environment, "_env_file": None}
    if environment == "production":
        values.update(
            FIREBASE_PROJECT_ID="example-project",
            CORS_ORIGINS=["https://campus.example.com"],
            USE_FIREBASE_EMULATORS=False,
            FIRESTORE_EMULATOR_HOST=None,
            FIREBASE_AUTH_EMULATOR_HOST=None,
        )

    configured = Settings(**values)

    assert configured.APP_ENV == environment
    with patch("app.api.v1.health.get_firestore_client"):
        response = client.get("/api/v1/ready")

    assert response.status_code == 200
