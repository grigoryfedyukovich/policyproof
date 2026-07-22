from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from app.dsl.ast import PolicyModule
from app.llm.schemas import PolicyUnitEnvelope
from app.policy_builder.composition import CompositionResult, MergeDecision, compose_policy_units
from app.policy_builder.intake import PolicyUnitIntakeError, parse_policy_unit_output


class BuildStatus(StrEnum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    READY_TO_COMPOSE = "READY_TO_COMPOSE"
    COMPOSED = "COMPOSED"
    FAILED = "FAILED"


class SpanJobStatus(StrEnum):
    PENDING = "PENDING"
    LEASED = "LEASED"
    RETRY_PENDING = "RETRY_PENDING"
    ACCEPTED = "ACCEPTED"
    REPAIR_REQUIRED = "REPAIR_REQUIRED"
    DEAD_LETTER = "DEAD_LETTER"
    FAILED = "FAILED"


class SpanBuildJob(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    job_id: str
    build_id: str
    span_id: str
    ordinal: int
    status: SpanJobStatus
    raw_output: str | None = None
    proposal: dict[str, Any] | None = None
    diagnostics: tuple[dict[str, Any], ...] = ()
    attempts: int = 0
    max_attempts: int = 3
    lease_owner: str | None = None
    lease_expires_at: str | None = None
    last_error: str | None = None
    updated_at: str


class PolicyBuild(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    build_id: str
    model_id: str
    document_id: str
    base_version_id: str | None = None
    status: BuildStatus
    actor: str
    jobs: tuple[SpanBuildJob, ...]
    composition: CompositionResult | None = None
    created_at: str
    updated_at: str


class BuildRepository(Protocol):
    def get_policy_build(self, build_id: str) -> PolicyBuild: ...

    def get_document(self, document_id: str) -> Any: ...

    def get_policy_version(self, version_id: str) -> Any: ...

    def update_policy_build_span(
        self,
        *,
        build_id: str,
        span_id: str,
        status: SpanJobStatus,
        raw_output: str,
        proposal: dict[str, Any] | None,
        diagnostics: list[dict[str, Any]],
        actor: str,
    ) -> PolicyBuild: ...

    def save_policy_build_composition(
        self,
        *,
        build_id: str,
        composition: CompositionResult,
        status: BuildStatus,
        actor: str,
    ) -> PolicyBuild: ...


def submit_span_proposal(
    repository: BuildRepository,
    *,
    build_id: str,
    span_id: str,
    raw_output: str,
    actor: str,
) -> PolicyBuild:
    build = repository.get_policy_build(build_id)
    document = repository.get_document(build.document_id)
    base_module: PolicyModule | None = None
    if build.base_version_id is not None:
        base_module = repository.get_policy_version(build.base_version_id).module
    try:
        accepted = parse_policy_unit_output(raw_output, document, base_module=base_module)
    except PolicyUnitIntakeError as error:
        return repository.update_policy_build_span(
            build_id=build_id,
            span_id=span_id,
            status=SpanJobStatus.REPAIR_REQUIRED,
            raw_output=raw_output,
            proposal=None,
            diagnostics=[item.model_dump(mode="json") for item in error.diagnostics],
            actor=actor,
        )
    if span_id not in accepted.envelope.span_ids:
        diagnostic = {
            "code": "SPAN_JOB_BINDING_MISMATCH",
            "severity": "ERROR",
            "path": "$.span_ids",
            "message": f"proposal for job span {span_id} did not include that span",
            "suggested_action": "Include the exact span ID assigned to this build job.",
            "details": {},
        }
        return repository.update_policy_build_span(
            build_id=build_id,
            span_id=span_id,
            status=SpanJobStatus.REPAIR_REQUIRED,
            raw_output=raw_output,
            proposal=accepted.envelope.model_dump(mode="json"),
            diagnostics=[diagnostic],
            actor=actor,
        )
    return repository.update_policy_build_span(
        build_id=build_id,
        span_id=span_id,
        status=SpanJobStatus.ACCEPTED,
        raw_output=raw_output,
        proposal=accepted.envelope.model_dump(mode="json"),
        diagnostics=[item.model_dump(mode="json") for item in accepted.diagnostics],
        actor=actor,
    )


def compose_build(
    repository: BuildRepository,
    *,
    build_id: str,
    actor: str,
    merge_decisions: tuple[MergeDecision, ...] = (),
) -> PolicyBuild:
    build = repository.get_policy_build(build_id)
    if build.status not in {BuildStatus.READY_TO_COMPOSE, BuildStatus.REVIEW_REQUIRED}:
        raise ValueError("build is not ready for composition")
    if not build.jobs or any(job.status != SpanJobStatus.ACCEPTED for job in build.jobs):
        raise ValueError("at least one accepted span job is required before composition")
    base_module: PolicyModule | None = None
    if build.base_version_id is not None:
        base_module = repository.get_policy_version(build.base_version_id).module
    units = tuple(
        PolicyUnitEnvelope.model_validate(job.proposal)
        for job in build.jobs
        if job.proposal is not None
    )
    composition = compose_policy_units(
        module_id=build.model_id,
        document_ids=(build.document_id,),
        units=units,
        base_module=base_module,
        merge_decisions=merge_decisions,
    )
    status = BuildStatus.REVIEW_REQUIRED if composition.review_required else BuildStatus.COMPOSED
    return repository.save_policy_build_composition(
        build_id=build_id,
        composition=composition,
        status=status,
        actor=actor,
    )
