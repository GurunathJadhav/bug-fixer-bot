# Project Knowledge

## Requirements
<!-- id: REQ-1 | priority: must | status: baselined -->
- **REQ-1 (Stage 1):** Repo skeleton, YAML configs (`apps.yaml`, `providers.yaml`, `roles.yaml`), `schema.sql` + Turso HTTP/SQLite logging with offline buffer, healthcheck, Jira polling (by `accountId`), intake with local Tesseract OCR + secret redaction + prompt-injection delimiters/screening, Pydantic-validated Analyzer, dry-run Jira comment.
<!-- id: REQ-2 | priority: must | status: baselined -->
- **REQ-2 (Stage 2):** Git clone (`develop`), Helper file selection (no secrets/env), Planner (protected-path & lockfile guard), Coder (unified diff), install & test runner, Reviewer (max 2 loops), dry-run diff comment on Jira.
<!-- id: REQ-3 | priority: must | status: baselined -->
- **REQ-3 (Stage 3):** Branch `fix/<JIRA-KEY>-<short-slug>` from `develop`, commit, push, PR targeting `develop` with required metadata body, Jira link-back + `bot-done`/`bot-failed` labels, scheduled PR sync job.
<!-- id: REQ-4 | priority: must | status: baselined -->
- **REQ-4 (Stage 4):** Secure `/dashboard` (Flask + Jinja2 + Chart.js on Vercel, `TURSO_READ_TOKEN`, argon2 login, HttpOnly cookies, CSRF, rate limiting, security headers, global filters, CSV export, clickable drill-downs, all 9 pages).
<!-- id: REQ-5 | priority: must | status: baselined -->
- **REQ-5 (Stage 5):** Cloudflare Workers AI & `llama-cpp-python` fallbacks, rate-limiter tuning, run reports, seed script, comprehensive README.
<!-- id: REQ-6 | priority: must | status: baselined -->
- **REQ-6 (Dynamic Settings):** Encrypted `bot_settings` table + `/settings` UI for Jira, GitHub, LLM tokens, git author, and runtime thresholds.
<!-- id: REQ-7 | priority: must | status: baselined -->
- **REQ-7 (Multi-Project):** Per-project `/projects` UI with repo URL, base branch, GitHub/Jira tokens, `+ Add LLM Key / Role` rows, and per-project dashboard metrics.
<!-- id: REQ-8 | priority: should | status: baselined -->
- **REQ-8 (Webhooks):** Per-project outgoing HMAC webhook notifications and incoming `/hooks/jira/<project>` endpoint.
<!-- id: REQ-9 | priority: must | status: baselined -->
- **REQ-9 (Performance):** Turso HTTP keep-alive connection pool and `/v2/pipeline` batch queries for fast Vercel rendering.

## Decisions
- **D-1 (Confirmed)**: Dashboard uses **Flask** + Jinja2 + Chart.js on Vercel (`api/index.py`).
- **D-2 (Confirmed)**: Turso uses **HTTP Pipeline API (`/v2/pipeline`) via `httpx`** with local `sqlite3` fallback in dev.
- **D-3 (Confirmed)**: Single monorepo (`bot/`, `prompts/`, `tests/`, `dashboard/`).
- **D-4 (Confirmed)**: Target **Python 3.12** for CI/Vercel; run local tests on **Python 3.13.9** with 3.12-compatible syntax.

## Environment
- **Local Python**: Python 3.13.9 at `C:\Users\User\AppData\Local\Programs\Python\Python313\python.exe` (not on default PATH; `pip 26.3` available). Target runtime for GitHub Actions & Vercel is Python 3.12 (compatible).
- **Node.js**: v22.12.0
- **Tesseract**: Not found on local PATH (will be installed via `apt-get install -y tesseract-ocr` in GitHub Actions; locally mocked in unit tests).
- **Git**: Initialized on `main` with no commits yet.

## Questions & Answers
- **Q1–Q4**: Confirmed by user ("confirmed") on 2026-12-12. Recorded in § Decisions.

## Lessons

## Blockers

## Risks
*(none active)*

## Waivers
*(none active)*

## Spikes
*(none active)*
