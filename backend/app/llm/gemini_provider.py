from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.llm.cache import CachingStructuredOutputProvider
from app.llm.config import DEFAULT_VERTEX_LOCATION, LLMConfigurationError, LLMSettings
from app.llm.provider import ProviderCallError, ProviderResult, StructuredOutputProvider

T = TypeVar("T", bound=BaseModel)

# Gemini response_schema is an OpenAPI 3.0 subset and mishandles recursive
# PolicyDSL (Expr / PolicyUnitEnvelope). Only small closed envelopes are sent
# as native response_schema; everything else is JSON mime + post-validation.
_RESPONSE_SCHEMA_ALLOWLIST = frozenset({"AtomEnvelope", "AtomListEnvelope"})


def gemini_api_schema(schema: type[BaseModel] | None) -> type[BaseModel] | None:
    """Return ``schema`` only if Gemini can constrain it natively."""
    if schema is None:
        return None
    name = getattr(schema, "__name__", "")
    return schema if name in _RESPONSE_SCHEMA_ALLOWLIST else None


def _failure_reason(error: Exception) -> str:
    message = str(error).casefold()
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    if status in {401, 403} or "api key" in message or "permission" in message or "unauthenticated" in message:
        return "authentication"
    if status == 429 or "rate limit" in message or "quota" in message or "resource_exhausted" in message:
        return "rate_limit"
    if "json" in message or "schema" in message or "parse" in message or "empty output" in message:
        return "invalid_model_response"
    if status == 400 or "invalid" in message:
        return "gateway_request"
    if "safety" in message or "blocked" in message or "max token" in message:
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
    if "empty output" in message:
        return True
    return isinstance(error, (TimeoutError, ConnectionError, OSError))


def _finish_reason_name(response: object) -> str:
    candidates = getattr(response, "candidates", None) or ()
    if not candidates:
        feedback = getattr(response, "prompt_feedback", None)
        block = getattr(feedback, "block_reason", None) if feedback is not None else None
        if block is not None:
            return str(getattr(block, "name", block))
        return "NO_CANDIDATES"
    reason = getattr(candidates[0], "finish_reason", None)
    if reason is None:
        return ""
    return str(getattr(reason, "name", reason))


def _text_from_response(response: object) -> str | None:
    """``response.text`` is a property that raises on blocked/empty candidates."""
    try:
        text = response.text  # type: ignore[attr-defined]
    except (ValueError, AttributeError, TypeError):
        return None
    if isinstance(text, str) and text.strip():
        return text
    return None


def _parsed_to_json(parsed: object) -> str | None:
    if parsed is None:
        return None
    if isinstance(parsed, BaseModel):
        return parsed.model_dump_json()
    if isinstance(parsed, (dict, list)):
        return json.dumps(parsed, ensure_ascii=False)
    return None


def _extract_output(response: object) -> tuple[str, object, str]:
    finish = _finish_reason_name(response)
    parsed = getattr(response, "parsed", None)
    text = _text_from_response(response) or _parsed_to_json(parsed)
    finish_u = finish.upper()
    if any(tag in finish_u for tag in ("SAFETY", "BLOCK", "PROHIBITED")):
        raise ValueError(f"Gemini blocked the response (finish_reason={finish})")
    if "MAX_TOKEN" in finish_u and not (text and text.strip()):
        raise ValueError(f"Gemini hit max tokens with empty output (finish_reason={finish})")
    if not text or not text.strip():
        raise ValueError(f"Gemini returned empty output (finish_reason={finish or 'unknown'})")
    return text, parsed, finish


def _build_generate_config(
    *,
    schema: type[BaseModel] | None,
    max_output_tokens: int,
    timeout_seconds: float | None,
) -> Any:
    """Build GenerateContentConfig with JSON mime, optional native schema, timeout."""
    try:
        from google.genai import types
    except ImportError:
        types = None  # tests inject a fake client and never send this on the wire

    api_schema = gemini_api_schema(schema)
    kwargs: dict[str, Any] = {
        "response_mime_type": "application/json",
        "max_output_tokens": max_output_tokens,
    }
    if api_schema is not None:
        kwargs["response_schema"] = api_schema
    if timeout_seconds is not None and timeout_seconds > 0:
        timeout_ms = int(timeout_seconds * 1000)
        if types is not None:
            kwargs["http_options"] = types.HttpOptions(timeout=timeout_ms)
        else:
            kwargs["http_options"] = SimpleNamespace(timeout=timeout_ms)
    if types is not None:
        thinking_cls = getattr(types, "ThinkingConfig", None)
        if thinking_cls is not None:
            try:
                kwargs["thinking_config"] = thinking_cls(thinking_budget=0)
            except (TypeError, ValueError):
                pass
        return types.GenerateContentConfig(**kwargs)
    return SimpleNamespace(**kwargs)


def _usage_from_response(response: object) -> dict[str, Any] | None:
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return None
    return {
        "prompt_tokens": getattr(meta, "prompt_token_count", None),
        "completion_tokens": getattr(meta, "candidates_token_count", None),
        "total_tokens": getattr(meta, "total_token_count", None),
    }


def _invoke_generate(
    client: Any,
    *,
    model: str,
    contents: str,
    schema: type[BaseModel] | None,
    timeout_seconds: float | None,
    max_output_tokens: int,
    max_attempts: int,
    sleep: Any,
) -> tuple[object, str, object, str, int]:
    """Single Gemini I/O path used by the library provider and the bench client."""
    config = _build_generate_config(
        schema=schema,
        max_output_tokens=max_output_tokens,
        timeout_seconds=timeout_seconds,
    )
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
            text, parsed, finish = _extract_output(response)
            return response, text, parsed, finish, attempt
        except (MemoryError, RecursionError):
            raise
        except Exception as error:
            last_error = error
            if attempt >= max_attempts or not _is_transient(error):
                break
            sleep(0.5 * (2 ** (attempt - 1)))
    assert last_error is not None
    reason = _failure_reason(last_error)
    raise ProviderCallError(
        f"structured-output provider failed: {reason}",
        reason=reason,
        retryable=_is_transient(last_error),
    ) from last_error


