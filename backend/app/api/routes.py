from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.domain.api_models import (AgreementRequest, EnsembleRequest, LintRequest, RenderRequest, RenderResponse, TranslationValidationRequest, VerificationRequest)
from app.dsl.renderer import render_module
from app.policy_builder.linting import lint_module
from app.llm.intake import TranslationIntakeError, parse_translation_output
from app.verifier.agreement import cluster_claims
from app.verifier.verification import verify_claim
from app.verifier.ensemble import verify_translation_ensemble

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "dsl_version": "0.1"}


@router.post("/verifications")
def verify(request: VerificationRequest):
    return verify_claim(request.policy_model, request.claim, timeout_ms=request.timeout_ms)


@router.post("/policy-models/lint")
def lint(request: LintRequest):
    return {"findings": lint_module(request.policy_model, timeout_ms=request.timeout_ms)}


@router.post("/policy-models/render", response_model=RenderResponse)
def render(request: RenderRequest):
    return RenderResponse(text=render_module(request.policy_model))


@router.post("/translations/cluster")
def cluster(request: AgreementRequest):
    try:
        return {"clusters": cluster_claims(request.policy_model, request.claims)}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/translations/validate")
def validate_translation(request: TranslationValidationRequest):
    try:
        accepted = parse_translation_output(request.raw_output, request.policy_model)
        return {
            "translator_id": accepted.envelope.translator_id,
            "claims": [item.model_dump(mode="json") for item in accepted.canonical_claims],
            "ambiguities": accepted.envelope.ambiguities,
            "unsupported_fragments": accepted.envelope.unsupported_fragments,
        }
    except TranslationIntakeError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/verifications/ensemble")
def verify_ensemble(request: EnsembleRequest):
    return verify_translation_ensemble(
        request.policy_model,
        request.raw_outputs,
        required_agreement=request.required_agreement,
        timeout_ms=request.timeout_ms,
    )
