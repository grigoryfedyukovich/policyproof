from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from app.evaluation.annotation_ops import (
    AnnotationProject,
    AnnotationProjectStatus,
    build_blind_case_view,
    compare_certification_runs,
    create_release_attestation,
    export_annotation_project_package,
    sha256_file,
    utcnow,
    verify_release_attestation,
)
from app.evaluation.corpus import CorpusStore
from app.evaluation.governance import (
    AnnotationConfidence,
    AnnotationDisposition,
    BenchmarkCaseRef,
    BenchmarkPackageStore,
    CaseAdjudication,
    CaseAnnotation,
    _query_sha256,
)
from app.evaluation.live_certification import (
    LiveCertificationCaseResult,
    LiveCertificationRun,
    LiveCertificationThresholds,
)
from app.main import create_app
from app.storage.sqlite import SQLiteRepository
from app.verifier.alignment import AlignmentStatus
from app.verifier.models import Finding
from fastapi.testclient import TestClient

CORPUS_ROOT = Path("evals/corpus/v0.1")


@pytest.fixture(scope="module")
def benchmark_assets() -> tuple[Path, AnnotationProject, tuple[BenchmarkCaseRef, ...]]:
    source_case = next(iter(CorpusStore(CORPUS_ROOT).iter_cases()))
    ref = BenchmarkCaseRef(
        case_id=f"bench_{source_case.case_id}",
        source_case_id=source_case.case_id,
        domain_id=source_case.domain_id,
        split="TEST",
        query_sha256=_query_sha256(source_case.query_text),
        policy_semantic_hash=source_case.policy_semantic_hash,
        expected_alignment_status=source_case.expected_alignment_status,
        gold_claim_count=len(source_case.gold_claims),
        tags=source_case.tags,
    )
    now = utcnow()
    project = AnnotationProject(
        project_id="aproject_template",
        name="Human evaluation",
        benchmark_root="fixture://checkpoint-090",
        corpus_root=str(CORPUS_ROOT),
        benchmark_manifest_sha256="b" * 64,
        source_corpus_manifest_sha256=sha256_file(CORPUS_ROOT / "manifest.json"),
        required_annotations_per_case=2,
        case_count=1,
        created_by="admin",
        created_at=now,
        updated_at=now,
    )
    return CORPUS_ROOT, project, (ref,)


def _project(
    tmp_path: Path,
    benchmark_assets: tuple[Path, AnnotationProject, tuple[BenchmarkCaseRef, ...]],
    *,
    name: str = "Human evaluation",
) -> tuple[SQLiteRepository, object]:
    _, template, cases = benchmark_assets
    project = template.model_copy(
        update={
            "project_id": f"aproject_{uuid.uuid4().hex}",
            "name": name,
        }
    )
    repository = SQLiteRepository(tmp_path / f"{project.project_id}.db")
    repository.create_annotation_project(project, cases, actor="admin")
    repository.set_annotation_project_status(
        project.project_id, AnnotationProjectStatus.ACTIVE, actor="admin"
    )
    return repository, project


def _certification_run(
    *,
    run_id: str,
    semantic_match_rate: float = 1.0,
    finding_match_rate: float = 1.0,
    stable: bool = True,
    false_positive_valid_count: int = 0,
    passed: bool = True,
) -> LiveCertificationRun:
    case = LiveCertificationCaseResult(
        case_id="case-1",
        split="TEST",
        attempts=(),
        parse_rate=1.0,
        semantic_match_rate=semantic_match_rate,
        alignment_match_rate=1.0,
        finding_match_rate=finding_match_rate,
        stable=stable,
        false_positive_valid_count=false_positive_valid_count,
    )
    return LiveCertificationRun(
        run_id=run_id,
        provider="fixture",
        requested_model="fixture-model",
        prompt_version="claim-v0.2",
        schema_version="TranslationEnvelope:0.2",
        repetition_count=1,
        case_count=1,
        provider_call_count=3,
        parse_rate=1.0,
        semantic_match_rate=semantic_match_rate,
        alignment_match_rate=1.0,
        finding_match_rate=finding_match_rate,
        stable_case_rate=1.0 if stable else 0.0,
        false_positive_valid_count=false_positive_valid_count,
        p50_call_latency_ms=1.0,
        p95_call_latency_ms=1.0,
        total_usage={},
        thresholds=LiveCertificationThresholds(),
        passed=passed,
        gate_failures=() if passed else ("fixture regression",),
        cases=(case,),
        content_sha256="1" * 64,
    )


