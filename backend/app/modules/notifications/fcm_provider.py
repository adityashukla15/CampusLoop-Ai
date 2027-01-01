"""Provide fcm provider application functionality."""

from collections.abc import Callable
from typing import Any

from app.core.config import settings


class FCMDisabledError(RuntimeError):
    """Represent FCMDisabledError data and behavior."""

    pass


class FCMProviderUnavailable(RuntimeError):
    """Represent FCMProviderUnavailable data and behavior."""

    pass


FCMProvider = Callable[[str, str, str, dict[str, Any]], dict[str, str]]


def create_fcm_provider() -> FCMProvider:
    """Create fcm provider."""
    if not settings.FCM_ENABLED:
        raise FCMDisabledError("FCM is disabled.")

    try:
        from firebase_admin import messaging

        from app.core.firebase import get_firebase_app

        app = get_firebase_app()
    except Exception as exc:
        raise FCMProviderUnavailable from exc

    def send(
        token: str,
        title: str,
        body: str,
        data: dict[str, Any],
    ) -> dict[str, str]:
        """Perform the send operation."""
        message_id = messaging.send(
            messaging.Message(
                token=token,
                notification=messaging.Notification(title=title, body=body),
                data={str(key): str(value) for key, value in data.items()},
            ),
            app=app,
        )
        return {"status": "sent", "provider_message_id": message_id}

    return send
