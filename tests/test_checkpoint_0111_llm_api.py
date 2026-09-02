from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from app.llm import config as llm_config
from app.llm.cache import CachingStructuredOutputProvider
from app.llm.config import LLMSettings
from app.llm.ollama_provider import (
    OllamaStructuredProvider,
    create_ollama_provider,
    ollama_response_format,
    schema_has_recursive_defs,
)
from app.llm.openai_provider import (
    OpenAIAPIKeyStructuredProvider,
    create_openai_provider,
    create_structured_output_provider_from_env,
)
from app.llm.provider import (
    ProviderCallError,
    ProviderResult,
)
from app.llm.schemas import AtomEnvelope, AtomListEnvelope, PolicyUnitEnvelope, TranslationEnvelope
from pydantic import BaseModel, ValidationError


class TinyEnvelope(BaseModel):
    value: str


class FakeResponses:
    def __init__(self, outcomes: list[object]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    def parse(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeChatCompletions:
    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))],
            model="chat-model",
            id="chat-response",
            _request_id="chat-request",
            usage={"input_tokens": 10, "output_tokens": 4},
        )


class GatewayRejectingChatCompletions:
    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[dict[str, Any]] = []
        self._failed_once = False

    def create(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        if not self._failed_once:
            self._failed_once = True
            error = RuntimeError("unsupported parameter: response_format")
            error.status_code = 400  # type: ignore[attr-defined]
            raise error
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))],
            model="chat-model",
            id="chat-response",
            _request_id="chat-request",
            usage={"input_tokens": 10, "output_tokens": 4},
        )


class CountingProvider:
    provider_name = "counting"
    model_name = "counting-v1"

    def __init__(self) -> None:
        self.calls = 0

    def generate(
        self,
        *,
        schema: type[TinyEnvelope],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
        coerce: Any = None,
    ) -> ProviderResult[TinyEnvelope]:
        del system_prompt, payload, max_output_tokens, coerce
        self.calls += 1
        return ProviderResult(
            parsed=schema(value="ok"),
            provider=self.provider_name,
            model_name=self.model_name,
            metadata={"call": self.calls},
        )


def _response(value: str = "ok") -> object:
    return SimpleNamespace(
        output_parsed=TinyEnvelope(value=value),
        model="response-model",
        id="response-id",
        _request_id="provider-request-id",
        usage=SimpleNamespace(model_dump=lambda mode="json": {"input_tokens": 8}),
    )


def test_llm_settings_are_explicit_opt_in_and_secret_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "POLICYPROOF_LLM_PROVIDER",
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    disabled = LLMSettings.from_env()
    assert not disabled.enabled

    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "openai")
    with pytest.raises(ValidationError):
        LLMSettings.from_env()

    secret = "sk-never-print-this"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    configured = LLMSettings.from_env()
    assert configured.enabled
    assert configured.api_key_value == secret
    assert secret not in repr(configured)
    assert secret not in configured.model_dump_json()


