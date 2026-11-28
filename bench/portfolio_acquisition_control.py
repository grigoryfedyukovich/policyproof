"""First-response collection and pre-dispatch controls for acquisition qualification."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from bench.portfolio_sol_qualification import _chunks
from bench.roadmap_full_inputs import canonical, digest

Row = dict[str, Any]
Rating = Literal["open", "gain", "closed"]


class _ObjectPairs(list[tuple[str, Any]]):
    """Distinguish object pairs from JSON arrays until duplicate checks are complete."""


def _unique(value: Any) -> Any:
    if isinstance(value, _ObjectPairs):
        result: Row = {}
        for key, item in value:
            if key in result:
                raise ValueError("duplicate field in row")
            result[key] = _unique(item)
        return result
    if isinstance(value, list):
        return [_unique(item) for item in value]
    return value


def _nonfinite(value: str) -> None:
    raise ValueError(f"{value} is not JSON")


@dataclass(frozen=True)
class Batch:
    raw_sha256: str
    envelope: str
    statuses: dict[str, str]
    rows: dict[str, Row]
    unexpected_ids: tuple[str, ...] = ()


def collect_rows(
    raw: bytes,
    registered: Mapping[str, Callable[[Row], Row | None]],
) -> Batch:
    """Recover exact, unique, independently valid rows from one first reply."""
    pin = digest(raw)
    try:
        envelope = json.loads(
            raw.decode(), object_pairs_hook=_ObjectPairs, parse_constant=_nonfinite
        )
    except (ValueError, RecursionError):
        return Batch(pin, "undecodable", dict.fromkeys(registered, "envelope_rejected"), {})
    if (
        not isinstance(envelope, _ObjectPairs)
        or len(envelope) != 1
        or envelope[0][0] != "results"
        or not isinstance(envelope[0][1], _ObjectPairs)
    ):
        return Batch(
            pin, "ambiguous_or_invalid", dict.fromkeys(registered, "envelope_rejected"), {}
        )
    results = envelope[0][1]
    counts = Counter(case for case, _ in results)
    statuses = {case: "duplicate_id" if counts[case] > 1 else "missing" for case in registered}
    rows = {}
    for case, item in results:
        if case not in registered or counts[case] != 1:
            continue
        statuses[case] = "invalid_row"
        if not isinstance(item, _ObjectPairs):
            continue
        try:
            row = _unique(item)
            canonical(row)
            accepted = registered[case](row)
        except (ValueError, RecursionError):
            continue
        if accepted is not None:
            statuses[case] = "accepted"
            rows[case] = accepted
    return Batch(pin, "accepted", statuses, rows, tuple(sorted(counts.keys() - registered.keys())))


def routing_cases(rows: Mapping[str, Row], cases: tuple[str, ...]) -> tuple[str, ...]:
    """Use only validated compact abstentions to construct a routing request."""
    if len(set(cases)) != len(cases):
        raise ValueError("duplicate enrolled case")
    return tuple(case for case in cases if rows.get(case, {}).get("answer") == "abstain")


@dataclass(frozen=True)
class Opportunity:
    family: str
    adequate: Rating
    binary: Rating

    def __post_init__(self) -> None:
        if not self.family or any(
            state not in {"open", "gain", "closed"} for state in (self.adequate, self.binary)
        ):
            raise ValueError("invalid gain opportunity")


@dataclass(frozen=True)
class AdvancementGate:
    adequate: int
    families: int
    binary: int

    def __post_init__(self) -> None:
        if any(type(n) is not int or n < 0 for n in (self.adequate, self.families, self.binary)):
            raise ValueError("invalid advancement threshold")


@dataclass(frozen=True)
class Bound:
    adequate: int
    families: int
    binary: int
    unreachable: tuple[str, ...]


def gain_bound(cases: Mapping[str, Opportunity], gate: AdvancementGate) -> Bound:
    """Count established gains plus every still-open case, at most once per axis."""
    a = sum(row.adequate != "closed" for row in cases.values())
    b = sum(row.binary != "closed" for row in cases.values())
    families = len({row.family for row in cases.values() if row.adequate != "closed"})
    blocked = tuple(
        key
        for key, n, requirement in (
            ("adequate_gains", a, gate.adequate),
            ("gain_families", families, gate.families),
            ("binary_gains", b, gate.binary),
        )
        if n < requirement
    )
    return Bound(a, families, b, blocked)


@dataclass(frozen=True)
class StageBudget:
    sessions: int
    observed_token_stop: int
    packet_bytes: int
    tool_reads: int

    def __post_init__(self) -> None:
        if any(
            type(n) is not int or n <= 0
            for n in (self.sessions, self.observed_token_stop, self.packet_bytes, self.tool_reads)
        ):
            raise ValueError("stage limits must be positive integers")


@dataclass(frozen=True)
class Usage:
    sessions: int = 0
    observed_tokens: int = 0
    unverified: bool = False

    def __post_init__(self) -> None:
        if any(type(n) is not int or n < 0 for n in (self.sessions, self.observed_tokens)):
            raise ValueError("usage must count nonnegative integers")


def dispatch_blockers(
    wire: bytes,
    *,
    bound: Bound,
    budget: StageBudget,
    stage: Usage,
    aggregate_token_stop: int,
    aggregate: Usage,
    session_cap: int,
) -> tuple[str, ...]:
    """Check local request limits and observed stops before any live reservation."""
    if any(type(n) is not int or n <= 0 for n in (aggregate_token_stop, session_cap)):
        raise ValueError("aggregate caps must be positive integers")
    reasons = [f"unreachable:{item}" for item in bound.unreachable]
    if not wire:
        reasons.append("no_eligible_rows")
    if len(wire) > budget.packet_bytes:
        reasons.append("packet_byte_cap")
    if sum(1 for _ in _chunks(wire)) > budget.tool_reads:
        reasons.append("tool_read_cap")
    if stage.unverified or aggregate.unverified:
        reasons.append("unverified_usage")
    if stage.sessions >= budget.sessions or aggregate.sessions >= session_cap:
        reasons.append("session_cap")
    if stage.observed_tokens >= budget.observed_token_stop:
        reasons.append("stage_observed_token_stop")
    if aggregate.observed_tokens >= aggregate_token_stop:
        reasons.append("aggregate_observed_token_stop")
    return tuple(reasons)


@dataclass(frozen=True)
class RoutingPlan:
    cases: tuple[str, ...]
    wire: bytes | None
    blockers: tuple[str, ...]


def plan_routing(
    compact: Mapping[str, Row],
    members: tuple[str, ...],
    make_packet: Callable[[tuple[str, ...]], bytes],
    *,
    bound: Bound,
    budget: StageBudget,
    stage: Usage,
    aggregate_token_stop: int,
    aggregate: Usage,
    session_cap: int,
) -> RoutingPlan:
    """Filter case eligibility before packet construction and return only admissible wire."""
    cases = routing_cases(compact, members)
    wire = make_packet(cases) if cases and not bound.unreachable else b""
    blockers = dispatch_blockers(
        wire,
        bound=bound,
        budget=budget,
        stage=stage,
        aggregate_token_stop=aggregate_token_stop,
        aggregate=aggregate,
        session_cap=session_cap,
    )
    if cases and bound.unreachable:
        blockers = tuple(item for item in blockers if item != "no_eligible_rows")
    return RoutingPlan(cases, wire if not blockers else None, blockers)
