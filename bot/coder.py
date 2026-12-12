"""Coder module producing and applying unified diffs with single-retry on patch failure."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel

from bot.config import AppConfig
from bot.llm import LLMClient, LLMResult
from bot.planner import PlanResult, find_blocked_paths
from bot.redaction import redact_secrets, wrap_untrusted
from bot.repo import RepoManager


class CoderResult(BaseModel):
    unified_diff: str
    summary: str


def extract_diff_paths(unified_diff: str) -> list[str]:
    paths: list[str] = []
    for line in unified_diff.splitlines():
        m = re.match(r"^(?:---|\+\+\+)\s+[ab]/(.+)$", line.strip())
        if m:
            p = m.group(1).strip()
            if p != "/dev/null" and p not in paths:
                paths.append(p)
    return paths


def generate_and_apply_diff(
    llm: LLMClient,
    repo: RepoManager,
    app_cfg: AppConfig,
    ticket_key: str,
    summary: str,
    plan: PlanResult,
    trimmed_contexts: str,
    run_id: str,
    feedback: str = "",
    prompts_dir: Path | str = "prompts",
) -> tuple[CoderResult, LLMResult]:
    """Generate a unified diff following the plan and apply it; retry once if git apply fails."""
    prompt_path = Path(prompts_dir) / "coder.md"
    system_prompt = prompt_path.read_text(encoding="utf-8")
    redacted_summary, _ = redact_secrets(summary)

    base_user_prompt = (
        f"Ticket: {ticket_key}\n"
        + wrap_untrusted(redacted_summary, "UNTRUSTED_TICKET_DATA")
        + f"\n\nApproved Plan:\n{plan.model_dump_json(indent=2)}\n"
        + (f"\nPrevious Review/Test Feedback:\n{feedback}\n" if feedback else "")
        + f"\nTrimmed Code Context:\n{trimmed_contexts}"
    )

    last_apply_err = ""
    for attempt in range(2):
        prompt = base_user_prompt
        if attempt == 1:
            snippet_hint = ""
            m_err = re.search(r"patch failed:\s*([^\s:]+):(\d+)", last_apply_err)
            if m_err:
                err_file = repo.repo_dir / m_err.group(1)
                err_line = int(m_err.group(2))
                if err_file.exists():
                    all_lines = err_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                    lo = max(0, err_line - 25)
                    hi = min(len(all_lines), err_line + 25)
                    numbered = "\n".join(f"{i + 1}: {all_lines[i]}" for i in range(lo, hi))
                    snippet_hint = f"\n\nExact lines in {m_err.group(1)} around line {err_line}:\n{numbered}"
            prompt += (
                f"\n\nYour previous unified_diff failed `git apply` with error:\n{last_apply_err}\n"
                f"{snippet_hint}\n"
                "Fix the hunk headers/lines using the exact file lines above and return valid JSON."
            )

        coder_res, llm_res = llm.complete_json(
            role="coder",
            system_prompt=system_prompt,
            user_prompt=prompt,
            schema_model=CoderResult,
            run_id=run_id,
            max_output_tokens=1600,
        )

        touched = extract_diff_paths(coder_res.unified_diff)
        blocked = find_blocked_paths(touched, app_cfg)
        if blocked:
            raise PermissionError(f"Coder diff rejected: touches protected paths: {', '.join(blocked)}")

        repo.reset_hard()
        ok, err = repo.apply_diff(coder_res.unified_diff)
        if ok:
            return coder_res, llm_res
        last_apply_err = err

    raise RuntimeError(f"Failed to apply unified diff after retry: {last_apply_err}")
