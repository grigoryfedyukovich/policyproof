from __future__ import annotations

import json
import logging
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Generic, Literal, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)


class ProviderCallError(RuntimeError):
    def __init__(self, reason: str, *, retryable: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retryable = retryable


@dataclass(frozen=True)
class ProviderResult(Generic[T]):
    parsed: T
    provider: str
    model_name: str
    response_id: str | None = None
    request_id: str | None = None
    usage: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def raw_output(self) -> str:
        return self.parsed.model_dump_json()


class StructuredOutputProvider(Protocol):
    provider_name: str
    model_name: str

    def generate(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
    ) -> ProviderResult[T]: ...


class FixtureStructuredOutputProvider:
    """Deterministic provider for local development and integration tests."""

    provider_name = "fixture"
    model_name = "fixture-v1"

    def __init__(self, responses: Sequence[BaseModel | dict[str, Any] | str]) -> None:
        self._responses = deque(responses)

    def generate(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        del system_prompt, payload, max_output_tokens
        if not self._responses:
            raise ProviderCallError("fixture provider has no remaining responses")
        value = self._responses.popleft()
        try:
            if isinstance(value, schema):
                parsed = value
            elif isinstance(value, BaseModel):
                parsed = schema.model_validate(value.model_dump(mode="json"))
            elif isinstance(value, str):
                parsed = schema.model_validate_json(value)
            else:
                parsed = schema.model_validate(value)
        except (TypeError, ValueError) as error:
            raise ProviderCallError(
                f"fixture response did not match {schema.__name__}: {error}"
            ) from error
        return ProviderResult(
            parsed=parsed,
            provider=self.provider_name,
            model_name=self.model_name,
            response_id="fixture-response",
        )


@dataclass(frozen=True)
class _CacheEntry:
    raw_output: str
    provider: str
    model_name: str
    response_id: str | None
    request_id: str | None
    usage: dict[str, Any] | None
    metadata: dict[str, Any]
    stored_at: float


class OpenAIResponsesStructuredProvider:
    """Optional OpenAI-compatible structured-output adapter.

    The adapter uses duck typing so the trusted kernel does not import or require
    a specific network SDK. It supports native Responses parsing and a strict
    JSON-schema Chat Completions compatibility mode.
    """

    provider_name = "openai"

    def __init__(
        self,
        *,
        client: Any,
        model_name: str,
        reasoning_effort: str = "low",
        api_mode: Literal["responses", "chat_completions"] = "responses",
        max_attempts: int = 3,
        retry_base_seconds: float = 0.25,
        cache_enabled: bool = True,
        cache_ttl_seconds: int = 900,
        cache_max_entries: int = 256,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if retry_base_seconds < 0:
            raise ValueError("retry_base_seconds must not be negative")
        if cache_ttl_seconds < 1:
            raise ValueError("cache_ttl_seconds must be at least 1")
        if cache_max_entries < 1:
            raise ValueError("cache_max_entries must be at least 1")
        self.client = client
        self.model_name = model_name
        self.reasoning_effort = reasoning_effort
        self.api_mode = api_mode
        self.max_attempts = max_attempts
        self.retry_base_seconds = retry_base_seconds
        self.cache_enabled = cache_enabled
        self.cache_ttl_seconds = cache_ttl_seconds
        self.cache_max_entries = cache_max_entries
        self._sleep = sleep
        self._clock = clock
        self._cache: OrderedDict[str, _CacheEntry] = OrderedDict()

    def generate(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        cache_key = self._cache_key(
            schema=schema,
            system_prompt=system_prompt,
            payload=payload,
            max_output_tokens=max_output_tokens,
        )
        cached = self._cache_get(cache_key, schema)
        if cached is not None:
            return cached

        for attempt in range(1, self.max_attempts + 1):
            try:
                result = self._generate_once(
                    schema=schema,
                    system_prompt=system_prompt,
                    payload=payload,
                    max_output_tokens=max_output_tokens,
                )
            except ProviderCallError as error:
                if not error.retryable or attempt >= self.max_attempts:
                    raise
                self._sleep(self.retry_base_seconds * (2 ** (attempt - 1)))
                continue
            result = ProviderResult(
                parsed=result.parsed,
                provider=result.provider,
                model_name=result.model_name,
                response_id=result.response_id,
                request_id=result.request_id,
                usage=result.usage,
                metadata={**result.metadata, "attempts": attempt, "cache_hit": False},
            )
            self._cache_put(cache_key, result)
            return result
        raise AssertionError("provider attempt loop terminated unexpectedly")

    def _generate_once(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        try:
            if self.api_mode == "responses":
                return self._generate_responses(
                    schema=schema,
                    system_prompt=system_prompt,
                    payload=payload,
                    max_output_tokens=max_output_tokens,
                )
            return self._generate_chat_completions(
                schema=schema,
                system_prompt=system_prompt,
                payload=payload,
                max_output_tokens=max_output_tokens,
            )
        except (MemoryError, RecursionError):
            raise
        except ProviderCallError:
            raise
        except Exception as error:
            raise _classify_provider_error(error) from error

    def _generate_responses(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        response = self.client.responses.parse(
            model=self.model_name,
            reasoning={"effort": self.reasoning_effort},
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": _canonical_json(payload)},
            ],
            text_format=schema,
            max_output_tokens=max_output_tokens,
        )
        parsed = getattr(response, "output_parsed", None)
        if parsed is None:
            raise ProviderCallError("provider_invalid_response")
        if not isinstance(parsed, schema):
            parsed = schema.model_validate(parsed)
        return ProviderResult(
            parsed=parsed,
            provider=self.provider_name,
            model_name=str(getattr(response, "model", self.model_name)),
            response_id=getattr(response, "id", None),
            request_id=getattr(response, "_request_id", None),
            usage=_normalise_usage(getattr(response, "usage", None)),
            metadata={"api_mode": self.api_mode},
        )

    def _generate_chat_completions(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        response = self.client.chat.completions.create(
            model=self.model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": _canonical_json(payload)},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "strict": True,
                    "schema": schema.model_json_schema(),
                },
            },
            max_tokens=max_output_tokens,
            reasoning_effort=self.reasoning_effort,
        )
        choices = getattr(response, "choices", None)
        if not choices:
            raise ProviderCallError("provider_invalid_response")
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise ProviderCallError("provider_invalid_response")
        try:
            parsed = schema.model_validate_json(content)
        except ValueError as error:
            raise ProviderCallError("provider_schema_validation_failed") from error
        return ProviderResult(
            parsed=parsed,
            provider=self.provider_name,
            model_name=str(getattr(response, "model", self.model_name)),
            response_id=getattr(response, "id", None),
            request_id=getattr(response, "_request_id", None),
            usage=_normalise_usage(getattr(response, "usage", None)),
            metadata={"api_mode": self.api_mode},
        )

    def _cache_key(
        self,
        *,
        schema: type[BaseModel],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
    ) -> str:
        return _canonical_json(
            {
                "provider": self.provider_name,
                "model": self.model_name,
                "api_mode": self.api_mode,
                "reasoning_effort": self.reasoning_effort,
                "schema": schema.model_json_schema(),
                "system_prompt": system_prompt,
                "payload": payload,
                "max_output_tokens": max_output_tokens,
            }
        )

    def _cache_get(self, key: str, schema: type[T]) -> ProviderResult[T] | None:
        if not self.cache_enabled:
            return None
        entry = self._cache.get(key)
        if entry is None:
            return None
        if self._clock() - entry.stored_at >= self.cache_ttl_seconds:
            del self._cache[key]
            return None
        try:
            parsed = schema.model_validate_json(entry.raw_output)
        except ValueError:
            del self._cache[key]
            return None
        self._cache.move_to_end(key)
        return ProviderResult(
            parsed=parsed,
            provider=entry.provider,
            model_name=entry.model_name,
            response_id=entry.response_id,
            request_id=entry.request_id,
            usage=entry.usage,
            metadata={**entry.metadata, "cache_hit": True},
        )

    def _cache_put(self, key: str, result: ProviderResult[BaseModel]) -> None:
        if not self.cache_enabled:
            return
        self._cache[key] = _CacheEntry(
            raw_output=result.raw_output,
            provider=result.provider,
            model_name=result.model_name,
            response_id=result.response_id,
            request_id=result.request_id,
            usage=result.usage,
            metadata=result.metadata,
            stored_at=self._clock(),
        )
        self._cache.move_to_end(key)
        while len(self._cache) > self.cache_max_entries:
            self._cache.popitem(last=False)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _normalise_usage(usage: Any) -> dict[str, Any] | None:
    if usage is None:
        return None
    if isinstance(usage, BaseModel):
        return usage.model_dump(mode="json")
    if isinstance(usage, dict):
        return dict(usage)
    if hasattr(usage, "model_dump"):
        dumped = usage.model_dump()
        return dict(dumped) if isinstance(dumped, dict) else None
    if hasattr(usage, "_asdict"):
        return dict(usage._asdict())
    if hasattr(usage, "__dict__"):
        return dict(vars(usage))
    logger.warning("dropping unrecognised provider usage object type=%s", type(usage).__name__)
    return None


def _classify_provider_error(error: Exception) -> ProviderCallError:
    if isinstance(error, (OSError, TimeoutError)):
        return ProviderCallError("provider_transport_error", retryable=True)
    status_code = getattr(error, "status_code", None)
    if status_code is None:
        response = getattr(error, "response", None)
        status_code = getattr(response, "status_code", None)
    if status_code == 429:
        return ProviderCallError("provider_rate_limited", retryable=True)
    if isinstance(status_code, int) and status_code >= 500:
        return ProviderCallError("provider_server_error", retryable=True)
    if status_code in {408, 409, 425}:
        return ProviderCallError("provider_transient_error", retryable=True)
    if status_code in {401, 403}:
        return ProviderCallError("provider_authentication_failed")
    if status_code is not None:
        return ProviderCallError("provider_request_rejected")
    return ProviderCallError("provider_call_failed")
