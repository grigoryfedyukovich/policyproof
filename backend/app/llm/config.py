from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

_HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&\'*+.^_`|~-]+$")


class LLMConfigurationError(RuntimeError):
    """Stable configuration failure for optional live LLM access."""


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_env_file(Path.cwd() / ".env")


def _parse_literal_env[T: str](name: str, default: str, allowed: tuple[T, ...]) -> T:
    """Read an environment variable and validate it against a fixed literal set.

    Raises ``LLMConfigurationError`` with a clear message for unrecognized
    values instead of surfacing an opaque Pydantic ``ValidationError`` from
    deep inside model construction.
    """
    value = os.getenv(name, default).strip().casefold()
    if value not in allowed:
        allowed_display = ", ".join(sorted(allowed))
        raise LLMConfigurationError(f"{name} must be one of {{{allowed_display}}}; got {value!r}")
    return cast(T, value)


DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434/v1"
DEFAULT_OLLAMA_MODEL = "llama3.1"
DEFAULT_OLLAMA_API_KEY = "ollama"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


class LLMSettings(BaseModel):
    """Environment-backed settings for the live structured-output provider.

    Live access is deliberately opt-in. Merely having an API key in the process
    environment does not enable outbound model calls; deployments must also set
    ``POLICYPROOF_LLM_PROVIDER`` to one of ``openai``, ``ollama``, or ``gemini``.

    - ``openai`` — OpenAI or any OpenAI-compatible cloud gateway (requires ``openai`` package)
    - ``ollama`` — local Ollama via its OpenAI-compatible ``/v1`` surface (requires ``openai`` package)
    - ``gemini`` — Google Gemini API via ``google-genai`` (does **not** require ``openai``)
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Literal["disabled", "openai", "ollama", "gemini"] = "disabled"
    api_key: SecretStr | None = None
    model: str = "gpt-5.6"
    base_url: str | None = None
    api_key_header: str | None = None
    api_mode: Literal["responses", "chat_completions"] = "responses"
    timeout_seconds: float = Field(default=180.0, gt=0, le=600)
    max_attempts: int = Field(default=2, ge=1, le=2)
    reasoning_effort: Literal["minimal", "low", "medium", "high"] = "low"
    cache_enabled: bool = True
    cache_max_entries: int = Field(default=512, ge=1, le=10_000)
    cache_ttl_seconds: int = Field(default=86_400, ge=1, le=2_592_000)

    @classmethod
    def from_env(cls) -> LLMSettings:
        provider: Literal["disabled", "openai", "ollama", "gemini"] = _parse_literal_env(
            "POLICYPROOF_LLM_PROVIDER",
            "disabled",
            ("disabled", "openai", "ollama", "gemini"),
        )
        api_key: SecretStr | None
        default_api_mode: Literal["responses", "chat_completions"]
        if provider == "ollama":
            api_key = SecretStr(os.getenv("OLLAMA_API_KEY", DEFAULT_OLLAMA_API_KEY))
            model = os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL).strip()
            base_url: str | None = os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_BASE_URL)
            default_api_mode = "chat_completions"
        elif provider == "gemini":
            api_key = SecretStr(value) if (value := os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")) else None
            model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip()
            base_url = None
            default_api_mode = "chat_completions"
        else:
            api_key = SecretStr(value) if (value := os.getenv("OPENAI_API_KEY")) else None
            model = os.getenv("OPENAI_MODEL", "gpt-5.6").strip()
            base_url = os.getenv("OPENAI_BASE_URL") or None
            default_api_mode = "responses"
        return cls(
            provider=provider,
            api_key=api_key,
            model=model,
            base_url=base_url,
            api_key_header=os.getenv("OPENAI_API_KEY_HEADER") or None,
            api_mode=_parse_literal_env(
                "OPENAI_API_MODE", default_api_mode, ("responses", "chat_completions")
            ),
            timeout_seconds=float(
                os.getenv("GEMINI_TIMEOUT_SECONDS")
                or os.getenv("OPENAI_TIMEOUT_SECONDS")
                or ("180" if provider in {"gemini", "ollama"} else "12")
            ),
            max_attempts=int(os.getenv("OPENAI_MAX_ATTEMPTS", "2")),
            reasoning_effort=_parse_literal_env(
                "OPENAI_REASONING_EFFORT", "low", ("minimal", "low", "medium", "high")
            ),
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
        if self.api_key is not None:
            return self.api_key.get_secret_value()
        if self.provider == "ollama":
            return DEFAULT_OLLAMA_API_KEY
        if self.provider == "gemini":
            raise LLMConfigurationError(
                "GEMINI_API_KEY (or GOOGLE_API_KEY) is required for the Gemini provider"
            )
        raise LLMConfigurationError("OPENAI_API_KEY is required for the OpenAI provider")

    @model_validator(mode="after")
    def validate_live_configuration(self) -> LLMSettings:
        if not self.model:
            raise ValueError("model must not be blank")
        if self.base_url is not None and not self.base_url.startswith(("https://", "http://")):
            raise ValueError("base_url must use http:// or https://")
        if self.api_key_header is not None and not _HEADER_NAME.fullmatch(self.api_key_header):
            raise ValueError("OPENAI_API_KEY_HEADER must be a valid HTTP header name")
        if self.provider == "openai" and self.api_key is None:
            raise ValueError("OPENAI_API_KEY is required when POLICYPROOF_LLM_PROVIDER=openai")
        if self.provider == "gemini" and self.api_key is None:
            raise ValueError(
                "GEMINI_API_KEY (or GOOGLE_API_KEY) is required when POLICYPROOF_LLM_PROVIDER=gemini"
            )
        return self
