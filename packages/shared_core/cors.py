"""CORS and Bearer-token helpers for independent Vercel microservices."""

from __future__ import annotations

import os
from collections.abc import Callable
from functools import wraps

from flask import Flask, Response, g, jsonify, make_response, request

from packages.shared_core.jwt_auth import verify_jwt


def register_cors(app: Flask, allowed_origins: str | None = None) -> None:
    """Attach CORS headers and preflight OPTIONS handling to a Flask microservice."""
    raw = allowed_origins if allowed_origins is not None else os.getenv("CORS_ALLOWED_ORIGINS", "*")
    origins = [o.strip() for o in raw.split(",") if o.strip()] or ["*"]

    @app.before_request
    def _handle_preflight():
        if request.method == "OPTIONS":
            resp = make_response("", 204)
            return _apply_cors_headers(resp, origins)
        return None

    @app.after_request
    def _after(resp: Response) -> Response:
        return _apply_cors_headers(resp, origins)


def _apply_cors_headers(resp: Response, origins: list[str]) -> Response:
    req_origin = request.headers.get("Origin", "")
    if "*" in origins:
        resp.headers["Access-Control-Allow-Origin"] = req_origin or "*"
    elif req_origin and req_origin in origins:
        resp.headers["Access-Control-Allow-Origin"] = req_origin
    resp.headers["Vary"] = "Origin"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-Webhook-Secret"
    return resp


def extract_bearer_token() -> str:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.args.get("token", "").strip()


def jwt_required(admin_only: bool = False, jwt_secret: str | None = None) -> Callable:
    """Decorator enforcing valid JWT Bearer auth (and optionally role == 'admin')."""

    def decorator(view: Callable) -> Callable:
        @wraps(view)
        def wrapped(*args, **kwargs):
            claims = verify_jwt(extract_bearer_token(), secret=jwt_secret)
            if not claims:
                return jsonify({"error": "Unauthorized"}), 401
            if admin_only and claims.get("role") != "admin":
                return jsonify({"error": "Forbidden: admin role required"}), 403
            g.jwt_claims = claims
            g.user_role = str(claims.get("role") or "demo")
            g.is_demo = g.user_role == "demo"
            return view(*args, **kwargs)

        return wrapped

    return decorator
