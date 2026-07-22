from __future__ import annotations

import pytest
from app.documents.normalization import normalize_document
from app.dsl.ast import (
    BOOL,
    INT,
    Claim,
    Expr,
    ExprOp,
    PolicyModule,
    Rule,
    SourceRef,
    SymbolDecl,
)
from app.dsl.hashes import module_semantic_hash
from app.evaluation.harness import EvaluationCase, run_evaluation
from app.examples import demo_claims, park_policy
from app.llm.intake import parse_translation_output
from app.llm.schemas import PolicyUnitEnvelope, TranslationEnvelope
from app.main import create_app
from app.policy_builder.builds import BuildStatus, compose_build, submit_span_proposal
from app.policy_builder.composition import compose_policy_units
from app.policy_builder.testing import generate_policy_tests
from app.storage.sqlite import PublicationError, SQLiteRepository
from app.verifier.agreement import ClaimComparison, EquivalenceStatus
from app.verifier.alignment import AlignmentStatus, verify_aligned_translations
from app.verifier.bundles import VerificationBundle
from app.verifier.models import Finding
from app.verifier.verification import verify_claim
from fastapi.testclient import TestClient


def _unit(
    *,
    proposal_id: str,
    document_id: str,
    span_id: str,
    symbol_id: str,
    symbol_name: str,
    rule_id: str,
) -> PolicyUnitEnvelope:
    ref = SourceRef(span_id=span_id, start=0, end=5)
    return PolicyUnitEnvelope(
        proposal_id=proposal_id,
        proposer_id="translator",
        document_id=document_id,
        span_ids=[span_id],
        declarations=[
            SymbolDecl(
                symbol_id=symbol_id,
                name=symbol_name,
                sort=BOOL,
                description="Whether entry is allowed",
                provenance=(ref,),
            )
        ],
        rules=[
            Rule(
                rule_id=rule_id,
                name=rule_id,
                assertion=Expr.ref(symbol_id),
                provenance=(ref,),
                author="translator",
            )
        ],
    )


def test_normalized_document_metadata_is_deeply_immutable_and_offsets_are_exact() -> None:
    document = normalize_document(
        "Heading\n\nFirst paragraph.\nSecond line.\n\n- item",
        source_name="policy.txt",
        metadata={"owner": "legal"},
    )
    with pytest.raises(TypeError):
        document.metadata["owner"] = "other"  # type: ignore[index]
    for span in document.spans:
        assert document.normalized_text[span.normalized_start : span.normalized_end] == span.text


def test_composition_auto_merges_exact_symbol_names() -> None:
    first = _unit(
        proposal_id="u1",
        document_id="doc",
        span_id="span_a",
        symbol_id="entry_allowed_a",
        symbol_name="entry_allowed",
        rule_id="r1",
    )
    second = _unit(
        proposal_id="u2",
        document_id="doc",
        span_id="span_b",
        symbol_id="entry_allowed_b",
        symbol_name="entry_allowed",
        rule_id="r2",
    )
    result = compose_policy_units(
        module_id="composed",
        document_ids=("doc",),
        units=(first, second),
    )
    symbols = [item for item in result.module.declarations if isinstance(item, SymbolDecl)]
    assert len(symbols) == 1
    assert len(result.applied_merges) == 1
    assert {rule.assertion.symbol_id for rule in result.module.rules} == {symbols[0].symbol_id}


def test_resumable_build_orchestration_composes_accepted_span() -> None:
    repository = SQLiteRepository(":memory:")
    try:
        document = normalize_document("Entry is allowed.", source_name="policy.txt")
        repository.save_document(document, actor="alice")
        build = repository.create_policy_build(
            model_id="entry_policy",
            document_id=document.document_id,
            actor="alice",
        )
        assert build.status == BuildStatus.PENDING
        span = document.spans[0]
        proposal = _unit(
            proposal_id="build_unit",
            document_id=document.document_id,
            span_id=span.span_id,
            symbol_id="entry_allowed",
            symbol_name="entry_allowed",
            rule_id="entry_rule",
        )
        # Adjust the source range to the actual span length.
        ref = SourceRef(span_id=span.span_id, start=0, end=len(span.text))
        proposal = proposal.model_copy(
            update={
                "declarations": [
                    proposal.declarations[0].model_copy(update={"provenance": (ref,)})
                ],
                "rules": [proposal.rules[0].model_copy(update={"provenance": (ref,)})],
            }
        )
        build = submit_span_proposal(
            repository,
            build_id=build.build_id,
            span_id=span.span_id,
            raw_output=proposal.model_dump_json(),
            actor="alice",
        )
        assert build.status == BuildStatus.READY_TO_COMPOSE
        composed = compose_build(repository, build_id=build.build_id, actor="reviewer")
        assert composed.status == BuildStatus.COMPOSED
        assert composed.composition is not None
        assert composed.composition.module.module_id == "entry_policy"
    finally:
        repository.close()


def test_generated_policy_tests_include_rule_witnesses() -> None:
    suite = generate_policy_tests(park_policy())
    assert suite.all_entailment_tests_passed
    assert {item.rule_id for item in suite.tests} == {rule.rule_id for rule in park_policy().rules}
    assert all(item.entailment_result.finding == Finding.VALID for item in suite.tests)
    assert all(item.non_vacuous for item in suite.tests)


