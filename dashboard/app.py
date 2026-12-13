"""Flask application factory for the bug-fixer-bot analytics dashboard."""

from __future__ import annotations

import hmac
import json
import os
import re
import time
from pathlib import Path

import httpx
import yaml
from flask import Flask, Response, abort, flash, jsonify, redirect, render_template, request, session, url_for

from bot.crypto import decrypt_value, encrypt_value, mask_secret
from bot.db import utc_now_iso
from bot.hooks import sign_payload
from dashboard.auth import (
    LoginRateLimiter,
    admin_required,
    apply_security_headers,
    get_csrf_token,
    is_demo_session,
    login_required,
    validate_csrf,
    verify_admin_password,
)
from dashboard.db import ReadOnlyDB, SettingsStore
from dashboard.demo_data import get_demo_ro_db
from dashboard.queries import (
    GlobalFilters,
    get_failures_data,
    get_filter_options,
    get_fix_detail,
    get_fixes_data,
    get_limits_data,
    get_llm_usage_data,
    get_overview_data,
    get_projects_summary,
    get_runs_and_health_data,
    get_ticket_detail,
    get_tickets_data,
    rows_to_csv,
)


def _normalize_repo_slug(repo_input: str) -> str:
    s = repo_input.strip().rstrip("/")
    m = re.match(r"^https?://github\.com/([^/]+/[^/]+?)(?:\.git)?$", s, re.IGNORECASE)
    if m:
        return m.group(1)
    return s.removesuffix(".git")


def _extract_filters() -> GlobalFilters:
    return GlobalFilters(
        date_from=request.args.get("date_from", "").strip(),
        date_to=request.args.get("date_to", "").strip(),
        application=request.args.get("application", "").strip(),
        status=request.args.get("status", "").strip(),
        model=request.args.get("model", "").strip(),
        provider=request.args.get("provider", "").strip(),
        q=request.args.get("q", "").strip(),
    )