def _annotation(
    *,
    assignment: object,
    annotator: str,
    finding: Finding,
    annotation_id: str,
) -> CaseAnnotation:
    return CaseAnnotation(
        annotation_id=annotation_id,
        case_id=assignment.case_id,
        annotator_id=annotator,
        disposition=AnnotationDisposition.ACCEPT,
        expected_alignment_status=AlignmentStatus.ALIGNED,
        expected_findings=(finding,),
        confidence=AnnotationConfidence.HIGH,
        rationale="Reviewed the policy model and classified the claim independently.",
        created_at="2026-07-19T00:00:00Z",
    )


def test_blind_assignments_and_consensus_export(
    tmp_path: Path, benchmark_assets: tuple[Path, AnnotationProject, tuple[BenchmarkCaseRef, ...]]
) -> None:
    repository, project = _project(tmp_path, benchmark_assets)
    try:
        first = repository.claim_annotation_assignment(
            project_id=project.project_id,
            annotator_id="reviewer-a",
            actor="reviewer-a",
        )
        second = repository.claim_annotation_assignment(
            project_id=project.project_id,
            annotator_id="reviewer-b",
            actor="reviewer-b",
        )
        assert first is not None and second is not None
        assert first.case_id == second.case_id
        case_ref = repository.get_annotation_project_case(project.project_id, first.case_id)
        blind = build_blind_case_view(project, first, case_ref)
        assert blind.query_text
        assert "expected_findings" not in blind.model_dump()
        assert "expected_alignment_status" not in blind.model_dump()

        repository.submit_case_annotation(
            assignment_id=first.assignment_id,
            annotation=_annotation(
                assignment=first,
                annotator="reviewer-a",
                finding=Finding.VALID,
                annotation_id="ann-a",
            ),
            actor="reviewer-a",
        )
        repository.submit_case_annotation(
            assignment_id=second.assignment_id,
            annotation=_annotation(
                assignment=second,
                annotator="reviewer-b",
                finding=Finding.VALID,
                annotation_id="ann-b",
            ),
            actor="reviewer-b",
        )
        progress = repository.get_annotation_project_progress(project.project_id)
        assert progress.consensus_count == 1
        assert progress.unresolved_count == 0
        assert progress.completion_ratio == 1.0

        repository.set_annotation_project_status(
            project.project_id, AnnotationProjectStatus.FROZEN, actor="admin"
        )
        sealed = repository.set_annotation_project_status(
            project.project_id, AnnotationProjectStatus.SEALED, actor="admin"
        )
        output = tmp_path / "human_package"
        export = export_annotation_project_package(
            sealed,
            repository.list_annotation_project_cases(project.project_id),
            repository.list_case_annotations(project.project_id),
            repository.list_case_adjudications(project.project_id),
            output,
        )
        assert export.validation_ready
        assert export.manifest.independently_human_adjudicated
        report = BenchmarkPackageStore(output).verify_integrity()
        assert report.resolved_case_count == 1
        assert report.fixture_only_case_count == 0
    finally:
        repository.close()


