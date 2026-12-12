"""Shared pytest fixtures for Stage 1+ tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def tmp_db(tmp_path: Path):
    from bot.db import Database

    db_file = tmp_path / "test.db"
    buf_file = tmp_path / "buffer.json"
    db = Database(
        turso_url="",
        turso_token="",
        sqlite_path=str(db_file),
        buffer_path=str(buf_file),
        schema_path=ROOT / "schema.sql",
    )
    db.init_schema()
    return db