def test_recorded_verification_exports_hash_checked_smt_bundle() -> None:
    with TestClient(create_app(db_path=":memory:")) as client:
        response = client.post(
            "/api/verifications/recorded",
            json={
                "policy_model": park_policy().model_dump(mode="json"),
                "claim": demo_claims()["valid"].model_dump(mode="json"),
                "actor": "auditor",
            },
        )
        assert response.status_code == 201, response.text
        verification_id = response.json()["verification_id"]
        bundle_response = client.get(f"/api/verifications/{verification_id}/bundle")
        assert bundle_response.status_code == 200, bundle_response.text
        bundle = VerificationBundle.model_validate(bundle_response.json())
        assert bundle.result.finding == Finding.VALID
        assert "(check-sat)" in bundle.solver_queries["PREMISES_AND_NOT_CONCLUSION"]
        assert bundle.bundle_hash == response.json()["bundle_hash"]


def test_evaluation_harness_computes_guardrail_metrics() -> None:
    module = park_policy()
    cases = [
        EvaluationCase(
            case_id=name,
            policy_model=module,
            claim=claim,
            expected_finding={
                "valid": Finding.VALID,
                "invalid": Finding.INVALID,
                "satisfiable": Finding.SATISFIABLE_BUT_NOT_ENTAILED,
                "impossible": Finding.IMPOSSIBLE_PREMISES,
            }[name],
        )
        for name, claim in demo_claims().items()
    ]
    report = run_evaluation(cases)
    assert report.sample_count == 4
    assert report.soundness == 1.0
    assert report.false_positive_rate == 0.0
    assert report.accuracy == 1.0


def test_complexity_failure_has_distinct_too_complex_finding() -> None:
    module = PolicyModule(
        module_id="complexity",
        declarations=(SymbolDecl(symbol_id="x", name="x", sort=INT, description="x"),),
        rules=(),
    )
    degree_five = Expr(op=ExprOp.MUL, args=tuple(Expr.ref("x") for _ in range(5)))
    claim = Claim(
        claim_id="too_complex",
        premise=Expr(op=ExprOp.EQ, left=degree_five, right=Expr.integer(1)),
        conclusion=Expr.boolean(True),
        source_text="high degree",
    )
    assert verify_claim(module, claim).finding == Finding.TOO_COMPLEX


def test_publish_requires_identified_rule_author() -> None:
    repository = SQLiteRepository(":memory:")
    try:
        module = park_policy()
        rules = (module.rules[0].model_copy(update={"author": "UNKNOWN"}), *module.rules[1:])
        version = repository.create_policy_version(
            module.model_copy(update={"module_id": "unknown_author", "rules": rules}),
            actor="alice",
        )
        with pytest.raises(PublicationError, match="identified reviewer or author"):
            repository.publish_policy_version(version.version_id, actor="reviewer")
    finally:
        repository.close()


def test_alignment_unknown_is_local_to_affected_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    module = park_policy()
    claims = demo_claims()

    def output(translator: str, selected: tuple[str, ...]) -> str:
        return TranslationEnvelope(
            claims=[
                claims[name].model_copy(update={"claim_id": f"{translator}_{name}"})
                for name in selected
            ],
            translator_id=translator,
            policy_model_id=module.module_id,
            policy_semantic_hash=module_semantic_hash(module),
        ).model_dump_json()

    translations = [
        parse_translation_output(output("a", ("valid", "invalid")), module),
        parse_translation_output(output("b", ("valid", "invalid")), module),
    ]
    original = __import__("app.verifier.alignment", fromlist=["compare_claims"]).compare_claims

    def selective_unknown(module_arg, left, right, **kwargs):
        if "invalid" in left.claim_id and "invalid" in right.claim_id:
            return ClaimComparison(
                left_claim_id=left.claim_id,
                right_claim_id=right.claim_id,
                status=EquivalenceStatus.UNKNOWN,
            )
        return original(module_arg, left, right, **kwargs)

    monkeypatch.setattr("app.verifier.alignment.compare_claims", selective_unknown)
    result = verify_aligned_translations(module, translations, required_agreement=2)
    assert result.status == AlignmentStatus.PARTIAL
    findings = {item.group.representative_claim_id: item.finding for item in result.groups}
    assert findings["a_valid"] == Finding.VALID
    assert findings["a_invalid"] == Finding.SOLVER_UNKNOWN


def test_policy_version_listing_uses_one_select_query() -> None:
    repository = SQLiteRepository(":memory:")
    try:
        for _ in range(3):
            repository.create_policy_version(park_policy(), actor="alice")
        statements: list[str] = []
        repository._connection.set_trace_callback(statements.append)  # noqa: SLF001
        versions = repository.list_policy_versions(park_policy().module_id)
        repository._connection.set_trace_callback(None)  # noqa: SLF001
        selects = [item for item in statements if item.lstrip().upper().startswith("SELECT")]
        assert len(versions) == 3
        assert len(selects) == 1
    finally:
        repository.close()
