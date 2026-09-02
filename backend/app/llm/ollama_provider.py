from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.llm.cache import CachingStructuredOutputProvider
from app.llm.config import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_NUM_PREDICT,
    DEFAULT_OLLAMA_TEMPERATURE,
    DEFAULT_OLLAMA_TOP_P,
    LLMConfigurationError,
    LLMSettings,
)
from app.llm.openai_provider import OpenAIAPIKeyStructuredProvider
from app.llm.provider import StructuredOutputProvider


def schema_has_recursive_defs(schema: type[BaseModel]) -> bool:
    """True if ``schema``'s JSON Schema ``$defs`` graph self-references.

    Local grammar-constrained decoders (what Ollama's native structured
    output compiles a JSON Schema into) build a bounded grammar from the
    schema up front. A schema whose ``$defs`` graph has a cycle -- directly
    (a def referencing itself) or indirectly (A -> B -> A) -- can't be
    compiled the same way a flat/tree-shaped schema can; in practice this
    produces truncated or invalid completions rather than a clean error.

    The concrete case this exists for: PolicyUnitEnvelope's
    ``rules: list[Rule]`` carries ``Rule.guard``/``assertion``, which are
    ``app.dsl.ast.Expr`` -- and Expr recurses through its own ``arg``,
    ``args``, ``left``/``right``, and ``antecedent``/``consequent`` fields
    (see app.dsl.ast.Expr). AtomEnvelope / AtomListEnvelope have no such
    cycle: their nested types (AtomCondition, AtomAction, AtomGroup,
    AtomUnsupported) are all leaves, so only PolicyUnitEnvelope-shaped
    schemas fall back to unconstrained JSON-object mode.
    """
    json_schema = schema.model_json_schema()
    defs: dict[str, Any] = json_schema.get("$defs") or json_schema.get("definitions") or {}
    if not defs:
        return False

    def _refs_in(node: Any) -> set[str]:
        found: set[str] = set()
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and "/" in ref:
                found.add(ref.rsplit("/", 1)[-1])
            for value in node.values():
                found |= _refs_in(value)
        elif isinstance(node, list):
            for item in node:
                found |= _refs_in(item)
        return found

    graph = {name: _refs_in(body) for name, body in defs.items()}

    def _reaches_self(start: str) -> bool:
        stack = list(graph.get(start, ()))
        seen: set[str] = set()
        while stack:
            node = stack.pop()
            if node == start:
                return True
            if node in seen:
                continue
            seen.add(node)
            stack.extend(graph.get(node, ()))
        return False

    return any(_reaches_self(name) for name in graph)


def ollama_response_format(schema: type[BaseModel]) -> dict[str, Any]:
    """The ``response_format`` value to send Ollama's ``/v1/chat/completions``
    surface for one structured-output schema.

    Ollama's OpenAI-compat handler documents ``response_format`` as a
    supported request field and, per its own structured-outputs docs,
    implements it by compiling the JSON Schema into constrained decoding --
    exactly the mechanism the native ``/api/chat`` ``format`` parameter
    uses (ollama/ollama structured-outputs docs). That compilation is only
    attempted here for schemas with no self-reference (see
    ``schema_has_recursive_defs``); anything recursive keeps the previous
    unconstrained ``json_object`` mode, which is what PolicyUnitEnvelope
    (via Rule -> Expr) still falls back to. Whether a given Ollama build
    actually enforces the schema or merely ignores the field
    (ollama/ollama#10001 reported it being silently ignored on some
    builds/models) doesn't matter for correctness here either way: the
    result is still validated post-hoc against the pydantic schema exactly
    as json_object mode always was, so this can only help, never regress.
    """
    if schema_has_recursive_defs(schema):
        return {"type": "json_object"}
    return {
        "type": "json_schema",
        "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
    }


class OllamaStructuredProvider(OpenAIAPIKeyStructuredProvider):
    """Local Ollama structured-output provider.

    Ollama exposes an OpenAI-compatible surface at ``/v1`` (chat completions
    only; it does not implement the Responses API), so this reuses the exact
    same typed-parsing, retry, and metadata transport as the OpenAI provider
    and only overrides provider identity for status reporting and caching,
    plus three call-shaping hooks (``_response_format``, ``_token_limit_kwargs``,
    ``_sampling_kwargs``) tuned for what Ollama's compat layer actually
    honors -- see each hook's docstring. Deliberately stays on
    ``client.chat.completions.create`` rather than dropping to Ollama's
    native ``/api/chat`` endpoint, so any duck-typed client exposing just
    ``.chat.completions.create`` (e.g. in tests) keeps working unmodified.
    """

    provider_name = "ollama"

    def __init__(
        self,
        *,
        temperature: float = DEFAULT_OLLAMA_TEMPERATURE,
        top_p: float = DEFAULT_OLLAMA_TOP_P,
        num_predict: int | None = DEFAULT_OLLAMA_NUM_PREDICT,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.temperature = temperature
        self.top_p = top_p
        self.num_predict = num_predict

    def _response_format(self, schema: type[Any]) -> dict[str, Any]:
        return ollama_response_format(schema)

    def _token_limit_kwargs(self, max_output_tokens: int) -> dict[str, Any]:
        cap = max_output_tokens
        if self.num_predict is not None:
            cap = min(cap, self.num_predict)
        # Ollama's /v1 compat layer maps the OpenAI-deprecated `max_tokens`
        # field to its native num_predict; this SDK's newer
        # `max_completion_tokens` name (what the base class sends, and what
        # real OpenAI-cloud reasoning models require) is not one it
        # recognizes (ollama/ollama#7125 is open at time of writing), so
        # sending only that silently drops the cap entirely -- nothing then
        # stops a rambling local model short of the full request timeout.
        # `options.num_predict` is included too as a native-field
        # belt-and-suspenders measure: harmless if this Ollama build (or a
        # proxy in front of it) ignores the unrecognized top-level key,
        # effective if it reads it.
        return {
            "max_tokens": cap,
            "extra_body": {"options": {"num_predict": cap}},
        }

    def _sampling_kwargs(self) -> dict[str, Any]:
        # Left unset, Ollama samples at its own default (commonly ~0.8
        # temperature), which makes identical prompts produce different
        # completions run to run -- bad for bench diffing and for this
        # provider's own response cache (app.llm.cache), which is keyed on
        # request content and expects a cache hit to mean "the same call".
        # temperature/top_p are both documented, standard
        # /v1/chat/completions fields Ollama honors directly (unlike
        # `format`/`options`, which are native-only -- see
        # `_token_limit_kwargs` above for why the token cap needs the
        # extra_body workaround that these two don't).
        return {"temperature": self.temperature, "top_p": self.top_p}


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
        temperature=(
            settings.temperature if settings.temperature is not None else DEFAULT_OLLAMA_TEMPERATURE
        ),
        top_p=settings.top_p if settings.top_p is not None else DEFAULT_OLLAMA_TOP_P,
        num_predict=(
            settings.num_predict if settings.num_predict is not None else DEFAULT_OLLAMA_NUM_PREDICT
        ),
    )
    if settings.cache_enabled:
        provider = CachingStructuredOutputProvider(
            provider,
            max_entries=settings.cache_max_entries,
            ttl_seconds=settings.cache_ttl_seconds,
        )
    return provider
