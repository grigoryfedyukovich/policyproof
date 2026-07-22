from __future__ import annotations

import hashlib
import json
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import Claim, PolicyModule
from app.dsl.canonicalize import canonicalize_expr
from app.llm.intake import TranslationIntakeError, parse_translation_output


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CertificationReplayCase(FrozenModel):
    case_id: str
    text: str
    expected_claims: tuple[Claim, ...]
    raw_outputs: tuple[str, ...] = Field(min_length=1, max_length=50)


class CertificationAttempt(FrozenModel):
    case_id: str
    repetition: int = Field(ge=1)
    parsed: bool
    semantic_match: bool
    semantic_fingerprint: str | None = None
    error: str | None = None


class CertificationCaseResult(FrozenModel):
    case_id: str
    attempts: tuple[CertificationAttempt, ...]
    parse_success_rate: float = Field(ge=0, le=1)
    semantic_match_rate: float = Field(ge=0, le=1)
    stable: bool
    dominant_fingerprint: str | None = None


class TranslationCertificationReport(FrozenModel):
    model_id: str
    policy_semantic_hash: str
    case_count: int = Field(ge=0)
    attempt_count: int = Field(ge=0)
    parse_success_rate: float = Field(ge=0, le=1)
    semantic_match_rate: float = Field(ge=0, le=1)
    stable_case_rate: float = Field(ge=0, le=1)
    passed: bool
    thresholds: dict[str, float]
    cases: tuple[CertificationCaseResult, ...]


def claim_semantic_fingerprint(claim: Claim) -> str:
    payload = {
        "premise": canonicalize_expr(claim.premise).model_dump(mode="json", exclude_none=True),
        "conclusion": canonicalize_expr(claim.conclusion).model_dump(
            mode="json", exclude_none=True
        ),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def claim_set_fingerprint(claims: tuple[Claim, ...] | list[Claim]) -> str:
    fingerprints = sorted(claim_semantic_fingerprint(claim) for claim in claims)
    encoded = json.dumps(fingerprints, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def run_translation_certification_replay(
    module: PolicyModule,
    cases: tuple[CertificationReplayCase, ...] | list[CertificationReplayCase],
    *,
    minimum_parse_rate: float = 1.0,
    minimum_semantic_match_rate: float = 0.99,
    minimum_stable_case_rate: float = 0.99,
) -> TranslationCertificationReport:
    if not 0 <= minimum_parse_rate <= 1:
        raise ValueError("minimum_parse_rate must be between 0 and 1")
    if not 0 <= minimum_semantic_match_rate <= 1:
        raise ValueError("minimum_semantic_match_rate must be between 0 and 1")
    if not 0 <= minimum_stable_case_rate <= 1:
        raise ValueError("minimum_stable_case_rate must be between 0 and 1")
    from app.dsl.hashes import module_semantic_hash

    results: list[CertificationCaseResult] = []
    total_attempts = 0
    parsed_attempts = 0
    matching_attempts = 0
    stable_cases = 0
    for case in cases:
        expected = claim_set_fingerprint(case.expected_claims)
        attempts: list[CertificationAttempt] = []
        observed: list[str] = []
        for repetition, raw in enumerate(case.raw_outputs, start=1):
            total_attempts += 1
            try:
                accepted = parse_translation_output(raw, module)
            except TranslationIntakeError as error:
                attempts.append(
                    CertificationAttempt(
                        case_id=case.case_id,
                        repetition=repetition,
                        parsed=False,
                        semantic_match=False,
                        error=str(error),
                    )
                )
                continue
            parsed_attempts += 1
            fingerprint = claim_set_fingerprint(accepted.envelope.claims)
            observed.append(fingerprint)
            matched = fingerprint == expected
            matching_attempts += int(matched)
            attempts.append(
                CertificationAttempt(
                    case_id=case.case_id,
                    repetition=repetition,
                    parsed=True,
                    semantic_match=matched,
                    semantic_fingerprint=fingerprint,
                )
            )
        counts = Counter(observed)
        dominant = counts.most_common(1)[0][0] if counts else None
        stable = bool(observed) and len(counts) == 1
        stable_cases += int(stable)
        results.append(
            CertificationCaseResult(
                case_id=case.case_id,
                attempts=tuple(attempts),
                parse_success_rate=sum(item.parsed for item in attempts) / len(attempts),
                semantic_match_rate=sum(item.semantic_match for item in attempts) / len(attempts),
                stable=stable,
                dominant_fingerprint=dominant,
            )
        )
    case_count = len(results)
    parse_rate = parsed_attempts / total_attempts if total_attempts else 0.0
    semantic_rate = matching_attempts / total_attempts if total_attempts else 0.0
    stable_rate = stable_cases / case_count if case_count else 0.0
    thresholds = {
        "minimum_parse_rate": minimum_parse_rate,
        "minimum_semantic_match_rate": minimum_semantic_match_rate,
        "minimum_stable_case_rate": minimum_stable_case_rate,
    }
    return TranslationCertificationReport(
        model_id=module.module_id,
        policy_semantic_hash=module_semantic_hash(module),
        case_count=case_count,
        attempt_count=total_attempts,
        parse_success_rate=parse_rate,
        semantic_match_rate=semantic_rate,
        stable_case_rate=stable_rate,
        passed=(
            parse_rate >= minimum_parse_rate
            and semantic_rate >= minimum_semantic_match_rate
            and stable_rate >= minimum_stable_case_rate
        ),
        thresholds=thresholds,
        cases=tuple(results),
    )
