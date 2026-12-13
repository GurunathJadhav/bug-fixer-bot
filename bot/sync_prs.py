"""Scheduled PR sync job: updates fixes table from GitHub Pull Request API."""

from __future__ import annotations

import logging
import os
import re

import httpx

from bot.db import Database

logger = logging.getLogger(__name__)

_PR_URL_RE = re.compile(r"https://github\.com/([^/]+/[^/]+)/pull/(\d+)")


def sync_open_prs(
    db: Database,
    gh_token: str | None = None,
    http_client: httpx.Client | None = None,
) -> int:
    """Fetch PR state, merge time, line stats, and latest review outcome for open PRs."""
    default_token = (gh_token if gh_token is not None else os.getenv("GH_TOKEN", "")).strip()
    proj_tokens: dict[str, str] = {}
    if not default_token:
        try:
            for p in db.list_projects():
                repo_slug = str(p.get("repo") or "").strip().lower()
                tok = str(p.get("gh_token") or "").strip()
                if repo_slug and tok:
                    proj_tokens[repo_slug] = tok
        except Exception:
            pass

    rows = db.execute(
        "SELECT id, ticket_key, pr_url, pr_state, review_outcome FROM fixes "
        "WHERE pr_url IS NOT NULL AND pr_state IN ('open', 'draft')"
    )
    if not rows:
        return 0

    client = http_client or httpx.Client(timeout=20.0)
    updated = 0
    for row in rows:
        pr_url = str(row["pr_url"])
        m = _PR_URL_RE.match(pr_url)
        if not m:
            continue
        repo, pr_num = m.group(1), m.group(2)
        token = default_token or proj_tokens.get(repo.lower(), "")
        if not token:
            logger.info("No GitHub token for %s; skipping PR %s", repo, pr_num)
            continue
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        }
        try:
            pr_resp = client.get(f"https://api.github.com/repos/{repo}/pulls/{pr_num}", headers=headers)
            pr_resp.raise_for_status()
            pr = pr_resp.json()

            merged_at = pr.get("merged_at")
            if merged_at:
                pr_state = "merged"
            elif pr.get("state") == "closed":
                pr_state = "closed"
            else:
                pr_state = "open"

            lines_added = int(pr.get("additions") or 0)
            lines_removed = int(pr.get("deletions") or 0)

            review_outcome = str(row.get("review_outcome") or "pending")
            rev_resp = client.get(
                f"https://api.github.com/repos/{repo}/pulls/{pr_num}/reviews", headers=headers
            )
            if rev_resp.status_code == 200:
                reviews = rev_resp.json()
                if reviews:
                    review_outcome = str(reviews[-1].get("state", review_outcome)).lower()

            db.update_fix_from_pr(
                fix_id=int(row["id"]),
                pr_state=pr_state,
                lines_added=lines_added,
                lines_removed=lines_removed,
                merged_at=merged_at,
                review_outcome=review_outcome,
            )
            ticket_key = str(row.get("ticket_key") or "").strip()
            if ticket_key and pr_state in {"merged", "closed"}:
                db.safe_write(
                    "UPDATE tickets SET status = ? WHERE jira_key = ? AND status IN ('pr_opened', 'dry_run_fixed')",
                    [pr_state, ticket_key],
                )
            updated += 1
        except Exception as exc:
            logger.warning("Failed to sync PR %s: %s", pr_url, exc)

    return updated
