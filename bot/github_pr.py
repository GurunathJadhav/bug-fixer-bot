"""GitHub Pull Request creation helper (targets base_branch, never merges)."""

from __future__ import annotations

import os

import httpx


def build_pr_body(
    jira_base_url: str,
    jira_key: str,
    analysis_summary: str,
    plan_steps: list[str],
    test_summary: str,
    reviewer_summary: str,
    models_used: list[str],
) -> str:
    jira_link = f"{jira_base_url.rstrip('/')}/browse/{jira_key}" if jira_base_url else jira_key
    steps_md = "\n".join(f"- {s}" for s in plan_steps) or "- (none)"
    models_md = ", ".join(dict.fromkeys(models_used)) or "unknown"
    return (
        "> **AI-Generated PR — Human Review Required.**\n"
        "> This pull request was generated autonomously by `bug-fixer-bot`. "
        "It must be reviewed and merged by a human.\n\n"
        f"## Jira Ticket\n- [{jira_key}]({jira_link})\n\n"
        f"## Analysis\n{analysis_summary}\n\n"
        f"## Plan\n{steps_md}\n\n"
        f"## Test Results\n```\n{test_summary[-800:]}\n```\n\n"
        f"## Reviewer Notes\n{reviewer_summary}\n\n"
        f"## Models Used\n{models_md}\n"
    )


def open_pull_request(
    repo: str,
    title: str,
    body: str,
    head_branch: str,
    base_branch: str = "develop",
    gh_token: str | None = None,
    http_client: httpx.Client | None = None,
) -> str:
    """Open a PR targeting base_branch and return its HTML URL. Never merges."""
    if head_branch == base_branch or head_branch in {"main", "master", "develop"}:
        raise ValueError(f"Invalid PR head branch '{head_branch}'")
    token = gh_token or os.getenv("GH_TOKEN", "").strip()
    if not token:
        raise RuntimeError("GH_TOKEN is required to open a pull request")

    client = http_client or httpx.Client(timeout=30.0)
    resp = client.post(
        f"https://api.github.com/repos/{repo}/pulls",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        },
        json={
            "title": title,
            "body": body,
            "head": head_branch,
            "base": base_branch,
        },
    )
    resp.raise_for_status()
    return str(resp.json()["html_url"])
