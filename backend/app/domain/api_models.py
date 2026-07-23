from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.documents.models import NormalizedDocument
from app.documents.structure import SourcePayload
from app.dsl.ast import Claim, PolicyModule, Rule
from app.evaluation.annotation_ops import (
    AnnotationProjectStatus,
    ReleaseAttestation,
)
from app.evaluation.certification import CertificationReplayCase
from app.evaluation.governance import BenchmarkSplit, CaseAdjudication, CaseAnnotation
from app.evaluation.harness import EvaluationCase
from app.evaluation.live_certification import LiveCertificationRun
from app.policy_builder.composition import MergeDecision
from app.policy_builder.review import ReviewDecisionKind, ReviewTargetKind
from app.policy_builder.testing import PolicyTestCase, PolicyTestSuiteStatus


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VerificationRequest(StrictModel):
    policy_model: PolicyModule
    claim: Claim
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)
    high_assurance: bool = False
    secondary_timeout_ms: int | None = Field(default=None, ge=50, le=30_000)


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
    high_assurance: bool = False
    secondary_timeout_ms: int | None = Field(default=None, ge=50, le=30_000)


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
    require_review_decisions: bool = False
    require_tests: bool = False


class PolicyBuildCreateRequest(StrictModel):
    document_id: str
    actor: str
    base_version_id: str | None = None


class SpanProposalSubmitRequest(StrictModel):
    raw_output: str
    actor: str


class ComposeBuildRequest(StrictModel):
    actor: str
    merge_decisions: tuple[MergeDecision, ...] = ()


class CreateVersionFromBuildRequest(StrictModel):
    actor: str
    note: str | None = None


class RuleEditRequest(StrictModel):
    replacement: Rule
    actor: str
    note: str | None = None


class PolicyTestRunRequest(StrictModel):
    policy_model: PolicyModule
    tests: list[PolicyTestCase] = Field(min_length=1, max_length=500)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class PolicyTestGenerateRequest(StrictModel):
    policy_model: PolicyModule
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class RecordedVerificationRequest(StrictModel):
    policy_model: PolicyModule
    claim: Claim
    actor: str
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)
    high_assurance: bool = False
    secondary_timeout_ms: int | None = Field(default=None, ge=50, le=30_000)


class EvaluationRunRequest(StrictModel):
    cases: list[EvaluationCase] = Field(min_length=1, max_length=2_000)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)
    high_assurance: bool = False
    secondary_timeout_ms: int | None = Field(default=None, ge=50, le=30_000)


class RefinementReplayRequest(StrictModel):
    policy_model: PolicyModule
    question: str = Field(min_length=1, max_length=20_000)
    initial_answer: str = Field(min_length=1, max_length=20_000)
    revision_outputs: list[str] = Field(default_factory=list, max_length=10)
    translation_rounds: list[list[str]] = Field(min_length=1, max_length=11)
    required_agreement: int | None = Field(default=None, ge=1, le=10)
    max_iterations: int = Field(default=3, ge=0, le=10)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)
    high_assurance: bool = False
    secondary_timeout_ms: int | None = Field(default=None, ge=50, le=30_000)
    source_text_by_span: dict[str, str] = Field(default_factory=dict)
    actor: str = "USER"


class SourceCoverageRequest(StrictModel):
    policy_model: PolicyModule
    document: NormalizedDocument
    minimum_accounted_ratio: float = Field(default=0.95, ge=0, le=1)


class PolicySemanticDiffRequest(StrictModel):
    before: PolicyModule
    after: PolicyModule
    regression_claims: tuple[Claim, ...] = ()
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class StructuredDocumentIngestRequest(SourcePayload):
    actor: str = "USER"


class ReviewDecisionRequest(StrictModel):
    target_kind: ReviewTargetKind
    target_id: str
    decision: ReviewDecisionKind
    reviewer: str = Field(min_length=1)
    rationale: str = Field(min_length=1, max_length=10_000)


class PolicyTestSuiteCreateRequest(StrictModel):
    name: str = Field(min_length=1, max_length=500)
    cases: tuple[PolicyTestCase, ...] = Field(min_length=1, max_length=2_000)
    created_by: str = Field(min_length=1)
    mandatory: bool = True
    activate: bool = False


class PolicyTestSuiteStatusRequest(StrictModel):
    status: PolicyTestSuiteStatus
    actor: str = Field(min_length=1)


class PolicyTestSuiteExecuteRequest(StrictModel):
    runner: str = Field(min_length=1)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class SpanJobLeaseRequest(StrictModel):
    worker_id: str = Field(min_length=1)
    lease_seconds: int = Field(default=60, ge=5, le=3_600)
    build_id: str | None = None


class SpanJobHeartbeatRequest(StrictModel):
    worker_id: str = Field(min_length=1)
    lease_seconds: int = Field(default=60, ge=5, le=3_600)


class SpanJobFailRequest(StrictModel):
    worker_id: str = Field(min_length=1)
    error: str = Field(min_length=1, max_length=10_000)
    actor: str = Field(min_length=1)


