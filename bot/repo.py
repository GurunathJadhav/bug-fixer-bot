"""Git repository operations, branch naming, diff application, and secret-free test execution."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

_SECRET_ENV_KEYS = {
    "JIRA_BASE_URL",
    "JIRA_EMAIL",
    "JIRA_TOKEN",
    "BOT_ACCOUNT_ID",
    "GH_TOKEN",
    "GROQ_API_KEY",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
    "TURSO_DB_URL",
    "TURSO_WRITE_TOKEN",
    "TURSO_READ_TOKEN",
}


def slugify(text: str, max_len: int = 32) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "fix").lower()).strip("-")
    return slug[:max_len].strip("-") or "fix"


def make_branch_name(jira_key: str, summary: str) -> str:
    return f"fix/{jira_key}-{slugify(summary)}"


class RepoManager:
    """Manages cloning, branching from base_branch, applying diffs, and running tests."""

    def __init__(self, repo_dir: Path | str, gh_token: str = "") -> None:
        self.repo_dir = Path(repo_dir)
        self.gh_token = gh_token or os.getenv("GH_TOKEN", "")

    def _run_git(
        self, args: list[str], cwd: Path | None = None, input_text: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd or self.repo_dir),
            input=input_text,
            text=True,
            capture_output=True,
            check=False,
            timeout=120,
        )

    def clone_and_checkout(self, repo: str, base_branch: str = "develop") -> None:
        if not self.gh_token:
            raise RuntimeError("GH_TOKEN is required to clone target repository")
        clone_url = f"https://x-access-token:{self.gh_token}@github.com/{repo}.git"
        if not (self.repo_dir / ".git").exists():
            self.repo_dir.parent.mkdir(parents=True, exist_ok=True)
            res = subprocess.run(
                ["git", "clone", "--branch", base_branch, clone_url, str(self.repo_dir)],
                text=True,
                capture_output=True,
                check=False,
                timeout=180,
            )
            if res.returncode != 0:
                safe_err = res.stderr.replace(self.gh_token, "[REDACTED]")
                raise RuntimeError(f"git clone failed: {safe_err}")
        else:
            self._run_git(["fetch", "origin", base_branch])
            self._run_git(["checkout", base_branch])
            self._run_git(["pull", "origin", base_branch])

    def create_fix_branch(self, branch_name: str, base_branch: str = "develop") -> None:
        res = self._run_git(["checkout", "-B", branch_name, base_branch])
        if res.returncode != 0:
            raise RuntimeError(f"Failed to create branch {branch_name} from {base_branch}: {res.stderr}")

    def apply_diff(self, unified_diff: str) -> tuple[bool, str]:
        patch = unified_diff if unified_diff.endswith("\n") else unified_diff + "\n"
        res = self._run_git(
            ["apply", "--recount", "-C1", "--ignore-whitespace", "--whitespace=nowarn", "-"],
            input_text=patch,
        )
        if res.returncode != 0:
            return False, (res.stderr or res.stdout).strip()[:400]
        return True, "applied"

    def reset_hard(self) -> None:
        self._run_git(["reset", "--hard", "HEAD"])
        self._run_git(["clean", "-fd"])

    def diff_stats(self) -> tuple[int, int, int]:
        res = self._run_git(["diff", "--numstat"])
        files = 0
        added = 0
        removed = 0
        for line in res.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                files += 1
                if parts[0].isdigit():
                    added += int(parts[0])
                if parts[1].isdigit():
                    removed += int(parts[1])
        return files, added, removed

    def run_sandboxed_tests(self, install_command: str, test_command: str) -> tuple[bool, str]:
        """Run install_command and test_command with all bot secrets stripped from env."""
        clean_env = {k: v for k, v in os.environ.items() if k not in _SECRET_ENV_KEYS}

        if install_command.strip():
            inst = subprocess.run(
                install_command,
                shell=True,
                cwd=str(self.repo_dir),
                env=clean_env,
                text=True,
                capture_output=True,
                check=False,
                timeout=300,
            )
            if inst.returncode != 0:
                out = (inst.stderr or inst.stdout).strip()[-500:]
                return False, f"install_command failed (rc={inst.returncode}): {out}"

        test_res = subprocess.run(
            test_command,
            shell=True,
            cwd=str(self.repo_dir),
            env=clean_env,
            text=True,
            capture_output=True,
            check=False,
            timeout=300,
        )
        summary = (test_res.stdout + "\n" + test_res.stderr).strip()[-600:]
        return test_res.returncode == 0, summary

    def commit_and_push(
        self,
        branch_name: str,
        commit_message: str,
        base_branch: str = "develop",
        author_name: str | None = None,
        author_email: str | None = None,
    ) -> None:
        """Commit staged/modified changes and push only the fix branch (never base_branch)."""
        if branch_name == base_branch or branch_name in {"main", "master", "develop"}:
            raise ValueError(f"Refusing to push directly to protected branch '{branch_name}'")

        name = (author_name or os.getenv("GIT_AUTHOR_NAME", "")).strip() or "bug-fixer-bot"
        email = (author_email or os.getenv("GIT_AUTHOR_EMAIL", "")).strip() or "bug-fixer-bot@users.noreply.github.com"
        self._run_git(["config", "user.email", email])
        self._run_git(["config", "user.name", name])
        add_res = self._run_git(["add", "-A"])
        if add_res.returncode != 0:
            raise RuntimeError(f"git add failed: {add_res.stderr}")

        commit_res = self._run_git(["commit", "-m", commit_message])
        if commit_res.returncode != 0:
            raise RuntimeError(f"git commit failed: {commit_res.stderr or commit_res.stdout}")

        push_res = self._run_git(["push", "-u", "origin", branch_name])
        if push_res.returncode != 0:
            safe_err = (push_res.stderr or push_res.stdout).replace(self.gh_token, "[REDACTED]")
            raise RuntimeError(f"git push failed: {safe_err}")
