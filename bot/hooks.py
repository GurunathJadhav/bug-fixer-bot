"""Outgoing webhook notifications (Slack/Discord/custom JSON) with optional HMAC-SHA256 signature."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


def sign_payload(body_bytes: bytes, secret: str) -> str:
    mac = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


def send_outgoing_webhook(
    webhook_url: str,
    payload: dict[str, Any],
    secret: str = "",
    http_client: httpx.Client | None = None,
) -> bool:
    """POST metadata-only JSON to webhook_url. Never raises so a hook failure never fails a ticket."""
    url = (webhook_url or "").strip()
    if not url:
        return False

    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if secret:
        headers["X-Signature-256"] = sign_payload(body, secret)

    try:
        client = http_client or httpx.Client(timeout=10.0)
        resp = client.post(url, content=body, headers=headers)
        resp.raise_for_status()
        return True
    except Exception as exc:
        logger.warning("Outgoing webhook failed for %s: %s", url, exc)
        return False
