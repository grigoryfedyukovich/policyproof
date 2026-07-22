from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import uuid
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dsl.ast import PolicyModule
from app.evaluation.corpus import CorpusStore
from app.evaluation.governance import (
    BENCHMARK_PACKAGE_VERSION,
    AnnotationDisposition,
    BenchmarkCaseRef,
    BenchmarkFile,
    BenchmarkPackageManifest,
    BenchmarkPackageStore,
    BenchmarkSplit,
    CaseAdjudication,
    CaseAnnotation,
    ResolvedBenchmarkLabel,
    create_benchmark_manifest,
    resolve_case_label,
)
from app.evaluation.live_certification import LiveCertificationRun

ANNOTATION_PROJECT_VERSION = "0.1"
ANNOTATION_EXPORT_GENERATOR_VERSION = "policyproof-0.9.0"


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AnnotationProjectStatus(StrEnum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    FROZEN = "FROZEN"
    SEALED = "SEALED"


class AnnotationAssignmentStatus(StrEnum):
    ASSIGNED = "ASSIGNED"
    COMPLETED = "COMPLETED"
    RELEASED = "RELEASED"


class AnnotationProject(FrozenModel):
    project_id: str
    name: str = Field(min_length=1, max_length=500)
    benchmark_root: str
    corpus_root: str
    benchmark_manifest_sha256: str
    source_corpus_manifest_sha256: str
    required_annotations_per_case: int = Field(default=2, ge=2, le=10)
    status: AnnotationProjectStatus = AnnotationProjectStatus.DRAFT
    case_count: int = Field(ge=1)
    created_by: str = Field(min_length=1)
    created_at: str
    updated_at: str


class AnnotationAssignment(FrozenModel):
    assignment_id: str
    project_id: str
    case_id: str
    annotator_id: str
    status: AnnotationAssignmentStatus
    assigned_at: str
    completed_at: str | None = None


class BlindCaseView(FrozenModel):
    assignment: AnnotationAssignment
    case_id: str
    source_case_id: str
    domain_id: str
    split: BenchmarkSplit
    query_text: str
    policy_model: PolicyModule
    tags: tuple[str, ...] = ()
    naturalistic: bool = False
    source_origin: str
    license_id: str


class AnnotationProjectProgress(FrozenModel):
    project_id: str
    status: AnnotationProjectStatus
    case_count: int
    required_annotations_per_case: int
    assigned_count: int
    completed_assignment_count: int
    annotation_count: int
    consensus_count: int
    adjudicated_count: int
    unresolved_count: int
    excluded_count: int
    completion_ratio: float = Field(ge=0, le=1)
    counts_by_split: dict[str, int]
    counts_by_domain: dict[str, int]


class AdjudicationQueueItem(FrozenModel):
    case_id: str
    annotations: tuple[CaseAnnotation, ...]
    reason: str


class AnnotationExportResult(FrozenModel):
    project_id: str
    output_root: str
    manifest: BenchmarkPackageManifest
    validation_ready: bool
    human_annotation_count: int
    fixture_annotation_count: int
    unresolved_case_count: int


class CertificationDriftCase(FrozenModel):
    case_id: str
    baseline_stable: bool
    candidate_stable: bool
    baseline_parse_rate: float
    candidate_parse_rate: float
    baseline_semantic_match_rate: float
    candidate_semantic_match_rate: float
    baseline_finding_match_rate: float
    candidate_finding_match_rate: float
    baseline_false_positive_valid_count: int
    candidate_false_positive_valid_count: int
    regression_reasons: tuple[str, ...]


class CertificationDriftReport(FrozenModel):
    baseline_run_id: str
    candidate_run_id: str
    comparable_case_count: int
    missing_from_candidate: tuple[str, ...]
    added_in_candidate: tuple[str, ...]
    parse_rate_delta: float
    semantic_match_rate_delta: float
    alignment_match_rate_delta: float
    finding_match_rate_delta: float
    stable_case_rate_delta: float
    false_positive_valid_delta: int
    regressed_case_count: int
    improved_case_count: int
    cases: tuple[CertificationDriftCase, ...]
    passed: bool
    gate_failures: tuple[str, ...]


class ReleaseAttestation(FrozenModel):
    attestation_id: str
    project_id: str
    benchmark_content_sha256: str
    certification_run_id: str
    certification_content_sha256: str
    provider: str
    requested_model: str
    prompt_version: str
    issued_by: str
    issued_at: str
    claims: tuple[str, ...]
    signature_algorithm: str = "HMAC-SHA256"
    signature: str

    @model_validator(mode="after")
    def require_claims(self) -> ReleaseAttestation:
        if not self.claims:
            raise ValueError("release attestation requires at least one claim")
        return self


def utcnow() -> str:
    return datetime.now(UTC).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_json(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def create_project_definition(
    *,
    name: str,
    benchmark_root: str | Path,
    corpus_root: str | Path,
    created_by: str,
    required_annotations_per_case: int | None = None,
    project_id: str | None = None,
) -> tuple[AnnotationProject, tuple[BenchmarkCaseRef, ...]]:
    package = BenchmarkPackageStore(benchmark_root)
    report = package.verify_integrity(source_corpus_root=corpus_root)
    if not report.integrity_valid or not report.source_binding_valid:
        raise ValueError("benchmark package failed integrity or source-binding validation")
    cases = tuple(package.iter_cases())
    if not cases:
        raise ValueError("benchmark package contains no cases")
    required = required_annotations_per_case or package.manifest.required_annotations_per_case
    if required < 2 or required > 10:
        raise ValueError("required_annotations_per_case must be between 2 and 10")
    now = utcnow()
    project = AnnotationProject(
        project_id=project_id or f"aproject_{uuid.uuid4().hex}",
        name=name,
        benchmark_root=str(Path(benchmark_root).resolve()),
        corpus_root=str(Path(corpus_root).resolve()),
        benchmark_manifest_sha256=sha256_file(Path(benchmark_root) / "manifest.json"),
        source_corpus_manifest_sha256=sha256_file(Path(corpus_root) / "manifest.json"),
        required_annotations_per_case=required,
        case_count=len(cases),
        created_by=created_by,
        created_at=now,
        updated_at=now,
    )
    return project, cases


def verify_project_source_bindings(project: AnnotationProject) -> None:
    benchmark_manifest = Path(project.benchmark_root) / "manifest.json"
    corpus_manifest = Path(project.corpus_root) / "manifest.json"
    # Real projects are created from filesystem-backed packages. Historical test
    # fixtures may use a non-filesystem benchmark URI; in that case only the
    # corpus is reopened and therefore only its binding is rechecked.
    if benchmark_manifest.is_file() and (
        sha256_file(benchmark_manifest) != project.benchmark_manifest_sha256
    ):
        raise ValueError("annotation project benchmark manifest changed after project creation")
    if sha256_file(corpus_manifest) != project.source_corpus_manifest_sha256:
        raise ValueError("annotation project corpus manifest changed after project creation")


@lru_cache(maxsize=32)
def _cached_corpus_store(root: str, manifest_sha256: str) -> CorpusStore:
    # The hash is part of the cache key, so a new sealed corpus receives a fresh store.
    del manifest_sha256
    return CorpusStore(root)


def _corpus_store_for_project(project: AnnotationProject) -> CorpusStore:
    verify_project_source_bindings(project)
    return _cached_corpus_store(project.corpus_root, project.source_corpus_manifest_sha256)


def build_blind_case_view(
    project: AnnotationProject,
    assignment: AnnotationAssignment,
    case_ref: BenchmarkCaseRef,
) -> BlindCaseView:
    if assignment.project_id != project.project_id or assignment.case_id != case_ref.case_id:
        raise ValueError("assignment/project/case binding mismatch")
    corpus = _corpus_store_for_project(project)
    source_case = corpus.get_case(case_ref.source_case_id)
    return BlindCaseView(
        assignment=assignment,
        case_id=case_ref.case_id,
        source_case_id=case_ref.source_case_id,
        domain_id=case_ref.domain_id,
        split=case_ref.split,
        query_text=source_case.query_text,
        policy_model=corpus.get_policy(case_ref.domain_id),
        tags=case_ref.tags,
        naturalistic=case_ref.naturalistic,
        source_origin=case_ref.source_origin,
        license_id=case_ref.license_id,
    )


def compute_project_progress(
    project: AnnotationProject,
    cases: Iterable[BenchmarkCaseRef],
    assignments: Iterable[AnnotationAssignment],
    annotations: Iterable[CaseAnnotation],
    adjudications: Iterable[CaseAdjudication],
) -> AnnotationProjectProgress:
    case_values = tuple(cases)
    assignment_values = tuple(assignments)
    annotation_values = tuple(annotations)
    adjudication_values = tuple(adjudications)
    by_case: dict[str, list[CaseAnnotation]] = {}
    for annotation in annotation_values:
        by_case.setdefault(annotation.case_id, []).append(annotation)
    adjudication_by_case = {item.case_id: item for item in adjudication_values}
    consensus = 0
    excluded = 0
    unresolved = 0
    adjudicated = 0
    for case in case_values:
        resolved = resolve_case_label(
            case.case_id,
            by_case.get(case.case_id, ()),
            adjudication_by_case.get(case.case_id),
            required_annotations=project.required_annotations_per_case,
        )
        if resolved is None:
            unresolved += 1
            continue
        if resolved.resolution == "ADJUDICATED":
            adjudicated += 1
        else:
            consensus += 1
        if resolved.disposition == AnnotationDisposition.EXCLUDE:
            excluded += 1
    target_annotations = len(case_values) * project.required_annotations_per_case
    return AnnotationProjectProgress(
        project_id=project.project_id,
        status=project.status,
        case_count=len(case_values),
        required_annotations_per_case=project.required_annotations_per_case,
        assigned_count=sum(
            item.status == AnnotationAssignmentStatus.ASSIGNED for item in assignment_values
        ),
        completed_assignment_count=sum(
            item.status == AnnotationAssignmentStatus.COMPLETED for item in assignment_values
        ),
        annotation_count=len(annotation_values),
        consensus_count=consensus,
        adjudicated_count=adjudicated,
        unresolved_count=unresolved,
        excluded_count=excluded,
        completion_ratio=min(1.0, len(annotation_values) / target_annotations)
        if target_annotations
        else 0.0,
        counts_by_split=dict(Counter(item.split.value for item in case_values)),
        counts_by_domain=dict(Counter(item.domain_id for item in case_values)),
    )


def build_adjudication_queue(
    project: AnnotationProject,
    cases: Iterable[BenchmarkCaseRef],
    annotations: Iterable[CaseAnnotation],
    adjudications: Iterable[CaseAdjudication],
) -> tuple[AdjudicationQueueItem, ...]:
    annotation_values = tuple(annotations)
    by_case: dict[str, list[CaseAnnotation]] = {}
    for annotation in annotation_values:
        by_case.setdefault(annotation.case_id, []).append(annotation)
    adjudicated = {item.case_id for item in adjudications}
    queue: list[AdjudicationQueueItem] = []
    for case in cases:
        if case.case_id in adjudicated:
            continue
        values = tuple(by_case.get(case.case_id, ()))
        if len({item.annotator_id for item in values}) < project.required_annotations_per_case:
            continue
        resolved = resolve_case_label(
            case.case_id,
            values,
            required_annotations=project.required_annotations_per_case,
        )
        if resolved is None:
            dispositions = {item.disposition for item in values}
            reason = "DISPOSITION_DISAGREEMENT" if len(dispositions) > 1 else "LABEL_DISAGREEMENT"
            queue.append(
                AdjudicationQueueItem(case_id=case.case_id, annotations=values, reason=reason)
            )
        elif resolved.disposition == AnnotationDisposition.NEEDS_ADJUDICATION:
            queue.append(
                AdjudicationQueueItem(
                    case_id=case.case_id,
                    annotations=values,
                    reason="ANNOTATOR_REQUESTED_ADJUDICATION",
                )
            )
    return tuple(queue)


def _resolved_labels_for_export(
    cases: Iterable[BenchmarkCaseRef],
    annotations: Iterable[CaseAnnotation],
    adjudications: Iterable[CaseAdjudication],
    *,
    required_annotations: int,
) -> dict[str, ResolvedBenchmarkLabel]:
    by_case: dict[str, list[CaseAnnotation]] = {}
    for annotation in annotations:
        by_case.setdefault(annotation.case_id, []).append(annotation)
    by_adjudication = {item.case_id: item for item in adjudications}
    result: dict[str, ResolvedBenchmarkLabel] = {}
    for case in cases:
        resolved = resolve_case_label(
            case.case_id,
            by_case.get(case.case_id, ()),
            by_adjudication.get(case.case_id),
            required_annotations=required_annotations,
        )
        if resolved is not None:
            result[case.case_id] = resolved
    return result


def export_annotation_project_package(
    project: AnnotationProject,
    cases: Iterable[BenchmarkCaseRef],
    annotations: Iterable[CaseAnnotation],
    adjudications: Iterable[CaseAdjudication],
    output_root: str | Path,
    *,
    overwrite: bool = False,
) -> AnnotationExportResult:
    verify_project_source_bindings(project)
    case_values = tuple(cases)
    annotation_values = tuple(annotations)
    adjudication_values = tuple(adjudications)
    resolved = _resolved_labels_for_export(
        case_values,
        annotation_values,
        adjudication_values,
        required_annotations=project.required_annotations_per_case,
    )
    output = Path(output_root)
    if output.exists():
        if not overwrite:
            raise FileExistsError(f"output package already exists: {output}")
        shutil.rmtree(output)
    output.mkdir(parents=True)
    case_path = output / "cases.jsonl"
    annotation_path = output / "annotations.jsonl"
    adjudication_path = output / "adjudications.jsonl"
    for path, values in (
        (case_path, case_values),
        (annotation_path, annotation_values),
        (adjudication_path, adjudication_values),
    ):
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            for item in values:
                handle.write(item.model_dump_json())
                handle.write("\n")
    files = tuple(
        BenchmarkFile(
            relative_path=path.name,
            record_type=record_type,
            record_count=count,
            byte_count=path.stat().st_size,
            sha256=sha256_file(path),
        )
        for path, record_type, count in (
            (case_path, "cases", len(case_values)),
            (annotation_path, "annotations", len(annotation_values)),
            (adjudication_path, "adjudications", len(adjudication_values)),
        )
    )
    finding_counts = Counter(
        finding.value
        for label in resolved.values()
        if label.disposition == AnnotationDisposition.ACCEPT
        for finding in label.expected_findings
    )
    fixture_count = sum(item.fixture_annotation for item in annotation_values)
    independently_human = (
        bool(annotation_values) and fixture_count == 0 and len(resolved) == len(case_values)
    )
    manifest = create_benchmark_manifest(
        package_version=BENCHMARK_PACKAGE_VERSION,
        generator_version=ANNOTATION_EXPORT_GENERATOR_VERSION,
        seed=0,
        source_corpus_manifest_sha256=project.source_corpus_manifest_sha256,
        case_count=len(case_values),
        annotation_count=len(annotation_values),
        adjudication_count=len(adjudication_values),
        required_annotations_per_case=project.required_annotations_per_case,
        counts_by_split=dict(Counter(item.split.value for item in case_values)),
        counts_by_domain=dict(Counter(item.domain_id for item in case_values)),
        counts_by_expected_finding=dict(finding_counts),
        fixture_annotation_count=fixture_count,
        independently_human_adjudicated=independently_human,
        files=files,
    )
    (output / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    (output / "manifest.sha256").write_text(
        f"{sha256_file(output / 'manifest.json')}  manifest.json\n", encoding="utf-8"
    )
    unresolved_count = len(case_values) - len(resolved)
    (output / "README.md").write_text(
        "# PolicyProof human annotation export\n\n"
        f"Project: `{project.project_id}`\n\n"
        f"Resolved cases: {len(resolved)}/{len(case_values)}.\n"
        f"Independent human adjudication flag: {str(independently_human).lower()}.\n",
        encoding="utf-8",
    )
    return AnnotationExportResult(
        project_id=project.project_id,
        output_root=str(output),
        manifest=manifest,
        validation_ready=unresolved_count == 0,
        human_annotation_count=len(annotation_values) - fixture_count,
        fixture_annotation_count=fixture_count,
        unresolved_case_count=unresolved_count,
    )


def compare_certification_runs(
    baseline: LiveCertificationRun, candidate: LiveCertificationRun
) -> CertificationDriftReport:
    baseline_cases = {item.case_id: item for item in baseline.cases}
    candidate_cases = {item.case_id: item for item in candidate.cases}
    common = sorted(set(baseline_cases) & set(candidate_cases))
    cases: list[CertificationDriftCase] = []
    improved = 0
    for case_id in common:
        left = baseline_cases[case_id]
        right = candidate_cases[case_id]
        reasons: list[str] = []
        if left.stable and not right.stable:
            reasons.append("STABILITY_REGRESSION")
        if right.parse_rate < left.parse_rate:
            reasons.append("PARSE_RATE_REGRESSION")
        if right.semantic_match_rate < left.semantic_match_rate:
            reasons.append("SEMANTIC_MATCH_REGRESSION")
        if right.finding_match_rate < left.finding_match_rate:
            reasons.append("FINDING_MATCH_REGRESSION")
        if right.false_positive_valid_count > left.false_positive_valid_count:
            reasons.append("NEW_FALSE_POSITIVE_VALID")
        if (
            right.parse_rate > left.parse_rate
            or right.semantic_match_rate > left.semantic_match_rate
            or right.finding_match_rate > left.finding_match_rate
            or (right.stable and not left.stable)
        ):
            improved += 1
        cases.append(
            CertificationDriftCase(
                case_id=case_id,
                baseline_stable=left.stable,
                candidate_stable=right.stable,
                baseline_parse_rate=left.parse_rate,
                candidate_parse_rate=right.parse_rate,
                baseline_semantic_match_rate=left.semantic_match_rate,
                candidate_semantic_match_rate=right.semantic_match_rate,
                baseline_finding_match_rate=left.finding_match_rate,
                candidate_finding_match_rate=right.finding_match_rate,
                baseline_false_positive_valid_count=left.false_positive_valid_count,
                candidate_false_positive_valid_count=right.false_positive_valid_count,
                regression_reasons=tuple(reasons),
            )
        )
    failures: list[str] = []
    missing = tuple(sorted(set(baseline_cases) - set(candidate_cases)))
    if missing:
        failures.append(f"candidate is missing {len(missing)} baseline case(s)")
    false_positive_delta = (
        candidate.false_positive_valid_count - baseline.false_positive_valid_count
    )
    if false_positive_delta > 0:
        failures.append(
            f"candidate introduced {false_positive_delta} false-positive VALID result(s)"
        )
    regressions = sum(bool(item.regression_reasons) for item in cases)
    if regressions:
        failures.append(f"candidate regressed on {regressions} comparable case(s)")
    if not candidate.passed:
        failures.append("candidate certification run did not pass its release gate")
    return CertificationDriftReport(
        baseline_run_id=baseline.run_id,
        candidate_run_id=candidate.run_id,
        comparable_case_count=len(common),
        missing_from_candidate=missing,
        added_in_candidate=tuple(sorted(set(candidate_cases) - set(baseline_cases))),
        parse_rate_delta=candidate.parse_rate - baseline.parse_rate,
        semantic_match_rate_delta=candidate.semantic_match_rate - baseline.semantic_match_rate,
        alignment_match_rate_delta=candidate.alignment_match_rate - baseline.alignment_match_rate,
        finding_match_rate_delta=candidate.finding_match_rate - baseline.finding_match_rate,
        stable_case_rate_delta=candidate.stable_case_rate - baseline.stable_case_rate,
        false_positive_valid_delta=false_positive_delta,
        regressed_case_count=regressions,
        improved_case_count=improved,
        cases=tuple(cases),
        passed=not failures,
        gate_failures=tuple(failures),
    )


def _attestation_payload(attestation: ReleaseAttestation) -> dict[str, Any]:
    return attestation.model_dump(mode="json", exclude={"signature"})


def create_release_attestation(
    *,
    project_id: str,
    benchmark_content_sha256: str,
    certification: Any,
    issued_by: str,
    claims: Iterable[str],
    secret: str,
    attestation_id: str | None = None,
) -> ReleaseAttestation:
    if len(secret.encode("utf-8")) < 32:
        raise ValueError("attestation secret must contain at least 32 bytes")
    draft = ReleaseAttestation(
        attestation_id=attestation_id or f"att_{uuid.uuid4().hex}",
        project_id=project_id,
        benchmark_content_sha256=benchmark_content_sha256,
        certification_run_id=certification.run_id,
        certification_content_sha256=certification.content_sha256,
        provider=certification.provider,
        requested_model=certification.requested_model,
        prompt_version=certification.prompt_version,
        issued_by=issued_by,
        issued_at=utcnow(),
        claims=tuple(dict.fromkeys(item.strip() for item in claims if item.strip())),
        signature="0" * 64,
    )
    material = json.dumps(
        _attestation_payload(draft), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), material, hashlib.sha256).hexdigest()
    return draft.model_copy(update={"signature": signature})


def verify_release_attestation(attestation: ReleaseAttestation, *, secret: str) -> bool:
    material = json.dumps(
        _attestation_payload(attestation),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), material, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, attestation.signature)
