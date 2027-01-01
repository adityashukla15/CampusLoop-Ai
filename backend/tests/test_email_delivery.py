"""Provide test email delivery functionality and tests."""

from unittest.mock import patch

import pytest
from smtplib import SMTPException

from app.core.config import Settings
from app.core.email import EmailDeliveryError, _send_password_reset_email


def test_password_reset_email_uses_configured_tls_and_reset_url():
    """Verify password reset email uses configured tls and reset url."""
    configuration = Settings(
        APP_ENV="testing",
        FRONTEND_URL="https://campus.example.test",
        AUTH_V2_PASSWORD_RESET_MINUTES=30,
        SMTP_HOST="smtp.example.test",
        SMTP_FROM_EMAIL="no-reply@example.test",
        SMTP_STARTTLS=True,
        _env_file=None,
    )

    with patch("app.core.email.SMTP") as smtp_factory:
        _send_password_reset_email(
            "student@example.test",
            "opaque-reset-token",
            configuration,
        )

    client = smtp_factory.return_value.__enter__.return_value
    client.starttls.assert_called_once()
    client.send_message.assert_called_once()
    message = client.send_message.call_args.args[0]
    assert message["To"] == "student@example.test"
    assert "https://campus.example.test/reset-password#token=opaque-reset-token" in (
        message.get_content()
    )


def test_password_reset_email_reports_smtp_failure_without_credentials():
    """Verify password reset email reports smtp failure without credentials."""
    configuration = Settings(
        APP_ENV="testing",
        FRONTEND_URL="https://campus.example.test",
        SMTP_HOST="smtp.example.test",
        SMTP_FROM_EMAIL="no-reply@example.test",
        SMTP_STARTTLS=True,
        _env_file=None,
    )

    with (
        patch("app.core.email.SMTP") as smtp_factory,
        pytest.raises(EmailDeliveryError) as raised,
    ):
        smtp_factory.return_value.__enter__.return_value.send_message.side_effect = (
            SMTPException("provider rejected delivery")
        )
        _send_password_reset_email(
            "student@example.test",
            "opaque-reset-token",
            configuration,
        )

    assert isinstance(raised.value.__cause__, SMTPException)
