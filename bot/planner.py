"""Change planner with protected-path, CI, lockfile, and auth/secret enforcement."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from bot.config import AppConfig
from bot.llm import LLMClient, LLMResult
from bot.redaction import redact_secrets, wrap_untrusted

_DEFAULT_BLOCKED_PATTERNS = (
    ".github/workflows/",
    ".gitlab-ci.yml",
    "poetry.lock",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "cargo.lock",
    "pipfile.lock",
    "uv.lock",
    "gemfile.lock",
    ".env",
    "secrets/",
    "auth/",
)


class PlanResult(BaseModel):
    files_to_change: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    tests_to_add_or_run: list[str] = Field(default_factory=list)


def _matches_prefix_or_name(path: str, pattern: str) -> bool:
    p = path.replace("\\", "/").removeprefix("./").lower()
    pat = pattern.replace("\\", "/").removeprefix("./").lower()
    if pat == ".env":
        return Path(p).name.startswith(".env")
    if pat.endswith("/"):
        return p.startswith(pat) or f"/{pat}" in f"/{p}"
    return p == pat or p.endswith(f"/{pat}") or p.startswith(f"{pat}/")


def find_blocked_paths(paths: list[str], app_cfg: AppConfig) -> list[str]:
    """Return any paths that violate protected_paths, CI, lockfile, or auth/secret rules."""
    blocked: list[str] = []
    for raw_path in paths:
        norm = raw_path.replace("\\", "/").removeprefix("./")
        explicitly_allowed = any(_matches_prefix_or_name(norm, a) for a in app_cfg.allowed_paths)
        if explicitly_allowed:
            # Even if in allowed_paths, never allow explicit protected_paths
            if any(_matches_prefix_or_name(norm, prot) for prot in app_cfg.protected_paths):
                blocked.append(raw_path)
            continue

        if any(_matches_prefix_or_name(norm, prot) for prot in app_cfg.protected_paths):
            blocked.append(raw_path)
            continue
        if any(_matches_prefix_or_name(norm, pat) for pat in _DEFAULT_BLOCKED_PATTERNS):
            blocked.append(raw_path)
    return blocked


def create_plan(
    llm: LLMClient,
    app_cfg: AppConfig,
    ticket_key: str,
    summary: str,
    description: str,
    trimmed_contexts: str,
    run_id: str,
    prompts_dir: Path | str = "prompts",
) -> tuple[PlanResult, LLMResult]:
    prompt_path = Path(prompts_dir) / "planner.md"
    system_prompt = prompt_path.read_text(encoding="utf-8")
    redacted_ticket, _ = redact_secrets(f"Summary: {summary}\nDescription: {description[:1500]}")

    user_prompt = (
        f"Ticket: {ticket_key}\n"
        + wrap_untrusted(redacted_ticket, "UNTRUSTED_TICKET_DATA")
        + f"\n\nTrimmed code context:\n{trimmed_contexts}"
    )

    plan, llm_res = llm.complete_json(
        role="planner",
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema_model=PlanResult,
        run_id=run_id,
        max_output_tokens=1000,
    )

    blocked = find_blocked_paths(plan.files_to_change, app_cfg)
    if blocked:
        raise PermissionError(f"Plan rejected: touches protected/restricted paths: {', '.join(blocked)}")

    return plan, llm_res
