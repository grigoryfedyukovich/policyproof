"""Opt-in review of whether a saved answer settles the requested outcome."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Any

from pydantic import Field

from bench.answer_specific_policy_qa_v1 import _strict
from bench.portfolio_corpus_checks import VISIBLE_SIDECAR, Capture
from bench.portfolio_route_admission import MODEL, Prerequisite, RouteReview, _blockers
from bench.portfolio_route_question_polarity import QuestionPolarity, blockers, question_contract
from bench.portfolio_runtime import PACKET_BYTES, RESPONSE_BYTES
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

_VISIBLE_FIELDS = VISIBLE_SIDECAR | {"gap", "uncertain", "evidence"}


class OutcomePrerequisite(Prerequisite):
    required_truth: bool


class OutcomeReview(RouteReview):
    prerequisites: Annotated[list[OutcomePrerequisite], Field(max_length=8)]
    question_polarity: QuestionPolarity
    preserves_guidance: bool


def _visible(answer: Mapping[str, Any]) -> dict:
    return {key: value for key, value in answer.items() if key in _VISIBLE_FIELDS}


def review_request(
    inputs: Mapping[str, Any], baseline: Mapping[str, Any], proposed: Mapping[str, Any]
) -> dict | None:
    """Build a request for two independent reviews of flat answer surfaces."""
    if (baseline.get("answer") != "abstain" or proposed.get("answer") not in ("yes", "no")
            or not isinstance(proposed.get("rationale"), str) or not proposed["rationale"].strip()):
        return None
    question = inputs["question"]
    request = {
        "instruction": INSTRUCTION,
        "schema": OutcomeReview.model_json_schema(),
        "inputs": {
            **{key: inputs[key] for key in ("question", "scenario", "policy", "policy_id", "evidence")},
            "original_answer": _visible(baseline),
            "proposed_answer": _visible(proposed),
            "question_conclusions": question_contract(question),
        },
    }
    return request if len(canonical(request)) <= PACKET_BYTES else None


def _review_blockers(inputs: Mapping[str, Any], proposed: Mapping[str, Any], vote: OutcomeReview) -> list[str]:
    # The requested implication has to be available now under its signed conditions.
    failures = _blockers(inputs, "available", vote,
                         required_truth=[item.required_truth for item in vote.prerequisites])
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
    reviews: Sequence[Capture | None],
) -> dict:
    """Select a saved binary only from abstention and with two bound, passing reviews."""
    result = {"selected": baseline, "proposed": proposed, "outcome_check": {"reviews": []}}
    audit = result["outcome_check"]
    request = review_request(inputs, baseline, proposed)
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
        try:
            if len(capture.response) > RESPONSE_BYTES:
                raise ValueError("oversized outcome review")
            vote = OutcomeReview.model_validate(_strict(capture.response))
        except (ValueError, RecursionError):
            row["blockers"] = ["invalid_review"]
            continue
        row["assessment"] = vote.model_dump()
        row["blockers"] = _review_blockers(inputs, proposed, vote)

    accepted = all(not row["blockers"] for row in audit["reviews"])
    audit["status"] = "admitted" if accepted else "retained_baseline"
    if accepted:
        result["selected"] = proposed
    return result
