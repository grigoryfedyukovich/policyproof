from __future__ import annotations

import math
import time
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field

from app.compiler.z3_compiler import CompiledPolicy, compile_policy
from app.dsl.ast import Claim, PolicyModule
from app.dsl.hashes import module_semantic_hash
from app.verifier.models import Finding
from app.verifier.verification import verify_claim


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    case_id: str
    policy_model: PolicyModule
    claim: Claim
    expected_finding: Finding


class EvaluationCaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    case_id: str
    expected_finding: Finding
    actual_finding: Finding
    latency_ms: float = Field(ge=0)
    correct: bool


class ConfidenceInterval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    lower: float = Field(ge=0, le=1)
    upper: float = Field(ge=0, le=1)
    confidence: float = Field(default=0.95, ge=0, le=1)


class EvaluationReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    sample_count: int
    soundness: float = Field(ge=0, le=1)
    false_positive_rate: float = Field(ge=0, le=1)
    precision: float = Field(ge=0, le=1)
    recall: float = Field(ge=0, le=1)
    accuracy: float = Field(ge=0, le=1)
    exact_match_accuracy: float = Field(ge=0, le=1)
    soundness_ci95: ConfidenceInterval
    false_positive_rate_ci95: ConfidenceInterval
    recall_ci95: ConfidenceInterval
    accuracy_ci95: ConfidenceInterval
    exact_match_ci95: ConfidenceInterval
    release_gate_passed: bool
    release_gate_failures: tuple[str, ...] = ()
    true_positives: int
    false_positives: int
    true_negatives: int
    false_negatives: int
    p50_latency_ms: float
    p95_latency_ms: float
    finding_counts: dict[str, int]
    expected_finding_counts: dict[str, int] = Field(default_factory=dict)
    per_finding_accuracy: dict[str, float] = Field(default_factory=dict)
    finding_confusion: dict[str, dict[str, int]] = Field(default_factory=dict)
    high_assurance: bool = False
    secondary_recheck_counts: dict[str, int] = Field(default_factory=dict)
    cases: tuple[EvaluationCaseResult, ...]


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(percentile * len(ordered)) - 1))
    return ordered[index]


def _wilson_interval(
    successes: int, total: int, *, z: float = 1.959963984540054
) -> ConfidenceInterval:
    if total <= 0:
        return ConfidenceInterval(lower=0.0, upper=1.0)
    proportion = successes / total
    denominator = 1 + (z * z / total)
    center = (proportion + z * z / (2 * total)) / denominator
    margin = (
        z
        * math.sqrt((proportion * (1 - proportion) / total) + (z * z / (4 * total * total)))
        / denominator
    )
    return ConfidenceInterval(
        lower=max(0.0, center - margin),
        upper=min(1.0, center + margin),
    )


