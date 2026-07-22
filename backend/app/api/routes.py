from __future__ import annotations

import json
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Query, Request

from app.compiler.smtlib_compiler import policy_to_smt2
from app.documents.models import NormalizedDocument
from app.documents.normalization import normalize_document
from app.documents.structure import StructuredDocument, parse_source_payload
from app.domain.api_models import (
    AgreementRequest,
    ComposeBuildRequest,
    CreateVersionFromBuildRequest,
    DocumentIngestRequest,
    EnsembleRequest,
    EvaluationRunRequest,
    LintRequest,
    PolicyBuildCreateRequest,
    PolicySemanticDiffRequest,
    PolicyTestGenerateRequest,
    PolicyTestRunRequest,
    PolicyTestSuiteCreateRequest,
    PolicyTestSuiteExecuteRequest,
    PolicyTestSuiteStatusRequest,
    PolicyUnitDiagnoseRequest,
    PolicyVersionCreateRequest,
    PublishPolicyVersionRequest,
    RecordedVerificationRequest,
    RefinementReplayRequest,
    RenderRequest,
    RenderResponse,
    ReviewDecisionRequest,
    RuleEditRequest,
    SourceCoverageRequest,
    SpanJobFailRequest,
    SpanJobHeartbeatRequest,
    SpanJobLeaseRequest,
    SpanProposalSubmitRequest,
    StructuredDocumentIngestRequest,
    TranslationCertificationReplayRequest,
    TranslationValidationRequest,
    VerificationRequest,
)
from app.dsl.ast import PolicyModule, SymbolDecl
from app.dsl.renderer import render_module, render_rule
from app.evaluation.certification import (
    TranslationCertificationReport,
    run_translation_certification_replay,
)
from app.evaluation.harness import EvaluationReport, run_evaluation
from app.llm.intake import TranslationIntakeError, parse_translation_output
from app.llm.provider import FixtureStructuredOutputProvider
from app.llm.schemas import PolicyUnitEnvelope
from app.llm.services import AnswerRevisionService, ClaimTranslationService
from app.policy_builder.builds import BuildStatus, compose_build, submit_span_proposal
from app.policy_builder.coverage import SourceCoverageReport, compute_source_coverage
from app.policy_builder.diffing import PolicySemanticDiff, compare_policy_models
from app.policy_builder.intake import (
    DiagnosticSeverity,
    diagnose_policy_unit,
    parse_policy_unit_output,
)
from app.policy_builder.linting import LintFinding, lint_module
from app.policy_builder.publication import PublicationReadiness
from app.policy_builder.review import ReviewDecision, ReviewSummary
from app.policy_builder.testing import (
    GeneratedPolicyTestSuite,
    PolicyTestResult,
    PolicyTestSuite,
    PolicyTestSuiteRun,
    generate_policy_tests,
    run_policy_tests,
)
from app.storage.sqlite import (
    PublicationError,
    SQLiteRepository,
    StorageConflictError,
    StorageNotFoundError,
    StoredPolicyVersion,
)
from app.verifier.agreement import (
    AgreementResult,
    AgreementSolverUnknown,
    cluster_claims,
)
from app.verifier.alignment import BatchEnsembleResult
from app.verifier.bundles import VerificationBundle, create_verification_bundle
from app.verifier.ensemble import (
    EnsembleVerificationResult,
    verify_translation_batch_ensemble,
    verify_translation_ensemble,
)
from app.verifier.models import VerificationResult
from app.verifier.refinement import AnswerRefinementResult, refine_answer
from app.verifier.verification import verify_claim

router = APIRouter(prefix="/api")


def _repo(request: Request) -> SQLiteRepository:
    repository = getattr(request.app.state, "repository", None)
    if repository is None:
        raise HTTPException(
            status_code=503,
            detail="repository is not initialized",
        )
    return cast(SQLiteRepository, repository)


def _version_payload(version: StoredPolicyVersion) -> dict[str, Any]:
    return {
        "version_id": version.version_id,
        "model_id": version.model_id,
        "version_number": version.version_number,
        "status": version.status.value,
        "semantic_hash": version.semantic_hash,
        "policy_model": version.module.model_dump(mode="json"),
        "parent_version_id": version.parent_version_id,
        "actor": version.actor,
        "note": version.note,
        "created_at": version.created_at,
        "published_at": version.published_at,
    }


