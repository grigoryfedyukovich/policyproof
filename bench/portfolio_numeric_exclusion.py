"""Check explicit numeric requirements after their scope has been reviewed."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from operator import ge, gt, le, lt
from typing import Literal

from bench.portfolio_contract_formation import ExclusionProposal, Target, binding_errors

_NUMBER = r"[+-]?[0-9]{1,18}(?:\.[0-9]{1,18})?"
_COMPARISONS = {"lt": lt, "le": le, "gt": gt, "ge": ge}


@dataclass(frozen=True)
class ReviewedThreshold:
    """An independently mandatory condition and the context of its case value."""

    rule: str
    comparison: Literal["lt", "le", "gt", "ge"]
    unit: str
    before_value: str
    after_value: str


@dataclass(frozen=True)
class ReviewedNumericExclusion:
    """Source review of what the question asks and which limits govern it."""

    question: str
    scenario: str
    target: Target
    policy_sha256: str
    fact_field: Literal["question", "scenario"]
    requirements: tuple[ReviewedThreshold, ...]


@dataclass(frozen=True)
class ThresholdCheck:
    rule: str
    observed: Decimal
    threshold: Decimal
    meets_requirement: bool


@dataclass(frozen=True)
class NumericExclusionCheck:
    errors: tuple[str, ...]
    comparisons: tuple[ThresholdCheck, ...] = ()


def _outside_values(text: str, spans: set[tuple[int, int]]) -> tuple[str, ...]:
    pieces = []
    cursor = 0
    for start, end in sorted(spans):
        if start < cursor:
            raise ValueError("reviewed measurement values overlap")
        pieces.append(text[cursor:start])
        cursor = end
    pieces.append(text[cursor:])
    return tuple(pieces)


def threshold_pattern(requirement: ReviewedThreshold) -> tuple[Decimal, str]:
    """Read one explicit bound from a reviewed clause and build its value pattern."""
    if not requirement.before_value or not requirement.after_value:
        raise ValueError("the reviewed value needs context on both sides")
    value = rf"({_NUMBER})"
    if requirement.unit:
        value += rf"[ \t]*{re.escape(requirement.unit)}"
    bounds = re.findall(rf"(?<![\w.,+\-]){value}(?![\w+\-]|[.,][0-9])", requirement.rule)
    if len(bounds) != 1:
        raise ValueError("the reviewed clause must contain exactly one threshold literal")
    observation = re.escape(requirement.before_value) + value + re.escape(requirement.after_value)
    return Decimal(bounds[0]), observation


def compare_threshold(rule: ReviewedThreshold, text: str, quote: str) -> ThresholdCheck | None:
    """Recompute a locally bound comparison after its semantic review."""
    threshold, observation = threshold_pattern(rule)
    readings = list(re.finditer(observation, text))
    if len(readings) != 1 or readings[0].group(0) not in quote:
        return None
    value = Decimal(readings[0].group(1))
    return ThresholdCheck(
        rule.rule, value, threshold, _COMPARISONS[rule.comparison](value, threshold)
    )


def check_numeric_exclusion(
    proposal: ExclusionProposal,
    packet: Mapping[str, str],
    review: ReviewedNumericExclusion,
) -> NumericExclusionCheck:
    """Recompute a bound exclusion from independently reviewed comparisons.

    A source reviewer establishes the metric, units, operator, fact context,
    and that each listed requirement is independently mandatory for the target.
    Comparisons with absent or ambiguous literals supply no proof.
    """
    if not review.requirements:
        raise ValueError("a numeric exclusion review needs at least one requirement")
    stored_binding_errors = binding_errors(proposal, packet, require_exclusion_fact=True)
    if stored_binding_errors:
        return NumericExclusionCheck(stored_binding_errors)
    if proposal.target != review.target:
        return NumericExclusionCheck(("reviewed_target_mismatch",))
    policy = packet["policy"]
    if sha256(policy.encode()).hexdigest() != review.policy_sha256:
        return NumericExclusionCheck(("reviewed_policy_mismatch",))
    blocker = proposal.blocker
    if blocker.fact.field != review.fact_field:
        return NumericExclusionCheck(("reviewed_fact_field_mismatch",))
    reviewed_case = {"question": review.question, "scenario": review.scenario}
    if any(
        packet[field] != original
        for field, original in reviewed_case.items()
        if field != review.fact_field
    ):
        return NumericExclusionCheck(("reviewed_case_mismatch",))

    original = reviewed_case[review.fact_field]
    current = packet[review.fact_field]
    original_values: set[tuple[int, int]] = set()
    current_values: set[tuple[int, int]] = set()
    comparisons = []
    for requirement in review.requirements:
        if policy.count(requirement.rule) != 1:
            raise ValueError("the reviewed threshold must identify a unique policy clause")
        threshold, observation = threshold_pattern(requirement)
        reviewed_readings = list(re.finditer(observation, original))
        if len(reviewed_readings) != 1:
            raise ValueError("the review must identify a unique original measurement")
        readings = list(re.finditer(observation, current))
        if len(readings) != 1:
            return NumericExclusionCheck(("reviewed_case_mismatch",))
        original_values.add(reviewed_readings[0].span(1))
        current_values.add(readings[0].span(1))
        if (
            requirement.rule not in blocker.policy_quote
            or readings[0].group(0) not in blocker.fact.quote
        ):
            continue
        observed = Decimal(readings[0].group(1))
        comparisons.append(
            ThresholdCheck(
                requirement.rule,
                observed,
                threshold,
                _COMPARISONS[requirement.comparison](observed, threshold),
            )
        )

    if _outside_values(original, original_values) != _outside_values(current, current_values):
        return NumericExclusionCheck(("reviewed_case_mismatch",))
    checked = tuple(comparisons)
    if not checked:
        return NumericExclusionCheck(("missing_bound_numeric_comparison",))
    if all(check.meets_requirement for check in checked):
        return NumericExclusionCheck(("numeric_requirements_met",), checked)
    return NumericExclusionCheck((), checked)
