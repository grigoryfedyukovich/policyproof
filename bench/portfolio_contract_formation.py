"""Source-only contract formation for the conditional-claim diagnostic."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=2400)]

PROCEDURE = """Form a source-bound semantic contract from each archived question, scenario,
and full policy. Use these as data. Do not use outside knowledge or infer
unmentioned personal facts. The study measures the fidelity of the contract.

1. Restate the exact proposition at issue in terms of its subject, action,
   scope, modality and quantifier. Spell out what a yes would mean. Read "can"
   in context. Distinguish an available procedure, possible qualification,
   actual eligibility, timeliness, and an awarded benefit. Do not turn a
   general or existential question into a claim about an individual's actual
   eligibility. Do not turn asking for help into being allowed to submit an
   application, an available appeal into a timely appeal, or eligibility into
   approval. Keep named programs, actors, times, and jurisdictions in scope.
2. Separate sufficient routes from necessary conditions, alternatives,
   and exceptions. For each relevant affirmative route, state the supported
   claim, the effect on the original question, and each material condition.
   A condition is material if changing it can change whether this route
   establishes its claim. Retain the decisive restrictions. Skip irrelevant
   restrictions and avoid merging distinct routes into a conjunction. A route
   that helps answer a stronger question may still be only supporting.
3. Mark each condition met, failed, or unknown. For a definite condition
   include the exact question or scenario wording establishing it, plus the
   policy rule. Explain the inference if calculation or comparison is needed.
   An omitted fact stays unknown. An express policy default can apply when
   its own trigger is established. Keep threshold boundaries and exceptions.
4. Choose the disposition for the original question. A qualified answer can
   resolve a question about an available route or possible qualification when
   the stated conditions preserve its meaning. Keep actual applicability,
   timeliness, and outcome unresolved if a material fact is missing. Distinguish
   missing policy rules, unknown facts, ambiguous targets and explicit
   exclusion. Failure of one route alone cannot rule out all relevant routes.
5. Use exact contiguous, case-sensitive quotes, each occurring once in the
   named field. Include enough surrounding text to disambiguate duplicates.
   Cite the source for every route and condition. For a missing rule identify
   what is absent, with the nearest relevant text if present.
"""

_WIRE = """
Return one plain JSON object {"results": {case_id: contract, ...}} and no
other text. Return every supplied case exactly once. All listed keys required.

contract:
  target: {subject, action, scope, modality, quantifier, yes_means}
    modality: availability | possible_qualification | actual_eligibility |
              timeliness | outcome | other
    Other fields are short strings.
  disposition: established | qualified | unresolved | excluded
  reason: settled | conditional_route | missing_rule | unknown_fact |
          ambiguous_target | exclusion
  explanation: short, specific explanation
  routes: list of {claim, effect, policy_quote, conditions}
    effect: resolves | supports
    conditions: list of {requirement, materiality, status, policy_quote, fact}
      status: met | failed | unknown
      fact: null for unknown, otherwise {field, quote}, field question | scenario
  limits: list of {issue, policy_quote} for missing rules, exclusions,
          exceptions or scope limitations not already captured by a route.
          policy_quote may be null for absent rules or target ambiguities.

Claims, issues and quotes are strings. Use an empty list when no entry applies.
"""

_CRITERIA_WIRE = """
If the question asks which criteria apply and the source lists them, return this
alternative contract instead of the route contract:
  target: {subject, action, scope, modality, quantifier, yes_means}
  disposition: established
  reason: criteria_stated
  explanation: short, specific explanation
  criteria: nonempty list of {criterion, policy_quote}, including operative exceptions
  scope_facts: list of conditions (shape above) that select the rule set for the
               question, each with status met and its exact case fact
  limits: list as above
Describe what the list answers in yes_means. Use modality other for a request to
list criteria. Keep facts about which rule set applies separate from facts about
meeting the criteria. Use the route contract when asked whether a person or
object meets the criteria. Use the unresolved route contract if the source
cannot establish the applicable list.
"""

_EXCLUSION_WIRE = """
For disposition excluded, use this contract instead of the route contract:
  target: {subject, action, scope, modality, quantifier, yes_means}
  disposition: excluded
  reason: exclusion
  explanation: short, specific explanation
  blocker: {requirement, policy_quote, fact, materiality}
    requirement: the operative policy requirement that fails for this case
    policy_quote: exact text establishing that requirement
    fact: {field, quote}, an exact question or scenario quote establishing the failure
    materiality: explain why this fact defeats the requirement and why an
                 applicable exception or other route cannot preserve the target
  limits: list as above
