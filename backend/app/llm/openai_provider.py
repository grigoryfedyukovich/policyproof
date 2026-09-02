from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable
from typing import Any, TypeVar, cast

from pydantic import BaseModel, ValidationError

from app.llm.cache import CachingStructuredOutputProvider
from app.llm.config import LLMConfigurationError, LLMSettings
from app.llm.provider import ProviderCallError, ProviderResult, StructuredOutputProvider

T = TypeVar("T", bound=BaseModel)

# Matches a response that's ENTIRELY wrapped in a single ``` / ```json fence
# (leading/trailing whitespace tolerated) -- local/self-hosted models in
# chat_completions (JSON-object) mode sometimes add one despite the prompt
# asking for JSON only; there's no server-side schema enforcement in this
# mode to stop it. Deliberately narrow, mirrors bench/arc_bench.py's
# _strip_markdown_fence: only strips a fence wrapping the WHOLE response,
# never tries to pull JSON out of surrounding prose.
_MARKDOWN_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?```\s*$", re.DOTALL)


def _strip_markdown_fence(content: str) -> str:
    match = _MARKDOWN_FENCE_RE.match(content)
    return match.group(1).strip() if match else content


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
    if isinstance(error, (TimeoutError, ConnectionError, OSError)):
        return True
    # The openai SDK's own timeout/connection exceptions (APITimeoutError,
    # APIConnectionError) are NOT subclasses of the builtins above --
    # confirmed live (dev-5 trace): a plain 180s httpx.ReadTimeout surfaces
    # here as openai.APITimeoutError with no status_code at all, so without
    # this check it fell through to "not transient" and never got retried,
    # even though a request timeout is about as transient as errors get.
    # Local import, not top-level: the openai SDK is an optional extra
    # (see create_openai_api_key_provider_from_env's own lazy import
    # above) -- by the time this function runs, a real openai-SDK call has
    # already been attempted, so the import is guaranteed to succeed here.
    import openai  # noqa: PLC0415

    return isinstance(error, openai.APIConnectionError)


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

    def _response_format(self, schema: type[T]) -> dict[str, Any]:
        """The ``response_format`` value for one chat_completions call.

        Default: generic JSON-object mode -- there's no server-side schema
        enforcement in this mode, which is why chat_completions has always
        needed post-hoc pydantic validation (and the ``coerce`` escape
        hatch) regardless of provider. Overridden by OllamaStructuredProvider
        to request Ollama's native schema-constrained structured output for
        schemas it can actually compile into a bounded decoding grammar
        (see app.llm.ollama_provider.schema_has_recursive_defs). Left as-is
        here for OpenAI-cloud chat_completions callers -- api_mode
        "responses" is the schema-constrained path for real OpenAI.
        """
        del schema
        return {"type": "json_object"}

    def _token_limit_kwargs(self, max_output_tokens: int) -> dict[str, Any]:
        """The kwarg(s) that cap output length for one chat_completions call.

        Default: OpenAI's current field name, required by reasoning models
        (o1/o3/gpt-5-reasoning-family reject the deprecated ``max_tokens``).
        Overridden by OllamaStructuredProvider, whose /v1 compat layer maps
        the *older* ``max_tokens`` name to its native num_predict and does
        not recognize max_completion_tokens at all.
        """
        return {"max_completion_tokens": max_output_tokens}

    def _sampling_kwargs(self) -> dict[str, Any]:
        """Extra sampling kwargs for one chat_completions call.

        Default: none -- OpenAI-cloud reasoning models reject an explicit
        ``temperature``/``top_p`` outright, so this must stay opt-in per
        provider rather than being forced on unconditionally. Overridden by
        OllamaStructuredProvider to pin down local-model sampling.
        """
        return {}

    def _parse_chat_content(
        self,
        *,
        content: str | None,
        schema: type[T],
        coerce: Callable[[Any], Any] | None,
    ) -> T:
        """Validate one Chat Completions message body against ``schema``.

        Shared by the base class's own ``_chat_generate`` and by
        OllamaStructuredProvider's native-transport override, so the
        markdown-fence stripping and ``coerce`` fallback behave identically
        regardless of which HTTP path produced ``content``.
        """
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Chat Completions returned empty JSON")
        content = _strip_markdown_fence(content)
        try:
            return schema.model_validate_json(content)
        except ValidationError as first_exc:
            # Deterministic coerce before giving up -- this mode has no
            # server-side schema enforcement (response_format is just
            # {"type": "json_object"}), so a local/self-hosted model's
            # well-characterized shape mistakes (see
            # app.llm.services._coerce_atom_list_dict for the CAR-atom
            # case this was built for) land here raw. Only used if the
            # coerced value actually validates; otherwise the ORIGINAL
            # error is what propagates, so callers without a coerce
            # (or whose coerce can't help) see exactly the same failure
            # as before this existed.
            if coerce is None:
                raise
            try:
                candidate = json.loads(content)
            except json.JSONDecodeError:
                raise first_exc from None
            try:
                return schema.model_validate(coerce(candidate))
            except (ValidationError, TypeError, ValueError):
                raise first_exc from None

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
        coerce: Callable[[Any], Any] | None,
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
            parsed = self._parse_chat_content(content=content, schema=schema, coerce=coerce)
            return parsed, response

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
                response_format=self._response_format(schema),
                extra_headers=self._headers(request_id),
                **self._token_limit_kwargs(max_output_tokens),
                **self._sampling_kwargs(),
            )
            return parse_response(response)
        except Exception as error:
            if not _is_gateway_request_error(error):
                raise
        # Bare retry: no response_format, no token cap, no sampling
        # overrides -- the point is to drop whatever field the gateway
        # just rejected as "unsupported parameter", and any of the above
        # could be the culprit on a given provider, so all of them go.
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
        coerce: Callable[[Any], Any] | None = None,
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
                        coerce=coerce,
                    )
                else:
                    # Schema-constrained at the API (text_format=schema) --
                    # no raw JSON-object stage for coerce to intervene on.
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
