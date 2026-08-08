from __future__ import annotations

import json
import os
from typing import Any, NoReturn, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app import __version__
from app.compiler.smtlib_compiler import policy_to_smt2
from app.documents.models import NormalizedDocument
from app.documents.normalization import normalize_document
from app.documents.structure import StructuredDocument, parse_source_payload
from app.domain.api_models import (
    AgreementRequest,
    AnnotationAssignmentClaimRequest,
    AnnotationProjectCreateRequest,
    AnnotationProjectExportRequest,
    AnnotationProjectStatusRequest,
    BenchmarkFixtureGenerateRequest,
    BenchmarkPackageValidateRequest,
    CaseAdjudicationSubmitRequest,
    CaseAnnotationSubmitRequest,
    CertificationDriftRequest,
    ComposeBuildRequest,
    CreateVersionFromBuildRequest,
    DocumentIngestRequest,
    EnsembleRequest,
    EvaluationRunRequest,
    IsolatedVerificationRequest,
    LintRequest,
    LiveCertificationReplayRequest,
    LiveEnsembleRequest,
    LivePolicyUnitFormalizationRequest,
    LiveTranslationRequest,
    PilotBenchmarkRunRequest,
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
    ReleaseAttestationCreateRequest,
    ReleaseAttestationVerifyRequest,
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
    SymbolMergePreviewRequest,
    SymbolSearchRequest,
    TenantCreateRequest,
    TenantMembershipRequest,
    TenantUserUpsertRequest,
    TranslationCertificationReplayRequest,
    TranslationValidationRequest,
    VerificationRequest,
)
from app.dsl.ast import PolicyModule, SymbolDecl
from app.dsl.renderer import render_module, render_rule
from app.evaluation.annotation_ops import (
    AdjudicationQueueItem,
    AnnotationExportResult,
    AnnotationProject,
    AnnotationProjectProgress,
    BlindCaseView,
    CertificationDriftReport,
    ReleaseAttestation,
    build_blind_case_view,
    compare_certification_runs,
    create_project_definition,
    create_release_attestation,
    export_annotation_project_package,
    verify_release_attestation,
)
from app.evaluation.certification import (
    TranslationCertificationReport,
    run_translation_certification_replay,
)
from app.evaluation.governance import (
    BenchmarkPackageManifest,
    BenchmarkPackageStore,
    BenchmarkValidationReport,
    CaseAdjudication,
    CaseAnnotation,
    generate_fixture_benchmark_package,
)
from app.evaluation.harness import EvaluationReport, run_evaluation
from app.evaluation.live_certification import (
    LiveCertificationRun,
    run_corpus_live_certification_replay,
)
from app.evaluation.paths import EvaluationPathError, EvaluationPathSandbox
from app.evaluation.pilot import PilotBenchmarkReport, run_pilot_benchmark
from app.llm.intake import TranslationIntakeError, parse_translation_output
from app.llm.provider import (
    FixtureStructuredOutputProvider,
    ProviderCallError,
    ProviderResult,
    StructuredOutputProvider,
)
from app.llm.schemas import PolicyUnitEnvelope
from app.llm.services import (
    AnswerRevisionService,
    ClaimTranslationService,
    PolicyUnitFormalizationService,
)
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
from app.policy_builder.retrieval import (
    DeterministicHashEmbedder,
    MergeImpactPreview,
    SymbolSearchHit,
    build_symbol_embedding_records,
    preview_symbol_merge,
    search_symbols,
)
from app.policy_builder.review import ReviewDecision, ReviewSummary
from app.policy_builder.testing import (
    GeneratedPolicyTestSuite,
    PolicyTestResult,
    PolicyTestSuite,
    PolicyTestSuiteRun,
    generate_policy_tests,
    run_policy_tests,
)
from app.runtime.isolation import (
    IsolatedExecutionError,
    IsolatedExecutionTimeout,
    IsolatedTaskRunner,
    IsolationLimits,
)
from app.security.auth import Permission, Principal, Role
from app.security.dependencies import require_permission
from app.storage.sqlite import (
    PublicationError,
    StorageConflictError,
    StorageNotFoundError,
    StoredPolicyVersion,
)
from app.storage.tenant import TenantScopedRepository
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


def _repo(request: Request) -> TenantScopedRepository:
    repository = getattr(request.state, "tenant_repository", None)
    if repository is None:
        raise HTTPException(
            status_code=503,
            detail="tenant repository is not initialized",
        )
    return cast(TenantScopedRepository, repository)


def _evaluation_paths(request: Request) -> EvaluationPathSandbox:
    sandbox = getattr(request.app.state, "evaluation_paths", None)
    if sandbox is None:
        raise HTTPException(status_code=503, detail="evaluation storage is not configured")
    return cast(EvaluationPathSandbox, sandbox)


def _llm_provider(request: Request) -> StructuredOutputProvider:
    provider = getattr(request.app.state, "llm_provider", None)
    if provider is None:
        raise HTTPException(
            status_code=503,
            detail="live LLM provider is disabled or not configured",
        )
    return cast(StructuredOutputProvider, provider)


