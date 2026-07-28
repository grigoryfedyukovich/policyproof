from __future__ import annotations

from typing import Any

from app.llm.cache import CachingStructuredOutputProvider
from app.llm.config import DEFAULT_OLLAMA_BASE_URL, LLMConfigurationError, LLMSettings
from app.llm.openai_provider import OpenAIAPIKeyStructuredProvider
from app.llm.provider import StructuredOutputProvider


class OllamaStructuredProvider(OpenAIAPIKeyStructuredProvider):
    """Local Ollama structured-output provider.

    Ollama exposes an OpenAI-compatible surface at ``/v1`` (chat completions
    only; it does not implement the Responses API), so this reuses the exact
    same typed-parsing, retry, and metadata transport as the OpenAI provider
    and only overrides provider identity for status reporting and caching.
    """

    provider_name = "ollama"


def create_ollama_provider(
    settings: LLMSettings,
    *,
    client: Any | None = None,
) -> StructuredOutputProvider:
    if settings.provider != "ollama":
        raise LLMConfigurationError("Ollama provider creation requires provider=ollama")

    resolved_client = client
    if resolved_client is None:
        try:
            from openai import OpenAI
        except ImportError as error:
            raise LLMConfigurationError(
                "the optional OpenAI SDK is not installed; install policyproof[llm]"
            ) from error

        resolved_client = OpenAI(
            api_key=settings.api_key_value,
            base_url=settings.base_url or DEFAULT_OLLAMA_BASE_URL,
            timeout=settings.timeout_seconds,
            max_retries=0,
        )

    provider: StructuredOutputProvider = OllamaStructuredProvider(
        client=resolved_client,
        model_name=settings.model,
        api_mode=settings.api_mode,
        reasoning_effort=settings.reasoning_effort,
        max_attempts=settings.max_attempts,
        api_key_header=settings.api_key_header,
    )
    if settings.cache_enabled:
        provider = CachingStructuredOutputProvider(
            provider,
            max_entries=settings.cache_max_entries,
            ttl_seconds=settings.cache_ttl_seconds,
        )
    return provider
