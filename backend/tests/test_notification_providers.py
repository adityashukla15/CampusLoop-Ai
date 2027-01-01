"""Provide test notification providers functionality and tests."""

import json
import sys
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.modules.notifications.providers import (
    MAX_WEB_PUSH_PAYLOAD_BYTES,
    ProviderError,
    WebPushProvider,
    configured_notification_providers,
    notification_provider_status,
)


def _web_push_settings(**overrides):
    """Perform the web push settings operation."""
    values = {
        "APP_ENV": "testing",
        "WEB_PUSH_ENABLED": True,
        "WEB_PUSH_PUBLIC_KEY": "synthetic-public-vapid-key",
        "WEB_PUSH_PRIVATE_KEY": "synthetic-private-vapid-key",
        "WEB_PUSH_SUBJECT": "mailto:push@example.invalid",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_web_push_adapter_sends_encrypted_payload_using_vapid(monkeypatch):
    """Verify web push adapter sends encrypted payload using vapid."""
    captured = {}

    def fake_webpush(**kwargs):
        """Perform the fake webpush operation."""
        captured.update(kwargs)
        return SimpleNamespace(status_code=201)

    monkeypatch.setitem(
        sys.modules,
        "pywebpush",
        SimpleNamespace(
            WebPushException=type("WebPushException", (Exception,), {}),
            webpush=fake_webpush,
        ),
    )
    provider = WebPushProvider(_web_push_settings())
    result = provider.send(
        {
            "endpoint": "https://fcm.googleapis.com/fcm/send/synthetic",
            "expirationTime": None,
            "keys": {"p256dh": "synthetic-public", "auth": "synthetic-auth"},
        },
        "Synthetic title",
        "Synthetic body",
        {"kind": "test"},
    )

    assert result == {"status": "sent", "provider_message_id": None}
    assert captured["subscription_info"]["endpoint"].startswith("https://")
    assert captured["vapid_private_key"] == "synthetic-private-vapid-key"
    assert captured["vapid_claims"] == {"sub": "mailto:push@example.invalid"}
    assert captured["timeout"] == 10
    assert json.loads(captured["data"]) == {
        "title": "Synthetic title",
        "body": "Synthetic body",
        "data": {"kind": "test"},
    }
    assert captured["ttl"] == 60


@pytest.mark.parametrize(
    ("status_code", "retryable", "invalid_subscription", "expected_code"),
    [
        (410, False, True, "WEB_PUSH_SUBSCRIPTION_EXPIRED"),
        (503, True, False, "WEB_PUSH_SERVICE_UNAVAILABLE"),
        (403, False, False, "WEB_PUSH_HTTP_403"),
    ],
)
def test_web_push_provider_classifies_service_responses(
    monkeypatch,
    status_code,
    retryable,
    invalid_subscription,
    expected_code,
):
    """Verify web push provider classifies service responses."""

    class MockWebPushException(Exception):
        """Represent MockWebPushException data and behavior."""

        response = SimpleNamespace(status_code=status_code)

    def fail_webpush(**_kwargs):
        """Perform the fail webpush operation."""
        raise MockWebPushException()

    monkeypatch.setitem(
        sys.modules,
        "pywebpush",
        SimpleNamespace(
            WebPushException=MockWebPushException,
            webpush=fail_webpush,
        ),
    )
    provider = WebPushProvider(_web_push_settings())

    with pytest.raises(ProviderError) as raised:
        provider.send(
            {
                "endpoint": "https://fcm.googleapis.com/fcm/send/synthetic",
                "keys": {"p256dh": "synthetic-public", "auth": "synthetic-auth"},
            },
            "title",
            "body",
            {},
        )

    assert raised.value.code == expected_code
    assert raised.value.retryable is retryable
    assert raised.value.invalid_subscription is invalid_subscription


def test_web_push_rejects_oversized_payload_without_provider_call(monkeypatch):
    """Verify web push rejects oversized payload without provider call."""
    called = False

    def unexpected_webpush(**_kwargs):
        """Perform the unexpected webpush operation."""
        nonlocal called
        called = True

    monkeypatch.setitem(
        sys.modules,
        "pywebpush",
        SimpleNamespace(
            WebPushException=type("WebPushException", (Exception,), {}),
            webpush=unexpected_webpush,
        ),
    )
    provider = WebPushProvider(_web_push_settings())

    with pytest.raises(ProviderError, match="WEB_PUSH_PAYLOAD_TOO_LARGE") as raised:
        provider.send(
            {
                "endpoint": "https://fcm.googleapis.com/fcm/send/synthetic",
                "keys": {"p256dh": "synthetic-public", "auth": "synthetic-auth"},
            },
            "title",
            "x" * MAX_WEB_PUSH_PAYLOAD_BYTES,
            {},
        )

    assert raised.value.retryable is False
    assert called is False


def test_missing_web_push_configuration_is_explicit():
    """Verify missing web push configuration is explicit."""
    config = _web_push_settings(
        WEB_PUSH_ENABLED=True,
        WEB_PUSH_PUBLIC_KEY=None,
        WEB_PUSH_PRIVATE_KEY=None,
    )

    assert configured_notification_providers(config) == {}
    status = notification_provider_status(config)
    assert status["enabled"] is False
    assert status["providers"]["web_push"]["status"] == "configuration_required"
    assert "in-app notifications remain available" in status["message"]
