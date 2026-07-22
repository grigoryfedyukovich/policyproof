from __future__ import annotations

from dataclasses import dataclass

from pydantic import ValidationError

from app.dsl.ast import Claim, PolicyModule
from app.dsl.canonicalize import canonicalize_expr
from app.dsl.hashes import module_semantic_hash
from app.dsl.typecheck import DSLValidationError, validate_claim
from app.llm.schemas import TranslationEnvelope


class TranslationIntakeError(ValueError):
    pass


@dataclass(frozen=True)
class AcceptedTranslation:
    envelope: TranslationEnvelope
    canonical_claims: tuple[Claim, ...]


def parse_translation_output(raw_output: str, module: PolicyModule) -> AcceptedTranslation:
    """Parse and bind a raw structured LLM response to one exact policy version.

    The function intentionally accepts JSON text, not Python objects, so the same
    boundary is exercised in tests and in a future provider adapter.
    """
    try:
        envelope = TranslationEnvelope.model_validate_json(raw_output)
    except ValidationError as error:
        raise TranslationIntakeError(f"structured output validation failed: {error}") from error

    expected_hash = module_semantic_hash(module)
    if envelope.policy_model_id != module.module_id:
        raise TranslationIntakeError(
            f"policy_model_id mismatch: expected {module.module_id}, got {envelope.policy_model_id}"
        )
    if envelope.policy_semantic_hash != expected_hash:
        raise TranslationIntakeError("policy semantic hash mismatch")

    canonical: list[Claim] = []
    for claim in envelope.claims:
        try:
            validate_claim(module, claim.premise, claim.conclusion)
        except DSLValidationError as error:
            raise TranslationIntakeError(
                f"claim {claim.claim_id} failed typechecking: {error}"
            ) from error
        canonical.append(
            claim.model_copy(
                update={
                    "premise": canonicalize_expr(claim.premise),
                    "conclusion": canonicalize_expr(claim.conclusion),
                }
            )
        )
    return AcceptedTranslation(envelope=envelope, canonical_claims=tuple(canonical))
