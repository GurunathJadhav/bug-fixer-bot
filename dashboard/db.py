"""Read-only Turso HTTP / SQLite query client for the Vercel dashboard (writes nothing to disk)."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

import httpx

_SHARED_HTTP = httpx.Client(
    timeout=15.0,
    limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
)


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


class ReadOnlyDB:
    """Executes parameterised read-only SELECT queries against Turso (TURSO_READ_TOKEN) or local SQLite."""

    def __init__(
        self,
        turso_url: str | None = None,
        turso_read_token: str | None = None,
        sqlite_path: str | None = None,
    ) -> None:
        raw_url = (turso_url if turso_url is not None else os.getenv("TURSO_DB_URL", "")).strip()
        if raw_url.startswith("libsql://"):
            raw_url = "https://" + raw_url[len("libsql://") :]
        self.turso_url = raw_url.rstrip("/")
        self.turso_read_token = (
            turso_read_token if turso_read_token is not None else os.getenv("TURSO_READ_TOKEN", "")
        ).strip()
        self.sqlite_path = sqlite_path or os.getenv("LOCAL_SQLITE_PATH", "local_bot.db")
        self.use_turso = bool(self.turso_url and self.turso_read_token)

    def query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        res = self.query_batch([(sql, params or [])])
        return res[0] if res else []

    def query_batch(self, statements: list[tuple[str, list[Any]]]) -> list[list[dict[str, Any]]]:
        if not statements:
            return []
        if self.use_turso:
            requests_payload = [
                {"type": "execute", "stmt": {"sql": sql, "args": [_to_turso_arg(a) for a in args]}}
                for sql, args in statements
            ]
            requests_payload.append({"type": "close"})
            resp = _SHARED_HTTP.post(
                f"{self.turso_url}/v2/pipeline",
                headers={
                    "Authorization": f"Bearer {self.turso_read_token}",
                    "Content-Type": "application/json",
                },
                json={"requests": requests_payload},
            )
            resp.raise_for_status()
            data = resp.json()
            results: list[list[dict[str, Any]]] = []
            for item in data.get("results", []):
                if item.get("type") == "error":
                    raise RuntimeError(f"Turso query error: {item.get('error')}")
                res = item.get("response", {}).get("result")
                if not res:
                    continue
                cols = [c["name"] for c in res.get("cols", [])]
                results.append(
                    [{cols[i]: _from_turso_cell(cell) for i, cell in enumerate(row)} for row in res.get("rows", [])]
                )
            return results

        p = Path(self.sqlite_path)
        if not p.exists():
            return [[] for _ in statements]
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        results = []
        try:
            cur = conn.cursor()
            for sql, args in statements:
                cur.execute(sql, args)
                results.append([dict(r) for r in cur.fetchall()] if cur.description else [])
            return results
        finally:
            conn.close()


class SettingsStore:
    """Reads and writes encrypted bot_settings (uses TURSO_WRITE_TOKEN in prod, SQLite in dev)."""

    def __init__(
        self,
        turso_url: str | None = None,
        turso_write_token: str | None = None,
        sqlite_path: str | None = None,
    ) -> None:
        raw_url = (turso_url if turso_url is not None else os.getenv("TURSO_DB_URL", "")).strip()
        if raw_url.startswith("libsql://"):
            raw_url = "https://" + raw_url[len("libsql://") :]
        self.turso_url = raw_url.rstrip("/")
        self.turso_write_token = (
            turso_write_token if turso_write_token is not None else os.getenv("TURSO_WRITE_TOKEN", "")
        ).strip()
        self.sqlite_path = sqlite_path or os.getenv("LOCAL_SQLITE_PATH", "local_bot.db")
        self.use_turso = bool(self.turso_url)

    def can_write(self) -> bool:
        if self.use_turso:
            return bool(self.turso_write_token)
        return True

    def execute(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        args = params or []
        if self.use_turso:
            if not self.turso_write_token:
                raise RuntimeError("TURSO_WRITE_TOKEN is required to save settings in production")
            resp = _SHARED_HTTP.post(
                f"{self.turso_url}/v2/pipeline",
                headers={
                    "Authorization": f"Bearer {self.turso_write_token}",
                    "Content-Type": "application/json",
                },
                json={
                    "requests": [
                        {"type": "execute", "stmt": {"sql": sql, "args": [_to_turso_arg(a) for a in args]}},
                        {"type": "close"},
                    ]
                },
            )
            resp.raise_for_status()
            data = resp.json()
            item = data.get("results", [{}])[0]
            if item.get("type") == "error":
                raise RuntimeError(f"Turso settings error: {item.get('error')}")
            res = item.get("response", {}).get("result", {})
            cols = [c["name"] for c in res.get("cols", [])]
            return [
                {cols[i]: _from_turso_cell(cell) for i, cell in enumerate(row)}
                for row in res.get("rows", [])
            ]

        conn = sqlite3.connect(self.sqlite_path)
        conn.row_factory = sqlite3.Row
        try:
            cur = conn.cursor()
            cur.execute(sql, args)
            rows = [dict(r) for r in cur.fetchall()] if cur.description else []
            conn.commit()
            return rows
        finally:
            conn.close()
