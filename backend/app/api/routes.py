from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, HTTPException, Query, Request

from app.documents.models import NormalizedDocument
from app.documents.normalization import normalize_document
from app.domain.api_models import (
    AgreementRequest,
    DocumentIngestRequest,
    EnsembleRequest,
    LintRequest,
    PolicyUnitDiagnoseRequest,
    PolicyVersionCreateRequest,
    PublishPolicyVersionRequest,
    RenderRequest,
    RenderResponse,
    TranslationValidationRequest,
    VerificationRequest,
)
from app.dsl.renderer import render_module
from app.llm.intake import TranslationIntakeError, parse_translation_output
from app.llm.schemas import PolicyUnitEnvelope
from app.policy_builder.intake import (
    DiagnosticSeverity,
    diagnose_policy_unit,
    parse_policy_unit_output,
)
from app.policy_builder.linting import LintFinding, lint_module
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
from app.verifier.ensemble import (
    EnsembleVerificationResult,
    verify_translation_batch_ensemble,
    verify_translation_ensemble,
)
from app.verifier.models import VerificationResult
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
        "application_version": "0.2.1",
    }


@router.post("/verifications", response_model=VerificationResult)
def verify(request: VerificationRequest) -> VerificationResult:
    return verify_claim(
        request.policy_model,
        request.claim,
        timeout_ms=request.timeout_ms,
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
    envelope, diagnostics = diagnose_policy_unit(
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
        )
    except StorageNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=f"policy version not found: {version_id}",
        ) from error
    except PublicationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return _version_payload(version)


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
