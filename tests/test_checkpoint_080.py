from __future__ import annotations

from pathlib import Path

import pytest
from app.evaluation.governance import (
    AnnotationConfidence,
    AnnotationDisposition,
    BenchmarkIntegrityError,
    BenchmarkPackageStore,
    CaseAdjudication,
    CaseAnnotation,
    generate_fixture_benchmark_package,
    resolve_case_label,
)
from app.main import create_app
from app.verifier.alignment import AlignmentStatus
from app.verifier.models import Finding

CORPUS_ROOT = Path("evals/corpus/v0.1")


def _annotation(
    annotation_id: str,
    annotator_id: str,
    finding: Finding,
) -> CaseAnnotation:
    return CaseAnnotation(
        annotation_id=annotation_id,
        case_id="case-1",
        annotator_id=annotator_id,
        disposition=AnnotationDisposition.ACCEPT,
        expected_alignment_status=AlignmentStatus.ALIGNED,
        expected_findings=(finding,),
        confidence=AnnotationConfidence.HIGH,
        rationale="Reviewed the policy conditions and expected solver classification.",
        created_at="2026-07-19T00:00:00Z",
    )


def test_annotation_consensus_and_adjudication() -> None:
    left = _annotation("ann-left", "reviewer-a", Finding.VALID)
    right = _annotation("ann-right", "reviewer-b", Finding.VALID)
    resolved = resolve_case_label("case-1", (left, right))
    assert resolved is not None
    assert resolved.resolution == "CONSENSUS"
    assert resolved.expected_findings == (Finding.VALID,)

    disagreement = _annotation("ann-other", "reviewer-b", Finding.INVALID)
    assert resolve_case_label("case-1", (left, disagreement)) is None

    adjudicated = resolve_case_label(
        "case-1",
        (left, disagreement),
        CaseAdjudication(
            adjudication_id="adj-1",
            case_id="case-1",
            adjudicator_id="senior-reviewer",
            disposition=AnnotationDisposition.ACCEPT,
            expected_alignment_status=AlignmentStatus.ALIGNED,
            expected_findings=(Finding.INVALID,),
            rationale="The answer negates a consequence entailed by the policy.",
            resolved_annotation_ids=("ann-left", "ann-other"),
            created_at="2026-07-19T00:00:00Z",
        ),
    )
    assert adjudicated is not None
    assert adjudicated.resolution == "ADJUDICATED"
    assert adjudicated.expected_findings == (Finding.INVALID,)


def test_fixture_benchmark_integrity_and_split_sealing(tmp_path: Path) -> None:
    benchmark_root = tmp_path / "benchmark"
    manifest = generate_fixture_benchmark_package(
        CORPUS_ROOT,
        benchmark_root,
        case_count=120,
    )
    assert manifest.case_count == 120
    assert manifest.annotation_count == 240
    assert not manifest.independently_human_adjudicated

    report = BenchmarkPackageStore(benchmark_root).verify_integrity(source_corpus_root=CORPUS_ROOT)
    assert report.integrity_valid
    assert report.source_binding_valid
    assert report.resolved_case_count == 120
    assert report.fixture_only_case_count == 120
    assert report.leakage.exact_cross_split_duplicates == 0
    assert report.leakage.passed


def test_fixture_benchmark_tampering_is_detected(tmp_path: Path) -> None:
    benchmark_root = tmp_path / "benchmark"
    generate_fixture_benchmark_package(CORPUS_ROOT, benchmark_root, case_count=24)
    with (benchmark_root / "cases.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("{}\n")
    with pytest.raises(BenchmarkIntegrityError, match="byte count mismatch"):
        BenchmarkPackageStore(benchmark_root).verify_integrity(source_corpus_root=CORPUS_ROOT)


def test_checkpoint_080_api_endpoints_are_registered(tmp_path: Path) -> None:
    app = create_app(db_path=str(tmp_path / "api.db"))
    try:
        paths = {getattr(route, "path", None) for route in app.routes}
        assert "/api/evaluations/benchmark-fixture" in paths
        assert "/api/evaluations/benchmark-validate" in paths
        assert "/api/evaluations/live-certification-replay" in paths
        assert app.version == "0.11.5"
    finally:
        app.state.repository.close()
