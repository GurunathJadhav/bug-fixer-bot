"""Turso (libSQL HTTP) and local SQLite metadata logger with offline JSON buffer."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from bot.crypto import decrypt_value, encrypt_value
from bot.redaction import redact_secrets

logger = logging.getLogger(__name__)


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_turso_arg(value: Any) -> dict[str, Any]:
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    return {"type": "text", "value": str(value)}


def _from_turso_cell(cell: dict[str, Any]) -> Any:
    ctype = cell.get("type")
    if ctype == "null":
        return None
    if ctype == "integer":
        return int(cell["value"])
    if ctype == "float":
        return float(cell["value"])
    return cell.get("value")


class Database:
    """Metadata-only DB client supporting Turso HTTP /v2/pipeline and local SQLite."""

    def __init__(
        self,
        turso_url: str | None = None,
        turso_token: str | None = None,
        sqlite_path: str | None = None,
        buffer_path: str | None = None,
        schema_path: str | Path = "schema.sql",
    ) -> None:
        raw_url = (turso_url if turso_url is not None else os.getenv("TURSO_DB_URL", "")).strip()
        if raw_url.startswith("libsql://"):
            raw_url = "https://" + raw_url[len("libsql://") :]
        self.turso_url = raw_url.rstrip("/")
        self.turso_token = (
            turso_token if turso_token is not None else os.getenv("TURSO_WRITE_TOKEN", "")
        ).strip()
        self.sqlite_path = sqlite_path or os.getenv("LOCAL_SQLITE_PATH", "local_bot.db")
        self.buffer_path = Path(buffer_path or os.getenv("DB_BUFFER_PATH", "db_buffer.json"))
        self.schema_path = Path(schema_path)
        self.use_turso = bool(self.turso_url and self.turso_token)

    def _execute_turso(self, statements: list[tuple[str, list[Any]]]) -> list[list[dict[str, Any]]]:
        requests_payload = [
            {
                "type": "execute",
                "stmt": {
                    "sql": sql,
                    "args": [_to_turso_arg(a) for a in args],
                },
            }
            for sql, args in statements
        ]
        requests_payload.append({"type": "close"})
        resp = httpx.post(
            f"{self.turso_url}/v2/pipeline",
            headers={
                "Authorization": f"Bearer {self.turso_token}",
                "Content-Type": "application/json",
            },
            json={"requests": requests_payload},
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()
        results: list[list[dict[str, Any]]] = []
        for item in data.get("results", []):
            if item.get("type") == "error":
                raise RuntimeError(f"Turso error: {item.get('error')}")
            res = item.get("response", {}).get("result")
            if not res:
                continue
            cols = [c["name"] for c in res.get("cols", [])]
            rows = [
                {cols[i]: _from_turso_cell(cell) for i, cell in enumerate(row)}
                for row in res.get("rows", [])
            ]
            results.append(rows)
        return results

    def _execute_sqlite(self, statements: list[tuple[str, list[Any]]]) -> list[list[dict[str, Any]]]:
        conn = sqlite3.connect(self.sqlite_path)
        conn.row_factory = sqlite3.Row
        results: list[list[dict[str, Any]]] = []
        try:
            cur = conn.cursor()
            for sql, args in statements:
                cur.execute(sql, args)
                if cur.description:
                    results.append([dict(r) for r in cur.fetchall()])
                else:
                    results.append([])
            conn.commit()
        finally:
            conn.close()
        return results

    def execute(self, sql: str, args: list[Any] | None = None) -> list[dict[str, Any]]:
        res = self.execute_batch([(sql, args or [])])
        return res[0] if res else []

    def execute_batch(
        self, statements: list[tuple[str, list[Any]]]
    ) -> list[list[dict[str, Any]]]:
        if self.use_turso:
            return self._execute_turso(statements)
        return self._execute_sqlite(statements)

    def init_schema(self) -> None:
        if not self.schema_path.exists():
            return
        sql_text = self.schema_path.read_text(encoding="utf-8")
        stmts = [(s.strip(), []) for s in sql_text.split(";") if s.strip()]
        if stmts:
            self.execute_batch(stmts)

    def _buffer_statement(self, sql: str, args: list[Any]) -> None:
        try:
            existing: list[dict[str, Any]] = []
            if self.buffer_path.exists():
                existing = json.loads(self.buffer_path.read_text(encoding="utf-8"))
            existing.append({"sql": sql, "args": args, "buffered_at": utc_now_iso()})
            self.buffer_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Failed to buffer DB statement: %s", exc)

    def flush_buffer(self) -> int:
        if not self.buffer_path.exists():
            return 0
        try:
            items = json.loads(self.buffer_path.read_text(encoding="utf-8"))
            if not items:
                return 0
            stmts = [(it["sql"], it.get("args", [])) for it in items]
            self.execute_batch(stmts)
            self.buffer_path.unlink(missing_ok=True)
            return len(stmts)
        except Exception as exc:
            logger.warning("Failed to flush DB buffer: %s", exc)
            return 0

    def safe_write(self, sql: str, args: list[Any] | None = None) -> bool:
        """Execute a write safely; redact strings and buffer on failure. Never raises."""
        clean_args: list[Any] = []
        for a in args or []:
            if isinstance(a, str):
                redacted, _ = redact_secrets(a)
                clean_args.append(redacted)
            else:
                clean_args.append(a)
        try:
            self.execute(sql, clean_args)
            return True
        except Exception as exc:
            logger.warning("DB write failed, buffering locally: %s", exc)
            self._buffer_statement(sql, clean_args)
            return False

    # --- Domain helpers (metadata only) ---

    def upsert_ticket(
        self,
        jira_key: str,
        application: str,
        summary: str,
        status: str,
        severity: str | None = None,
        verdict: str | None = None,
        reason: str | None = None,
        finished_at: str | None = None,
    ) -> None:
        short_summary = summary[:160]
        short_reason = reason[:300] if reason else None
        self.safe_write(
            """
            INSERT INTO tickets (
                jira_key, application, summary, severity, status,
                received_at, finished_at, verdict, reason
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(jira_key) DO UPDATE SET
                application=excluded.application,
                summary=excluded.summary,
                severity=COALESCE(excluded.severity, tickets.severity),
                status=excluded.status,
                finished_at=COALESCE(excluded.finished_at, tickets.finished_at),
                verdict=COALESCE(excluded.verdict, tickets.verdict),
                reason=COALESCE(excluded.reason, tickets.reason)
            """,
            [
                jira_key,
                application,
                short_summary,
                severity,
                status,
                utc_now_iso(),
                finished_at,
                verdict,
                short_reason,
            ],
        )

    def start_run(self, run_id: str, ticket_key: str | None, dry_run: bool, github_run_url: str = "") -> None:
        self.safe_write(
            """
            INSERT OR IGNORE INTO runs (run_id, ticket_key, started_at, github_run_url, dry_run, outcome)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [run_id, ticket_key, utc_now_iso(), github_run_url, 1 if dry_run else 0, "running"],
        )

    def finish_run(self, run_id: str, outcome: str, ticket_key: str | None = None) -> None:
        self.safe_write(
            """
            UPDATE runs SET ended_at = ?, outcome = ?, ticket_key = COALESCE(?, ticket_key)
            WHERE run_id = ?
            """,
            [utc_now_iso(), outcome, ticket_key, run_id],
        )

    def log_step(
        self,
        run_id: str,
        name: str,
        duration_ms: int,
        status: str,
        error_summary: str | None = None,
    ) -> None:
        short_err = error_summary[:300] if error_summary else None
        self.safe_write(
            """
            INSERT INTO steps (run_id, name, started_at, duration_ms, status, error_summary)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [run_id, name, utc_now_iso(), duration_ms, status, short_err],
        )

    def log_llm_call(
        self,
        run_id: str,
        role: str,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        status: str,
        was_fallback: bool,
    ) -> None:
        self.safe_write(
            """
            INSERT INTO llm_calls (
                run_id, role, provider, model, input_tokens, output_tokens,
                latency_ms, status, was_fallback, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                run_id,
                role,
                provider,
                model,
                input_tokens,
                output_tokens,
                latency_ms,
                status,
                1 if was_fallback else 0,
                utc_now_iso(),
            ],
        )

    def log_limit_usage(
        self,
        provider: str,
        model: str,
        window_start: str,
        window_type: str,
        requests: int,
        tokens: int,
        hit_limit: bool,
    ) -> None:
        self.safe_write(
            """
            INSERT INTO limit_usage (provider, model, window_start, window_type, requests, tokens, hit_limit)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [provider, model, window_start, window_type, requests, tokens, 1 if hit_limit else 0],
        )

    def log_event(self, event_type: str, ticket_key: str | None, details: str) -> None:
        self.safe_write(
            """
            INSERT INTO events (type, ticket_key, details, created_at)
            VALUES (?, ?, ?, ?)
            """,
            [event_type, ticket_key, details[:300], utc_now_iso()],
        )

    def record_fix(
        self,
        ticket_key: str,
        branch: str,
        pr_url: str | None,
        pr_state: str,
        files_changed: int,
        lines_added: int,
        lines_removed: int,
        tests_passed: bool,
        loops: int,
        review_outcome: str,
    ) -> None:
        self.safe_write(
            """
            INSERT INTO fixes (
                ticket_key, branch, pr_url, pr_state, files_changed,
                lines_added, lines_removed, tests_passed, loops, review_outcome
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ticket_key,
                branch,
                pr_url,
                pr_state,
                files_changed,
                lines_added,
                lines_removed,
                1 if tests_passed else 0,
                loops,
                review_outcome,
            ],
        )

    def update_fix_from_pr(
        self,
        fix_id: int,
        pr_state: str,
        lines_added: int,
        lines_removed: int,
        merged_at: str | None,
        review_outcome: str,
    ) -> None:
        self.safe_write(
            """
            UPDATE fixes
            SET pr_state = ?, lines_added = ?, lines_removed = ?,
                merged_at = COALESCE(?, merged_at), review_outcome = ?
            WHERE id = ?
            """,
            [pr_state, lines_added, lines_removed, merged_at, review_outcome, fix_id],
        )

    def set_dynamic_setting(
        self, key: str, plaintext_value: str, is_secret: bool = True, encryption_secret: str | None = None
    ) -> None:
        enc = encrypt_value(plaintext_value, encryption_secret) if is_secret else plaintext_value
        self.execute(
            """
            INSERT INTO bot_settings (key, value_enc, is_secret, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_enc=excluded.value_enc,
                is_secret=excluded.is_secret,
                updated_at=excluded.updated_at
            """,
            [key, enc, 1 if is_secret else 0, utc_now_iso()],
        )

    def delete_dynamic_setting(self, key: str) -> None:
        self.execute("DELETE FROM bot_settings WHERE key = ?", [key])

    def get_dynamic_settings(self, encryption_secret: str | None = None) -> dict[str, str]:
        try:
            rows = self.execute("SELECT key, value_enc, is_secret FROM bot_settings")
        except Exception:
            return {}
        out: dict[str, str] = {}
        for row in rows:
            k = str(row["key"])
            raw_val = str(row["value_enc"])
            if row.get("is_secret"):
                try:
                    out[k] = decrypt_value(raw_val, encryption_secret)
                except Exception as exc:
                    logger.warning("Failed to decrypt setting %s: %s", k, exc)
            else:
                out[k] = raw_val
        return out

    def list_projects(self, encryption_secret: str | None = None) -> list[dict[str, Any]]:
        """Return configured projects from DB with decrypted tokens and parsed JSON fields."""
        try:
            rows = self.execute("SELECT * FROM projects ORDER BY name ASC")
        except Exception:
            return []

        projects: list[dict[str, Any]] = []
        for row in rows:
            proj = dict(row)
            for json_col, default in (
                ("protected_paths", []),
                ("allowed_paths", []),
                ("llm_roles_json", {}),
            ):
                try:
                    proj[json_col] = json.loads(str(row.get(json_col) or ""))
                except Exception:
                    proj[json_col] = default

            proj["gh_token"] = ""
            if row.get("gh_token_enc"):
                try:
                    proj["gh_token"] = decrypt_value(str(row["gh_token_enc"]), encryption_secret)
                except Exception as exc:
                    logger.warning("Failed to decrypt gh_token for project %s: %s", row.get("name"), exc)

            proj["jira_token"] = ""
            if row.get("jira_token_enc"):
                try:
                    proj["jira_token"] = decrypt_value(str(row["jira_token_enc"]), encryption_secret)
                except Exception as exc:
                    logger.warning("Failed to decrypt jira_token for project %s: %s", row.get("name"), exc)

            proj["llm_api_keys"] = {}
            if row.get("llm_api_keys_enc") and str(row["llm_api_keys_enc"]) != "{}":
                try:
                    proj["llm_api_keys"] = json.loads(
                        decrypt_value(str(row["llm_api_keys_enc"]), encryption_secret)
                    )
                except Exception as exc:
                    logger.warning("Failed to decrypt llm_api_keys for project %s: %s", row.get("name"), exc)

            proj["webhook_secret"] = ""
            if row.get("webhook_secret_enc"):
                try:
                    proj["webhook_secret"] = decrypt_value(str(row["webhook_secret_enc"]), encryption_secret)
                except Exception as exc:
                    logger.warning("Failed to decrypt webhook_secret for project %s: %s", row.get("name"), exc)

            projects.append(proj)
        return projects
