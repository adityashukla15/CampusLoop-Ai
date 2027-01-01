"""Provide test device token security functionality and tests."""

import pytest

from app.core.config import Settings
from app.core.device_tokens import (
    DeviceTokenEncryptionError,
    decrypt_device_token,
    encrypt_device_token,
)


def test_device_token_encrypts_and_decrypts_without_plaintext_output():
    """Verify device token encrypts and decrypts without plaintext output."""
    test_settings = Settings(
        APP_ENV="testing",
        FCM_DEVICE_TOKEN_ENCRYPTION_KEY="test-encryption-key-with-at-least-32-bytes",
        _env_file=None,
    )
    encrypted = encrypt_device_token("raw-device-token", test_settings)
    assert "raw-device-token" not in encrypted
    assert decrypt_device_token(encrypted, test_settings) == "raw-device-token"


def test_device_token_encryption_requires_key():
    """Verify device token encryption requires key."""
    test_settings = Settings(APP_ENV="testing", _env_file=None)
    with pytest.raises(DeviceTokenEncryptionError, match="not configured"):
        encrypt_device_token("raw-device-token", test_settings)


def test_device_token_encryption_rejects_short_key():
    """Verify device token encryption rejects short key."""
    test_settings = Settings(
        APP_ENV="testing",
        FCM_DEVICE_TOKEN_ENCRYPTION_KEY="short-key",
        _env_file=None,
    )
    with pytest.raises(DeviceTokenEncryptionError, match="at least 32 bytes"):
        encrypt_device_token("raw-device-token", test_settings)