def run_evaluation(
    cases: list[EvaluationCase],
    *,
    timeout_ms: int = 2_000,
    high_assurance: bool = False,
    secondary_timeout_ms: int | None = None,
) -> EvaluationReport:
    results: list[EvaluationCaseResult] = []
    secondary_counts: Counter[str] = Counter()
    tp = fp = tn = fn = 0
    compiled_by_hash: dict[str, CompiledPolicy] = {}
    for case in cases:
        started = time.perf_counter()
        policy_hash = module_semantic_hash(case.policy_model)
        compiled = compiled_by_hash.get(policy_hash)
        if compiled is None:
            compiled = compile_policy(case.policy_model)
            compiled_by_hash[policy_hash] = compiled
        verification = verify_claim(
            case.policy_model,
            case.claim,
            timeout_ms=timeout_ms,
            compiled=compiled,
            high_assurance=high_assurance,
            secondary_timeout_ms=secondary_timeout_ms,
        )
        actual = verification.finding
        secondary = verification.evidence.secondary_solver_recheck
        if secondary is not None:
            secondary_counts[secondary.status.value] += 1
        elapsed = (time.perf_counter() - started) * 1000
        expected_valid = case.expected_finding == Finding.VALID
        actual_valid = actual == Finding.VALID
        if expected_valid and actual_valid:
            tp += 1
        elif not expected_valid and actual_valid:
            fp += 1
        elif not expected_valid and not actual_valid:
            tn += 1
        else:
            fn += 1
        results.append(
            EvaluationCaseResult(
                case_id=case.case_id,
                expected_finding=case.expected_finding,
                actual_finding=actual,
                latency_ms=round(elapsed, 3),
                correct=actual == case.expected_finding,
            )
        )
    total = len(results)
    negatives = fp + tn
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    soundness = 1.0 - (fp / total if total else 0.0)
    false_positive_rate = fp / negatives if negatives else 0.0
    accuracy = (tp + tn) / total if total else 1.0
    exact_matches = sum(item.correct for item in results)
    exact_match_accuracy = exact_matches / total if total else 1.0
    soundness_ci = _wilson_interval(total - fp, total)
    false_positive_rate_ci = _wilson_interval(fp, negatives)
    recall_ci = _wilson_interval(tp, tp + fn)
    accuracy_ci = _wilson_interval(tp + tn, total)
    exact_match_ci = _wilson_interval(exact_matches, total)
    gate_failures: list[str] = []
    if soundness_ci.lower < 0.99:
        gate_failures.append(f"95% soundness lower bound {soundness_ci.lower:.4f} is below 0.9900")
    if fp > 0:
        gate_failures.append(f"evaluation contains {fp} false positive(s)")
    if exact_match_accuracy < 0.95:
        gate_failures.append(f"exact finding accuracy {exact_match_accuracy:.4f} is below 0.9500")
    internal_findings = {
        Finding.INTERNAL_VALIDATION_ERROR,
        Finding.POLICY_MODEL_INVALID,
        Finding.SOLVER_UNKNOWN,
    }
    internal_count = sum(item.actual_finding in internal_findings for item in results)
    if internal_count:
        gate_failures.append(f"evaluation contains {internal_count} internal/unknown result(s)")
    latencies = [item.latency_ms for item in results]
    expected_counts = Counter(item.expected_finding.value for item in results)
    correct_counts = Counter(item.expected_finding.value for item in results if item.correct)
    per_finding_accuracy = {
        finding: correct_counts[finding] / count
        for finding, count in sorted(expected_counts.items())
    }
    confusion: dict[str, dict[str, int]] = {}
    for item in results:
        expected_value = item.expected_finding.value
        actual_value = item.actual_finding.value
        confusion.setdefault(expected_value, {})[actual_value] = (
            confusion.setdefault(expected_value, {}).get(actual_value, 0) + 1
        )
    return EvaluationReport(
        sample_count=total,
        soundness=soundness,
        false_positive_rate=false_positive_rate,
        precision=precision,
        recall=recall,
        accuracy=accuracy,
        exact_match_accuracy=exact_match_accuracy,
        soundness_ci95=soundness_ci,
        false_positive_rate_ci95=false_positive_rate_ci,
        recall_ci95=recall_ci,
        accuracy_ci95=accuracy_ci,
        exact_match_ci95=exact_match_ci,
        release_gate_passed=not gate_failures,
        release_gate_failures=tuple(gate_failures),
        true_positives=tp,
        false_positives=fp,
        true_negatives=tn,
        false_negatives=fn,
        p50_latency_ms=round(_percentile(latencies, 0.50), 3),
        p95_latency_ms=round(_percentile(latencies, 0.95), 3),
        finding_counts=dict(Counter(item.actual_finding.value for item in results)),
        expected_finding_counts=dict(expected_counts),
        per_finding_accuracy=per_finding_accuracy,
        finding_confusion=confusion,
        high_assurance=high_assurance,
        secondary_recheck_counts=dict(secondary_counts),
        cases=tuple(results),
    )
