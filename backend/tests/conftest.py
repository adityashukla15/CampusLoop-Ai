import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def disable_rate_limiting_for_backend_tests(monkeypatch):
    """Keep unrelated API tests independent of process-local counters."""

    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