def _provider_result_payload(result: ProviderResult[Any]) -> dict[str, Any]:
    return {
        "provider": result.provider,
        "model_name": result.model_name,
        "response_id": result.response_id,
        "request_id": result.request_id,
        "usage": result.usage,
        "metadata": result.metadata,
    }


def _validate_translator_ids(translator_ids: tuple[str, ...]) -> None:
    if len(set(translator_ids)) != len(translator_ids):
        raise HTTPException(status_code=422, detail="translator_ids must be unique")
    if any(not value.strip() for value in translator_ids):
        raise HTTPException(status_code=422, detail="translator_ids must not be blank")


def _run_live_translations(
    request: Request,
    body: LiveTranslationRequest,
) -> tuple[list[dict[str, Any]], list[str]]:
    _validate_translator_ids(body.translator_ids)
    service = ClaimTranslationService(_llm_provider(request))
    translations: list[dict[str, Any]] = []
    raw_outputs: list[str] = []
    for translator_id in body.translator_ids:
        try:
            result = service.translate(
                text=body.text,
                module=body.policy_model,
                translator_id=translator_id,
            )
            accepted = parse_translation_output(result.raw_output, body.policy_model)
            if accepted.envelope.translator_id != translator_id:
                raise TranslationIntakeError(
                    f"translator_id mismatch: expected {translator_id}, "
                    f"got {accepted.envelope.translator_id}"
                )
        except ProviderCallError as error:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "live structured-output provider failed",
                    "reason": error.reason,
                    "retryable": error.retryable,
                },
            ) from error
        except (TranslationIntakeError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail=f"live translation failed deterministic intake: {error}",
            ) from error
        raw_outputs.append(result.raw_output)
        translations.append(
            {
                "translator_id": translator_id,
                "envelope": accepted.envelope.model_dump(mode="json"),
                "canonical_claims": [
                    claim.model_dump(mode="json") for claim in accepted.canonical_claims
                ],
                "provider_result": _provider_result_payload(result),
            }
        )
    return translations, raw_outputs


def _raise_evaluation_error(error: Exception, *, status_code: int = 422) -> NoReturn:
    if isinstance(error, (EvaluationPathError, FileNotFoundError, FileExistsError)):
        detail = "evaluation path is invalid or unavailable"
    else:
        detail = str(error)
    raise HTTPException(status_code=status_code, detail=detail) from error


def _principal(request: Request) -> Principal:
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise HTTPException(status_code=401, detail="authentication context is unavailable")
    return cast(Principal, principal)


def _actor(request: Request) -> str:
    return _principal(request).user_id


def _attestation_secret() -> str:
    secret = os.getenv("POLICYPROOF_ATTESTATION_SECRET")
    if secret is None or len(secret.encode("utf-8")) < 32:
        raise HTTPException(
            status_code=503,
            detail="POLICYPROOF_ATTESTATION_SECRET must contain at least 32 bytes",
        )
    return secret


def _require_current_tenant(request: Request, tenant_id: str) -> None:
    if _principal(request).tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail=f"tenant not found: {tenant_id}")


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
        "application_version": __version__,
        "checkpoint_version": "0.11.5",
    }


@router.get(
    "/llm/status",
    dependencies=[Depends(require_permission(Permission.READ))],
)
def llm_status(request: Request) -> dict[str, Any]:
    provider = getattr(request.app.state, "llm_provider", None)
    if provider is None:
        return {
            "enabled": False,
            "provider": None,
            "model_name": None,
            "api_mode": None,
            "cache_enabled": False,
            "credential_source": None,
        }
    base_provider = getattr(provider, "provider", provider)
    provider_name = getattr(provider, "provider_name", None)
    return {
        "enabled": True,
        "provider": provider_name,
        "model_name": getattr(provider, "model_name", None),
        "api_mode": getattr(base_provider, "api_mode", None),
        "cache_enabled": hasattr(provider, "cache"),
        "credential_source": (
            "server_environment"
            if provider_name in {"openai", "ollama"}
            else "injected_provider"
        ),
    }


