"""Generate realistic demo data across all 7 metadata tables for dashboard preview."""

from __future__ import annotations

import os
import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot.db import Database  # noqa: E402


def seed_database(db: Database, count: int = 12, seed: int = 42) -> int:
    rng = random.Random(seed)
    db.init_schema()

    apps = ["sample-api", "billing-service", "auth-gateway"]
    severities = ["critical", "high", "medium", "low"]
    statuses = [
        ("pr_opened", "valid", "Fixed root cause and added unit test"),
        ("pr_opened", "valid", "Guarded null input on endpoint"),
        ("dry_run_fixed", "valid", "Proposed diff posted in dry-run"),
        ("invalid", "invalid", "Missing reproduction steps and stacktrace"),
        ("fix_failed", "fix_failed", "Tests failed after 2 coder-reviewer loops"),
    ]
    models = [
        ("groq", "openai/gpt-oss-20b", "analyzer"),
        ("groq", "openai/gpt-oss-120b", "planner"),
        ("groq", "qwen/qwen3.8-27b", "coder"),
        ("groq", "openai/gpt-oss-120b", "reviewer"),
        ("cloudflare_workers_ai", "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "coder"),
    ]

    now = datetime.now(UTC)
    inserted = 0
    for i in range(1, count + 1):
        key = f"DEMO-{100 + i}"
        app = apps[i % len(apps)]
        sev = severities[i % len(severities)]
        status, verdict, reason = statuses[i % len(statuses)]
        received = now - timedelta(days=rng.randint(0, 6), hours=rng.randint(1, 12))
        finished = received + timedelta(minutes=rng.randint(2, 14))
        rec_iso = received.strftime("%Y-%m-%dT%H:%M:%SZ")
        fin_iso = finished.strftime("%Y-%m-%dT%H:%M:%SZ")
        run_id = f"demo-run-{i:03d}"

        db.execute(
            "INSERT OR IGNORE INTO tickets "
            "(jira_key, application, summary, severity, status, received_at, finished_at, verdict, reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [key, app, f"Demo issue #{i} in {app}", sev, status, rec_iso, fin_iso, verdict, reason],
        )
        db.execute(
            "INSERT OR IGNORE INTO runs "
            "(run_id, ticket_key, started_at, ended_at, github_run_url, dry_run, outcome) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                run_id,
                key,
                rec_iso,
                fin_iso,
                f"https://github.com/owner/bug-fixer-bot/actions/runs/{1000 + i}",
                1 if status == "dry_run_fixed" else 0,
                status,
            ],
        )

        for step_name in ["poll_jira", "analyze", "plan", "code_loop_1", "test_loop_1", "review_loop_1"]:
            st_status = "fail" if (status == "fix_failed" and step_name == "test_loop_1") else "ok"
            err = "AssertionError in test_orders" if st_status == "fail" else None
            db.execute(
                "INSERT INTO steps (run_id, name, started_at, duration_ms, status, error_summary) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [run_id, step_name, rec_iso, rng.randint(120, 2400), st_status, err],
            )

        for prov, mod, role in models[:4]:
            was_fb = 1 if prov != "groq" else 0
            in_tok = rng.randint(450, 1900)
            out_tok = rng.randint(120, 650)
            db.execute(
                "INSERT INTO llm_calls "
                "(run_id, role, provider, model, input_tokens, output_tokens, "
                "latency_ms, status, was_fallback, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [run_id, role, prov, mod, in_tok, out_tok, rng.randint(220, 1400), "ok", was_fb, rec_iso],
            )
            db.execute(
                "INSERT INTO limit_usage (provider, model, window_start, window_type, requests, tokens, hit_limit) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [prov, mod, rec_iso, "minute", 1, in_tok + out_tok, 1 if i % 5 == 0 else 0],
            )

        if status == "pr_opened":
            pr_state = "merged" if i % 2 == 0 else "open"
            merged_at = fin_iso if pr_state == "merged" else None
            db.execute(
                "INSERT INTO fixes "
                "(ticket_key, branch, pr_url, pr_state, files_changed, lines_added, lines_removed, "
                "tests_passed, loops, merged_at, review_outcome) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    key,
                    f"fix/{key}-demo-fix",
                    f"https://github.com/owner/{app}/pull/{20 + i}",
                    pr_state,
                    rng.randint(1, 3),
                    rng.randint(4, 45),
                    rng.randint(1, 15),
                    1,
                    rng.randint(1, 2),
                    merged_at,
                    "approved" if pr_state == "merged" else "pending",
                ],
            )

        db.execute(
            "INSERT INTO events (type, ticket_key, details, created_at) VALUES (?, ?, ?, ?)",
            ["healthcheck", None, "groq=pass; database=pass; tesseract=pass", rec_iso],
        )
        inserted += 1

    return inserted


def main() -> int:
    sqlite_path = os.getenv("LOCAL_SQLITE_PATH", "local_bot.db")
    db = Database(sqlite_path=sqlite_path, schema_path=ROOT / "schema.sql")
    n = seed_database(db)
    print(f"Seeded {n} demo tickets into {sqlite_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
