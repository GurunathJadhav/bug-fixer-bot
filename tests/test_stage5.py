"""Stage 5 unit tests: local_llama_cpp fallback, rate-limiter reset, run report, seed script."""

from __future__ import annotations

import json
import sys
import types
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bot.config import load_config
from bot.db import Database
from bot.llm import LLMClient
from bot.main import write_run_report
from bot.rate_limiter import RateLimiter
from dashboard.db import ReadOnlyDB
from dashboard.queries import GlobalFilters, get_limits_data, get_llm_usage_data, get_overview_data
from scripts.seed_demo import seed_database

ROOT = Path(__file__).resolve().parent.parent


def test_local_llama_cpp_fallback(monkeypatch: pytest.MonkeyPatch, tmp_db: Database):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.setenv("LOCAL_GGUF_PATH", "/tmp/fake.gguf")

    fake_llama_mod = types.ModuleType("llama_cpp")

    class FakeLlama:
        def __init__(self, model_path: str, n_ctx: int = 4096, verbose: bool = False) -> None:
            self.model_path = model_path

        def create_chat_completion(self, messages, max_tokens=256, temperature=0.1):
            return {
                "choices": [{"message": {"content": json.dumps({"ok": True})}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 6},
            }

    fake_llama_mod.Llama = FakeLlama  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "llama_cpp", fake_llama_mod)

    cfg = load_config(ROOT)
    llm = LLMClient(config=cfg, db=tmp_db)
    res = llm.complete("analyzer", [{"role": "user", "content": "hi"}], run_id="r_local")
    assert res.provider == "local_llama_cpp"
    assert res.model == "local-gguf"
    assert res.input_tokens == 12
    assert res.output_tokens == 6


def test_rate_limiter_seconds_until_reset():
    rl = RateLimiter(utc_fn=lambda: datetime(2026, 12, 12, 12, 0, 57, tzinfo=UTC))
    wait_s = rl.seconds_until_minute_reset()
    assert 2.5 <= wait_s <= 3.5


def test_write_run_report(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    summary_file = tmp_path / "step_summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_file))
    md = write_run_report("run-99", "pr_opened", "BUG-99", False, 5, 2400, 12.3)
    assert "run-99" in md
    assert "BUG-99" in md
    assert "pr_opened" in summary_file.read_text(encoding="utf-8")


def test_seed_demo_and_dashboard_queries(tmp_path: Path):
    db_file = tmp_path / "seeded.db"
    db = Database(sqlite_path=str(db_file), schema_path=ROOT / "schema.sql")
    n = seed_database(db, count=10)
    assert n == 10

    ro = ReadOnlyDB(turso_url="", turso_read_token="", sqlite_path=str(db_file))
    ov = get_overview_data(ro, GlobalFilters())
    assert ov["kpis"]["received"] == 10
    assert ov["kpis"]["prs_opened"] > 0

    llm_data = get_llm_usage_data(ro, GlobalFilters())
    assert llm_data["metrics"]["total_calls"] > 0

    lim_data = get_limits_data(ro, GlobalFilters(), ROOT / "providers.yaml")
    assert len(lim_data["gauges"]) > 0


def test_empty_content_triggers_fallback_and_prose_json_extraction(
    monkeypatch: pytest.MonkeyPatch, tmp_db: Database
):
    import httpx
    from pydantic import BaseModel

    class DummyOut(BaseModel):
        approved: bool
        summary: str

    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body["model"])
        if body["model"] == "nvidia/nemotron-3-ultra-550b-a55b:free":
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": None, "reasoning": "thinking..."}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 900},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": 'Here is the review:\n{"approved": true, "summary": "Looks good"}'
                        }
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30},
            },
        )

    transport = httpx.MockTransport(handler)
    cfg = load_config(ROOT)
    # Put openrouter nemotron first, groq second
    cfg.roles["reviewer"] = [
        cfg.roles["reviewer"][1],
        cfg.roles["reviewer"][0],
    ]
    llm = LLMClient(config=cfg, db=tmp_db, http_client=httpx.Client(transport=transport))
    parsed, res = llm.complete_json("reviewer", "sys", "usr", DummyOut, run_id="r_null")
    assert parsed.approved is True
    assert parsed.summary == "Looks good"
    assert res.was_fallback is True
    assert calls == ["nvidia/nemotron-3-ultra-550b-a55b:free", "openai/gpt-oss-120b"]
