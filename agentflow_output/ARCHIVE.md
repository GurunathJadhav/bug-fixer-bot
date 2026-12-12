# Completed Tickets

| ID | Title | Closed | Actual | Review |
|---|---|---|---|---|

## Detailed Records

## T-stage1: Stage 1 — Skeleton, Configs, DB Logging, Healthcheck, Jira Intake & Analyzer (Dry-Run)
- **status**: done
- **mvp**: Stage 1
- **est_minutes**: 45
- **actual_minutes**: 15
- **approx_tokens**: 18000
- **verified**: ruff 0 errors, pytest 8/8 passed, CLI --healthcheck smoke-checked, approved by user.

## T-stage2: Stage 2 — Clone, File Selection, Planner, Coder, Test Run & Reviewer (Dry-Run)
- **status**: done
- **mvp**: Stage 2
- **est_minutes**: 50
- **actual_minutes**: 18
- **approx_tokens**: 22000
- **verified**: ruff 0 errors, pytest 14/14 passed, approved by user.

## T-stage3: Stage 3 — Branch from Develop, Push, PR Creation, Jira Link-Back & PR Sync Job
- **status**: done
- **mvp**: Stage 3
- **est_minutes**: 40
- **actual_minutes**: 12
- **approx_tokens**: 16000
- **verified**: ruff 0 errors, pytest 18/18 passed, approved by user.

## T-stage4: Stage 4 — Secure Web Dashboard (/dashboard on Vercel)
- **status**: done
- **mvp**: Stage 4
- **est_minutes**: 60
- **actual_minutes**: 20
- **approx_tokens**: 24000
- **verified**: ruff 0 errors, pytest 20/20 passed, all 9 pages + auth + CSRF + rate limit + CSV verified, approved by user.

## T-stage5: Stage 5 — Fallbacks, Rate-Limiter Tuning, Run Reports, Seed Script & README
- **status**: done
- **mvp**: Stage 5
- **est_minutes**: 40
- **actual_minutes**: 14
- **approx_tokens**: 18000
- **verified**: ruff 0 errors across bot/dashboard/scripts/tests, pytest 24/24 passed, seed_demo.py CLI verified.

## T-stage6-settings: Dynamic Token & Settings Management in Dashboard + Encrypted DB Storage
- **status**: done
- **mvp**: Change Request (Post-Stage 5)
- **est_minutes**: 30
- **actual_minutes**: 12
- **approx_tokens**: 15000
- **verified**: ruff 0 errors, pytest 26/26 passed (`tests/test_settings.py` + Stages 1–5).

## T-stage7-projects: Project-Based Configuration & Per-Project Dashboard
- **status**: done
- **mvp**: Change Request (Post-Stage 5)
- **est_minutes**: 40
- **actual_minutes**: 14
- **approx_tokens**: 17000
- **verified**: ruff 0 errors, pytest 27/27 passed (`tests/test_projects.py` + all stages).

## T-stage8-hooks: Per-Project Webhook URL & Secret Configuration + Incoming/Outgoing Hooks
- **status**: done
- **mvp**: Change Request (Post-Stage 5)
- **est_minutes**: 20
- **actual_minutes**: 10
- **approx_tokens**: 12000
- **verified**: ruff 0 errors, pytest 29/29 passed (`tests/test_hooks.py` + all stages).

## T-stage9-perf-ui: Separate /projects & /settings, Dynamic + LLM Rows, and Turso Batch Performance
- **status**: done
- **mvp**: Enhancement (Post-Stage 5)
- **est_minutes**: 30
- **actual_minutes**: 14
- **approx_tokens**: 18000
- **verified**: ruff 0 errors, pytest 29/29 passed, Turso batch pipeline + keep-alive pool enabled, report.html refreshed.
