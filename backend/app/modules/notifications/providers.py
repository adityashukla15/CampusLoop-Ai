"""Provide providers application functionality."""
import json
import re
from collections.abc import Mapping
from typing import Any, Protocol
from urllib.parse import urlsplit

from app.core.config import Settings, settings


MAX_WEB_PUSH_PAYLOAD_BYTES = 3800


class ProviderError(RuntimeError):
    """Represent ProviderError data and behavior."""
    def __init__(
        self,
        code: str,
        *,
        retryable: bool = True,
        invalid_subscription: bool = False,
    ) -> None:
        safe_code = re.sub(r"[^A-Z0-9_]", "_", code.upper())[:100]
        if not safe_code:
            safe_code = "PROVIDER_ERROR"
        super().__init__(safe_code)
        self.code = safe_code
        self.retryable = retryable
        self.invalid_subscription = invalid_subscription


class NotificationProvider(Protocol):
    """Represent NotificationProvider data and behavior."""
    def send(
        self,
        subscription: Mapping[str, Any],
        title: str,
        body: str,
        data: Mapping[str, Any],
    ) -> Mapping[str, str | None]:
        """Send a notification and return provider delivery identifiers."""
        ...


def web_push_registration_enabled(config: Settings = settings) -> bool:
    """Perform the web push registration enabled operation."""
    return config.WEB_PUSH_ENABLED and bool(config.WEB_PUSH_PUBLIC_KEY)


def web_push_worker_configured(config: Settings = settings) -> bool:
    """Perform the web push worker configured operation."""
    if not web_push_registration_enabled(config):
        return False
    subject = config.WEB_PUSH_SUBJECT or ""
    parsed_subject = urlsplit(subject)
    return bool(
        config.WEB_PUSH_PRIVATE_KEY
        and (
            (parsed_subject.scheme == "mailto" and parsed_subject.path)
            or (
                parsed_subject.scheme == "https"
                and parsed_subject.netloc
            )
        )
    )


def notification_provider_status(config: Settings = settings) -> dict[str, Any]:
    """Perform the notification provider status operation."""
    web_push_enabled = web_push_registration_enabled(config)
    fcm_enabled = config.FCM_ENABLED
    return {
        "enabled": web_push_enabled or fcm_enabled,
        "providers": {
            "web_push": {
                "enabled": web_push_enabled,
                "status": (
                    "registration_enabled"
                    if web_push_enabled
                    else "configuration_required"
                    if config.WEB_PUSH_ENABLED
                    else "disabled"
                ),
            },
            "fcm": {
                "enabled": fcm_enabled,
                "status": "enabled" if fcm_enabled else "disabled",
            },
        },
        "message": (
            "Web Push registration is enabled; delivery depends on worker configuration."
            if web_push_enabled
            else "FCM delivery is enabled for FCM-registered devices."
            if fcm_enabled
            else "No push provider is enabled; in-app notifications remain available."
        ),
    }


