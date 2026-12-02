"""Test that the narrow source review cannot change an unbound answer."""

import pytest

from bench.portfolio_compact import CandidateReply
from bench.portfolio_revision import RevisionAssessment, change_id
from bench.portfolio_runtime import Packet
from bench.portfolio_source_check import collect, request
from bench.roadmap_full_inputs import canonical

CONDITION = "If your appeal is successful, the penalty is cancelled and you pay nothing."
SCOPE = "You must use metric measurements when selling loose goods in England, Scotland or Wales."
SPLIT = "There are different rules in Northern Ireland."
IF_PACKET = Packet(
    question="If my appeal is successful do I have to pay anything?",
    scenario="I have lodged a parking appeal.",
    policy=CONDITION,
)
WHERE_PACKET = Packet(
    question="Could I be in trouble if I sold the goods in imperial units?",
    scenario="I sell loose fudge at a local market.",
    policy=f"{SCOPE}\n{SPLIT}",
)
CANDIDATE = CandidateReply(
    answer="yes", rationale="The penalty is cancelled and nothing is payable.",
    conditions=["If the appeal succeeds."],
)


def review(packet, decision, *, rule=None, rationale=None, context=None):
    return canonical({
        "target": packet.question, "decision": decision, "rule": rule,
        "rationale": rationale, "context": context,
    })


def verdict(packet, replies, candidate=CANDIDATE):
    wire = request(packet, candidate)
    assert wire is not None
    return collect(packet, candidate, wire, replies)


def test_stipulated_consequent_flips_only_the_answer_field():
    first = review(IF_PACKET, "no", rule=CONDITION, rationale=CANDIDATE.rationale)
    second = review(IF_PACKET, "no", rule=CONDITION, rationale="nothing is payable")
    pending = verdict(IF_PACKET, [first, second])
    assert pending["admission"] == "assessment_missing"
    assessment = RevisionAssessment(
        change_id(IF_PACKET, pending["original"], pending["proposed"], "normalization"),
        "whole", "definitive", "unsupported",
    )
    result = collect(IF_PACKET, CANDIDATE, request(IF_PACKET, CANDIDATE), [first, second], assessment=assessment)
    assert result["status"] == "corrected_polarity"
    assert result["selected"] == CANDIDATE.model_dump() | {"answer": "no"}
    assert result["original"] == CANDIDATE.model_dump()


@pytest.mark.parametrize("second", [
    None,
    b"{",
    review(IF_PACKET, "keep"),
    review(IF_PACKET, "no", rule="Fabricated rule.", rationale=CANDIDATE.rationale),
    review(IF_PACKET, "no", rule=CONDITION, rationale="There could be a payment."),
    review(IF_PACKET, "no", rule=CONDITION, rationale=CANDIDATE.rationale, context="appeal"),
    review(IF_PACKET, "no", rule=CONDITION.removesuffix("."), rationale=CANDIDATE.rationale),
])
def test_disagreement_or_unbound_review_preserves_exact_original(second):
    first = review(IF_PACKET, "no", rule=CONDITION, rationale=CANDIDATE.rationale)
    assert verdict(IF_PACKET, [first, second])["selected"] == CANDIDATE.model_dump()


def test_replaying_request_against_different_candidate_cannot_change_it():
    raw = review(IF_PACKET, "no", rule=CONDITION, rationale=CANDIDATE.rationale)
    wire = request(IF_PACKET, CANDIDATE)
    revised = CANDIDATE.model_copy(update={"conditions": []})
    result = collect(IF_PACKET, revised, wire, [raw, raw])
    assert result["status"] == "unbound_request"
    assert result["selected"] == revised.model_dump()


def test_jurisdiction_hold_uses_bound_policy_and_fresh_qualified_surface():
    candidate = CandidateReply(answer="yes", rationale="Metric units are required everywhere.")
    first = review(WHERE_PACKET, "abstain", rule=SCOPE, context="I sell loose fudge")
    second = review(WHERE_PACKET, "abstain", rule=SCOPE, context="sold the goods in imperial units")
    pending = verdict(WHERE_PACKET, [first, second], candidate)
    assert pending["selected"] == candidate.model_dump()
    assessment = RevisionAssessment(
        change_id(WHERE_PACKET, pending["original"], pending["proposed"], "containment"),
        "whole", "qualified", "unsupported",
    )
    result = collect(
        WHERE_PACKET, candidate, request(WHERE_PACKET, candidate), [first, second], assessment=assessment,
    )
    assert result["status"] == "withheld_for_jurisdiction"
    assert result["selected"]["answer"] == "abstain"
    assert result["selected"]["uncertain"]
    assert SCOPE in result["selected"]["rationale"]
    assert SPLIT.removesuffix(".") in result["selected"]["rationale"]
    assert candidate.rationale not in result["selected"]["rationale"]


@pytest.mark.parametrize("rule,context", [(SPLIT, "loose fudge"), (SCOPE, "metric litres"), (
    "You must use metric measurements", "loose fudge")])
def test_jurisdiction_requires_scoped_rule_and_actual_context(rule, context):
    first = review(WHERE_PACKET, "abstain", rule=SCOPE, context="loose fudge")
    second = review(WHERE_PACKET, "abstain", rule=rule, context=context)
    assert verdict(WHERE_PACKET, [first, second])["selected"] == CANDIDATE.model_dump()


def test_transport_stays_quiet_for_nonbinary_or_explicitly_located_cases():
    assert request(WHERE_PACKET, CandidateReply(answer="abstain", rationale="Jurisdiction is open.")) is None
    located = WHERE_PACKET.model_copy(update={"scenario": "I sell loose fudge in Wales."})
    assert request(located, CANDIDATE) is None
    compound = IF_PACKET.model_copy(update={"question": f"{IF_PACKET.question} Can I appeal again?"})
    assert request(compound, CANDIDATE) is None
    no_split = WHERE_PACKET.model_copy(update={"policy": SCOPE})
    assert request(no_split, CANDIDATE) is None
