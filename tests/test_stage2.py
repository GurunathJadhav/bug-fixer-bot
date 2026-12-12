"""Stage 2 unit tests: repo branching, context trimming, protected paths, coder retry, reviewer family, dry-run."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

from bot.analyzer import AnalysisResult
from bot.coder import generate_and_apply_diff
from bot.config import AppConfig, load_config
from bot.context import list_repo_files, trim_file_context
from bot.db import Database
from bot.llm import LLMClient
from bot.main import process_one_ticket
from bot.planner import PlanResult, find_blocked_paths
from bot.repo import RepoManager, make_branch_name
from bot.reviewer import model_family, review_diff

ROOT = Path(__file__).resolve().parent.parent


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "develop"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "bot@example.com"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Bot"], cwd=repo_dir, check=True, capture_output=True)
    (repo_dir / "src").mkdir(exist_ok=True)
    (repo_dir / "src" / "calc.py").write_text("def divide(a, b):\n    return a / b\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)


def test_branch_naming_from_develop(tmp_path: Path):
    branch = make_branch_name("BUG-101", "Fix /orders crash on 0 qty!")
    assert branch == "fix/BUG-101-fix-orders-crash-on-0-qty"

    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    rm = RepoManager(repo_dir)
    rm.create_fix_branch(branch, "develop")
    cur = subprocess.run(["git", "branch", "--show-current"], cwd=repo_dir, text=True, capture_output=True, check=True)
    assert cur.stdout.strip() == branch


def test_context_trimming_and_secret_file_exclusion(tmp_path: Path):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    (repo_dir / ".env").write_text("SECRET=12345\n", encoding="utf-8")
    (repo_dir / "secrets.yaml").write_text("token: abc\n", encoding="utf-8")
    (repo_dir / "src").mkdir()
    lines = [f"# line {i}" for i in range(1, 260)]
    lines[150] = "def calculate_discount(price, pct):"
    lines[151] = "    return price * (1 - pct)"
    big_file = repo_dir / "src" / "billing.py"
    big_file.write_text("\n".join(lines), encoding="utf-8")

    files = list_repo_files(repo_dir)
    assert ".env" not in files
    assert "secrets.yaml" not in files
    assert "src/billing.py" in files

    trimmed = trim_file_context(big_file, ["calculate_discount"], max_lines=60, context_lines=5)
    assert "calculate_discount" in trimmed
    assert len(trimmed.splitlines()) <= 65


def test_protected_path_blocking():
    app_cfg = AppConfig(
        repo="owner/app",
        protected_paths=["config/prod.yaml"],
        allowed_paths=["src/", "tests/"],
    )
    blocked = find_blocked_paths(
        [
            "src/app.py",
            "tests/test_app.py",
            ".github/workflows/ci.yml",
            "poetry.lock",
            ".env.local",
            "auth/oauth.py",
            "config/prod.yaml",
        ],
        app_cfg,
    )
    assert "src/app.py" not in blocked
    assert "tests/test_app.py" not in blocked
    assert ".github/workflows/ci.yml" in blocked
    assert "poetry.lock" in blocked
    assert ".env.local" in blocked
    assert "auth/oauth.py" in blocked
    assert "config/prod.yaml" in blocked


def test_coder_apply_diff_retry_and_secrets_stripped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tmp_db: Database
):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_12345678901234567890")
    monkeypatch.setenv("JIRA_TOKEN", "should_not_leak_to_tests")
    cfg = load_config(ROOT)

    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    rm = RepoManager(repo_dir)
    app_cfg = AppConfig(
        repo="owner/calc",
        install_command="",
        test_command="python -c \"import os; assert 'JIRA_TOKEN' not in os.environ\"",
    )

    bad_diff = (
        "diff --git a/src/calc.py b/src/calc.py\n"
        "--- a/src/calc.py\n+++ b/src/calc.py\n@@ -1,2 +1,2 @@\n-nonexistent line\n+return 0\n"
    )
    good_diff = (
        "diff --git a/src/calc.py b/src/calc.py\n"
        "--- a/src/calc.py\n"
        "+++ b/src/calc.py\n"
        "@@ -1,2 +1,4 @@\n"
        " def divide(a, b):\n"
        "+    if b == 0:\n"
        "+        return 0\n"
        "     return a / b\n"
    )

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        diff = bad_diff if calls["n"] == 1 else good_diff
        body = json.dumps({"unified_diff": diff, "summary": "Guard div by zero"})
        payload = {
            "choices": [{"message": {"content": body}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        }
        return httpx.Response(200, json=payload)

    llm = LLMClient(config=cfg, db=tmp_db, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    plan = PlanResult(files_to_change=["src/calc.py"], steps=["Guard b == 0"], risks=[], tests_to_add_or_run=[])
    coder_res, _ = generate_and_apply_diff(
        llm=llm,
        repo=rm,
        app_cfg=app_cfg,
        ticket_key="BUG-5",
        summary="ZeroDivisionError",
        plan=plan,
        trimmed_contexts="def divide(a, b): return a / b",
        run_id="r_code",
        prompts_dir=ROOT / "prompts",
    )
    assert calls["n"] == 2
    assert "if b == 0:" in (repo_dir / "src" / "calc.py").read_text(encoding="utf-8")
    assert coder_res.summary == "Guard div by zero"

    passed, _ = rm.run_sandboxed_tests(
        "", f'"{sys.executable}" -c "import os; assert \'JIRA_TOKEN\' not in os.environ"'
    )
    assert passed is True


def test_reviewer_prefers_distinct_model_family(monkeypatch: pytest.MonkeyPatch, tmp_db: Database):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_12345678901234567890")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "cf_acc")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf_tok")
    cfg = load_config(ROOT)

    seen_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_models.append(body["model"])
        rev_body = json.dumps({"approved": True, "findings": [], "summary": "LGTM"})
        payload = {
            "choices": [{"message": {"content": rev_body}}],
            "usage": {"prompt_tokens": 80, "completion_tokens": 20},
        }
        return httpx.Response(200, json=payload)

    llm = LLMClient(config=cfg, db=tmp_db, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert model_family("qwen/qwen3.8-27b") == "qwen"
    assert model_family("openai/gpt-oss-120b") == "gpt-oss"

    # If coder used openai/gpt-oss-120b, reviewer should prefer non-gpt-oss (Cloudflare llama-3.3)
    review_diff(
        llm=llm,
        ticket_key="BUG-6",
        summary="Fix",
        plan=PlanResult(files_to_change=["src/calc.py"]),
        unified_diff="--- a/src/calc.py",
        test_passed=True,
        test_summary="1 passed",
        coder_model="openai/gpt-oss-120b",
        run_id="r_rev",
        prompts_dir=ROOT / "prompts",
    )
    assert seen_models[0] == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"


def test_stage2_dry_run_pipeline_e2e(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("LOCAL_SQLITE_PATH", str(tmp_path / "s2.db"))
    monkeypatch.setenv("DB_BUFFER_PATH", str(tmp_path / "s2_buf.json"))
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.delenv("TURSO_DB_URL", raising=False)

    fake_ticket = MagicMock()
    fake_ticket.key = "BUG-200"
    fake_ticket.application = "sample-api"
    fake_ticket.summary = "Divide by zero in calc"
    fake_ticket.description = "divide(1, 0) raises ZeroDivisionError"
    fake_ticket.comments = []
    fake_ticket.attachments = []

    fake_jira = MagicMock()
    fake_jira.myself.return_value = {"accountId": "bot-1"}
    fake_jira.poll_next_ticket.return_value = fake_ticket

    def fake_clone(self: RepoManager, repo: str, base_branch: str = "develop") -> None:
        _init_git_repo(self.repo_dir)

    monkeypatch.setattr("bot.main.JiraClient", lambda: fake_jira)
    monkeypatch.setattr("bot.main.LLMClient.verify_models", lambda self: {})
    monkeypatch.setattr("bot.main.RepoManager.clone_and_checkout", fake_clone)
    monkeypatch.setattr("bot.main.RepoManager.run_sandboxed_tests", lambda self, inst, tst: (True, "1 passed"))
    monkeypatch.setattr(
        "bot.main.analyze_ticket",
        lambda **_kw: (
            AnalysisResult(
                valid=True,
                confidence=0.92,
                reason="ZeroDivisionError reproducible",
                missing_info=[],
                suspected_area="calc",
                severity="high",
            ),
            MagicMock(provider="groq", model="openai/gpt-oss-20b"),
        ),
    )
    monkeypatch.setattr(
        "bot.main.select_candidate_files",
        lambda **_kw: (["src/calc.py"], ["divide"]),
    )
    monkeypatch.setattr(
        "bot.main.create_plan",
        lambda **_kw: (
            PlanResult(
                files_to_change=["src/calc.py"],
                steps=["Guard b == 0"],
                risks=[],
                tests_to_add_or_run=["pytest"],
            ),
            MagicMock(provider="groq", model="openai/gpt-oss-120b"),
        ),
    )
    monkeypatch.setattr(
        "bot.main.generate_and_apply_diff",
        lambda **_kw: (
            MagicMock(
                unified_diff="diff --git a/src/calc.py b/src/calc.py\n+if b == 0: return 0",
                summary="Guard b == 0",
            ),
            MagicMock(provider="groq", model="qwen/qwen3.8-27b"),
        ),
    )
    monkeypatch.setattr(
        "bot.main.review_diff",
        lambda **_kw: (
            MagicMock(approved=True, findings=[], summary="Clean fix"),
            MagicMock(provider="groq", model="openai/gpt-oss-120b"),
        ),
    )

    outcome = process_one_ticket(ROOT)
    assert outcome == "dry_run_fixed"
    comment_arg = fake_jira.post_comment.call_args[0][1]
    assert "[DRY-RUN] Bot Proposed Fix" in comment_arg
    assert "Proposed Diff:" in comment_arg
    fake_jira.replace_label.assert_any_call("BUG-200", "bot-processing", "bot-done")
