"""Provider-agnostic OpenAI-compatible LLM client with fallback, backoff, and Pydantic JSON validation."""

from __future__ import annotations

import json
import logging
import os
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from bot.config import BotConfig, ProviderConfig, RoleTarget
from bot.db import Database, utc_now_iso
from bot.rate_limiter import RateLimiter, estimate_tokens

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class AllFallbacksExhaustedError(RuntimeError):
    """Raised when every provider/model in a role's fallback list fails."""


class TicketBudgetExceededError(RuntimeError):
    """Raised when per-ticket LLM call or token limits are reached."""


@dataclass
class LLMResult:
    content: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    was_fallback: bool


class LLMClient:
    """Unified OpenAI-compatible client with startup model verification, rate limiting, and fallback."""

    def __init__(
        self,
        config: BotConfig,
        db: Database | None = None,
        rate_limiter: RateLimiter | None = None,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_calls_per_ticket: int = 20,
        max_tokens_per_ticket: int = 60000,
    ) -> None:
        self.config = config
        self.db = db
        self.rate_limiter = rate_limiter or RateLimiter()
        self.http = http_client or httpx.Client(timeout=60.0)
        self.sleep_fn = sleep_fn
        self.max_calls_per_ticket = max_calls_per_ticket
        self.max_tokens_per_ticket = max_tokens_per_ticket
        self.ticket_calls = 0
        self.ticket_tokens = 0
        self._verified_models: dict[str, set[str]] = {}

    def verify_models(self) -> dict[str, set[str]]:
        """Query each configured provider's /models endpoint and drop missing models from roles."""
        for pname, pcfg in self.config.providers.items():
            if not pcfg.is_configured():
                continue
            if pcfg.type == "local_llama_cpp":
                self._verified_models[pname] = set(pcfg.models.keys())
                continue
            base_url = pcfg.resolve_base_url()
            api_key = pcfg.resolve_api_key()
            if not base_url or not api_key:
                continue
            try:
                resp = self.http.get(
                    f"{base_url}/models",
                    headers={"Authorization": f"Bearer {api_key}"},
                    timeout=15.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    raw_ids = [m["id"] for m in data.get("data", []) if "id" in m]
                    ids = set(raw_ids) | {mid.removeprefix("models/") for mid in raw_ids}
                    self._verified_models[pname] = ids
                else:
                    logger.warning("Provider %s /models returned %s; keeping configured list", pname, resp.status_code)
                    self._verified_models[pname] = set(pcfg.models.keys())
            except Exception as exc:
                logger.warning("Failed to list models for %s: %s", pname, exc)
                self._verified_models[pname] = set(pcfg.models.keys())

        # Filter roles based on verified models when a provider was checked
        for role, targets in self.config.roles.items():
            filtered: list[RoleTarget] = []
            for t in targets:
                pcfg = self.config.providers.get(t.provider)
                if not pcfg or not (t.api_key or pcfg.is_configured()):
                    continue
                available = self._verified_models.get(t.provider)
                if available is None or t.model in available:
                    filtered.append(t)
                else:
                    logger.warning("Dropping missing model %s/%s from role %s", t.provider, t.model, role)
            self.config.roles[role] = filtered

        return self._verified_models

    def _call_openai_compatible(
        self,
        pcfg: ProviderConfig,
        target: RoleTarget,
        messages: list[dict[str, str]],
        max_tokens: int,
    ) -> tuple[str, int, int]:
        base_url = pcfg.resolve_base_url()
        api_key = target.api_key or pcfg.resolve_api_key()
        if not base_url or not api_key:
            raise RuntimeError(f"Provider {target.provider} is not configured")

        payload: dict[str, Any] = {
            "model": target.model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": max_tokens,
        }
        if target.reasoning_effort:
            payload["reasoning_effort"] = target.reasoning_effort

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        max_attempts = 3
        for attempt in range(max_attempts):
            resp = self.http.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=60.0,
            )
            if resp.status_code == 429:
                if attempt == max_attempts - 1:
                    resp.raise_for_status()
                retry_after = resp.headers.get("Retry-After")
                is_num = retry_after and retry_after.replace(".", "", 1).isdigit()
                wait_s = float(retry_after) if is_num else (2**attempt) * 3 + random.uniform(0.5, 1.5)
                self.sleep_fn(min(wait_s, 62.0))
                continue
            resp.raise_for_status()
            data = resp.json()
            msg = data["choices"][0]["message"]
            content = msg.get("content")
            if not (content or "").strip():
                raise ValueError(
                    f"Provider {target.provider}/{target.model} returned empty content"
                )
            usage = data.get("usage") or {}
            in_tok = int(usage.get("prompt_tokens") or estimate_tokens(json.dumps(messages)))
            out_tok = int(usage.get("completion_tokens") or estimate_tokens(content))
            return content, in_tok, out_tok

        raise RuntimeError("Unreachable 429 retry loop")

    def _call_local_llama_cpp(
        self,
        pcfg: ProviderConfig,
        messages: list[dict[str, str]],
        max_tokens: int,
    ) -> tuple[str, int, int]:
        gguf_path = os.getenv(pcfg.gguf_path_env or "LOCAL_GGUF_PATH", "").strip()
        if not gguf_path:
            raise RuntimeError("LOCAL_GGUF_PATH is not set")
        from llama_cpp import Llama  # type: ignore

        model = Llama(model_path=gguf_path, n_ctx=4096, verbose=False)
        out = model.create_chat_completion(
            messages=messages,
            max_tokens=max_tokens,
            temperature=0.1,
        )
        content = out["choices"][0]["message"].get("content") or ""
        if not content.strip():
            raise ValueError("local_llama_cpp returned empty content")
        usage = out.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or estimate_tokens(json.dumps(messages)))
        out_tok = int(usage.get("completion_tokens") or estimate_tokens(content))
        return content, in_tok, out_tok

    def complete(
        self,
        role: str,
        messages: list[dict[str, str]],
        run_id: str = "manual",
        max_output_tokens: int = 1200,
    ) -> LLMResult:
        if self.ticket_calls >= self.max_calls_per_ticket:
            raise TicketBudgetExceededError(
                f"Exceeded max LLM calls per ticket ({self.max_calls_per_ticket})"
            )
        if self.ticket_tokens >= self.max_tokens_per_ticket:
            raise TicketBudgetExceededError(
                f"Exceeded max tokens per ticket ({self.max_tokens_per_ticket})"
            )

        targets = self.config.roles.get(role, [])
        if not targets:
            raise AllFallbacksExhaustedError(f"No configured targets for role '{role}'")

        prompt_text = "\n".join(m.get("content", "") for m in messages)
        est_input = estimate_tokens(prompt_text)

        last_err: Exception | None = None
        for round_idx in range(2):
            skipped_for_minute_limit = False
            for idx, target in enumerate(targets):
                pcfg = self.config.providers.get(target.provider)
                if not pcfg:
                    continue
                if not (target.api_key or pcfg.is_configured()):
                    continue
                spec = pcfg.models.get(target.model)
                if not spec:
                    continue

                budget = self.rate_limiter.max_call_budget(spec)
                effective_out = min(max_output_tokens, max(1200, budget - est_input))
                est_total = est_input + effective_out

                fits, reason = self.rate_limiter.can_fit(target.provider, target.model, spec, est_total)
                if not fits and ("RPM" in reason or "TPM" in reason):
                    wait_s = self.rate_limiter.seconds_until_minute_reset()
                    if wait_s <= 5.0:
                        self.sleep_fn(wait_s + 0.1)
                        fits, reason = self.rate_limiter.can_fit(target.provider, target.model, spec, est_total)
                    else:
                        skipped_for_minute_limit = True

                if not fits:
                    logger.info("Rate limiter skipping %s/%s: %s", target.provider, target.model, reason)
                    if self.db:
                        self.db.log_limit_usage(
                            target.provider, target.model, utc_now_iso(), "minute", 0, 0, True
                        )
                    continue

                t0 = time.monotonic()
                was_fallback = idx > 0
                try:
                    if pcfg.type == "local_llama_cpp":
                        content, in_tok, out_tok = self._call_local_llama_cpp(
                            pcfg, messages, effective_out
                        )
                    else:
                        content, in_tok, out_tok = self._call_openai_compatible(
                            pcfg, target, messages, effective_out
                        )
                    latency_ms = int((time.monotonic() - t0) * 1000)
                    self.rate_limiter.record(target.provider, target.model, in_tok + out_tok)
                    self.ticket_calls += 1
                    self.ticket_tokens += in_tok + out_tok

                    if self.db:
                        self.db.log_llm_call(
                            run_id=run_id,
                            role=role,
                            provider=target.provider,
                            model=target.model,
                            input_tokens=in_tok,
                            output_tokens=out_tok,
                            latency_ms=latency_ms,
                            status="ok",
                            was_fallback=was_fallback,
                        )
                        self.db.log_limit_usage(
                            target.provider, target.model, utc_now_iso(), "minute", 1, in_tok + out_tok, False
                        )

                    return LLMResult(
                        content=content,
                        provider=target.provider,
                        model=target.model,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        latency_ms=latency_ms,
                        was_fallback=was_fallback,
                    )
                except Exception as exc:
                    latency_ms = int((time.monotonic() - t0) * 1000)
                    last_err = exc
                    logger.warning("LLM call failed on %s/%s: %s", target.provider, target.model, exc)
                    if self.db:
                        self.db.log_llm_call(
                            run_id=run_id,
                            role=role,
                            provider=target.provider,
                            model=target.model,
                            input_tokens=est_input,
                            output_tokens=0,
                            latency_ms=latency_ms,
                            status="error",
                            was_fallback=was_fallback,
                        )

            if round_idx == 0 and skipped_for_minute_limit:
                wait_s = min(61.0, self.rate_limiter.seconds_until_minute_reset() + 0.5)
                logger.info("All targets hit minute limit; sleeping %.1fs for window reset", wait_s)
                self.sleep_fn(wait_s)
                continue
            break

        raise AllFallbacksExhaustedError(
            f"All fallbacks exhausted for role '{role}': {last_err}"
        )

    def complete_json(
        self,
        role: str,
        system_prompt: str,
        user_prompt: str,
        schema_model: type[T],
        run_id: str = "manual",
        max_output_tokens: int = 1200,
    ) -> tuple[T, LLMResult]:
        """Call LLM and validate JSON output with Pydantic; retry once on invalid output."""
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        last_error: str = ""
        for attempt in range(3):
            call_messages = list(messages)
            if attempt >= 1:
                call_messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Previous output was invalid/truncated JSON ({last_error}). "
                            "Return ONLY valid, compact JSON matching the schema with no truncation."
                        ),
                    }
                )
            result = self.complete(
                role=role,
                messages=call_messages,
                run_id=run_id,
                max_output_tokens=max_output_tokens,
            )
            raw = (result.content or "").strip()
            if raw.startswith("```"):
                raw = raw.strip("`")
                if raw.startswith("json"):
                    raw = raw[4:].strip()
            if raw and not raw.startswith("{"):
                start_idx = raw.find("{")
                end_idx = raw.rfind("}")
                if start_idx != -1 and end_idx > start_idx:
                    raw = raw[start_idx : end_idx + 1]
            try:
                parsed = schema_model.model_validate_json(raw)
                return parsed, result
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                last_error = str(exc)[:200]
                logger.warning("JSON validation failed (attempt %d): %s", attempt + 1, last_error)
                targets = self.config.roles.get(role, [])
                if len(targets) > 1:
                    self.config.roles[role] = [*targets[1:], targets[0]]

        raise ValueError(f"Model output failed Pydantic validation after retry: {last_error}")
