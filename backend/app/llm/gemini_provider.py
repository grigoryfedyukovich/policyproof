from __future__ import annotations

import json
import time
import uuid
from types import SimpleNamespace
from typing import Any, TypeVar

from pydantic import BaseModel

from app.llm.cache import CachingStructuredOutputProvider
from app.llm.config import LLMConfigurationError, LLMSettings
from app.llm.provider import ProviderCallError, ProviderResult, StructuredOutputProvider

T = TypeVar("T", bound=BaseModel)


def _failure_reason(error: Exception) -> str:
    message = str(error).casefold()
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    if status in {401, 403} or "api key" in message or "permission" in message or "unauthenticated" in message:
        return "authentication"
    if status == 429 or "rate limit" in message or "quota" in message or "resource_exhausted" in message:
        return "rate_limit"
    if status == 400 or "invalid" in message:
        return "gateway_request"
    if "json" in message or "schema" in message or "parse" in message:
        return "invalid_model_response"
    return "model_unavailable"


def _is_transient(error: Exception) -> bool:
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    if status in {408, 409, 429}:
        return True
    if isinstance(status, int) and status >= 500:
        return True
    message = str(error).casefold()
    if "resource_exhausted" in message or "unavailable" in message or "timeout" in message:
        return True
    return isinstance(error, (TimeoutError, ConnectionError, OSError))


def _build_generate_config(
    *,
    schema: type[BaseModel] | None,
    max_output_tokens: int,
    timeout_seconds: float | None,
) -> Any:
    """Build GenerateContentConfig with schema-constrained JSON + timeout."""
    from google.genai import types

    kwargs: dict[str, Any] = {
        "response_mime_type": "application/json",
        "max_output_tokens": max_output_tokens,
    }
    # Native structured-output field (Pydantic model or Schema). Do NOT use
    # response_json_schema here — response_schema is the supported path.
    if schema is not None:
        kwargs["response_schema"] = schema
    if timeout_seconds is not None and timeout_seconds > 0:
        # HttpOptions.timeout is milliseconds.
        kwargs["http_options"] = types.HttpOptions(timeout=int(timeout_seconds * 1000))
    return types.GenerateContentConfig(**kwargs)


def _usage_from_response(response: object) -> dict[str, Any] | None:
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return None
    return {
        "prompt_tokens": getattr(meta, "prompt_token_count", None),
        "completion_tokens": getattr(meta, "candidates_token_count", None),
        "total_tokens": getattr(meta, "total_token_count", None),
    }


