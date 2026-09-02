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
# Ollama's own default sampling (~0.8 temperature) is non-reproducible run to
# run, which breaks bench diffing and cache hits alike; 0.0/0.1 are simply
# "as deterministic as this knob gets" rather than a claim about output
# quality. DEFAULT_OLLAMA_NUM_PREDICT is a generous-but-bounded ceiling on
# response length -- see app.llm.ollama_provider for why an *unset* cap is
# not the same as "unlimited" here (this SDK's max_completion_tokens field
# name is silently ignored by Ollama's /v1 compat layer).
DEFAULT_OLLAMA_TEMPERATURE = 0.0
DEFAULT_OLLAMA_TOP_P = 0.1
DEFAULT_OLLAMA_NUM_PREDICT = 4096
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_VERTEX_LOCATION = "global"


def _env_flag(name: str) -> bool:
    """True for the usual truthy spellings of a boolean env var."""
    return os.getenv(name, "").strip().casefold() in {"1", "true", "yes", "on"}


class LLMSettings(BaseModel):
    """Environment-backed settings for the live structured-output provider.

    Live access is deliberately opt-in. Merely having an API key in the process
    environment does not enable outbound model calls; deployments must also set
    ``POLICYPROOF_LLM_PROVIDER`` to one of ``openai``, ``ollama``, or ``gemini``.

    - ``openai`` — OpenAI or any OpenAI-compatible cloud gateway (requires ``openai`` package)
    - ``ollama`` — local Ollama via its OpenAI-compatible ``/v1`` surface (requires ``openai`` package)
    - ``gemini`` — Google Gemini via ``google-genai`` (does **not** require ``openai``);
      either the Gemini API with ``GEMINI_API_KEY``/``GOOGLE_API_KEY``, or Vertex AI with
      Application Default Credentials when ``GOOGLE_GENAI_USE_VERTEXAI=1`` (no API key;
      requires ``GOOGLE_CLOUD_PROJECT``, optional ``GOOGLE_CLOUD_LOCATION``)
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Literal["disabled", "openai", "ollama", "gemini"] = "disabled"
    api_key: SecretStr | None = None
    vertex_ai: bool = False
    vertex_project: str | None = None
    vertex_location: str | None = None
    model: str = "gpt-5.6"
    base_url: str | None = None
    api_key_header: str | None = None
    api_mode: Literal["responses", "chat_completions"] = "responses"
    timeout_seconds: float = Field(default=180.0, gt=0, le=600)
    max_attempts: int = Field(default=2, ge=1, le=2)
    # Sampling/length knobs -- currently only read for provider=="ollama"
    # (see app.llm.ollama_provider). None elsewhere: the OpenAI-cloud and
    # Gemini paths have their own, provider-appropriate defaults and must
    # not have temperature forced onto them (reasoning models reject it).
    temperature: float | None = None
    top_p: float | None = None
    num_predict: int | None = None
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
        vertex_ai = False
        vertex_project: str | None = None
        vertex_location: str | None = None
        temperature: float | None = None
        top_p: float | None = None
        num_predict: int | None = None
        if provider == "ollama":
            api_key = SecretStr(os.getenv("OLLAMA_API_KEY", DEFAULT_OLLAMA_API_KEY))
            model = os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL).strip()
            base_url: str | None = os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_BASE_URL)
            default_api_mode = "chat_completions"
            temperature = float(os.getenv("OLLAMA_TEMPERATURE", str(DEFAULT_OLLAMA_TEMPERATURE)))
            top_p = float(os.getenv("OLLAMA_TOP_P", str(DEFAULT_OLLAMA_TOP_P)))
            num_predict = int(os.getenv("OLLAMA_NUM_PREDICT", str(DEFAULT_OLLAMA_NUM_PREDICT)))
        elif provider == "gemini":
            # Vertex AI mode authenticates with Application Default Credentials
            # (gcloud auth application-default login), so no API key is read or
            # required -- and any key that happens to be in the environment is
            # deliberately ignored rather than silently switching auth modes.
            vertex_ai = _env_flag("GOOGLE_GENAI_USE_VERTEXAI")
            if vertex_ai:
                api_key = None
                vertex_project = (
                    os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GCLOUD_PROJECT") or None
                )
                vertex_location = (
                    os.getenv("GOOGLE_CLOUD_LOCATION") or DEFAULT_VERTEX_LOCATION
                )
            else:
                api_key = (
                    SecretStr(value)
                    if (value := os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
                    else None
                )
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
            vertex_ai=vertex_ai,
            vertex_project=vertex_project,
            vertex_location=vertex_location,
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
            temperature=temperature,
            top_p=top_p,
            num_predict=num_predict,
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
            if self.vertex_ai:
                # ADC supplies credentials at call time; there is no key to hand out.
                return ""
            raise LLMConfigurationError(
                "GEMINI_API_KEY (or GOOGLE_API_KEY) is required for the Gemini provider "
                "unless GOOGLE_GENAI_USE_VERTEXAI=1"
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
        if self.provider == "gemini" and self.api_key is None and not self.vertex_ai:
            raise ValueError(
                "GEMINI_API_KEY (or GOOGLE_API_KEY) is required when "
                "POLICYPROOF_LLM_PROVIDER=gemini unless GOOGLE_GENAI_USE_VERTEXAI=1"
            )
        if self.vertex_ai and not self.vertex_project:
            raise ValueError(
                "GOOGLE_CLOUD_PROJECT (or GCLOUD_PROJECT) is required when "
                "GOOGLE_GENAI_USE_VERTEXAI=1"
            )
        return self
