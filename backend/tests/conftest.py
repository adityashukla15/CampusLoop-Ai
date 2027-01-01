"""Provide conftest functionality and tests."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.core.config import settings


@pytest.fixture(autouse=True)
def disable_rate_limiting_for_backend_tests(monkeypatch):
    """Keep unrelated API tests independent of process-local counters."""

    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)


@pytest.fixture
def authenticated_client(request):
    """Provide an authenticated client for API tests."""
    module = request.module
    test_user = getattr(module, "TEST_USER")
    application = getattr(module, "AUTH_TEST_APPLICATION")
    client = (
        application if isinstance(application, TestClient) else TestClient(application)
    )

    with (
        patch.object(
            security,
            "get_firebase_app",
            return_value=object(),
        ),
        patch.object(
            security.auth,
            "verify_id_token",
            return_value=test_user,
        ),
    ):
        yield client