def test_disagreement_enters_adjudication_queue_and_resolves(
    tmp_path: Path, benchmark_assets: tuple[Path, AnnotationProject, tuple[BenchmarkCaseRef, ...]]
) -> None:
    repository, project = _project(tmp_path, benchmark_assets, name="Adjudication")
    try:
        left = repository.claim_annotation_assignment(
            project_id=project.project_id, annotator_id="left", actor="left"
        )
        right = repository.claim_annotation_assignment(
            project_id=project.project_id, annotator_id="right", actor="right"
        )
        assert left is not None and right is not None
        first_annotation = _annotation(
            assignment=left,
            annotator="left",
            finding=Finding.VALID,
            annotation_id="ann-left",
        )
        second_annotation = _annotation(
            assignment=right,
            annotator="right",
            finding=Finding.INVALID,
            annotation_id="ann-right",
        )
        repository.submit_case_annotation(
            assignment_id=left.assignment_id, annotation=first_annotation, actor="left"
        )
        repository.submit_case_annotation(
            assignment_id=right.assignment_id, annotation=second_annotation, actor="right"
        )
        queue = repository.get_adjudication_queue(project.project_id)
        assert len(queue) == 1
        assert queue[0].reason == "LABEL_DISAGREEMENT"
        repository.submit_case_adjudication(
            project_id=project.project_id,
            adjudication=CaseAdjudication(
                adjudication_id="adj-1",
                case_id=left.case_id,
                adjudicator_id="senior",
                disposition=AnnotationDisposition.ACCEPT,
                expected_alignment_status=AlignmentStatus.ALIGNED,
                expected_findings=(Finding.INVALID,),
                rationale="The policy entails the opposite of the candidate conclusion.",
                resolved_annotation_ids=("ann-left", "ann-right"),
                created_at="2026-07-19T00:00:00Z",
            ),
            actor="senior",
        )
        progress = repository.get_annotation_project_progress(project.project_id)
        assert progress.adjudicated_count == 1
        assert progress.unresolved_count == 0
    finally:
        repository.close()


def test_assignment_release_and_no_duplicate_annotator_assignment(
    tmp_path: Path, benchmark_assets: tuple[Path, AnnotationProject, tuple[BenchmarkCaseRef, ...]]
) -> None:
    repository, project = _project(tmp_path, benchmark_assets, name="Release")
    try:
        assignment = repository.claim_annotation_assignment(
            project_id=project.project_id, annotator_id="reviewer-a", actor="reviewer-a"
        )
        assert assignment is not None
        released = repository.release_annotation_assignment(
            assignment.assignment_id, annotator_id="reviewer-a", actor="reviewer-a"
        )
        assert released.status.value == "RELEASED"
        assert (
            repository.claim_annotation_assignment(
                project_id=project.project_id,
                annotator_id="reviewer-a",
                actor="reviewer-a",
            )
            is None
        )
        replacement = repository.claim_annotation_assignment(
            project_id=project.project_id, annotator_id="reviewer-b", actor="reviewer-b"
        )
        assert replacement is not None
    finally:
        repository.close()


def test_certification_drift_detects_case_and_false_positive_regressions() -> None:
    baseline = _certification_run(run_id="baseline")
    candidate = _certification_run(
        run_id="candidate",
        semantic_match_rate=0.0,
        finding_match_rate=0.0,
        stable=False,
        false_positive_valid_count=1,
        passed=False,
    )
    report = compare_certification_runs(baseline, candidate)
    assert not report.passed
    assert report.regressed_case_count == 1
    assert report.false_positive_valid_delta == 1
    assert "NEW_FALSE_POSITIVE_VALID" in report.cases[0].regression_reasons


def test_release_attestation_is_canonical_and_tamper_evident() -> None:
    certification = _certification_run(run_id="release")
    secret = "s" * 32
    attestation = create_release_attestation(
        project_id="project-1",
        benchmark_content_sha256="a" * 64,
        certification=certification,
        issued_by="publisher",
        claims=("fixture certification passed",),
        secret=secret,
        attestation_id="att-1",
    )
    assert verify_release_attestation(attestation, secret=secret)
    tampered = attestation.model_copy(update={"requested_model": "different-model"})
    assert not verify_release_attestation(tampered, secret=secret)


def test_checkpoint_090_api_routes_are_registered(tmp_path: Path) -> None:
    app = create_app(db_path=str(tmp_path / "api.db"))
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["checkpoint_version"] == "0.11.5"
        paths = {getattr(route, "path", None) for route in app.routes}
        assert "/api/evaluations/annotation-projects" in paths
        assert "/api/evaluations/annotation-projects/{project_id}/assignments/next" in paths
        assert "/api/evaluations/certification-drift" in paths
        assert "/api/evaluations/release-attestations" in paths
        assert app.version == "0.11.5"