@router.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "dsl_version": "0.1",
        "application_version": "0.5.0",
    }


@router.post("/verifications", response_model=VerificationResult)
def verify(request: VerificationRequest) -> VerificationResult:
    return verify_claim(
        request.policy_model,
        request.claim,
        timeout_ms=request.timeout_ms,
        high_assurance=request.high_assurance,
        secondary_timeout_ms=request.secondary_timeout_ms,
    )


@router.post("/policy-models/lint")
def lint(request: LintRequest) -> dict[str, list[LintFinding]]:
    return {
        "findings": lint_module(
            request.policy_model,
            timeout_ms=request.timeout_ms,
        )
    }


@router.post("/policy-models/render", response_model=RenderResponse)
def render(request: RenderRequest) -> RenderResponse:
    return RenderResponse(text=render_module(request.policy_model))


@router.post("/policy-models/smtlib", response_model=RenderResponse)
def render_smtlib(request: RenderRequest) -> RenderResponse:
    return RenderResponse(text=policy_to_smt2(request.policy_model))


@router.post("/translations/cluster")
def cluster(request: AgreementRequest) -> dict[str, list[AgreementResult]]:
    try:
        clusters = cluster_claims(
            request.policy_model,
            request.claims,
            timeout_ms=request.timeout_ms,
        )
    except AgreementSolverUnknown as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"clusters": clusters}


@router.post("/translations/validate")
def validate_translation(
    request: TranslationValidationRequest,
) -> dict[str, Any]:
    try:
        accepted = parse_translation_output(
            request.raw_output,
            request.policy_model,
        )
        return {
            "translator_id": accepted.envelope.translator_id,
            "claims": [item.model_dump(mode="json") for item in accepted.canonical_claims],
            "ambiguities": [item.model_dump(mode="json") for item in accepted.envelope.ambiguities],
            "unsupported_fragments": [
                item.model_dump(mode="json") for item in accepted.envelope.unsupported_fragments
            ],
        }
    except TranslationIntakeError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/verifications/ensemble", response_model=EnsembleVerificationResult)
