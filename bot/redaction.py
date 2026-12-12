"""Secret redaction and untrusted-data delimiter helpers."""

from __future__ import annotations

import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("GROQ_KEY", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("GH_TOKEN", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("GH_PAT", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("AWS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("OPENAI_KEY", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("SLACK_TOKEN", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("BEARER", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}")),
    (
        "SECRET_KV",
        re.compile(
            r"(?i)\b(api[_-]?key|token|secret|password|passwd|auth)\s*[:=]\s*['\"]?([^\s'\"]{8,})['\"]?"
        ),
    ),
]


def redact_secrets(text: str) -> tuple[str, int]:
    """Redact emails, tokens, and API keys from text. Returns (redacted_text, redaction_count)."""
    if not text:
        return "", 0

    count = 0
    result = text
    for label, pattern in _PATTERNS:
        if label == "SECRET_KV":
            def _repl_kv(m: re.Match[str]) -> str:
                nonlocal count
                count += 1
                return f"{m.group(1)}=[REDACTED]"

            result = pattern.sub(_repl_kv, result)
        else:
            result, n = pattern.subn(f"[REDACTED_{label}]", result)
            count += n

    return result, count


def wrap_untrusted(text: str, label: str = "UNTRUSTED_TICKET_DATA") -> str:
    """Wrap untrusted text in explicit delimiters."""
    safe_text = text.replace(f"<<<{label}>>>", "[STRIPPED]").replace(
        f"<<<END_{label}>>>", "[STRIPPED]"
    )
    return f"<<<{label}>>>\n{safe_text}\n<<<END_{label}>>>"
