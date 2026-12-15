"""Opt-in review of whether a saved answer settles the requested outcome."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import Field

from bench.answer_specific_policy_qa_v1 import _strict
from bench.portfolio_case_records import parse_records
from bench.portfolio_corpus_checks import VISIBLE_SIDECAR, Capture
from bench.portfolio_question_facts import question_facts
from bench.portfolio_route_admission import (
    MODEL,
    Prerequisite,
    RouteReview,
    _bind_question_evidence,
    _blockers,
)
from bench.portfolio_route_question_polarity import QuestionPolarity, blockers, question_contract
from bench.portfolio_route_review_references import (
    PassageCatalogue,
    PassageRef,
    ReferencedPrerequisite,
    ReferencedReview,
    _spans,
)
from bench.portfolio_runtime import PACKET_BYTES, RESPONSE_BYTES, Strict, Text
from bench.roadmap_full_inputs import canonical, digest

INSTRUCTION = """Review the existing proposed answer against the complete original question,
scenario and sources. Determine the affirmative proposition of the entire question, including
its actor, activity, qualifiers and requested outcome. Scope is applicable only when the
governing rule settles that exact proposition under the applicable facts. A route to apply,
appeal or request something is insufficient to determine eligibility or the eventual outcome.
An excluded route does not rule out an outcome that another route can establish.

In question_polarity copy the exact original question and any offered action_as_asked; otherwise
use null for target_action. Use the supplied conclusion vocabulary. Set route_conclusion to what
the governing rule and reported facts establish about the whole question. Set rationale_conclusion
from the proposed rationale independently of the recorded yes/no and cite its exact wording.
Use unresolved for either conclusion when it leaves the outcome open.

Cite the exact governing rule and list its outcome-changing prerequisites and exceptions.
For each, cite the policy clause and state its required truth. Set state to established when the
scenario affirms that condition, contradicted when it refutes it, unreported when it omits it,
or unclear when ambiguous. Cite exact scenario wording for a known state. Use null for missing
scenario evidence. A successful appeal is not evidence that a suspension occurred. Silence
does not satisfy a negative condition. Mark coverage complete only when all decisive conditions
are addressed. An empty list is reserved for an unconditional determination. Check that the
proposed answer preserves any still-relevant guidance from the original answer.
Return only the supplied JSON, using no labels or outside evidence."""

PASSAGE_INSTRUCTION = """Decide whether the proposed answer settles the entire original question.
Check the actor, activity, conditions and requested outcome. Opening a route does not establish
the eventual outcome. Failure of one route does not exclude others. Mark the scope different
if the cited rule governs another outcome.

Read proposed_rationale by itself to set rationale_conclusion. Cite one of its r IDs as
rationale_id. Use null when that rationale is unresolved. The original guidance is shown
only to assess preserves_guidance. Never use it to determine what the proposal says.
State what an affirmative answer commits to in target_proposition. Use the offered
conclusion vocabulary for both conclusions. Set outcome_conclusion from the policy and
reported facts, using unresolved when the whole question remains undecided.

Use passage IDs for the governing policy and each decisive prerequisite or exception. A
passage reference has first and, only if needed, last. Mark required_truth from the rule.
Mark the fact established or contradicted only when it has scenario evidence. Use unreported
when the fact is missing and unclear when ambiguous. The scenario_quote is a scenario passage
reference or null. Silence does not satisfy a negative condition. Complete coverage includes
every decisive premise of the applicable rule. Mention the most important reason briefly.
Return a single object with each required key exactly once."""
QUESTION_PREMISE_INSTRUCTION = """
When a prerequisite is one of the offered question_premises, copy its condition exactly,
give its question_fact_id, mark the condition established, and set scenario_quote to null.
Use a period_as_described premise only for the state of that named period. It does not
establish dates, independent events or the duty asked about. If the scenario contradicts
an offered premise, cite the scenario and leave the premise unresolved. For other
conditions omit question_fact_id or use null.

