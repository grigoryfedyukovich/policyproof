from __future__ import annotations

import os
from typing import Literal

from pydantic import BaseModel, Field, SecretStr


class LLMSettings(BaseModel):
    enabled: bool = False
    provider: Literal["openai"] = "openai"
    api_key: SecretStr | None = None
    model: str = "gpt-5.6"
    api_mode: Literal["responses", "chat_completions"] = "responses"
    base_url: str | None = None
    api_key_header: str | None = None
    reasoning_effort: str = "low"
    max_attempts: int = Field(default=3, ge=1, le=5)
    retry_base_seconds: float = Field(default=0.25, ge=0, le=10)
    cache_enabled: bool = True
    cache_ttl_seconds: int = Field(default=900, ge=1, le=86_400)
    cache_max_entries: int = Field(default=256, ge=1, le=10_000)

    @classmethod
    def from_env(cls) -> LLMSettings:
        provider = os.getenv("POLICYPROOF_LLM_PROVIDER", "").strip().casefold()
        if provider not in {"", "disabled", "none", "openai"}:
            raise ValueError(f"unsupported POLICYPROOF_LLM_PROVIDER: {provider}")
        key = os.getenv("OPENAI_API_KEY")
        enabled = provider == "openai" and bool(key)
        return cls(
            enabled=enabled,
            provider="openai",
            api_key=None if key is None else SecretStr(key),
            model=os.getenv("OPENAI_MODEL", "gpt-5.6"),
            api_mode=os.getenv("POLICYPROOF_LLM_API_MODE", "responses").casefold(),
            base_url=os.getenv("OPENAI_BASE_URL") or None,
            api_key_header=os.getenv("POLICYPROOF_LLM_API_KEY_HEADER") or None,
            reasoning_effort=os.getenv("POLICYPROOF_LLM_REASONING_EFFORT", "low"),
            max_attempts=int(os.getenv("POLICYPROOF_LLM_MAX_ATTEMPTS", "3")),
            retry_base_seconds=float(
                os.getenv("POLICYPROOF_LLM_RETRY_BASE_SECONDS", "0.25")
            ),
            cache_enabled=os.getenv("POLICYPROOF_LLM_CACHE_ENABLED", "true").casefold()
            not in {"0", "false", "no", "off"},
            cache_ttl_seconds=int(os.getenv("POLICYPROOF_LLM_CACHE_TTL_SECONDS", "900")),
            cache_max_entries=int(os.getenv("POLICYPROOF_LLM_CACHE_MAX_ENTRIES", "256")),
        )
