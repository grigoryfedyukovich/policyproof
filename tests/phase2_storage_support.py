from __future__ import annotations

from datetime import UTC, datetime

from app.documents.normalization import normalize_document
from app.dsl.ast import (
    BOOL,
    Claim,
    DeclarationStatus,
    Expr,
    PolicyModule,
    ReviewStatus,
    Rule,
    SourceRef,
    SymbolDecl,
)
from app.dsl.hashes import module_semantic_hash
from app.evaluation.annotation_ops import AnnotationProject, AnnotationProjectStatus
from app.evaluation.governance import BenchmarkCaseRef, BenchmarkSplit
from app.policy_builder.composition import CompositionResult
from app.policy_builder.testing import PolicyTestCase, PolicyTestResult
from app.verifier.alignment import AlignmentStatus
from app.verifier.bundles import VerificationBundle, bundle_digest
from app.verifier.models import Evidence, Finding, VerificationResult
from app.verifier.refinement import AnswerRefinementResult, RefinementStatus


def make_document(
    text: str = "Eligible applicants are approved.",
    *,
    source_name: str = "policy.txt",
):
    return normalize_document(text, source_name=source_name)


def make_module(
    document_id: str,
    *,
    module_id: str = "phase2_policy",
    publishable: bool = True,
) -> PolicyModule:
    document = make_document()
    span = document.spans[0]
    source_ref = SourceRef(span_id=span.span_id, start=0, end=len(span.text))
    declaration_status = (
        DeclarationStatus.PUBLISHED if publishable else DeclarationStatus.DRAFT
    )
    rule_status = ReviewStatus.PUBLISHED if publishable else ReviewStatus.DRAFT
    return PolicyModule(
        module_id=module_id,
        source_document_ids=(document_id,),
        declarations=(
            SymbolDecl(
                symbol_id="eligible",
                name="eligible",
                sort=BOOL,
                description="Whether the applicant is eligible",
                provenance=(source_ref,),
                status=declaration_status,
            ),
            SymbolDecl(
                symbol_id="approved",
                name="approved",
                sort=BOOL,
                description="Whether the request is approved",
                provenance=(source_ref,),
                status=declaration_status,
            ),
        ),
        rules=(
            Rule(
                rule_id="eligible_implies_approved",
                name="Eligible applicants are approved",
                guard=Expr.ref("eligible"),
                assertion=Expr.ref("approved"),
                provenance=(source_ref,),
                review_status=rule_status,
                author="reviewer@example.com",
            ),
        ),
    )


def make_claim(*, claim_id: str = "phase2_claim") -> Claim:
    return Claim(
        claim_id=claim_id,
        premise=Expr.ref("eligible"),
        conclusion=Expr.ref("approved"),
        source_text="An eligible applicant is approved.",
    )


def make_verification_result(
    module: PolicyModule,
    claim: Claim,
    *,
    finding: Finding = Finding.VALID,
) -> VerificationResult:
    return VerificationResult(
        finding=finding,
        claim_id=claim.claim_id,
        policy_model_id=module.module_id,
        policy_semantic_hash=module_semantic_hash(module),
        evidence=Evidence(
            sufficient_rule_ids=("eligible_implies_approved",),
            solver_statuses={"entailment": "unsat"},
        ),
        independently_validated=True,
    )


def make_policy_test_case(
    *,
    test_id: str = "phase2_test",
    expected: Finding = Finding.VALID,
) -> PolicyTestCase:
    return PolicyTestCase(
        test_id=test_id,
        claim=make_claim(claim_id=f"claim_{test_id}"),
        expected_finding=expected,
    )


def make_policy_test_result(
    module: PolicyModule,
    case: PolicyTestCase,
    *,
    passed: bool,
) -> PolicyTestResult:
    finding = case.expected_finding if passed else Finding.INVALID
    result = make_verification_result(module, case.claim, finding=finding)
    return PolicyTestResult(test_case=case, actual=result, passed=passed)


def make_bundle(
    *,
    verification_id: str,
    module: PolicyModule,
    claim: Claim,
    result: VerificationResult,
    created_at: str = "2026-07-22T00:00:00+00:00",
    query_text: str = "(check-sat)",
) -> VerificationBundle:
    payload = {
        "bundle_version": "1.0",
        "verification_id": verification_id,
        "created_at": created_at,
        "policy_model": module.model_dump(mode="json"),
        "policy_semantic_hash": module_semantic_hash(module),
        "claim": claim.model_dump(mode="json"),
        "result": result.model_dump(mode="json"),
        "normalized_translations": [],
        "solver_queries": {"ENTAILMENT": query_text},
        "solver_metadata": {"primary_solver": "fixture"},
        "audit_event_hashes": [],
    }
    payload["bundle_hash"] = bundle_digest(payload)
    return VerificationBundle.model_validate(payload)


def make_refinement_result(
    module: PolicyModule,
    *,
    question: str = "Is the applicant approved?",
    original_answer: str = "Maybe.",
) -> AnswerRefinementResult:
    return AnswerRefinementResult(
        status=RefinementStatus.EXHAUSTED,
        policy_model_id=module.module_id,
        question=question,
        original_answer=original_answer,
        final_answer=original_answer,
        iterations=(),
    )


def make_composition(module: PolicyModule) -> CompositionResult:
    return CompositionResult(
        module=module,
        symbol_candidates=(),
        applied_merges=(),
        conflicts=(),
    )


def make_annotation_project(
    *,
    project_id: str = "phase2_project",
    case_count: int = 2,
    status: AnnotationProjectStatus = AnnotationProjectStatus.DRAFT,
) -> AnnotationProject:
    now = datetime.now(UTC).isoformat()
    return AnnotationProject(
        project_id=project_id,
        name="Phase 2 annotation project",
        benchmark_root="fixture://phase2",
        corpus_root="fixture://phase2-corpus",
        benchmark_manifest_sha256="b" * 64,
        source_corpus_manifest_sha256="c" * 64,
        required_annotations_per_case=2,
        status=status,
        case_count=case_count,
        created_by="admin",
        created_at=now,
        updated_at=now,
    )


def make_benchmark_cases(count: int = 2) -> tuple[BenchmarkCaseRef, ...]:
    return tuple(
        BenchmarkCaseRef(
            case_id=f"case-{index}",
            source_case_id=f"source-{index}",
            domain_id="phase2-domain",
            split=BenchmarkSplit.TEST,
            query_sha256=f"{index:064x}",
            policy_semantic_hash=f"{index + 10:064x}",
            expected_alignment_status=AlignmentStatus.ALIGNED,
            gold_claim_count=1,
        )
        for index in range(count)
    )
