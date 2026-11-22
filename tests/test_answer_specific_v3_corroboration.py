"""Revalidate the captured polarity against separately scoped source replies."""

from dataclasses import replace

import pytest

from bench import answer_specific_challenge_v31 as atomic
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_review_v3 as v3
from bench import answer_specific_source_audit as source
from bench import answer_specific_v3_corroboration as corroboration
from tests.test_answer_specific_review_v3 import PUBLIC, cite, proposal_value

CASE = {**PUBLIC, "id": "c-" + "0" * 24}


def first(answer="yes"):
    request = v3.prepare_proposal(CASE)
    request_bytes = io._canonical(request)
    raw = io._canonical(proposal_value(request, answer=answer))
    return request_bytes, raw, io._capture_receipt(io._digest(request_bytes), raw)


def review(index, *, answer="yes", scope="full_question", evidence_source="policy_text", **changes):
    request = source.prepare_source_review({**CASE, "id": f"c-{index:024x}", **changes})
    evidence_ids = (cite(request, evidence_source),)
    request_bytes = io._canonical(request)
    reply = io._canonical({
        "answer": answer,
        "basis": "decisive",
        "yes_means": "The member is permitted to reserve the room under the stated facts.",
        "reason": "The reported membership satisfies the cited rule.",
        "evidence_ids": evidence_ids,
    })
    receipt = io._capture_receipt(io._digest(request_bytes), reply)
    assessment = source.ScopeAssessment(
        request_sha256=receipt["request_sha256"], raw_sha256=receipt["raw_sha256"],
        scope=scope, reason="This citation was checked against the literal scope.", evidence_ids=evidence_ids,
    )
    return source.SourceReviewCapture(request_bytes, reply, receipt), assessment


def qualify(first_reply, one, two):
    return corroboration.corroborate_proposal(
        *first_reply, reviews=(one[0], two[0]), assessments=[one[1], two[1]]
    )


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_exact_whole_question_corroboration_keeps_original_polarity(answer):
    result = qualify(first(answer), review(1, answer=answer), review(2, answer=answer))
    assert (result["answer"], result["reason"]) == (answer, "source_corroborated")
    assert len(result["source_reviews"]) == 2


def test_binary_cannot_be_replaced_or_promoted_from_an_abstention():
    no = review(1, answer="no"), review(2, answer="no")
    result = qualify(first(), *no)
    assert (result["answer"], result["reason"]) == ("abstain", "source_disagrees")
    assert qualify(first("abstain"), *no)["reason"] == "proposal_abstained"


def test_partial_or_incomplete_agreement_leaves_the_original_hold():
    one, two = review(1), review(2, scope="conditional_subanswer")
    assert qualify(first(), one, two)["reason"] == "source_scope_unresolved"
    assert corroboration.corroborate_proposal(
        *first(), reviews=(one[0], None), assessments=(one[1],)
    )["source_classification"] == "failure"


def test_scope_notes_must_cite_an_operative_policy_passage():
    one, two = review(1), review(2, evidence_source="question")
    result = qualify(first(), one, two)
    assert (result["answer"], result["reason"]) == ("abstain", "policy_evidence_unverified")


def test_foreign_case_and_repeated_review_are_rejected():
    one = review(1)
    with pytest.raises(ValueError, match="changed the original question"):
        qualify(first(), one, review(2, scenario="I was suspended."))
    with pytest.raises(ValueError, match="distinct captures"):
        corroboration.corroborate_proposal(
            *first(), reviews=(one[0], one[0]), assessments=[one[1]]
        )
    with pytest.raises(ValueError, match="separate review identity"):
        qualify(first(), one, review(0))


def test_exact_capture_bytes_are_required_on_both_sides():
    one, two = review(1), review(2)
    proposal_request, reply, receipt = first()
    with pytest.raises(ValueError, match="does not bind"):
        qualify((proposal_request, reply + b"\n", receipt), one, two)
    foreign = replace(two[0], raw_reply=two[0].raw_reply + b"\n")
    with pytest.raises(ValueError, match="does not bind"):
        qualify(first(), one, (foreign, two[1]))


