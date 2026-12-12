"""YAML configuration loader and Pydantic schemas (no hard-coded model names)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class AppConfig(BaseModel):
    repo: str
    base_branch: str = "develop"
    install_command: str = "pip install -r requirements.txt"
    test_command: str = "pytest -q"
    protected_paths: list[str] = Field(default_factory=list)
    allowed_paths: list[str] = Field(default_factory=list)


class ModelSpec(BaseModel):
    context_window: int = 8192
    rpm: int = 30
    rpd: int = 1000
    tpm: int = 8000
    tpd: int = 200000
    supports_images: bool = False


class ProviderConfig(BaseModel):
    type: str = "openai_compatible"
    base_url: str | None = None
    base_url_template: str | None = None
    account_id_env: str | None = None
    api_key_env: str | None = None
    gguf_path_env: str | None = None
    models: dict[str, ModelSpec] = Field(default_factory=dict)

    def resolve_base_url(self) -> str | None:
        if self.base_url:
            return self.base_url.rstrip("/")
        if self.base_url_template and self.account_id_env:
            account_id = os.getenv(self.account_id_env, "").strip()
            if account_id:
                return self.base_url_template.format(account_id=account_id).rstrip("/")
        return None

    def resolve_api_key(self) -> str | None:
        if not self.api_key_env:
            return None
        val = os.getenv(self.api_key_env, "").strip()
        return val or None

    def is_configured(self) -> bool:
        if self.type == "local_llama_cpp":
            return bool(self.gguf_path_env and os.getenv(self.gguf_path_env, "").strip())
        return bool(self.resolve_base_url() and self.resolve_api_key())


class RoleTarget(BaseModel):
    provider: str
    model: str
    reasoning_effort: str | None = None
    api_key: str | None = None


class BotConfig(BaseModel):
    apps: dict[str, AppConfig]
    providers: dict[str, ProviderConfig]
    roles: dict[str, list[RoleTarget]]

    def resolve_app(self, application_name: str) -> AppConfig | None:
        if not application_name:
            return None
        key = application_name.strip().lower()
        for name, cfg in self.apps.items():
            if name.strip().lower() == key:
                return cfg
        return None


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Missing config file: {path}")
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise TypeError(f"Config file {path} must contain a YAML mapping")
    return data


def load_config(config_dir: Path | str = ".") -> BotConfig:
    root = Path(config_dir)
    apps_raw = _read_yaml(root / "apps.yaml").get("apps", {})
    providers_raw = _read_yaml(root / "providers.yaml").get("providers", {})
    roles_raw = _read_yaml(root / "roles.yaml").get("roles", {})

    return BotConfig(
        apps={k: AppConfig(**v) for k, v in apps_raw.items()},
        providers={k: ProviderConfig(**v) for k, v in providers_raw.items()},
        roles={
            role: [RoleTarget(**item) for item in items]
            for role, items in roles_raw.items()
        },
    )


def get_runtime_settings() -> dict[str, Any]:
    return {
        "dry_run": os.getenv("DRY_RUN", "true").strip().lower() not in {"false", "0", "no"},
        "max_llm_calls": int(os.getenv("MAX_LLM_CALLS_PER_TICKET", "20")),
        "max_tokens_per_ticket": int(os.getenv("MAX_TOKENS_PER_TICKET", "60000")),
        "max_run_seconds": int(os.getenv("MAX_RUN_SECONDS", "1500")),
        "analyzer_min_confidence": float(os.getenv("ANALYZER_MIN_CONFIDENCE", "0.6")),
        "enable_injection_screen": os.getenv("ENABLE_INJECTION_SCREEN", "false").strip().lower()
        in {"true", "1", "yes"},
    }
