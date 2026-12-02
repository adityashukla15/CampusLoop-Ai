from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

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


@pytest.mark.parametrize("environment", ["testing", "production"])
def test_readiness_route_is_registered_for_supported_environments(
    environment,
):
    values = {"APP_ENV": environment, "_env_file": None}
    if environment == "production":
        values.update(
            FIREBASE_PROJECT_ID="example-project",
            CORS_ORIGINS=["https://campus.example.com"],
        )

    configured = Settings(**values)

    assert configured.APP_ENV == environment
    with patch("app.api.v1.health.get_firestore_client"):
        response = client.get("/api/v1/ready")

    assert response.status_code == 200
