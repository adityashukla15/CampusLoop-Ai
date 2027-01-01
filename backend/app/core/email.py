"""Provide email application functionality."""

import asyncio
from email.message import EmailMessage
from smtplib import SMTP, SMTPException, SMTP_SSL
from ssl import create_default_context
from urllib.parse import urlencode

from app.core.config import Settings, settings


class EmailDeliveryError(RuntimeError):
    """Represent EmailDeliveryError data and behavior."""

    pass


def _send_password_reset_email(
    recipient: str,
    token: str,
    configuration: Settings,
) -> None:
    """Perform the send password reset email operation."""
    if not configuration.SMTP_HOST or not configuration.SMTP_FROM_EMAIL:
        raise EmailDeliveryError("Password reset email delivery is not configured.")

    reset_url = (
        f"{configuration.FRONTEND_URL.rstrip('/')}/reset-password"
        f"#{urlencode({'token': token})}"
    )
    message = EmailMessage()
    message["Subject"] = "Reset your CampusLoop password"
    message["From"] = configuration.SMTP_FROM_EMAIL
    message["To"] = recipient
    message.set_content(
        "A password reset was requested for your CampusLoop account. "
        f"Use this link within {configuration.AUTH_V2_PASSWORD_RESET_MINUTES} "
        f"minutes to choose a new password:\n\n{reset_url}\n\n"
        "If you did not request this change, you can ignore this message."
    )

    try:
        if configuration.SMTP_USE_SSL:
            with SMTP_SSL(
                configuration.SMTP_HOST,
                configuration.SMTP_PORT,
                timeout=10,
                context=create_default_context(),
            ) as client:
                _authenticate(client, configuration)
                client.send_message(message)
            return

        with SMTP(
            configuration.SMTP_HOST,
            configuration.SMTP_PORT,
            timeout=10,
        ) as client:
            if configuration.SMTP_STARTTLS:
                client.starttls(context=create_default_context())
            _authenticate(client, configuration)
            client.send_message(message)
    except (OSError, SMTPException) as exc:
        raise EmailDeliveryError("Password reset email delivery failed.") from exc


def _authenticate(client: SMTP, configuration: Settings) -> None:
    """Perform the authenticate operation."""
    if configuration.SMTP_USERNAME:
        client.login(configuration.SMTP_USERNAME, configuration.SMTP_PASSWORD or "")


async def send_password_reset_email(
    recipient: str,
    token: str,
    configuration: Settings | None = None,
) -> None:
    """Perform the send password reset email operation."""
    await asyncio.to_thread(
        _send_password_reset_email,
        recipient,
        token,
        configuration or settings,
    )