def verify_ensemble(request: EnsembleRequest) -> EnsembleVerificationResult:
    try:
        return verify_translation_ensemble(
            request.policy_model,
            request.raw_outputs,
            required_agreement=request.required_agreement,
            timeout_ms=request.timeout_ms,
            high_assurance=request.high_assurance,
            secondary_timeout_ms=request.secondary_timeout_ms,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/verifications/ensemble-batch",
    response_model=BatchEnsembleResult,
)
def verify_ensemble_batch(request: EnsembleRequest) -> BatchEnsembleResult:
    try:
        return verify_translation_batch_ensemble(
            request.policy_model,
            request.raw_outputs,
            required_agreement=request.required_agreement,
            timeout_ms=request.timeout_ms,
            high_assurance=request.high_assurance,
            secondary_timeout_ms=request.secondary_timeout_ms,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/documents", status_code=201, response_model=NormalizedDocument)
def ingest_document(
    body: DocumentIngestRequest,
    request: Request,
) -> NormalizedDocument:
    document = normalize_document(
        body.text,
        source_name=body.source_name,
        media_type=body.media_type,
        document_id=body.document_id,
        metadata=body.metadata,
    )
    try:
        _repo(request).save_document(document, actor=body.actor)
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return document


@router.post("/documents/structured", status_code=201, response_model=StructuredDocument)
def ingest_structured_document(
    body: StructuredDocumentIngestRequest,
    request: Request,
) -> StructuredDocument:
    try:
        structured = parse_source_payload(body)
        return _repo(request).save_structured_document(structured, actor=body.actor)
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (ValueError, RuntimeError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/documents")
def list_documents(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return {"documents": _repo(request).list_documents(limit=limit)}


@router.get("/documents/{document_id}/structure", response_model=StructuredDocument)
def get_document_structure(document_id: str, request: Request) -> StructuredDocument:
    try:
        return _repo(request).get_structured_document(document_id)
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"structured document not found: {document_id}",
        ) from error


@router.get("/documents/{document_id}", response_model=NormalizedDocument)
def get_document(document_id: str, request: Request) -> NormalizedDocument:
    try:
        return _repo(request).get_document(document_id)
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"document not found: {document_id}",
        ) from error


@router.get("/schemas/policy-unit")
def policy_unit_schema() -> dict[str, Any]:
    return PolicyUnitEnvelope.model_json_schema()


@router.post("/policy-units/diagnose")
def diagnose_unit(
    body: PolicyUnitDiagnoseRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        document = _repo(request).get_document(body.document_id)
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"document not found: {body.document_id}",
        ) from error
    envelope, diagnostics, _ = diagnose_policy_unit(
        body.raw_output,
        document,
        base_module=body.base_policy_model,
    )
    return {
        "accepted": envelope is not None
        and not any(item.severity == DiagnosticSeverity.ERROR for item in diagnostics),
        "diagnostics": [item.model_dump(mode="json") for item in diagnostics],
        "proposal": (None if envelope is None else envelope.model_dump(mode="json")),
    }


@router.post("/policy-units/validate")
def validate_unit(
    body: PolicyUnitDiagnoseRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        document = _repo(request).get_document(body.document_id)
        accepted = parse_policy_unit_output(
            body.raw_output,
            document,
            base_module=body.base_policy_model,
        )
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"document not found: {body.document_id}",
        ) from error
    except ValueError as error:
        diagnostics = getattr(error, "diagnostics", None)
        detail = (
            [item.model_dump(mode="json") for item in diagnostics] if diagnostics else str(error)
        )
        raise HTTPException(status_code=422, detail=detail) from error
    return {
        "proposal_id": accepted.envelope.proposal_id,
        "diagnostics": [item.model_dump(mode="json") for item in accepted.diagnostics],
        "provisional_policy_model": (accepted.provisional_module.model_dump(mode="json")),
    }


@router.post("/policy-models/versions", status_code=201)
def create_policy_version(
    body: PolicyVersionCreateRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        version = _repo(request).create_policy_version(
            body.policy_model,
            actor=body.actor,
            note=body.note,
            parent_version_id=body.parent_version_id,
        )
    except (
        ValueError,
        StorageConflictError,
        StorageNotFoundError,
    ) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return _version_payload(version)


@router.get("/policy-models/{model_id}/versions")
def list_policy_versions(
    model_id: str,
    request: Request,
) -> dict[str, list[dict[str, Any]]]:
    return {
        "versions": [
            _version_payload(item) for item in _repo(request).list_policy_versions(model_id)
        ]
    }


@router.get(
    "/policy-models/versions/{version_id}/readiness",
    response_model=PublicationReadiness,
)
def publication_readiness(
    version_id: str,
    request: Request,
    require_review_decisions: bool = Query(default=True),
    require_tests: bool = Query(default=True),
    minimum_source_coverage: float = Query(default=0.95, ge=0, le=1),
) -> PublicationReadiness:
    try:
        return _repo(request).assess_publication_readiness(
            version_id,
            require_review_decisions=require_review_decisions,
            require_tests=require_tests,
            minimum_source_coverage=minimum_source_coverage,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post("/policy-models/versions/{version_id}/publish")
def publish_policy_version(
    version_id: str,
    body: PublishPolicyVersionRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        version = _repo(request).publish_policy_version(
            version_id,
            actor=body.actor,
            require_review_decisions=body.require_review_decisions,
            require_tests=body.require_tests,
        )
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"policy version not found: {version_id}",
        ) from error
    except PublicationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return _version_payload(version)


@router.post("/policy-models/{model_id}/builds", status_code=201)
def create_policy_build(
    model_id: str,
    body: PolicyBuildCreateRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        build = _repo(request).create_policy_build(
            model_id=model_id,
            document_id=body.document_id,
            actor=body.actor,
            base_version_id=body.base_version_id,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return build.model_dump(mode="json")


@router.post("/build-jobs/lease")
def lease_build_job(body: SpanJobLeaseRequest, request: Request) -> dict[str, Any]:
    job = _repo(request).lease_next_span_job(
        worker_id=body.worker_id,
        lease_seconds=body.lease_seconds,
        build_id=body.build_id,
    )
    return {"job": None if job is None else job.model_dump(mode="json")}


@router.post("/build-jobs/{job_id}/heartbeat")
def heartbeat_build_job(
    job_id: str,
    body: SpanJobHeartbeatRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        job = _repo(request).heartbeat_span_job(
            job_id=job_id,
            worker_id=body.worker_id,
            lease_seconds=body.lease_seconds,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return job.model_dump(mode="json")


@router.post("/build-jobs/{job_id}/fail")
def fail_build_job(
    job_id: str,
    body: SpanJobFailRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        job = _repo(request).fail_span_job(
            job_id=job_id,
            worker_id=body.worker_id,
            error=body.error,
            actor=body.actor,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return job.model_dump(mode="json")


@router.get("/builds/{build_id}")
def get_policy_build(build_id: str, request: Request) -> dict[str, Any]:
    try:
        return _repo(request).get_policy_build(build_id).model_dump(mode="json")
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=f"build not found: {build_id}") from error


@router.post("/builds/{build_id}/spans/{span_id}")
def submit_build_span(
    build_id: str,
    span_id: str,
    body: SpanProposalSubmitRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        build = submit_span_proposal(
            _repo(request),
            build_id=build_id,
            span_id=span_id,
            raw_output=body.raw_output,
            actor=body.actor,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return build.model_dump(mode="json")


@router.post("/builds/{build_id}/compose")
def compose_policy_build(
    build_id: str,
    body: ComposeBuildRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        build = compose_build(
            _repo(request),
            build_id=build_id,
            actor=body.actor,
            merge_decisions=body.merge_decisions,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return build.model_dump(mode="json")


@router.post("/builds/{build_id}/versions", status_code=201)
def create_version_from_build(
    build_id: str,
    body: CreateVersionFromBuildRequest,
    request: Request,
) -> dict[str, Any]:
    repository = _repo(request)
    try:
        build = repository.get_policy_build(build_id)
        if build.status != BuildStatus.COMPOSED or build.composition is None:
            raise HTTPException(
                status_code=422,
                detail="build must be composed with no blocking review items",
            )
        version = repository.create_policy_version(
            build.composition.module,
            actor=body.actor,
            note=body.note,
            parent_version_id=build.base_version_id,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return _version_payload(version)


@router.get("/policy-models/versions/{version_id}/review")
def review_policy_version(version_id: str, request: Request) -> dict[str, Any]:
    repository = _repo(request)
    try:
        version = repository.get_policy_version(version_id)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=f"version not found: {version_id}") from error
    span_map: dict[str, Any] = {}
    for document_id in version.module.source_document_ids:
        try:
            span_map.update(repository.get_document(document_id).span_map())
        except StorageNotFoundError:
            continue
    name_map = {
        item.symbol_id: item.name
        for item in version.module.declarations
        if isinstance(item, SymbolDecl)
    }
    rules = []
    for rule in version.module.rules:
        excerpts = []
        for ref in rule.provenance:
            span = span_map.get(ref.span_id)
            excerpts.append(
                {
                    "span_id": ref.span_id,
                    "start": ref.start,
                    "end": ref.end,
                    "text": None if span is None else span.text[ref.start : ref.end],
                }
            )
        rules.append(
            {
                "rule_id": rule.rule_id,
                "structured_english": render_rule(rule, name_map),
                "canonical_ast": rule.model_dump(mode="json"),
                "source_excerpts": excerpts,
            }
        )
    return {"version": _version_payload(version), "rules": rules}


@router.post("/policy-models/versions/{version_id}/rules/{rule_id}", status_code=201)
def edit_policy_rule(
    version_id: str,
    rule_id: str,
    body: RuleEditRequest,
    request: Request,
) -> dict[str, Any]:
    if body.replacement.rule_id != rule_id:
        raise HTTPException(status_code=422, detail="replacement rule_id must match the path")
    repository = _repo(request)
    try:
        version = repository.get_policy_version(version_id)
        found = False
        rules = []
        for rule in version.module.rules:
            if rule.rule_id == rule_id:
                rules.append(body.replacement)
                found = True
            else:
                rules.append(rule)
        if not found:
            raise HTTPException(status_code=404, detail=f"rule not found: {rule_id}")
        revised = PolicyModule(
            **version.module.model_dump(mode="python", exclude={"rules"}),
            rules=tuple(rules),
        )
        created = repository.create_policy_version(
            revised,
            actor=body.actor,
            note=body.note or f"Edit rule {rule_id}",
            parent_version_id=version_id,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return _version_payload(created)


@router.post(
    "/policy-models/versions/{version_id}/reviews",
    status_code=201,
    response_model=ReviewDecision,
)
def record_review_decision(
    version_id: str,
    body: ReviewDecisionRequest,
    request: Request,
) -> ReviewDecision:
    try:
        return _repo(request).record_review_decision(
            version_id=version_id,
            target_kind=body.target_kind,
            target_id=body.target_id,
            decision=body.decision,
            reviewer=body.reviewer,
            rationale=body.rationale,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (StorageConflictError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get(
    "/policy-models/versions/{version_id}/reviews",
    response_model=ReviewSummary,
)
def get_review_summary(version_id: str, request: Request) -> ReviewSummary:
    try:
        return _repo(request).get_review_summary(version_id)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post(
    "/policy-models/versions/{version_id}/test-suites",
    status_code=201,
    response_model=PolicyTestSuite,
)
def create_policy_test_suite(
    version_id: str,
    body: PolicyTestSuiteCreateRequest,
    request: Request,
) -> PolicyTestSuite:
    try:
        return _repo(request).create_policy_test_suite(
            version_id=version_id,
            name=body.name,
            cases=body.cases,
            created_by=body.created_by,
            mandatory=body.mandatory,
            activate=body.activate,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get(
    "/policy-models/versions/{version_id}/test-suites",
    response_model=list[PolicyTestSuite],
)
def list_policy_test_suites(version_id: str, request: Request) -> list[PolicyTestSuite]:
    try:
        return _repo(request).list_policy_test_suites(version_id)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post(
    "/policy-models/test-suites/{suite_id}/status",
    response_model=PolicyTestSuite,
)
def update_policy_test_suite_status(
    suite_id: str,
    body: PolicyTestSuiteStatusRequest,
    request: Request,
) -> PolicyTestSuite:
    try:
        return _repo(request).set_policy_test_suite_status(
            suite_id=suite_id,
            status=body.status,
            actor=body.actor,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post(
    "/policy-models/test-suites/{suite_id}/runs",
    status_code=201,
    response_model=PolicyTestSuiteRun,
)
def execute_policy_test_suite(
    suite_id: str,
    body: PolicyTestSuiteExecuteRequest,
    request: Request,
) -> PolicyTestSuiteRun:
    try:
        return _repo(request).run_policy_test_suite(
            suite_id=suite_id,
            runner=body.runner,
            timeout_ms=body.timeout_ms,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post("/policy-models/source-coverage", response_model=SourceCoverageReport)
def source_coverage(body: SourceCoverageRequest) -> SourceCoverageReport:
    return compute_source_coverage(
        body.document,
        body.policy_model,
        minimum_accounted_ratio=body.minimum_accounted_ratio,
    )


@router.post("/policy-models/semantic-diff", response_model=PolicySemanticDiff)
def semantic_diff(body: PolicySemanticDiffRequest) -> PolicySemanticDiff:
    return compare_policy_models(
        body.before,
        body.after,
        regression_claims=body.regression_claims,
        timeout_ms=body.timeout_ms,
    )


@router.post("/policy-models/tests", response_model=list[PolicyTestResult])
def run_tests(body: PolicyTestRunRequest) -> list[PolicyTestResult]:
    return list(run_policy_tests(body.policy_model, body.tests, timeout_ms=body.timeout_ms))


@router.post("/policy-models/tests/generate", response_model=GeneratedPolicyTestSuite)
def generate_tests(body: PolicyTestGenerateRequest) -> GeneratedPolicyTestSuite:
    return generate_policy_tests(body.policy_model, timeout_ms=body.timeout_ms)


@router.post("/verifications/recorded", status_code=201)
def record_verification(
    body: RecordedVerificationRequest,
    request: Request,
) -> dict[str, Any]:
    repository = _repo(request)
    result = verify_claim(
        body.policy_model,
        body.claim,
        timeout_ms=body.timeout_ms,
        high_assurance=body.high_assurance,
        secondary_timeout_ms=body.secondary_timeout_ms,
    )
    stored = repository.record_verification(
        module=body.policy_model,
        claim=body.claim,
        result=result,
        actor=body.actor,
    )
    head = repository.audit_chain_head()
    bundle = create_verification_bundle(
        verification_id=stored.verification_id,
        module=stored.module,
        claim=stored.claim,
        result=stored.result,
        audit_event_hashes=() if head is None else (head,),
        created_at=stored.created_at,
    )
    repository.save_verification_bundle(bundle, actor=body.actor)
    return {
        "verification_id": stored.verification_id,
        "result": result.model_dump(mode="json"),
        "bundle_hash": bundle.bundle_hash,
    }


@router.get("/verifications/{verification_id}/bundle", response_model=VerificationBundle)
def get_verification_bundle(
    verification_id: str,
    request: Request,
) -> VerificationBundle:
    try:
        return _repo(request).get_verification_bundle(verification_id)
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"verification bundle not found: {verification_id}",
        ) from error


@router.post("/verifications/refine-replay", response_model=AnswerRefinementResult)
def refine_verification_replay(
    body: RefinementReplayRequest,
    request: Request,
) -> AnswerRefinementResult:
    if len(body.translation_rounds) < body.max_iterations + 1:
        raise HTTPException(
            status_code=422,
            detail="translation_rounds must include the initial answer plus every allowed revision",
        )
    if len(body.revision_outputs) < body.max_iterations:
        raise HTTPException(
            status_code=422,
            detail="revision_outputs must include one response per allowed revision",
        )
    width = len(body.translation_rounds[0])
    if width < 1 or width > 10:
        raise HTTPException(
            status_code=422, detail="each translation round must contain 1-10 outputs"
        )
    if any(len(round_outputs) != width for round_outputs in body.translation_rounds):
        raise HTTPException(
            status_code=422, detail="all translation rounds must have the same width"
        )

    translator_ids: list[str] = []
    for index, raw in enumerate(body.translation_rounds[0]):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {}
        value = payload.get("translator_id") if isinstance(payload, dict) else None
        translator_ids.append(
            value if isinstance(value, str) and value else f"translator_{index + 1}"
        )
    if len(set(translator_ids)) != len(translator_ids):
        raise HTTPException(
            status_code=422, detail="translator IDs in the first round must be unique"
        )

    translators = []
    for index, translator_id in enumerate(translator_ids):
        responses = [round_outputs[index] for round_outputs in body.translation_rounds]
        translators.append(
            (
                translator_id,
                ClaimTranslationService(FixtureStructuredOutputProvider(responses)),
            )
        )
    revision_service = AnswerRevisionService(
        FixtureStructuredOutputProvider(list(body.revision_outputs))
    )
    result = refine_answer(
        module=body.policy_model,
        question=body.question,
        initial_answer=body.initial_answer,
        revision_service=revision_service,
        translators=translators,
        required_agreement=body.required_agreement,
        max_iterations=body.max_iterations,
        timeout_ms=body.timeout_ms,
        high_assurance=body.high_assurance,
        secondary_timeout_ms=body.secondary_timeout_ms,
        source_text_by_span=body.source_text_by_span,
    )
    stored = _repo(request).record_refinement(
        module=body.policy_model,
        question=body.question,
        initial_answer=body.initial_answer,
        result=result,
        actor=body.actor,
    )
    return stored.result


@router.get("/refinements/{refinement_id}", response_model=AnswerRefinementResult)
def get_refinement(refinement_id: str, request: Request) -> AnswerRefinementResult:
    try:
        return _repo(request).get_refinement(refinement_id).result
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"refinement not found: {refinement_id}",
        ) from error


@router.post(
    "/evaluations/translation-certification-replay",
    response_model=TranslationCertificationReport,
)
def certify_translation_replay(
    body: TranslationCertificationReplayRequest,
) -> TranslationCertificationReport:
    return run_translation_certification_replay(
        body.policy_model,
        body.cases,
        minimum_parse_rate=body.minimum_parse_rate,
        minimum_semantic_match_rate=body.minimum_semantic_match_rate,
        minimum_stable_case_rate=body.minimum_stable_case_rate,
    )


@router.post("/evaluations/run", response_model=EvaluationReport)
def evaluate(body: EvaluationRunRequest) -> EvaluationReport:
    return run_evaluation(
        body.cases,
        timeout_ms=body.timeout_ms,
        high_assurance=body.high_assurance,
        secondary_timeout_ms=body.secondary_timeout_ms,
    )


@router.get("/audit-events")
def audit_events(
    request: Request,
    aggregate_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    repository = _repo(request)
    return {
        "chain_valid": repository.verify_audit_chain(),
        "events": repository.list_audit_events(
            aggregate_id=aggregate_id,
            limit=limit,
        ),
    }


@router.get("/audit-events/verify")
def verify_audit_events(request: Request) -> dict[str, bool]:
    return {"chain_valid": _repo(request).verify_audit_chain(force=True)}