For both conclusions use yes, no or unresolved, answering the exact original question.
For coverage, include all decisive premises even when marked unreported. Judge coherence
between the proposed verdict and its own rationale. Judge preserved guidance separately
and only for guidance still applicable under the rule this case satisfies."""
GUIDANCE_INSTRUCTION = """
For lost_guidance use null unless the proposal omits a specific, material piece of original
guidance that the cited policy supports for this case. If it does, give its baseline_id,
the applicable policy_evidence reference, and explain why the guidance still applies and is
absent. An earlier statement of uncertainty, or advice for a different policy branch, is
insufficient. Judge coverage by whether your assessment accounts for the decisive premises.
The proposal need not quote the policy verbatim if its rationale and outcome are supported."""

_VISIBLE_FIELDS = VISIBLE_SIDECAR | {"gap", "uncertain", "evidence"}
_GUIDANCE_FIELDS = ("rationale", "answer_text", "gap", "conditions", "criteria", "limits",
                    "open_routes", "blocked_routes")
_UNCERTAINTY_ONLY = re.compile(
    r"(?:(?:the (?:filing )?requirement|the answer|the outcome|eligibility|it) "
    r"(?:is|remains) (?:uncertain|unclear|unknown|unresolved|undetermined))[.!]?",
    re.IGNORECASE,
)
Conclusion = Literal["yes", "no", "required", "not_required", "unresolved"]


class OutcomePrerequisite(Prerequisite):
    required_truth: bool


class OutcomeReview(RouteReview):
    prerequisites: Annotated[list[OutcomePrerequisite], Field(max_length=8)]
    question_polarity: QuestionPolarity
    preserves_guidance: bool


class PassagePrerequisite(ReferencedPrerequisite):
    required_truth: bool


class PassageOutcomeFindings(ReferencedReview):
    prerequisites: Annotated[list[PassagePrerequisite], Field(max_length=8)]
    target_proposition: Text
    rationale_conclusion: Conclusion
    rationale_id: str | None
    outcome_conclusion: Conclusion


class PassageOutcomeReview(PassageOutcomeFindings):
    preserves_guidance: bool


class QuestionPremisePrerequisite(PassagePrerequisite):
    question_fact_id: str | None = None


class QuestionPremiseFindings(PassageOutcomeFindings):
    prerequisites: Annotated[list[QuestionPremisePrerequisite], Field(max_length=8)]
    rationale_conclusion: Literal["yes", "no", "unresolved"]
    outcome_conclusion: Literal["yes", "no", "unresolved"]


class QuestionPremiseReview(QuestionPremiseFindings):
    preserves_guidance: bool


class GuidanceLoss(Strict):
    baseline_id: str
    policy_evidence: PassageRef
    reason: Text


class GuidanceOutcomeReview(QuestionPremiseFindings):
    lost_guidance: GuidanceLoss | None


@dataclass(frozen=True)
class ReviewRecord(Capture):
    record_status: str
    packet_reply_sha256: str | None
    framing_repair: str | None = None


def collect_reviews(
    request_ids: Sequence[str], reply: bytes | None, *, session_id: str, model: str,
    allow_surplus_final_brace: bool = False,
) -> dict[str, ReviewRecord]:
    """Bind parsed case records while preserving malformed and missing positions."""
    packet_pin = None if reply is None else digest(reply)
    return {
        row["id"]: ReviewRecord(
            session_id, row["id"], canonical(row["row"]["response"]) if row["status"] == "present" else b"",
            model, row["status"] if reply is not None else "capture_failed", packet_pin,
            row["row"].get("framing_repair") if row["status"] == "present" else None,
        )
        for row in parse_records(request_ids, reply or b"", allow_surplus_final_brace=allow_surplus_final_brace)["cases"]
    }


def _visible(answer: Mapping[str, Any]) -> dict:
    return {key: value for key, value in answer.items() if key in _VISIBLE_FIELDS}


def _rationale_passages(proposed: Mapping[str, Any]) -> dict[str, str]:
    text = proposed["rationale"]
    fragments = [text[start:end].strip() for start, end in _spans(text)]
    return {f"r{number}": fragment for number, fragment in enumerate(filter(None, fragments), 1)}


def _guidance_passages(baseline: Mapping[str, Any]) -> dict[str, str]:
    fragments = []
    for field in _GUIDANCE_FIELDS:
        value = baseline.get(field)
        for text in value if isinstance(value, (list, tuple)) else (value,):
            if isinstance(text, str):
                fragments.extend(text[start:end].strip() for start, end in _spans(text))
    guidance = dict.fromkeys(
        text for text in fragments if text and not _UNCERTAINTY_ONLY.fullmatch(" ".join(text.split()))
    )
    return {f"b{number}": text for number, text in enumerate(guidance, 1)}


def review_request(
    inputs: Mapping[str, Any], baseline: Mapping[str, Any], proposed: Mapping[str, Any],
    *, use_passage_ids: bool = False, use_question_facts: bool = False,
    require_guidance_evidence: bool = False,
) -> dict | None:
    """Build a request for two independent reviews of flat answer surfaces."""
    if (baseline.get("answer") != "abstain" or proposed.get("answer") not in ("yes", "no")
            or not isinstance(proposed.get("rationale"), str) or not proposed["rationale"].strip()):
        return None
    source = {key: inputs[key] for key in ("question", "scenario", "policy", "policy_id", "evidence")}
    conclusions = question_contract(inputs["question"])
    request = {
        "instruction": INSTRUCTION,
        "schema": OutcomeReview.model_json_schema(),
        "inputs": {
            **source,
            "original_answer": _visible(baseline),
            "proposed_answer": _visible(proposed),
            "question_conclusions": conclusions,
        },
    }
    use_question_facts = use_question_facts or require_guidance_evidence
    if use_passage_ids or use_question_facts:
        candidate = _visible(proposed)
        candidate.pop("rationale")
        original = _visible(baseline)
        original.pop("answer")
        rationale = _rationale_passages(proposed)
        review_model = QuestionPremiseReview if use_question_facts else PassageOutcomeReview
        if require_guidance_evidence:
            review_model = GuidanceOutcomeReview
        schema = review_model.model_json_schema()
        fields = schema["properties"]
        fields["rationale_id"]["enum"] = [*rationale, None]
        request = {
            "instruction": PASSAGE_INSTRUCTION,
            "schema": schema,
            "inputs": PassageCatalogue(source).offer(source) | {
                "proposed_answer": candidate,
                "proposed_rationale": rationale,
                "original_guidance_for_preservation_only": original,
                "question_conclusions": conclusions,
            },
        }
        if use_question_facts:
            offered = question_facts(inputs["question"], include_temporal_scope=True)
            schema["$defs"]["QuestionPremisePrerequisite"]["properties"]["question_fact_id"]["enum"] = [
                *offered, None
            ]
            request["inputs"]["question_premises"] = offered
            request["inputs"].pop("question_conclusions")
            request["instruction"] = PASSAGE_INSTRUCTION.replace(
                "Use the offered\nconclusion vocabulary for both conclusions. ",
                "",
            ).replace(
                "Mark the fact established or contradicted only when it has scenario evidence.",
                "Ground each known fact in the scenario or an offered question premise.",
            ) + QUESTION_PREMISE_INSTRUCTION
        else:
            for key in ("rationale_conclusion", "outcome_conclusion"):
                fields[key]["enum"] = list(conclusions["conclusion_to_answer"])
        if require_guidance_evidence:
            guidance = _guidance_passages(baseline)
            request["inputs"]["original_guidance_for_preservation_only"] = guidance
            if guidance:
                schema["$defs"]["GuidanceLoss"]["properties"]["baseline_id"]["enum"] = list(guidance)
            else:
                fields["lost_guidance"] = {"type": "null"}
            request["instruction"] = request["instruction"].replace(
                "only to assess preserves_guidance.", "only to assess lost_guidance.",
            ).replace(
                "Judge preserved guidance separately\nand only for guidance still applicable under the rule this case satisfies.",
                "",
            ) + GUIDANCE_INSTRUCTION
    return request if len(canonical(request)) <= PACKET_BYTES else None


def _passage_vote(
    inputs: Mapping[str, Any], proposed: Mapping[str, Any], decoded: dict,
    question_premises: Mapping[str, dict[str, str]] | None,
    baseline_guidance: Mapping[str, str] | None,
) -> tuple[OutcomeReview, list[dict[str, str] | None] | None, dict[str, Any] | None]:
    review_model = PassageOutcomeReview if question_premises is None else QuestionPremiseReview
    if baseline_guidance is not None:
        review_model = GuidanceOutcomeReview
    vote = review_model.model_validate(decoded)
    rationale = _rationale_passages(proposed)
    if vote.rationale_id is not None and vote.rationale_id not in rationale:
        raise ValueError("unbound proposed rationale passage")
    catalogue = PassageCatalogue(inputs)
    expanded = catalogue.expand(vote)
    guidance_evidence = None
    if isinstance(vote, GuidanceOutcomeReview):
        loss = vote.lost_guidance
        del expanded["lost_guidance"]
        expanded["preserves_guidance"] = loss is None
        if loss is not None:
            if baseline_guidance is None or loss.baseline_id not in baseline_guidance or not loss.reason.strip():
                raise ValueError("unbound guidance loss")
            guidance_evidence = {
                "baseline_id": loss.baseline_id, "baseline_quote": baseline_guidance[loss.baseline_id],
                "policy_evidence": catalogue.resolve(loss.policy_evidence), "reason": loss.reason,
            }
    for key in ("rationale_conclusion", "rationale_id", "outcome_conclusion", "target_proposition"):
        del expanded[key]
    contract = question_contract(inputs["question"])
    rationale_conclusion = vote.rationale_conclusion
    outcome_conclusion = vote.outcome_conclusion
    question_evidence = None
    if question_premises is not None:
        question_evidence = _bind_question_evidence(expanded["prerequisites"], question_premises)
        vocabulary = {answer: term for term, answer in contract["conclusion_to_answer"].items()}
        rationale_conclusion = vocabulary[rationale_conclusion]
        outcome_conclusion = vocabulary[outcome_conclusion]
    expanded["question_polarity"] = QuestionPolarity(
        question=inputs["question"],
        target_action=contract.get("action_as_asked"),
        yes_commitment=vote.target_proposition,
        rationale_conclusion=rationale_conclusion,
        rationale_quote=rationale.get(vote.rationale_id),
        route_conclusion=outcome_conclusion,
    ).model_dump()
    return OutcomeReview.model_validate(expanded), question_evidence, guidance_evidence


def _review_blockers(
    inputs: Mapping[str, Any], proposed: Mapping[str, Any], vote: OutcomeReview,
    question_evidence: Sequence[dict[str, str] | None] | None,
) -> list[str]:
    # The requested implication has to be available now under its signed conditions.
    failures = _blockers(inputs, "available", vote,
                         required_truth=[item.required_truth for item in vote.prerequisites],
                         question_evidence=question_evidence)
    polarity = vote.question_polarity
    failures.extend(blockers(inputs["question"], proposed, polarity))
    domain = question_contract(inputs["question"])["conclusion_to_answer"]
    if domain.get(polarity.route_conclusion) != proposed["answer"]:
        failures.append("requested_outcome_unproven")
    if not vote.preserves_guidance:
        failures.append("relevant_guidance_lost")
    return failures


def admit(
    inputs: Mapping[str, Any], baseline: Mapping[str, Any], proposed: Mapping[str, Any],
    reviews: Sequence[Capture | None], *, use_passage_ids: bool = False, use_question_facts: bool = False,
    require_guidance_evidence: bool = False,
) -> dict:
    """Select a saved binary only from abstention and with two bound, passing reviews."""
    result = {"selected": baseline, "proposed": proposed, "outcome_check": {"reviews": []}}
    audit = result["outcome_check"]
    request = review_request(inputs, baseline, proposed, use_passage_ids=use_passage_ids,
                             use_question_facts=use_question_facts,
                             require_guidance_evidence=require_guidance_evidence)
    if request is None:
        audit["status"] = "no_reviewable_change"
        return result
    pin = digest(canonical(request))
    audit["request_sha256"] = pin
    if len(reviews) != 2:
        audit["status"] = "missing_review_pair"
        return result

    sessions = set()
    for capture in reviews:
        if capture is None:
            audit["reviews"].append({"blockers": ["missing_review"]})
            continue
        row = {"session_id": capture.session_id, "response_sha256": capture.response_sha256}
        audit["reviews"].append(row)
        if (capture.model != MODEL or capture.request_sha256 != pin or not capture.session_id
                or capture.session_id in sessions):
            row["blockers"] = ["unbound_or_reused_review"]
            continue
        sessions.add(capture.session_id)
        if isinstance(capture, ReviewRecord):
            row["record_status"] = capture.record_status
            row["packet_reply_sha256"] = capture.packet_reply_sha256
            if capture.framing_repair is not None:
                row["framing_repair"] = capture.framing_repair
            if capture.record_status != "present":
                row["blockers"] = [f"review_frame_{capture.record_status}"]
                continue
        try:
            if len(capture.response) > RESPONSE_BYTES:
                raise ValueError("oversized outcome review")
            decoded = _strict(capture.response)
            question_evidence = None
            guidance_evidence = None
            if use_passage_ids or use_question_facts or require_guidance_evidence:
                vote, question_evidence, guidance_evidence = _passage_vote(
                    inputs, proposed, decoded, request["inputs"].get("question_premises"),
                    request["inputs"]["original_guidance_for_preservation_only"] if require_guidance_evidence else None,
                )
            else:
                vote = OutcomeReview.model_validate(decoded)
        except (ValueError, RecursionError):
            row["blockers"] = ["invalid_review"]
            continue
        row["assessment"] = vote.model_dump()
        if require_guidance_evidence:
            row["assessment"]["lost_guidance"] = guidance_evidence
        if question_evidence is not None:
            for premise, evidence in zip(row["assessment"]["prerequisites"], question_evidence, strict=True):
                premise["question_evidence"] = evidence
        row["blockers"] = _review_blockers(inputs, proposed, vote, question_evidence)

    accepted = all(not row["blockers"] for row in audit["reviews"])
    audit["status"] = "admitted" if accepted else "retained_baseline"
    if accepted:
        result["selected"] = proposed
    return result
