from __future__ import annotations

from typing import Any

from app.documents.models import NormalizedDocument
from app.dsl.ast import EnumDecl, PolicyModule, SymbolDecl
from app.dsl.hashes import module_semantic_hash
from app.llm.provider import ProviderResult, StructuredOutputProvider
from app.llm.schemas import PolicyUnitEnvelope, TranslationEnvelope

CLAIM_TRANSLATOR_PROMPT = """You translate natural-language statements into PolicyProof Claim objects.
Use only symbol IDs and enum members supplied in the payload.
Do not emit SMT, solver syntax, executable code, or undeclared symbols.
Split independent assertions into separate premise-conclusion claims.
Report unresolved interpretations as ambiguities and unrepresentable text as unsupported fragments.
Return only the structured response required by the schema."""

POLICY_UNIT_PROMPT = """You translate one or more source spans into a PolicyProof policy-unit proposal.
Use only the closed PolicyDSL expression schema. Do not emit SMT, solver syntax, Python, or prose outside the schema.
Every declaration and rule must carry exact SourceRef provenance relative to a supplied span.
Reuse exact symbol IDs from the base vocabulary when meanings match.
Report unresolved interpretations as blocking ambiguities and unrepresentable text as unsupported fragments.
Return only the structured response required by the schema."""


def policy_vocabulary(module: PolicyModule) -> dict[str, Any]:
    enums = []
    symbols = []
    for declaration in module.declarations:
        if isinstance(declaration, EnumDecl):
            enums.append(
                {
                    "enum_id": declaration.enum_id,
                    "name": declaration.name,
                    "members": list(declaration.members),
                }
            )
        elif isinstance(declaration, SymbolDecl):
            symbols.append(
                {
                    "symbol_id": declaration.symbol_id,
                    "name": declaration.name,
                    "sort": declaration.sort.model_dump(mode="json"),
                    "description": declaration.description,
                    "aliases": list(declaration.aliases),
                }
            )
    return {"enums": enums, "symbols": symbols}


class ClaimTranslationService:
    def __init__(
        self, provider: StructuredOutputProvider, *, prompt_version: str = "claim-v0.2"
    ) -> None:
        self.provider = provider
        self.prompt_version = prompt_version

    def translate(
        self,
        *,
        text: str,
        module: PolicyModule,
        translator_id: str,
    ) -> ProviderResult[TranslationEnvelope]:
        payload = {
            "prompt_version": self.prompt_version,
            "translator_id": translator_id,
            "policy_model_id": module.module_id,
            "policy_semantic_hash": module_semantic_hash(module),
            "text": text,
            "policy_vocabulary": policy_vocabulary(module),
        }
        return self.provider.generate(
            schema=TranslationEnvelope,
            system_prompt=CLAIM_TRANSLATOR_PROMPT,
            payload=payload,
            max_output_tokens=2_000,
        )


class PolicyUnitFormalizationService:
    def __init__(
        self, provider: StructuredOutputProvider, *, prompt_version: str = "policy-unit-v0.2"
    ) -> None:
        self.provider = provider
        self.prompt_version = prompt_version

    def propose(
        self,
        *,
        document: NormalizedDocument,
        span_ids: list[str],
        proposal_id: str,
        proposer_id: str,
        base_module: PolicyModule | None = None,
    ) -> ProviderResult[PolicyUnitEnvelope]:
        span_map = document.span_map()
        unknown = [span_id for span_id in span_ids if span_id not in span_map]
        if unknown:
            raise ValueError(f"unknown span IDs: {unknown}")
        payload: dict[str, Any] = {
            "prompt_version": self.prompt_version,
            "proposal_id": proposal_id,
            "proposer_id": proposer_id,
            "document_id": document.document_id,
            "spans": [
                {
                    "span_id": span_id,
                    "kind": span_map[span_id].kind.value,
                    "text": span_map[span_id].text,
                }
                for span_id in span_ids
            ],
            "base_module_id": None,
            "base_policy_semantic_hash": None,
            "base_vocabulary": {"enums": [], "symbols": []},
        }
        if base_module is not None:
            payload.update(
                {
                    "base_module_id": base_module.module_id,
                    "base_policy_semantic_hash": module_semantic_hash(base_module),
                    "base_vocabulary": policy_vocabulary(base_module),
                }
            )
        return self.provider.generate(
            schema=PolicyUnitEnvelope,
            system_prompt=POLICY_UNIT_PROMPT,
            payload=payload,
            max_output_tokens=4_000,
        )
