"""Require independent source review before admitting a provisional route attachment."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import Field

from bench.answer_specific_policy_qa_v1 import _strict
from bench.portfolio_corpus_checks import Capture
from bench.portfolio_finding_structure import (
    ALTERNATIVES,
    SUPPORT,
    TRANSITION_REVIEW,
    object_schema,
    support_slots,
)
from bench.portfolio_finding_structure import REVIEW_INSTRUCTION as STRUCTURED_REVIEW
from bench.portfolio_question_facts import question_facts
from bench.portfolio_route_annotation import attach_route_finding
from bench.portfolio_route_question_polarity import INSTRUCTION as POLARITY_INSTRUCTION
from bench.portfolio_route_question_polarity import QuestionPolarity, bind_schema, question_contract
from bench.portfolio_route_question_polarity import blockers as polarity_blockers
from bench.portfolio_route_review_references import INSTRUCTION as REFERENCE_INSTRUCTION
from bench.portfolio_route_review_references import (
    PassageCatalogue,
    PassageError,
    ReferencedReview,
    _spans,
)
from bench.portfolio_runtime import PACKET_BYTES, RESPONSE_BYTES, Strict, Text
from bench.roadmap_full_inputs import _valid_citation, canonical, digest

MODEL = "gpt-6-luna"
RULE_EFFECTS = ("applies", "excluded", "unresolved")
CONDITIONAL_EFFECTS = ("applies", "excluded", None)
CONDITIONAL_QUESTION_SCOPES = ("conditional_guidance", "settles_question", "unrelated", "unclear")
SignedPrerequisites = bool | Literal["effect_aligned", "question_grounded", "conditional_scope"]
_REQUEST_STEP = re.compile(
    r"(?:you must|the (?:requester|applicant|appellant|person)(?: must)?) (?:also )?tells?"
    r" the (?P<recipient>tribunal|court|other party|council|authority)(?P<written> in writing)?"
    r"(?: why (?:you need more time|they need more time|more time is needed)"
    r"| that (?:you(?:’re|'re| are)|they(?:’re|'re| are)) going to ask for an? (?P<request>[a-z]+))\.?",
    re.IGNORECASE,
)
_PENDING_NOTICE = re.compile(
    r"I (?:have not|haven['’]t) yet (?:notified|told) the "
    r"(?P<recipient>tribunal|court|other party|council|authority)(?: in writing)?[.!]?",
    re.IGNORECASE,
)
_REQUEST_STEP_REVIEW = """For an available request route, distinguish case conditions from
actions the requester can perform as part of asking. In request_steps list the offered IDs
for applicable explanation or notice steps. Use an empty list if none applies. A step for
making the request does not have to be already complete for the request route to exist.
Still list every prerequisite in prerequisites, including deadlines, prior permissions,
eligibility facts and any required event. Keep limitations and the eventual decision visible.
An available route does not establish that the requested outcome will be granted."""
RULE_REVIEW = """The finding names a rule, so review that rule's applicability. Use
rule_effect applies for a policy implication that establishes the duty, or excluded
for one that establishes an exemption from that duty. List only the prerequisites of
the effect you cite. If a complete exclusion is established, facts satisfying that
exclusion support excluded, even though the exemption route is available. If the
effect itself is unclear, use unresolved. Failure of one exception does not prove
the rule applies. For applies, check the applicability rule and any relevant exclusions."""
SIGNED_REVIEW = """For every prerequisite, state one proposition in condition. Set
required_truth to true if that proposition must hold for the named route or selected
rule effect, or false if it must be false. For example, when the effect requires no
temporary pass, condition can be 'The person has a temporary pass' with required_truth
false. Report state relative to the condition itself: established if the scenario
affirms it, contradicted if the scenario refutes it. Missing information is unreported
for either required truth value. Base applicability and availability on whether the
facts satisfy the required truth values. Include rule_effect in all reviews. For a
route, give null or the effect of the underlying rule as context. Independently check
the route's status using its own prerequisites."""
EFFECT_ALIGNED_REVIEW = """Choose the policy effect before recording the scenario facts.
For a rule, first identify the cited implication that establishes applies or excluded.
List prerequisites of that implication. For a route, use prerequisites for opening the
named route. Give rule_effect in every review. On a route review, use null or the
underlying rule effect as context and evaluate availability using the route's prerequisites.

Write each condition as one proposition about the case. Set required_truth from the
policy: true if the selected effect or open route requires the proposition to hold,
false if it requires the proposition to be false. Separately set state from the
scenario: established if it affirms the proposition, contradicted if it refutes it,
unreported if it omits the deciding fact, or unclear if the wording is ambiguous.

Example: a policy waives a badge requirement unless the supervisor requests a badge.
For condition 'The supervisor requests a badge', applies requires true and excluded
requires false. An explicit statement that the supervisor declined to require a badge
yields state contradicted. Silence about the request yields state unreported. Each
known state needs reported evidence. Before returning the review, verify each
required_truth against the rule_effect you selected or the condition for opening the route."""
EFFECT_ALIGNED_POLARITY = """For both conclusion fields, copy an exact key from
inputs.question_conclusions.conclusion_to_answer. For a duty question, use required,
not_required, or unresolved. For other questions, use yes, no, or unresolved."""
QUESTION_FACT_REVIEW = """A known prerequisite may cite an explicitly offered fact from the
original question. Use question_fact_id for one exact input ID and set scenario_quote to
null when citing it. Copy the offered condition exactly and set state to established.
Set required_truth from the policy relative to that exact condition. Use scenario_quote
and set question_fact_id to null for scenario facts. Use null question_fact_id for
unknown facts. Check the supplied question fact for conflict with the scenario. An
item_as_described citation establishes the description under classification. Require
scenario evidence for independent facts such as occurrence, dates, amounts or payment.
The proposition being asked about and unstated facts supply no evidence. A conditional
finding leaves the whole-question route_conclusion unresolved."""
CONDITIONAL_RULE_REVIEW = """For this conditional rule finding, use rule_effect for the
present case and conditional_effect for what the exact cited policy implication would
establish if its prerequisites were satisfied. A supported conditional finding has
rule_effect unresolved and conditional_effect applies or excluded. Identify the
unreported decisive fact with its policy evidence. Use a null conditional_effect if
there is no source-backed implication at this scope. A conditional finding leaves the
whole-question route_conclusion unresolved when question_polarity is requested."""
CONDITIONAL_COVERAGE_REVIEW = """Assess coverage separately from fact availability. Mark coverage complete
when the review accounts for every material prerequisite and competing exception
of the exact proposed implication, even when the reported facts leave a premise
unreported. Mark incomplete when an applicable prerequisite or competing exception
is absent from the review. State whether each prerequisite is established,
contradicted, unreported or unclear from the facts. A complete list with an
unreported decisive fact can support a conditional implication; the present rule
effect remains unresolved. Apply the same checks for scope and coherence."""
CONDITIONAL_SCOPE_REVIEW = """Make two scope judgments. Use scope applicable when the cited
policy governs the named finding for the relevant actor and circumstances. Separately use
question_scope conditional_guidance when that finding supplies a specific condition or
route that materially bears on the original question and leaves its outcome unresolved.
For example, a rule can explain when workplace protections begin while the question about
future conduct remains open. Explain the connection in reason. Use unrelated for a finding
about a different actor, activity, or decision with no material connection to the question.
Use settles_question if the proposed finding itself claims to resolve the original answer,
or unclear if the connection is uncertain."""
INSTRUCTION = """Review the proposed route finding alongside the independently collected primary answer.
Treat the full original question, scenario and sources as evidence. Use no outside facts.
Do not change the primary answer. Check these points independently.

First check coherence with the original question and with both the answer label and rationale.
Mark contrary when the finding and primary answer assert incompatible outcomes at the same scope.
An unavailable route can coexist with a broader abstention, or with a yes supported by another route.
A procedural route does not itself establish eligibility or the outcome.

Check whether the named route actually addresses the original question. Quote a governing policy
passage and list every material prerequisite of this route, including applicable exceptions, dates,
roles, and prior events. For every prerequisite cite its exact policy text. Record established or
contradicted only with exact reported scenario wording that establishes or contradicts it. Mark
unreported when the scenario omits the deciding fact, and unclear when the wording is ambiguous.
Similar roles and related events are insufficient. For example, a business partner is not thereby
a nominated partner. Failure of the named route does not exclude alternative routes.

Mark coverage complete only when all material prerequisites are considered. For an unconditional
route, provide an empty prerequisite list only when the governing source establishes the route
without any material case condition. Give a concise reason, including any conflict or missing fact.
Return exactly the supplied schema."""


