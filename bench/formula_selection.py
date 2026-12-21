"""Select among independently reviewed formula proofs for the same public question."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.translation.decision import PublicInput
from app.translation.formula_models import FormulaReply
from app.translation.route_models import TargetIdentity

from bench.formula_semantics import (
    Question,
    QuestionExpectation,
    ReadingResult,
    ReadingsResult,
    SemanticContract,
    check_readings,
    check_semantics,
)

Answer = Literal["yes", "no"]


@dataclass(frozen=True)
class ReviewedCandidate:
    candidate_id: str
    formula: FormulaReply
    contracts: tuple[SemanticContract, ...]
    candidate_target: TargetIdentity | None = None


@dataclass(frozen=True)
class CandidateDecision:
    candidate_id: str
    result: ReadingsResult


@dataclass(frozen=True)
class SelectionResult:
    answer: Answer | None
    reason: Literal["supported", "reviewed_disagreement", "no_supported_answer"]
    supporting_candidates: tuple[str, ...]
    candidates: tuple[CandidateDecision, ...]


def _reading_key(question: Question) -> tuple:
    evidence = tuple(sorted((span.start, span.end, span.quote) for span in question.evidence))
    if isinstance(question, QuestionExpectation):
        threshold_key = ()
        if (threshold := question.threshold) is not None:
            bound = threshold.bound
            number = (bound, 1) if isinstance(bound, int) else (bound.numerator, bound.denominator)
            threshold_key = (
                threshold.quantity,
                threshold.operator,
                number,
                tuple(sorted((span.start, span.end, span.quote) for span in threshold.evidence)),
            )
        return (
            "target",
            question.actor,
            question.action,
            question.object,
            question.level,
            question.polarity,
            threshold_key,
            evidence,
        )
    return (
        question.operator,
        tuple(sorted(_reading_key(part) for part in question.components)),
        evidence,
    )


def _check_candidate(
    public: PublicInput, candidate: ReviewedCandidate, timeout_ms: int
) -> ReadingsResult:
    if len(candidate.contracts) > 1:
        return check_readings(
            public,
            candidate.formula,
            candidate.contracts,
            candidate_target=candidate.candidate_target,
            timeout_ms=timeout_ms,
        )
    contract = candidate.contracts[0]
    result = check_semantics(
        public,
        candidate.formula,
        contract,
        candidate_target=candidate.candidate_target,
        timeout_ms=timeout_ms,
    )
    answer: Answer | None = None
    if result.reviewed_query_finding == "ENTAILED":
        answer = "yes"
    elif result.reviewed_query_finding == "REFUTED":
        answer = "no"
    return ReadingsResult(
        (ReadingResult(contract.question, result),), answer, result.reviewed_supports_saved_answer
    )


def select_reviewed_answer(
    public: PublicInput,
    candidates: Sequence[ReviewedCandidate],
    *,
    timeout_ms: int = 500,
) -> SelectionResult:
    """Withhold conflicts and select only a recorded answer with its own reviewed proof."""
    if not candidates or any(not c.candidate_id or not c.contracts for c in candidates):
        raise ValueError("Each candidate needs an ID and reviewed contracts")
    if len({c.candidate_id for c in candidates}) != len(candidates):
        raise ValueError("Candidate IDs must be distinct")

    readings = tuple(
        {_reading_key(contract.question) for contract in c.contracts} for c in candidates
    )
    if any(
        len(keys) != len(c.contracts) or keys != readings[0]
        for keys, c in zip(readings, candidates, strict=True)
    ):
        raise ValueError("Candidates must cover the same distinct reviewed readings")

    checked = tuple(
        CandidateDecision(c.candidate_id, _check_candidate(public, c, timeout_ms))
        for c in sorted(candidates, key=lambda c: c.candidate_id)
    )
    # Even one conflicting reviewed reading blocks promotion of a candidate's shared answer.
    conclusions = {
        reading.semantics.reviewed_query_finding
        for row in checked
        for reading in row.result.readings
        if reading.semantics.reviewed_query_finding in {"ENTAILED", "REFUTED"}
    }
    if len(conclusions) > 1:
        return SelectionResult(None, "reviewed_disagreement", (), checked)

    supported = tuple(row for row in checked if row.result.reviewed_supports_saved_answer)
    if supported:
        return SelectionResult(
            supported[0].result.reviewed_decision,
            "supported",
            tuple(row.candidate_id for row in supported),
            checked,
        )
    return SelectionResult(None, "no_supported_answer", (), checked)
