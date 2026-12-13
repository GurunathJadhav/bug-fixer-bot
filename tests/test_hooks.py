"""Tests for per-project outgoing webhooks and incoming /hooks/jira/<project> endpoint."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
from argon2 import PasswordHasher

from bot.db import Database
from bot.hooks import send_outgoing_webhook, sign_payload
from dashboard.app import create_app
from dashboard.db import ReadOnlyDB, SettingsStore

ROOT = Path(__file__).resolve().parent.parent


def test_outgoing_webhook_hmac_and_resilience():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["sig"] = request.headers.get("X-Signature-256")
        captured["body"] = request.content
        return httpx.Response(200, json={"ok": True})

    ok = send_outgoing_webhook(
        "https://hooks.example.com/notify",
        {"event": "pr_opened", "ticket_key": "BUG-1"},
        secret="hook-secret",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert ok is True
    assert captured["sig"] == sign_payload(captured["body"], "hook-secret")

    # Failure must not raise
    def fail_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    assert (
        send_outgoing_webhook(
            "https://hooks.example.com/fail",
            {"event": "x"},
            http_client=httpx.Client(transport=httpx.MockTransport(fail_handler)),
        )
        is False
    )


def test_incoming_jira_webhook_auth_and_event_log(tmp_path: Path):
    db_file = tmp_path / "hooks_test.db"
    db = Database(sqlite_path=str(db_file), schema_path=ROOT / "schema.sql")
    db.init_schema()

    shared_key = "hook-enc-key-123"
    pw_hash = PasswordHasher().hash("admin-pass")
    ro_db = ReadOnlyDB(turso_url="", turso_read_token="", sqlite_path=str(db_file))
    store = SettingsStore(turso_url="", turso_write_token="", sqlite_path=str(db_file))
    app = create_app(
        db=ro_db,
        admin_password_hash=pw_hash,
        secret_key="dash-secret",
        settings_store=store,
        encryption_secret=shared_key,
    )
    app.config["TESTING"] = True
    client = app.test_client()

    # Login and create project with webhook_url + webhook_secret
    login_html = client.get("/login").get_data(as_text=True)
    csrf = re.search(r'name="csrf_token"\s+value="([^"]+)"', login_html).group(1)
    client.post("/login", data={"csrf_token": csrf, "password": "admin-pass"})

    proj_html = client.get("/projects").get_data(as_text=True)
    csrf2 = re.search(r'name="csrf_token"\s+value="([^"]+)"', proj_html).group(1)
    res = client.post(
        "/projects",
        data={
            "csrf_token": csrf2,
            "action": "save",
            "name": "hook-app",
            "repo": "owner/hook-app",
            "webhook_url": "https://hooks.example.com/hook-app",
            "webhook_secret": "my-jira-hook-secret",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    body = res.get_data(as_text=True)
    assert "/hooks/jira/hook-app" in body
    assert "my-jira-hook-secret" not in body

    # Bad secret -> 401
    bad = client.post(
        "/hooks/jira/hook-app",
        data=json.dumps({"issue": {"key": "HK-1"}}),
        content_type="application/json",
        headers={"X-Webhook-Secret": "wrong"},
    )
    assert bad.status_code == 401

    # Valid HMAC signature -> 202 and event logged + workflow_dispatch triggered
    dispatched_urls: list[str] = []

    class FakeResp:
        status_code = 204

    def fake_post(url: str, **_kw):
        dispatched_urls.append(url)
        return FakeResp()

    import dashboard.app as dapp
    old_post = dapp.httpx.post
    dapp.httpx.post = fake_post  # type: ignore[assignment]
    try:
        client.application.config["TESTING"] = True
        import os
        os.environ["BOT_GITHUB_REPO"] = "GurunathJadhav/bug-fixer-bot"
        os.environ["BOT_DISPATCH_TOKEN"] = "ghp_dispatch_test"

        raw_payload = json.dumps(
            {"issue": {"key": "HK-1", "fields": {"assignee": {"accountId": "bot-1"}}}}
        ).encode("utf-8")
        # Wait: BOT_ACCOUNT_ID not set, so assignee check passes or set it:
        os.environ["BOT_ACCOUNT_ID"] = "bot-1"
        good = client.post(
            "/hooks/jira/hook-app",
            data=raw_payload,
            content_type="application/json",
            headers={"X-Hub-Signature-256": sign_payload(raw_payload, "my-jira-hook-secret")},
        )
        assert good.status_code == 202
        assert good.get_json()["dispatched"] is True
        assert any("actions/workflows/bot.yml/dispatches" in u for u in dispatched_urls)
        events = db.execute("SELECT type, ticket_key FROM events WHERE type = 'jira_webhook'")
        assert len(events) == 1
        assert events[0]["ticket_key"] == "HK-1"

        # Query-param ?secret= auth should also work
        q_res = client.post(
            "/hooks/jira/hook-app?secret=my-jira-hook-secret",
            data=raw_payload,
            content_type="application/json",
        )
        assert q_res.status_code == 202
        assert q_res.get_json()["dispatched"] is True

        # Unauthorized attempt should log jira_webhook_rejected event
        bad_res = client.post("/hooks/jira/hook-app?secret=wrong", data=raw_payload, content_type="application/json")
        assert bad_res.status_code == 401
        rej = db.execute("SELECT type FROM events WHERE type = 'jira_webhook_rejected'")
        assert len(rej) >= 1

        # Manual trigger endpoint in /settings
        set_html = client.get("/settings").get_data(as_text=True)
        csrf3 = re.search(r'name="csrf_token"\s+value="([^"]+)"', set_html).group(1)
        trig = client.post(
            "/api/trigger-bot",
            data={"csrf_token": csrf3},
            follow_redirects=True,
        )
        assert trig.status_code == 200
        assert "Triggered Bug Fixer Bot workflow" in trig.get_data(as_text=True)
    finally:
        dapp.httpx.post = old_post
        os.environ.pop("BOT_GITHUB_REPO", None)
        os.environ.pop("BOT_DISPATCH_TOKEN", None)
        os.environ.pop("BOT_ACCOUNT_ID", None)