def guarded(answer="yes", *, issue=False):
    request, raw, receipt = first(answer)
    decoded = qa._strict(request)
    challenge = atomic.prepare_challenge(decoded, v3.validate_proposal(decoded, raw))
    issues = [{
        "issue_id": "i1",
        "severity": "defect",
        "kind": "source_mismatch",
        "affected_component_ids": ["target"],
        "reason": "The candidate changed the scope.",
        "evidence_ids": [cite(challenge, "question")],
    }] if issue else []
    reply = io._canonical({"issues": issues, "uncertainty_assessments": {}})
    challenge_bytes = io._canonical(challenge)
    return corroboration.GuardedProposalCapture(
        request, raw, receipt, challenge_bytes, reply,
        io._capture_receipt(io._digest(challenge_bytes), reply),
    )


def timeout(index=2, *, event="turn.started", error="request_timeout", **changes):
    request = source.prepare_source_review({**CASE, "id": f"c-{index:024x}", **changes})
    raw = io._canonical(request)
    events = io._canonical({"type": "thread.started"}) + b"\n" + io._canonical({"type": event})
    terminal = io._canonical({
        "status": "failure",
        "error": error,
        "accepted_transport": False,
        "quota": False,
        "tool_activity": [],
        "exit_code": None,
        "event_sha256": io._digest(events),
    })
    return corroboration.SourceReviewTimeout(
        raw, terminal, events, io._digest(raw), io._digest(terminal)
    )


def source_answer(one, two=None, *, captured=None, missing=None):
    valid = [item for item in (one, two) if item is not None]
    return corroboration.qualify_source_answer(
        source.PublicCase.model_validate(CASE),
        reviews=(one[0] if one else None, two[0] if two else None),
        assessments=[item[1] for item in valid],
        guarded=captured,
        timeout=missing,
    )


def test_whole_source_answer_can_stand_without_a_captured_proposal():
    value = source_answer(review(1, answer="no"), review(2, answer="no"))
    assert (value["answer"], value["reason"]) == ("no", "source_consensus")
    assert value["public_sha256"] == io._digest(io._canonical(CASE))


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_one_whole_source_and_retained_exact_guard_cover_a_native_timeout(answer):
    timeout_proof = timeout()
    value = source_answer(
        review(1, answer=answer), captured=guarded(answer), missing=timeout_proof
    )
    assert (value["answer"], value["reason"]) == (answer, "one_source_and_bound_challenge")
    assert value["source_timeout_terminal_sha256"] == timeout_proof.terminal_sha256


def test_whole_review_and_guard_cannot_substitute_for_a_completed_disagreement():
    value = source_answer(
        review(1), review(2, answer="no"), captured=guarded(), missing=timeout(3)
    )
    assert value["answer"] == "abstain" and value["source_classification"] == "split"


def test_one_source_cannot_fill_a_scope_failure_or_recover_an_adverse_guard():
    good = review(1)
    assert source_answer(good, captured=guarded())["answer"] == "abstain"
    assert source_answer(
        review(1, scope="conditional_subanswer"), captured=guarded(), missing=timeout()
    )["answer"] == "abstain"
    assert source_answer(
        good, captured=guarded(issue=True), missing=timeout()
    )["reason"] == "guarded_answer_unconfirmed"
    assert source_answer(
        good, captured=guarded("no"), missing=timeout()
    )["reason"] == "guarded_answer_unconfirmed"


def test_only_an_exact_response_free_source_timeout_qualifies_for_fallback():
    for failure in (timeout(event="item.completed"), timeout(error="invalid source reply")):
        assert source_answer(
            review(1), captured=guarded(), missing=failure
        )["reason"] == "source_failure_unqualified"
    for foreign in (timeout(1), timeout(scenario="I was suspended.")):
        with pytest.raises(ValueError, match="distinct source review"):
            source_answer(review(1), captured=guarded(), missing=foreign)
    proof = timeout()
    with pytest.raises(ValueError, match="terminal pin"):
        source_answer(
            review(1), captured=guarded(), missing=replace(proof, event_bytes=b"")
        )


def test_a_rehashed_challenge_for_another_parent_cannot_confirm_the_guard():
    old = guarded()
    opposite = guarded("no")
    swapped = replace(
        old,
        challenge_request=opposite.challenge_request,
        challenge_reply=opposite.challenge_reply,
        challenge_receipt=opposite.challenge_receipt,
    )
    with pytest.raises(ValueError, match="exact guarded proposal"):
        source_answer(review(1), captured=swapped, missing=timeout())
