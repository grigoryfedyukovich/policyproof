from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from app.evaluation.corpus import (
    CorpusIntegrityError,
    CorpusStore,
    SyntheticCorpusConfig,
    generate_corpus,
)
from app.evaluation.governance import (
    AnnotationConfidence,
    AnnotationDisposition,
    BenchmarkCaseRef,
    BenchmarkIntegrityError,
    BenchmarkPackageManifest,
    BenchmarkPackageStore,
    BenchmarkSplit,
    CaseAdjudication,
    CaseAnnotation,
    _canonical_manifest_payload,
    _sha256_json,
    _stable_split,
    analyze_split_leakage,
    create_benchmark_manifest,
    generate_fixture_benchmark_package,
    resolve_case_label,
)
from app.evaluation.paths import EvaluationPathError, EvaluationPathSandbox
from app.skill_verification.corpus import (
    SkillCorpusConfig,
    SkillCorpusIntegrityError,
    SkillCorpusStore,
    generate_skill_corpus,
)
from app.verifier.alignment import AlignmentStatus
from app.verifier.models import Finding
from pydantic import ValidationError


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def micro_corpus_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("phase4-corpus") / "corpus"
    generate_corpus(
        root,
        config=SyntheticCorpusConfig(
            seed=41,
            shard_size=11,
            single_per_finding_per_domain=1,
            multi_per_domain=1,
            ambiguous_per_domain=1,
            unsupported_per_domain=1,
            adversarial_per_domain=1,
        ),
    )
    return root


@pytest.fixture(scope="module")
def benchmark_root(
    tmp_path_factory: pytest.TempPathFactory,
    micro_corpus_root: Path,
) -> Path:
    root = tmp_path_factory.mktemp("phase4-benchmark") / "benchmark"
    generate_fixture_benchmark_package(micro_corpus_root, root, case_count=12, seed=73)
    return root


@pytest.fixture(scope="module")
def micro_skill_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("phase4-skill") / "skill-corpus"
    generate_skill_corpus(
        root,
        config=SkillCorpusConfig(
            seed=59,
            package_count=2,
            traces_per_package=10,
            deterministic_tests_per_package=5,
            trace_shard_size=7,
            output_shard_size=13,
            test_shard_size=4,
            require_checkpoint_cardinality=False,
        ),
    )
    return root


@pytest.mark.parametrize(
    "field",
    [
        "shard_size",
        "single_per_finding_per_domain",
        "multi_per_domain",
        "ambiguous_per_domain",
        "unsupported_per_domain",
        "adversarial_per_domain",
    ],
)
def test_synthetic_corpus_config_requires_positive_counts(field: str) -> None:
    with pytest.raises(ValueError, match="positive"):
        SyntheticCorpusConfig(**{field: 0}).validate()


def test_generate_corpus_refuses_existing_destination(tmp_path: Path) -> None:
    destination = tmp_path / "existing"
    destination.mkdir()
    with pytest.raises(FileExistsError, match="already exists"):
        generate_corpus(
            destination,
            config=SyntheticCorpusConfig(
                shard_size=10,
                single_per_finding_per_domain=1,
                multi_per_domain=1,
                ambiguous_per_domain=1,
                unsupported_per_domain=1,
                adversarial_per_domain=1,
            ),
        )


def test_generate_corpus_overwrite_replaces_existing_destination(tmp_path: Path) -> None:
    destination = tmp_path / "corpus"
    destination.mkdir()
    (destination / "stale.txt").write_text("stale", encoding="utf-8")
    manifest = generate_corpus(
        destination,
        overwrite=True,
        config=SyntheticCorpusConfig(
            shard_size=10,
            single_per_finding_per_domain=1,
            multi_per_domain=1,
            ambiguous_per_domain=1,
            unsupported_per_domain=1,
            adversarial_per_domain=1,
        ),
    )
    assert manifest.query_count > 0
    assert not (destination / "stale.txt").exists()


