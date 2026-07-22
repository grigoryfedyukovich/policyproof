from __future__ import annotations

import importlib.util

import pytest
from app.documents.normalization import normalize_document
from app.dsl.ast import (
    BOOL,
    AliasDecl,
    DeclarationStatus,
    Expr,
    ExprOp,
    PolicyModule,
    ReviewStatus,
    Rule,
    SourceRef,
    SymbolDecl,
)
from app.dsl.hashes import module_semantic_hash
from app.dsl.renderer import render_module
from app.dsl.typecheck import DSLValidationError, validate_module
from app.evaluation.harness import EvaluationCase, run_evaluation
from app.examples import demo_claims, park_policy
from app.llm.provider import FixtureStructuredOutputProvider
from app.llm.schemas import AnswerRevisionEnvelope, TranslationEnvelope
from app.llm.services import AnswerRevisionService, ClaimTranslationService
from app.main import create_app
from app.policy_builder.coverage import compute_source_coverage
from app.policy_builder.diffing import compare_policy_models
from app.solvers.cvc5_runner import RecheckStatus, SecondarySolverRecheck
from app.verifier.models import Finding
from app.verifier.refinement import RefinementStatus, refine_answer
from app.verifier.verification import verify_claim
from fastapi.testclient import TestClient


def _translation(module: PolicyModule, translator_id: str, claim_name: str) -> str:
    claim = demo_claims()[claim_name].model_copy(
        update={"claim_id": f"{translator_id}_{claim_name}"}
    )
    return TranslationEnvelope(
        claims=[claim],
        translator_id=translator_id,
        policy_model_id=module.module_id,
        policy_semantic_hash=module_semantic_hash(module),
    ).model_dump_json()


@pytest.mark.skipif(importlib.util.find_spec("cvc5") is None, reason="cvc5 is optional")
def test_high_assurance_validity_is_rechecked_by_cvc5() -> None:
    result = verify_claim(park_policy(), demo_claims()["valid"], high_assurance=True)
    assert result.finding == Finding.VALID
    assert result.evidence.secondary_solver_recheck is not None
    assert result.evidence.secondary_solver_recheck.status == RecheckStatus.CONFIRMED_UNSAT
    assert result.independently_validated


class _DisagreeingRechecker:
    solver_name = "fake"

    def recheck_validity(self, module, claim, *, timeout_ms):  # type: ignore[no-untyped-def]
        del module, claim, timeout_ms
        return SecondarySolverRecheck(
            solver="fake",
            solver_version="test",
            query_kind="PREMISES_AND_NOT_CONCLUSION",
            status=RecheckStatus.DISAGREED_SAT,
            raw_result="sat",
            elapsed_ms=0.1,
        )


def test_secondary_solver_disagreement_is_internal_validation_error() -> None:
    result = verify_claim(
        park_policy(),
        demo_claims()["valid"],
        secondary_rechecker=_DisagreeingRechecker(),
    )
    assert result.finding == Finding.INTERNAL_VALIDATION_ERROR
    assert not result.independently_validated


class _UnknownRechecker:
    solver_name = "fake"

    def recheck_validity(self, module, claim, *, timeout_ms):  # type: ignore[no-untyped-def]
        del module, claim, timeout_ms
        return SecondarySolverRecheck(
            solver="fake",
            solver_version="test",
            query_kind="PREMISES_AND_NOT_CONCLUSION",
            status=RecheckStatus.UNKNOWN,
            raw_result="unknown",
            elapsed_ms=0.1,
            detail="test timeout",
        )


def test_required_secondary_unknown_downgrades_to_solver_unknown() -> None:
    required = verify_claim(
        park_policy(),
        demo_claims()["valid"],
        high_assurance=True,
        secondary_rechecker=_UnknownRechecker(),
    )
    assert required.finding == Finding.SOLVER_UNKNOWN
    assert not required.independently_validated

    optional = verify_claim(
        park_policy(),
        demo_claims()["valid"],
        secondary_rechecker=_UnknownRechecker(),
    )
    assert optional.finding == Finding.VALID
    assert optional.evidence.secondary_solver_recheck is not None


def test_alias_declaration_is_vocabulary_only_and_validated() -> None:
    module = park_policy()
    alias = AliasDecl(
        alias_id="alias_funds",
        name="funds on hand",
        target_symbol_id="available_budget",
        description="Common customer wording for available budget",
        provenance=(SourceRef(span_id="park_policy", start=0, end=20),),
        status=DeclarationStatus.PUBLISHED,
    )
    with_alias = module.model_copy(update={"declarations": (*module.declarations, alias)})
    env = validate_module(with_alias)
    assert env.aliases["funds on hand"] == "available_budget"
    assert "ALIAS alias_funds" in render_module(with_alias)
    assert verify_claim(with_alias, demo_claims()["valid"]).finding == Finding.VALID

    invalid = with_alias.model_copy(
        update={
            "declarations": (
                *module.declarations,
                alias.model_copy(update={"target_symbol_id": "missing"}),
            )
        }
    )
    with pytest.raises(DSLValidationError, match="unknown symbol"):
        validate_module(invalid)


