"""Regression coverage for the opt-in source-bound polarity check."""

import pytest

from bench.portfolio_compact import CandidateReply
from bench.portfolio_polarity_check import collect, request
from bench.portfolio_revision import RevisionAssessment, change_id
from bench.portfolio_runtime import Packet
from bench.roadmap_full_inputs import canonical

RULE = "You do not pay transfer tax on a transfer to an ISA within 90 days of the scheme ending."
CONSENT = "Your ISA provider must agree to the transfer."
LIMIT = "The shares count toward the annual ISA limit."
PACKET = Packet(
    question="Do I pay transfer tax if I transfer the shares to an ISA within 30 days?",
    scenario="I have shares in the savings scheme.",
    policy="\n".join((RULE, CONSENT, LIMIT)),
)
ORIGINAL = CandidateReply(
    answer="yes",
    rationale="A transfer to an ISA within the 90-day window is tax free. Thirty days is within that window.",
    conditions=[CONSENT, LIMIT],
)


def review(**changes):
    return canonical({"target": PACKET.question, "correction": {
        "answer": "no",
        "rationale_quote": "A transfer to an ISA within the 90-day window is tax free.",
        "policy_quotes": [RULE],
        "case_fact": {"source": "question", "quote": "transfer the shares to an ISA within 30 days"},
        "condition_quotes": [{"source": "policy", "quote": c} for c in (CONSENT, LIMIT)],
    } | changes})


def evaluate(second):
    wire = request(PACKET, ORIGINAL)
    assert wire is not None
    return collect(PACKET, ORIGINAL, wire, [review(), second])


def test_consensus_changes_the_answer_and_preserves_all_conditions():
    second = review(policy_quotes=[RULE, CONSENT])
    pending = evaluate(second)
    assert pending["admission"] == "assessment_missing"
    assert pending["selected"] == ORIGINAL.model_dump()
    assessment = RevisionAssessment(
        change_id(PACKET, pending["original"], pending["proposed"], "normalization"),
        "whole", "qualified", "unsupported",
    )
    result = collect(PACKET, ORIGINAL, request(PACKET, ORIGINAL), [review(), second], assessment=assessment)
    assert result["status"] == "corrected_polarity"
    assert result["bindings"] == ["bound", "bound"]
    assert result["original"] == ORIGINAL.model_dump()
    assert result["selected"] == ORIGINAL.model_dump() | {"answer": "no"}


@pytest.mark.parametrize(("second", "status"), [
    (None, "missing_review"),
    (b"{", "invalid_review"),
    (canonical({"target": "Can I transfer the shares?", "correction": None}), "unbound_target"),
    (canonical({"target": PACKET.question, "correction": None}), "keep"),
    (review(answer="yes"), "unchanged_polarity"),
    (review(rationale_quote="You must pay transfer tax."), "unbound_rationale"),
    (review(policy_quotes=[RULE, RULE]), "unbound_policy"),
    (review(policy_quotes=[RULE + " " + LIMIT]), "unbound_policy"),
    (review(case_fact={"source": "scenario", "quote": "30 days"}), "unbound_case_fact"),
    (review(condition_quotes=[]), "unbound_conditions"),
    (review(condition_quotes=[{"source": "question", "quote": c} for c in (CONSENT, LIMIT)]),
     "unbound_conditions"),
])
def test_failed_second_review_preserves_the_entire_original(second, status):
    result = evaluate(second)
    assert result["status"] == "preserved"
    assert result["selected"] == ORIGINAL.model_dump()
    assert result["bindings"] == ["bound", status]


def test_receipt_is_bound_to_the_full_candidate_including_conditions():
    wire = request(PACKET, ORIGINAL)
    assert wire is not None
    changed = ORIGINAL.model_copy(update={"conditions": [LIMIT, CONSENT]})
    result = collect(PACKET, changed, wire, [review(), review()])
    assert result["status"] == "unbound_request"
    assert result["selected"] == changed.model_dump()


def test_nonbinary_and_uncertain_candidates_do_not_dispatch():
    for change in ({"answer": "abstain"}, {"uncertain": True}, {"criteria": "Check the deadline."}):
        assert request(PACKET, ORIGINAL.model_copy(update=change)) is None
    compound = PACKET.model_copy(update={"question": f"{PACKET.question} What tax applies later?"})
    assert request(compound, ORIGINAL) is None


def test_single_response_does_not_release_a_correction():
    wire = request(PACKET, ORIGINAL)
    assert wire is not None
    result = collect(PACKET, ORIGINAL, wire, [review()])
    assert result["status"] == "missing_review_pair"
    assert result["selected"] == ORIGINAL.model_dump()
