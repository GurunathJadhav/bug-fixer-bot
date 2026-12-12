"""Startup healthcheck verifying LLM providers, Jira, GitHub, Turso, and Tesseract."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

import httpx

from bot.config import BotConfig
from bot.db import Database
from bot.jira_client import JiraClient
from bot.llm import LLMClient
from bot.ocr import is_tesseract_installed


@dataclass
class CheckResult:
    name: str
    status: str  # "pass" | "fail" | "skip"
    detail: str


def run_healthcheck(config: BotConfig, db: Database) -> list[CheckResult]:
    results: list[CheckResult] = []
    llm = LLMClient(config=config, db=db)

    # 1. Groq: list models and tiny completion on analyzer model
    groq_cfg = config.providers.get("groq")
    if groq_cfg and groq_cfg.is_configured():
        try:
            verified = llm.verify_models()
            groq_models = verified.get("groq", set())
            analyzer_targets = [t for t in config.roles.get("analyzer", []) if t.provider == "groq"]
            if not analyzer_targets:
                results.append(CheckResult("groq", "fail", "No verified groq analyzer model"))
            else:
                res = llm.complete(
                    role="analyzer",
                    messages=[{"role": "user", "content": 'Reply with JSON: {"ok": true}'}],
                    run_id="healthcheck",
                    max_output_tokens=32,
                )
                results.append(
                    CheckResult(
                        "groq",
                        "pass",
                        f"{len(groq_models)} models listed; {res.model} responded in {res.latency_ms}ms",
                    )
                )
        except Exception as exc:
            results.append(CheckResult("groq", "fail", str(exc)))
    else:
        results.append(CheckResult("groq", "fail", "GROQ_API_KEY not configured"))

    # 2. Cloudflare Workers AI: tiny completion (skip if not configured)
    cf_cfg = config.providers.get("cloudflare_workers_ai")
    if cf_cfg and cf_cfg.is_configured():
        try:
            base_url = cf_cfg.resolve_base_url()
            api_key = cf_cfg.resolve_api_key()
            first_model = next(iter(cf_cfg.models.keys()))
            resp = httpx.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": first_model,
                    "messages": [{"role": "user", "content": "Say ok"}],
                    "max_tokens": 16,
                },
                timeout=20.0,
            )
            resp.raise_for_status()
            results.append(CheckResult("cloudflare_workers_ai", "pass", f"{first_model} OK"))
        except Exception as exc:
            results.append(CheckResult("cloudflare_workers_ai", "fail", str(exc)))
    else:
        results.append(CheckResult("cloudflare_workers_ai", "skip", "Not configured"))

    # 3. Local model: if LOCAL_GGUF_PATH is set
    gguf_path = os.getenv("LOCAL_GGUF_PATH", "").strip()
    if gguf_path:
        try:
            from llama_cpp import Llama  # type: ignore

            t0 = time.monotonic()
            model = Llama(model_path=gguf_path, n_ctx=2048, verbose=False)
            out = model.create_chat_completion(
                messages=[{"role": "user", "content": 'Return JSON {"ok": true}'}],
                max_tokens=32,
            )
            elapsed = round(time.monotonic() - t0, 2)
            toks = out.get("usage", {}).get("completion_tokens", 0)
            results.append(CheckResult("local_llama_cpp", "pass", f"{toks} tokens in {elapsed}s"))
        except Exception as exc:
            results.append(CheckResult("local_llama_cpp", "fail", str(exc)))
    else:
        results.append(CheckResult("local_llama_cpp", "skip", "LOCAL_GGUF_PATH not set"))

    # 4. Jira: /myself and read access
    if os.getenv("JIRA_BASE_URL") and os.getenv("JIRA_TOKEN"):
        try:
            jira = JiraClient()
            me = jira.myself()
            bot_id = os.getenv("BOT_ACCOUNT_ID") or me.get("accountId", "")
            jira.poll_next_ticket(bot_id)
            results.append(CheckResult("jira", "pass", f"Authenticated as {me.get('displayName', bot_id)}"))
        except Exception as exc:
            results.append(CheckResult("jira", "fail", str(exc)))
    else:
        results.append(CheckResult("jira", "fail", "JIRA_BASE_URL or JIRA_TOKEN missing"))

    # 5. GitHub: read target repo & confirm token permissions
    gh_token = os.getenv("GH_TOKEN", "").strip()
    real_apps = [a for a in config.apps.values() if a.repo != "owner/sample-api"]
    target_apps = real_apps or list(config.apps.values())
    if gh_token and target_apps:
        try:
            first_app = target_apps[0]
            resp = httpx.get(
                f"https://api.github.com/repos/{first_app.repo}",
                headers={
                    "Authorization": f"Bearer {gh_token}",
                    "Accept": "application/vnd.github+json",
                },
                timeout=15.0,
            )
            resp.raise_for_status()
            perms = resp.json().get("permissions", {})
            if not perms.get("push", False):
                results.append(CheckResult("github", "fail", f"Token lacks push/branch permission on {first_app.repo}"))
            else:
                results.append(CheckResult("github", "pass", f"Repo {first_app.repo} accessible"))
        except Exception as exc:
            results.append(CheckResult("github", "fail", str(exc)))
    else:
        results.append(CheckResult("github", "fail", "GH_TOKEN missing or no apps configured"))

    # 6. Turso / DB: write and read test row
    try:
        db.init_schema()
        db.log_event("healthcheck", None, "healthcheck_probe")
        rows = db.execute("SELECT id, type FROM events WHERE type = 'healthcheck' ORDER BY id DESC LIMIT 1")
        if rows:
            results.append(CheckResult("database", "pass", "Turso" if db.use_turso else "SQLite OK"))
        else:
            results.append(CheckResult("database", "fail", "Could not read back healthcheck row"))
    except Exception as exc:
        results.append(CheckResult("database", "fail", str(exc)))

    # 7. Tesseract
    if is_tesseract_installed():
        results.append(CheckResult("tesseract", "pass", "tesseract installed"))
    else:
        results.append(CheckResult("tesseract", "fail", "tesseract not found in PATH"))

    for r in results:
        db.log_event("healthcheck", None, f"{r.name}={r.status}: {r.detail}")

    return results
