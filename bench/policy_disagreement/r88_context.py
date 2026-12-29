"""Offline checks of a six-field Cedar candidate against independent source readings.

Inputs are supplied by a caller, never inferred from the candidate. Citation checks
verify literal provenance only. This module does not parse English or authorize
requests. Only pass the profiles of an old flag concerning an allegedly invalid
allow. Other flags remain the caller's responsibility.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import product

FIELDS = ("member", "owner", "restricted", "suspended", "edit", "approved")
Profile = tuple[bool, ...]
PROFILES = tuple(product((False, True), repeat=len(FIELDS)))


@dataclass(frozen=True)
class Condition:
    quote: str
    # Conjunction. Represent alternatives by separate grants or clearances.
    terms: tuple[tuple[str, bool], ...]

    def validate(self, source: str) -> None:
        if not isinstance(self.quote, str) or not self.quote.strip():
            raise ValueError("missing literal source quote")
        pos = source.find(self.quote)
        if pos < 0 or source.find(self.quote, pos + 1) >= 0:
            raise ValueError("source quote must occur exactly once")
        seen = set()
        for field, value in self.terms:
            if field not in FIELDS or field in seen or type(value) is not bool:
                raise ValueError("unknown field, repeated field or non-Boolean term")
            seen.add(field)

    def matches(self, row: Profile) -> bool:
        return all(row[FIELDS.index(k)] is v for k, v in self.terms)


@dataclass(frozen=True)
class Grant:
    key: str
    when: Condition


@dataclass(frozen=True)
class Barrier:
    key: str
    when: Condition
    # None is global. A tuple restricts only the named grant routes.
    scope: tuple[str, ...] | None = None
    clearances: tuple[Condition, ...] = ()


@dataclass(frozen=True)
class Reading:
    name: str
    grants: tuple[Grant, ...]
    barriers: tuple[Barrier, ...]
    # These are evidence assumptions, never defaults inferred from silence.
    grants_complete: bool = False
    barriers_complete: bool = False

    def validate(self, source: str) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("reading needs a name")
        if type(self.grants_complete) is not bool or type(self.barriers_complete) is not bool:
            raise ValueError("completeness markers must be Boolean")
        if not self.grants and not self.barriers:
            raise ValueError("empty evidence")
        keys = set()
        for item in (*self.grants, *self.barriers):
            if not isinstance(item.key, str) or not item.key.strip() or item.key in keys:
                raise ValueError("blank or duplicate rule key")
            keys.add(item.key)
            item.when.validate(source)
        routes = {grant.key for grant in self.grants}
        for barrier in self.barriers:
            scope = barrier.scope
            if scope is not None and (
                not isinstance(scope, tuple)
                or not scope
                or len(set(scope)) != len(scope)
                or any(k not in routes for k in scope)
            ):
                raise ValueError("invalid local scope")
            for exception in barrier.clearances:
                exception.validate(source)


@dataclass(frozen=True)
class Witness:
    reading: str
    profile: Profile
    candidate: bool
    required: bool | None
    eligible: tuple[str, ...]
    surviving: tuple[str, ...]
    active_barriers: tuple[str, ...]
    cleared_barriers: tuple[str, ...]


@dataclass(frozen=True)
class Audit:
    # conflict = every reading contradicts the candidate somewhere.
    # review = unresolved scope or insufficient support for a flagged allow.
    # explained = all input flags have support in every supplied reading.
    # consistent = no flags supplied and no contradiction. Never implies fidelity.
    status: str
    compatible_readings: tuple[str, ...]
    contradictions: tuple[Witness, ...]
    flagged_profiles: tuple[Witness, ...]
    undecided_counts: tuple[tuple[str, int], ...]


def _evaluate(reading: Reading, row: Profile, candidate: bool) -> Witness:
    eligible = tuple(g.key for g in reading.grants if g.when.matches(row))
    active, cleared = [], []
    for b in reading.barriers:
        if b.when.matches(row):
            if any(c.matches(row) for c in b.clearances):
                cleared.append(b.key)
            else:
                active.append(b)
    global_block = any(b.scope is None for b in active)
    surviving = tuple(
        key
        for key in eligible
        if not global_block and not any(key in (b.scope or ()) for b in active)
    )
    required = None
    if global_block or (reading.grants_complete and not surviving):
        required = False
    elif reading.barriers_complete and surviving:
        required = True
    return Witness(
        reading.name,
        row,
        candidate,
        required,
        eligible,
        surviving,
        tuple(b.key for b in active),
        tuple(cleared),
    )


def _valid_profile(row: Profile) -> bool:
    return isinstance(row, tuple) and len(row) == len(FIELDS) and all(type(v) is bool for v in row)


def audit(
    source: str,
    readings: tuple[Reading, ...],
    candidate: Mapping[Profile, bool],
    flagged_allows: tuple[Profile, ...] = (),
) -> Audit:
    """Check all 64 inputs. Keep a single reading fixed across every input.

    A caller must enumerate *all* suspect allows for the flag being examined.
    Missing source coverage can leave an explicit allow or denial unresolved.
    The candidate must be evaluated independently using the field names in FIELDS.
    """
    if not isinstance(source, str) or not source.strip():
        raise ValueError("missing source")
    if not readings or len({r.name for r in readings}) != len(readings):
        raise ValueError("supply distinct source readings")
    for reading in readings:
        reading.validate(source)
    if (
        len(candidate) != len(PROFILES)
        or any(not _valid_profile(k) or type(v) is not bool for k, v in candidate.items())
        or set(candidate) != set(PROFILES)
    ):
        raise ValueError("expected all 64 typed profiles")
    if any(not _valid_profile(p) or candidate[p] is not True for p in flagged_allows):
        raise ValueError("each flag must be a complete allowed profile")
    flagged = set(flagged_allows)
    errors, checks, compatible, unknown = [], [], [], []
    for reading in readings:
        start = len(errors)
        undecided = 0
        for row in PROFILES:
            w = _evaluate(reading, row, candidate[row])
            if w.required is None:
                undecided += 1
            elif w.candidate is not w.required:
                errors.append(w)
            if row in flagged:
                checks.append(w)
        if len(errors) == start:
            compatible.append(reading.name)
        unknown.append((reading.name, undecided))
    if not compatible:
        status = "conflict"
    elif errors or any(w.required is not True for w in checks):
        status = "review"
    else:
        status = "explained" if flagged else "consistent"
    return Audit(status, tuple(compatible), tuple(errors), tuple(checks), tuple(unknown))
