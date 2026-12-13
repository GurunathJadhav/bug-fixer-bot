"""Independent Flask microservice for Auth (JWT + Demo), Projects, Settings & Provider Models."""

from __future__ import annotations

import hmac
import json
import os
import sys
import time
from pathlib import Path

import httpx
from flask import Flask, g, jsonify, request

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from bot.config import load_config  # noqa: E402
from bot.crypto import decrypt_value, encrypt_value, mask_secret, resolve_encryption_secret  # noqa: E402
from bot.db import utc_now_iso  # noqa: E402
from dashboard.auth import LoginRateLimiter, verify_admin_password  # noqa: E402
from dashboard.db import ReadOnlyDB, SettingsStore  # noqa: E402
from dashboard.demo_data import get_demo_ro_db  # noqa: E402
from dashboard.queries import get_projects_summary  # noqa: E402
from packages.shared_core.cors import jwt_required, register_cors  # noqa: E402
from packages.shared_core.jwt_auth import create_jwt, resolve_jwt_secret  # noqa: E402

SETTING_FIELDS = [
    ("JIRA_BASE_URL", "Jira Base URL", False, "https://your-org.atlassian.net"),
    ("JIRA_EMAIL", "Jira Bot Email", False, "bot@your-org.com"),
    ("JIRA_TOKEN", "Jira API Token", True, "Paste Jira API token"),
    ("BOT_ACCOUNT_ID", "Jira Bot Account ID", False, "712020:..."),
    ("GH_TOKEN", "GitHub Token (GH_TOKEN)", True, "github_pat_..."),
    ("GROQ_API_KEY", "Groq API Key", True, "gsk_..."),
    ("GEMINI_API_KEY", "Gemini API Key (Google AI Studio)", True, "AIza..."),
    ("OPENROUTER_API_KEY", "OpenRouter API Key (Optional :free models)", True, "sk-or-..."),
    ("BOT_GITHUB_REPO", "Bot GitHub Repo (for instant Jira hook trigger)", False, "GurunathJadhav/bug-fixer-bot"),
    ("BOT_DISPATCH_TOKEN", "Bot Workflow Dispatch Token (Actions R/W)", True, "github_pat_..."),
    ("DRY_RUN", "Dry Run Mode (true / false)", False, "true"),
    ("MAX_LLM_CALLS_PER_TICKET", "Max LLM Calls Per Ticket", False, "20"),
    ("MAX_TOKENS_PER_TICKET", "Max Tokens Per Ticket", False, "60000"),
    ("MAX_RUN_SECONDS", "Hard Run Timeout (Seconds)", False, "1500"),
    ("ANALYZER_MIN_CONFIDENCE", "Analyzer Min Confidence (0.0 - 1.0)", False, "0.6"),
    ("ENABLE_INJECTION_SCREEN", "Enable Prompt Injection Screen (true / false)", False, "false"),
    ("GIT_AUTHOR_NAME", "Git Commit Author Name", False, "bug-fixer-bot"),
    ("GIT_AUTHOR_EMAIL", "Git Commit Author Email", False, "bot@users.noreply.github.com"),
    ("JIRA_BASE_URL_PUBLIC", "Dashboard Jira Browse Base URL", False, "https://your-org.atlassian.net"),
    ("DEFAULT_INSTALL_COMMAND", "Default Install Command", False, "pip install -r requirements.txt"),
    ("DEFAULT_TEST_COMMAND", "Default Test Command", False, "pytest -q"),
    ("DEFAULT_PROTECTED_PATHS", "Default Protected Paths (comma-separated)", False, ".github/workflows,.env"),
    ("DEFAULT_ALLOWED_PATHS", "Default Allowed Paths (comma-separated)", False, "src/,tests/"),
]