def test_llm_settings_auto_loads_local_env_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "\n".join(
            [
                "POLICYPROOF_LLM_PROVIDER=openai",
                "OPENAI_API_KEY=sk-local-env",
                "OPENAI_MODEL=gpt-test-local",
                "OPENAI_API_MODE=chat_completions",
                "POLICYPROOF_LLM_CACHE_ENABLED=false",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    for name in (
        "POLICYPROOF_LLM_PROVIDER",
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "OPENAI_API_MODE",
        "POLICYPROOF_LLM_CACHE_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)

    reloaded = importlib.reload(llm_config)
    settings = reloaded.LLMSettings.from_env()
    assert settings.enabled
    assert settings.api_key_value == "sk-local-env"
    assert settings.model == "gpt-test-local"
    assert settings.api_mode == "chat_completions"
    assert settings.cache_enabled is False


def test_ollama_settings_from_env_require_no_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "POLICYPROOF_LLM_PROVIDER",
        "OPENAI_API_KEY",
        "OLLAMA_API_KEY",
        "OLLAMA_MODEL",
        "OLLAMA_BASE_URL",
        "OPENAI_API_MODE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "ollama")

    settings = LLMSettings.from_env()
    assert settings.enabled
    assert settings.provider == "ollama"
    assert settings.model == "llama3.1"
    assert settings.base_url == "http://localhost:11434/v1"
    assert settings.api_mode == "chat_completions"
    assert settings.api_key_value == "ollama"


def test_ollama_settings_from_env_honor_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "mistral")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:9999/v1")
    monkeypatch.setenv("OLLAMA_API_KEY", "local-secret")

    settings = LLMSettings.from_env()
    assert settings.model == "mistral"
    assert settings.base_url == "http://localhost:9999/v1"
    assert settings.api_key_value == "local-secret"
    assert "local-secret" not in repr(settings)


def test_ollama_factory_can_use_injected_client_without_importing_sdk() -> None:
    settings = LLMSettings(
        provider="ollama",
        model="llama3.1",
        api_mode="chat_completions",
        cache_enabled=False,
    )
    chat = FakeChatCompletions(TinyEnvelope(value="local-ok").model_dump_json())
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = create_ollama_provider(settings, client=client)
    assert isinstance(provider, OllamaStructuredProvider)
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="prompt",
        payload={},
        max_output_tokens=10,
    )
    assert result.parsed.value == "local-ok"
    assert result.provider == "ollama"


def test_ollama_factory_rejects_mismatched_provider() -> None:
    settings = LLMSettings(provider="openai", api_key="secret", model="test-model")
    with pytest.raises(Exception, match="provider=ollama"):
        create_ollama_provider(settings)


def test_structured_output_provider_from_env_dispatches_to_ollama(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    provider = create_structured_output_provider_from_env()
    assert provider is not None
    base_provider = getattr(provider, "provider", provider)
    assert isinstance(base_provider, OllamaStructuredProvider)


def test_responses_mode_uses_typed_parse_and_metadata() -> None:
    responses = FakeResponses([_response()])
    client = SimpleNamespace(responses=responses)
    provider = OpenAIAPIKeyStructuredProvider(
        client=client,
        model_name="test-model",
        api_mode="responses",
        max_attempts=1,
        sleep=lambda _: None,
    )
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="Return the schema.",
        payload={"input": "hello"},
        max_output_tokens=100,
    )
    assert result.parsed.value == "ok"
    assert result.provider == "openai"
    assert result.model_name == "response-model"
    assert result.response_id == "response-id"
    assert result.request_id == "provider-request-id"
    assert result.metadata["api_mode"] == "responses"
    call = responses.calls[0]
    assert call["text_format"] is TinyEnvelope
    assert call["reasoning"] == {"effort": "low"}
    assert call["extra_headers"]["X-Client-Request-Id"]


def test_chat_mode_supplies_schema_and_validates_json() -> None:
    chat = FakeChatCompletions(TinyEnvelope(value="chat-ok").model_dump_json())
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OpenAIAPIKeyStructuredProvider(
        client=client,
        model_name="test-model",
        api_mode="chat_completions",
        max_attempts=1,
        sleep=lambda _: None,
    )
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="Return JSON.",
        payload={"input": "hello"},
        max_output_tokens=100,
    )
    assert result.parsed.value == "chat-ok"
    request_payload = json.loads(chat.calls[0]["messages"][1]["content"])
    assert request_payload["output_schema"] == TinyEnvelope.model_json_schema()
    assert chat.calls[0]["response_format"] == {"type": "json_object"}


def test_chat_mode_falls_back_when_gateway_rejects_structured_parameters() -> None:
    chat = GatewayRejectingChatCompletions(TinyEnvelope(value="fallback-ok").model_dump_json())
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OpenAIAPIKeyStructuredProvider(
        client=client,
        model_name="test-model",
        api_mode="chat_completions",
        max_attempts=1,
        sleep=lambda _: None,
    )
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="Return JSON.",
        payload={"input": "hello"},
        max_output_tokens=100,
    )
    assert result.parsed.value == "fallback-ok"
    assert len(chat.calls) == 2
    assert "response_format" in chat.calls[0]
    assert "response_format" not in chat.calls[1]
    assert "max_completion_tokens" not in chat.calls[1]


