"""Stage 3 unit tests: push protection, PR creation targeting develop, Jira link-back, PR sync."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

from bot.analyzer import AnalysisResult
from bot.db import Database
from bot.github_pr import build_pr_body, open_pull_request
from bot.main import process_one_ticket
from bot.planner import PlanResult
from bot.repo import RepoManager
from bot.sync_prs import sync_open_prs

ROOT = Path(__file__).resolve().parent.parent


def test_refuse_direct_push_to_develop(tmp_path: Path):
    rm = RepoManager(tmp_path)
    with pytest.raises(ValueError, match="protected branch"):
        rm.commit_and_push("develop", "BAD: direct push", "develop")
    with pytest.raises(ValueError, match="Invalid PR head branch"):
        open_pull_request("owner/repo", "t", "b", "develop", "develop", gh_token="tok")


def test_commit_and_push_creates_commit_and_pushes_fix_branch(tmp_path: Path):
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    subprocess.run(["git", "init", "-b", "develop"], cwd=work_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=work_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=work_dir, check=True, capture_output=True)
    (work_dir / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=work_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=work_dir, check=True, capture_output=True)

    rm = RepoManager(work_dir, gh_token="dummy")
    rm.create_fix_branch("fix/BUG-300-null-check", "develop")
    (work_dir / "app.py").write_text("x = 2\n", encoding="utf-8")

    pushed_args: list[list[str]] = []
    orig_run_git = rm._run_git

    def wrapped_run_git(args: list[str], cwd: Path | None = None, input_text: str | None = None):
        if args and args[0] == "push":
            pushed_args.append(args)
            return subprocess.CompletedProcess(args=["git", *args], returncode=0, stdout="", stderr="")
        return orig_run_git(args, cwd=cwd, input_text=input_text)

    rm._run_git = wrapped_run_git  # type: ignore[method-assign]
    rm.commit_and_push("fix/BUG-300-null-check", "BUG-300: null check", "develop")

    log_msg = subprocess.run(
        ["git", "log", "-1", "--pretty=%s"], cwd=work_dir, text=True, capture_output=True, check=True
    ).stdout.strip()
    assert log_msg == "BUG-300: null check"
    assert pushed_args == [["push", "-u", "origin", "fix/BUG-300-null-check"]]


def test_build_pr_body_and_open_pr():
    body = build_pr_body(
        jira_base_url="https://acme.atlassian.net",
        jira_key="BUG-300",
        analysis_summary="Null guard missing",
        plan_steps=["Add guard in app.py"],
        test_summary="1 passed",
        reviewer_summary="Approved",
        models_used=["coder: groq/qwen/qwen3.8-27b", "reviewer: groq/openai/gpt-oss-120b"],
    )
    assert "AI-Generated PR — Human Review Required" in body
    assert "https://acme.atlassian.net/browse/BUG-300" in body
    assert "qwen/qwen3.8-27b" in body

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(201, json={"html_url": "https://github.com/owner/repo/pull/42"})

    pr_url = open_pull_request(
        repo="owner/repo",
        title="BUG-300: Null check",
        body=body,
        head_branch="fix/BUG-300-null-check",
        base_branch="develop",
        gh_token="ghp_test",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert pr_url == "https://github.com/owner/repo/pull/42"
    assert captured["payload"]["base"] == "develop"
    assert captured["payload"]["head"] == "fix/BUG-300-null-check"


def test_stage3_pr_e2e_and_sync(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    db_path = tmp_path / "s3.db"
    monkeypatch.setenv("LOCAL_SQLITE_PATH", str(db_path))
    monkeypatch.setenv("DB_BUFFER_PATH", str(tmp_path / "s3_buf.json"))
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("JIRA_BASE_URL", "https://acme.atlassian.net")
    monkeypatch.delenv("TURSO_DB_URL", raising=False)

    fake_ticket = MagicMock()
    fake_ticket.key = "BUG-301"
    fake_ticket.application = "sample-api"
    fake_ticket.summary = "Fix empty cart crash"
    fake_ticket.description = "Crashes on empty cart"
    fake_ticket.comments = []
    fake_ticket.attachments = []

    fake_jira = MagicMock()
    fake_jira.myself.return_value = {"accountId": "bot-1"}
    fake_jira.poll_next_ticket.return_value = fake_ticket

    monkeypatch.setattr("bot.main.JiraClient", lambda: fake_jira)
    monkeypatch.setattr("bot.main.LLMClient.verify_models", lambda self: {})
    monkeypatch.setattr("bot.main.RepoManager.clone_and_checkout", lambda self, r, b="develop": None)
    monkeypatch.setattr("bot.main.RepoManager.create_fix_branch", lambda self, br, b="develop": None)
    monkeypatch.setattr("bot.main.RepoManager.diff_stats", lambda self: (1, 5, 2))
    monkeypatch.setattr("bot.main.RepoManager.commit_and_push", lambda self, br, msg, b="develop": None)
    monkeypatch.setattr("bot.main.RepoManager.run_sandboxed_tests", lambda self, i, t: (True, "2 passed"))
    monkeypatch.setattr(
        "bot.main.open_pull_request",
        lambda **_kw: "https://github.com/owner/sample-api/pull/77",
    )
    monkeypatch.setattr(
        "bot.main.analyze_ticket",
        lambda **_kw: (
            AnalysisResult(
                valid=True,
                confidence=0.95,
                reason="Reproducible",
                missing_info=[],
                suspected_area="cart",
                severity="high",
            ),
            MagicMock(provider="groq", model="openai/gpt-oss-20b"),
        ),
    )
    monkeypatch.setattr("bot.main.select_candidate_files", lambda **_kw: (["src/cart.py"], ["cart"]))
    monkeypatch.setattr(
        "bot.main.create_plan",
        lambda **_kw: (
            PlanResult(files_to_change=["src/cart.py"], steps=["Check empty"], risks=[], tests_to_add_or_run=[]),
            MagicMock(provider="groq", model="openai/gpt-oss-120b"),
        ),
    )
    monkeypatch.setattr(
        "bot.main.generate_and_apply_diff",
        lambda **_kw: (
            MagicMock(unified_diff="--- a/src/cart.py\n+++ b/src/cart.py", summary="Check empty cart"),
            MagicMock(provider="groq", model="qwen/qwen3.8-27b"),
        ),
    )
    monkeypatch.setattr(
        "bot.main.review_diff",
        lambda **_kw: (
            MagicMock(approved=True, findings=[], summary="LGTM"),
            MagicMock(provider="groq", model="openai/gpt-oss-120b"),
        ),
    )

    outcome = process_one_ticket(ROOT)
    assert outcome == "pr_opened"
    assert "https://github.com/owner/sample-api/pull/77" in fake_jira.post_comment.call_args[0][1]
    fake_jira.replace_label.assert_any_call("BUG-301", "bot-processing", "bot-done")

    # Test PR sync job
    db = Database(sqlite_path=str(db_path), schema_path=ROOT / "schema.sql")

    def gh_sync_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/reviews"):
            return httpx.Response(200, json=[{"state": "APPROVED"}])
        return httpx.Response(
            200,
            json={
                "state": "closed",
                "merged_at": "2026-12-12T20:00:00Z",
                "additions": 6,
                "deletions": 2,
            },
        )

    synced = sync_open_prs(
        db=db,
        gh_token="ghp_test",
        http_client=httpx.Client(transport=httpx.MockTransport(gh_sync_handler)),
    )
    assert synced == 1
    row = db.execute("SELECT pr_state, lines_added, lines_removed, merged_at, review_outcome FROM fixes")[0]
    assert row["pr_state"] == "merged"
    assert row["lines_added"] == 6
    assert row["review_outcome"] == "approved"