def create_auth_config_app(
    db: ReadOnlyDB | None = None,
    settings_store: SettingsStore | None = None,
    admin_password_hash: str | None = None,
    jwt_secret: str | None = None,
    encryption_secret: str | None = None,
) -> Flask:
    app = Flask(__name__)
    register_cors(app)

    ro_db = db or ReadOnlyDB()
    s_store = settings_store or SettingsStore(sqlite_path=ro_db.sqlite_path)
    limiter = LoginRateLimiter()
    expected_username = os.getenv("ADMIN_USERNAME", "").strip()
    resolved_jwt_secret = resolve_jwt_secret(jwt_secret)
    enc_secret = resolve_encryption_secret(
        encryption_secret or os.getenv("SETTINGS_ENCRYPTION_KEY") or os.getenv("DASHBOARD_SECRET_KEY") or "dev-enc-key"
    )
    schema_file = ROOT_DIR / "schema.sql"
    providers_yaml = ROOT_DIR / "providers.yaml"

    def active_db() -> ReadOnlyDB:
        return get_demo_ro_db(schema_file) if getattr(g, "is_demo", False) else ro_db

    @app.get("/health")
    def health():
        return jsonify({"status": "ok", "service": "auth-config-api"})

    @app.post("/api/auth/demo")
    def auth_demo():
        tok = create_jwt("demo", "demo", secret=resolved_jwt_secret)
        return jsonify({"token": tok, "role": "demo", "username": "demo", "is_demo": True})

    @app.post("/api/auth/login")
    def auth_login():
        ip = request.remote_addr or "unknown"
        if limiter.is_blocked(ip):
            return jsonify({"error": "Too many failed login attempts"}), 429
        body = request.get_json(silent=True) or {}
        uname = str(body.get("username") or "").strip()
        pw = str(body.get("password") or "")
        if hmac.compare_digest(uname.lower(), "demo") and hmac.compare_digest(pw, "demo"):
            limiter.reset(ip)
            tok = create_jwt("demo", "demo", secret=resolved_jwt_secret)
            return jsonify({"token": tok, "role": "demo", "username": "demo", "is_demo": True})

        user_ok = True
        if expected_username:
            user_ok = bool(uname and hmac.compare_digest(uname, expected_username))
        if user_ok and verify_admin_password(pw, admin_password_hash):
            limiter.reset(ip)
            sub = expected_username or "admin"
            tok = create_jwt(sub, "admin", secret=resolved_jwt_secret)
            return jsonify({"token": tok, "role": "admin", "username": sub, "is_demo": False})

        limiter.record_failure(ip)
        return jsonify({"error": "Invalid credentials"}), 401

    @app.get("/api/auth/me")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def auth_me():
        return jsonify(
            {
                "username": g.jwt_claims.get("sub"),
                "role": g.user_role,
                "is_demo": g.is_demo,
            }
        )

    @app.get("/api/provider-models")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def provider_models():
        provider = (request.args.get("provider") or "").strip()
        cfg = load_config(ROOT_DIR)
        pcfg = cfg.providers.get(provider)
        fallback = list(pcfg.models.keys()) if pcfg else []
        if not pcfg or pcfg.type == "local_llama_cpp" or g.is_demo:
            return jsonify({"provider": provider, "models": fallback, "source": "config"})
        return jsonify({"provider": provider, "models": fallback, "source": "config"})

    @app.get("/api/projects")
    @jwt_required(jwt_secret=resolved_jwt_secret)
    def list_projects():
        projs = get_projects_summary(active_db())
        safe_projects = []
        for p in projs:
            safe_projects.append(
                {
                    "name": p["name"],
                    "repo": p["repo"],
                    "base_branch": p.get("base_branch") or "develop",
                    "tickets_count": p.get("tickets_count", 0),
                    "prs_opened": p.get("prs_opened", 0),
                    "prs_merged": p.get("prs_merged", 0),
                    "success_rate": p.get("success_rate", 0.0),
                    "tokens_used": p.get("tokens_used", 0),
                    "roles_cfg": p.get("roles_cfg", {}),
                    "webhook_url": "" if g.is_demo else (p.get("webhook_url") or ""),
                    "jira_email": "" if g.is_demo else (p.get("jira_email") or ""),
                    "has_gh_token": False if g.is_demo else bool(p.get("gh_token_enc")),
                    "has_jira_token": False if g.is_demo else bool(p.get("jira_token_enc")),
                    "has_webhook_secret": False if g.is_demo else bool(p.get("webhook_secret_enc")),
                }
            )
        return jsonify({"projects": safe_projects, "can_write": (not g.is_demo) and s_store.can_write()})

    @app.post("/api/projects")
    @jwt_required(admin_only=True, jwt_secret=resolved_jwt_secret)
    def save_or_delete_project():
        if not s_store.can_write():
            return jsonify({"error": "TURSO_WRITE_TOKEN is required to modify projects"}), 400
        body = request.get_json(silent=True) or {}
        action = str(body.get("action") or "save")
        name = str(body.get("name") or "").strip()
        if not name:
            return jsonify({"error": "Project name is required"}), 400
        if action == "delete":
            s_store.execute("DELETE FROM projects WHERE name = ?", [name])
            return jsonify({"status": "deleted", "name": name})

        repo = str(body.get("repo") or "").strip()
        if not repo:
            return jsonify({"error": "GitHub repo (owner/name) is required"}), 400
        base_branch = str(body.get("base_branch") or "develop").strip() or "develop"
        jira_email = str(body.get("jira_email") or "").strip()
        webhook_url = str(body.get("webhook_url") or "").strip()

        existing = ro_db.query("SELECT * FROM projects WHERE name = ?", [name])
        prev = existing[0] if existing else {}

        gh_tok = str(body.get("gh_token") or "").strip()
        gh_enc = encrypt_value(gh_tok, enc_secret) if gh_tok else str(prev.get("gh_token_enc") or "")
        jira_tok = str(body.get("jira_token") or "").strip()
        jira_enc = encrypt_value(jira_tok, enc_secret) if jira_tok else str(prev.get("jira_token_enc") or "")
        wh_sec = str(body.get("webhook_secret") or "").strip()
        wh_enc = encrypt_value(wh_sec, enc_secret) if wh_sec else str(prev.get("webhook_secret_enc") or "")

        roles_cfg = body.get("roles_cfg") or {}
        role_keys_in = body.get("role_api_keys") or {}
        prev_keys: dict[str, str] = {}
        if prev.get("llm_api_keys_enc"):
            try:
                prev_keys = json.loads(decrypt_value(str(prev["llm_api_keys_enc"]), enc_secret))
            except Exception:
                prev_keys = {}
        merged_keys = dict(prev_keys)
        for rname, rkey in role_keys_in.items():
            if str(rkey or "").strip():
                merged_keys[f"ROLE_{str(rname).upper()}_API_KEY"] = str(rkey).strip()
        keys_enc = encrypt_value(json.dumps(merged_keys), enc_secret) if merged_keys else ""

        now = utc_now_iso()
        s_store.execute(
            """
            INSERT INTO projects (
                name, repo, base_branch, install_command, test_command,
                gh_token_enc, jira_base_url, jira_email, jira_token_enc,
                bot_account_id, webhook_url, webhook_secret_enc,
                llm_api_keys_enc, llm_roles_json, created_at, updated_at
            ) VALUES (?, ?, ?, '', '', ?, '', ?, ?, '', ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                repo=excluded.repo,
                base_branch=excluded.base_branch,
                gh_token_enc=excluded.gh_token_enc,
                jira_email=excluded.jira_email,
                jira_token_enc=excluded.jira_token_enc,
                webhook_url=excluded.webhook_url,
                webhook_secret_enc=excluded.webhook_secret_enc,
                llm_api_keys_enc=excluded.llm_api_keys_enc,
                llm_roles_json=excluded.llm_roles_json,
                updated_at=excluded.updated_at
            """,
            [
                name, repo, base_branch, gh_enc, jira_email, jira_enc,
                webhook_url, wh_enc, keys_enc, json.dumps(roles_cfg), str(prev.get("created_at") or now), now,
            ],
        )
        return jsonify({"status": "saved", "name": name})

    @app.get("/api/settings")
    @jwt_required(admin_only=True, jwt_secret=resolved_jwt_secret)
    def get_settings():
        stored: dict[str, tuple[str, int, str]] = {}
        try:
            for r in ro_db.query("SELECT key, value_enc, is_secret, updated_at FROM bot_settings"):
                stored[str(r["key"])] = (
                    str(r["value_enc"]),
                    int(r.get("is_secret") or 0),
                    str(r.get("updated_at") or ""),
                )
        except Exception:
            stored = {}

        fields = []
        for key, label, is_sec, placeholder in SETTING_FIELDS:
            if key in stored:
                raw_val, _, updated_at = stored[key]
                if is_sec:
                    try:
                        display_val = mask_secret(decrypt_value(raw_val, enc_secret))
                    except Exception:
                        display_val = "••••••••"
                else:
                    display_val = raw_val
                configured = bool(raw_val)
            else:
                env_val = os.getenv(key, "").strip()
                configured = bool(env_val)
                display_val = mask_secret(env_val) if (is_sec and env_val) else env_val
                updated_at = ""
            fields.append(
                {
                    "key": key,
                    "label": label,
                    "is_secret": is_sec,
                    "placeholder": placeholder,
                    "configured": configured,
                    "display_val": display_val,
                    "updated_at": updated_at,
                }
            )
        return jsonify({"fields": fields, "can_write": s_store.can_write()})

    @app.post("/api/settings")
    @jwt_required(admin_only=True, jwt_secret=resolved_jwt_secret)
    def save_settings():
        if not s_store.can_write():
            return jsonify({"error": "TURSO_WRITE_TOKEN is not configured"}), 400
        body = request.get_json(silent=True) or {}
        values = body.get("values") or {}
        now = utc_now_iso()
        updated = 0
        for key, _label, is_sec, _ph in SETTING_FIELDS:
            if key not in values:
                continue
            val = str(values[key] or "").strip()
            if not val:
                continue
            stored_val = encrypt_value(val, enc_secret) if is_sec else val
            s_store.execute(
                """
                INSERT INTO bot_settings (key, value_enc, is_secret, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_enc = excluded.value_enc,
                    is_secret = excluded.is_secret,
                    updated_at = excluded.updated_at
                """,
                [key, stored_val, 1 if is_sec else 0, now],
            )
            updated += 1
        return jsonify({"status": "saved", "updated": updated})

    _ = (providers_yaml, httpx, time)
    return app


app = create_auth_config_app()
