"""Check a conjunctive claim against reviewed, target-specific case alternatives."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ClaimContract:
    """Reviewer-supplied target, operative guard, and admissible case alternatives."""

    target: str
    supporting_claim: str
    accepts_qualified: bool
    required: frozenset[str]
    alternatives: Mapping[str, frozenset[str]]


@dataclass(frozen=True)
class ClaimCertificate:
    target: str
    supporting_claim: str
    guard: frozenset[str]


@dataclass(frozen=True)
class ClaimCheck:
    disposition: Literal["yes", "qualified_yes", "hold", "reject"]
    reason: str
    supporting_guard: tuple[str, ...]
    discharged_omissions: tuple[str, ...] = ()
    counterexample: str | None = None


def check_claim(contract: ClaimContract, certificate: ClaimCertificate) -> ClaimCheck:
    """Check that the submitted guard entails the reviewed one in every allowed world."""
    if not contract.alternatives:
        raise ValueError("the reviewed facts need at least one admissible alternative")
    if (
        certificate.target != contract.target
        or certificate.supporting_claim != contract.supporting_claim
    ):
        return ClaimCheck("reject", "claim_substitution", ())

    established = {
        name for name, facts in contract.alternatives.items() if contract.required <= facts
    }
    supporting_guard = (
        tuple(
            sorted(
                condition
                for condition in contract.required
                if any(condition not in world for world in contract.alternatives.values())
            )
        )
        if established
        else ()
    )
    if certificate.guard - contract.required:
        return ClaimCheck("reject", "extra_unreviewed_condition", supporting_guard)
    asserted = {name for name, facts in contract.alternatives.items() if certificate.guard <= facts}
    if not asserted:
        return ClaimCheck("hold", "no_applicable_route_established", supporting_guard)
    if counterexamples := asserted - established:
        return ClaimCheck(
            "reject", "unsupported_promotion", supporting_guard, counterexample=min(counterexamples)
        )

    discharged = tuple(sorted(contract.required - certificate.guard))
    if asserted == contract.alternatives.keys():
        return ClaimCheck("yes", "condition_discharged", supporting_guard, discharged)
    if contract.accepts_qualified:
        return ClaimCheck("qualified_yes", "condition_retained", supporting_guard, discharged)
    return ClaimCheck("hold", "personal_applicability_unresolved", supporting_guard, discharged)
