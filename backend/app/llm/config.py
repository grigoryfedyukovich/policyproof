from __future__ import annotations

import os
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

_HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&\'*+.^_`|~-]+$")


class LLMConfigurationError(RuntimeError):
    """Stable configuration failure for optional live LLM access."""


class LLMSettings(BaseModel):
    """Environment-backed settings for the live structured-output provider.

    Live access is deliberately opt-in. Merely having an API key in the process
    environment does not enable outbound model calls; deployments must also set
    ``POLICYPROOF_LLM_PROVIDER=openai``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Literal["disabled", "openai"] = "disabled"
    api_key: SecretStr | None = None
    model: str = "gpt-5.6"
    base_url: str | None = None
    api_key_header: str | None = None
    api_mode: Literal["responses", "chat_completions"] = "responses"
    timeout_seconds: float = Field(default=12.0, gt=0, le=300)
    max_attempts: int = Field(default=2, ge=1, le=2)
    reasoning_effort: Literal["minimal", "low", "medium", "high"] = "low"
    cache_enabled: bool = True
    cache_max_entries: int = Field(default=512, ge=1, le=10_000)
    cache_ttl_seconds: int = Field(default=86_400, ge=1, le=2_592_000)

    @classmethod
    def from_env(cls) -> LLMSettings:
        return cls(
            provider=os.getenv("POLICYPROOF_LLM_PROVIDER", "disabled").strip().casefold(),
            api_key=(SecretStr(value) if (value := os.getenv("OPENAI_API_KEY")) else None),
            model=os.getenv("OPENAI_MODEL", "gpt-5.6").strip(),
            base_url=os.getenv("OPENAI_BASE_URL") or None,
            api_key_header=os.getenv("OPENAI_API_KEY_HEADER") or None,
            api_mode=os.getenv("OPENAI_API_MODE", "responses").strip().casefold(),
            timeout_seconds=float(os.getenv("OPENAI_TIMEOUT_SECONDS", "12")),
            max_attempts=int(os.getenv("OPENAI_MAX_ATTEMPTS", "2")),
            reasoning_effort=os.getenv("OPENAI_REASONING_EFFORT", "low").strip().casefold(),
            cache_enabled=os.getenv("POLICYPROOF_LLM_CACHE_ENABLED", "true").strip().casefold()
            in {"1", "true", "yes", "on"},
            cache_max_entries=int(os.getenv("POLICYPROOF_LLM_CACHE_MAX_ENTRIES", "512")),
            cache_ttl_seconds=int(os.getenv("POLICYPROOF_LLM_CACHE_TTL_SECONDS", "86400")),
        )

    @property
    def enabled(self) -> bool:
        return self.provider != "disabled"

    @property
    def api_key_value(self) -> str:
        if self.api_key is None:
            raise LLMConfigurationError("OPENAI_API_KEY is required for the OpenAI provider")
        return self.api_key.get_secret_value()

    @model_validator(mode="after")
    def validate_live_configuration(self) -> LLMSettings:
        if not self.model:
            raise ValueError("OPENAI_MODEL must not be blank")
        if self.base_url is not None and not self.base_url.startswith(("https://", "http://")):
            raise ValueError("OPENAI_BASE_URL must use http:// or https://")
        if self.api_key_header is not None and not _HEADER_NAME.fullmatch(
            self.api_key_header
        ):
            raise ValueError("OPENAI_API_KEY_HEADER must be a valid HTTP header name")
        if self.provider == "openai" and self.api_key is None:
            raise ValueError("OPENAI_API_KEY is required when POLICYPROOF_LLM_PROVIDER=openai")
        return self
