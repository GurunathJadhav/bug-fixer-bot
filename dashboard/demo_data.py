"""Standalone sanitized demo database for public read-only Demo Mode."""

from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from bot.db import Database
from dashboard.db import ReadOnlyDB

_DEMO_DB_INSTANCE: ReadOnlyDB | None = None


def get_demo_ro_db(schema_path: Path | str = "schema.sql") -> ReadOnlyDB:
    """Return a cached ReadOnlyDB backed by a sanitized temporary SQLite demo database."""
    global _DEMO_DB_INSTANCE
    if _DEMO_DB_INSTANCE is not None and Path(_DEMO_DB_INSTANCE.sqlite_path).exists():
        return _DEMO_DB_INSTANCE

    demo_path = Path(tempfile.gettempdir()) / "bug_fixer_bot_demo_v1.sqlite"
    if demo_path.exists():
        demo_path.unlink()

    db = Database(
        turso_url="",
        turso_token="",
        sqlite_path=str(demo_path),
        schema_path=schema_path,
    )
    db.init_schema()
    _populate_demo_data(db)

    _DEMO_DB_INSTANCE = ReadOnlyDB(turso_url="", turso_read_token="", sqlite_path=str(demo_path))
    return _DEMO_DB_INSTANCE


def _populate_demo_data(db: Database) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    today_iso = now.strftime("%Y-%m-%d")
    yesterday_iso = (now - timedelta(days=1)).strftime("%Y-%m-%d")

    demo_roles = json.dumps(
        {
            "analyzer": {"provider": "gemini", "model": "gemini-2.5-flash-lite"},
            "helper": {"provider": "gemini", "model": "gemini-2.5-flash-lite"},
            "planner": {"provider": "gemini", "model": "gemini-2.5-flash"},
            "coder": {"provider": "gemini", "model": "gemini-2.5-flash"},
            "reviewer": {"provider": "openrouter", "model": "google/gemma-4-31b-it:free"},
        }
    )
    db.execute(
        """
        INSERT INTO projects (
            name, repo, base_branch, install_command, test_command,
            jira_email, llm_roles_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            "demo-converter-app",
            "demo-org/image-pdf-converter",
            "develop",
            "pip install -r requirements.txt",
            "python -m compileall -q .",
            "demo-bot@example.com",
            demo_roles,
            f"{yesterday_iso}T09:00:00Z",
            f"{today_iso}T09:00:00Z",
        ],
    )

    tickets = [
        (
            "DEMO-1", "Clear All button does not reset upload queue", "low", "pr_opened",
            "valid", "Fixed mismatched button ID in static/app.js", yesterday_iso, "merged", 1, 2, 3,
        ),
        (
            "DEMO-2", "Preview Order button shows placeholder banner only", "low", "pr_opened",
            "valid", "Rendered numbered page preview cards in modal", yesterday_iso, "merged", 3, 18, 4,
        ),
        (
            "DEMO-3", "Preview modal width too narrow on desktop viewports", "medium", "pr_opened",
            "valid", "Widened modal container to 90vw with responsive grid", yesterday_iso, "merged", 2, 12, 5,
        ),
        (
            "DEMO-4", "PDF export fails on uppercase .PNG extensions", "medium", "pr_opened",
            "valid", "Normalized extension check with .lower()", yesterday_iso, "merged", 2, 6, 2,
        ),
        (
            "DEMO-5", "Missing attachment format validation error message", "medium", "failed",
            "error", "Model JSON output truncated before retry limit", yesterday_iso, None, 0, 0, 0,
        ),
        (
            "DEMO-6", "Preview thumbnails too small to read document text", "medium", "pr_opened",
            "valid", "Increased preview card size with object-fit: contain", today_iso, "open", 3, 22, 6,
        ),
        (
            "DEMO-7", "Uploaded file names display C:\\fakepath\\undefined", "low", "pr_opened",
            "valid", "Replaced file.fileName with file.name in renderQueue", today_iso, "open", 1, 4, 3,
        ),
    ]

    for idx, (key, summary, sev, status, verdict, reason, day, pr_state, f_chg, add_l, rem_l) in enumerate(
        tickets, start=1
    ):
        rec_ts = f"{day}T10:{idx:02d}:00Z"
        fin_ts = f"{day}T10:{idx + 4:02d}:30Z"
        db.execute(
            """
            INSERT INTO tickets (
                jira_key, application, summary, severity, status, received_at, finished_at, verdict, reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [key, "demo-converter-app", summary, sev, status, rec_ts, fin_ts, verdict, reason],
        )

        run_id = f"demo-run-{idx:03d}"
        outcome = "failed" if status == "failed" else "pr_opened"
        run_url = f"https://github.com/demo-org/bug-fixer-bot/actions/runs/{9000 + idx}"
        db.execute(
            """
            INSERT INTO runs (run_id, ticket_key, started_at, ended_at, github_run_url, dry_run, outcome)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [run_id, key, rec_ts, fin_ts, run_url, 0, outcome],
        )

        step_names = ["poll_jira", "ocr", "analyze", "clone", "select_files", "plan"]
        if status != "failed":
            step_names.extend(["code_loop_1", "test_loop_1", "review_loop_1", "open_pr"])
        else:
            step_names.append("code_loop_1")

        for s_idx, s_name in enumerate(step_names):
            s_status = "fail" if (status == "failed" and s_name == "code_loop_1") else "ok"
            err = "Invalid JSON from coder model" if s_status == "fail" else ""
            db.execute(
                """
                INSERT INTO steps (run_id, name, started_at, duration_ms, status, error_summary)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [run_id, s_name, rec_ts, 350 + (s_idx * 420), s_status, err],
            )

        calls = [
            ("analyzer", "groq", "openai/gpt-oss-20b", 760, 130, 420, "ok", 0),
            ("helper", "groq", "openai/gpt-oss-20b", 980, 115, 380, "ok", 0),
            ("planner", "groq", "openai/gpt-oss-120b", 3800, 720, 1450, "ok", 0),
            ("coder", "groq", "qwen/qwen3.8-27b", 5200, 540, 2100, "error" if status == "failed" else "ok", 0),
        ]
        if status != "failed":
            calls.append(("reviewer", "openrouter", "google/gemma-4-31b-it:free", 1420, 260, 1180, "ok", 1))

        for role, prov, mod, in_t, out_t, lat, c_st, fb in calls:
            db.execute(
                """
                INSERT INTO llm_calls (
                    run_id, role, provider, model, input_tokens,
                    output_tokens, latency_ms, status, was_fallback, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [run_id, role, prov, mod, in_t, out_t, lat, c_st, fb, rec_ts],
            )
            if c_st == "ok":
                db.execute(
                    """
                    INSERT INTO limit_usage (provider, model, window_start, window_type, requests, tokens, hit_limit)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [prov, mod, rec_ts[:16] + ":00Z", "minute", 1, in_t + out_t, 1 if idx == 5 else 0],
                )

        if pr_state:
            merged_at = fin_ts if pr_state == "merged" else None
            db.record_fix(
                ticket_key=key,
                branch=f"fix/{key.lower()}-demo-patch",
                pr_url=f"https://github.com/demo-org/image-pdf-converter/pull/{idx}",
                pr_state=pr_state,
                files_changed=f_chg,
                lines_added=add_l,
                lines_removed=rem_l,
                tests_passed=True,
                loops=1 if idx % 2 else 2,
                review_outcome="approved",
            )
            if merged_at:
                db.execute("UPDATE fixes SET merged_at = ? WHERE ticket_key = ?", [merged_at, key])

    for msg in [
        "groq=pass: 11 models listed; openai/gpt-oss-20b responded in 110ms",
        "jira=pass: Demo Jira connection healthy",
        "github=pass: Repo demo-org/image-pdf-converter accessible",
        "database=pass: Demo SQLite",
        "tesseract=pass: tesseract installed",
    ]:
        db.execute(
            "INSERT INTO events (type, ticket_key, details, created_at) VALUES (?, ?, ?, ?)",
            ["healthcheck", None, msg, f"{today_iso}T09:00:00Z"],
        )
    db.execute(
        "INSERT INTO events (type, ticket_key, details, created_at) VALUES (?, ?, ?, ?)",
        [
            "jira_webhook",
            "DEMO-7",
            "Webhook for demo-converter-app (dispatched=True; HTTP 204)",
            f"{today_iso}T10:07:00Z",
        ],
    )
