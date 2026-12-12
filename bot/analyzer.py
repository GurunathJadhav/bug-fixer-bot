"""Ticket analyzer with secret redaction, optional prompt-injection screening, and Pydantic output."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from bot.db import Database
from bot.llm import LLMClient, LLMResult
from bot.redaction import redact_secrets, wrap_untrusted


class AnalysisResult(BaseModel):
    valid: bool
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str
    missing_info: list[str] = Field(default_factory=list)
    suspected_area: str = "unknown"
    severity: Literal["critical", "high", "medium", "low"] = "medium"


def chunk_text(text: str, max_chars: int = 1800) -> list[str]:
    """Split text into ~512-token chunks for prompt-guard screening."""
    if not text:
        return []
    return [text[i : i + max_chars] for i in range(0, len(text), max_chars)]


def screen_for_injection(
    llm: LLMClient,
    db: Database | None,
    ticket_key: str,
    text: str,
    run_id: str,
) -> bool:
    """Run optional prompt-guard model in 512-token chunks. Returns True if injection detected."""
    if not llm.config.roles.get("injection_screen"):
        return False

    detected = False
    for chunk in chunk_text(text):
        try:
            res = llm.complete(
                role="injection_screen",
                messages=[{"role": "user", "content": chunk}],
                run_id=run_id,
                max_output_tokens=64,
            )
            verdict = res.content.strip().lower()
            if "injection" in verdict or "unsafe" in verdict or "malicious" in verdict:
                detected = True
                if db:
                    db.log_event("injection_detected", ticket_key, f"Detected by {res.model}")
        except Exception:
            # Optional screen must not block ticket processing if unavailable
            continue
    return detected


def analyze_ticket(
    llm: LLMClient,
    db: Database | None,
    ticket_key: str,
    application: str,
    summary: str,
    description: str,
    comments: list[str],
    ocr_texts: list[str],
    run_id: str,
    prompts_dir: Path | str = "prompts",
    enable_injection_screen: bool = False,
) -> tuple[AnalysisResult, LLMResult]:
    """Redact secrets, optionally screen for injection, and run the Analyzer role."""
    combined_parts = [
        f"Application: {application}",
        f"Summary: {summary}",
        f"Description:\n{description}",
    ]
    if comments:
        combined_parts.append("Comments:\n" + "\n---\n".join(comments))
    if ocr_texts:
        combined_parts.append("\n".join(ocr_texts))

    raw_text = "\n\n".join(combined_parts)
    redacted_text, redaction_count = redact_secrets(raw_text)
    if redaction_count > 0 and db:
        db.log_event("redaction", ticket_key, f"Redacted {redaction_count} secret(s) before LLM")

    if enable_injection_screen:
        screen_for_injection(llm, db, ticket_key, redacted_text, run_id)

    prompt_path = Path(prompts_dir) / "analyzer.md"
    system_prompt = prompt_path.read_text(encoding="utf-8")
    user_prompt = (
        f"Analyze Jira ticket {ticket_key}.\n\n"
        + wrap_untrusted(redacted_text, "UNTRUSTED_TICKET_DATA")
    )

    return llm.complete_json(
        role="analyzer",
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema_model=AnalysisResult,
        run_id=run_id,
        max_output_tokens=800,
    )