@router.post(
    "/translations/live",
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def translate_live(body: LiveTranslationRequest, request: Request) -> dict[str, Any]:
    translations, _ = _run_live_translations(request, body)
    return {
        "policy_model_id": body.policy_model.module_id,
        "translations": translations,
    }


@router.post(
    "/verifications/ensemble-live",
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def verify_ensemble_live(body: LiveEnsembleRequest, request: Request) -> dict[str, Any]:
    translations, raw_outputs = _run_live_translations(request, body)
    try:
        verification = verify_translation_ensemble(
            body.policy_model,
            raw_outputs,
            required_agreement=body.required_agreement,
            timeout_ms=body.timeout_ms,
            high_assurance=body.high_assurance,
            secondary_timeout_ms=body.secondary_timeout_ms,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {
        "policy_model_id": body.policy_model.module_id,
        "translations": translations,
        "verification": verification.model_dump(mode="json"),
    }


@router.post(
    "/verifications",
    response_model=VerificationResult,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def verify(request: VerificationRequest) -> VerificationResult:
    return verify_claim(
        request.policy_model,
        request.claim,
        timeout_ms=request.timeout_ms,
        high_assurance=request.high_assurance,
        secondary_timeout_ms=request.secondary_timeout_ms,
    )


@router.post("/policy-models/lint", dependencies=[Depends(require_permission(Permission.VERIFY))])
def lint(request: LintRequest) -> dict[str, list[LintFinding]]:
    return {
        "findings": lint_module(
            request.policy_model,
            timeout_ms=request.timeout_ms,
        )
    }


@router.post(
    "/policy-models/render",
    response_model=RenderResponse,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def render(request: RenderRequest) -> RenderResponse:
    return RenderResponse(text=render_module(request.policy_model))


@router.post(
    "/policy-models/smtlib",
    response_model=RenderResponse,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def render_smtlib(request: RenderRequest) -> RenderResponse:
    return RenderResponse(text=policy_to_smt2(request.policy_model))


@router.post("/translations/cluster", dependencies=[Depends(require_permission(Permission.VERIFY))])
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


@router.post(
    "/translations/validate", dependencies=[Depends(require_permission(Permission.VERIFY))]
)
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


@router.post(
    "/verifications/ensemble",
    response_model=EnsembleVerificationResult,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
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
    dependencies=[Depends(require_permission(Permission.VERIFY))],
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


@router.post(
    "/documents",
    status_code=201,
    response_model=NormalizedDocument,
    dependencies=[Depends(require_permission(Permission.EDIT_POLICY))],
)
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
        _repo(request).save_document(document, actor=_actor(request))
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return document


@router.post(
    "/documents/structured",
    status_code=201,
    response_model=StructuredDocument,
    dependencies=[Depends(require_permission(Permission.EDIT_POLICY))],
)
def ingest_structured_document(
    body: StructuredDocumentIngestRequest,
    request: Request,
) -> StructuredDocument:
    try:
        structured = parse_source_payload(
            body,
            ocr_provider=getattr(request.app.state, "ocr_provider", None),
        )
        return _repo(request).save_structured_document(structured, actor=_actor(request))
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (ValueError, RuntimeError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/documents", dependencies=[Depends(require_permission(Permission.READ))])
def list_documents(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return {"documents": _repo(request).list_documents(limit=limit)}


@router.get(
    "/documents/{document_id}/structure",
    response_model=StructuredDocument,
    dependencies=[Depends(require_permission(Permission.READ))],
)
def get_document_structure(document_id: str, request: Request) -> StructuredDocument:
    try:
        return _repo(request).get_structured_document(document_id)
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"structured document not found: {document_id}",
        ) from error


@router.get(
    "/documents/{document_id}",
    response_model=NormalizedDocument,
    dependencies=[Depends(require_permission(Permission.READ))],
)
def get_document(document_id: str, request: Request) -> NormalizedDocument:
    try:
        return _repo(request).get_document(document_id)
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"document not found: {document_id}",
        ) from error


@router.get("/schemas/policy-unit", dependencies=[Depends(require_permission(Permission.READ))])
def policy_unit_schema() -> dict[str, Any]:
    return PolicyUnitEnvelope.model_json_schema()


@router.post(
    "/policy-units/formalize-live",
    dependencies=[Depends(require_permission(Permission.EDIT_POLICY))],
)
def formalize_policy_unit_live(
    body: LivePolicyUnitFormalizationRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        document = _repo(request).get_document(body.document_id)
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"document not found: {body.document_id}",
        ) from error

    service = PolicyUnitFormalizationService(_llm_provider(request))
    try:
        result = service.propose_via_discourse(
            document=document,
            span_ids=list(body.span_ids),
            proposal_id=body.proposal_id,
            proposer_id=body.proposer_id,
            base_module=body.base_policy_model,
        )
        envelope, diagnostics, provisional = diagnose_policy_unit(
            result.raw_output,
            document,
            base_module=body.base_policy_model,
        )
        if envelope is not None:
            if envelope.proposal_id != body.proposal_id:
                raise ValueError(
                    f"proposal_id mismatch: expected {body.proposal_id}, got {envelope.proposal_id}"
                )
            if envelope.proposer_id != body.proposer_id:
                raise ValueError(
                    f"proposer_id mismatch: expected {body.proposer_id}, got {envelope.proposer_id}"
                )
            if tuple(envelope.span_ids) != body.span_ids:
                raise ValueError("span_ids mismatch between request and provider response")
    except ProviderCallError as error:
        raise HTTPException(
            status_code=503,
            detail={
                "message": "live structured-output provider failed",
                "reason": error.reason,
                "retryable": error.retryable,
            },
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=f"live policy-unit proposal failed deterministic intake: {error}",
        ) from error

    accepted = envelope is not None and not any(
        item.severity == DiagnosticSeverity.ERROR for item in diagnostics
    )
    return {
        "accepted": accepted,
        "proposal": None if envelope is None else envelope.model_dump(mode="json"),
        "diagnostics": [item.model_dump(mode="json") for item in diagnostics],
        "provisional_policy_model": (
            None if provisional is None else provisional.model_dump(mode="json")
        ),
        "provider_result": _provider_result_payload(result),
    }


@router.post(
    "/policy-units/diagnose", dependencies=[Depends(require_permission(Permission.EDIT_POLICY))]
)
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


@router.post(
    "/policy-units/validate", dependencies=[Depends(require_permission(Permission.EDIT_POLICY))]
)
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


@router.post(
    "/policy-models/versions",
    status_code=201,
    dependencies=[Depends(require_permission(Permission.EDIT_POLICY))],
)
def create_policy_version(
    body: PolicyVersionCreateRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        version = _repo(request).create_policy_version(
            body.policy_model,
            actor=_actor(request),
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


@router.get(
    "/policy-models/{model_id}/versions",
    dependencies=[Depends(require_permission(Permission.READ))],
)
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
    dependencies=[Depends(require_permission(Permission.READ))],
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


@router.post(
    "/policy-models/versions/{version_id}/publish",
    dependencies=[Depends(require_permission(Permission.PUBLISH_POLICY))],
)
def publish_policy_version(
    version_id: str,
    body: PublishPolicyVersionRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        version = _repo(request).publish_policy_version(
            version_id,
            actor=_actor(request),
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


@router.post(
    "/policy-models/{model_id}/builds",
    status_code=201,
    dependencies=[Depends(require_permission(Permission.EDIT_POLICY))],
)
def create_policy_build(
    model_id: str,
    body: PolicyBuildCreateRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        build = _repo(request).create_policy_build(
            model_id=model_id,
            document_id=body.document_id,
            actor=_actor(request),
            base_version_id=body.base_version_id,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return build.model_dump(mode="json")


@router.post("/build-jobs/lease", dependencies=[Depends(require_permission(Permission.RUN_WORKER))])
def lease_build_job(body: SpanJobLeaseRequest, request: Request) -> dict[str, Any]:
    job = _repo(request).lease_next_span_job(
        worker_id=body.worker_id,
        lease_seconds=body.lease_seconds,
        build_id=body.build_id,
    )
    return {"job": None if job is None else job.model_dump(mode="json")}


@router.post(
    "/build-jobs/{job_id}/heartbeat",
    dependencies=[Depends(require_permission(Permission.RUN_WORKER))],
)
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


@router.post(
    "/build-jobs/{job_id}/fail", dependencies=[Depends(require_permission(Permission.RUN_WORKER))]
)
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
            actor=_actor(request),
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return job.model_dump(mode="json")


@router.get("/builds/{build_id}", dependencies=[Depends(require_permission(Permission.READ))])
def get_policy_build(build_id: str, request: Request) -> dict[str, Any]:
    try:
        return _repo(request).get_policy_build(build_id).model_dump(mode="json")
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=f"build not found: {build_id}") from error


@router.post(
    "/builds/{build_id}/spans/{span_id}",
    dependencies=[Depends(require_permission(Permission.RUN_WORKER))],
)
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
            actor=_actor(request),
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return build.model_dump(mode="json")


@router.post(
    "/builds/{build_id}/compose", dependencies=[Depends(require_permission(Permission.EDIT_POLICY))]
)
def compose_policy_build(
    build_id: str,
    body: ComposeBuildRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        build = compose_build(
            _repo(request),
            build_id=build_id,
            actor=_actor(request),
            merge_decisions=body.merge_decisions,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return build.model_dump(mode="json")


@router.post(
    "/builds/{build_id}/versions",
    status_code=201,
    dependencies=[Depends(require_permission(Permission.EDIT_POLICY))],
)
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
            actor=_actor(request),
            note=body.note,
            parent_version_id=build.base_version_id,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return _version_payload(version)


@router.get(
    "/policy-models/versions/{version_id}/review",
    dependencies=[Depends(require_permission(Permission.READ))],
)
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


@router.post(
    "/policy-models/versions/{version_id}/rules/{rule_id}",
    status_code=201,
    dependencies=[Depends(require_permission(Permission.EDIT_POLICY))],
)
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
            actor=_actor(request),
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
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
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
            reviewer=_actor(request),
            rationale=body.rationale,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (StorageConflictError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get(
    "/policy-models/versions/{version_id}/reviews",
    response_model=ReviewSummary,
    dependencies=[Depends(require_permission(Permission.READ))],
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
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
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
            created_by=_actor(request),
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
    dependencies=[Depends(require_permission(Permission.READ))],
)
def list_policy_test_suites(version_id: str, request: Request) -> list[PolicyTestSuite]:
    try:
        return _repo(request).list_policy_test_suites(version_id)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post(
    "/policy-models/test-suites/{suite_id}/status",
    response_model=PolicyTestSuite,
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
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
            actor=_actor(request),
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post(
    "/policy-models/test-suites/{suite_id}/runs",
    status_code=201,
    response_model=PolicyTestSuiteRun,
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
)
def execute_policy_test_suite(
    suite_id: str,
    body: PolicyTestSuiteExecuteRequest,
    request: Request,
) -> PolicyTestSuiteRun:
    try:
        return _repo(request).run_policy_test_suite(
            suite_id=suite_id,
            runner=_actor(request),
            timeout_ms=body.timeout_ms,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post(
    "/policy-models/source-coverage",
    response_model=SourceCoverageReport,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def source_coverage(body: SourceCoverageRequest) -> SourceCoverageReport:
    return compute_source_coverage(
        body.document,
        body.policy_model,
        minimum_accounted_ratio=body.minimum_accounted_ratio,
    )


@router.post(
    "/policy-models/semantic-diff",
    response_model=PolicySemanticDiff,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def semantic_diff(body: PolicySemanticDiffRequest) -> PolicySemanticDiff:
    return compare_policy_models(
        body.before,
        body.after,
        regression_claims=body.regression_claims,
        timeout_ms=body.timeout_ms,
    )


@router.post(
    "/policy-models/tests",
    response_model=list[PolicyTestResult],
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def run_tests(body: PolicyTestRunRequest) -> list[PolicyTestResult]:
    return list(run_policy_tests(body.policy_model, body.tests, timeout_ms=body.timeout_ms))


@router.post(
    "/policy-models/tests/generate",
    response_model=GeneratedPolicyTestSuite,
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
)
def generate_tests(body: PolicyTestGenerateRequest) -> GeneratedPolicyTestSuite:
    return generate_policy_tests(body.policy_model, timeout_ms=body.timeout_ms)


@router.post(
    "/verifications/recorded",
    status_code=201,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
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
        actor=_actor(request),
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
    repository.save_verification_bundle(bundle, actor=_actor(request))
    return {
        "verification_id": stored.verification_id,
        "result": result.model_dump(mode="json"),
        "bundle_hash": bundle.bundle_hash,
    }


@router.get(
    "/verifications/{verification_id}/bundle",
    response_model=VerificationBundle,
    dependencies=[Depends(require_permission(Permission.READ))],
)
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


@router.post(
    "/verifications/refine-replay",
    response_model=AnswerRefinementResult,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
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
        actor=_actor(request),
    )
    return stored.result


@router.get(
    "/refinements/{refinement_id}",
    response_model=AnswerRefinementResult,
    dependencies=[Depends(require_permission(Permission.READ))],
)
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
    dependencies=[Depends(require_permission(Permission.VERIFY))],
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


@router.post(
    "/evaluations/run",
    response_model=EvaluationReport,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def evaluate(body: EvaluationRunRequest) -> EvaluationReport:
    return run_evaluation(
        body.cases,
        timeout_ms=body.timeout_ms,
        high_assurance=body.high_assurance,
        secondary_timeout_ms=body.secondary_timeout_ms,
    )


@router.post(
    "/evaluations/pilot",
    response_model=PilotBenchmarkReport,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def run_pilot_evaluation(body: PilotBenchmarkRunRequest, request: Request) -> PilotBenchmarkReport:
    try:
        paths = _evaluation_paths(request)
        return run_pilot_benchmark(
            paths.input_directory(body.corpus_root),
            paths.input_file(body.manifest_path),
            limit=body.limit,
            timeout_ms=body.timeout_ms,
            high_assurance=body.high_assurance,
        )
    except (EvaluationPathError, FileNotFoundError, ValueError) as error:
        _raise_evaluation_error(error, status_code=422)


@router.post(
    "/evaluations/benchmark-fixture",
    response_model=BenchmarkPackageManifest,
    dependencies=[Depends(require_permission(Permission.MANAGE_TENANT))],
)
def generate_benchmark_fixture(
    body: BenchmarkFixtureGenerateRequest, request: Request
) -> BenchmarkPackageManifest:
    try:
        paths = _evaluation_paths(request)
        return generate_fixture_benchmark_package(
            paths.input_directory(body.corpus_root),
            paths.output_directory(body.output_root),
            case_count=body.case_count,
            seed=body.seed,
            overwrite=body.overwrite,
        )
    except (EvaluationPathError, FileNotFoundError, FileExistsError, ValueError) as error:
        _raise_evaluation_error(error, status_code=422)


@router.post(
    "/evaluations/benchmark-validate",
    response_model=BenchmarkValidationReport,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def validate_benchmark_package(
    body: BenchmarkPackageValidateRequest, request: Request
) -> BenchmarkValidationReport:
    try:
        paths = _evaluation_paths(request)
        corpus_root = None if body.corpus_root is None else paths.input_directory(body.corpus_root)
        return BenchmarkPackageStore(paths.input_directory(body.benchmark_root)).verify_integrity(
            source_corpus_root=corpus_root,
            leakage_threshold=body.leakage_threshold,
        )
    except (EvaluationPathError, FileNotFoundError, ValueError) as error:
        _raise_evaluation_error(error, status_code=422)


@router.post(
    "/evaluations/live-certification-replay",
    response_model=LiveCertificationRun,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def live_certification_replay(
    body: LiveCertificationReplayRequest, request: Request
) -> LiveCertificationRun:
    try:
        paths = _evaluation_paths(request)
        return run_corpus_live_certification_replay(
            str(paths.input_directory(body.corpus_root)),
            str(paths.input_directory(body.benchmark_root)),
            run_id=body.run_id,
            split=body.split,
            limit=body.limit,
            repetitions=body.repetitions,
            timeout_ms=body.timeout_ms,
        )
    except (EvaluationPathError, FileNotFoundError, ValueError) as error:
        _raise_evaluation_error(error, status_code=422)


@router.post(
    "/evaluations/annotation-projects",
    response_model=AnnotationProject,
    dependencies=[Depends(require_permission(Permission.MANAGE_TENANT))],
)
def create_annotation_project(
    request: Request,
    body: AnnotationProjectCreateRequest,
) -> AnnotationProject:
    try:
        paths = _evaluation_paths(request)
        project, cases = create_project_definition(
            name=body.name,
            benchmark_root=paths.input_directory(body.benchmark_root),
            corpus_root=paths.input_directory(body.corpus_root),
            created_by=_actor(request),
            required_annotations_per_case=body.required_annotations_per_case,
        )
        return _repo(request).create_annotation_project(project, cases, actor=_actor(request))
    except (EvaluationPathError, FileNotFoundError, ValueError, StorageConflictError) as error:
        _raise_evaluation_error(error, status_code=422)


@router.get(
    "/evaluations/annotation-projects",
    response_model=tuple[AnnotationProject, ...],
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
)
def list_annotation_projects(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
) -> tuple[AnnotationProject, ...]:
    return _repo(request).list_annotation_projects(limit=limit)


@router.get(
    "/evaluations/annotation-projects/{project_id}",
    response_model=AnnotationProject,
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
)
def get_annotation_project(request: Request, project_id: str) -> AnnotationProject:
    try:
        return _repo(request).get_annotation_project(project_id)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post(
    "/evaluations/annotation-projects/{project_id}/status",
    response_model=AnnotationProject,
    dependencies=[Depends(require_permission(Permission.MANAGE_TENANT))],
)
def set_annotation_project_status(
    request: Request,
    project_id: str,
    body: AnnotationProjectStatusRequest,
) -> AnnotationProject:
    try:
        return _repo(request).set_annotation_project_status(
            project_id,
            body.status,
            actor=_actor(request),
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/evaluations/annotation-projects/{project_id}/assignments/next",
    response_model=BlindCaseView | None,
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
)
def claim_annotation_case(
    request: Request,
    project_id: str,
    body: AnnotationAssignmentClaimRequest,
) -> BlindCaseView | None:
    actor = _actor(request)
    try:
        assignment = _repo(request).claim_annotation_assignment(
            project_id=project_id,
            annotator_id=actor,
            split=None if body.split is None else body.split.value,
            actor=actor,
        )
        if assignment is None:
            return None
        project, case_ref = _repo(request).get_annotation_case_context(
            project_id, assignment.case_id
        )
        return build_blind_case_view(project, assignment, case_ref)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get(
    "/evaluations/annotation-assignments/{assignment_id}",
    response_model=BlindCaseView,
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
)
def get_annotation_case(request: Request, assignment_id: str) -> BlindCaseView:
    try:
        assignment = _repo(request).get_annotation_assignment(assignment_id)
        if assignment.annotator_id != _actor(request):
            raise HTTPException(status_code=404, detail="assignment not found")
        project, case_ref = _repo(request).get_annotation_case_context(
            assignment.project_id, assignment.case_id
        )
        return build_blind_case_view(project, assignment, case_ref)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post(
    "/evaluations/annotation-assignments/{assignment_id}/annotation",
    response_model=CaseAnnotation,
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
)
def submit_annotation(
    request: Request,
    assignment_id: str,
    body: CaseAnnotationSubmitRequest,
) -> CaseAnnotation:
    actor = _actor(request)
    if body.annotation.annotator_id != actor:
        raise HTTPException(status_code=422, detail="annotator_id must match authenticated user")
    try:
        return _repo(request).submit_case_annotation(
            assignment_id=assignment_id,
            annotation=body.annotation,
            actor=actor,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (StorageConflictError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/evaluations/annotation-assignments/{assignment_id}/release",
    response_model=dict[str, Any],
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
)
def release_annotation_assignment(request: Request, assignment_id: str) -> dict[str, Any]:
    try:
        assignment = _repo(request).release_annotation_assignment(
            assignment_id,
            annotator_id=_actor(request),
            actor=_actor(request),
        )
        return assignment.model_dump(mode="json")
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StorageConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get(
    "/evaluations/annotation-projects/{project_id}/progress",
    response_model=AnnotationProjectProgress,
    dependencies=[Depends(require_permission(Permission.REVIEW_POLICY))],
)
def annotation_project_progress(
    request: Request,
    project_id: str,
) -> AnnotationProjectProgress:
    try:
        return _repo(request).get_annotation_project_progress(project_id)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get(
    "/evaluations/annotation-projects/{project_id}/adjudication-queue",
    response_model=tuple[AdjudicationQueueItem, ...],
    dependencies=[Depends(require_permission(Permission.PUBLISH_POLICY))],
)
def adjudication_queue(
    request: Request,
    project_id: str,
) -> tuple[AdjudicationQueueItem, ...]:
    try:
        return _repo(request).get_adjudication_queue(project_id)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post(
    "/evaluations/annotation-projects/{project_id}/adjudications",
    response_model=CaseAdjudication,
    dependencies=[Depends(require_permission(Permission.PUBLISH_POLICY))],
)
def submit_adjudication(
    request: Request,
    project_id: str,
    body: CaseAdjudicationSubmitRequest,
) -> CaseAdjudication:
    if body.adjudication.adjudicator_id != _actor(request):
        raise HTTPException(status_code=422, detail="adjudicator_id must match authenticated user")
    try:
        return _repo(request).submit_case_adjudication(
            project_id=project_id,
            adjudication=body.adjudication,
            actor=_actor(request),
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (StorageConflictError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/evaluations/annotation-projects/{project_id}/export",
    response_model=AnnotationExportResult,
    dependencies=[Depends(require_permission(Permission.PUBLISH_POLICY))],
)
def export_annotation_project(
    request: Request,
    project_id: str,
    body: AnnotationProjectExportRequest,
) -> AnnotationExportResult:
    try:
        project = _repo(request).get_annotation_project(project_id)
        if project.status.value not in {"FROZEN", "SEALED"}:
            raise StorageConflictError("project must be frozen before export")
        return export_annotation_project_package(
            project,
            _repo(request).list_annotation_project_cases(project_id),
            _repo(request).list_case_annotations(project_id),
            _repo(request).list_case_adjudications(project_id),
            _evaluation_paths(request).output_directory(body.output_root),
            overwrite=body.overwrite,
        )
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (StorageConflictError, EvaluationPathError, FileExistsError, ValueError) as error:
        _raise_evaluation_error(error, status_code=409)


@router.post(
    "/evaluations/certification-drift",
    response_model=CertificationDriftReport,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def certification_drift(body: CertificationDriftRequest) -> CertificationDriftReport:
    return compare_certification_runs(body.baseline, body.candidate)


@router.post(
    "/evaluations/release-attestations",
    response_model=ReleaseAttestation,
    dependencies=[Depends(require_permission(Permission.PUBLISH_POLICY))],
)
def issue_release_attestation(
    request: Request,
    body: ReleaseAttestationCreateRequest,
) -> ReleaseAttestation:
    if not body.certification.passed:
        raise HTTPException(
            status_code=422, detail="certification run must pass before attestation"
        )
    try:
        return create_release_attestation(
            project_id=body.project_id,
            benchmark_content_sha256=body.benchmark_content_sha256,
            certification=body.certification,
            issued_by=_actor(request),
            claims=body.claims,
            secret=_attestation_secret(),
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/evaluations/release-attestations/verify",
    response_model=dict[str, bool],
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def verify_attestation(body: ReleaseAttestationVerifyRequest) -> dict[str, bool]:
    return {"valid": verify_release_attestation(body.attestation, secret=_attestation_secret())}


@router.get("/audit-events", dependencies=[Depends(require_permission(Permission.VIEW_AUDIT))])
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


@router.get(
    "/audit-events/verify", dependencies=[Depends(require_permission(Permission.VIEW_AUDIT))]
)
def verify_audit_events(request: Request, full: bool = Query(default=False)) -> dict[str, bool]:
    return {"chain_valid": _repo(request).verify_audit_chain(force=True, full=full)}


@router.get("/session", dependencies=[Depends(require_permission(Permission.READ))])
def session(request: Request) -> dict[str, Any]:
    principal = _principal(request)
    return {
        "user_id": principal.user_id,
        "tenant_id": principal.tenant_id,
        "roles": [role.value for role in principal.roles],
        "permissions": sorted(permission.value for permission in principal.permissions),
        "email": principal.email,
        "token_id": principal.token_id,
        "expires_at": principal.expires_at,
    }


@router.post(
    "/session/revoke",
    dependencies=[Depends(require_permission(Permission.READ))],
)
def revoke_current_session(request: Request) -> dict[str, Any]:
    principal = _principal(request)
    if principal.token_id is None or principal.expires_at is None:
        raise HTTPException(status_code=409, detail="the current session has no revocable token")
    _repo(request).revoke_token(
        token_id=principal.token_id,
        user_id=principal.user_id,
        expires_at=principal.expires_at,
        actor=principal.user_id,
    )
    return {"revoked": True, "token_id": principal.token_id}


@router.post(
    "/tenants",
    status_code=201,
    dependencies=[Depends(require_permission(Permission.MANAGE_TENANT))],
)
def create_tenant(body: TenantCreateRequest, request: Request) -> dict[str, str]:
    _require_current_tenant(request, body.tenant_id)
    repository = request.app.state.repository
    return repository.create_tenant(
        body.tenant_id,
        name=body.name,
        actor=_actor(request),
    )


@router.post(
    "/tenants/{tenant_id}/users",
    status_code=201,
    dependencies=[Depends(require_permission(Permission.MANAGE_TENANT))],
)
def upsert_tenant_user(
    tenant_id: str,
    body: TenantUserUpsertRequest,
    request: Request,
) -> dict[str, Any]:
    _require_current_tenant(request, tenant_id)
    repository = request.app.state.repository
    return repository.upsert_user(
        body.user_id,
        email=body.email,
        display_name=body.display_name,
        disabled=body.disabled,
        actor=_actor(request),
    )


@router.put(
    "/tenants/{tenant_id}/users/{user_id}/membership",
    dependencies=[Depends(require_permission(Permission.MANAGE_TENANT))],
)
def set_tenant_membership(
    tenant_id: str,
    user_id: str,
    body: TenantMembershipRequest,
    request: Request,
) -> dict[str, Any]:
    _require_current_tenant(request, tenant_id)
    try:
        roles = tuple(Role(item).value for item in body.roles)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=f"unknown role: {error}") from error
    return request.app.state.repository.set_tenant_membership(
        tenant_id=tenant_id,
        user_id=user_id,
        roles=roles,
        actor=_actor(request),
    )


@router.post(
    "/symbols/search",
    response_model=list[SymbolSearchHit],
    dependencies=[Depends(require_permission(Permission.READ))],
)
def symbol_search(
    body: SymbolSearchRequest,
    request: Request,
    response: Response,
) -> list[SymbolSearchHit]:
    embedder = request.app.state.embedding_backend
    if isinstance(embedder, DeterministicHashEmbedder):
        response.headers["Warning"] = (
            '299 PolicyProof "deterministic hash embeddings are an offline fallback, not a semantic model"'
        )
    response.headers["X-PolicyProof-Embedding-Model"] = embedder.model_id
    return list(
        search_symbols(
            body.policy_model,
            body.query,
            limit=body.limit,
            semantic_weight=body.semantic_weight,
            embedder=embedder,
        )
    )


@router.post(
    "/symbols/merge-preview",
    response_model=MergeImpactPreview,
    dependencies=[Depends(require_permission(Permission.EDIT_POLICY))],
)
def symbol_merge_preview(body: SymbolMergePreviewRequest) -> MergeImpactPreview:
    try:
        return preview_symbol_merge(
            body.policy_model,
            source_symbol_id=body.source_symbol_id,
            target_symbol_id=body.target_symbol_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/policy-models/versions/{version_id}/symbol-index",
    dependencies=[Depends(require_permission(Permission.EDIT_POLICY))],
)
def persist_symbol_index(version_id: str, request: Request) -> dict[str, Any]:
    repository = _repo(request)
    try:
        version = repository.get_policy_version(version_id)
    except StorageNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    embedder = request.app.state.embedding_backend
    records = build_symbol_embedding_records(version.module, embedder=embedder)
    count = repository.save_symbol_embeddings(
        model_id=version.model_id,
        policy_semantic_hash=version.semantic_hash,
        records=records,
    )
    return {
        "version_id": version_id,
        "embedding_model": embedder.model_id,
        "dimensions": embedder.dimensions,
        "record_count": count,
        "warning": (
            "Deterministic hash embeddings are an offline fallback and must not be "
            "reported as production semantic embeddings."
            if isinstance(embedder, DeterministicHashEmbedder)
            else None
        ),
    }


@router.post(
    "/verifications/isolated",
    response_model=VerificationResult,
    dependencies=[Depends(require_permission(Permission.VERIFY))],
)
def isolated_verification(body: IsolatedVerificationRequest) -> VerificationResult:
    runner = IsolatedTaskRunner(
        limits=IsolationLimits(
            wall_timeout_seconds=body.wall_timeout_seconds,
            memory_limit_mb=body.memory_limit_mb,
            cpu_limit_seconds=body.cpu_limit_seconds,
        )
    )
    try:
        return runner.verify_claim(
            body.policy_model,
            body.claim,
            timeout_ms=body.timeout_ms,
            high_assurance=body.high_assurance,
            secondary_timeout_ms=body.secondary_timeout_ms or body.timeout_ms,
        )
    except IsolatedExecutionTimeout as error:
        raise HTTPException(status_code=504, detail=str(error)) from error
    except IsolatedExecutionError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