# ── chat_completions coerce / markdown-fence handling ───────────────────────
# Local/self-hosted models (Ollama and other OpenAI-compatible gateways) use
# chat_completions mode, which has no server-side schema enforcement --
# response_format is just {"type": "json_object"}. These cover the
# resilience the production path was missing: a wrapping ``` fence, and a
# well-characterized shape mistake (see app.llm.services.py's CAR-atom
# coercion, tests/test_car_atom_coercion.py) rescued via `coerce` before
# ever falling back to a second network call.

class FlattenableEnvelope(BaseModel):
    model_config = {"extra": "forbid"}
    label: str
    wrapped: bool


def _flatten_coerce(raw: Any) -> Any:
    """Stand-in for a real coerce callback: pretends the model sometimes
    answers with {"lbl": ...} instead of {"label": ..., "wrapped": true}."""
    if isinstance(raw, dict) and "lbl" in raw:
        return {"label": raw["lbl"], "wrapped": True}
    return raw


def test_chat_mode_strips_a_wrapping_markdown_fence() -> None:
    fenced = "```json\n" + TinyEnvelope(value="fenced-ok").model_dump_json() + "\n```"
    chat = FakeChatCompletions(fenced)
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OpenAIAPIKeyStructuredProvider(
        client=client, model_name="test-model", api_mode="chat_completions",
        max_attempts=1, sleep=lambda _: None,
    )
    result = provider.generate(
        schema=TinyEnvelope, system_prompt="Return JSON.",
        payload={"input": "hello"}, max_output_tokens=100,
    )
    assert result.parsed.value == "fenced-ok"
    assert len(chat.calls) == 1  # no retry needed once the fence is stripped


def test_chat_mode_coerce_rescues_a_flattened_response_without_a_second_call() -> None:
    chat = FakeChatCompletions(json.dumps({"lbl": "18 or over"}))
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OpenAIAPIKeyStructuredProvider(
        client=client, model_name="test-model", api_mode="chat_completions",
        max_attempts=2, sleep=lambda _: None,
    )
    result = provider.generate(
        schema=FlattenableEnvelope, system_prompt="Return JSON.",
        payload={"input": "hello"}, max_output_tokens=100,
        coerce=_flatten_coerce,
    )
    assert result.parsed.label == "18 or over"
    assert result.parsed.wrapped is True
    # Rescued locally -- max_attempts=2 was available but never needed.
    assert len(chat.calls) == 1


def test_chat_mode_coerce_failure_surfaces_the_original_validation_error() -> None:
    """When coerce can't make sense of the response either, the caller
    sees exactly the same failure as if no coerce had been given -- not a
    coerce-internal error, and not a second network call for something
    that isn't a transient failure."""
    chat = FakeChatCompletions(json.dumps({"totally": "unrelated"}))
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OpenAIAPIKeyStructuredProvider(
        client=client, model_name="test-model", api_mode="chat_completions",
        max_attempts=2, sleep=lambda _: None,
    )
    with pytest.raises(ProviderCallError, match="invalid_model_response"):
        provider.generate(
            schema=FlattenableEnvelope, system_prompt="Return JSON.",
            payload={"input": "hello"}, max_output_tokens=100,
            coerce=_flatten_coerce,
        )
    assert len(chat.calls) == 1  # ValidationError isn't transient -- no retry


def test_chat_mode_with_no_coerce_behaves_exactly_as_before() -> None:
    """coerce=None (the default) must reproduce the pre-existing failure
    mode exactly -- this is the regression guard for every caller that
    hasn't opted in."""
    chat = FakeChatCompletions(json.dumps({"lbl": "18 or over"}))
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OpenAIAPIKeyStructuredProvider(
        client=client, model_name="test-model", api_mode="chat_completions",
        max_attempts=1, sleep=lambda _: None,
    )
    with pytest.raises(ProviderCallError, match="invalid_model_response"):
        provider.generate(
            schema=FlattenableEnvelope, system_prompt="Return JSON.",
            payload={"input": "hello"}, max_output_tokens=100,
        )


def test_provider_retries_one_transient_failure() -> None:
    responses = FakeResponses([TimeoutError("temporary"), _response("recovered")])
    sleeps: list[float] = []
    provider = OpenAIAPIKeyStructuredProvider(
        client=SimpleNamespace(responses=responses),
        model_name="test-model",
        max_attempts=2,
        sleep=sleeps.append,
    )
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="Return schema.",
        payload={},
        max_output_tokens=50,
    )
    assert result.parsed.value == "recovered"
    assert result.metadata["attempts"] == 2
    assert sleeps == [0.5]


