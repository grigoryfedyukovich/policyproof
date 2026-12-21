"""Replay frozen formula pairs with explicitly bound source review coverage."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.translation.decision import PublicInput, Record, fingerprint
from app.translation.formula_models import FormulaReply
from pydantic import model_validator

from bench.formula_selection import (
    Answer,
    ReviewedCandidate,
    SelectionResult,
    select_reviewed_answer,
)
from bench.formula_semantics import SemanticContract


class ArchivedArm(Record):
    capture_state: str
    native_state: str
    response_sha256: str | None
    answer: Answer | None
    formula: FormulaReply | None
    failure: str | None = None

    @model_validator(mode="after")
    def check_answer(self) -> ArchivedArm:
        if self.answer is not None and self.formula is None:
            raise ValueError("A recorded binary answer needs its admitted formula")
        return self


class ArchivedPair(Record):
    public: PublicInput
    request_sha256: str
    arms: dict[str, ArchivedArm]


class BoundReview(Record):
    pair_sha256: str
    contracts: dict[str, tuple[SemanticContract, ...]]


@dataclass(frozen=True)
class ReplayDecision:
    answer: Answer | None
    reason: Literal[
        "no_saved_binary",
        "missing_review",
        "invalid_review",
        "no_supported_saved_answer",
        "reviewed_disagreement",
        "supported",
    ]
    supporting_arms: tuple[str, ...] = ()
    missing_review_arms: tuple[str, ...] = ()
    diagnostic: SelectionResult | None = None
    error: str | None = None


def _replay_pair(pair: ArchivedPair, review: BoundReview | None, timeout_ms: int) -> ReplayDecision:
    if not any(arm.answer is not None for arm in pair.arms.values()):
        return ReplayDecision(None, "no_saved_binary")

    available = {key: arm.formula for key, arm in pair.arms.items() if arm.formula is not None}
    contracts = review.contracts if review else {}
    if review is not None and (
        review.pair_sha256 != fingerprint(pair) or not contracts.keys() <= available.keys()
    ):
        return ReplayDecision(
            None, "invalid_review", error="Review does not bind this archived pair"
        )

    missing = tuple(sorted(arm_id for arm_id in available if not contracts.get(arm_id)))
    if missing:
        return ReplayDecision(None, "missing_review", missing_review_arms=missing)

    try:
        result = select_reviewed_answer(
            pair.public,
            tuple(
                ReviewedCandidate(key, formula, contracts[key])
                for key, formula in available.items()
            ),
            timeout_ms=timeout_ms,
        )
    except ValueError as error:
        return ReplayDecision(None, "invalid_review", error=str(error))

    if result.reason == "reviewed_disagreement":
        return ReplayDecision(None, "reviewed_disagreement", diagnostic=result)
    supporting = tuple(
        key for key in result.supporting_candidates if pair.arms[key].answer == result.answer
    )
    if supporting:
        return ReplayDecision(result.answer, "supported", supporting, diagnostic=result)
    return ReplayDecision(None, "no_supported_saved_answer", diagnostic=result)


def replay_reviewed_pairs(
    pairs: Mapping[str, ArchivedPair],
    reviews: Mapping[str, BoundReview],
    *,
    timeout_ms: int = 500,
) -> dict[str, ReplayDecision]:
    """Return one decision per archived case. Reviewed open rivals can still veto a proof."""
    if timeout_ms <= 0:
        raise ValueError("Solver timeout must be positive")
    if not reviews.keys() <= pairs.keys():
        raise ValueError("Reviews contain case IDs outside the frozen cohort")
    return {
        case_id: _replay_pair(pair, reviews.get(case_id), timeout_ms)
        for case_id, pair in sorted(pairs.items())
    }
