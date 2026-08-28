from __future__ import annotations

import json
import logging
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Generic, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)


class ProviderCallError(RuntimeError):
    """Stable provider failure that never exposes API credentials."""

    def __init__(
        self,
        message: str,
        *,
        reason: str = "provider_error",
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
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
    """``coerce``, when given, is applied by an implementation that has a raw
    JSON-object-mode response available to it (see
    OpenAIAPIKeyStructuredProvider._chat_generate) -- ONLY after that
    response first fails schema validation, and ONLY used if the coerced
    result then validates. It never runs on a response that already
    validated, and a coerce failure falls back to the original error
    exactly as if no coerce had been given. Implementations that get the
    response already schema-constrained at the API (native response_schema,
    OpenAI Responses API) have no raw-JSON stage to apply it to and accept
    the parameter only for interface compatibility.
    """

    provider_name: str
    model_name: str

    def generate(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
        coerce: Callable[[Any], Any] | None = None,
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
        coerce: Callable[[Any], Any] | None = None,
    ) -> ProviderResult[T]:
        del system_prompt, payload, max_output_tokens, coerce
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


class OpenAIResponsesStructuredProvider:
    """Thin optional adapter around a client exposing `responses.parse`.

    The adapter intentionally uses duck typing so the trusted kernel does not
    import or require a particular network SDK. The application can inject a
    pinned client in deployments that enable live translation.
    """

    provider_name = "openai"

    def __init__(
        self,
        *,
        client: Any,
        model_name: str,
        reasoning_effort: str = "low",
    ) -> None:
        self.client = client
        self.model_name = model_name
        self.reasoning_effort = reasoning_effort

    def generate(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
        coerce: Callable[[Any], Any] | None = None,
    ) -> ProviderResult[T]:
        # Schema-constrained at the API (text_format=schema) -- there's no
        # raw JSON-object stage for coerce to intervene on, so it's simply
        # unused here; accepted only so callers don't need to know which
        # concrete provider they're holding.
        del coerce
        try:
            response = self.client.responses.parse(
                model=self.model_name,
                reasoning={"effort": self.reasoning_effort},
                input=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
                text_format=schema,
                max_output_tokens=max_output_tokens,
            )
        except (MemoryError, RecursionError):
            raise
        except (OSError, TimeoutError) as error:
            raise ProviderCallError(
                f"structured-output provider transport failed: {error}"
            ) from error
        except Exception as error:
            # The adapter is intentionally SDK-neutral, so provider-specific API
            # exception classes are not imported here. Preserve the original
            # exception as the cause while keeping the public boundary typed.
            raise ProviderCallError(f"structured-output provider call failed: {error}") from error
        parsed = getattr(response, "output_parsed", None)
        if parsed is None:
            raise ProviderCallError("provider returned no parsed structured output")
        if not isinstance(parsed, schema):
            parsed = schema.model_validate(parsed)
        usage = getattr(response, "usage", None)
        if isinstance(usage, BaseModel):
            usage = usage.model_dump(mode="json")
        elif usage is not None and not isinstance(usage, dict):
            if hasattr(usage, "_asdict"):
                usage = dict(usage._asdict())
            elif hasattr(usage, "__dict__"):
                usage = dict(vars(usage))
            else:
                logger.warning(
                    "dropping unrecognised provider usage object type=%s",
                    type(usage).__name__,
                )
                usage = None
        return ProviderResult(
            parsed=parsed,
            provider=self.provider_name,
            model_name=str(getattr(response, "model", self.model_name)),
            response_id=getattr(response, "id", None),
            request_id=getattr(response, "_request_id", None),
            usage=usage if isinstance(usage, dict) else None,
        )
