"""Fernet helpers for tenant integration secrets at rest."""

from __future__ import annotations

import os

from cryptography.fernet import Fernet


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a secret for storage in ``*_enc`` columns."""
    key = require_tenant_secrets_key()
    f = Fernet(key.encode("ascii") if isinstance(key, str) else key)
    return f.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a stored secret."""
    key = require_tenant_secrets_key()
    f = Fernet(key.encode("ascii") if isinstance(key, str) else key)
    return f.decrypt(ciphertext.encode("ascii")).decode("utf-8")


def require_tenant_secrets_key() -> str:
    """Fernet key for tenant_settings encrypted fields."""
    k = (
        os.getenv("TENANT_SETTINGS_ENCRYPTION_KEY")
        or os.getenv("TOKEN_ENCRYPTION_KEY")
        or ""
    ).strip()
    if not k:
        raise RuntimeError(
            "Set TENANT_SETTINGS_ENCRYPTION_KEY (or TOKEN_ENCRYPTION_KEY) to store API keys."
        )
    return k
