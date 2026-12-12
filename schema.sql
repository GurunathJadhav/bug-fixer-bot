-- Bug-Fixer-Bot Metadata Schema (Turso libSQL / SQLite)
-- Metadata ONLY: never store ticket bodies, screenshots, prompts, full diffs, or secrets.

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jira_key TEXT NOT NULL UNIQUE,
    application TEXT NOT NULL,
    summary TEXT NOT NULL,
    severity TEXT,
    status TEXT NOT NULL,
    received_at TEXT NOT NULL,
    finished_at TEXT,
    verdict TEXT,
    reason TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL UNIQUE,
    ticket_key TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    github_run_url TEXT,
    dry_run INTEGER NOT NULL DEFAULT 1,
    outcome TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error_summary TEXT
);

CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    role TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    was_fallback INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fixes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_key TEXT NOT NULL,
    branch TEXT NOT NULL,
    pr_url TEXT,
    pr_state TEXT,
    files_changed INTEGER NOT NULL DEFAULT 0,
    lines_added INTEGER NOT NULL DEFAULT 0,
    lines_removed INTEGER NOT NULL DEFAULT 0,
    tests_passed INTEGER NOT NULL DEFAULT 0,
    loops INTEGER NOT NULL DEFAULT 0,
    merged_at TEXT,
    review_outcome TEXT
);

CREATE TABLE IF NOT EXISTS limit_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_type TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    tokens INTEGER NOT NULL DEFAULT 0,
    hit_limit INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    ticket_key TEXT,
    details TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bot_settings (
    key TEXT PRIMARY KEY,
    value_enc TEXT NOT NULL,
    is_secret INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    repo TEXT NOT NULL,
    base_branch TEXT NOT NULL DEFAULT 'develop',
    install_command TEXT NOT NULL DEFAULT 'pip install -r requirements.txt',
    test_command TEXT NOT NULL DEFAULT 'pytest -q',
    protected_paths TEXT NOT NULL DEFAULT '[]',
    allowed_paths TEXT NOT NULL DEFAULT '[]',
    gh_token_enc TEXT,
    jira_base_url TEXT,
    jira_email TEXT,
    jira_token_enc TEXT,
    bot_account_id TEXT,
    llm_roles_json TEXT NOT NULL DEFAULT '{}',
    llm_api_keys_enc TEXT NOT NULL DEFAULT '{}',
    webhook_url TEXT,
    webhook_secret_enc TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Indexes on ticket_key, run_id, created_at, and model
CREATE INDEX IF NOT EXISTS idx_tickets_jira_key ON tickets(jira_key);
CREATE INDEX IF NOT EXISTS idx_runs_run_id ON runs(run_id);
CREATE INDEX IF NOT EXISTS idx_runs_ticket_key ON runs(ticket_key);
CREATE INDEX IF NOT EXISTS idx_steps_run_id ON steps(run_id);
CREATE INDEX IF NOT EXISTS idx_llm_calls_run_id ON llm_calls(run_id);
CREATE INDEX IF NOT EXISTS idx_llm_calls_created_at ON llm_calls(created_at);
CREATE INDEX IF NOT EXISTS idx_llm_calls_model ON llm_calls(model);
CREATE INDEX IF NOT EXISTS idx_fixes_ticket_key ON fixes(ticket_key);
CREATE INDEX IF NOT EXISTS idx_limit_usage_model ON limit_usage(model);
CREATE INDEX IF NOT EXISTS idx_events_ticket_key ON events(ticket_key);
CREATE INDEX IF NOT EXISTS idx_events_created_at ON events(created_at);
