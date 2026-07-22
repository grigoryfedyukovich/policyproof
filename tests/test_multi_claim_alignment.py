from __future__ import annotations

from app.dsl.hashes import module_semantic_hash
from app.examples import demo_claims, park_policy
from app.llm.schemas import TranslationEnvelope
from app.verifier.alignment import AlignmentStatus
from app.verifier.ensemble import verify_translation_batch_ensemble, verify_translation_ensemble
from app.verifier.models import Finding


def output(translator: str, claim_names: list[str]) -> str:
    module = park_policy()
    claims = [
        demo_claims()[name].model_copy(update={"claim_id": f"{translator}_{name}"})
        for name in claim_names
    ]
    return TranslationEnvelope(
        claims=claims,
        translator_id=translator,
        policy_model_id=module.module_id,
        policy_semantic_hash=module_semantic_hash(module),
    ).model_dump_json()


def test_three_translators_align_two_claims_independently() -> None:
    result = verify_translation_batch_ensemble(
        park_policy(),
        [
            output("a", ["valid", "invalid"]),
            output("b", ["valid", "invalid"]),
            output("c", ["valid", "invalid"]),
        ],
        required_agreement=3,
    )
    assert result.status == AlignmentStatus.ALIGNED
    assert len(result.groups) == 2
    assert {item.finding for item in result.groups} == {Finding.VALID, Finding.INVALID}
    assert all(item.group.confidence_numerator == 3 for item in result.groups)


def test_missing_claim_causes_claim_level_abstention() -> None:
    result = verify_translation_batch_ensemble(
        park_policy(),
        [
            output("a", ["valid", "invalid"]),
            output("b", ["valid", "invalid"]),
            output("c", ["valid"]),
        ],
        required_agreement=3,
    )
    assert result.status == AlignmentStatus.AMBIGUOUS
    accepted = [item for item in result.groups if item.group.accepted]
    rejected = [item for item in result.groups if not item.group.accepted]
    assert len(accepted) == 1
    assert len(rejected) == 1
    assert rejected[0].finding == Finding.TRANSLATION_AMBIGUOUS
    assert rejected[0].group.missing_translator_ids == ["c"]


def test_legacy_single_claim_endpoint_refuses_multi_claim_batch() -> None:
    result = verify_translation_ensemble(
        park_policy(),
        [
            output("a", ["valid", "invalid"]),
            output("b", ["valid", "invalid"]),
            output("c", ["valid", "invalid"]),
        ],
        required_agreement=3,
    )
    assert result.finding == Finding.TRANSLATION_AMBIGUOUS
    assert "batch ensemble" in result.intake_errors[-1]