class GeminiStructuredProvider:
    """Google Gemini structured-output provider via ``google-genai``.

    Uses schema-constrained generation (``response_mime_type=application/json``
    + ``response_schema=<Pydantic model>``). Does not require the OpenAI package.
    """

    provider_name = "gemini"

    def __init__(
        self,
        *,
        client: Any,
        model_name: str,
        max_attempts: int = 2,
        timeout_seconds: float = 180.0,
        sleep: Any = time.sleep,
    ) -> None:
        if max_attempts not in {1, 2}:
            raise ValueError("max_attempts must be 1 or 2")
        self.client = client
        self.model_name = model_name
        self.max_attempts = max_attempts
        self.timeout_seconds = timeout_seconds
        self._sleep = sleep

    def generate(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        request_id = str(uuid.uuid4())
        started = time.perf_counter()
        last_error: Exception | None = None
        user_text = json.dumps(payload, ensure_ascii=False)
        contents = f"{system_prompt}\n\nINPUT:\n{user_text}"
        config = _build_generate_config(
            schema=schema,
            max_output_tokens=max_output_tokens,
            timeout_seconds=self.timeout_seconds,
        )

        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self.client.models.generate_content(
                    model=self.model_name,
                    contents=contents,
                    config=config,
                )
                parsed_obj = getattr(response, "parsed", None)
                if isinstance(parsed_obj, schema):
                    parsed = parsed_obj
                elif parsed_obj is not None:
                    parsed = schema.model_validate(parsed_obj)
                else:
                    text = getattr(response, "text", None)
                    if not isinstance(text, str) or not text.strip():
                        raise ValueError("Gemini returned empty structured output")
                    parsed = schema.model_validate_json(text)
                latency_ms = int((time.perf_counter() - started) * 1_000)
                return ProviderResult(
                    parsed=parsed,
                    provider=self.provider_name,
                    model_name=self.model_name,
                    response_id=None,
                    request_id=request_id,
                    usage=_usage_from_response(response),
                    metadata={
                        "api_mode": "generate_content",
                        "schema_constrained": True,
                        "attempts": attempt,
                        "latency_ms": latency_ms,
                        "cache_hit": False,
                    },
                )
            except (MemoryError, RecursionError):
                raise
            except Exception as error:
                last_error = error
                if attempt >= self.max_attempts or not _is_transient(error):
                    break
                self._sleep(0.5 * (2 ** (attempt - 1)))

        assert last_error is not None
        reason = _failure_reason(last_error)
        raise ProviderCallError(
            f"structured-output provider failed: {reason}",
            reason=reason,
            retryable=_is_transient(last_error),
        ) from last_error


class GeminiRawClient:
    """Bench-facing Gemini client used by ``arc_bench._raw_call``.

    Primary API is :meth:`generate_structured` (schema-constrained). The
    ``chat.completions.create`` shim exists only so any residual OpenAI-shaped
    call site still works; it forwards schema when provided.
    """

    def __init__(self, *, api_key: str, timeout_seconds: float = 180.0) -> None:
        try:
            from google import genai
            from google.genai import types
        except ImportError as error:
            raise LLMConfigurationError(
                "the optional google-genai SDK is not installed; install policyproof[gemini]"
            ) from error
        self._timeout_seconds = timeout_seconds
        http_options = None
        if timeout_seconds > 0:
            http_options = types.HttpOptions(timeout=int(timeout_seconds * 1000))
        self._client = genai.Client(api_key=api_key, http_options=http_options)
        self.chat = SimpleNamespace(completions=self)

    def generate_structured(
        self,
        *,
        model: str,
        contents: str,
        schema: type[BaseModel] | None = None,
        timeout: float | None = None,
        max_output_tokens: int = 8192,
    ) -> SimpleNamespace:
        """Schema-constrained Gemini call; returns an OpenAI-ish response object."""
        effective_timeout = self._timeout_seconds if timeout is None else timeout
        config = _build_generate_config(
            schema=schema,
            max_output_tokens=max_output_tokens,
            timeout_seconds=effective_timeout,
        )
        response = self._client.models.generate_content(
            model=model,
            contents=contents,
            config=config,
        )
        text = getattr(response, "text", None) or ""
        usage_dict = _usage_from_response(response) or {}
        usage = SimpleNamespace(
            prompt_tokens=usage_dict.get("prompt_tokens") or 0,
            completion_tokens=usage_dict.get("completion_tokens") or 0,
            total_tokens=usage_dict.get("total_tokens") or 0,
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
            usage=usage,
            model=model,
            schema_constrained=schema is not None,
            parsed=getattr(response, "parsed", None),
        )

    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        response_format: dict[str, Any] | None = None,
        timeout: float | None = None,
        response_schema: type[BaseModel] | None = None,
        **_kwargs: Any,
    ) -> SimpleNamespace:
        """Compatibility shim; the bench should call generate_structured."""
        del response_format
        parts: list[str] = []
        for msg in messages:
            content = msg.get("content", "")
            if isinstance(content, str):
                parts.append(content)
        combined = "\n\n".join(parts)
        return self.generate_structured(
            model=model,
            contents=combined,
            schema=response_schema,
            timeout=timeout,
        )


def create_gemini_provider(
    settings: LLMSettings,
    *,
    client: Any | None = None,
) -> StructuredOutputProvider:
    if settings.provider != "gemini":
        raise LLMConfigurationError("Gemini provider creation requires provider=gemini")

    resolved_client = client
    if resolved_client is None:
        try:
            from google import genai
            from google.genai import types
        except ImportError as error:
            raise LLMConfigurationError(
                "the optional google-genai SDK is not installed; install policyproof[gemini]"
            ) from error
        http_options = None
        if settings.timeout_seconds > 0:
            http_options = types.HttpOptions(timeout=int(settings.timeout_seconds * 1000))
        resolved_client = genai.Client(api_key=settings.api_key_value, http_options=http_options)

    provider: StructuredOutputProvider = GeminiStructuredProvider(
        client=resolved_client,
        model_name=settings.model,
        max_attempts=settings.max_attempts,
        timeout_seconds=settings.timeout_seconds,
    )
    if settings.cache_enabled:
        provider = CachingStructuredOutputProvider(
            provider,
            max_entries=settings.cache_max_entries,
            ttl_seconds=settings.cache_ttl_seconds,
        )
    return provider
