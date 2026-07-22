from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import Claim, PolicyModule
from app.policy_builder.linting import LintFinding
from app.verifier.agreement import AgreementResult
from app.verifier.models import VerificationResult


class VerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_model: PolicyModule
    claim: Claim
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class LintRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_model: PolicyModule
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class AgreementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_model: PolicyModule
    claims: list[Claim] = Field(min_length=2, max_length=10)


class RenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_model: PolicyModule


class RenderResponse(BaseModel):
    text: str

class TranslationValidationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_model: PolicyModule
    raw_output: str


class EnsembleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_model: PolicyModule
    raw_outputs: list[str] = Field(min_length=1, max_length=10)
    required_agreement: int | None = Field(default=None, ge=1, le=10)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)