def test_provider_retries_an_openai_sdk_timeout_error() -> None:
    """Regression: openai.APITimeoutError / APIConnectionError are NOT
    subclasses of the builtin TimeoutError/ConnectionError/OSError
    _is_transient already checked -- confirmed against the installed
    openai SDK, not assumed. Without this, a request timeout (exactly the
    dev-5 traceback's openai.APITimeoutError, uncaught, from a plain 180s
    httpx.ReadTimeout) would be misclassified as non-transient and given
    up on after a single attempt."""
    import openai

    responses = FakeResponses([openai.APITimeoutError(request=None), _response("recovered")])
    provider = OpenAIAPIKeyStructuredProvider(
        client=SimpleNamespace(responses=responses),
        model_name="test-model",
        max_attempts=2,
        sleep=lambda _: None,
    )
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="Return schema.",
        payload={},
        max_output_tokens=50,
    )
    assert result.parsed.value == "recovered"
    assert result.metadata["attempts"] == 2


def test_provider_does_not_retry_permanent_authentication_error() -> None:
    error = RuntimeError("authentication failed")
    error.status_code = 401  # type: ignore[attr-defined]
    responses = FakeResponses([error])
    provider = OpenAIAPIKeyStructuredProvider(
        client=SimpleNamespace(responses=responses),
        model_name="test-model",
        max_attempts=2,
        sleep=lambda _: pytest.fail("permanent errors must not be retried"),
    )
    with pytest.raises(ProviderCallError) as raised:
        provider.generate(
            schema=TinyEnvelope,
            system_prompt="Return schema.",
            payload={},
            max_output_tokens=50,
        )
    assert raised.value.reason == "authentication"
    assert not raised.value.retryable
    assert len(responses.calls) == 1


def test_semantic_cache_is_exact_and_revalidates_schema() -> None:
    source = CountingProvider()
    provider = CachingStructuredOutputProvider(source, max_entries=4, ttl_seconds=60)
    first = provider.generate(
        schema=TinyEnvelope,
        system_prompt="prompt",
        payload={"x": 1},
        max_output_tokens=10,
    )
    second = provider.generate(
        schema=TinyEnvelope,
        system_prompt="prompt",
        payload={"x": 1},
        max_output_tokens=10,
    )
    third = provider.generate(
        schema=TinyEnvelope,
        system_prompt="prompt",
        payload={"x": 2},
        max_output_tokens=10,
    )
    assert source.calls == 2
    assert first.metadata["call"] == 1
    assert second.metadata["cache_hit"] is True
    assert third.metadata["call"] == 2
    assert isinstance(second.parsed, TinyEnvelope)


def test_factory_can_use_injected_client_without_importing_sdk() -> None:
    settings = LLMSettings(
        provider="openai",
        api_key="secret",
        model="test-model",
        cache_enabled=False,
    )
    responses = FakeResponses([_response()])
    provider = create_openai_provider(
        settings,
        client=SimpleNamespace(responses=responses),
    )
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="prompt",
        payload={},
        max_output_tokens=10,
    )
    assert result.parsed.value == "ok"


def test_gemini_settings_from_env_require_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "POLICYPROOF_LLM_PROVIDER",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GEMINI_MODEL",
        "OPENAI_TIMEOUT_SECONDS",
        "GEMINI_TIMEOUT_SECONDS",
        "GOOGLE_GENAI_USE_VERTEXAI",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "gemini")
    with pytest.raises(Exception, match="GEMINI_API_KEY"):
        LLMSettings.from_env()


def test_gemini_settings_from_env_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("GEMINI_TIMEOUT_SECONDS", raising=False)
    settings = LLMSettings.from_env()
    assert settings.provider == "gemini"
    assert settings.model == "gemini-2.5-flash"
    assert settings.timeout_seconds == 180.0
    assert settings.api_key_value == "test-key"


def _clear_gemini_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "POLICYPROOF_LLM_PROVIDER",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GEMINI_MODEL",
        "OPENAI_TIMEOUT_SECONDS",
        "GEMINI_TIMEOUT_SECONDS",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_CLOUD_PROJECT",
        "GCLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION",
    ):
        monkeypatch.delenv(name, raising=False)


