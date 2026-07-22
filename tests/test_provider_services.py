from __future__ import annotations

from typing import Any

from app.dsl.hashes import module_semantic_hash
from app.examples import demo_claims, park_policy
from app.llm.provider import ProviderResult
from app.llm.schemas import TranslationEnvelope
from app.llm.services import ClaimTranslationService


class CapturingProvider:
    provider_name = "capture"
    model_name = "capture-v1"

    def __init__(self) -> None:
        self.payload: dict[str, Any] | None = None
        self.system_prompt: str | None = None

    def generate(self, *, schema, system_prompt, payload, max_output_tokens):
        self.payload = payload
        self.system_prompt = system_prompt
        module = park_policy()
        parsed = TranslationEnvelope(
            claims=[demo_claims()["valid"]],
            translator_id=payload["translator_id"],
            policy_model_id=module.module_id,
            policy_semantic_hash=module_semantic_hash(module),
        )
        return ProviderResult(
            parsed=parsed, provider=self.provider_name, model_name=self.model_name
        )


def test_translation_service_sends_only_policy_vocabulary_not_solver_code() -> None:
    provider = CapturingProvider()
    service = ClaimTranslationService(provider)
    result = service.translate(
        text="The answer is correct.", module=park_policy(), translator_id="t1"
    )

    assert result.parsed.translator_id == "t1"
    assert provider.payload is not None
    serialized = str(provider.payload).casefold()
    assert "smt-lib" not in serialized
    assert "z3" not in serialized
    assert "policy_vocabulary" in provider.payload
    assert "rules" not in provider.payload
