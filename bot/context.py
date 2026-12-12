"""Repository file selection and context trimming (never sends whole repos or secret files)."""

from __future__ import annotations

import os
import re
from pathlib import Path

from pydantic import BaseModel, Field

from bot.llm import LLMClient
from bot.redaction import redact_secrets, wrap_untrusted

_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}
_SENSITIVE_NAMES = {".env", ".env.local", ".env.production", "secrets.yaml", "secrets.json", "credentials.json"}
_SENSITIVE_EXTS = {".pem", ".key", ".p12", ".pfx", ".sqlite", ".db"}


class HelperResult(BaseModel):
    candidate_files: list[str] = Field(default_factory=list)
    search_terms: list[str] = Field(default_factory=list)


def is_sensitive_file(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lower()
    name = Path(norm).name
    if name.startswith(".env") or name in _SENSITIVE_NAMES:
        return True
    if Path(norm).suffix in _SENSITIVE_EXTS:
        return True
    if "secret" in norm or "credential" in norm:
        return True
    return False


def list_repo_files(repo_dir: Path, max_files: int = 200) -> list[str]:
    files: list[str] = []
    for root, dirs, filenames in os.walk(repo_dir):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        for fname in sorted(filenames):
            rel = str((Path(root) / fname).relative_to(repo_dir)).replace("\\", "/")
            if is_sensitive_file(rel):
                continue
            files.append(rel)
            if len(files) >= max_files:
                return files
    return files


def extract_keywords(summary: str, description: str, suspected_area: str) -> list[str]:
    raw = f"{suspected_area} {summary} {description}"
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", raw)
    stop = {"with", "that", "this", "from", "when", "error", "fails", "failed", "http", "none", "true", "false"}
    seen: list[str] = []
    for t in tokens:
        low = t.lower()
        if low not in stop and low not in seen:
            seen.append(low)
        if len(seen) >= 8:
            break
    return seen


def grep_repo(repo_dir: Path, terms: list[str], max_hits: int = 25) -> list[str]:
    if not terms:
        return []
    hits: list[str] = []
    for rel in list_repo_files(repo_dir, max_files=300):
        p = repo_dir / rel
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for idx, line in enumerate(text.splitlines(), start=1):
            low = line.lower()
            if any(t.lower() in low for t in terms):
                hits.append(f"{rel}:{idx}: {line.strip()[:120]}")
                if len(hits) >= max_hits:
                    return hits
    return hits


def trim_file_context(
    file_path: Path,
    search_terms: list[str],
    max_lines: int = 220,
    context_lines: int = 20,
) -> str:
    """Return only relevant functions/lines with small surrounding context."""
    rel_name = file_path.name
    if is_sensitive_file(str(file_path)) or not file_path.exists():
        return ""
    lines = file_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    if len(lines) <= max_lines:
        numbered = [f"{i + 1}: {line}" for i, line in enumerate(lines)]
        return f"--- {rel_name} ---\n" + "\n".join(numbered)

    matched_indices: set[int] = set()
    for i, line in enumerate(lines):
        low = line.lower()
        if any(t.lower() in low for t in search_terms):
            start = max(0, i - context_lines)
            end = min(len(lines), i + context_lines + 1)
            matched_indices.update(range(start, end))

    if not matched_indices:
        matched_indices = set(range(min(max_lines, len(lines))))

    selected = sorted(matched_indices)[:max_lines]
    out_lines: list[str] = [f"--- {rel_name} (trimmed {len(selected)}/{len(lines)} lines) ---"]
    prev = -2
    for idx in selected:
        if prev != -2 and idx > prev + 1:
            out_lines.append("...")
        out_lines.append(f"{idx + 1}: {lines[idx]}")
        prev = idx
    return "\n".join(out_lines)


def select_candidate_files(
    llm: LLMClient,
    repo_dir: Path,
    ticket_key: str,
    summary: str,
    description: str,
    suspected_area: str,
    run_id: str,
    prompts_dir: Path | str = "prompts",
) -> tuple[list[str], list[str]]:
    """Use HELPER role to pick candidate files from tree + grep hits."""
    tree = list_repo_files(repo_dir)
    terms = extract_keywords(summary, description, suspected_area)
    hits = grep_repo(repo_dir, terms)

    prompt_path = Path(prompts_dir) / "helper.md"
    system_prompt = prompt_path.read_text(encoding="utf-8")
    redacted_desc, _ = redact_secrets(f"Summary: {summary}\nArea: {suspected_area}\nDescription: {description[:1200]}")

    user_prompt = (
        f"Ticket: {ticket_key}\n"
        + wrap_untrusted(redacted_desc, "UNTRUSTED_TICKET_DATA")
        + "\n\nDirectory tree:\n"
        + "\n".join(tree[:120])
        + "\n\nGrep hits:\n"
        + ("\n".join(hits) if hits else "(none)")
    )

    helper_res, _ = llm.complete_json(
        role="helper",
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema_model=HelperResult,
        run_id=run_id,
        max_output_tokens=400,
    )

    tree_set = set(tree)
    valid_files = [
        f for f in helper_res.candidate_files if f in tree_set and not is_sensitive_file(f)
    ][:6]
    all_terms = list(dict.fromkeys([*helper_res.search_terms, *terms]))
    return valid_files, all_terms
