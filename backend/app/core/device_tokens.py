"""Provide device tokens application functionality."""

import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings, get_settings


class DeviceTokenEncryptionError(RuntimeError):
    """Represent DeviceTokenEncryptionError data and behavior."""

    pass


def _fernet(settings: Settings) -> Fernet:
    """Perform the fernet operation."""
    key = (
        settings.DEVICE_SUBSCRIPTION_ENCRYPTION_KEY
        or settings.FCM_DEVICE_TOKEN_ENCRYPTION_KEY
    )
    if not key:
        raise DeviceTokenEncryptionError(
            "DEVICE_SUBSCRIPTION_ENCRYPTION_KEY is not configured."
        )
    if len(key.encode("utf-8")) < 32:
        raise DeviceTokenEncryptionError(
            "DEVICE_SUBSCRIPTION_ENCRYPTION_KEY must contain at least 32 bytes."
        )
    try:
        derived = hashlib.sha256(key.encode("utf-8")).digest()
        import base64

        return Fernet(base64.urlsafe_b64encode(derived))
    except Exception as exc:
        raise DeviceTokenEncryptionError(
            "Device subscription encryption key is invalid."
        ) from exc


def encrypt_device_token(token: str, settings: Settings | None = None) -> str:
    """Perform the encrypt device token operation."""
    if not isinstance(token, str) or not token.strip():
        raise DeviceTokenEncryptionError("Device token is invalid.")
    return (
        _fernet(settings or get_settings())
        .encrypt(token.strip().encode("utf-8"))
        .decode("ascii")
    )


def decrypt_device_token(encrypted: str, settings: Settings | None = None) -> str:
    """Perform the decrypt device token operation."""
    if not isinstance(encrypted, str) or not encrypted:
        raise DeviceTokenEncryptionError("Encrypted device token is missing.")
    try:
        return (
            _fernet(settings or get_settings())
            .decrypt(encrypted.encode("ascii"))
            .decode("utf-8")
        )
    except (InvalidToken, UnicodeDecodeError, ValueError) as exc:
        raise DeviceTokenEncryptionError(
            "Encrypted device token cannot be decrypted."
        ) from exc
