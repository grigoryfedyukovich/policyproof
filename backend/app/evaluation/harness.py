from __future__ import annotations

import math
import time
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import Claim, PolicyModule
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


class EvaluationReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    sample_count: int
    soundness: float = Field(ge=0, le=1)
    false_positive_rate: float = Field(ge=0, le=1)
    precision: float = Field(ge=0, le=1)
    recall: float = Field(ge=0, le=1)
    accuracy: float = Field(ge=0, le=1)
    true_positives: int
    false_positives: int
    true_negatives: int
    false_negatives: int
    p50_latency_ms: float
    p95_latency_ms: float
    finding_counts: dict[str, int]
    cases: tuple[EvaluationCaseResult, ...]


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(percentile * len(ordered)) - 1))
    return ordered[index]


def run_evaluation(
    cases: list[EvaluationCase],
    *,
    timeout_ms: int = 2_000,
) -> EvaluationReport:
    results: list[EvaluationCaseResult] = []
    tp = fp = tn = fn = 0
    for case in cases:
        started = time.perf_counter()
        actual = verify_claim(case.policy_model, case.claim, timeout_ms=timeout_ms).finding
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
    latencies = [item.latency_ms for item in results]
    return EvaluationReport(
        sample_count=total,
        soundness=1.0 - (fp / total if total else 0.0),
        false_positive_rate=fp / negatives if negatives else 0.0,
        precision=precision,
        recall=recall,
        accuracy=(tp + tn) / total if total else 1.0,
        true_positives=tp,
        false_positives=fp,
        true_negatives=tn,
        false_negatives=fn,
        p50_latency_ms=round(_percentile(latencies, 0.50), 3),
        p95_latency_ms=round(_percentile(latencies, 0.95), 3),
        finding_counts=dict(Counter(item.actual_finding.value for item in results)),
        cases=tuple(results),
    )
