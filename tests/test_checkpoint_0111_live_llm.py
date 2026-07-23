from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from app.llm.config import LLMSettings
from app.llm.openai_provider import create_structured_output_provider_from_env
from app.llm.provider import (
    FixtureStructuredOutputProvider,
    OpenAIResponsesStructuredProvider,
    ProviderCallError,
)


class ExampleEnvelope(BaseModel):
    value: str


class FakeResponses:
    def __init__(self, *, failures: int = 0) -> None:
        self.failures = failures
        self.calls: list[dict[str, Any]] = []

    def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if len(self.calls) <= self.failures:
            raise TimeoutError("sensitive upstream transport detail")
        payload = json.loads(kwargs["input"][1]["content"])
        return SimpleNamespace(
            output_parsed=ExampleEnvelope(value=payload["value"]),
            model=kwargs["model"],
            id=f"response-{len(self.calls)}",
            _request_id=f"request-{len(self.calls)}",
            usage={"output_tokens": 7},
        )


class FakeChatCompletions:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        payload = json.loads(kwargs["messages"][1]["content"])
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=ExampleEnvelope(value=payload["value"]).model_dump_json()
                    )
                )
            ],
            model=kwargs["model"],
            id="chat-response",
            _request_id="chat-request",
            usage=SimpleNamespace(prompt_tokens=3, completion_tokens=2),
        )


class FakeClient:
    def __init__(self, *, failures: int = 0) -> None:
        self.responses = FakeResponses(failures=failures)
        self.chat = SimpleNamespace(completions=FakeChatCompletions())


def _generate(
    provider: OpenAIResponsesStructuredProvider,
    *,
    value: str = "ok",
) -> Any:
    return provider.generate(
        schema=ExampleEnvelope,
        system_prompt="Return the requested value.",
        payload={"value": value},
        max_output_tokens=100,
    )


def test_settings_require_explicit_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POLICYPROOF_LLM_PROVIDER", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "secret-value")
    settings = LLMSettings.from_env()
    assert settings.enabled is False


def test_settings_parse_live_controls_without_exposing_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POLICYPROOF_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "secret-value")
    monkeypatch.setenv("POLICYPROOF_LLM_API_MODE", "chat_completions")
    monkeypatch.setenv("POLICYPROOF_LLM_MAX_ATTEMPTS", "4")
    settings = LLMSettings.from_env()
    assert settings.enabled is True
    assert settings.api_mode == "chat_completions"
    assert settings.max_attempts == 4
    assert "secret-value" not in repr(settings)
    assert str(settings.api_key) == "**********"


def test_factory_returns_none_when_live_provider_is_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("POLICYPROOF_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert create_structured_output_provider_from_env() is None


def test_fixture_provider_validates_structured_output() -> None:
    provider = FixtureStructuredOutputProvider([{"value": "fixture"}])
    result = provider.generate(
        schema=ExampleEnvelope,
        system_prompt="ignored",
        payload={},
        max_output_tokens=10,
    )
    assert result.parsed == ExampleEnvelope(value="fixture")
    assert result.provider == "fixture"


def test_responses_mode_returns_typed_metadata() -> None:
    client = FakeClient()
    provider = OpenAIResponsesStructuredProvider(
        client=client,
        model_name="test-model",
        cache_enabled=False,
    )
    result = _generate(provider, value="responses")
    assert result.parsed == ExampleEnvelope(value="responses")
    assert result.response_id == "response-1"
    assert result.request_id == "request-1"
    assert result.usage == {"output_tokens": 7}
    assert result.metadata == {"api_mode": "responses", "attempts": 1, "cache_hit": False}


def test_chat_completions_mode_uses_strict_json_schema() -> None:
    client = FakeClient()
    provider = OpenAIResponsesStructuredProvider(
        client=client,
        model_name="gateway-model",
        api_mode="chat_completions",
        cache_enabled=False,
    )
    result = _generate(provider, value="chat")
    call = client.chat.completions.calls[0]
    assert result.parsed == ExampleEnvelope(value="chat")
    assert call["response_format"]["type"] == "json_schema"
    assert call["response_format"]["json_schema"]["strict"] is True


def test_retryable_transport_failure_is_retried() -> None:
    client = FakeClient(failures=1)
    sleeps: list[float] = []
    provider = OpenAIResponsesStructuredProvider(
        client=client,
        model_name="test-model",
        max_attempts=2,
        retry_base_seconds=0.5,
        cache_enabled=False,
        sleep=sleeps.append,
    )
    result = _generate(provider)
    assert result.metadata["attempts"] == 2
    assert len(client.responses.calls) == 2
    assert sleeps == [0.5]


def test_retry_budget_is_bounded_and_failure_is_sanitized() -> None:
    client = FakeClient(failures=5)
    provider = OpenAIResponsesStructuredProvider(
        client=client,
        model_name="test-model",
        max_attempts=2,
        retry_base_seconds=0,
        cache_enabled=False,
        sleep=lambda _: None,
    )
    with pytest.raises(ProviderCallError) as captured:
        _generate(provider)
    assert captured.value.reason == "provider_transport_error"
    assert captured.value.retryable is True
    assert "sensitive" not in str(captured.value)
    assert len(client.responses.calls) == 2


def test_exact_cache_hits_and_revalidates_cached_schema() -> None:
    client = FakeClient()
    provider = OpenAIResponsesStructuredProvider(
        client=client,
        model_name="test-model",
        cache_ttl_seconds=60,
    )
    first = _generate(provider, value="cached")
    second = _generate(provider, value="cached")
    assert first.metadata["cache_hit"] is False
    assert second.metadata["cache_hit"] is True
    assert len(client.responses.calls) == 1

    key = next(iter(provider._cache))
    entry = provider._cache[key]
    provider._cache[key] = entry.__class__(
        raw_output='{"wrong":"shape"}',
        provider=entry.provider,
        model_name=entry.model_name,
        response_id=entry.response_id,
        request_id=entry.request_id,
        usage=entry.usage,
        metadata=entry.metadata,
        stored_at=entry.stored_at,
    )
    refreshed = _generate(provider, value="cached")
    assert refreshed.metadata["cache_hit"] is False
    assert len(client.responses.calls) == 2


def test_cache_key_and_ttl_are_exact() -> None:
    client = FakeClient()
    now = [100.0]
    provider = OpenAIResponsesStructuredProvider(
        client=client,
        model_name="test-model",
        cache_ttl_seconds=10,
        clock=lambda: now[0],
    )
    _generate(provider, value="one")
    _generate(provider, value="two")
    assert len(client.responses.calls) == 2
    now[0] = 111.0
    _generate(provider, value="one")
    assert len(client.responses.calls) == 3


def test_cache_evicts_least_recently_used_entry() -> None:
    client = FakeClient()
    provider = OpenAIResponsesStructuredProvider(
        client=client,
        model_name="test-model",
        cache_max_entries=2,
    )
    _generate(provider, value="one")
    _generate(provider, value="two")
    _generate(provider, value="one")
    _generate(provider, value="three")
    _generate(provider, value="two")
    assert len(client.responses.calls) == 4
