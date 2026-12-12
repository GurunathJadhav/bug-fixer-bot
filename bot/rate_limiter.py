"""Per-provider+model rate limiter tracking RPM, RPD, TPM, and TPD."""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from bot.config import ModelSpec


def estimate_tokens(text: str) -> int:
    """Conservative ~4 chars per token estimate."""
    if not text:
        return 0
    return max(1, len(text) // 4 + 1)


@dataclass
class _WindowCounter:
    window_id: str = ""
    requests: int = 0
    tokens: int = 0


@dataclass
class RateLimiter:
    """Tracks minute and day windows per (provider, model)."""

    now_fn: Callable[[], float] = time.monotonic
    utc_fn: Callable[[], datetime] = lambda: datetime.now(UTC)
    _minute_counters: dict[tuple[str, str], _WindowCounter] = field(
        default_factory=lambda: defaultdict(_WindowCounter)
    )
    _day_counters: dict[tuple[str, str], _WindowCounter] = field(
        default_factory=lambda: defaultdict(_WindowCounter)
    )

    def _current_minute_id(self) -> str:
        return self.utc_fn().strftime("%Y-%m-%dT%H:%M")

    def _current_day_id(self) -> str:
        return self.utc_fn().strftime("%Y-%m-%d")

    def _sync_windows(self, key: tuple[str, str]) -> tuple[_WindowCounter, _WindowCounter]:
        min_id = self._current_minute_id()
        day_id = self._current_day_id()

        mc = self._minute_counters[key]
        if mc.window_id != min_id:
            mc.window_id = min_id
            mc.requests = 0
            mc.tokens = 0

        dc = self._day_counters[key]
        if dc.window_id != day_id:
            dc.window_id = day_id
            dc.requests = 0
            dc.tokens = 0

        return mc, dc

    def can_fit(self, provider: str, model: str, spec: ModelSpec, estimated_total_tokens: int) -> tuple[bool, str]:
        """Check if a request of estimated_total_tokens fits within RPM/RPD/TPM/TPD."""
        key = (provider, model)
        mc, dc = self._sync_windows(key)

        if mc.requests + 1 > spec.rpm:
            return False, f"RPM limit ({mc.requests}/{spec.rpm})"
        if mc.tokens + estimated_total_tokens > spec.tpm:
            return False, f"TPM limit ({mc.tokens + estimated_total_tokens}/{spec.tpm})"
        if dc.requests + 1 > spec.rpd:
            return False, f"RPD limit ({dc.requests}/{spec.rpd})"
        if dc.tokens + estimated_total_tokens > spec.tpd:
            return False, f"TPD limit ({dc.tokens + estimated_total_tokens}/{spec.tpd})"
        return True, "ok"

    def record(self, provider: str, model: str, tokens_used: int) -> None:
        key = (provider, model)
        mc, dc = self._sync_windows(key)
        mc.requests += 1
        mc.tokens += max(0, tokens_used)
        dc.requests += 1
        dc.tokens += max(0, tokens_used)

    def max_call_budget(self, spec: ModelSpec) -> int:
        """Budget ~6K tokens/call on 8K TPM free tier (75% of TPM, capped at 6000)."""
        return min(6000, max(1000, int(spec.tpm * 0.75)))

    def seconds_until_minute_reset(self) -> float:
        now = self.utc_fn()
        return max(0.1, 60.0 - now.second - (now.microsecond / 1_000_000.0))
