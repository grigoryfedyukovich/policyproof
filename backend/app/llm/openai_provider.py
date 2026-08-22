from __future__ import annotations

import json
import time
import uuid
from typing import Any, TypeVar, cast

from pydantic import BaseModel

from app.llm.cache import CachingStructuredOutputProvider
from app.llm.config import LLMConfigurationError, LLMSettings
from app.llm.provider import ProviderCallError, ProviderResult, StructuredOutputProvider

T = TypeVar("T", bound=BaseModel)


def _usage_payload(value: object) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, BaseModel):
        return cast(dict[str, Any], value.model_dump(mode="json"))
    if isinstance(value, dict):
        return cast(dict[str, Any], value)
    if hasattr(value, "model_dump"):
        dumped = cast(Any, value).model_dump()
        return dumped if isinstance(dumped, dict) else None
    if hasattr(value, "_asdict"):
        dumped = cast(Any, value)._asdict()
        return dict(dumped) if isinstance(dumped, dict) else None
    return None


def _failure_reason(error: Exception) -> str:
    status = getattr(error, "status_code", None)
    message = str(error).casefold()
    if status in {401, 403} or "authentication" in message or "api key" in message:
        return "authentication"
    if status == 429 or "rate limit" in message or "quota" in message:
        return "rate_limit"
    if status == 400 or "invalid_request" in message or "unsupported parameter" in message:
        return "gateway_request"
    if "validation" in message or "json" in message or "schema" in message:
        return "invalid_model_response"
    return "model_unavailable"


def _is_transient(error: Exception) -> bool:
    status = getattr(error, "status_code", None)
    if status in {408, 409, 429}:
        return True
    if isinstance(status, int) and status >= 500:
        return True
    return isinstance(error, (TimeoutError, ConnectionError, OSError))


def _is_gateway_request_error(error: Exception) -> bool:
    status = getattr(error, "status_code", None)
    message = str(error).casefold()
    return status == 400 or "invalid_request" in message or "unsupported parameter" in message


class OpenAIAPIKeyStructuredProvider:
    """OpenAI-compatible API-key provider adapted from ScheduleProof's transport.

    The provider performs typed Pydantic parsing, bounded retries, request-ID
    capture, optional compatible-gateway configuration, and no implicit offline
    fallback. A failed live call leaves the trusted PolicyProof state unchanged.
    """

    provider_name = "openai"

    def __init__(
        self,
        *,
        client: Any,
        model_name: str,
        api_mode: str = "responses",
        reasoning_effort: str = "low",
        max_attempts: int = 2,
        api_key_header: str | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        if api_mode not in {"responses", "chat_completions"}:
            raise ValueError("api_mode must be responses or chat_completions")
        if max_attempts not in {1, 2}:
            raise ValueError("max_attempts must be 1 or 2")
        self.client = client
        self.model_name = model_name
        self.api_mode = api_mode
        self.reasoning_effort = reasoning_effort
        self.max_attempts = max_attempts
        self.api_key_header = api_key_header
        self._sleep = sleep

    def _headers(self, request_id: str) -> dict[str, str]:
        return {"X-Client-Request-Id": request_id}

    def _responses_generate(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
        request_id: str,
    ) -> tuple[T, object]:
        response = self.client.responses.parse(
            model=self.model_name,
            reasoning={"effort": self.reasoning_effort},
            input=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(payload, ensure_ascii=False),
                },
            ],
            text_format=schema,
            max_output_tokens=max_output_tokens,
            extra_headers=self._headers(request_id),
        )
        parsed = getattr(response, "output_parsed", None)
        if parsed is None:
            raise ValueError("provider returned no parsed structured output")
        if not isinstance(parsed, schema):
            parsed = schema.model_validate(parsed)
        return parsed, response

    def _chat_generate(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
        request_id: str,
    ) -> tuple[T, object]:
        chat_payload = {
            **payload,
            "output_schema": schema.model_json_schema(),
        }

        def parse_response(response: object) -> tuple[T, object]:
            choices = getattr(response, "choices", None)
            if not choices:
                raise ValueError("Chat Completions returned no choices")
            content = getattr(getattr(choices[0], "message", None), "content", None)
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Chat Completions returned empty JSON")
            return schema.model_validate_json(content), response

        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": json.dumps(chat_payload, ensure_ascii=False),
            },
        ]
        try:
            response = self.client.chat.completions.create(
                model=self.model_name,
                messages=messages,
                response_format={"type": "json_object"},
                max_completion_tokens=max_output_tokens,
                extra_headers=self._headers(request_id),
            )
            return parse_response(response)
        except Exception as error:
            if not _is_gateway_request_error(error):
                raise
        response = self.client.chat.completions.create(
            model=self.model_name,
            messages=messages,
            extra_headers=self._headers(request_id),
        )
        return parse_response(response)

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
        for attempt in range(1, self.max_attempts + 1):
            try:
                if self.api_mode == "chat_completions":
                    parsed, response = self._chat_generate(
                        schema=schema,
                        system_prompt=system_prompt,
                        payload=payload,
                        max_output_tokens=max_output_tokens,
                        request_id=request_id,
                    )
                else:
                    parsed, response = self._responses_generate(
                        schema=schema,
                        system_prompt=system_prompt,
                        payload=payload,
                        max_output_tokens=max_output_tokens,
                        request_id=request_id,
                    )
                latency_ms = int((time.perf_counter() - started) * 1_000)
                return ProviderResult(
                    parsed=parsed,
                    provider=self.provider_name,
                    model_name=str(getattr(response, "model", self.model_name)),
                    response_id=getattr(response, "id", None),
                    request_id=getattr(response, "_request_id", None) or request_id,
                    usage=_usage_payload(getattr(response, "usage", None)),
                    metadata={
                        "api_mode": self.api_mode,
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


def create_openai_provider(
    settings: LLMSettings,
    *,
    client: Any | None = None,
) -> StructuredOutputProvider:
    if settings.provider != "openai":
        raise LLMConfigurationError("OpenAI provider creation requires provider=openai")

    resolved_client = client
    if resolved_client is None:
        try:
            from openai import OpenAI
        except ImportError as error:
            raise LLMConfigurationError(
                "the optional OpenAI SDK is not installed; install policyproof[llm]"
            ) from error

        client_kwargs: dict[str, Any] = {
            "api_key": settings.api_key_value,
            "timeout": settings.timeout_seconds,
            "max_retries": 0,
        }
        if settings.base_url:
            client_kwargs["base_url"] = settings.base_url
        if settings.api_key_header:
            client_kwargs["default_headers"] = {
                settings.api_key_header: settings.api_key_value,
            }
        resolved_client = OpenAI(**client_kwargs)

    provider: StructuredOutputProvider = OpenAIAPIKeyStructuredProvider(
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


def create_structured_output_provider_from_env() -> StructuredOutputProvider | None:
    settings = LLMSettings.from_env()
    if not settings.enabled:
        return None
    if settings.provider == "ollama":
        from app.llm.ollama_provider import create_ollama_provider

        return create_ollama_provider(settings)
    if settings.provider == "gemini":
        from app.llm.gemini_provider import create_gemini_provider

        return create_gemini_provider(settings)
    return create_openai_provider(settings)