def test_answer_refinement_reverifies_revised_answer_from_scratch() -> None:
    module = park_policy()
    translator_ids = ("translator_a", "translator_b", "translator_c")
    translators = [
        (
            translator_id,
            ClaimTranslationService(
                FixtureStructuredOutputProvider(
                    [
                        _translation(module, translator_id, "invalid"),
                        _translation(module, translator_id, "valid"),
                    ]
                )
            ),
        )
        for translator_id in translator_ids
    ]
    revision_service = AnswerRevisionService(
        FixtureStructuredOutputProvider(
            [
                AnswerRevisionEnvelope(
                    revision_id="rev_1",
                    reviser_id="fixture",
                    revised_answer="Yes. In low season, a budget of $40 is enough.",
                    change_summary=["Corrected the affordability conclusion."],
                )
            ]
        )
    )
    result = refine_answer(
        module=module,
        question="Is a budget of $40 enough during low season?",
        initial_answer="No, a budget of $40 is not enough.",
        revision_service=revision_service,
        translators=translators,
        max_iterations=1,
    )
    assert result.status == RefinementStatus.VERIFIED
    assert result.final_answer.startswith("Yes")
    assert len(result.iterations) == 2
    assert result.iterations[0].batch_result.groups[0].finding == Finding.INVALID
    assert result.iterations[1].batch_result.groups[0].finding == Finding.VALID
    assert result.iterations[0].feedback is not None
    assert result.iterations[0].feedback.relevant_rules


def test_answer_refinement_rejects_declared_new_facts() -> None:
    module = park_policy()
    translators = [
        (
            translator_id,
            ClaimTranslationService(
                FixtureStructuredOutputProvider([_translation(module, translator_id, "invalid")])
            ),
        )
        for translator_id in ("a", "b", "c")
    ]
    revision_service = AnswerRevisionService(
        FixtureStructuredOutputProvider(
            [
                AnswerRevisionEnvelope(
                    revision_id="rev_bad",
                    reviser_id="fixture",
                    revised_answer="Yes, because a special coupon applies.",
                    unsupported_additions=["A special coupon applies."],
                )
            ]
        )
    )
    result = refine_answer(
        module=module,
        question="Can I enter?",
        initial_answer="No.",
        revision_service=revision_service,
        translators=translators,
        max_iterations=1,
    )
    assert result.status == RefinementStatus.UNSUPPORTED_ADDITION
    assert result.final_answer == "No."


def test_source_coverage_accounts_for_formalized_ranges() -> None:
    document = normalize_document("Entry is allowed.", source_name="policy.txt")
    span = document.spans[0]
    ref = SourceRef(span_id=span.span_id, start=0, end=len(span.text))
    module = PolicyModule(
        module_id="coverage_policy",
        source_document_ids=(document.document_id,),
        declarations=(
            SymbolDecl(
                symbol_id="entry",
                name="entry",
                sort=BOOL,
                description="Whether entry is allowed",
                provenance=(ref,),
            ),
        ),
        rules=(
            Rule(
                rule_id="entry_rule",
                name="Entry rule",
                assertion=Expr.ref("entry"),
                provenance=(ref,),
                review_status=ReviewStatus.REVIEWED,
                author="reviewer",
            ),
        ),
    )
    report = compute_source_coverage(document, module)
    assert report.accounted_ratio == 1.0
    assert report.default_publication_gate_passed
    assert not report.spans[0].gaps


def test_semantic_diff_runs_regression_claims() -> None:
    before = park_policy()
    changed_rule = before.rules[0].model_copy(
        update={
            "assertion": Expr(
                op=ExprOp.EQ,
                left=Expr.ref("admission_fee"),
                right=Expr.rational(45),
            )
        }
    )
    after = before.model_copy(
        update={"module_id": "park_policy_v2", "rules": (changed_rule, *before.rules[1:])}
    )
    diff = compare_policy_models(
        before,
        after,
        regression_claims=(demo_claims()["valid"],),
    )
    assert diff.semantic_hash_changed
    assert diff.changed_rule_ids == ("low_season_fee",)
    assert diff.claim_finding_changes[0].before == Finding.VALID
    assert diff.claim_finding_changes[0].after == Finding.INVALID


