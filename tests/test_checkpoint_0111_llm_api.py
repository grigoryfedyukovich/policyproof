from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from app.documents.normalization import normalize_document
from app.dsl.hashes import module_semantic_hash
from app.examples import demo_claims, park_policy
from app.llm import config as llm_config
from app.llm.cache import CachingStructuredOutputProvider
from app.llm.config import LLMSettings
from app.llm.ollama_provider import OllamaStructuredProvider, create_ollama_provider
from app.llm.openai_provider import (
    OpenAIAPIKeyStructuredProvider,
    create_openai_provider,
    create_structured_output_provider_from_env,
)
from app.llm.provider import (
    FixtureStructuredOutputProvider,
    ProviderCallError,
    ProviderResult,
)
from app.llm.schemas import AtomEnvelope, PolicyUnitEnvelope, TranslationEnvelope
from app.main import create_app
from fastapi.testclient import TestClient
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
    ) -> ProviderResult[TinyEnvelope]:
        del system_prompt, payload, max_output_tokens
        self.calls += 1
        return ProviderResult(
            parsed=schema(value="ok"),
            provider=self.provider_name,
            model_name=self.model_name,
            metadata={"call": self.calls},
        )


class FailingProvider:
    provider_name = "failing"
    model_name = "failing-v1"

    def generate(self, **kwargs: Any) -> ProviderResult[Any]:
        del kwargs
        raise ProviderCallError(
            "structured-output provider failed: authentication",
            reason="authentication",
            retryable=False,
        )


def _response(value: str = "ok") -> object:
    return SimpleNamespace(
        output_parsed=TinyEnvelope(value=value),
        model="response-model",
        id="response-id",
        _request_id="provider-request-id",
        usage=SimpleNamespace(model_dump=lambda mode="json": {"input_tokens": 8}),
    )


def _translation(translator_id: str) -> TranslationEnvelope:
    module = park_policy()
    claim = demo_claims()["valid"].model_copy(update={"claim_id": f"{translator_id}_claim"})
    return TranslationEnvelope(
        claims=[claim],
        translator_id=translator_id,
        policy_model_id=module.module_id,
        policy_semantic_hash=module_semantic_hash(module),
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


def test_llm_status_reports_ollama_as_server_environment_credential() -> None:
    app = create_app(
        db_path=":memory:",
        auth_required=False,
        llm_provider=OllamaStructuredProvider(
            client=SimpleNamespace(),
            model_name="llama3.1",
        ),
    )
    with TestClient(app) as client:
        status = client.get("/api/llm/status").json()
    assert status["enabled"] is True
    assert status["provider"] == "ollama"
    assert status["credential_source"] == "server_environment"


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


def test_live_translation_and_ensemble_api_use_injected_provider() -> None:
    module = park_policy()
    outputs = [_translation(value) for value in ("a", "b", "c")]
    app = create_app(
        db_path=":memory:",
        auth_required=False,
        llm_provider=FixtureStructuredOutputProvider(outputs + outputs),
    )
    with TestClient(app) as client:
        status = client.get("/api/llm/status").json()
        assert status["enabled"] is True
        assert status["provider"] == "fixture"
        assert "api_key" not in json.dumps(status).casefold()

        translation = client.post(
            "/api/translations/live",
            json={
                "policy_model": module.model_dump(mode="json"),
                "text": "The budget is sufficient.",
                "translator_ids": ["a", "b", "c"],
            },
        )
        assert translation.status_code == 200, translation.text
        assert len(translation.json()["translations"]) == 3

        verified = client.post(
            "/api/verifications/ensemble-live",
            json={
                "policy_model": module.model_dump(mode="json"),
                "text": "The budget is sufficient.",
                "translator_ids": ["a", "b", "c"],
                "required_agreement": 2,
            },
        )
        assert verified.status_code == 200, verified.text
        payload = verified.json()
        assert len(payload["translations"]) == 3
        assert "verification" in payload


def test_live_translation_rejects_translator_identity_mismatch() -> None:
    module = park_policy()
    app = create_app(
        db_path=":memory:",
        auth_required=False,
        llm_provider=FixtureStructuredOutputProvider([_translation("wrong")]),
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/translations/live",
            json={
                "policy_model": module.model_dump(mode="json"),
                "text": "The budget is sufficient.",
                "translator_ids": ["expected"],
            },
        )
    assert response.status_code == 422
    assert "translator_id mismatch" in response.text


def test_live_provider_failure_is_sanitized() -> None:
    module = park_policy()
    app = create_app(
        db_path=":memory:",
        auth_required=False,
        llm_provider=FailingProvider(),
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/translations/live",
            json={
                "policy_model": module.model_dump(mode="json"),
                "text": "The budget is sufficient.",
                "translator_ids": ["a"],
            },
        )
    assert response.status_code == 503
    assert response.json()["detail"]["reason"] == "authentication"
    assert "secret" not in response.text.casefold()


def test_live_policy_unit_formalization_is_source_bound() -> None:
    document = normalize_document("Visitors must carry a pass.", source_name="policy.md")
    span = document.spans[0]
    # formalize_policy_unit_live calls propose_via_discourse, which requests
    # AtomEnvelope (one call per discourse-tree leaf) rather than one
    # PolicyUnitEnvelope for the whole span — this span is a single plain
    # sentence with no discourse connectors, so it splits into exactly one
    # leaf, and marking that leaf unsupported reproduces the same
    # unsupported-fragment outcome the old single-shot fixture asserted.
    atom = AtomEnvelope(
        kind="procedure",
        unsupported={"text": span.text, "reason": "fixture formalization"},
    )
    app = create_app(
        db_path=":memory:",
        auth_required=False,
        llm_provider=FixtureStructuredOutputProvider([atom]),
    )
    with TestClient(app) as client:
        stored = client.post(
            "/api/documents",
            json={
                "source_name": document.source_name,
                "text": document.normalized_text,
                "document_id": document.document_id,
            },
        )
        assert stored.status_code == 201, stored.text
        stored_span_id = stored.json()["spans"][0]["span_id"]
        response = client.post(
            "/api/policy-units/formalize-live",
            json={
                "document_id": document.document_id,
                "span_ids": [stored_span_id],
                "proposal_id": "proposal-1",
                "proposer_id": "translator-1",
            },
        )
    assert response.status_code == 200, response.text
    assert response.json()["accepted"] is True
    assert response.json()["provider_result"]["provider"] == "fixture"
