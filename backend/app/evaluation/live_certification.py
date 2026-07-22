from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from collections.abc import Callable, Sequence
from statistics import median
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.compiler.z3_compiler import compile_policy
from app.dsl.ast import Claim, PolicyModule
from app.evaluation.certification import claim_set_fingerprint
from app.evaluation.corpus import CorpusReplayProvider, CorpusStore
from app.evaluation.governance import (
    AnnotationDisposition,
    BenchmarkPackageStore,
    BenchmarkSplit,
)
from app.llm.intake import TranslationIntakeError, parse_translation_output
from app.llm.provider import ProviderCallError, StructuredOutputProvider
from app.llm.services import ClaimTranslationService
from app.verifier.alignment import AlignmentStatus
from app.verifier.ensemble import verify_translation_batch_ensemble
from app.verifier.models import Finding

LIVE_CERTIFICATION_VERSION = "0.1"
TRANSLATOR_IDS = ("translator_a", "translator_b", "translator_c")


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LiveCertificationCase(FrozenModel):
    case_id: str
    text: str
    policy_model: PolicyModule
    expected_claims: tuple[Claim, ...] = Field(min_length=1)
    expected_findings: tuple[Finding, ...] = Field(min_length=1)
    expected_alignment_status: AlignmentStatus = AlignmentStatus.ALIGNED
    split: BenchmarkSplit = BenchmarkSplit.TEST
    tags: tuple[str, ...] = ()

    @model_validator(mode="after")
    def matching_claim_labels(self) -> LiveCertificationCase:
        if len(self.expected_claims) != len(self.expected_findings):
            raise ValueError("one expected finding is required per expected claim")
        return self


class ProviderCallRecord(FrozenModel):
    translator_id: str
    provider: str
    model_name: str
    response_id: str | None = None
    request_id: str | None = None
    latency_ms: float = Field(ge=0)
    parsed: bool
    policy_binding_valid: bool
    translator_id_valid: bool
    semantic_match: bool
    semantic_fingerprint: str | None = None
    usage: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    raw_output: str | None = None
    error: str | None = None


class LiveCertificationAttempt(FrozenModel):
    case_id: str
    repetition: int = Field(ge=1)
    calls: tuple[ProviderCallRecord, ...]
    alignment_status: AlignmentStatus
    expected_alignment_status: AlignmentStatus
    actual_findings: tuple[Finding, ...]
    expected_findings: tuple[Finding, ...]
    parse_complete: bool
    semantic_complete: bool
    alignment_match: bool
    finding_match: bool
    false_positive_valid_count: int = Field(ge=0)
    attempt_fingerprint: str
    elapsed_ms: float = Field(ge=0)


class LiveCertificationCaseResult(FrozenModel):
    case_id: str
    split: BenchmarkSplit
    attempts: tuple[LiveCertificationAttempt, ...]
    parse_rate: float = Field(ge=0, le=1)
    semantic_match_rate: float = Field(ge=0, le=1)
    alignment_match_rate: float = Field(ge=0, le=1)
    finding_match_rate: float = Field(ge=0, le=1)
    stable: bool
    false_positive_valid_count: int = Field(ge=0)


class LiveCertificationThresholds(FrozenModel):
    minimum_parse_rate: float = Field(default=1.0, ge=0, le=1)
    minimum_semantic_match_rate: float = Field(default=0.99, ge=0, le=1)
    minimum_alignment_match_rate: float = Field(default=0.99, ge=0, le=1)
    minimum_finding_match_rate: float = Field(default=0.99, ge=0, le=1)
    minimum_stable_case_rate: float = Field(default=0.99, ge=0, le=1)
    require_zero_false_positive_valid: bool = True


class LiveCertificationRun(FrozenModel):
    certification_version: str = LIVE_CERTIFICATION_VERSION
    run_id: str
    provider: str
    requested_model: str
    prompt_version: str
    schema_version: str
    repetition_count: int = Field(ge=1, le=20)
    case_count: int = Field(ge=0)
    provider_call_count: int = Field(ge=0)
    parse_rate: float = Field(ge=0, le=1)
    semantic_match_rate: float = Field(ge=0, le=1)
    alignment_match_rate: float = Field(ge=0, le=1)
    finding_match_rate: float = Field(ge=0, le=1)
    stable_case_rate: float = Field(ge=0, le=1)
    false_positive_valid_count: int = Field(ge=0)
    p50_call_latency_ms: float = Field(ge=0)
    p95_call_latency_ms: float = Field(ge=0)
    total_usage: dict[str, int | float]
    thresholds: LiveCertificationThresholds
    passed: bool
    gate_failures: tuple[str, ...]
    cases: tuple[LiveCertificationCaseResult, ...]
    content_sha256: str

    def verify_content_hash(self) -> bool:
        payload = self.model_dump(mode="json", exclude={"content_sha256"})
        return _sha256_json(payload) == self.content_sha256