def _validate_with_coerce(
    schema: type[T], candidate: Any, coerce: Callable[[Any], Any] | None
) -> T:
    """model_validate(candidate), falling back to coerce(candidate) once if
    that first validation fails and a coerce callback was given. Mirrors
    OpenAIAPIKeyStructuredProvider._chat_generate's coerce-before-giving-up
    order; a coerce failure re-raises the ORIGINAL error, not whatever
    coerce/the second validate raised, so callers see the same failure they
    would have without coerce.
    """
    try:
        return schema.model_validate(candidate)
    except ValidationError as first_exc:
        if coerce is None:
            raise
        try:
            return schema.model_validate(coerce(candidate))
        except (ValidationError, TypeError, ValueError):
            raise first_exc from None


class GeminiStructuredProvider:
    """Google Gemini structured-output provider via ``google-genai``.

    Uses JSON mime type. Native ``response_schema`` is applied only for
    allowlisted envelopes (CAR atoms). Does not require the OpenAI package.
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
        coerce: Callable[[Any], Any] | None = None,
    ) -> ProviderResult[T]:
        request_id = str(uuid.uuid4())
        started = time.perf_counter()
        user_text = json.dumps(payload, ensure_ascii=False)
        contents = f"{system_prompt}\n\nINPUT:\n{user_text}"
        response, text, parsed_obj, finish, attempt = _invoke_generate(
            self.client,
            model=self.model_name,
            contents=contents,
            schema=schema,
            timeout_seconds=self.timeout_seconds,
            max_output_tokens=max_output_tokens,
            max_attempts=self.max_attempts,
            sleep=self._sleep,
        )
        if isinstance(parsed_obj, schema):
            parsed = parsed_obj
        elif parsed_obj is not None:
            parsed = _validate_with_coerce(schema, parsed_obj, coerce)
        else:
            # No native response_schema for this schema (see
            # _RESPONSE_SCHEMA_ALLOWLIST) -- plain JSON-mime text, same raw
            # shape-mistake exposure as OpenAIAPIKeyStructuredProvider's
            # chat_completions mode, so the same coerce-before-giving-up
            # treatment applies.
            try:
                candidate = json.loads(text)
            except json.JSONDecodeError:
                candidate = None
            if candidate is None:
                parsed = schema.model_validate_json(text)
            else:
                parsed = _validate_with_coerce(schema, candidate, coerce)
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
                "schema_constrained": gemini_api_schema(schema) is not None,
                "finish_reason": finish,
                "attempts": attempt,
                "latency_ms": latency_ms,
                "cache_hit": False,
            },
        )


class GeminiRawClient:
    """Bench-facing Gemini client used by ``arc_bench._raw_call``.

    Same I/O path as :class:`GeminiStructuredProvider` (retries, timeout,
    finish_reason, parsed fallback). ``generate_structured`` is the entry point.
    """

    def __init__(
        self,
        *,
        api_key: str,
        timeout_seconds: float = 180.0,
        max_attempts: int = 2,
        client: Any | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts if max_attempts in {1, 2} else 2
        self._sleep = sleep
        if client is not None:
            self._client = client
        else:
            try:
                from google import genai
                from google.genai import types
            except ImportError as error:
                raise LLMConfigurationError(
                    "the optional google-genai SDK is not installed; install policyproof[gemini]"
                ) from error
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
        max_output_tokens: int = 16384,
    ) -> SimpleNamespace:
        effective_timeout = self._timeout_seconds if timeout is None else timeout
        response, text, parsed, finish, attempt = _invoke_generate(
            self._client,
            model=model,
            contents=contents,
            schema=schema,
            timeout_seconds=effective_timeout,
            max_output_tokens=max_output_tokens,
            max_attempts=self._max_attempts,
            sleep=self._sleep,
        )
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
            schema_constrained=gemini_api_schema(schema) is not None,
            parsed=parsed,
            finish_reason=finish,
            attempts=attempt,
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


def _make_sdk_client(settings: LLMSettings) -> Any:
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
    if settings.vertex_ai:
        # Vertex AI / Application Default Credentials: the SDK resolves credentials
        # itself (gcloud auth application-default login, workload identity, ...),
        # so no api_key is passed at all. project/location are validated by
        # LLMSettings, hence no re-check here.
        return genai.Client(
            vertexai=True,
            project=settings.vertex_project,
            location=settings.vertex_location or DEFAULT_VERTEX_LOCATION,
            http_options=http_options,
        )
    return genai.Client(api_key=settings.api_key_value, http_options=http_options)


def create_gemini_raw_client(
    settings: LLMSettings,
    *,
    client: Any | None = None,
) -> GeminiRawClient:
    if settings.provider != "gemini":
        raise LLMConfigurationError("Gemini client creation requires provider=gemini")
    return GeminiRawClient(
        api_key=settings.api_key_value,
        timeout_seconds=settings.timeout_seconds,
        max_attempts=settings.max_attempts,
        client=client if client is not None else _make_sdk_client(settings),
    )


def create_gemini_provider(
    settings: LLMSettings,
    *,
    client: Any | None = None,
) -> StructuredOutputProvider:
    if settings.provider != "gemini":
        raise LLMConfigurationError("Gemini provider creation requires provider=gemini")

    resolved_client = client if client is not None else _make_sdk_client(settings)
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
