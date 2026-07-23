from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.evaluation.annotation_ops import (
    AnnotationAssignment,
    AnnotationAssignmentStatus,
    AnnotationProject,
    ReleaseAttestation,
    build_adjudication_queue,
    build_blind_case_view,
    compare_certification_runs,
    compute_project_progress,
    create_project_definition,
    create_release_attestation,
    export_annotation_project_package,
    verify_project_source_bindings,
    verify_release_attestation,
)
from app.evaluation.corpus import SyntheticCorpusConfig, generate_corpus
from app.evaluation.governance import (
    AnnotationConfidence,
    AnnotationDisposition,
    BenchmarkCaseRef,
    BenchmarkPackageStore,
    BenchmarkSplit,
    CaseAdjudication,
    CaseAnnotation,
    generate_fixture_benchmark_package,
)
from app.evaluation.live_certification import (
    LiveCertificationCase,
    LiveCertificationCaseResult,
    LiveCertificationRun,
    LiveCertificationThresholds,
    ProviderCallRecord,
    _attempt_fingerprint,
    _percentile,
    _sum_usage,
)
from app.examples import demo_claims, park_policy
from app.verifier.alignment import AlignmentStatus
from app.verifier.models import Finding
from pydantic import ValidationError


@pytest.fixture(scope="module")
def annotation_assets(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    root = tmp_path_factory.mktemp("phase4-annotation")
    corpus = root / "corpus"
    benchmark = root / "benchmark"
    generate_corpus(
        corpus,
        config=SyntheticCorpusConfig(
            seed=83,
            shard_size=13,
            single_per_finding_per_domain=1,
            multi_per_domain=1,
            ambiguous_per_domain=1,
            unsupported_per_domain=1,
            adversarial_per_domain=1,
        ),
    )
    generate_fixture_benchmark_package(corpus, benchmark, case_count=8, seed=89)
    return corpus, benchmark


def _annotation(
    annotation_id: str,
    annotator_id: str,
    case_id: str,
    *,
    disposition: AnnotationDisposition = AnnotationDisposition.ACCEPT,
    findings: tuple[Finding, ...] = (Finding.VALID,),
    alignment: AlignmentStatus | None = AlignmentStatus.ALIGNED,
    fixture: bool = False,
) -> CaseAnnotation:
    return CaseAnnotation(
        annotation_id=annotation_id,
        case_id=case_id,
        annotator_id=annotator_id,
        disposition=disposition,
        expected_alignment_status=alignment,
        expected_findings=findings,
        confidence=AnnotationConfidence.HIGH,
        rationale="Evidence-based annotation rationale.",
        created_at="2026-01-01T00:00:00Z",
        fixture_annotation=fixture,
    )


def _assignment(
    project: AnnotationProject,
    case: BenchmarkCaseRef,
    annotator: str,
    *,
    status: AnnotationAssignmentStatus = AnnotationAssignmentStatus.ASSIGNED,
) -> AnnotationAssignment:
    return AnnotationAssignment(
        assignment_id=f"assignment_{annotator}_{case.case_id}",
        project_id=project.project_id,
        case_id=case.case_id,
        annotator_id=annotator,
        status=status,
        assigned_at="2026-01-01T00:00:00Z",
        completed_at="2026-01-01T01:00:00Z"
        if status == AnnotationAssignmentStatus.COMPLETED
        else None,
    )


def test_create_project_definition_seals_source_bindings(
    annotation_assets: tuple[Path, Path],
) -> None:
    corpus, benchmark = annotation_assets
    project, cases = create_project_definition(
        name="Human review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
        project_id="project",
    )
    assert project.project_id == "project"
    assert project.case_count == len(cases) == 8
    assert Path(project.benchmark_root) == benchmark.resolve()
    assert Path(project.corpus_root) == corpus.resolve()
    verify_project_source_bindings(project)


@pytest.mark.parametrize("required", [1, 11])
def test_create_project_definition_rejects_annotation_count_outside_bounds(
    annotation_assets: tuple[Path, Path],
    required: int,
) -> None:
    corpus, benchmark = annotation_assets
    with pytest.raises(ValueError, match="between 2 and 10"):
        create_project_definition(
            name="Review",
            benchmark_root=benchmark,
            corpus_root=corpus,
            created_by="reviewer",
            required_annotations_per_case=required,
        )


def test_project_binding_detects_changed_corpus_manifest(
    tmp_path: Path,
    annotation_assets: tuple[Path, Path],
) -> None:
    source_corpus, source_benchmark = annotation_assets
    corpus = tmp_path / "corpus"
    benchmark = tmp_path / "benchmark"
    shutil.copytree(source_corpus, corpus)
    shutil.copytree(source_benchmark, benchmark)
    project, _ = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    with (corpus / "manifest.json").open("a", encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(ValueError, match="corpus manifest changed"):
        verify_project_source_bindings(project)


def test_project_binding_detects_changed_benchmark_manifest(
    tmp_path: Path,
    annotation_assets: tuple[Path, Path],
) -> None:
    source_corpus, source_benchmark = annotation_assets
    corpus = tmp_path / "corpus"
    benchmark = tmp_path / "benchmark"
    shutil.copytree(source_corpus, corpus)
    shutil.copytree(source_benchmark, benchmark)
    project, _ = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    with (benchmark / "manifest.json").open("a", encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(ValueError, match="benchmark manifest changed"):
        verify_project_source_bindings(project)


def test_blind_case_view_contains_source_but_not_gold_labels(
    annotation_assets: tuple[Path, Path],
) -> None:
    corpus, benchmark = annotation_assets
    project, cases = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    assignment = _assignment(project, cases[0], "annotator")
    view = build_blind_case_view(project, assignment, cases[0])
    assert view.query_text
    assert view.policy_model.module_id
    assert "expected" not in view.model_dump()


def test_blind_case_view_rejects_assignment_binding_mismatch(
    annotation_assets: tuple[Path, Path],
) -> None:
    corpus, benchmark = annotation_assets
    project, cases = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    assignment = _assignment(project, cases[0], "annotator").model_copy(
        update={"project_id": "other"}
    )
    with pytest.raises(ValueError, match="binding mismatch"):
        build_blind_case_view(project, assignment, cases[0])


def test_project_progress_counts_consensus_adjudication_exclusion_and_assignments(
    annotation_assets: tuple[Path, Path],
) -> None:
    corpus, benchmark = annotation_assets
    project, cases = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    selected = cases[:3]
    assignments = (
        _assignment(project, selected[0], "one"),
        _assignment(project, selected[0], "two", status=AnnotationAssignmentStatus.COMPLETED),
    )
    annotations = (
        _annotation("a1", "one", selected[0].case_id),
        _annotation("a2", "two", selected[0].case_id),
        _annotation(
            "b1",
            "one",
            selected[1].case_id,
            disposition=AnnotationDisposition.EXCLUDE,
            alignment=None,
            findings=(),
        ),
        _annotation(
            "b2",
            "two",
            selected[1].case_id,
            disposition=AnnotationDisposition.EXCLUDE,
            alignment=None,
            findings=(),
        ),
        _annotation("c1", "one", selected[2].case_id, findings=(Finding.VALID,)),
        _annotation("c2", "two", selected[2].case_id, findings=(Finding.INVALID,)),
    )
    adjudication = CaseAdjudication(
        adjudication_id="adj",
        case_id=selected[2].case_id,
        adjudicator_id="reviewer",
        disposition=AnnotationDisposition.ACCEPT,
        expected_alignment_status=AlignmentStatus.ALIGNED,
        expected_findings=(Finding.INVALID,),
        rationale="Resolved by adjudication.",
        resolved_annotation_ids=("c1", "c2"),
        created_at="2026-01-01T00:00:00Z",
    )
    progress = compute_project_progress(
        project,
        selected,
        assignments,
        annotations,
        (adjudication,),
    )
    assert progress.assigned_count == 1
    assert progress.completed_assignment_count == 1
    assert progress.consensus_count == 2
    assert progress.adjudicated_count == 1
    assert progress.excluded_count == 1
    assert progress.unresolved_count == 0
    assert progress.completion_ratio == 1.0


@pytest.mark.parametrize(
    ("left", "right", "expected_reason"),
    [
        (
            {"findings": (Finding.VALID,)},
            {"findings": (Finding.INVALID,)},
            "LABEL_DISAGREEMENT",
        ),
        (
            {},
            {
                "disposition": AnnotationDisposition.EXCLUDE,
                "alignment": None,
                "findings": (),
            },
            "DISPOSITION_DISAGREEMENT",
        ),
        (
            {
                "disposition": AnnotationDisposition.NEEDS_ADJUDICATION,
                "alignment": None,
                "findings": (),
            },
            {
                "disposition": AnnotationDisposition.NEEDS_ADJUDICATION,
                "alignment": None,
                "findings": (),
            },
            "ANNOTATOR_REQUESTED_ADJUDICATION",
        ),
    ],
)
def test_adjudication_queue_classifies_disagreements(
    annotation_assets: tuple[Path, Path],
    left: dict[str, object],
    right: dict[str, object],
    expected_reason: str,
) -> None:
    corpus, benchmark = annotation_assets
    project, cases = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    case = cases[0]
    first = _annotation("a", "one", case.case_id, **left)
    second = _annotation("b", "two", case.case_id, **right)
    queue = build_adjudication_queue(project, (case,), (first, second), ())
    assert len(queue) == 1
    assert queue[0].reason == expected_reason


def test_adjudication_queue_skips_cases_with_insufficient_annotators(
    annotation_assets: tuple[Path, Path],
) -> None:
    corpus, benchmark = annotation_assets
    project, cases = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    case = cases[0]
    annotations = (
        _annotation("a", "one", case.case_id),
        _annotation("b", "one", case.case_id),
    )
    assert build_adjudication_queue(project, (case,), annotations, ()) == ()


def test_annotation_export_reports_unresolved_cases(
    tmp_path: Path,
    annotation_assets: tuple[Path, Path],
) -> None:
    corpus, benchmark = annotation_assets
    project, cases = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    result = export_annotation_project_package(project, cases[:1], (), (), tmp_path / "export")
    assert not result.validation_ready
    assert result.unresolved_case_count == 1
    assert BenchmarkPackageStore(result.output_root).verify_integrity().integrity_valid


def test_annotation_export_marks_complete_human_consensus_ready(
    tmp_path: Path,
    annotation_assets: tuple[Path, Path],
) -> None:
    corpus, benchmark = annotation_assets
    project, cases = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    case = cases[0]
    annotations = (
        _annotation("a", "one", case.case_id),
        _annotation("b", "two", case.case_id),
    )
    result = export_annotation_project_package(
        project,
        (case,),
        annotations,
        (),
        tmp_path / "export",
    )
    assert result.validation_ready
    assert result.human_annotation_count == 2
    assert result.fixture_annotation_count == 0
    assert result.manifest.independently_human_adjudicated


def test_annotation_export_requires_overwrite_for_existing_destination(
    tmp_path: Path,
    annotation_assets: tuple[Path, Path],
) -> None:
    corpus, benchmark = annotation_assets
    project, cases = create_project_definition(
        name="Review",
        benchmark_root=benchmark,
        corpus_root=corpus,
        created_by="reviewer",
    )
    output = tmp_path / "export"
    output.mkdir()
    with pytest.raises(FileExistsError, match="already exists"):
        export_annotation_project_package(project, cases[:1], (), (), output)


def _case_result(
    case_id: str,
    *,
    parse: float = 1.0,
    semantic: float = 1.0,
    alignment: float = 1.0,
    finding: float = 1.0,
    stable: bool = True,
    false_positive: int = 0,
) -> LiveCertificationCaseResult:
    return LiveCertificationCaseResult(
        case_id=case_id,
        split=BenchmarkSplit.TEST,
        attempts=(),
        parse_rate=parse,
        semantic_match_rate=semantic,
        alignment_match_rate=alignment,
        finding_match_rate=finding,
        stable=stable,
        false_positive_valid_count=false_positive,
    )


def _run(
    run_id: str,
    cases: tuple[LiveCertificationCaseResult, ...],
    *,
    passed: bool = True,
    false_positive: int | None = None,
) -> LiveCertificationRun:
    count = len(cases)
    denominator = count or 1
    return LiveCertificationRun(
        run_id=run_id,
        provider="fixture",
        requested_model="fixture-model",
        prompt_version="1",
        schema_version="1",
        repetition_count=1,
        case_count=count,
        provider_call_count=0,
        parse_rate=sum(item.parse_rate for item in cases) / denominator,
        semantic_match_rate=sum(item.semantic_match_rate for item in cases) / denominator,
        alignment_match_rate=sum(item.alignment_match_rate for item in cases) / denominator,
        finding_match_rate=sum(item.finding_match_rate for item in cases) / denominator,
        stable_case_rate=sum(item.stable for item in cases) / denominator,
        false_positive_valid_count=(
            sum(item.false_positive_valid_count for item in cases)
            if false_positive is None
            else false_positive
        ),
        p50_call_latency_ms=0,
        p95_call_latency_ms=0,
        total_usage={},
        thresholds=LiveCertificationThresholds(),
        passed=passed,
        gate_failures=() if passed else ("failed",),
        cases=cases,
        content_sha256="a" * 64,
    )


def test_certification_drift_passes_for_equal_runs() -> None:
    baseline = _run("baseline", (_case_result("case"),))
    candidate = _run("candidate", (_case_result("case"),))
    report = compare_certification_runs(baseline, candidate)
    assert report.passed
    assert report.regressed_case_count == 0
    assert report.missing_from_candidate == ()


def test_certification_drift_reports_all_case_regression_reasons() -> None:
    baseline = _run("baseline", (_case_result("case"),))
    candidate_case = _case_result(
        "case",
        parse=0.5,
        semantic=0.6,
        finding=0.7,
        stable=False,
        false_positive=1,
    )
    candidate = _run("candidate", (candidate_case,), false_positive=1)
    report = compare_certification_runs(baseline, candidate)
    assert not report.passed
    assert set(report.cases[0].regression_reasons) == {
        "STABILITY_REGRESSION",
        "PARSE_RATE_REGRESSION",
        "SEMANTIC_MATCH_REGRESSION",
        "FINDING_MATCH_REGRESSION",
        "NEW_FALSE_POSITIVE_VALID",
    }
    assert report.false_positive_valid_delta == 1


def test_certification_drift_reports_missing_added_and_failed_candidate() -> None:
    baseline = _run("baseline", (_case_result("kept"), _case_result("missing")))
    candidate = _run(
        "candidate",
        (_case_result("kept"), _case_result("added")),
        passed=False,
    )
    report = compare_certification_runs(baseline, candidate)
    assert report.missing_from_candidate == ("missing",)
    assert report.added_in_candidate == ("added",)
    assert "did not pass" in report.gate_failures[-1]


def test_certification_drift_counts_improved_cases() -> None:
    baseline = _run("baseline", (_case_result("case", parse=0.5, stable=False),))
    candidate = _run("candidate", (_case_result("case", parse=1.0, stable=True),))
    report = compare_certification_runs(baseline, candidate)
    assert report.improved_case_count == 1


@pytest.mark.parametrize("secret", ["short", "x" * 31])
def test_release_attestation_requires_32_byte_secret(secret: str) -> None:
    certification = SimpleNamespace(
        run_id="run",
        content_sha256="a" * 64,
        provider="fixture",
        requested_model="model",
        prompt_version="1",
    )
    with pytest.raises(ValueError, match="32 bytes"):
        create_release_attestation(
            project_id="project",
            benchmark_content_sha256="b" * 64,
            certification=certification,
            issued_by="reviewer",
            claims=("passed",),
            secret=secret,
        )


def test_release_attestation_signs_deduplicated_claims_and_detects_tampering() -> None:
    certification = SimpleNamespace(
        run_id="run",
        content_sha256="a" * 64,
        provider="fixture",
        requested_model="model",
        prompt_version="1",
    )
    secret = "s" * 32
    attestation = create_release_attestation(
        project_id="project",
        benchmark_content_sha256="b" * 64,
        certification=certification,
        issued_by="reviewer",
        claims=(" passed ", "", "passed", "zero false positives"),
        secret=secret,
        attestation_id="attestation",
    )
    assert attestation.claims == ("passed", "zero false positives")
    assert verify_release_attestation(attestation, secret=secret)
    assert not verify_release_attestation(
        attestation.model_copy(update={"project_id": "other"}), secret=secret
    )
    assert not verify_release_attestation(attestation, secret="t" * 32)


def test_release_attestation_model_rejects_empty_claims() -> None:
    with pytest.raises(ValidationError, match="at least one claim"):
        ReleaseAttestation(
            attestation_id="att",
            project_id="project",
            benchmark_content_sha256="a" * 64,
            certification_run_id="run",
            certification_content_sha256="b" * 64,
            provider="fixture",
            requested_model="model",
            prompt_version="1",
            issued_by="reviewer",
            issued_at="2026-01-01T00:00:00Z",
            claims=(),
            signature="c" * 64,
        )


@pytest.mark.parametrize(
    ("values", "percentile", "expected"),
    [
        ((), 0.5, 0.0),
        ((5.0,), 0.95, 5.0),
        ((0.0, 10.0), 0.5, 5.0),
        ((0.0, 10.0, 20.0), 0.75, 15.0),
    ],
)
def test_live_certification_percentile_interpolates(
    values: tuple[float, ...],
    percentile: float,
    expected: float,
) -> None:
    assert _percentile(values, percentile) == expected


def test_live_certification_usage_sums_numeric_fields_only() -> None:
    records = (
        ProviderCallRecord(
            translator_id="a",
            provider="fixture",
            model_name="model",
            latency_ms=1,
            parsed=True,
            policy_binding_valid=True,
            translator_id_valid=True,
            semantic_match=True,
            usage={"input_tokens": 3, "cost": 0.1, "cached": True, "label": "x"},
        ),
        ProviderCallRecord(
            translator_id="b",
            provider="fixture",
            model_name="model",
            latency_ms=2,
            parsed=True,
            policy_binding_valid=True,
            translator_id_valid=True,
            semantic_match=True,
            usage={"input_tokens": 4, "cost": 0.2},
        ),
    )
    assert _sum_usage(records) == {"input_tokens": 7, "cost": pytest.approx(0.3)}


def test_attempt_fingerprint_is_call_order_independent() -> None:
    left = ProviderCallRecord(
        translator_id="a",
        provider="fixture",
        model_name="model",
        latency_ms=1,
        parsed=True,
        policy_binding_valid=True,
        translator_id_valid=True,
        semantic_match=True,
        semantic_fingerprint="fingerprint-a",
    )
    right = left.model_copy(update={"translator_id": "b", "semantic_fingerprint": "fingerprint-b"})
    assert _attempt_fingerprint(
        alignment=AlignmentStatus.ALIGNED,
        findings=(Finding.VALID,),
        calls=(left, right),
    ) == _attempt_fingerprint(
        alignment=AlignmentStatus.ALIGNED,
        findings=(Finding.VALID,),
        calls=(right, left),
    )


def test_live_certification_case_requires_one_finding_per_claim() -> None:
    policy = park_policy()
    claims = tuple(demo_claims().values())[:2]
    with pytest.raises(ValidationError, match="one expected finding"):
        LiveCertificationCase(
            case_id="case",
            text="text",
            policy_model=policy,
            expected_claims=claims,
            expected_findings=(Finding.VALID,),
        )
