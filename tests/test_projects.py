"""Tests for multi-project creation, encrypted tokens, LLM role overrides, and per-project dashboard metrics."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from argon2 import PasswordHasher

from bot.config import load_config
from bot.db import Database
from bot.main import apply_project_overrides, load_projects_into_config
from dashboard.app import create_app
from dashboard.db import ReadOnlyDB, SettingsStore

ROOT = Path(__file__).resolve().parent.parent


def test_create_project_dashboard_metrics_and_bot_overrides(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    db_file = tmp_path / "projects_test.db"
    db = Database(sqlite_path=str(db_file), schema_path=ROOT / "schema.sql")
    db.init_schema()

    # Seed one ticket + llm_call for orders-api
    db.execute(
        "INSERT INTO tickets (jira_key, application, summary, severity, status, "
        "received_at, finished_at, verdict, reason) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            "ORD-1",
            "orders-api",
            "Null cart",
            "high",
            "pr_opened",
            "2026-12-12T10:00:00Z",
            "2026-12-12T10:05:00Z",
            "valid",
            "Fixed",
        ],
    )
    db.execute(
        "INSERT INTO runs (run_id, ticket_key, started_at, ended_at, github_run_url, dry_run, outcome) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ["run-ord-1", "ORD-1", "2026-12-12T10:00:00Z", "2026-12-12T10:05:00Z", "", 0, "pr_opened"],
    )
    db.execute(
        "INSERT INTO llm_calls (run_id, role, provider, model, input_tokens, "
        "output_tokens, latency_ms, status, was_fallback, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ["run-ord-1", "coder", "groq", "qwen/qwen3.8-27b", 500, 150, 250, "ok", 0, "2026-12-12T10:02:00Z"],
    )

    shared_key = "proj-enc-key-999"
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
            "name": "orders-api",
            "repo": "https://github.com/myorg/orders-api.git",
            "base_branch": "develop",
            "install_command": "pip install -r requirements.txt",
            "test_command": "pytest -q",
            "protected_paths": "config/prod.yaml, .env",
            "allowed_paths": "src/, tests/",
            "gh_token": "github_pat_orders_secret_1111",
            "jira_base_url": "https://orders.atlassian.net",
            "jira_email": "bot@orders.dev",
            "bot_account_id": "bot-ord-id",
            "jira_token": "jira_secret_2222",
            "llm_GROQ_API_KEY": "gsk_orders_secret_3333",
            "role_planner_provider": "cloudflare_workers_ai",
            "role_planner_model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
            "role_coder_provider": "groq",
            "role_coder_model": "openai/gpt-oss-120b",
            "role_reviewer_provider": "groq",
            "role_reviewer_model": "qwen/qwen3.8-27b",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    body = res.get_data(as_text=True)
    assert "orders-api" in body
    assert "myorg/orders-api" in body
    assert "650" in body  # 500 + 150 tokens displayed
    assert "github_pat_orders_secret_1111" not in body
    assert "jira_secret_2222" not in body
    assert "gsk_orders_secret_3333" not in body

    # Filter LLM usage by project
    llm_res = client.get("/llm?application=orders-api")
    assert llm_res.status_code == 200
    assert "qwen/qwen3.8-27b" in llm_res.get_data(as_text=True)

    # Bot loads project & overrides
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", shared_key)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    cfg = load_config(ROOT)
    proj_map = load_projects_into_config(cfg, db)
    assert "orders-api" in proj_map
    resolved = cfg.resolve_app("orders-api")
    assert resolved is not None
    assert resolved.repo == "myorg/orders-api"
    assert "config/prod.yaml" in resolved.protected_paths
    assert "src/" in resolved.allowed_paths

    # Edit pre-fill check
    edit_res = client.get("/projects?edit=orders-api")
    assert edit_res.status_code == 200
    assert "orders-api" in edit_res.get_data(as_text=True)

    # Dynamic "+ Add" LLM role/key rows check (4 distinct per-role keys)
    dyn_res = client.post(
        "/projects",
        data={
            "csrf_token": csrf2,
            "action": "save",
            "name": "dyn-api",
            "repo": "https://github.com/myorg/dyn-api",
            "base_branch": "develop",
            "role_row_role[]": ["analyzer", "planner", "coder", "reviewer"],
            "role_row_provider[]": ["groq", "groq", "groq", "groq"],
            "role_row_model[]": [
                "openai/gpt-oss-20b",
                "openai/gpt-oss-120b",
                "qwen/qwen3.8-27b",
                "openai/gpt-oss-120b",
            ],
            "role_row_api_key[]": ["gsk_key_1", "gsk_key_2", "gsk_key_3", "gsk_key_4"],
        },
        follow_redirects=True,
    )
    assert dyn_res.status_code == 200
    assert "gsk_key_1" not in dyn_res.get_data(as_text=True)
    proj_map2 = load_projects_into_config(cfg, db)
    assert proj_map2["dyn-api"]["llm_api_keys"]["ROLE_ANALYZER_API_KEY"] == "gsk_key_1"
    assert proj_map2["dyn-api"]["llm_api_keys"]["ROLE_PLANNER_API_KEY"] == "gsk_key_2"
    assert proj_map2["dyn-api"]["llm_api_keys"]["ROLE_CODER_API_KEY"] == "gsk_key_3"
    assert proj_map2["dyn-api"]["llm_api_keys"]["ROLE_REVIEWER_API_KEY"] == "gsk_key_4"

    apply_project_overrides(cfg, proj_map2["dyn-api"])
    assert cfg.roles["planner"][0].api_key == "gsk_key_2"
    assert cfg.roles["coder"][0].api_key == "gsk_key_3"
    assert cfg.roles["reviewer"][0].api_key == "gsk_key_4"

    gh_tok = apply_project_overrides(cfg, proj_map["orders-api"])
    assert gh_tok == "github_pat_orders_secret_1111"
    assert os.environ["GROQ_API_KEY"] == "gsk_orders_secret_3333"
    assert cfg.roles["planner"][0].provider == "cloudflare_workers_ai"
    assert cfg.roles["coder"][0].model == "openai/gpt-oss-120b"
    assert cfg.roles["reviewer"][0].model == "qwen/qwen3.8-27b"
