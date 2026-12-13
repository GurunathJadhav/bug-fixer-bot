"""Independent Flask microservice for Jira WebHooks and manual GitHub Actions workflow dispatch."""

from __future__ import annotations

import hmac
import os
import sys
from pathlib import Path

import httpx
from flask import Flask, jsonify, request

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from bot.crypto import decrypt_value, resolve_encryption_secret  # noqa: E402
from bot.db import utc_now_iso  # noqa: E402
from bot.hooks import sign_payload  # noqa: E402
from dashboard.db import ReadOnlyDB, SettingsStore  # noqa: E402
from packages.shared_core.cors import jwt_required, register_cors  # noqa: E402
from packages.shared_core.jwt_auth import resolve_jwt_secret  # noqa: E402


def create_hooks_app(
    db: ReadOnlyDB | None = None,
    settings_store: SettingsStore | None = None,
    jwt_secret: str | None = None,
    encryption_secret: str | None = None,
) -> Flask:
    app = Flask(__name__)
    register_cors(app)

    ro_db = db or ReadOnlyDB()
    s_store = settings_store or SettingsStore(sqlite_path=ro_db.sqlite_path)
    resolved_jwt_secret = resolve_jwt_secret(jwt_secret)
    enc_secret = resolve_encryption_secret(
        encryption_secret or os.getenv("SETTINGS_ENCRYPTION_KEY") or os.getenv("DASHBOARD_SECRET_KEY") or "dev-enc-key"
    )

    def _load_bot_settings_map() -> dict[str, str]:
        cfg_rows: dict[str, tuple[str, int]] = {}
        try:
            for r in ro_db.query("SELECT key, value_enc, is_secret FROM bot_settings"):
                cfg_rows[str(r["key"])] = (str(r["value_enc"]), int(r.get("is_secret") or 0))
        except Exception:
            cfg_rows = {}
        out: dict[str, str] = {}
        for k, (val, is_sec) in cfg_rows.items():
            if is_sec:
                try:
                    out[k] = decrypt_value(val, enc_secret)
                except Exception:
                    out[k] = ""
            else:
                out[k] = val
        return out

    def _get_bot_setting(cfg_map: dict[str, str], k: str) -> str:
        return cfg_map.get(k) or os.getenv(k, "").strip()

    def _dispatch_github_workflow(bot_repo: str, dispatch_tok: str, dry_run_val: str) -> tuple[bool, str]:
        if not bot_repo or not dispatch_tok:
            missing = "BOT_GITHUB_REPO" if not bot_repo else "BOT_DISPATCH_TOKEN/GH_TOKEN"
            return False, f"missing {missing}"
        try:
            gh_resp = httpx.post(
                f"https://api.github.com/repos/{bot_repo}/actions/workflows/bot.yml/dispatches",
                headers={
                    "Authorization": f"Bearer {dispatch_tok}",
                    "Accept": "application/vnd.github+json",
                },
                json={"ref": "main", "inputs": {"dry_run": dry_run_val}},
                timeout=8.0,
            )
            if gh_resp.status_code in (200, 201, 204):
                return True, f"HTTP {gh_resp.status_code}"
            return False, f"HTTP {gh_resp.status_code}: {gh_resp.text[:120]}"
        except Exception as exc:
            return False, str(exc)[:120]

    def _log_hook_event(event_type: str, ticket_key: str | None, details: str) -> None:
        if s_store.can_write():
            s_store.execute(
                "INSERT INTO events (type, ticket_key, details, created_at) VALUES (?, ?, ?, ?)",
                [event_type, ticket_key or None, details[:400], utc_now_iso()],
            )

    @app.get("/health")
    def health():
        return jsonify({"status": "ok", "service": "hooks-bot-worker"})

    @app.post("/api/trigger-bot")
    @jwt_required(admin_only=True, jwt_secret=resolved_jwt_secret)
    def trigger_bot_now():
        cfg_map = _load_bot_settings_map()
        bot_repo = _get_bot_setting(cfg_map, "BOT_GITHUB_REPO")
        dispatch_tok = _get_bot_setting(cfg_map, "BOT_DISPATCH_TOKEN") or _get_bot_setting(cfg_map, "GH_TOKEN")
        dry_run_val = _get_bot_setting(cfg_map, "DRY_RUN") or "true"
        ok, detail = _dispatch_github_workflow(bot_repo, dispatch_tok, dry_run_val)
        _log_hook_event("manual_dispatch", None, f"repo={bot_repo or '-'} ok={ok} ({detail})")
        return jsonify({"dispatched": ok, "detail": detail, "repo": bot_repo, "dry_run": dry_run_val}), (
            202 if ok else 400
        )

    @app.post("/hooks/jira/<project_name>")
    def jira_webhook(project_name: str):
        rows = ro_db.query(
            "SELECT name, webhook_secret_enc FROM projects WHERE LOWER(name) = LOWER(?)",
            [project_name],
        )
        if not rows or not rows[0].get("webhook_secret_enc"):
            _log_hook_event("jira_webhook_rejected", None, f"Webhook not configured for {project_name}")
            return jsonify({"error": "Webhook not configured for project"}), 401

        try:
            expected = decrypt_value(str(rows[0]["webhook_secret_enc"]), enc_secret)
        except Exception:
            _log_hook_event("jira_webhook_rejected", None, f"Invalid webhook config for {project_name}")
            return jsonify({"error": "Invalid webhook configuration"}), 401

        raw_body = request.get_data()
        header_secret = request.headers.get("X-Webhook-Secret", "")
        query_secret = request.args.get("secret", "")
        auth_hdr = request.headers.get("Authorization", "")
        bearer_secret = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
        sig_header = request.headers.get("X-Hub-Signature-256") or request.headers.get("X-Hub-Signature", "")
        expected_sig = sign_payload(raw_body, expected)

        valid_plain = any(
            bool(candidate and hmac.compare_digest(candidate, expected))
            for candidate in (header_secret, query_secret, bearer_secret)
        )
        valid_sig = bool(sig_header and hmac.compare_digest(sig_header, expected_sig))
        if not (valid_plain or valid_sig):
            _log_hook_event("jira_webhook_rejected", None, f"Unauthorized secret for {project_name}")
            return jsonify({"error": "Unauthorized"}), 401

        payload = request.get_json(silent=True) or {}
        issue = payload.get("issue") or {}
        issue_key = str(issue.get("key") or "")
        fields = issue.get("fields") or {}
        assignee = fields.get("assignee") or {}

        cfg_map = _load_bot_settings_map()
        if assignee:
            bot_acc = _get_bot_setting(cfg_map, "BOT_ACCOUNT_ID")
            bot_email = _get_bot_setting(cfg_map, "JIRA_EMAIL").lower()
            ass_acc = str(assignee.get("accountId") or "")
            ass_email = str(assignee.get("emailAddress") or "").lower()
            if (bot_acc or bot_email) and ass_acc != bot_acc and (not bot_email or ass_email != bot_email):
                _log_hook_event("jira_webhook_ignored", issue_key, f"Assignee mismatch for {rows[0]['name']}")
                return jsonify({"status": "ignored", "reason": "not assigned to bot"}), 202

        bot_repo = _get_bot_setting(cfg_map, "BOT_GITHUB_REPO")
        dispatch_tok = _get_bot_setting(cfg_map, "BOT_DISPATCH_TOKEN") or _get_bot_setting(cfg_map, "GH_TOKEN")
        dry_run_val = _get_bot_setting(cfg_map, "DRY_RUN") or "true"
        dispatched, dispatch_detail = _dispatch_github_workflow(bot_repo, dispatch_tok, dry_run_val)

        _log_hook_event(
            "jira_webhook",
            issue_key,
            f"Webhook for {rows[0]['name']} (dispatched={dispatched}; {dispatch_detail})",
        )
        return jsonify(
            {
                "status": "accepted",
                "project": rows[0]["name"],
                "ticket_key": issue_key,
                "dispatched": dispatched,
                "detail": dispatch_detail,
            }
        ), 202

    return app


app = create_hooks_app()