def test_gemini_settings_from_env_vertex_ai_needs_no_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Vertex AI mode authenticates with Application Default Credentials, so a
    missing GEMINI_API_KEY must not be an error -- that check firing anyway was
    the whole reported failure ('GEMINI_API_KEY (or GOOGLE_API_KEY) is not
    set.') for a correctly configured ADC/Vertex setup."""
    _clear_gemini_env(monkeypatch)
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "test-project")

    settings = LLMSettings.from_env()
    assert settings.provider == "gemini"
    assert settings.vertex_ai is True
    assert settings.vertex_project == "test-project"
    assert settings.vertex_location == "global"  # GOOGLE_CLOUD_LOCATION default
    assert settings.api_key is None
    assert settings.api_key_value == ""


def test_gemini_settings_vertex_ai_ignores_stray_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An API key left over in the environment must not silently flip auth back
    to Gemini-API mode when Vertex/ADC was explicitly requested."""
    _clear_gemini_env(monkeypatch)
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "test-project")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    monkeypatch.setenv("GEMINI_API_KEY", "stray-key")

    settings = LLMSettings.from_env()
    assert settings.vertex_ai is True
    assert settings.api_key is None
    assert settings.vertex_location == "us-central1"


def test_gemini_settings_vertex_ai_requires_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_gemini_env(monkeypatch)
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
    with pytest.raises(Exception, match="GOOGLE_CLOUD_PROJECT"):
        LLMSettings.from_env()


def test_gemini_sdk_client_uses_vertex_ai_without_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_make_sdk_client must build genai.Client(vertexai=True, project=...,
    location=...) and pass no api_key at all in Vertex mode."""
    import sys

    from app.llm.gemini_provider import _make_sdk_client

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    class FakeHttpOptions:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    fake_genai = SimpleNamespace(Client=FakeClient, types=SimpleNamespace())
    monkeypatch.setitem(sys.modules, "google", SimpleNamespace(genai=fake_genai))
    monkeypatch.setitem(
        sys.modules,
        "google.genai",
        SimpleNamespace(Client=FakeClient, types=SimpleNamespace(HttpOptions=FakeHttpOptions)),
    )

    settings = LLMSettings(
        provider="gemini",
        vertex_ai=True,
        vertex_project="test-project",
        vertex_location="global",
        model="gemini-2.5-flash",
    )
    client = _make_sdk_client(settings)
    assert isinstance(client, FakeClient)
    assert client.kwargs["vertexai"] is True
    assert client.kwargs["project"] == "test-project"
    assert client.kwargs["location"] == "global"
    assert "api_key" not in client.kwargs