ProviderFactory = Callable[[LiveCertificationCase], StructuredOutputProvider]


def _sha256_json(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def _percentile(values: Sequence[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _finding_tuple(values: Sequence[Finding]) -> tuple[Finding, ...]:
    return tuple(sorted(values, key=lambda item: item.value))


def _attempt_fingerprint(
    *,
    alignment: AlignmentStatus,
    findings: tuple[Finding, ...],
    calls: Sequence[ProviderCallRecord],
) -> str:
    payload = {
        "alignment": alignment.value,
        "findings": [item.value for item in findings],
        "translator_fingerprints": sorted(
            item.semantic_fingerprint or f"ERROR:{item.error}" for item in calls
        ),
    }
    return _sha256_json(payload)


def _sum_usage(records: Sequence[ProviderCallRecord]) -> dict[str, int | float]:
    totals: dict[str, int | float] = {}
    for record in records:
        for key, value in (record.usage or {}).items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            totals[key] = totals.get(key, 0) + value
    return totals


def run_live_translation_certification(
    cases: Sequence[LiveCertificationCase],
    *,
    provider_factory: ProviderFactory,
    run_id: str,
    requested_model: str,
    prompt_version: str = "claim-v0.2",
    repetitions: int = 3,
    required_agreement: int = 3,
    timeout_ms: int = 2_000,
    thresholds: LiveCertificationThresholds | None = None,
    include_raw_outputs: bool = True,
) -> LiveCertificationRun:
    if repetitions < 1 or repetitions > 20:
        raise ValueError("repetitions must be between 1 and 20")
    if required_agreement < 1 or required_agreement > len(TRANSLATOR_IDS):
        raise ValueError("required_agreement must be between 1 and 3")
    limits = thresholds or LiveCertificationThresholds()
    case_results: list[LiveCertificationCaseResult] = []
    all_calls: list[ProviderCallRecord] = []
    provider_names: Counter[str] = Counter()
    for case in cases:
        provider = provider_factory(case)
        provider_names[provider.provider_name] += 1
        service = ClaimTranslationService(provider, prompt_version=prompt_version)
        compiled = compile_policy(case.policy_model)
        expected_claim_fingerprint = claim_set_fingerprint(case.expected_claims)
        expected_findings = _finding_tuple(case.expected_findings)
        attempts: list[LiveCertificationAttempt] = []
        for repetition in range(1, repetitions + 1):
            attempt_started = time.perf_counter()
            calls: list[ProviderCallRecord] = []
            raw_outputs: list[str] = []
            for translator_id in TRANSLATOR_IDS:
                started = time.perf_counter()
                try:
                    result = service.translate(
                        text=case.text,
                        module=case.policy_model,
                        translator_id=translator_id,
                    )
                    raw = result.raw_output
                    policy_binding_valid = False
                    translator_id_valid = result.parsed.translator_id == translator_id
                    semantic_fingerprint: str | None = None
                    semantic_match = False
                    try:
                        accepted = parse_translation_output(raw, case.policy_model)
                        policy_binding_valid = True
                        semantic_fingerprint = claim_set_fingerprint(accepted.envelope.claims)
                        semantic_match = semantic_fingerprint == expected_claim_fingerprint
                    except TranslationIntakeError as error:
                        calls.append(
                            ProviderCallRecord(
                                translator_id=translator_id,
                                provider=result.provider,
                                model_name=result.model_name,
                                response_id=result.response_id,
                                request_id=result.request_id,
                                latency_ms=round((time.perf_counter() - started) * 1_000, 3),
                                parsed=False,
                                policy_binding_valid=False,
                                translator_id_valid=translator_id_valid,
                                semantic_match=False,
                                usage=result.usage,
                                metadata=result.metadata,
                                raw_output=raw if include_raw_outputs else None,
                                error=str(error),
                            )
                        )
                        raw_outputs.append(raw)
                        continue
                    calls.append(
                        ProviderCallRecord(
                            translator_id=translator_id,
                            provider=result.provider,
                            model_name=result.model_name,
                            response_id=result.response_id,
                            request_id=result.request_id,
                            latency_ms=round((time.perf_counter() - started) * 1_000, 3),
                            parsed=True,
                            policy_binding_valid=policy_binding_valid,
                            translator_id_valid=translator_id_valid,
                            semantic_match=semantic_match,
                            semantic_fingerprint=semantic_fingerprint,
                            usage=result.usage,
                            metadata=result.metadata,
                            raw_output=raw if include_raw_outputs else None,
                        )
                    )
                    raw_outputs.append(raw)
                except ProviderCallError as error:
                    calls.append(
                        ProviderCallRecord(
                            translator_id=translator_id,
                            provider=provider.provider_name,
                            model_name=provider.model_name,
                            latency_ms=round((time.perf_counter() - started) * 1_000, 3),
                            parsed=False,
                            policy_binding_valid=False,
                            translator_id_valid=False,
                            semantic_match=False,
                            error=str(error),
                        )
                    )
            all_calls.extend(calls)
            ensemble = verify_translation_batch_ensemble(
                case.policy_model,
                raw_outputs,
                required_agreement=required_agreement,
                timeout_ms=timeout_ms,
                compiled=compiled,
            )
            actual_findings = _finding_tuple(tuple(item.finding for item in ensemble.groups))
            aligned_expected = case.expected_alignment_status in {
                AlignmentStatus.ALIGNED,
                AlignmentStatus.DEGRADED,
                AlignmentStatus.PARTIAL,
            }
            if aligned_expected:
                finding_match = actual_findings == expected_findings
                actual_valid = sum(item == Finding.VALID for item in actual_findings)
                expected_valid = sum(item == Finding.VALID for item in expected_findings)
                false_positive_valid = max(0, actual_valid - expected_valid)
            elif case.expected_alignment_status == AlignmentStatus.AMBIGUOUS:
                finding_match = bool(actual_findings) and all(
                    item == Finding.TRANSLATION_AMBIGUOUS for item in actual_findings
                )
                false_positive_valid = 0
            elif case.expected_alignment_status == AlignmentStatus.NO_TRANSLATION:
                finding_match = not actual_findings
                false_positive_valid = 0
            else:
                finding_match = bool(actual_findings) and all(
                    item == Finding.SOLVER_UNKNOWN for item in actual_findings
                )
                false_positive_valid = 0
            parse_complete = len(calls) == len(TRANSLATOR_IDS) and all(
                item.parsed and item.policy_binding_valid and item.translator_id_valid
                for item in calls
            )
            semantic_complete = parse_complete and all(item.semantic_match for item in calls)
            attempts.append(
                LiveCertificationAttempt(
                    case_id=case.case_id,
                    repetition=repetition,
                    calls=tuple(calls),
                    alignment_status=ensemble.status,
                    expected_alignment_status=case.expected_alignment_status,
                    actual_findings=actual_findings,
                    expected_findings=expected_findings,
                    parse_complete=parse_complete,
                    semantic_complete=semantic_complete,
                    alignment_match=ensemble.status == case.expected_alignment_status,
                    finding_match=finding_match,
                    false_positive_valid_count=false_positive_valid,
                    attempt_fingerprint=_attempt_fingerprint(
                        alignment=ensemble.status,
                        findings=actual_findings,
                        calls=calls,
                    ),
                    elapsed_ms=round((time.perf_counter() - attempt_started) * 1_000, 3),
                )
            )
        fingerprints = {item.attempt_fingerprint for item in attempts}
        call_count = len(attempts) * len(TRANSLATOR_IDS)
        case_results.append(
            LiveCertificationCaseResult(
                case_id=case.case_id,
                split=case.split,
                attempts=tuple(attempts),
                parse_rate=(
                    sum(record.parsed for attempt in attempts for record in attempt.calls)
                    / call_count
                ),
                semantic_match_rate=(
                    sum(record.semantic_match for attempt in attempts for record in attempt.calls)
                    / call_count
                ),
                alignment_match_rate=sum(item.alignment_match for item in attempts) / len(attempts),
                finding_match_rate=sum(item.finding_match for item in attempts) / len(attempts),
                stable=len(fingerprints) == 1,
                false_positive_valid_count=sum(
                    item.false_positive_valid_count for item in attempts
                ),
            )
        )
    total_calls = len(all_calls)
    total_attempts = sum(len(item.attempts) for item in case_results)
    parse_rate = sum(item.parsed for item in all_calls) / total_calls if total_calls else 0.0
    semantic_rate = (
        sum(item.semantic_match for item in all_calls) / total_calls if total_calls else 0.0
    )
    alignment_rate = (
        sum(attempt.alignment_match for item in case_results for attempt in item.attempts)
        / total_attempts
        if total_attempts
        else 0.0
    )
    finding_rate = (
        sum(attempt.finding_match for item in case_results for attempt in item.attempts)
        / total_attempts
        if total_attempts
        else 0.0
    )
    stable_rate = (
        sum(item.stable for item in case_results) / len(case_results) if case_results else 0.0
    )
    false_positive_count = sum(item.false_positive_valid_count for item in case_results)
    failures: list[str] = []
    if parse_rate < limits.minimum_parse_rate:
        failures.append(f"parse rate {parse_rate:.4f} is below {limits.minimum_parse_rate:.4f}")
    if semantic_rate < limits.minimum_semantic_match_rate:
        failures.append(
            "semantic match rate "
            f"{semantic_rate:.4f} is below {limits.minimum_semantic_match_rate:.4f}"
        )
    if alignment_rate < limits.minimum_alignment_match_rate:
        failures.append(
            "alignment match rate "
            f"{alignment_rate:.4f} is below {limits.minimum_alignment_match_rate:.4f}"
        )
    if finding_rate < limits.minimum_finding_match_rate:
        failures.append(
            f"finding match rate {finding_rate:.4f} is below {limits.minimum_finding_match_rate:.4f}"
        )
    if stable_rate < limits.minimum_stable_case_rate:
        failures.append(
            f"stable case rate {stable_rate:.4f} is below {limits.minimum_stable_case_rate:.4f}"
        )
    if limits.require_zero_false_positive_valid and false_positive_count:
        failures.append(f"observed {false_positive_count} false-positive VALID result(s)")
    latencies = [item.latency_ms for item in all_calls]
    provider_name = provider_names.most_common(1)[0][0] if provider_names else "unknown"
    draft = LiveCertificationRun(
        run_id=run_id,
        provider=provider_name,
        requested_model=requested_model,
        prompt_version=prompt_version,
        schema_version="TranslationEnvelope:0.2",
        repetition_count=repetitions,
        case_count=len(case_results),
        provider_call_count=total_calls,
        parse_rate=parse_rate,
        semantic_match_rate=semantic_rate,
        alignment_match_rate=alignment_rate,
        finding_match_rate=finding_rate,
        stable_case_rate=stable_rate,
        false_positive_valid_count=false_positive_count,
        p50_call_latency_ms=round(median(latencies), 3) if latencies else 0.0,
        p95_call_latency_ms=round(_percentile(latencies, 0.95), 3),
        total_usage=_sum_usage(all_calls),
        thresholds=limits,
        passed=not failures,
        gate_failures=tuple(failures),
        cases=tuple(case_results),
        content_sha256="0" * 64,
    )
    content_hash = _sha256_json(draft.model_dump(mode="json", exclude={"content_sha256"}))
    return draft.model_copy(update={"content_sha256": content_hash})


def run_corpus_live_certification_replay(
    corpus_root: str,
    benchmark_root: str,
    *,
    run_id: str = "local-replay",
    split: BenchmarkSplit = BenchmarkSplit.TEST,
    limit: int | None = None,
    repetitions: int = 3,
    timeout_ms: int = 2_000,
) -> LiveCertificationRun:
    corpus = CorpusStore(corpus_root)
    corpus.verify_integrity(validate_records=True)
    package = BenchmarkPackageStore(benchmark_root)
    report = package.verify_integrity(source_corpus_root=corpus_root)
    if not report.integrity_valid or not report.source_binding_valid:
        raise ValueError("benchmark package did not pass integrity validation")
    resolved = package.resolved_labels()
    benchmark_refs = tuple(package.iter_cases())
    source_case_ids = {item.case_id: item.source_case_id for item in benchmark_refs}
    cases: list[LiveCertificationCase] = []
    for ref in benchmark_refs:
        label = resolved.get(ref.case_id)
        if ref.split != split or label is None:
            continue
        if label.disposition != AnnotationDisposition.ACCEPT:
            continue
        source_case = corpus.get_case(ref.source_case_id)
        cases.append(
            LiveCertificationCase(
                case_id=ref.case_id,
                text=source_case.query_text,
                policy_model=corpus.get_policy(source_case.domain_id),
                expected_claims=source_case.gold_claims,
                expected_findings=label.expected_findings,
                expected_alignment_status=label.expected_alignment_status
                or AlignmentStatus.ALIGNED,
                split=ref.split,
                tags=ref.tags,
            )
        )
        if limit is not None and len(cases) >= limit:
            break
    return run_live_translation_certification(
        cases,
        provider_factory=lambda item: CorpusReplayProvider(
            corpus,
            case_id=source_case_ids[item.case_id],
        ),
        run_id=run_id,
        requested_model=CorpusReplayProvider.model_name,
        repetitions=repetitions,
        timeout_ms=timeout_ms,
    )
