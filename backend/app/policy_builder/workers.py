from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

from app.dsl.ast import PolicyModule
from app.llm.provider import ProviderCallError
from app.llm.services import PolicyUnitFormalizationService
from app.policy_builder.builds import (
    BuildRepository,
    SpanBuildJob,
    submit_span_proposal,
)
from app.policy_builder.intake import PolicyUnitIntakeError


def _known_labels_from_accepted_jobs(jobs: tuple[SpanBuildJob, ...]) -> dict[str, list[str]]:
    """Collect declaration names from this build's already-ACCEPTED span jobs.

    Fed to propose_via_discourse as extra_known_labels so a concept that
    recurs across spans in the same document ("consent obtained", "everyone
    with parental responsibility", ...) is more likely to get reformalized
    with the exact same label text each time -- and therefore land on the
    same symbol_id via the default canonicalizers -- instead of relying on
    policy_builder.composition's Jaccard/exact-name symbol linking to catch
    a paraphrase after the fact, span by span, one job at a time.
    """
    from app.policy_builder.relation_rules import known_labels_from_declarations  # noqa: PLC0415

    all_declarations: list[dict] = []
    for other_job in jobs:
        if other_job.proposal is None:
            continue
        all_declarations.extend(other_job.proposal.get("declarations") or [])
    return known_labels_from_declarations(all_declarations)


class WorkerRepository(BuildRepository, Protocol):
    def lease_next_span_job(
        self,
        *,
        worker_id: str,
        lease_seconds: int = 60,
        build_id: str | None = None,
    ) -> SpanBuildJob | None: ...

    def heartbeat_span_job(
        self,
        *,
        job_id: str,
        worker_id: str,
        lease_seconds: int = 60,
    ) -> SpanBuildJob: ...

    def fail_span_job(
        self,
        *,
        job_id: str,
        worker_id: str,
        error: str,
        actor: str,
    ) -> SpanBuildJob: ...


@dataclass(frozen=True)
class WorkerIterationResult:
    worker_id: str
    job_id: str | None
    build_id: str | None
    status: str
    detail: str | None = None


class PolicyBuildWorker:
    def __init__(
        self,
        *,
        repository: WorkerRepository,
        formalization_service: PolicyUnitFormalizationService,
        worker_id: str,
        lease_seconds: int = 60,
    ) -> None:
        self.repository = repository
        self.formalization_service = formalization_service
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds

    def run_once(self, *, build_id: str | None = None) -> WorkerIterationResult:
        job = self.repository.lease_next_span_job(
            worker_id=self.worker_id,
            lease_seconds=self.lease_seconds,
            build_id=build_id,
        )
        if job is None:
            return WorkerIterationResult(
                worker_id=self.worker_id,
                job_id=None,
                build_id=build_id,
                status="IDLE",
            )
        build = self.repository.get_policy_build(job.build_id)
        document = self.repository.get_document(build.document_id)
        base_module: PolicyModule | None = None
        if build.base_version_id is not None:
            base_module = self.repository.get_policy_version(build.base_version_id).module
        extra_known_labels = _known_labels_from_accepted_jobs(build.jobs)
        try:
            result = self.formalization_service.propose_via_discourse(
                document=document,
                span_ids=[job.span_id],
                proposal_id=f"proposal_{uuid.uuid4().hex}",
                proposer_id=self.worker_id,
                base_module=base_module,
                extra_known_labels=extra_known_labels,
            )
            updated = submit_span_proposal(
                self.repository,
                build_id=job.build_id,
                span_id=job.span_id,
                raw_output=result.raw_output,
                actor=self.worker_id,
            )
            completed = next(item for item in updated.jobs if item.job_id == job.job_id)
            return WorkerIterationResult(
                worker_id=self.worker_id,
                job_id=job.job_id,
                build_id=job.build_id,
                status=completed.status.value,
            )
        except ProviderCallError as error:
            failed = self.repository.fail_span_job(
                job_id=job.job_id,
                worker_id=self.worker_id,
                error=str(error),
                actor=self.worker_id,
            )
            return WorkerIterationResult(
                worker_id=self.worker_id,
                job_id=job.job_id,
                build_id=job.build_id,
                status=failed.status.value,
                detail=str(error),
            )
        except PolicyUnitIntakeError as error:
            failed = self.repository.fail_span_job(
                job_id=job.job_id,
                worker_id=self.worker_id,
                error=str(error),
                actor=self.worker_id,
            )
            return WorkerIterationResult(
                worker_id=self.worker_id,
                job_id=job.job_id,
                build_id=job.build_id,
                status=failed.status.value,
                detail=str(error),
            )
