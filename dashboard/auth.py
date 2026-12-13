"""Argon2 authentication, CSRF protection, login rate limiting, and security headers."""

from __future__ import annotations

import hmac
import os
import secrets
import time
from collections import defaultdict
from collections.abc import Callable
from functools import wraps

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask import Request, Response, abort, redirect, request, session, url_for

_PH = PasswordHasher()


class LoginRateLimiter:
    """Sliding-window per-IP rate limiter for login attempts."""

    def __init__(self, max_attempts: int = 8, window_seconds: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._attempts: dict[str, list[float]] = defaultdict(list)

    def is_blocked(self, ip: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        recent = [t for t in self._attempts[ip] if t >= cutoff]
        self._attempts[ip] = recent
        return len(recent) >= self.max_attempts

    def record_failure(self, ip: str) -> None:
        self._attempts[ip].append(time.monotonic())

    def reset(self, ip: str) -> None:
        self._attempts.pop(ip, None)


def verify_admin_password(password: str, password_hash: str | None = None) -> bool:
    target_hash = (password_hash if password_hash is not None else os.getenv("ADMIN_PASSWORD_HASH", "")).strip()
    if not target_hash or not password:
        return False
    try:
        return _PH.verify(target_hash, password)
    except (VerifyMismatchError, Exception):
        return False


def get_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return str(token)


def validate_csrf(req: Request) -> None:
    expected = session.get("_csrf_token", "")
    supplied = req.form.get("csrf_token") or req.headers.get("X-CSRF-Token", "")
    if not expected or not supplied or not hmac.compare_digest(str(expected), str(supplied)):
        abort(403, description="Invalid CSRF token")


def is_demo_session() -> bool:
    return bool(session.get("admin_authenticated") and session.get("user_role") == "demo")


def login_required(view: Callable) -> Callable:
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_authenticated"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view: Callable) -> Callable:
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_authenticated"):
            return redirect(url_for("login", next=request.path))
        if is_demo_session():
            abort(403, description="Admin access required; Demo Mode is read-only.")
        return view(*args, **kwargs)

    return wrapped


def apply_security_headers(response: Response) -> Response:
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
        "style-src 'self' https://fonts.googleapis.com 'unsafe-inline'; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data:; "
        "frame-ancestors 'none';"
    )
    return response
