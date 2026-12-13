"""Minimal dependency-free HS256 JWT issue & verification for cross-service auth."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


def resolve_jwt_secret(explicit: str | None = None) -> str:
    return (
        explicit
        or os.getenv("JWT_SECRET", "").strip()
        or os.getenv("DASHBOARD_SECRET_KEY", "").strip()
        or "dev-insecure-jwt-secret-change-me"
    )


def create_jwt(
    subject: str,
    role: str,
    secret: str | None = None,
    ttl_seconds: int = 86400,
) -> str:
    """Create a signed HS256 JWT with sub, role, iat, and exp."""
    key = resolve_jwt_secret(secret).encode("utf-8")
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"sub": subject, "role": role, "iat": now, "exp": now + ttl_seconds}
    seg1 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    seg2 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{seg1}.{seg2}".encode("ascii")
    sig = hmac.new(key, signing_input, hashlib.sha256).digest()
    return f"{seg1}.{seg2}.{_b64url_encode(sig)}"


def verify_jwt(token: str, secret: str | None = None) -> dict[str, Any] | None:
    """Verify HS256 signature and expiry; return claims dict or None."""
    if not token or token.count(".") != 2:
        return None
    try:
        seg1, seg2, seg3 = token.split(".")
        key = resolve_jwt_secret(secret).encode("utf-8")
        expected_sig = hmac.new(key, f"{seg1}.{seg2}".encode("ascii"), hashlib.sha256).digest()
        supplied_sig = _b64url_decode(seg3)
        if not hmac.compare_digest(expected_sig, supplied_sig):
            return None
        payload = json.loads(_b64url_decode(seg2).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None