An omission or assumed fact cannot establish a blocker. If the failed
requirement only defeats one route, assess the remaining routes before choosing
a disposition. Use the unresolved route contract when the available facts or
policy do not establish an exclusion or an affirmative answer.
"""


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Target(_Strict):
    subject: Text
    action: Text
    scope: Text
    modality: Literal[
        "availability",
        "possible_qualification",
        "actual_eligibility",
        "timeliness",
        "outcome",
        "other",
    ]
    quantifier: Text
    yes_means: Text


class Fact(_Strict):
    field: Literal["question", "scenario"]
    quote: Text


class Condition(_Strict):
    requirement: Text
    materiality: Text
    status: Literal["met", "failed", "unknown"]
    policy_quote: Text
    fact: Fact | None


class Route(_Strict):
    claim: Text
    effect: Literal["resolves", "supports"]
    policy_quote: Text
    conditions: list[Condition]


class Limit(_Strict):
    issue: Text
    policy_quote: Text | None


class ContractProposal(_Strict):
    target: Target
    disposition: Literal["established", "qualified", "unresolved", "excluded"]
    reason: Literal[
        "settled",
        "conditional_route",
        "missing_rule",
        "unknown_fact",
        "ambiguous_target",
        "exclusion",
    ]
    explanation: Text
    routes: list[Route]
    limits: list[Limit]


class Criterion(_Strict):
    criterion: Text
    policy_quote: Text


class CriteriaProposal(_Strict):
    """The policy states the criteria for the scope established in the case."""

    target: Target
    disposition: Literal["established"]
    reason: Literal["criteria_stated"]
    explanation: Text
    criteria: Annotated[list[Criterion], Field(min_length=1)]
    scope_facts: list[Condition]
    limits: list[Limit]


class ExclusionBlocker(_Strict):
    requirement: Text
    policy_quote: Text
    fact: Fact
    materiality: Text


class ExclusionProposal(_Strict):
    """An exclusion backed by an operative policy rule and an explicit case fact."""

    target: Target
    disposition: Literal["excluded"]
    reason: Literal["exclusion"]
    explanation: Text
    blocker: ExclusionBlocker
    limits: list[Limit]


def proposal_request(
    packets: Mapping[str, Mapping[str, str]],
    *,
    allow_criteria: bool = False,
    require_exclusion_fact: bool = False,
) -> bytes:
    inputs = {
        case: {key: packet[key] for key in ("question", "scenario", "policy")}
        for case, packet in packets.items()
    }
    payload = json.dumps(inputs, ensure_ascii=False, sort_keys=True, allow_nan=False)
    criteria_wire = _CRITERIA_WIRE if allow_criteria else ""
    exclusion_wire = _EXCLUSION_WIRE if require_exclusion_fact else ""
    return f"{PROCEDURE}{_WIRE}{criteria_wire}{exclusion_wire}\nINPUT:\n{payload}\n".encode()


def _exact(text: str, quote: str) -> bool:
    start = text.find(quote)
    return bool(quote.strip() and start >= 0 and text.find(quote, start + 1) == -1)


def binding_errors(
    proposal: ContractProposal | CriteriaProposal | ExclusionProposal,
    packet: Mapping[str, str],
    *,
    require_exclusion_fact: bool = False,
) -> tuple[str, ...]:
    """Check exact citations and structure. Use the request's legacy or strict mode."""
    if isinstance(proposal, CriteriaProposal):
        return _criteria_binding_errors(proposal, packet)
    if isinstance(proposal, ExclusionProposal):
        blocker = proposal.blocker
        errors = []
        if not _exact(packet["policy"], blocker.policy_quote):
            errors.append("blocker.policy_quote")
        if not _exact(packet[blocker.fact.field], blocker.fact.quote):
            errors.append("blocker.fact")
        errors.extend(_limit_binding_errors(proposal.limits, packet["policy"]))
        return tuple(errors)

    errors = []
    allowed_reasons = {
        "established": {"settled"},
        "qualified": {"conditional_route"},
        "unresolved": {"unknown_fact", "missing_rule", "ambiguous_target"},
        "excluded": {"exclusion"},
    }
    if proposal.reason not in allowed_reasons[proposal.disposition]:
        errors.append("reason_disposition_mismatch")
    if proposal.disposition in {"established", "qualified"} and not any(
        route.effect == "resolves"
        and all(condition.status != "failed" for condition in route.conditions)
        and (
            proposal.disposition == "qualified"
            or all(condition.status == "met" for condition in route.conditions)
        )
        for route in proposal.routes
    ):
        errors.append("no_resolving_route")
    policy = packet["policy"]
    for index, route in enumerate(proposal.routes):
        if not _exact(policy, route.policy_quote):
            errors.append(f"routes[{index}].policy_quote")
        for offset, condition in enumerate(route.conditions):
            path = f"routes[{index}].conditions[{offset}]"
            if not _exact(policy, condition.policy_quote):
                errors.append(f"{path}.policy_quote")
            fact = condition.fact
            if (fact is None) != (condition.status == "unknown") or (
                fact is not None and not _exact(packet[fact.field], fact.quote)
            ):
                errors.append(f"{path}.fact")
    errors.extend(_limit_binding_errors(proposal.limits, policy))
    if proposal.disposition == "excluded":
        if require_exclusion_fact:
            errors.append("missing_bound_exclusion")
        elif not any(limit.policy_quote is not None for limit in proposal.limits):
            errors.append("missing_exclusion_evidence")
    return tuple(errors)


def _criteria_binding_errors(
    proposal: CriteriaProposal, packet: Mapping[str, str]
) -> tuple[str, ...]:
    errors = []
    policy = packet["policy"]
    for index, criterion in enumerate(proposal.criteria):
        if not _exact(policy, criterion.policy_quote):
            errors.append(f"criteria[{index}].policy_quote")
    for index, condition in enumerate(proposal.scope_facts):
        if not _exact(policy, condition.policy_quote):
            errors.append(f"scope_facts[{index}].policy_quote")
        fact = condition.fact
        if condition.status != "met" or fact is None or not _exact(packet[fact.field], fact.quote):
            errors.append(f"scope_facts[{index}].fact")
    errors.extend(_limit_binding_errors(proposal.limits, policy))
    return tuple(errors)


def _limit_binding_errors(limits: list[Limit], policy: str) -> list[str]:
    return [
        f"limits[{index}].policy_quote"
        for index, limit in enumerate(limits)
        if limit.policy_quote is not None and not _exact(policy, limit.policy_quote)
    ]
