from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import Claim, PolicyModule


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VerificationRequest(StrictModel):
    policy_model: PolicyModule
    claim: Claim
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class LintRequest(StrictModel):
    policy_model: PolicyModule
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class AgreementRequest(StrictModel):
    policy_model: PolicyModule
    claims: list[Claim] = Field(min_length=2, max_length=20)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class RenderRequest(StrictModel):
    policy_model: PolicyModule


class RenderResponse(StrictModel):
    text: str


class TranslationValidationRequest(StrictModel):
    policy_model: PolicyModule
    raw_output: str


class EnsembleRequest(StrictModel):
    policy_model: PolicyModule
    raw_outputs: list[str] = Field(min_length=1, max_length=10)
    required_agreement: int | None = Field(default=None, ge=1, le=10)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class DocumentIngestRequest(StrictModel):
    source_name: str
    text: str
    media_type: str = "text/plain"
    document_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    actor: str = "USER"


class PolicyUnitDiagnoseRequest(StrictModel):
    document_id: str
    raw_output: str
    base_policy_model: PolicyModule | None = None


class PolicyVersionCreateRequest(StrictModel):
    policy_model: PolicyModule
    actor: str
    note: str | None = None
    parent_version_id: str | None = None


class PublishPolicyVersionRequest(StrictModel):
    actor: str