def test_evaluation_report_includes_confidence_intervals_and_release_gate() -> None:
    module = park_policy()
    report = run_evaluation(
        [
            EvaluationCase(
                case_id="valid",
                policy_model=module,
                claim=demo_claims()["valid"],
                expected_finding=Finding.VALID,
            )
        ]
    )
    assert 0 <= report.soundness_ci95.lower <= report.soundness_ci95.upper <= 1
    assert not report.release_gate_passed
    assert report.release_gate_failures


@pytest.mark.skipif(importlib.util.find_spec("cvc5") is None, reason="cvc5 is optional")
def test_refinement_replay_api_and_high_assurance_api() -> None:
    module = park_policy()
    translator_ids = ("a", "b", "c")
    rounds = [
        [_translation(module, translator_id, "invalid") for translator_id in translator_ids],
        [_translation(module, translator_id, "valid") for translator_id in translator_ids],
    ]
    revision = AnswerRevisionEnvelope(
        revision_id="rev_api",
        reviser_id="fixture",
        revised_answer="Yes. In low season, $40 is enough.",
        change_summary=["Corrected conclusion"],
    ).model_dump_json()
    with TestClient(create_app(db_path=":memory:")) as client:
        high_assurance = client.post(
            "/api/verifications",
            json={
                "policy_model": module.model_dump(mode="json"),
                "claim": demo_claims()["valid"].model_dump(mode="json"),
                "high_assurance": True,
            },
        )
        assert high_assurance.status_code == 200, high_assurance.text
        assert (
            high_assurance.json()["evidence"]["secondary_solver_recheck"]["status"]
            == "CONFIRMED_UNSAT"
        )

        response = client.post(
            "/api/verifications/refine-replay",
            json={
                "policy_model": module.model_dump(mode="json"),
                "question": "Is $40 enough in low season?",
                "initial_answer": "No.",
                "revision_outputs": [revision],
                "translation_rounds": rounds,
                "max_iterations": 1,
            },
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["status"] == "VERIFIED"
        assert payload["refinement_id"].startswith("ref_")
        stored = client.get(f"/api/refinements/{payload['refinement_id']}")
        assert stored.status_code == 200
        assert stored.json()["final_answer"] == payload["final_answer"]


@pytest.mark.skipif(importlib.util.find_spec("cvc5") is None, reason="cvc5 is optional")
def test_recorded_high_assurance_bundle_captures_secondary_solver() -> None:
    module = park_policy()
    with TestClient(create_app(db_path=":memory:")) as client:
        response = client.post(
            "/api/verifications/recorded",
            json={
                "policy_model": module.model_dump(mode="json"),
                "claim": demo_claims()["valid"].model_dump(mode="json"),
                "actor": "auditor",
                "high_assurance": True,
            },
        )
        assert response.status_code == 201, response.text
        bundle = client.get(f"/api/verifications/{response.json()['verification_id']}/bundle")
        assert bundle.status_code == 200, bundle.text
        metadata = bundle.json()["solver_metadata"]
        assert metadata["secondary_solver"] == "cvc5"
        assert metadata["secondary_recheck_status"] == "CONFIRMED_UNSAT"


def test_source_coverage_and_semantic_diff_api_surfaces() -> None:
    document = normalize_document("Entry is allowed.", source_name="policy.txt")
    span = document.spans[0]
    ref = SourceRef(span_id=span.span_id, start=0, end=len(span.text))
    before = PolicyModule(
        module_id="entry_v1",
        source_document_ids=(document.document_id,),
        declarations=(
            SymbolDecl(
                symbol_id="entry",
                name="entry",
                sort=BOOL,
                description="Whether entry is allowed",
                provenance=(ref,),
            ),
        ),
        rules=(
            Rule(
                rule_id="entry_rule",
                name="Entry",
                assertion=Expr.ref("entry"),
                provenance=(ref,),
                review_status=ReviewStatus.REVIEWED,
                author="reviewer",
            ),
        ),
    )
    after = before.model_copy(
        update={
            "module_id": "entry_v2",
            "rules": (
                before.rules[0].model_copy(
                    update={"assertion": Expr(op=ExprOp.NOT, arg=Expr.ref("entry"))}
                ),
            ),
        }
    )
    with TestClient(create_app(db_path=":memory:")) as client:
        coverage = client.post(
            "/api/policy-models/source-coverage",
            json={
                "policy_model": before.model_dump(mode="json"),
                "document": document.model_dump(mode="json"),
            },
        )
        assert coverage.status_code == 200, coverage.text
        assert coverage.json()["default_publication_gate_passed"]

        diff = client.post(
            "/api/policy-models/semantic-diff",
            json={
                "before": before.model_dump(mode="json"),
                "after": after.model_dump(mode="json"),
            },
        )
        assert diff.status_code == 200, diff.text
        assert diff.json()["changed_rule_ids"] == ["entry_rule"]