class WebPushProvider:
    """Represent WebPushProvider data and behavior."""
    def __init__(self, config: Settings = settings) -> None:
        if not web_push_worker_configured(config):
            raise ProviderError("WEB_PUSH_PROVIDER_NOT_CONFIGURED")
        self._private_key = config.WEB_PUSH_PRIVATE_KEY or ""
        self._subject = config.WEB_PUSH_SUBJECT or ""
        self._timeout_seconds = config.WEB_PUSH_TIMEOUT_SECONDS

    def send(
        self,
        subscription: Mapping[str, Any],
        title: str,
        body: str,
        data: Mapping[str, Any],
    ) -> Mapping[str, str | None]:
        """Perform the send operation."""
        try:
            payload = json.dumps(
                {"title": title, "body": body, "data": dict(data)},
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ProviderError("WEB_PUSH_PAYLOAD_INVALID", retryable=False) from exc
        if len(payload.encode("utf-8")) > MAX_WEB_PUSH_PAYLOAD_BYTES:
            raise ProviderError("WEB_PUSH_PAYLOAD_TOO_LARGE", retryable=False)

        try:
            from pywebpush import (  # pylint: disable=import-outside-toplevel
                WebPushException,
                webpush,
            )
        except ImportError as exc:
            raise ProviderError("WEB_PUSH_LIBRARY_UNAVAILABLE") from exc

        try:
            response = webpush(
                subscription_info={
                    "endpoint": subscription["endpoint"],
                    "keys": subscription["keys"],
                },
                data=payload,
                vapid_private_key=self._private_key,
                vapid_claims={"sub": self._subject},
                timeout=self._timeout_seconds,
                ttl=60,
            )
        except WebPushException as exc:
            response = getattr(exc, "response", None)
            status_code = getattr(response, "status_code", None)
            if status_code in (404, 410):
                raise ProviderError(
                    "WEB_PUSH_SUBSCRIPTION_EXPIRED",
                    retryable=False,
                    invalid_subscription=True,
                ) from exc
            if status_code is not None and 400 <= status_code < 500:
                raise ProviderError(
                    f"WEB_PUSH_HTTP_{status_code}",
                    retryable=False,
                ) from exc
            raise ProviderError("WEB_PUSH_SERVICE_UNAVAILABLE") from exc
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError("WEB_PUSH_DELIVERY_FAILED") from exc

        status_code = getattr(response, "status_code", None)
        if status_code is not None and not 200 <= status_code < 300:
            if status_code in (404, 410):
                raise ProviderError(
                    "WEB_PUSH_SUBSCRIPTION_EXPIRED",
                    retryable=False,
                    invalid_subscription=True,
                )
            raise ProviderError(
                "WEB_PUSH_DELIVERY_REJECTED",
                retryable=status_code == 429 or status_code >= 500,
            )
        return {"status": "sent", "provider_message_id": None}


class FCMProvider:
    """Represent FCMProvider data and behavior."""
    def send(
        self,
        subscription: Mapping[str, Any],
        title: str,
        body: str,
        data: Mapping[str, Any],
    ) -> Mapping[str, str | None]:
        """Perform the send operation."""
        token = subscription.get("token")
        if not isinstance(token, str) or not token:
            raise ProviderError(
                "FCM_TOKEN_INVALID",
                retryable=False,
                invalid_subscription=True,
            )
        try:
            from app.modules.notifications.fcm_provider import (  # pylint: disable=import-outside-toplevel
                FCMProviderUnavailable,
                create_fcm_provider,
            )

            result = create_fcm_provider()(token, title, body, dict(data))
        except FCMProviderUnavailable as exc:
            raise ProviderError("FCM_PROVIDER_UNAVAILABLE") from exc
        except Exception as exc:
            error = getattr(exc, "code", "")
            normalized = str(getattr(error, "value", error)).upper().replace("-", "_")
            if "UNREGISTERED" in normalized or "NOT_REGISTERED" in normalized:
                raise ProviderError(
                    "FCM_SUBSCRIPTION_EXPIRED",
                    retryable=False,
                    invalid_subscription=True,
                ) from exc
            if any(code in normalized for code in ("INVALID_ARGUMENT", "SENDER_ID_MISMATCH")):
                raise ProviderError("FCM_REQUEST_REJECTED", retryable=False) from exc
            raise ProviderError(
                normalized[:100] if normalized else "FCM_DELIVERY_FAILED"
            ) from exc
        return result


def configured_notification_providers(
    config: Settings = settings,
) -> dict[str, NotificationProvider]:
    """Perform the configured notification providers operation."""
    providers: dict[str, NotificationProvider] = {}
    if config.WEB_PUSH_ENABLED and web_push_worker_configured(config):
        providers["WEB_PUSH"] = WebPushProvider(config)
    if config.FCM_ENABLED:
        providers["FCM"] = FCMProvider()
    return providers