def test_gemini_sdk_client_uses_api_key_when_not_vertex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression guard on the untouched path: API-key mode must still build a
    plain keyed client with no vertexai kwarg."""
    import sys

    from app.llm.gemini_provider import _make_sdk_client

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    class FakeHttpOptions:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    fake_genai = SimpleNamespace(Client=FakeClient, types=SimpleNamespace())
    monkeypatch.setitem(sys.modules, "google", SimpleNamespace(genai=fake_genai))
    monkeypatch.setitem(
        sys.modules,
        "google.genai",
        SimpleNamespace(Client=FakeClient, types=SimpleNamespace(HttpOptions=FakeHttpOptions)),
    )

    settings = LLMSettings(provider="gemini", api_key="test-key", model="gemini-2.5-flash")
    client = _make_sdk_client(settings)
    assert client.kwargs["api_key"] == "test-key"
    assert "vertexai" not in client.kwargs


def test_gemini_api_schema_allowlist() -> None:
    from app.llm.gemini_provider import gemini_api_schema
    from app.llm.schemas import AtomEnvelope, AtomListEnvelope, PolicyUnitEnvelope

    assert gemini_api_schema(AtomEnvelope) is AtomEnvelope
    assert gemini_api_schema(AtomListEnvelope) is AtomListEnvelope
    assert gemini_api_schema(PolicyUnitEnvelope) is None
    assert gemini_api_schema(TinyEnvelope) is None
    assert gemini_api_schema(None) is None


def test_gemini_raw_client_prefers_parsed_and_retries() -> None:
    from app.llm.gemini_provider import GeminiRawClient

    class Boom(Exception):
        status_code = 429

    class FakeModels:
        def __init__(self) -> None:
            self.calls = 0

        def generate_content(self, **kwargs: Any) -> object:
            self.calls += 1
            if self.calls == 1:
                raise Boom("rate limit")
            return SimpleNamespace(
                text="",
                parsed=TinyEnvelope(value="from-parsed"),
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
                usage_metadata=SimpleNamespace(
                    prompt_token_count=3,
                    candidates_token_count=2,
                    total_token_count=5,
                ),
            )

    models = FakeModels()
    raw = GeminiRawClient(
        api_key="k",
        timeout_seconds=30,
        max_attempts=2,
        client=SimpleNamespace(models=models),
        sleep=lambda _: None,
    )
    result = raw.generate_structured(
        model="gemini-2.5-flash",
        contents="hello",
        schema=TinyEnvelope,
        timeout=30,
    )
    assert models.calls == 2
    assert "from-parsed" in result.choices[0].message.content
    assert result.schema_constrained is False


def test_gemini_raw_client_raises_on_safety_block() -> None:
    from app.llm.gemini_provider import GeminiRawClient
    from app.llm.provider import ProviderCallError

    class FakeModels:
        def generate_content(self, **kwargs: Any) -> object:
            return SimpleNamespace(
                text="",
                parsed=None,
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="SAFETY"))],
                usage_metadata=None,
            )

    raw = GeminiRawClient(
        api_key="k",
        max_attempts=1,
        client=SimpleNamespace(models=FakeModels()),
        sleep=lambda _: None,
    )
    with pytest.raises(ProviderCallError, match="invalid_model_response"):
        raw.generate_structured(model="m", contents="x")


def test_gemini_generate_coerce_rescues_json_mime_fallback() -> None:
    """FlattenableEnvelope isn't in _RESPONSE_SCHEMA_ALLOWLIST (only
    AtomEnvelope/AtomListEnvelope get native response_schema), so this
    exercises the plain-JSON-mime fallback branch -- the same exposure
    chat_completions mode has, just reached a different way."""
    from app.llm.gemini_provider import GeminiStructuredProvider

    class FakeModels:
        def generate_content(self, **kwargs: Any) -> object:
            return SimpleNamespace(
                text='{"lbl": "18 or over"}',
                parsed=None,
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
                usage_metadata=None,
            )

    provider = GeminiStructuredProvider(
        client=SimpleNamespace(models=FakeModels()),
        model_name="gemini-2.5-flash",
        max_attempts=1,
        sleep=lambda _: None,
    )
    result = provider.generate(
        schema=FlattenableEnvelope, system_prompt="p", payload={},
        max_output_tokens=16, coerce=_flatten_coerce,
    )
    assert result.parsed.label == "18 or over"
    assert result.parsed.wrapped is True


def test_gemini_factory_rejects_mismatched_provider() -> None:
    from app.llm.gemini_provider import create_gemini_provider, create_gemini_raw_client

    settings = LLMSettings(provider="openai", api_key="secret", model="test-model")
    with pytest.raises(Exception, match="provider=gemini"):
        create_gemini_provider(settings)
    with pytest.raises(Exception, match="provider=gemini"):
        create_gemini_raw_client(settings)


def test_structured_output_provider_from_env_dispatches_to_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.llm.gemini_provider import GeminiStructuredProvider

    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("POLICYPROOF_LLM_CACHE_ENABLED", "false")

    class FakeModels:
        def generate_content(self, **kwargs: Any) -> object:
            return SimpleNamespace(
                text='{"value":"ok"}',
                parsed=TinyEnvelope(value="ok"),
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
                usage_metadata=None,
            )

    fake = SimpleNamespace(models=FakeModels())
    monkeypatch.setattr(
        "app.llm.gemini_provider._make_sdk_client",
        lambda settings: fake,
    )
    provider = create_structured_output_provider_from_env()
    assert provider is not None
    assert isinstance(provider, GeminiStructuredProvider)
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="p",
        payload={},
        max_output_tokens=16,
    )
    assert result.parsed.value == "ok"
    assert result.provider == "gemini"


# ── Ollama call shaping: temperature/top_p, num_predict, native schema ──────
# Ollama's /v1/chat/completions surface silently drops sampling determinism
# (implicit ~0.8 temperature) and this SDK's max_completion_tokens field
# (only max_tokens maps to its native num_predict -- ollama/ollama#7125), and
# reportedly ignores response_format={"type":"json_object"}'s more useful
# json_schema sibling for recursive schemas it can't compile into a bounded
# grammar. These cover that OllamaStructuredProvider actually sends the
# fields that fix each of those, without regressing the OpenAI-cloud path
# (see the class-agnostic tests further up, which still pass unchanged).


class RecursiveEnvelope(BaseModel):
    model_config = {"extra": "forbid"}
    label: str
    child: RecursiveEnvelope | None = None


class IndirectlyRecursiveA(BaseModel):
    model_config = {"extra": "forbid"}
    b: IndirectlyRecursiveB | None = None


class IndirectlyRecursiveB(BaseModel):
    model_config = {"extra": "forbid"}
    a: IndirectlyRecursiveA | None = None


def test_schema_has_recursive_defs_matches_real_dsl_schemas() -> None:
    # AtomEnvelope / AtomListEnvelope deliberately don't carry Expr content
    # (see their docstrings) -- flat, no cycle.
    assert schema_has_recursive_defs(AtomEnvelope) is False
    assert schema_has_recursive_defs(AtomListEnvelope) is False
    # PolicyUnitEnvelope -> Rule -> Expr (self-referential via arg/args/
    # left/right/antecedent/consequent) and TranslationEnvelope -> Claim ->
    # Expr both have a real cycle.
    assert schema_has_recursive_defs(PolicyUnitEnvelope) is True
    assert schema_has_recursive_defs(TranslationEnvelope) is True


def test_schema_has_recursive_defs_detects_self_and_indirect_cycles() -> None:
    assert schema_has_recursive_defs(RecursiveEnvelope) is True
    assert schema_has_recursive_defs(IndirectlyRecursiveA) is True
    assert schema_has_recursive_defs(TinyEnvelope) is False


def test_ollama_response_format_uses_native_schema_for_flat_schema() -> None:
    fmt = ollama_response_format(TinyEnvelope)
    assert fmt == {
        "type": "json_schema",
        "json_schema": {"name": "TinyEnvelope", "schema": TinyEnvelope.model_json_schema()},
    }


def test_ollama_response_format_falls_back_to_json_object_for_recursive_schema() -> None:
    assert ollama_response_format(RecursiveEnvelope) == {"type": "json_object"}
    assert ollama_response_format(PolicyUnitEnvelope) == {"type": "json_object"}


def test_ollama_chat_call_sets_temperature_top_p_and_num_predict() -> None:
    chat = FakeChatCompletions(TinyEnvelope(value="local-ok").model_dump_json())
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OllamaStructuredProvider(
        client=client,
        model_name="llama3.1",
        api_mode="chat_completions",
        max_attempts=1,
        sleep=lambda _: None,
        temperature=0.0,
        top_p=0.1,
        num_predict=2048,
    )
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="Return JSON.",
        payload={"input": "hello"},
        max_output_tokens=100,
    )
    assert result.parsed.value == "local-ok"
    call = chat.calls[0]
    assert call["temperature"] == 0.0
    assert call["top_p"] == 0.1
    # cap is min(max_output_tokens, num_predict); the caller's
    # max_output_tokens=100 is the smaller of the two here.
    assert call["max_tokens"] == 100
    assert call["extra_body"] == {"options": {"num_predict": 100}}
    assert call["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "TinyEnvelope", "schema": TinyEnvelope.model_json_schema()},
    }


def test_ollama_num_predict_setting_caps_a_larger_max_output_tokens() -> None:
    chat = FakeChatCompletions(TinyEnvelope(value="local-ok").model_dump_json())
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OllamaStructuredProvider(
        client=client,
        model_name="llama3.1",
        api_mode="chat_completions",
        max_attempts=1,
        sleep=lambda _: None,
        num_predict=500,
    )
    provider.generate(
        schema=TinyEnvelope,
        system_prompt="Return JSON.",
        payload={},
        max_output_tokens=4_000,
    )
    call = chat.calls[0]
    assert call["max_tokens"] == 500
    assert call["extra_body"] == {"options": {"num_predict": 500}}


def test_ollama_chat_call_falls_back_when_gateway_rejects_native_fields() -> None:
    chat = GatewayRejectingChatCompletions(TinyEnvelope(value="fallback-ok").model_dump_json())
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OllamaStructuredProvider(
        client=client,
        model_name="llama3.1",
        api_mode="chat_completions",
        max_attempts=1,
        sleep=lambda _: None,
    )
    result = provider.generate(
        schema=TinyEnvelope,
        system_prompt="Return JSON.",
        payload={},
        max_output_tokens=100,
    )
    assert result.parsed.value == "fallback-ok"
    assert len(chat.calls) == 2
    first, second = chat.calls
    assert first["temperature"] == 0.0
    assert "temperature" not in second
    assert "max_tokens" not in second
    assert "response_format" not in second


def test_create_ollama_provider_reads_temperature_top_p_num_predict_from_settings() -> None:
    settings = LLMSettings(
        provider="ollama",
        model="llama3.1",
        api_mode="chat_completions",
        cache_enabled=False,
        temperature=0.2,
        top_p=0.5,
        num_predict=777,
    )
    chat = FakeChatCompletions(TinyEnvelope(value="ok").model_dump_json())
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = create_ollama_provider(settings, client=client)
    assert isinstance(provider, OllamaStructuredProvider)
    assert provider.temperature == 0.2
    assert provider.top_p == 0.5
    assert provider.num_predict == 777


def test_create_ollama_provider_defaults_temperature_top_p_num_predict() -> None:
    settings = LLMSettings(
        provider="ollama", model="llama3.1", api_mode="chat_completions", cache_enabled=False
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=FakeChatCompletions("{}")))
    provider = create_ollama_provider(settings, client=client)
    assert isinstance(provider, OllamaStructuredProvider)
    assert provider.temperature == 0.0
    assert provider.top_p == 0.1
    assert provider.num_predict == 4096


def test_ollama_settings_from_env_reads_temperature_top_p_num_predict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_TEMPERATURE", "0.3")
    monkeypatch.setenv("OLLAMA_TOP_P", "0.4")
    monkeypatch.setenv("OLLAMA_NUM_PREDICT", "1234")

    settings = LLMSettings.from_env()
    assert settings.temperature == 0.3
    assert settings.top_p == 0.4
    assert settings.num_predict == 1234


def test_ollama_settings_from_env_default_temperature_top_p_num_predict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("OLLAMA_TEMPERATURE", "OLLAMA_TOP_P", "OLLAMA_NUM_PREDICT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "ollama")

    settings = LLMSettings.from_env()
    assert settings.temperature == 0.0
    assert settings.top_p == 0.1
    assert settings.num_predict == 4096


def test_openai_settings_from_env_leave_sampling_fields_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # These fields must stay None for non-Ollama providers: OpenAI-cloud
    # reasoning models reject an explicit temperature/top_p outright, and
    # OpenAIAPIKeyStructuredProvider's default _sampling_kwargs() (used for
    # provider="openai") must keep returning {} unconditionally.
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")

    settings = LLMSettings.from_env()
    assert settings.temperature is None
    assert settings.top_p is None
    assert settings.num_predict is None


def test_openai_cloud_chat_completions_still_send_no_sampling_overrides() -> None:
    # Regression guard for the new _sampling_kwargs()/_token_limit_kwargs()
    # hooks: the base (non-Ollama) provider must keep sending exactly what
    # it always sent for real OpenAI-cloud chat_completions calls.
    chat = FakeChatCompletions(TinyEnvelope(value="cloud-ok").model_dump_json())
    client = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    provider = OpenAIAPIKeyStructuredProvider(
        client=client, model_name="test-model", api_mode="chat_completions",
        max_attempts=1, sleep=lambda _: None,
    )
    provider.generate(
        schema=TinyEnvelope, system_prompt="p", payload={}, max_output_tokens=50,
    )
    call = chat.calls[0]
    assert call["response_format"] == {"type": "json_object"}
    assert call["max_completion_tokens"] == 50
    assert "temperature" not in call
    assert "top_p" not in call
    assert "max_tokens" not in call
    assert "extra_body" not in call
