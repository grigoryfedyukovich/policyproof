from __future__ import annotations

from typing import Any

from app.llm.config import LLMSettings
from app.llm.provider import OpenAIResponsesStructuredProvider, StructuredOutputProvider


def create_structured_output_provider_from_env() -> StructuredOutputProvider | None:
    settings = LLMSettings.from_env()
    if not settings.enabled or settings.api_key is None:
        return None

    try:
        from openai import OpenAI
    except ImportError as error:
        raise RuntimeError(
            "live LLM support requires the optional dependency: pip install -e '.[llm]'"
        ) from error

    client_kwargs: dict[str, Any] = {"api_key": settings.api_key.get_secret_value()}
    if settings.base_url is not None:
        client_kwargs["base_url"] = settings.base_url
    if settings.api_key_header:
        client_kwargs["default_headers"] = {
            settings.api_key_header: settings.api_key.get_secret_value()
        }

    provider = OpenAIResponsesStructuredProvider(
        client=OpenAI(**client_kwargs),
        model_name=settings.model,
        reasoning_effort=settings.reasoning_effort,
    )
    provider.api_mode = settings.api_mode
    return provider
