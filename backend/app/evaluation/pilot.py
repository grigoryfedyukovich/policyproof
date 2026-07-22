from __future__ import annotations

import hashlib
import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.compiler.z3_compiler import CompiledPolicy, compile_policy
from app.evaluation.corpus import CorpusCaseKind, CorpusStore, validate_output_expectation
from app.evaluation.harness import EvaluationCase, EvaluationReport, run_evaluation
from app.verifier.ensemble import verify_translation_batch_ensemble

PILOT_BENCHMARK_VERSION = "0.1"
PILOT_GENERATOR_VERSION = "policyproof-0.7.0"


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class PilotCaseRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    domain_id: str
    kind: CorpusCaseKind
    expected_alignment_status: str
    gold_claim_count: int = Field(ge=1)
    expected_findings: tuple[str, ...]


class PilotManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    benchmark_version: str = PILOT_BENCHMARK_VERSION
    generator_version: str = PILOT_GENERATOR_VERSION
    source_corpus_version: str
    source_manifest_sha256: str
    case_count: int = Field(ge=1)
    gold_claim_count: int = Field(ge=1)
    counts_by_domain: dict[str, int]
    counts_by_kind: dict[str, int]
    counts_by_expected_finding: dict[str, int]
    cases: tuple[PilotCaseRef, ...]
    content_sha256: str

    @model_validator(mode="after")
    def validate_counts(self) -> PilotManifest:
        if self.case_count != len(self.cases):
            raise ValueError("pilot case_count does not match cases")
        if self.gold_claim_count != sum(item.gold_claim_count for item in self.cases):
            raise ValueError("pilot gold_claim_count does not match cases")
        return self

    def content_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude={"content_sha256"})

    def verify_hash(self) -> None:
        expected = hashlib.sha256(
            _canonical_json(self.content_payload()).encode("utf-8")
        ).hexdigest()
        if expected != self.content_sha256:
            raise ValueError("pilot manifest content hash mismatch")