def test_corpus_store_resolves_root_and_validates_micro_corpus(micro_corpus_root: Path) -> None:
    store = CorpusStore(micro_corpus_root / ".")
    assert store.root == micro_corpus_root.resolve()
    store.verify_integrity(validate_records=True)


def _copy_tree(source: Path, destination: Path) -> Path:
    shutil.copytree(source, destination)
    return destination


def _write_corpus_manifest(root: Path, payload: dict[str, Any]) -> None:
    (root / "manifest.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


@pytest.mark.parametrize("relative_path", ["../outside.jsonl", "/tmp/outside.jsonl"])
def test_corpus_store_rejects_manifest_paths_outside_root(
    tmp_path: Path,
    micro_corpus_root: Path,
    relative_path: str,
) -> None:
    root = _copy_tree(micro_corpus_root, tmp_path / "corpus")
    outside = tmp_path / "outside.jsonl"
    outside.write_text("{}\n", encoding="utf-8")
    payload = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    payload["shards"][0].update(
        {
            "relative_path": relative_path,
            "byte_count": outside.stat().st_size,
            "sha256": _sha256(outside),
        }
    )
    _write_corpus_manifest(root, payload)
    with pytest.raises(CorpusIntegrityError, match="absolute|escapes root"):
        CorpusStore(root).verify_integrity(validate_records=False)


def test_corpus_store_rejects_symlink_escape(tmp_path: Path, micro_corpus_root: Path) -> None:
    root = _copy_tree(micro_corpus_root, tmp_path / "corpus")
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "queries.jsonl"
    target.write_text("{}\n", encoding="utf-8")
    link = root / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")
    payload = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    payload["shards"][0].update(
        {
            "relative_path": "linked/queries.jsonl",
            "byte_count": target.stat().st_size,
            "sha256": _sha256(target),
        }
    )
    _write_corpus_manifest(root, payload)
    with pytest.raises(CorpusIntegrityError, match="escapes root"):
        CorpusStore(root).verify_integrity(validate_records=False)


def test_corpus_store_reports_missing_and_hash_mismatch(
    tmp_path: Path,
    micro_corpus_root: Path,
) -> None:
    missing_root = _copy_tree(micro_corpus_root, tmp_path / "missing")
    missing_store = CorpusStore(missing_root)
    descriptor = missing_store.manifest.shards[0]
    (missing_root / descriptor.relative_path).unlink()
    with pytest.raises(CorpusIntegrityError, match="missing corpus shard"):
        missing_store.verify_integrity(validate_records=False)

    hash_root = _copy_tree(micro_corpus_root, tmp_path / "hash")
    hash_store = CorpusStore(hash_root)
    descriptor = hash_store.manifest.shards[0]
    path = hash_root / descriptor.relative_path
    original = path.read_bytes()
    path.write_bytes((b"X" if original[:1] != b"X" else b"Y") + original[1:])
    with pytest.raises(CorpusIntegrityError, match="sha256 mismatch"):
        hash_store.verify_integrity(validate_records=False)


def test_corpus_store_reports_record_count_mismatch(
    tmp_path: Path,
    micro_corpus_root: Path,
) -> None:
    root = _copy_tree(micro_corpus_root, tmp_path / "corpus")
    payload = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    descriptor = next(item for item in payload["shards"] if item["record_type"] == "queries")
    descriptor["record_count"] += 1
    _write_corpus_manifest(root, payload)
    with pytest.raises(CorpusIntegrityError, match="record count mismatch"):
        CorpusStore(root).verify_integrity(validate_records=False)


@pytest.mark.parametrize(
    ("method", "value", "message"),
    [
        ("get_case", "missing", "unknown corpus case"),
        ("outputs_for_case", "missing", "unknown corpus case"),
        ("get_policy", "missing", "unknown corpus domain"),
    ],
)
def test_corpus_store_unknown_lookup_errors(
    micro_corpus_root: Path,
    method: str,
    value: str,
    message: str,
) -> None:
    store = CorpusStore(micro_corpus_root)
    with pytest.raises(KeyError, match=message):
        getattr(store, method)(value)


def test_evaluation_path_sandbox_accepts_inputs_and_outputs(tmp_path: Path) -> None:
    sandbox = EvaluationPathSandbox(tmp_path / "evals")
    input_dir = sandbox.root / "input"
    input_dir.mkdir()
    input_file = input_dir / "manifest.json"
    input_file.write_text("{}", encoding="utf-8")
    assert sandbox.input_directory("input") == input_dir
    assert sandbox.input_file(input_file) == input_file
    assert sandbox.output_directory("output/package") == sandbox.root / "output/package"


@pytest.mark.parametrize(
    ("method", "raw", "message"),
    [
        ("input_directory", "missing", "does not exist"),
        ("input_file", "missing.json", "does not exist"),
        ("output_directory", ".", "root itself"),
        ("output_directory", "../outside", "outside"),
    ],
)
def test_evaluation_path_sandbox_rejects_invalid_paths(
    tmp_path: Path,
    method: str,
    raw: str,
    message: str,
) -> None:
    sandbox = EvaluationPathSandbox(tmp_path / "evals")
    with pytest.raises(EvaluationPathError, match=message):
        getattr(sandbox, method)(raw)


def test_evaluation_path_sandbox_follows_symlinks(tmp_path: Path) -> None:
    sandbox = EvaluationPathSandbox(tmp_path / "evals")
    outside = tmp_path / "outside"
    outside.mkdir()
    link = sandbox.root / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")
    with pytest.raises(EvaluationPathError, match="outside"):
        sandbox.output_directory("linked/package")


def test_evaluation_path_sandbox_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    configured = tmp_path / "configured"
    monkeypatch.setenv("POLICYPROOF_EVAL_ROOT", str(configured))
    assert EvaluationPathSandbox.from_env().root == configured.resolve()


def _case(case_id: str = "case", split: BenchmarkSplit = BenchmarkSplit.TEST) -> BenchmarkCaseRef:
    return BenchmarkCaseRef(
        case_id=case_id,
        source_case_id=f"source_{case_id}",
        domain_id="domain",
        split=split,
        query_sha256="a" * 64,
        policy_semantic_hash="b" * 64,
        expected_alignment_status=AlignmentStatus.ALIGNED,
        gold_claim_count=1,
    )


def _annotation(
    annotation_id: str,
    annotator_id: str,
    *,
    case_id: str = "case",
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
        rationale="Grounded annotation rationale.",
        created_at="2026-01-01T00:00:00Z",
        fixture_annotation=fixture,
    )


def test_case_annotation_requires_alignment_for_accept() -> None:
    with pytest.raises(ValidationError, match="alignment status"):
        _annotation("a", "one", alignment=None)


def test_case_annotation_rejects_findings_for_nonaccepted_label() -> None:
    with pytest.raises(ValidationError, match="cannot carry expected findings"):
        _annotation(
            "a",
            "one",
            disposition=AnnotationDisposition.EXCLUDE,
            alignment=None,
            findings=(Finding.VALID,),
        )


def test_annotation_fingerprint_is_order_independent() -> None:
    left = _annotation("a", "one", findings=(Finding.INVALID, Finding.VALID))
    right = _annotation("b", "two", findings=(Finding.VALID, Finding.INVALID))
    assert left.label_fingerprint() == right.label_fingerprint()


@pytest.mark.parametrize(
    "annotations",
    [
        (_annotation("a", "one"),),
        (_annotation("a", "one"), _annotation("b", "one")),
        (
            _annotation("a", "one", findings=(Finding.VALID,)),
            _annotation("b", "two", findings=(Finding.INVALID,)),
        ),
        (
            _annotation("a", "one"),
            _annotation(
                "b",
                "two",
                disposition=AnnotationDisposition.NEEDS_ADJUDICATION,
                alignment=None,
                findings=(),
            ),
        ),
    ],
)
def test_resolve_case_label_returns_none_without_independent_consensus(
    annotations: tuple[CaseAnnotation, ...],
) -> None:
    assert resolve_case_label("case", annotations) is None


def test_resolve_case_label_returns_consensus_and_fixture_flag() -> None:
    resolved = resolve_case_label(
        "case",
        (
            _annotation("a", "one", fixture=True),
            _annotation("b", "two", fixture=True),
        ),
    )
    assert resolved is not None
    assert resolved.resolution == "CONSENSUS"
    assert resolved.fixture_only
    assert resolved.expected_findings == (Finding.VALID,)


def test_resolve_case_label_validates_adjudication_bindings() -> None:
    annotations = (_annotation("a", "one"), _annotation("b", "two"))
    mismatch = CaseAdjudication(
        adjudication_id="adj",
        case_id="other",
        adjudicator_id="reviewer",
        disposition=AnnotationDisposition.ACCEPT,
        expected_alignment_status=AlignmentStatus.ALIGNED,
        expected_findings=(Finding.VALID,),
        rationale="Resolution.",
        resolved_annotation_ids=("a", "b"),
        created_at="2026-01-01T00:00:00Z",
    )
    with pytest.raises(ValueError, match="case_id mismatch"):
        resolve_case_label("case", annotations, mismatch)

    unknown = mismatch.model_copy(update={"case_id": "case", "resolved_annotation_ids": ("a", "x")})
    with pytest.raises(ValueError, match="unknown annotation"):
        resolve_case_label("case", annotations, unknown)


def test_resolve_case_label_uses_adjudication() -> None:
    annotations = (
        _annotation("a", "one", findings=(Finding.VALID,)),
        _annotation("b", "two", findings=(Finding.INVALID,)),
    )
    adjudication = CaseAdjudication(
        adjudication_id="adj",
        case_id="case",
        adjudicator_id="reviewer",
        disposition=AnnotationDisposition.ACCEPT,
        expected_alignment_status=AlignmentStatus.ALIGNED,
        expected_findings=(Finding.INVALID,),
        rationale="Resolved from evidence.",
        resolved_annotation_ids=("a", "b"),
        created_at="2026-01-01T00:00:00Z",
    )
    resolved = resolve_case_label("case", annotations, adjudication)
    assert resolved is not None
    assert resolved.resolution == "ADJUDICATED"
    assert resolved.expected_findings == (Finding.INVALID,)


@pytest.mark.parametrize("threshold", [-0.1, 1.1])
def test_leakage_threshold_must_be_unit_interval(threshold: float) -> None:
    with pytest.raises(ValueError, match="between 0 and 1"):
        analyze_split_leakage([], threshold=threshold)


def test_leakage_detects_exact_cross_split_duplicate() -> None:
    left = _case("left", BenchmarkSplit.DEVELOPMENT)
    right = _case("right", BenchmarkSplit.TEST)
    report = analyze_split_leakage(((left, "same query"), (right, "same query")))
    assert report.exact_cross_split_duplicates == 1
    assert not report.passed
    assert report.pairs[0].exact


def test_leakage_ignores_exact_duplicate_inside_same_split() -> None:
    left = _case("left", BenchmarkSplit.TEST)
    right = _case("right", BenchmarkSplit.TEST)
    report = analyze_split_leakage(((left, "same query"), (right, "same query")))
    assert report.exact_cross_split_duplicates == 0
    assert report.passed


def test_leakage_records_near_duplicate_without_failing_exact_gate() -> None:
    left = _case("left", BenchmarkSplit.DEVELOPMENT)
    right = _case("right", BenchmarkSplit.TEST).model_copy(update={"query_sha256": "c" * 64})
    report = analyze_split_leakage(
        (
            (left, "customer may return product within thirty days with receipt"),
            (right, "customer may return product within thirty days with original receipt"),
        ),
        threshold=0.4,
    )
    assert report.near_cross_split_duplicates == 1
    assert report.passed
    assert not report.pairs[0].exact


def test_stable_split_is_deterministic_and_seed_sensitive() -> None:
    assert _stable_split("group", 1) == _stable_split("group", 1)
    observed = {_stable_split("group", seed) for seed in range(50)}
    assert observed == set(BenchmarkSplit)


def test_benchmark_manifest_hash_is_self_consistent() -> None:
    manifest = create_benchmark_manifest(
        seed=1,
        source_corpus_manifest_sha256="a" * 64,
        case_count=0,
        annotation_count=0,
        adjudication_count=0,
        required_annotations_per_case=2,
        counts_by_split={},
        counts_by_domain={},
        counts_by_expected_finding={},
        fixture_annotation_count=0,
        independently_human_adjudicated=False,
        files=(),
    )
    assert _sha256_json(_canonical_manifest_payload(manifest)) == manifest.content_sha256


def _rewrite_benchmark_manifest(root: Path, manifest: BenchmarkPackageManifest) -> None:
    draft = manifest.model_copy(update={"content_sha256": "0" * 64})
    final = draft.model_copy(
        update={"content_sha256": _sha256_json(_canonical_manifest_payload(draft))}
    )
    (root / "manifest.json").write_text(final.model_dump_json(indent=2), encoding="utf-8")


def test_benchmark_package_validates_fixture_and_source_binding(
    benchmark_root: Path,
    micro_corpus_root: Path,
) -> None:
    report = BenchmarkPackageStore(benchmark_root).verify_integrity(
        source_corpus_root=micro_corpus_root
    )
    assert report.integrity_valid
    assert report.source_binding_valid
    assert report.fixture_only_case_count == report.resolved_case_count
    assert "not independently human-adjudicated" in report.warnings[0]


def test_benchmark_store_rejects_path_escape(
    tmp_path: Path,
    benchmark_root: Path,
) -> None:
    root = _copy_tree(benchmark_root, tmp_path / "benchmark")
    outside = tmp_path / "outside.jsonl"
    outside.write_text("{}\n", encoding="utf-8")
    store = BenchmarkPackageStore(root)
    first = store.manifest.files[0].model_copy(
        update={
            "relative_path": "../outside.jsonl",
            "record_count": 1,
            "byte_count": outside.stat().st_size,
            "sha256": _sha256(outside),
        }
    )
    manifest = store.manifest.model_copy(update={"files": (first, *store.manifest.files[1:])})
    _rewrite_benchmark_manifest(root, manifest)
    with pytest.raises(BenchmarkIntegrityError, match="escapes root"):
        BenchmarkPackageStore(root).verify_integrity()


def test_benchmark_store_validates_descriptor_record_count(
    tmp_path: Path,
    benchmark_root: Path,
) -> None:
    root = _copy_tree(benchmark_root, tmp_path / "benchmark")
    store = BenchmarkPackageStore(root)
    first = store.manifest.files[0].model_copy(
        update={"record_count": store.manifest.files[0].record_count + 1}
    )
    manifest = store.manifest.model_copy(update={"files": (first, *store.manifest.files[1:])})
    _rewrite_benchmark_manifest(root, manifest)
    with pytest.raises(BenchmarkIntegrityError, match="record count mismatch"):
        BenchmarkPackageStore(root).verify_integrity()


def test_benchmark_store_rejects_manifest_content_tampering(
    tmp_path: Path,
    benchmark_root: Path,
) -> None:
    root = _copy_tree(benchmark_root, tmp_path / "benchmark")
    payload = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    payload["seed"] += 1
    (root / "manifest.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    with pytest.raises(BenchmarkIntegrityError, match="content hash mismatch"):
        BenchmarkPackageStore(root).verify_integrity()


def _rewrite_skill_manifest(root: Path, payload: dict[str, Any]) -> None:
    (root / "manifest.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def test_skill_corpus_store_validates_micro_corpus(micro_skill_root: Path) -> None:
    store = SkillCorpusStore(micro_skill_root)
    store.verify_integrity(validate_records=True)
    assert store.manifest.package_count == 2
    assert store.manifest.trace_count == 20


def test_skill_corpus_store_rejects_path_escape(
    tmp_path: Path,
    micro_skill_root: Path,
) -> None:
    root = _copy_tree(micro_skill_root, tmp_path / "skill")
    outside = tmp_path / "outside.jsonl"
    outside.write_text("{}\n", encoding="utf-8")
    payload = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    payload["files"][0].update(
        {
            "relative_path": "../outside.jsonl",
            "record_count": 1,
            "byte_count": outside.stat().st_size,
            "sha256": _sha256(outside),
        }
    )
    _rewrite_skill_manifest(root, payload)
    with pytest.raises(SkillCorpusIntegrityError, match="escapes root"):
        SkillCorpusStore(root)


def test_skill_corpus_store_validates_descriptor_record_count(
    tmp_path: Path,
    micro_skill_root: Path,
) -> None:
    root = _copy_tree(micro_skill_root, tmp_path / "skill")
    payload = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    descriptor = next(item for item in payload["files"] if item["record_type"] == "traces")
    descriptor["record_count"] += 1
    _rewrite_skill_manifest(root, payload)
    with pytest.raises(SkillCorpusIntegrityError, match="record count mismatch"):
        SkillCorpusStore(root)


def _mutate_jsonl_record(
    root: Path,
    payload: dict[str, Any],
    *,
    record_type: str,
    mutate: Any,
) -> None:
    descriptor = next(item for item in payload["files"] if item["record_type"] == record_type)
    path = root / descriptor["relative_path"]
    lines = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    mutate(record)
    lines[0] = json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    descriptor["byte_count"] = path.stat().st_size
    descriptor["sha256"] = _sha256(path)


def test_skill_corpus_store_rejects_output_package_trace_mismatch(
    tmp_path: Path,
    micro_skill_root: Path,
) -> None:
    root = _copy_tree(micro_skill_root, tmp_path / "skill")
    payload = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    packages_descriptor = next(
        item for item in payload["files"] if item["record_type"] == "packages"
    )
    packages = [
        json.loads(line)
        for line in (root / packages_descriptor["relative_path"])
        .read_text(encoding="utf-8")
        .splitlines()
        if line
    ]
    other_package = packages[1]["package_id"]

    def mutate(record: dict[str, Any]) -> None:
        record["package_id"] = other_package
        assert record["payload"] is not None
        record["payload"]["package_id"] = other_package

    _mutate_jsonl_record(root, payload, record_type="translator_outputs", mutate=mutate)
    _rewrite_skill_manifest(root, payload)
    with pytest.raises(SkillCorpusIntegrityError, match="package/trace binding mismatch"):
        SkillCorpusStore(root, verify=False).verify_integrity(validate_records=True)


def test_skill_corpus_store_rejects_test_rule_binding_mismatch(
    tmp_path: Path,
    micro_skill_root: Path,
) -> None:
    root = _copy_tree(micro_skill_root, tmp_path / "skill")
    payload = json.loads((root / "manifest.json").read_text(encoding="utf-8"))

    def mutate(record: dict[str, Any]) -> None:
        record["target_rule_id"] = "different_rule"

    _mutate_jsonl_record(root, payload, record_type="deterministic_tests", mutate=mutate)
    _rewrite_skill_manifest(root, payload)
    with pytest.raises(SkillCorpusIntegrityError, match="package/trace/rule binding mismatch"):
        SkillCorpusStore(root, verify=False).verify_integrity(validate_records=True)