class TranslationCertificationReplayRequest(StrictModel):
    policy_model: PolicyModule
    cases: tuple[CertificationReplayCase, ...] = Field(min_length=1, max_length=2_000)
    minimum_parse_rate: float = Field(default=1.0, ge=0, le=1)
    minimum_semantic_match_rate: float = Field(default=0.99, ge=0, le=1)
    minimum_stable_case_rate: float = Field(default=0.99, ge=0, le=1)


class TenantCreateRequest(StrictModel):
    tenant_id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=500)


class TenantUserUpsertRequest(StrictModel):
    user_id: str = Field(min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=500)
    display_name: str | None = Field(default=None, max_length=500)
    disabled: bool = False


class TenantMembershipRequest(StrictModel):
    roles: tuple[str, ...] = Field(min_length=1, max_length=20)


class SymbolSearchRequest(StrictModel):
    policy_model: PolicyModule
    query: str = Field(min_length=1, max_length=2_000)
    limit: int = Field(default=5, ge=1, le=50)
    semantic_weight: float = Field(default=0.75, ge=0, le=1)


class SymbolMergePreviewRequest(StrictModel):
    policy_model: PolicyModule
    source_symbol_id: str = Field(min_length=1)
    target_symbol_id: str = Field(min_length=1)


class IsolatedVerificationRequest(VerificationRequest):
    wall_timeout_seconds: float = Field(default=10.0, gt=0, le=300)
    memory_limit_mb: int = Field(default=512, ge=64, le=16_384)
    cpu_limit_seconds: int = Field(default=8, ge=1, le=300)


class PilotBenchmarkRunRequest(StrictModel):
    corpus_root: str = Field(min_length=1, max_length=2_000)
    manifest_path: str = Field(min_length=1, max_length=2_000)
    limit: int | None = Field(default=None, ge=1, le=10_000)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)
    high_assurance: bool = False


class BenchmarkFixtureGenerateRequest(StrictModel):
    corpus_root: str = Field(min_length=1, max_length=2_000)
    output_root: str = Field(min_length=1, max_length=2_000)
    case_count: int = Field(default=1_200, ge=1, le=6_000)
    seed: int = 20_260_719
    overwrite: bool = False


class BenchmarkPackageValidateRequest(StrictModel):
    benchmark_root: str = Field(min_length=1, max_length=2_000)
    corpus_root: str | None = Field(default=None, max_length=2_000)
    leakage_threshold: float = Field(default=0.92, ge=0, le=1)


class LiveCertificationReplayRequest(StrictModel):
    corpus_root: str = Field(min_length=1, max_length=2_000)
    benchmark_root: str = Field(min_length=1, max_length=2_000)
    run_id: str = Field(default="api-replay", min_length=1, max_length=500)
    split: BenchmarkSplit = BenchmarkSplit.TEST
    limit: int | None = Field(default=None, ge=1, le=10_000)
    repetitions: int = Field(default=3, ge=1, le=20)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)


class AnnotationProjectCreateRequest(StrictModel):
    name: str = Field(min_length=1, max_length=500)
    benchmark_root: str = Field(min_length=1, max_length=2_000)
    corpus_root: str = Field(min_length=1, max_length=2_000)
    required_annotations_per_case: int | None = Field(default=None, ge=2, le=10)


class AnnotationProjectStatusRequest(StrictModel):
    status: AnnotationProjectStatus


class AnnotationAssignmentClaimRequest(StrictModel):
    split: BenchmarkSplit | None = None


class CaseAnnotationSubmitRequest(StrictModel):
    annotation: CaseAnnotation


class CaseAdjudicationSubmitRequest(StrictModel):
    adjudication: CaseAdjudication


class AnnotationProjectExportRequest(StrictModel):
    output_root: str = Field(min_length=1, max_length=2_000)
    overwrite: bool = False


class CertificationDriftRequest(StrictModel):
    baseline: LiveCertificationRun
    candidate: LiveCertificationRun


class ReleaseAttestationCreateRequest(StrictModel):
    project_id: str = Field(min_length=1, max_length=500)
    benchmark_content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    certification: LiveCertificationRun
    claims: tuple[str, ...] = Field(min_length=1, max_length=20)


class ReleaseAttestationVerifyRequest(StrictModel):
    attestation: ReleaseAttestation

class LiveTranslationRequest(StrictModel):
    policy_model: PolicyModule
    text: str = Field(min_length=1, max_length=20_000)
    translator_ids: tuple[str, ...] = Field(
        default=("translator_1",),
        min_length=1,
        max_length=10,
    )


class LiveEnsembleRequest(LiveTranslationRequest):
    required_agreement: int | None = Field(default=None, ge=1, le=10)
    timeout_ms: int = Field(default=2_000, ge=50, le=30_000)
    high_assurance: bool = False
    secondary_timeout_ms: int | None = Field(default=None, ge=50, le=30_000)


class LivePolicyUnitFormalizationRequest(StrictModel):
    document_id: str = Field(min_length=1, max_length=500)
    span_ids: tuple[str, ...] = Field(min_length=1, max_length=500)
    proposal_id: str = Field(min_length=1, max_length=500)
    proposer_id: str = Field(min_length=1, max_length=500)
    base_policy_model: PolicyModule | None = None
