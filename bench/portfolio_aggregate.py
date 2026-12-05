"""Select and locally repair saved ConditionalQA candidates without evaluator labels."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal

from bench.portfolio_economy import resolve
from bench.portfolio_replay import BINARY, TERMINAL, Answer, reduce_portfolio
from bench.roadmap_full_inputs import canonical, digest

HISTORICAL = ("A", "nov17", "B", "C")
ORDER = (*HISTORICAL, "compact_first", "R", "N")
CHECKED_ORDER = (*ORDER, "reviewed_rule")


@dataclass(frozen=True)
class Candidate:
    status: str
    answer: Answer | None
    result: dict[str, Any] | None = None
    capture: str | None = None


MISSING = Candidate("missing", None)


def complete(capture: Candidate) -> bool:
    rationale = (capture.result or {}).get("rationale")
    return capture.status == "completed" and isinstance(rationale, str) and bool(rationale.strip())


def candidate(row: Any) -> Candidate:
    """Isolate one absent, malformed, failed or complete capture."""
    if row is None:
        return MISSING
    if not isinstance(row, dict):
        return Candidate("malformed", "failure")
    status, result, job = row.get("status"), row.get("result"), row.get("job")
    if status == "completed":
        if isinstance(result, dict) and isinstance(result.get("answer"), str):
            if result["answer"] in TERMINAL - {"failure"}:
                return Candidate(status, result["answer"], result, job)
        return Candidate("malformed", "failure", capture=job)
    if isinstance(status, str) and status and result is None:
        return Candidate(status, "failure", capture=job)
    return Candidate("malformed", "failure", capture=job)


def compact_first(primary: Candidate, anchor: Candidate) -> tuple[Candidate, str]:
    if primary.answer == "failure" and resolve("failure", anchor.answer) in BINARY:
        return anchor, "N"
    return primary, "R2"


@dataclass(frozen=True)
class Finding:
    """A checked consequence bound to one exact archived candidate result."""

    lane: str
    result_sha256: str
    target: str
    status: Literal["confirm", "block", "qualified", "unresolved", "criteria"]
    reason: str
    source: str
    detail: dict[str, Any]


def result_pin(result: dict[str, Any]) -> str:
    return digest(canonical(result))


def choose(
    cases: Mapping[str, Candidate], order: tuple[str, ...], blocked: frozenset[str] = frozenset(),
    *, failure_only: bool = False,
) -> tuple[str, str | None]:
    if failure_only:
        for lane in order:
            capture = cases.get(lane, MISSING)
            if lane not in blocked and complete(capture) and capture.answer in BINARY | {"abstain"}:
                return capture.answer, lane
        return "failure", None

    available = {
        lane: answer for lane in order if (answer := cases.get(lane, MISSING).answer) is not None
    }
    remaining = tuple(lane for lane in available if lane not in blocked)
    if not available:
        return "missing", None
    if remaining:
        votes = {lane: available[lane] for lane in remaining}
        decision = reduce_portfolio(votes, remaining)
        if decision.selected_lane is not None:
            return decision.answer, decision.selected_lane
    if blocked or "abstain" in available.values():
        return "abstain", next((lane for lane in remaining if available[lane] == "abstain"), None)
    return "failure", None


def aggregate(
    cases: Mapping[str, Candidate],
    findings: tuple[Finding, ...] = (),
    *,
    compact_origin: str = "R2",
    require_response: bool = True,
) -> dict[str, Any]:
    """Use fixed priority, except where a bound check defeats a candidate's commitment.

    A scope-dependent conclusion is retained as a sidecar, which can accompany an
    independently selected answer. Missing checker coverage carries no veto.
    """
    # A failed R2 followed by its qualifying N recovery is one base lane.
    # Carry any observation about the same capture to the alias used in selection.
    bound = []
    for finding in findings:
        current = cases.get(finding.lane, MISSING)
        if current.result is not None and result_pin(current.result) == finding.result_sha256:
            bound.append(finding)
    blocked_pins = {item.result_sha256 for item in bound if item.status == "block"}
    blocked = frozenset(
        lane
        for lane in ORDER
        if (result := cases.get(lane, MISSING).result) is not None
        and result_pin(result) in blocked_pins
    )
    incomplete = (
        frozenset(
            lane
            for lane in CHECKED_ORDER
            if (capture := cases.get(lane, MISSING)).answer in BINARY and not complete(capture)
        )
        if require_response
        else frozenset()
    )
    answer, chosen = choose(cases, CHECKED_ORDER, blocked | incomplete)
    sidecars = [asdict(item) for item in bound if item.status in {"qualified", "criteria"}]
    if answer == "abstain" and sidecars:
        reason = "checked_conditional_or_criteria"
    elif blocked:
        reason = "candidate_blocked_by_bound_check"
    elif answer in BINARY:
        reason = "first_eligible_archived_candidate"
    elif incomplete:
        reason = "incomplete_response_withheld"
    elif chosen:
        reason = "preserved_archived_abstention"
    else:
        reason = "no_eligible_commitment"
    variants = {value.answer for value in cases.values() if value.answer in BINARY}
    remaining = {
        value.answer
        for lane, value in cases.items()
        if lane not in blocked | incomplete and value.answer in BINARY
    }
    return {
        "answer": answer,
        "selected_lane": chosen,
        "selected_capture_lane": compact_origin if chosen == "compact_first" else chosen,
        "reason": reason,
        "blocked_lanes": sorted(blocked),
        "incomplete_lanes": sorted(incomplete),
        "archived_polarity_conflict": len(variants) > 1,
        "unresolved_polarity_conflict": len(remaining) > 1,
        "findings": [asdict(item) for item in bound],
        "qualified_or_criteria": sidecars,
    }
