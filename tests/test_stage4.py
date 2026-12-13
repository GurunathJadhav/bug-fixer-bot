"""Stage 4 unit tests: dashboard auth, CSRF, rate limit, security headers, 9 pages, filters, CSV."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from argon2 import PasswordHasher

from bot.db import Database
from dashboard.app import create_app
from dashboard.db import ReadOnlyDB

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def seeded_app(tmp_path: Path):
    db_file = tmp_path / "dash_test.db"
    wdb = Database(sqlite_path=str(db_file), schema_path=ROOT / "schema.sql")
    wdb.init_schema()
    wdb.execute(
        "INSERT INTO tickets (jira_key, application, summary, severity, status, "
        "received_at, finished_at, verdict, reason) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            "BUG-1",
            "sample-api",
            "Crash on /orders",
            "high",
            "pr_opened",
            "2026-12-12T10:00:00Z",
            "2026-12-12T10:05:00Z",
            "valid",
            "Zero division",
        ],
    )
    wdb.execute(
        "INSERT INTO tickets (jira_key, application, summary, severity, status, "
        "received_at, finished_at, verdict, reason) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            "BUG-2",
            "billing-api",
            "Invalid report",
            "low",
            "failed",
            "2026-12-12T11:00:00Z",
            "2026-12-12T11:02:00Z",
            "invalid",
            "Missing info",
        ],
    )
    wdb.execute(
        "INSERT INTO runs (run_id, ticket_key, started_at, ended_at, github_run_url, dry_run, outcome) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ["run-1", "BUG-1", "2026-12-12T10:00:00Z", "2026-12-12T10:05:00Z", "https://github.com/r/1", 0, "pr_opened"],
    )
    wdb.execute(
        "INSERT INTO runs (run_id, ticket_key, started_at, ended_at, github_run_url, dry_run, outcome) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ["run-2", "BUG-2", "2026-12-12T11:00:00Z", "2026-12-12T11:02:00Z", "https://github.com/r/2", 1, "failed"],
    )
    wdb.execute(
        "INSERT INTO steps (run_id, name, started_at, duration_ms, status, error_summary) VALUES (?, ?, ?, ?, ?, ?)",
        ["run-1", "plan", "2026-12-12T10:01:00Z", 420, "ok", None],
    )
    wdb.execute(
        "INSERT INTO steps (run_id, name, started_at, duration_ms, status, error_summary) VALUES (?, ?, ?, ?, ?, ?)",
        ["run-2", "analyze", "2026-12-12T11:01:00Z", 300, "fail", "Low confidence"],
    )
    wdb.execute(
        "INSERT INTO llm_calls (run_id, role, provider, model, input_tokens, "
        "output_tokens, latency_ms, status, was_fallback, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ["run-1", "coder", "groq", "qwen/qwen3.8-27b", 400, 120, 350, "ok", 0, "2026-12-12T10:02:00Z"],
    )
    wdb.execute(
        "INSERT INTO fixes (ticket_key, branch, pr_url, pr_state, files_changed, "
        "lines_added, lines_removed, tests_passed, loops, merged_at, review_outcome) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            "BUG-1",
            "fix/BUG-1-orders",
            "https://github.com/owner/sample-api/pull/10",
            "merged",
            1,
            12,
            3,
            1,
            1,
            "2026-12-12T12:00:00Z",
            "approved",
        ],
    )
    wdb.execute(
        "INSERT INTO limit_usage (provider, model, window_start, window_type, requests, tokens, hit_limit) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ["groq", "qwen/qwen3.8-27b", "2026-12-12T10:02:00Z", "minute", 1, 520, 1],
    )
    wdb.execute(
        "INSERT INTO events (type, ticket_key, details, created_at) VALUES (?, ?, ?, ?)",
        ["healthcheck", None, "groq=pass: 4 models", "2026-12-12T09:59:00Z"],
    )

    pw_hash = PasswordHasher().hash("correct-horse-battery")
    ro_db = ReadOnlyDB(turso_url="", turso_read_token="", sqlite_path=str(db_file))
    app = create_app(db=ro_db, admin_password_hash=pw_hash, secret_key="test-secret-key")
    app.config["TESTING"] = True
    return app


def _get_csrf(html: str) -> str:
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, "CSRF token not found in form"
    return m.group(1)


def test_auth_csrf_rate_limit_and_headers(seeded_app):
    client = seeded_app.test_client()

    # Unauthenticated GET / renders landing page; protected /tickets redirects to /login
    landing_resp = client.get("/")
    assert landing_resp.status_code == 200
    assert "Try Live Demo" in landing_resp.get_data(as_text=True)

    resp = client.get("/tickets")
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "Content-Security-Policy" in resp.headers
    assert "Strict-Transport-Security" in resp.headers

    # Missing CSRF -> 403
    bad_csrf = client.post("/login", data={"password": "correct-horse-battery"})
    assert bad_csrf.status_code == 403

    # Rate limit after repeated failures
    login_page = client.get("/login")
    csrf = _get_csrf(login_page.get_data(as_text=True))
    for _ in range(8):
        r = client.post("/login", data={"csrf_token": csrf, "password": "wrong"})
        assert r.status_code == 401
    blocked = client.post("/login", data={"csrf_token": csrf, "password": "correct-horse-battery"})
    assert blocked.status_code == 429


def test_all_9_pages_filters_and_csv(seeded_app):
    client = seeded_app.test_client()
    login_page = client.get("/login")
    csrf = _get_csrf(login_page.get_data(as_text=True))

    ok = client.post("/login", data={"csrf_token": csrf, "password": "correct-horse-battery"}, follow_redirects=False)
    assert ok.status_code == 302
    set_cookie = ok.headers.get("Set-Cookie", "")
    assert "HttpOnly" in set_cookie

    for path in ["/", "/tickets", "/tickets/BUG-1", "/fixes", "/fixes/1", "/llm", "/limits", "/failures", "/runs"]:
        res = client.get(path)
        assert res.status_code == 200, f"Failed on {path}"
        csp = res.headers.get("Content-Security-Policy", "")
        assert "https://fonts.googleapis.com" in csp
        assert "https://fonts.gstatic.com" in csp
        html = res.get_data(as_text=True)
        assert "Plus+Jakarta+Sans" in html
        assert "JetBrains+Mono" in html

    # Filter & drill-down verification
    filtered = client.get("/tickets?application=sample-api")
    body = filtered.get_data(as_text=True)
    assert "BUG-1" in body
    assert "BUG-2" not in body

    # CSV export verification
    for ds in ["tickets", "fixes", "llm_calls", "limits", "failures", "runs"]:
        csv_res = client.get(f"/export/{ds}.csv")
        assert csv_res.status_code == 200
        assert "text/csv" in csv_res.content_type

    # Drill-down modal API verification
    for kind in ["tickets", "fixes", "llm", "limits", "failures", "runs"]:
        dd = client.get(f"/api/drilldown?kind={kind}")
        assert dd.status_code == 200
        payload = dd.get_json()
        assert "rows" in payload and "page_url" in payload

    # Ticket detail full pipeline verification
    td_html = client.get("/tickets/BUG-1").get_data(as_text=True)
    assert "Full Ticket Pipeline" in td_html
    assert "Ticket Received" in td_html
    assert "PR Created" in td_html

    # Provider models dropdown API verification
    pm = client.get("/api/provider-models?provider=groq")
    assert pm.status_code == 200
    assert "openai/gpt-oss-120b" in pm.get_json()["models"]

    # Vercel entrypoint import check
    from dashboard.api.index import app as vercel_app

    assert vercel_app is not None


def test_open_vs_merged_prs_and_daily_limits(tmp_path: Path):
    from bot.db import Database
    from dashboard.db import ReadOnlyDB
    from dashboard.queries import GlobalFilters, get_limits_data, get_overview_data

    db_file = tmp_path / "accuracy.db"
    db = Database(sqlite_path=str(db_file), schema_path="schema.sql")
    db.init_schema()
    db.upsert_ticket(
        "T-1",
        "app1",
        "Merged ticket",
        "pr_opened",
        severity="low",
        verdict="valid",
        finished_at="2099-01-01T00:05:00Z",
    )
    db.record_fix(
        "T-1",
        "fix/T-1",
        "https://github.com/o/r/pull/1",
        "merged",
        1,
        2,
        1,
        True,
        1,
        "approved",
    )

    ro = ReadOnlyDB(turso_url="", turso_read_token="", sqlite_path=str(db_file))
    ov = get_overview_data(ro, GlobalFilters())
    assert ov["kpis"]["prs_opened"] == 0
    assert ov["kpis"]["prs_merged"] == 1
    assert ov["kpis"]["median_time_min"] > 0

    lim = get_limits_data(ro, GlobalFilters(provider="gemini"), "providers.yaml")
    assert any(g["provider"] == "gemini" and g["model"] == "gemini-2.5-flash" for g in lim["gauges"])


def test_demo_mode_routes_and_read_only_guardrails(seeded_app):
    client = seeded_app.test_client()

    # Demo login via credentials demo/demo
    login_html = client.get("/login").get_data(as_text=True)
    csrf = _get_csrf(login_html)
    res = client.post(
        "/login",
        data={"csrf_token": csrf, "username": "demo", "password": "demo"},
        follow_redirects=False,
    )
    assert res.status_code == 302

    for path in [
        "/",
        "/projects",
        "/tickets",
        "/tickets/DEMO-1",
        "/fixes",
        "/fixes/1",
        "/llm",
        "/limits",
        "/failures",
        "/runs",
        "/api/drilldown?kind=tickets",
        "/export/tickets.csv",
    ]:
        r = client.get(path)
        assert r.status_code == 200, f"Demo failed on {path}"
        if path == "/":
            html = r.get_data(as_text=True)
            assert "DEMO MODE" in html
            assert "Tokens &amp; Settings" not in html

    # Settings and write endpoints must be blocked (403) in Demo Mode
    assert client.get("/settings").status_code == 403
    proj_html = client.get("/projects").get_data(as_text=True)
    csrf2 = _get_csrf(proj_html)
    assert client.post("/projects", data={"csrf_token": csrf2, "action": "save", "name": "hack"}).status_code == 403
    assert client.post("/api/trigger-bot", data={"csrf_token": csrf2}).status_code == 403