def create_app(
    db: ReadOnlyDB | None = None,
    admin_password_hash: str | None = None,
    secret_key: str | None = None,
    settings_store: SettingsStore | None = None,
    encryption_secret: str | None = None,
) -> Flask:
    base_dir = Path(__file__).resolve().parent
    app = Flask(
        __name__,
        template_folder=str(base_dir / "templates"),
        static_folder=str(base_dir / "static"),
    )
    app.config["SECRET_KEY"] = (
        secret_key or os.getenv("DASHBOARD_SECRET_KEY") or os.urandom(32).hex()
    )
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = os.getenv("VERCEL", "") == "1"

    ro_db = db or ReadOnlyDB()
    s_store = settings_store or SettingsStore(sqlite_path=ro_db.sqlite_path)
    enc_secret = (
        encryption_secret
        or os.getenv("SETTINGS_ENCRYPTION_KEY", "").strip()
        or app.config["SECRET_KEY"]
    )
    expected_username = os.getenv("ADMIN_USERNAME", "").strip()
    limiter = LoginRateLimiter()

    setting_fields = [
        ("JIRA_BASE_URL", "Jira Base URL", False, "https://your-org.atlassian.net"),
        ("JIRA_EMAIL", "Jira Bot Email", False, "bot@example.com"),
        ("JIRA_TOKEN", "Jira API Token", True, "Paste Jira API token"),
        ("BOT_ACCOUNT_ID", "Jira Bot Account ID", False, "557058:..."),
        ("GH_TOKEN", "GitHub Token (GH_TOKEN)", True, "github_pat_..."),
        ("GROQ_API_KEY", "Groq API Key", True, "gsk_..."),
        ("CLOUDFLARE_ACCOUNT_ID", "Cloudflare Account ID (Optional)", False, ""),
        ("CLOUDFLARE_API_TOKEN", "Cloudflare API Token (Optional)", True, ""),
        ("GEMINI_API_KEY", "Google Gemini API Key (Optional Free Tier)", True, "AIza..."),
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
        ("GIT_AUTHOR_EMAIL", "Git Commit Author Email", False, "bot@example.com"),
        ("JIRA_BASE_URL_PUBLIC", "Dashboard Jira Browse Base URL", False, "https://your-org.atlassian.net"),
        ("DEFAULT_INSTALL_COMMAND", "Default Install Command", False, "pip install -r requirements.txt"),
        ("DEFAULT_TEST_COMMAND", "Default Test Command", False, "pytest -q"),
        (
            "DEFAULT_PROTECTED_PATHS",
            "Default Protected Paths (comma-separated)",
            False,
            ".github/workflows/, .env, auth/",
        ),
        ("DEFAULT_ALLOWED_PATHS", "Default Allowed Paths (comma-separated)", False, "src/, app/, tests/"),
    ]
    jira_public_url = os.getenv("JIRA_BASE_URL_PUBLIC", "").rstrip("/")
    providers_yaml = base_dir.parent / "providers.yaml"

    app.after_request(apply_security_headers)

    @app.context_processor
    def inject_globals():
        demo = is_demo_session()
        pub_jira = "https://demo-jira.example.com" if demo else jira_public_url
        if not pub_jira and not demo:
            try:
                rows = ro_db.query("SELECT value_enc FROM bot_settings WHERE key = 'JIRA_BASE_URL_PUBLIC'")
                if rows and rows[0].get("value_enc"):
                    pub_jira = str(rows[0]["value_enc"]).rstrip("/")
            except Exception:
                pub_jira = ""
        return {
            "csrf_token": get_csrf_token(),
            "jira_base_url": pub_jira,
            "is_demo": demo,
        }

    schema_file = Path(__file__).resolve().parent.parent / "schema.sql"

    def active_db() -> ReadOnlyDB:
        return get_demo_ro_db(schema_file) if is_demo_session() else ro_db

    @app.route("/demo", methods=["GET", "POST"])
    def demo_login():
        if request.method == "POST":
            validate_csrf(request)
        session.clear()
        session["admin_authenticated"] = True
        session["user_role"] = "demo"
        return redirect(url_for("overview"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("admin_authenticated"):
            return redirect(url_for("overview"))
        if request.method == "POST":
            validate_csrf(request)
            ip = request.remote_addr or "unknown"
            if limiter.is_blocked(ip):
                flash("Too many failed login attempts. Please wait a few minutes.", "error")
                return render_template("login.html", require_username=bool(expected_username)), 429
            pw = request.form.get("password", "")
            uname = request.form.get("username", "").strip()
            if hmac.compare_digest(uname.lower(), "demo") and hmac.compare_digest(pw, "demo"):
                limiter.reset(ip)
                session.clear()
                session["admin_authenticated"] = True
                session["user_role"] = "demo"
                return redirect(url_for("overview"))
            user_ok = True
            if expected_username:
                user_ok = bool(uname and hmac.compare_digest(uname, expected_username))
            if user_ok and verify_admin_password(pw, admin_password_hash):
                limiter.reset(ip)
                session.clear()
                session["admin_authenticated"] = True
                session["user_role"] = "admin"
                next_url = request.args.get("next") or url_for("overview")
                if not next_url.startswith("/"):
                    next_url = url_for("overview")
                return redirect(next_url)
            limiter.record_failure(ip)
            flash("Invalid credentials.", "error")
            return render_template("login.html", require_username=bool(expected_username)), 401
        return render_template("login.html", require_username=bool(expected_username))

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        validate_csrf(request)
        session.clear()
        return redirect(url_for("login"))

    @app.route("/")
    def overview():
        if not session.get("admin_authenticated"):
            return render_template("landing.html")
        f = _extract_filters()
        return render_template(
            "overview.html",
            active_page="overview",
            filters=f,
            filter_options=get_filter_options(active_db()),
            data=get_overview_data(active_db(), f),
        )

    @app.route("/tickets")
    @login_required
    def tickets():
        f = _extract_filters()
        return render_template(
            "tickets.html",
            active_page="tickets",
            filters=f,
            filter_options=get_filter_options(active_db()),
            data=get_tickets_data(active_db(), f),
        )

    @app.route("/tickets/<jira_key>")
    @login_required
    def ticket_detail(jira_key: str):
        detail = get_ticket_detail(active_db(), jira_key)
        if not detail:
            abort(404)
        return render_template(
            "ticket_detail.html",
            active_page="tickets",
            filters=_extract_filters(),
            filter_options=get_filter_options(active_db()),
            detail=detail,
        )

    @app.route("/fixes")
    @login_required
    def fixes():
        f = _extract_filters()
        return render_template(
            "fixes.html",
            active_page="fixes",
            filters=f,
            filter_options=get_filter_options(active_db()),
            data=get_fixes_data(active_db(), f),
        )

    @app.route("/fixes/<int:fix_id>")
    @login_required
    def fix_detail(fix_id: int):
        detail = get_fix_detail(active_db(), fix_id)
        if not detail:
            abort(404)
        return render_template(
            "fix_detail.html",
            active_page="fixes",
            filters=_extract_filters(),
            filter_options=get_filter_options(active_db()),
            detail=detail,
        )

    @app.route("/llm")
    @login_required
    def llm_usage():
        f = _extract_filters()
        return render_template(
            "llm.html",
            active_page="llm",
            filters=f,
            filter_options=get_filter_options(active_db()),
            data=get_llm_usage_data(active_db(), f),
        )

    @app.route("/limits")
    @login_required
    def limits():
        f = _extract_filters()
        return render_template(
            "limits.html",
            active_page="limits",
            filters=f,
            filter_options=get_filter_options(active_db()),
            data=get_limits_data(active_db(), f, providers_yaml),
        )

    @app.route("/failures")
    @login_required
    def failures():
        f = _extract_filters()
        return render_template(
            "failures.html",
            active_page="failures",
            filters=f,
            filter_options=get_filter_options(active_db()),
            data=get_failures_data(active_db(), f),
        )

    @app.route("/runs")
    @login_required
    def runs():
        f = _extract_filters()
        return render_template(
            "runs.html",
            active_page="runs",
            filters=f,
            filter_options=get_filter_options(active_db()),
            data=get_runs_and_health_data(active_db(), f),
        )

    @app.route("/export/<dataset>.csv")
    @login_required
    def export_csv(dataset: str):
        f = _extract_filters()
        db_cur = active_db()
        if dataset == "tickets":
            rows = get_tickets_data(db_cur, f)["tickets"]
        elif dataset == "fixes":
            rows = get_fixes_data(db_cur, f)["fixes"]
        elif dataset == "llm_calls":
            rows = get_llm_usage_data(db_cur, f)["calls"]
        elif dataset == "limits":
            rows = get_limits_data(db_cur, f, providers_yaml)["rows"]
        elif dataset == "failures":
            rows = get_failures_data(db_cur, f)["failed_tickets"]
        elif dataset == "runs":
            rows = get_runs_and_health_data(db_cur, f)["runs"]
        else:
            abort(404)

        csv_text = rows_to_csv(rows)
        return Response(
            csv_text,
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename={dataset}.csv"},
        )

    @app.route("/api/drilldown")
    @login_required
    def api_drilldown():
        kind = request.args.get("kind", "tickets").strip()
        label = request.args.get("label", "").strip()
        series = request.args.get("series", "").strip()
        f = _extract_filters()

        db_cur = active_db()
        if kind == "tickets":
            if label and not f.status and request.args.get("by") == "status":
                f.status = label
            elif label and not f.application and request.args.get("by") == "app":
                f.application = label
            elif label and request.args.get("by") == "day":
                f.date_from = label
                f.date_to = label
            rows = get_tickets_data(db_cur, f)["tickets"][:25]
            return jsonify({"rows": rows, "page_url": url_for("tickets", **f.to_dict())})

        if kind == "fixes":
            if label and request.args.get("by") == "status":
                f.status = label
            rows = get_fixes_data(db_cur, f)["fixes"][:25]
            return jsonify({"rows": rows, "page_url": url_for("fixes", **f.to_dict())})

        if kind == "llm":
            if series and request.args.get("by") == "model":
                f.model = series
            elif label and request.args.get("by") == "day":
                f.date_from = label
                f.date_to = label
            rows = get_llm_usage_data(db_cur, f)["calls"][:25]
            return jsonify({"rows": rows, "page_url": url_for("llm_usage", **f.to_dict())})

        if kind == "limits":
            rows = get_limits_data(db_cur, f, providers_yaml)["rows"][:25]
            return jsonify({"rows": rows, "page_url": url_for("limits", **f.to_dict())})

        if kind == "failures":
            rows = get_failures_data(db_cur, f)["failed_runs"][:25]
            return jsonify({"rows": rows, "page_url": url_for("failures", **f.to_dict())})

        if kind == "runs":
            rows = get_runs_and_health_data(db_cur, f)["runs"][:25]
            return jsonify({"rows": rows, "page_url": url_for("runs", **f.to_dict())})

        return jsonify({"rows": [], "page_url": url_for("overview")})

    model_cache: dict[str, tuple[float, list[str]]] = {}

    @app.route("/api/provider-models")
    @login_required
    def api_provider_models():
        provider = request.args.get("provider", "").strip()
        yaml_models: dict[str, list[str]] = {}
        yaml_urls: dict[str, tuple[str, str]] = {}
        if providers_yaml.exists():
            raw_p = yaml.safe_load(providers_yaml.read_text(encoding="utf-8")) or {}
            for pname, pdata in (raw_p.get("providers") or {}).items():
                yaml_models[pname] = list((pdata.get("models") or {}).keys())
                if pdata.get("base_url") and pdata.get("api_key_env"):
                    yaml_urls[pname] = (str(pdata["base_url"]).rstrip("/"), str(pdata["api_key_env"]))

        fallback = yaml_models.get(provider, [])
        now = time.monotonic()
        cached = model_cache.get(provider)
        if cached and (now - cached[0]) < 300:
            return jsonify({"provider": provider, "models": cached[1], "source": "cache"})

        if provider not in yaml_urls:
            return jsonify({"provider": provider, "models": fallback, "source": "config"})

        base_url, key_env = yaml_urls[provider]
        api_key = os.getenv(key_env, "").strip()
        if not api_key:
            try:
                rows = ro_db.query("SELECT value_enc, is_secret FROM bot_settings WHERE key = ?", [key_env])
                if rows:
                    raw_v = str(rows[0]["value_enc"])
                    api_key = decrypt_value(raw_v, enc_secret) if rows[0].get("is_secret") else raw_v
            except Exception:
                api_key = ""

        if not api_key:
            return jsonify({"provider": provider, "models": fallback, "source": "config"})

        try:
            resp = httpx.get(
                f"{base_url}/models",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=6.0,
            )
            if resp.status_code != 200:
                return jsonify({"provider": provider, "models": fallback, "source": "config"})
            raw_ids = [str(m["id"]) for m in resp.json().get("data", []) if "id" in m]
            if provider == "openrouter":
                live = sorted(mid for mid in raw_ids if mid.endswith(":free"))
            elif provider == "gemini":
                skip = ("tts", "image", "embedding", "native-audio", "aqa", "veo", "imagen")
                live = sorted(
                    {
                        mid.removeprefix("models/")
                        for mid in raw_ids
                        if "gemini" in mid.lower() and not any(s in mid.lower() for s in skip)
                    }
                )
            elif provider == "groq":
                skip = ("whisper", "tts", "guard")
                live = sorted(mid for mid in raw_ids if not any(s in mid.lower() for s in skip))
            else:
                live = sorted(raw_ids)

            merged = list(dict.fromkeys([*fallback, *live])) if live else fallback
            model_cache[provider] = (now, merged)
            return jsonify({"provider": provider, "models": merged, "source": "live"})
        except Exception:
            return jsonify({"provider": provider, "models": fallback, "source": "config"})

    @app.route("/settings", methods=["GET", "POST"])
    @admin_required
    def settings():
        if request.method == "POST":
            validate_csrf(request)
            if is_demo_session():
                abort(403, description="Demo Mode is read-only.")
            if not s_store.can_write():
                flash("TURSO_WRITE_TOKEN is not configured on Vercel; settings are read-only.", "error")
                return redirect(url_for("settings"))

            action = request.form.get("action", "save")
            if action == "clear":
                key_to_clear = request.form.get("clear_key", "")
                if any(k == key_to_clear for k, _, _, _ in setting_fields):
                    s_store.execute("DELETE FROM bot_settings WHERE key = ?", [key_to_clear])
                    flash(f"Cleared {key_to_clear}.", "ok")
                return redirect(url_for("settings"))

            updated_count = 0
            for key, _label, is_secret, _ph in setting_fields:
                val = request.form.get(key, "").strip()
                if not val:
                    continue
                stored = encrypt_value(val, enc_secret) if is_secret else val
                s_store.execute(
                    """
                    INSERT INTO bot_settings (key, value_enc, is_secret, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value_enc=excluded.value_enc,
                        is_secret=excluded.is_secret,
                        updated_at=excluded.updated_at
                    """,
                    [key, stored, 1 if is_secret else 0, utc_now_iso()],
                )
                updated_count += 1
            flash(f"Saved {updated_count} setting(s) encrypted to database.", "ok")
            return redirect(url_for("settings"))

        existing_rows: dict[str, dict[str, str]] = {}
        try:
            for r in ro_db.query("SELECT key, value_enc, is_secret, updated_at FROM bot_settings"):
                existing_rows[str(r["key"])] = r
        except Exception:
            existing_rows = {}

        rendered_fields = []
        for key, label, is_secret, placeholder in setting_fields:
            row = existing_rows.get(key)
            display_val = ""
            configured = False
            updated_at = ""
            if row:
                configured = True
                updated_at = str(row.get("updated_at") or "")
                raw_enc = str(row.get("value_enc") or "")
                if is_secret:
                    try:
                        display_val = mask_secret(decrypt_value(raw_enc, enc_secret))
                    except Exception:
                        display_val = "••••••••"
                else:
                    display_val = raw_enc
            rendered_fields.append(
                {
                    "key": key,
                    "label": label,
                    "is_secret": is_secret,
                    "placeholder": placeholder,
                    "configured": configured,
                    "display_val": display_val,
                    "updated_at": updated_at,
                }
            )

        return render_template(
            "settings.html",
            active_page="settings",
            filters=_extract_filters(),
            filter_options={"applications": [], "statuses": [], "models": [], "providers": []},
            fields=rendered_fields,
            can_write=s_store.can_write(),
        )

    @app.route("/projects", methods=["GET", "POST"])
    @login_required
    def projects():
        role_names = [
            ("analyzer", "Analyzer"),
            ("planner", "Planner"),
            ("coder", "Developer (Coder)"),
            ("reviewer", "Reviewer"),
            ("helper", "Helper"),
        ]
        if request.method == "POST":
            validate_csrf(request)
            if is_demo_session():
                abort(403, description="Demo Mode is read-only.")
            if not s_store.can_write():
                flash("TURSO_WRITE_TOKEN is required to create or update projects.", "error")
                return redirect(url_for("projects"))

            action = request.form.get("action", "save")
            if action == "delete":
                del_name = request.form.get("name", "").strip()
                if del_name:
                    s_store.execute("DELETE FROM projects WHERE name = ?", [del_name])
                    flash(f"Deleted project '{del_name}'.", "ok")
                return redirect(url_for("projects"))

            name = request.form.get("name", "").strip()
            repo = _normalize_repo_slug(request.form.get("repo", ""))
            if not name or not repo:
                flash("Project name and repository are required.", "error")
                return redirect(url_for("projects"))

            base_branch = request.form.get("base_branch", "develop").strip() or "develop"
            install_cmd = request.form.get("install_command", "").strip()
            test_cmd = request.form.get("test_command", "").strip()
            protected_paths = [
                p.strip() for p in request.form.get("protected_paths", "").split(",") if p.strip()
            ]
            allowed_paths = [
                p.strip() for p in request.form.get("allowed_paths", "").split(",") if p.strip()
            ]
            jira_base_url = request.form.get("jira_base_url", "").strip()
            jira_email = request.form.get("jira_email", "").strip()
            bot_account_id = request.form.get("bot_account_id", "").strip()

            roles_cfg: dict[str, dict[str, str]] = {}
            for rkey, _rlabel in role_names:
                prov = request.form.get(f"role_{rkey}_provider", "").strip()
                mod = request.form.get(f"role_{rkey}_model", "").strip()
                if prov and mod:
                    roles_cfg[rkey] = {"provider": prov, "model": mod}

            existing_rows = ro_db.query("SELECT * FROM projects WHERE name = ?", [name])
            existing = existing_rows[0] if existing_rows else {}

            llm_keys: dict[str, str] = {}
            if existing.get("llm_api_keys_enc") and str(existing["llm_api_keys_enc"]) != "{}":
                try:
                    llm_keys = json.loads(decrypt_value(str(existing["llm_api_keys_enc"]), enc_secret))
                except Exception:
                    llm_keys = {}
            for kname in ("GROQ_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"):
                val = request.form.get(f"llm_{kname}", "").strip()
                if val:
                    llm_keys[kname] = val

            # Dynamic "+ Add" LLM role/key rows
            dyn_roles = request.form.getlist("role_row_role[]")
            dyn_provs = request.form.getlist("role_row_provider[]")
            dyn_models = request.form.getlist("role_row_model[]")
            dyn_keys = request.form.getlist("role_row_api_key[]")
            for r_val, p_val, m_val, k_val in zip(dyn_roles, dyn_provs, dyn_models, dyn_keys):
                r_val = r_val.strip()
                p_val = p_val.strip()
                m_val = m_val.strip()
                k_val = k_val.strip()
                if r_val and p_val and m_val:
                    roles_cfg[r_val] = {"provider": p_val, "model": m_val}
                if k_val:
                    if r_val:
                        llm_keys[f"ROLE_{r_val.upper()}_API_KEY"] = k_val
                    if p_val == "groq" and "GROQ_API_KEY" not in llm_keys:
                        llm_keys["GROQ_API_KEY"] = k_val
                    elif p_val == "cloudflare_workers_ai" and "CLOUDFLARE_API_TOKEN" not in llm_keys:
                        llm_keys["CLOUDFLARE_API_TOKEN"] = k_val

            gh_tok = request.form.get("gh_token", "").strip()
            gh_tok_enc = encrypt_value(gh_tok, enc_secret) if gh_tok else existing.get("gh_token_enc")

            jira_tok = request.form.get("jira_token", "").strip()
            jira_tok_enc = encrypt_value(jira_tok, enc_secret) if jira_tok else existing.get("jira_token_enc")

            webhook_url = request.form.get("webhook_url", "").strip()
            webhook_secret = request.form.get("webhook_secret", "").strip()
            webhook_secret_enc = (
                encrypt_value(webhook_secret, enc_secret)
                if webhook_secret
                else existing.get("webhook_secret_enc")
            )

            llm_keys_enc = encrypt_value(json.dumps(llm_keys), enc_secret) if llm_keys else "{}"

            now_iso = utc_now_iso()
            s_store.execute(
                """
                INSERT INTO projects (
                    name, repo, base_branch, install_command, test_command,
                    protected_paths, allowed_paths,
                    gh_token_enc, jira_base_url, jira_email, jira_token_enc, bot_account_id,
                    llm_roles_json, llm_api_keys_enc, webhook_url, webhook_secret_enc,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    repo=excluded.repo,
                    base_branch=excluded.base_branch,
                    install_command=excluded.install_command,
                    test_command=excluded.test_command,
                    protected_paths=excluded.protected_paths,
                    allowed_paths=excluded.allowed_paths,
                    gh_token_enc=excluded.gh_token_enc,
                    jira_base_url=excluded.jira_base_url,
                    jira_email=excluded.jira_email,
                    jira_token_enc=excluded.jira_token_enc,
                    bot_account_id=excluded.bot_account_id,
                    llm_roles_json=excluded.llm_roles_json,
                    llm_api_keys_enc=excluded.llm_api_keys_enc,
                    webhook_url=excluded.webhook_url,
                    webhook_secret_enc=excluded.webhook_secret_enc,
                    updated_at=excluded.updated_at
                """,
                [
                    name,
                    repo,
                    base_branch,
                    install_cmd,
                    test_cmd,
                    json.dumps(protected_paths),
                    json.dumps(allowed_paths),
                    gh_tok_enc,
                    jira_base_url,
                    jira_email,
                    jira_tok_enc,
                    bot_account_id,
                    json.dumps(roles_cfg),
                    llm_keys_enc,
                    webhook_url,
                    webhook_secret_enc,
                    now_iso,
                    now_iso,
                ],
            )
            flash(f"Saved project '{name}'.", "ok")
            return redirect(url_for("projects"))

        provider_models: dict[str, list[str]] = {}
        if providers_yaml.exists():
            raw_p = yaml.safe_load(providers_yaml.read_text(encoding="utf-8")) or {}
            for pname, pdata in (raw_p.get("providers") or {}).items():
                provider_models[pname] = list((pdata.get("models") or {}).keys())

        projects_list = get_projects_summary(active_db())
        edit_name = request.args.get("edit", "").strip()
        edit_proj = next((p for p in projects_list if p["name"] == edit_name), None)
        if edit_proj:
            try:
                edit_proj["protected_paths_csv"] = ", ".join(json.loads(str(edit_proj.get("protected_paths") or "[]")))
            except Exception:
                edit_proj["protected_paths_csv"] = ""
            try:
                edit_proj["allowed_paths_csv"] = ", ".join(json.loads(str(edit_proj.get("allowed_paths") or "[]")))
            except Exception:
                edit_proj["allowed_paths_csv"] = ""

        return render_template(
            "projects.html",
            active_page="projects",
            filters=_extract_filters(),
            filter_options={"applications": [], "statuses": [], "models": [], "providers": []},
            projects=projects_list,
            edit_proj=edit_proj,
            role_names=role_names,
            provider_models=provider_models,
            can_write=s_store.can_write(),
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

    @app.route("/api/trigger-bot", methods=["POST"])
    @admin_required
    def trigger_bot_now():
        validate_csrf(request)
        cfg_map = _load_bot_settings_map()
        bot_repo = _get_bot_setting(cfg_map, "BOT_GITHUB_REPO")
        dispatch_tok = _get_bot_setting(cfg_map, "BOT_DISPATCH_TOKEN") or _get_bot_setting(cfg_map, "GH_TOKEN")
        dry_run_val = _get_bot_setting(cfg_map, "DRY_RUN") or "true"
        ok, detail = _dispatch_github_workflow(bot_repo, dispatch_tok, dry_run_val)
        _log_hook_event("manual_dispatch", None, f"repo={bot_repo or '-'} ok={ok} ({detail})")
        if request.accept_mimetypes.best == "application/json" and not request.form:
            return jsonify({"dispatched": ok, "detail": detail, "repo": bot_repo}), (202 if ok else 400)
        if ok:
            flash(f"Triggered Bug Fixer Bot workflow on {bot_repo} (dry_run={dry_run_val}).", "ok")
        else:
            flash(f"Could not trigger workflow: {detail}", "err")
        return redirect(url_for("settings"))

    @app.route("/hooks/jira/<project_name>", methods=["POST"])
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
