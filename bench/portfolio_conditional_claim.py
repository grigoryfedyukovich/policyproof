"""Check a conjunctive claim against reviewed, target-specific case alternatives."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Any, Literal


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


@dataclass(frozen=True, kw_only=True)
class PolicyConditionCheck(ClaimCheck):
    """A check that used reviewed policy spans in addition to retained citations."""

    recovered_condition_spans: Mapping[str, tuple[int, int]]


@dataclass(frozen=True, kw_only=True)
class AlternativeRouteCheck(PolicyConditionCheck):
    """A check supported by an approved alternative route citation."""

    matched_route_span: tuple[int, int]


@dataclass(frozen=True)
class ReviewedClaim:
    """A reviewed claim tied to exact case text and offsets in one pinned policy."""

    contract: ClaimContract
    question: str
    scenario: str
    source: str
    policy_sha256: str
    route_span: tuple[int, int]
    condition_spans: Mapping[str, tuple[int, int]]
    approved_policy_conditions: frozenset[str] = frozenset()
    alternative_route_spans: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class ReviewedAnswer:
    """Reviewed prose for a bound claim, written as sentence clauses."""

    claim: ReviewedClaim
    route_clause: str
    condition_clauses: Mapping[str, str]


@dataclass(frozen=True)
class RenderedClaim:
    check: ClaimCheck
    answer_text: str | None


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


def check_source_bound_claim(
    reviewed: ReviewedClaim,
    certificate: ClaimCertificate,
    *,
    packet: Mapping[str, str],
    policy: str,
    collected: Mapping[str, Any],
) -> ClaimCheck:
    """Check the case, cited route, and operative conditions before exposing a route.

    The caller supplies a collected result from the given packet. Reviewed spans
    refer to character offsets in that packet's original, unaugmented policy.
    Only conditions explicitly approved by the reviewer can use those spans in
    place of a candidate citation. Alternative route spans must identify the
    same reviewed claim and must still be cited in the collected result.
    """
    return _check_bound_claim(reviewed, certificate, packet, policy, collected)


def _check_bound_claim(
    reviewed: ReviewedClaim,
    certificate: ClaimCertificate,
    packet: Mapping[str, str],
    policy: str,
    collected: Mapping[str, Any] | None,
) -> ClaimCheck:
    if (packet.get("question"), packet.get("scenario")) != (reviewed.question, reviewed.scenario):
        return ClaimCheck("reject", "reviewed_case_mismatch", ())
    if sha256(policy.encode("utf-8")).hexdigest() != reviewed.policy_sha256:
        return ClaimCheck("reject", "reviewed_policy_mismatch", ())

    result = check_claim(reviewed.contract, certificate)
    if result.disposition == "reject" or result.reason == "no_applicable_route_established":
        return result
    if (
        reviewed.condition_spans.keys() - reviewed.contract.required
        or set(result.supporting_guard) - reviewed.condition_spans.keys()
        or reviewed.approved_policy_conditions - reviewed.condition_spans.keys()
    ):
        raise ValueError("invalid reviewed condition spans")
    route_spans = (reviewed.route_span, *reviewed.alternative_route_spans)
    for start, end in (*route_spans, *reviewed.condition_spans.values()):
        if not (
            type(start) is int
            and type(end) is int
            and 0 <= start < end <= len(policy)
            and policy[start:end].strip()
        ):
            raise ValueError("invalid reviewed policy span")

    if collected is None:
        # Reviewed offsets identify the route even when its text appears twice.
        return PolicyConditionCheck(
            **asdict(result),
            recovered_condition_spans={
                name: reviewed.condition_spans[name] for name in result.supporting_guard
            },
        )

    scope = collected.get("scope_evidence", {})
    grounds = [*collected.get("decisive_grounds", []), *scope.get("other_grounds", [])]
    citations = [citation for ground in grounds for citation in ground["evidence"]]
    primary = collected.get("evidence")
    if primary is not None:
        citations.append(primary)
    route = collected.get("route_evidence")
    if collected.get("answer") == "abstain" and isinstance(route, Mapping):
        citations.append(route)
    retained = []
    for citation in citations:
        if citation.get("source") != reviewed.source:
            continue
        quote = citation.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            continue
        start = policy.find(quote)
        if start >= 0 and policy.find(quote, start + 1) == -1:
            retained.append((start, start + len(quote)))

    def supported(span: tuple[int, int]) -> bool:
        start, end = span
        return any(left <= start and end <= right for left, right in retained)

    matched_route = next((span for span in route_spans if supported(span)), None)
    if matched_route is None:
        return ClaimCheck("hold", "missing_retained_route_evidence", ())
    recovered = {
        name: reviewed.condition_spans[name]
        for name in result.supporting_guard
        if not supported(reviewed.condition_spans[name])
    }
    if recovered.keys() - reviewed.approved_policy_conditions:
        return ClaimCheck("hold", "missing_retained_condition_evidence", ())
    if matched_route != reviewed.route_span:
        return AlternativeRouteCheck(
            **asdict(result), recovered_condition_spans=recovered, matched_route_span=matched_route
        )
    if recovered:
        return PolicyConditionCheck(**asdict(result), recovered_condition_spans=recovered)
    return result


def render_source_bound_claim(
    reviewed: ReviewedAnswer,
    certificate: ClaimCertificate,
    *,
    packet: Mapping[str, str],
    policy: str,
    collected: Mapping[str, Any],
) -> RenderedClaim:
    """Render a checked route using the wording for every surviving condition."""
    check = check_source_bound_claim(
        reviewed.claim, certificate, packet=packet, policy=policy, collected=collected
    )
    return _render_claim(reviewed, check)


def render_reviewed_claim(
    reviewed: ReviewedAnswer,
    certificate: ClaimCertificate,
    *,
    packet: Mapping[str, str],
    policy: str,
) -> RenderedClaim:
    """Render the reviewed policy-span control independently of saved model citations."""
    return _render_claim(
        reviewed, _check_bound_claim(reviewed.claim, certificate, packet, policy, None)
    )


def _render_claim(reviewed: ReviewedAnswer, check: ClaimCheck) -> RenderedClaim:
    if check.disposition == "reject":
        return RenderedClaim(check, None)
    if check.disposition == "hold" and check.reason != "personal_applicability_unresolved":
        return RenderedClaim(check, "The available evidence leaves the answer unresolved.")

    route = reviewed.route_clause.strip().removesuffix(".").rstrip()
    conditions = [
        reviewed.condition_clauses.get(condition, "").strip().removesuffix(".").rstrip()
        for condition in check.supporting_guard
    ]
    if not route or any(not clause for clause in conditions):
        raise ValueError("reviewed wording is missing for the route or a retained condition")

    if conditions:
        answer = f"If {' and '.join(conditions)}, {route}."
    else:
        answer = f"{route[0].upper()}{route[1:]}."
    if check.disposition == "hold":
        answer = f"The scenario leaves this person's ability to use the route unresolved. {answer}"
    return RenderedClaim(check, answer)
