"""Symmetric Fernet encryption and masking helpers for dynamic DB settings."""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet


def resolve_encryption_secret(explicit_secret: str | None = None) -> str:
    secret = (
        explicit_secret
        or os.getenv("SETTINGS_ENCRYPTION_KEY", "").strip()
        or os.getenv("DASHBOARD_SECRET_KEY", "").strip()
    )
    if not secret:
        raise RuntimeError(
            "SETTINGS_ENCRYPTION_KEY (or DASHBOARD_SECRET_KEY) must be set to encrypt/decrypt DB tokens"
        )
    return secret


def _build_fernet(secret: str) -> Fernet:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_value(plaintext: str, secret: str | None = None) -> str:
    key = resolve_encryption_secret(secret)
    return _build_fernet(key).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_value(token: str, secret: str | None = None) -> str:
    key = resolve_encryption_secret(secret)
    return _build_fernet(key).decrypt(token.encode("ascii")).decode("utf-8")


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 4:
        return "••••"
    return f"••••••••{value[-4:]}"
