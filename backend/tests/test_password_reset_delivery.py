from fastapi.testclient import TestClient

from app.api.v1 import auth_v2
from app.core.config import settings
from app.core.email import EmailDeliveryError
from app.core.rate_limit import AUTH_POLICY, rate_limiter
from app.database.session import get_db
from app.main import app
from app.modules.auth_v2.service import AuthV2Service


def test_reset_request_hides_account_existence_and_invalidates_failed_delivery(
    monkeypatch,
    caplog,
):
    known_email = "known@example.com"
    invalidated_tokens = []

    async def issue_token(_service, email):
        return "sensitive-reset-token" if email == known_email else None

    async def invalidate_token(_service, token):
        invalidated_tokens.append(token)

    async def unavailable_delivery(*_args):
        raise EmailDeliveryError("SMTP delivery failed.")

    async def fake_db():
        yield object()

    monkeypatch.setattr(AuthV2Service, "request_password_reset", issue_token)
    monkeypatch.setattr(
        AuthV2Service,
        "invalidate_password_reset_token",
        invalidate_token,
    )
    monkeypatch.setattr(
        auth_v2,
        "send_password_reset_email",
        unavailable_delivery,
    )
    app.dependency_overrides[get_db] = fake_db
    try:
        with TestClient(app) as client:
            known = client.post(
                "/api/v1/auth-v2/password-reset/request",
                json={"email": known_email},
            )
            unknown = client.post(
                "/api/v1/auth-v2/password-reset/request",
                json={"email": "unknown@example.com"},
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert invalidated_tokens == ["sensitive-reset-token"]
    assert "sensitive-reset-token" not in caplog.text
    assert known_email not in caplog.text


def test_reset_request_keeps_auth_rate_limit_active(monkeypatch):
    async def no_account(_service, _email):
        return None

    async def fake_db():
        yield object()

    monkeypatch.setattr(AuthV2Service, "request_password_reset", no_account)
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    rate_limiter.clear()
    app.dependency_overrides[get_db] = fake_db
    try:
        with TestClient(app) as client:
            responses = [
                client.post(
                    "/api/v1/auth-v2/password-reset/request",
                    json={"email": f"missing-{index}@example.com"},
                )
                for index in range(AUTH_POLICY.requests)
            ]
            limited = client.post(
                "/api/v1/auth-v2/password-reset/request",
                json={"email": "missing-final@example.com"},
            )
    finally:
        app.dependency_overrides.pop(get_db, None)
        rate_limiter.clear()

    assert all(response.status_code == 200 for response in responses)
    assert limited.status_code == 429
