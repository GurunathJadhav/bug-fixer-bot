"""Tests for the 3 backend microservices: auth-config-api, analytics-api, and hooks-bot-worker."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import httpx
from argon2 import PasswordHasher

from bot.db import Database
from dashboard.db import ReadOnlyDB, SettingsStore

ROOT = Path(__file__).resolve().parent.parent


def _load_module(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, str(file_path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_microservices_auth_analytics_and_hooks(tmp_path: Path):
    db_file = tmp_path / "mono.db"
    db = Database(turso_url="", turso_token="", sqlite_path=str(db_file), schema_path=ROOT / "schema.sql")
    db.init_schema()
    db.upsert_ticket("M-1", "mono-app", "Sample bug", "pr_opened", severity="low", verdict="valid")
    db.record_fix("M-1", "fix/M-1", "https://github.com/o/r/pull/1", "merged", 1, 5, 2, True, 1, "approved")

    ro = ReadOnlyDB(turso_url="", turso_read_token="", sqlite_path=str(db_file))
    store = SettingsStore(turso_url="", turso_write_token="", sqlite_path=str(db_file))
    pw_hash = PasswordHasher().hash("admin-pass-123")
    jwt_sec = "test-mono-jwt-secret"
    enc_sec = "test-mono-enc-secret"

    auth_mod = _load_module("auth_svc", ROOT / "services" / "auth-config-api" / "app.py")
    ana_mod = _load_module("ana_svc", ROOT / "services" / "analytics-api" / "app.py")
    hook_mod = _load_module("hook_svc", ROOT / "services" / "hooks-bot-worker" / "app.py")

    auth_app = auth_mod.create_auth_config_app(
        db=ro, settings_store=store, admin_password_hash=pw_hash, jwt_secret=jwt_sec, encryption_secret=enc_sec
    )
    ana_app = ana_mod.create_analytics_app(db=ro, jwt_secret=jwt_sec)
    hook_app = hook_mod.create_hooks_app(
        db=ro, settings_store=store, jwt_secret=jwt_sec, encryption_secret=enc_sec
    )

    c_auth = auth_app.test_client()
    c_ana = ana_app.test_client()
    c_hook = hook_app.test_client()

    # CORS preflight
    opt = c_auth.options("/api/auth/login", headers={"Origin": "https://bug-fixer-bot.vercel.app"})
    assert opt.status_code == 204
    assert opt.headers.get("Access-Control-Allow-Origin") == "https://bug-fixer-bot.vercel.app"

    # Demo token cannot access /api/settings or POST /api/projects or /api/trigger-bot
    demo_res = c_auth.post("/api/auth/demo")
    assert demo_res.status_code == 200
    demo_tok = demo_res.get_json()["token"]
    demo_hdr = {"Authorization": f"Bearer {demo_tok}"}

    assert c_auth.get("/api/settings", headers=demo_hdr).status_code == 403
    assert c_auth.post("/api/projects", json={"name": "x", "repo": "o/r"}, headers=demo_hdr).status_code == 403
    assert c_hook.post("/api/trigger-bot", headers=demo_hdr).status_code == 403

    # Demo analytics reads sanitized DEMO-* data and supports all drill-down dimensions
    demo_ov = c_ana.get("/api/overview", headers=demo_hdr)
    assert demo_ov.status_code == 200
    assert demo_ov.get_json()["data"]["kpis"]["received"] == 7

    for qs in [
        "kind=tickets&by=status&label=merged",
        "kind=tickets&by=severity&label=medium",
        "kind=fixes&by=review&label=approved",
        "kind=llm&by=role&label=coder",
        "kind=llm&by=provider&label=groq",
        "kind=runs&by=step&label=plan",
        "kind=failures&by=llm_error&label=groq/qwen/qwen3.8-27b",
    ]:
        dd = c_ana.get(f"/api/drilldown?{qs}", headers=demo_hdr)
        assert dd.status_code == 200
        assert len(dd.get_json()["rows"]) > 0, f"Empty drilldown for {qs}"

    td = c_ana.get("/api/tickets/DEMO-1", headers=demo_hdr)
    assert td.status_code == 200
    detail = td.get_json()["detail"]
    assert len(detail["calls"]) > 0 and len(detail["pipeline_stages"]) == 11

    # Admin login + save project + webhook dispatch
    adm_res = c_auth.post("/api/auth/login", json={"password": "admin-pass-123"})
    assert adm_res.status_code == 200
    adm_tok = adm_res.get_json()["token"]
    adm_hdr = {"Authorization": f"Bearer {adm_tok}"}

    adm_ov = c_ana.get("/api/overview", headers=adm_hdr)
    assert adm_ov.status_code == 200
    assert adm_ov.get_json()["data"]["kpis"]["prs_opened"] == 0
    assert adm_ov.get_json()["data"]["kpis"]["prs_merged"] == 1

    save_proj = c_auth.post(
        "/api/projects",
        json={
            "name": "mono-app",
            "repo": "o/r",
            "webhook_secret": "sec-123",
            "roles_cfg": {"coder": {"provider": "gemini", "model": "gemini-2.5-flash"}},
            "role_api_keys": {"coder": "AIza-test-key"},
        },
        headers=adm_hdr,
    )
    assert save_proj.status_code == 200
    proj_list = c_auth.get("/api/projects", headers=adm_hdr).get_json()["projects"]
    assert proj_list[0]["roles_cfg"]["coder"]["model"] == "gemini-2.5-flash"

    # Hooks microservice dispatches with ?secret=
    class FakeResp:
        status_code = 204
        text = ""

    old_post = hook_mod.httpx.post
    hook_mod.httpx.post = lambda *a, **k: FakeResp()  # type: ignore[assignment]
    try:
        import os
        os.environ["BOT_GITHUB_REPO"] = "GurunathJadhav/bug-fixer-bot"
        os.environ["BOT_DISPATCH_TOKEN"] = "tok"
        wh = c_hook.post(
            "/hooks/jira/mono-app?secret=sec-123",
            data=json.dumps({"issue": {"key": "M-1"}}),
            content_type="application/json",
        )
        assert wh.status_code == 202
        assert wh.get_json()["dispatched"] is True
        trig = c_hook.post("/api/trigger-bot", headers=adm_hdr)
        assert trig.status_code == 202
    finally:
        hook_mod.httpx.post = old_post
        import os
        os.environ.pop("BOT_GITHUB_REPO", None)
        os.environ.pop("BOT_DISPATCH_TOKEN", None)
    _ = httpx
