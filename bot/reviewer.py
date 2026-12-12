"""Reviewer module verifying diff correctness, security, and scope using a distinct model family."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from bot.llm import LLMClient, LLMResult
from bot.planner import PlanResult
from bot.redaction import redact_secrets, wrap_untrusted


class ReviewResult(BaseModel):
    approved: bool
    findings: list[str] = Field(default_factory=list)
    summary: str


def model_family(model_name: str) -> str:
    """Extract coarse model family so reviewer can avoid matching the coder's family."""
    low = (model_name or "").lower()
    if "qwen" in low:
        return "qwen"
    if "gpt-oss" in low or "openai" in low:
        return "gpt-oss"
    if "llama" in low:
        return "llama"
    if "deepseek" in low:
        return "deepseek"
    return low.split("/")[-1].split("-")[0]


def review_diff(
    llm: LLMClient,
    ticket_key: str,
    summary: str,
    plan: PlanResult,
    unified_diff: str,
    test_passed: bool,
    test_summary: str,
    coder_model: str,
    run_id: str,
    prompts_dir: Path | str = "prompts",
) -> tuple[ReviewResult, LLMResult]:
    """Run reviewer role, preferring a model family different from coder_model."""
    orig_targets = list(llm.config.roles.get("reviewer", []))
    coder_fam = model_family(coder_model)
    distinct = [t for t in orig_targets if model_family(t.model) != coder_fam]
    same = [t for t in orig_targets if model_family(t.model) == coder_fam]
    if distinct:
        llm.config.roles["reviewer"] = distinct + same

    try:
        prompt_path = Path(prompts_dir) / "reviewer.md"
        system_prompt = prompt_path.read_text(encoding="utf-8")
        redacted_summary, _ = redact_secrets(summary)

        user_prompt = (
            f"Ticket: {ticket_key}\n"
            + wrap_untrusted(redacted_summary, "UNTRUSTED_TICKET_DATA")
            + f"\n\nPlan:\n{plan.model_dump_json(indent=2)}\n"
            + f"\nTest Status: {'PASSED' if test_passed else 'FAILED'}\n"
            + f"Test Summary:\n{test_summary[-600:]}\n"
            + f"\nProposed Diff:\n{unified_diff[:3500]}"
        )
        return llm.complete_json(
            role="reviewer",
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema_model=ReviewResult,
            run_id=run_id,
            max_output_tokens=900,
        )
    finally:
        llm.config.roles["reviewer"] = orig_targets
