from __future__ import annotations

from app.dsl.hashes import module_semantic_hash
from app.examples import demo_claims, park_policy
from app.llm.intake import TranslationIntakeError, parse_translation_output
from app.llm.schemas import TranslationEnvelope
from app.verifier.ensemble import verify_translation_ensemble
from app.verifier.models import Finding


def output(translator: str, claim_name: str) -> str:
    module = park_policy()
    return TranslationEnvelope(
        claims=[demo_claims()[claim_name]],
        translator_id=translator,
        policy_model_id=module.module_id,
        policy_semantic_hash=module_semantic_hash(module),
    ).model_dump_json()


def test_raw_translation_is_bound_to_policy_hash() -> None:
    module = park_policy()
    accepted = parse_translation_output(output("a", "valid"), module)
    assert accepted.canonical_claims[0].claim_id == "valid"

    bad = TranslationEnvelope(
        claims=[demo_claims()["valid"]],
        translator_id="bad",
        policy_model_id=module.module_id,
        policy_semantic_hash="wrong",
    ).model_dump_json()
    try:
        parse_translation_output(bad, module)
    except TranslationIntakeError as error:
        assert "hash mismatch" in str(error)
    else:
        raise AssertionError("hash mismatch was accepted")


def test_three_of_three_ensemble_can_verify() -> None:
    result = verify_translation_ensemble(
        park_policy(),
        [output("a", "valid"), output("b", "valid"), output("c", "valid")],
        required_agreement=3,
    )
    assert result.finding == Finding.VALID
    assert result.agreement_numerator == 3
    assert result.verification is not None


def test_disagreement_abstains() -> None:
    result = verify_translation_ensemble(
        park_policy(),
        [output("a", "valid"), output("b", "valid"), output("c", "invalid")],
        required_agreement=3,
    )
    assert result.finding == Finding.TRANSLATION_AMBIGUOUS
    assert result.agreement_numerator == 2