class PilotFailure(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    stage: str
    expected: str
    actual: str


class PilotBenchmarkReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    benchmark_version: str
    case_count: int = Field(ge=0)
    gold_claim_count: int = Field(ge=0)
    output_count: int = Field(ge=0)
    intake_contract_rate: float = Field(ge=0, le=1)
    alignment_exact_rate: float = Field(ge=0, le=1)
    evaluation: EvaluationReport
    release_gate_passed: bool
    release_gate_failures: tuple[str, ...]
    elapsed_ms: float = Field(ge=0)
    failures: tuple[PilotFailure, ...] = ()


def _source_manifest_hash(root: Path) -> str:
    return hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()


def generate_pilot_manifest(
    corpus_root: str | Path,
    destination: str | Path,
    *,
    single_per_domain_finding: int = 40,
    multi_per_domain: int = 40,
    overwrite: bool = False,
) -> PilotManifest:
    if single_per_domain_finding < 1 or multi_per_domain < 1:
        raise ValueError("pilot sampling counts must be positive")
    root = Path(corpus_root)
    store = CorpusStore(root)
    store.verify_integrity(validate_records=True)
    destination_path = Path(destination)
    if destination_path.exists() and not overwrite:
        raise FileExistsError(destination_path)

    singles: dict[tuple[str, str], list[Any]] = defaultdict(list)
    multis: dict[str, list[Any]] = defaultdict(list)
    for case in store.iter_cases():
        if case.kind == CorpusCaseKind.CLEAN_SINGLE:
            singles[(case.domain_id, case.expected_findings[0].value)].append(case)
        elif case.kind == CorpusCaseKind.CLEAN_MULTI:
            multis[case.domain_id].append(case)

    selected = []
    for key in sorted(singles):
        values = sorted(singles[key], key=lambda item: item.case_id)
        if len(values) < single_per_domain_finding:
            raise ValueError(f"insufficient clean single cases for {key}")
        selected.extend(values[:single_per_domain_finding])
    for domain_id in sorted(multis):
        values = sorted(multis[domain_id], key=lambda item: item.case_id)
        if len(values) < multi_per_domain:
            raise ValueError(f"insufficient clean multi cases for {domain_id}")
        selected.extend(values[:multi_per_domain])
    selected.sort(key=lambda item: item.case_id)

    case_refs = tuple(
        PilotCaseRef(
            case_id=case.case_id,
            domain_id=case.domain_id,
            kind=case.kind,
            expected_alignment_status=case.expected_alignment_status.value,
            gold_claim_count=len(case.gold_claims),
            expected_findings=tuple(item.value for item in case.expected_findings),
        )
        for case in selected
    )
    domain_counts = Counter(item.domain_id for item in selected)
    kind_counts = Counter(item.kind.value for item in selected)
    finding_counts = Counter(
        finding.value for item in selected for finding in item.expected_findings
    )
    payload = {
        "benchmark_version": PILOT_BENCHMARK_VERSION,
        "generator_version": PILOT_GENERATOR_VERSION,
        "source_corpus_version": store.manifest.corpus_version,
        "source_manifest_sha256": _source_manifest_hash(root),
        "case_count": len(case_refs),
        "gold_claim_count": sum(item.gold_claim_count for item in case_refs),
        "counts_by_domain": dict(sorted(domain_counts.items())),
        "counts_by_kind": dict(sorted(kind_counts.items())),
        "counts_by_expected_finding": dict(sorted(finding_counts.items())),
        "cases": [item.model_dump(mode="json") for item in case_refs],
    }
    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    manifest = PilotManifest.model_validate({**payload, "content_sha256": digest})
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    destination_path.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return manifest


def load_pilot_manifest(path: str | Path) -> PilotManifest:
    manifest = PilotManifest.model_validate_json(Path(path).read_text(encoding="utf-8"))
    manifest.verify_hash()
    return manifest


def run_pilot_benchmark(
    corpus_root: str | Path,
    manifest_path: str | Path,
    *,
    limit: int | None = None,
    timeout_ms: int = 2_000,
    high_assurance: bool = False,
) -> PilotBenchmarkReport:
    started = time.perf_counter()
    root = Path(corpus_root)
    store = CorpusStore(root)
    store.verify_integrity(validate_records=False)
    manifest = load_pilot_manifest(manifest_path)
    if manifest.source_corpus_version != store.manifest.corpus_version:
        raise ValueError("pilot manifest references a different corpus version")
    if manifest.source_manifest_sha256 != _source_manifest_hash(root):
        raise ValueError("pilot manifest source corpus hash mismatch")

    refs = list(manifest.cases)
    if limit is not None and limit > 0:
        refs = refs[:limit]
    case_by_id = {case.case_id: case for case in store.iter_cases()}
    failures: list[PilotFailure] = []
    evaluation_cases: list[EvaluationCase] = []
    output_count = 0
    intake_checks = 0
    intake_passes = 0
    alignment_checks = 0
    alignment_passes = 0
    compiled_by_domain: dict[str, CompiledPolicy] = {}

    for ref in refs:
        case = case_by_id.get(ref.case_id)
        if case is None:
            failures.append(
                PilotFailure(
                    case_id=ref.case_id,
                    stage="manifest",
                    expected="case present in source corpus",
                    actual="missing",
                )
            )
            continue
        module = store.get_policy(case.domain_id)
        compiled = compiled_by_domain.get(case.domain_id)
        if compiled is None:
            compiled = compile_policy(module)
            compiled_by_domain[case.domain_id] = compiled
        outputs = store.outputs_for_case(case.case_id)
        output_count += len(outputs)
        for output in outputs:
            intake_checks += 1
            try:
                validate_output_expectation(output, module)
                intake_passes += 1
            except ValueError as error:
                failures.append(
                    PilotFailure(
                        case_id=case.case_id,
                        stage=f"intake:{output.translator_id}",
                        expected=output.expected_intake.value,
                        actual=str(error),
                    )
                )
        ensemble = verify_translation_batch_ensemble(
            module,
            [output.as_raw_output() for output in outputs],
            required_agreement=case.required_agreement,
            timeout_ms=timeout_ms,
            high_assurance=high_assurance,
            compiled=compiled,
        )
        alignment_checks += 1
        if ensemble.status == case.expected_alignment_status:
            alignment_passes += 1
        else:
            failures.append(
                PilotFailure(
                    case_id=case.case_id,
                    stage="alignment",
                    expected=case.expected_alignment_status.value,
                    actual=ensemble.status.value,
                )
            )
        for claim, expected in zip(case.gold_claims, case.expected_findings, strict=True):
            evaluation_cases.append(
                EvaluationCase(
                    case_id=f"{case.case_id}:{claim.claim_id}",
                    policy_model=module,
                    claim=claim,
                    expected_finding=expected,
                )
            )

    evaluation = run_evaluation(
        evaluation_cases,
        timeout_ms=timeout_ms,
        high_assurance=high_assurance,
    )
    intake_rate = intake_passes / intake_checks if intake_checks else 1.0
    alignment_rate = alignment_passes / alignment_checks if alignment_checks else 1.0
    gate_failures: list[str] = []
    if intake_rate < 1.0:
        gate_failures.append(f"intake contract rate {intake_rate:.4f} is below 1.0000")
    if alignment_rate < 1.0:
        gate_failures.append(f"alignment exact rate {alignment_rate:.4f} is below 1.0000")
    if not evaluation.release_gate_passed:
        gate_failures.extend(evaluation.release_gate_failures)
    if failures:
        gate_failures.append(f"pilot benchmark contains {len(failures)} contract failure(s)")
    elapsed = (time.perf_counter() - started) * 1_000
    return PilotBenchmarkReport(
        benchmark_version=manifest.benchmark_version,
        case_count=len(refs),
        gold_claim_count=len(evaluation_cases),
        output_count=output_count,
        intake_contract_rate=intake_rate,
        alignment_exact_rate=alignment_rate,
        evaluation=evaluation,
        release_gate_passed=not gate_failures,
        release_gate_failures=tuple(dict.fromkeys(gate_failures)),
        elapsed_ms=round(elapsed, 3),
        failures=tuple(failures),
    )
