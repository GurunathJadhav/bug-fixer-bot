"""Tests for dynamic token/settings UI, Fernet encryption, and bot runtime loading."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from argon2 import PasswordHasher

from bot.crypto import decrypt_value, encrypt_value, mask_secret
from bot.db import Database
from bot.main import load_dynamic_settings_into_env
from dashboard.app import create_app
from dashboard.db import ReadOnlyDB, SettingsStore

ROOT = Path(__file__).resolve().parent.parent


def test_fernet_roundtrip_and_mask():
    enc = encrypt_value("github_pat_secret_9876", "shared-secret")
    assert "github_pat_secret_9876" not in enc
    assert decrypt_value(enc, "shared-secret") == "github_pat_secret_9876"
    assert mask_secret("github_pat_secret_9876") == "••••••••9876"


def test_dashboard_settings_save_and_bot_load(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    db_file = tmp_path / "settings_test.db"
    db = Database(sqlite_path=str(db_file), schema_path=ROOT / "schema.sql")
    db.init_schema()

    shared_key = "shared-enc-key-123"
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

    # Login
    login_html = client.get("/login").get_data(as_text=True)
    csrf = re.search(r'name="csrf_token"\s+value="([^"]+)"', login_html).group(1)
    client.post("/login", data={"csrf_token": csrf, "password": "admin-pass"})

    # Save GH_TOKEN & GROQ_API_KEY via /settings
    settings_html = client.get("/settings").get_data(as_text=True)
    csrf2 = re.search(r'name="csrf_token"\s+value="([^"]+)"', settings_html).group(1)
    res = client.post(
        "/settings",
        data={
            "csrf_token": csrf2,
            "action": "save",
            "GH_TOKEN": "github_pat_live_token_4321",
            "GROQ_API_KEY": "gsk_live_groq_key_9988",
            "JIRA_BASE_URL": "https://myteam.atlassian.net",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    body = res.get_data(as_text=True)
    # Never expose raw secrets in HTML, only masked suffix
    assert "github_pat_live_token_4321" not in body
    assert "gsk_live_groq_key_9988" not in body
    assert "••••••••4321" in body
    assert "••••••••9988" in body
    assert "https://myteam.atlassian.net" in body

    # Bot loads decrypted settings into env
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", shared_key)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("JIRA_BASE_URL", raising=False)

    loaded = load_dynamic_settings_into_env(db)
    assert loaded == 3
    assert os.environ["GH_TOKEN"] == "github_pat_live_token_4321"
    assert os.environ["GROQ_API_KEY"] == "gsk_live_groq_key_9988"
    assert os.environ["JIRA_BASE_URL"] == "https://myteam.atlassian.net"

    # Verify GIT_AUTHOR_EMAIL / GIT_AUTHOR_NAME configurable in /settings
    res2 = client.post(
        "/settings",
        data={
            "csrf_token": csrf2,
            "action": "save",
            "GIT_AUTHOR_EMAIL": "custom-bot@myteam.dev",
            "MAX_LLM_CALLS_PER_TICKET": "15",
        },
        follow_redirects=True,
    )
    assert res2.status_code == 200
    assert "custom-bot@myteam.dev" in res2.get_data(as_text=True)