class PolicyQuote(Strict):
    source: str
    quote: Text


class Prerequisite(Strict):
    condition: Text
    policy_evidence: PolicyQuote
    state: Literal["established", "contradicted", "unreported", "unclear"]
    scenario_quote: Text | None


class RouteReview(Strict):
    coherence: Literal["coherent", "contrary", "unclear"]
    scope: Literal["applicable", "different", "unclear"]
    coverage: Literal["complete", "incomplete", "unclear"]
    governing_rule: PolicyQuote
    prerequisites: Annotated[list[Prerequisite], Field(max_length=8)]
    reason: Text


def _request_steps(inputs: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """Offer verbatim directions for explaining or giving notice of a request."""
    texts = {inputs["policy_id"]: inputs["policy"]} | {
        row["candidate_id"]: row["text"] for row in inputs["evidence"]
    }
    steps = {}
    for source, text in texts.items():
        for start, end in _spans(text):
            quote = text[start:end].strip()
            if quote.lower().startswith("you must ") and _REQUEST_STEP.fullmatch(quote):
                steps[f"step{len(steps) + 1}"] = {"source": source, "quote": quote}
    return steps


def _matches_request_step(prerequisite: Prerequisite, selected: Mapping[str, dict[str, str]]) -> bool:
    action = _REQUEST_STEP.fullmatch(prerequisite.condition.strip())
    if action is None:
        return False
    citation = prerequisite.policy_evidence.model_dump()
    if citation not in selected.values():
        return False
    source_action = _REQUEST_STEP.fullmatch(citation["quote"])
    if source_action is None or action.groupdict() != source_action.groupdict():
        return False
    quote = prerequisite.scenario_quote
    if prerequisite.state == "unreported":
        return quote is None
    if prerequisite.state == "contradicted" and quote is not None and action["request"] is not None:
        pending = _PENDING_NOTICE.fullmatch(quote.strip())
        return pending is not None and pending["recipient"].lower() == action["recipient"].lower()
    return False


def _request(
    inputs: Mapping[str, Any], selected: Mapping[str, Any], catalogue: PassageCatalogue | None = None,
    *, check_question_polarity: bool = False, use_signed_prerequisites: SignedPrerequisites = False,
    separate_request_steps: bool = False,
) -> dict[str, Any] | None:
    if selected.get("route_finding_status") != "bound" or selected.get("surface") is None:
        return None
    surface = selected["surface"]
    finding = surface["route_finding"]
    structure = finding.get("structure")
    alternatives = structure is not None and structure["kind"] == ALTERNATIVES
    if structure is not None:
        check_question_polarity = True
        use_signed_prerequisites = "conditional_scope"
    separate_scope = use_signed_prerequisites == "conditional_scope" and finding["status"] == "conditional"
    instruction = INSTRUCTION if catalogue is None else (
        INSTRUCTION.replace("Quote a governing policy", "Select a governing policy")
        + "\n\n" + REFERENCE_INSTRUCTION
    )
    if separate_scope:
        instruction = instruction.replace("Check whether the named route actually addresses the original question.",
                                          "Check whether the cited policy governs the proposed finding in this case.")
    request = {
        "instruction": instruction,
        "schema": RouteReview.model_json_schema() if catalogue is None else catalogue.schema(),
        "inputs": (dict(inputs) if catalogue is None else catalogue.offer(inputs)) | {
            "primary_answer": {key: value for key, value in surface.items() if key != "route_finding"},
            "proposed_route": finding,
        },
    }
    is_rule = finding.get("subject") == "rule"
    if separate_request_steps and not is_rule and structure is None and finding["status"] == "available":
        steps = _request_steps(inputs)
        if steps:
            request["inputs"]["request_step_options"] = steps
            request["instruction"] += "\n\n" + _REQUEST_STEP_REVIEW
            request["schema"]["properties"]["request_steps"] = {
                "type": "array", "items": {"enum": list(steps)}, "uniqueItems": True,
            }
            request["schema"]["required"].append("request_steps")
    question_grounded = use_signed_prerequisites in ("question_grounded", "conditional_scope")
    conditional_rule = question_grounded and is_rule and finding["status"] == "conditional" and not alternatives
    if is_rule:
        rule_guidance = RULE_REVIEW
        if question_grounded:
            rule_guidance = rule_guidance.replace("establishes the duty", "makes the named rule operative")
        request["instruction"] = rule_guidance + "\n\n" + request["instruction"].replace(
            "the named route actually addresses", "the named rule actually addresses"
        ).replace("prerequisite of this route", "prerequisite of the selected rule effect")
    if is_rule or use_signed_prerequisites:
        effects = [*RULE_EFFECTS, None] if use_signed_prerequisites else list(RULE_EFFECTS)
        request["schema"]["properties"]["rule_effect"] = {"enum": effects}
        request["schema"]["required"].append("rule_effect")
    effect_aligned = use_signed_prerequisites == "effect_aligned"
    if use_signed_prerequisites:
        guidance = EFFECT_ALIGNED_REVIEW if effect_aligned else SIGNED_REVIEW
        request["instruction"] = guidance + "\n\n" + request["instruction"]
        prerequisite = "Prerequisite" if catalogue is None else "ReferencedPrerequisite"
        fields = request["schema"]["$defs"][prerequisite]
        fields["properties"]["required_truth"] = {"type": "boolean"}
        fields["required"].append("required_truth")
        if question_grounded:
            offered_facts = question_facts(inputs["question"])
            request["inputs"]["question_facts"] = offered_facts
            fields["properties"]["question_fact_id"] = {"enum": [*offered_facts, None]}
            fields["required"].append("question_fact_id")
            request["instruction"] = QUESTION_FACT_REVIEW + "\n\n" + request["instruction"].replace(
                "only with exact reported scenario wording", "only with exact offered question or scenario wording"
            ).replace("when the scenario omits the deciding fact", "when the question and scenario omit the deciding fact")
    if conditional_rule:
        conditional_guidance = CONDITIONAL_RULE_REVIEW
        if separate_scope:
            conditional_guidance += "\n\n" + CONDITIONAL_COVERAGE_REVIEW
        request["instruction"] = conditional_guidance + "\n\n" + request["instruction"]
        request["schema"]["properties"]["conditional_effect"] = {"enum": list(CONDITIONAL_EFFECTS)}
        request["schema"]["required"].append("conditional_effect")
    if separate_scope:
        request["instruction"] = CONDITIONAL_SCOPE_REVIEW + "\n\n" + request["instruction"]
        request["schema"]["properties"]["question_scope"] = {"enum": list(CONDITIONAL_QUESTION_SCOPES)}
        request["schema"]["required"].append("question_scope")
    if structure is not None:
        request["instruction"] = STRUCTURED_REVIEW + "\n\n" + request["instruction"]
        if "trigger_quote" in structure:
            request["instruction"] = TRANSITION_REVIEW + "\n\n" + request["instruction"]
        request["schema"]["properties"]["component_support"] = object_schema({
            key: {"enum": list(SUPPORT)} for key in support_slots(structure)
        })
        request["schema"]["required"].append("component_support")
    if check_question_polarity:
        polarity = POLARITY_INSTRUCTION
        if effect_aligned or question_grounded:
            polarity = EFFECT_ALIGNED_POLARITY + "\n\n" + polarity
        request["instruction"] = polarity + "\n\n" + request["instruction"]
        request["inputs"]["question_conclusions"] = question_contract(inputs["question"])
        bind_schema(request["schema"], inputs["question"], pin_question=effect_aligned or question_grounded)
    return request if len(canonical(request)) <= PACKET_BYTES else None


def review_request(
    primary_inputs: Mapping[str, Any],
    primary_capture: Mapping[str, Any],
    route_inputs: Mapping[str, Any],
    route_capture: Mapping[str, Any],
    *,
    use_passage_ids: bool = False,
    check_question_polarity: bool = False,
    use_signed_prerequisites: SignedPrerequisites = False,
    separate_request_steps: bool = False,
) -> dict[str, Any] | None:
    """Return the exact label-free review request for the selected options."""
    selected = attach_route_finding(primary_inputs, primary_capture, route_inputs, route_capture)
    catalogue = PassageCatalogue(primary_inputs) if use_passage_ids else None
    return _request(primary_inputs, selected, catalogue, check_question_polarity=check_question_polarity,
                    use_signed_prerequisites=use_signed_prerequisites, separate_request_steps=separate_request_steps)


def _blockers(
    inputs: Mapping[str, Any], status: str, review: RouteReview, *, rule_effect: str | None = None,
    required_truth: Sequence[bool] | None = None, question_evidence: Sequence[dict[str, str] | None] | None = None,
    conditional_rule: bool = False, conditional_effect: str | None = None, alternatives: bool = False,
    future_steps: frozenset[int] = frozenset(),
) -> list[str]:
    blockers = []
    if review.coherence != "coherent":
        blockers.append("conflicts_with_primary" if review.coherence == "contrary" else "coherence_unclear")
    if review.scope != "applicable":
        blockers.append("route_scope_unresolved")
    if review.coverage != "complete":
        blockers.append("incomplete_prerequisites")
    policies = {inputs["policy_id"]: inputs["policy"]} | {
        item["candidate_id"]: item["text"] for item in inputs["evidence"]
    }
    if not _valid_citation(review.governing_rule.model_dump(), policies) or any(
        not _valid_citation(item.policy_evidence.model_dump(), policies) for item in review.prerequisites
    ):
        blockers.append("unbound_policy_evidence")
    scenario = {"S": inputs["scenario"]}
    for index, item in enumerate(review.prerequisites):
        if question_evidence is not None and question_evidence[index] is not None:
            continue
        quote = item.scenario_quote
        if (quote is None and item.state in {"established", "contradicted"}
                or quote is not None and not _valid_citation({"source": "S", "quote": quote}, scenario)):
            blockers.append("unbound_prerequisite_fact")
            break
    states = {item.state for index, item in enumerate(review.prerequisites) if index not in future_steps}
    if required_truth is not None:
        states = set()
        for index, (item, required) in enumerate(zip(review.prerequisites, required_truth, strict=True)):
            if index in future_steps:
                continue
            state = item.state
            if not required and state in {"established", "contradicted"}:
                state = "contradicted" if state == "established" else "established"
            states.add(state)
    if "unclear" in states:
        blockers.append("unresolved_prerequisite")
    if conditional_rule or alternatives:
        if (rule_effect != "unresolved" or (conditional_rule and conditional_effect is None) or "unreported" not in states
                or states & {"contradicted", "unclear"}):
            blockers.append("conditional_branches_unsupported" if alternatives else "conditional_rule_unsupported")
        return blockers
    if rule_effect is not None:
        if rule_effect == "unresolved" or "contradicted" in states:
            return [*blockers, "rule_effect_unproven"]
        expected = "conditional" if "unreported" in states else rule_effect
        if status != expected:
            blockers.append("rule_applicability_unsupported")
        return blockers

    expected = ("unavailable" if "contradicted" in states else
                "conditional" if "unreported" in states else "available")
    if status != expected:
        blockers.append(
            "unestablished_prerequisite" if status == "available" and states - {"established"}
            else "route_status_unsupported"
        )
    return blockers


def admit_route_finding(
    primary_inputs: Mapping[str, Any],
    primary_capture: Mapping[str, Any],
    route_inputs: Mapping[str, Any],
    route_capture: Mapping[str, Any],
    reviews: Sequence[Capture | None],
    *,
    use_passage_ids: bool = False,
    check_question_polarity: bool = False,
    use_signed_prerequisites: SignedPrerequisites = False,
    separate_request_steps: bool = False,
) -> dict[str, Any]:
    """Attach only if two exact-input reviews support the route and its coherence."""
    provisional = attach_route_finding(primary_inputs, primary_capture, route_inputs, route_capture)
    finding = (provisional.get("surface") or {}).get("route_finding") or {}
    structure = finding.get("structure")
    alternatives = structure is not None and structure["kind"] == ALTERNATIVES
    if structure is not None:
        check_question_polarity = True
        use_signed_prerequisites = "conditional_scope"
    catalogue = PassageCatalogue(primary_inputs) if use_passage_ids else None
    request = _request(primary_inputs, provisional, catalogue, check_question_polarity=check_question_polarity,
                       use_signed_prerequisites=use_signed_prerequisites, separate_request_steps=separate_request_steps)
    if request is None:
        reason = "review_request_oversized" if provisional.get("route_finding_status") == "bound" else (
            "no_bound_route"
        )
        return dict(primary_capture, route_admission={"status": reason, "reviews": []})
    pin = digest(canonical(request))
    if len(reviews) != 2:
        return dict(primary_capture, route_admission={
            "status": "missing_review_pair", "request_sha256": pin, "reviews": []
        })
    route_status = finding["status"]
    is_rule = finding.get("subject") == "rule"
    question_grounded = use_signed_prerequisites in ("question_grounded", "conditional_scope")
    conditional_rule = question_grounded and is_rule and route_status == "conditional" and not alternatives
    separate_scope = use_signed_prerequisites == "conditional_scope" and route_status == "conditional"
    offered_steps = (request["inputs"]["request_step_options"]
                     if "request_steps" in request["schema"]["required"] else None)
    seen, checked = set(), []
    for review in reviews:
        if review is None:
            checked.append({"blockers": ["missing_review"]})
            continue
        result = {"session_id": review.session_id, "response_sha256": review.response_sha256}
        if (review.request_sha256 != pin or review.model != MODEL
                or not review.session_id or review.session_id in seen):
            checked.append(result | {"blockers": ["unbound_or_reused_review"]})
            continue
        seen.add(review.session_id)
        try:
            if len(review.response) > RESPONSE_BYTES:
                raise ValueError("oversized route review")
            decoded = _strict(review.response)
            if offered_steps is not None:
                steps = decoded.pop("request_steps", None)
                if (not isinstance(steps, list)
                        or any(not isinstance(step, str) or step not in offered_steps for step in steps)
                        or len(steps) != len(set(steps))):
                    checked.append(result | {"blockers": ["unbound_request_steps"]})
                    continue
                result["request_steps"] = {key: value for key, value in offered_steps.items() if key in steps}
            if structure is not None:
                components = decoded.pop("component_support", None)
                if (not isinstance(components, dict) or components.keys() != set(support_slots(structure))
                        or any(value not in SUPPORT for value in components.values())):
                    checked.append(result | {"blockers": ["missing_or_invalid_component_support"]})
                    continue
                result["component_support"] = components
            if separate_scope:
                question_scope = decoded.pop("question_scope", None)
                if question_scope not in CONDITIONAL_QUESTION_SCOPES:
                    checked.append(result | {"blockers": ["missing_or_invalid_question_scope"]})
                    continue
                result["question_scope"] = question_scope
            if use_signed_prerequisites and "rule_effect" not in decoded:
                checked.append(result | {"blockers": ["missing_or_invalid_rule_effect"]})
                continue
            rule_effect = decoded.pop("rule_effect", None) if is_rule or use_signed_prerequisites else None
            if (is_rule or rule_effect is not None) and rule_effect not in RULE_EFFECTS:
                checked.append(result | {"blockers": ["missing_or_invalid_rule_effect"]})
                continue
            conditional_effect = None
            if conditional_rule:
                if "conditional_effect" not in decoded or decoded["conditional_effect"] not in CONDITIONAL_EFFECTS:
                    checked.append(result | {"blockers": ["missing_or_invalid_conditional_effect"]})
                    continue
                conditional_effect = decoded.pop("conditional_effect")
            required_truth = None
            question_evidence = None
            if use_signed_prerequisites:
                prerequisites = decoded.get("prerequisites")
                if not isinstance(prerequisites, list) or any(
                    not isinstance(item, dict) or not isinstance(item.get("required_truth"), bool)
                    for item in prerequisites
                ):
                    checked.append(result | {"blockers": ["missing_or_invalid_required_truth"]})
                    continue
                required_truth = [item.pop("required_truth") for item in prerequisites]
                if question_grounded:
                    try:
                        question_evidence = _bind_question_evidence(prerequisites, request["inputs"]["question_facts"])
                    except PassageError:
                        checked.append(result | {"blockers": ["unbound_question_fact"]})
                        continue
            polarity = QuestionPolarity.model_validate(decoded.pop("question_polarity")) if (
                check_question_polarity and "question_polarity" in decoded
            ) else None
            if check_question_polarity and polarity is None:
                checked.append(result | {"blockers": ["missing_question_polarity"]})
                continue
            if catalogue is not None:
                decoded = catalogue.expand(ReferencedReview.model_validate(decoded))
            vote = RouteReview.model_validate(decoded)
        except PassageError:
            checked.append(result | {"blockers": ["unbound_passage_reference"]})
            continue
        except (ValueError, RecursionError):
            checked.append(result | {"blockers": ["invalid_review"]})
            continue
        future_steps = frozenset(
            index for index, item in enumerate(vote.prerequisites)
            if (required_truth is None or required_truth[index])
            and (question_evidence is None or question_evidence[index] is None)
            and _matches_request_step(item, result.get("request_steps", {}))
        )
        blockers = _blockers(primary_inputs, route_status, vote, rule_effect=rule_effect if is_rule else None,
                             required_truth=required_truth, question_evidence=question_evidence,
                             conditional_rule=conditional_rule, conditional_effect=conditional_effect,
                             alternatives=alternatives, future_steps=future_steps)
        if structure is not None:
            if any(value != "supported" for value in result["component_support"].values()):
                blockers.append("unsupported_finding_component")
            assert required_truth is not None
            deciding = [(item.state, required) for item, required in zip(vote.prerequisites, required_truth, strict=True)
                        if item.condition == finding["condition"]]
            if deciding != [("unreported", True)]:
                blockers.append("unbound_deciding_condition")
        if separate_scope and result["question_scope"] != "conditional_guidance":
            blockers.append("conditional_question_scope_unsupported")
        if rule_effect is not None or use_signed_prerequisites:
            result["rule_effect"] = rule_effect
        if conditional_rule:
            result["conditional_effect"] = conditional_effect
        if polarity is not None:
            primary_surface = request["inputs"]["primary_answer"]
            blockers.extend(polarity_blockers(primary_inputs["question"], primary_surface, polarity))
            if question_grounded and route_status == "conditional" and polarity.route_conclusion != "unresolved":
                blockers.append("conditional_finding_resolves_question")
            result["question_polarity"] = polarity.model_dump()
        assessment = vote.model_dump()
        if required_truth is not None:
            for item, required in zip(assessment["prerequisites"], required_truth, strict=True):
                item["required_truth"] = required
        if question_evidence is not None:
            for item, evidence in zip(assessment["prerequisites"], question_evidence, strict=True):
                item["question_evidence"] = evidence
        for index in future_steps:
            assessment["prerequisites"][index]["also_recorded_as_request_step"] = True
        checked.append(result | {"blockers": blockers, "assessment": assessment})
    if conditional_rule and not any(result["blockers"] for result in checked):
        if checked[0]["conditional_effect"] != checked[1]["conditional_effect"]:
            for result in checked:
                result["blockers"].append("conditional_effect_disagreement")
    if (offered_steps is not None and not any(result["blockers"] for result in checked)
            and checked[0]["request_steps"] != checked[1]["request_steps"]):
        for result in checked:
            result["blockers"].append("request_step_disagreement")
    admissible = not any(result["blockers"] for result in checked)
    selected = provisional if admissible else primary_capture
    return dict(selected, route_admission={"status": "admitted" if admissible else "withheld",
                                           "request_sha256": pin, "reviews": checked})


def _bind_question_evidence(
    premises: Sequence[dict[str, Any]], offered: Mapping[str, dict[str, str]],
) -> list[dict[str, str] | None]:
    evidence = []
    for premise in premises:
        if "question_fact_id" not in premise:
            raise PassageError("missing question fact field")
        identity = premise.pop("question_fact_id")
        if identity is None:
            evidence.append(None)
            continue
        fact = offered.get(identity) if isinstance(identity, str) else None
        if (fact is None or premise.get("scenario_quote") is not None or premise.get("state") != "established"
                or premise.get("condition") != fact["condition"]):
            raise PassageError("invalid question fact binding")
        evidence.append({"source": "Q", "id": identity, **fact})
    return evidence
