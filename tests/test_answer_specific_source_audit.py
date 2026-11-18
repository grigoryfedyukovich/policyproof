from dataclasses import replace

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_review as legacy
from bench.answer_specific_source_audit import (
    SOURCE_REVIEW_PROTOCOL,
    ScopeAssessment,
    SourceAuditCase,
    SourceReviewCapture,
    score_source_audit,
)

PUBLIC = legacy.PublicCase(
    id="applicant",
    policy_text="A registered resident may use the online application portal.",
    question="Can I apply online today?",
    scenario="I am a resident.",
)


def captured(index, answer="yes", *, public=PUBLIC, evidence_ids=("c001", "c002", "c003")):
    case = {**public.model_dump(), "id": "c-" + f"{index:024x}"}
    request = io._canonical(
        {
            "public": case,
            "citation_catalog": legacy._catalog(case),
            "protocol": SOURCE_REVIEW_PROTOCOL,
            "stage": "source-adjudication",
        }
    )
    reply = io._canonical(
        {
            "answer": answer,
            "basis": "missing_fact" if answer == "abstain" else "decisive",
            "yes_means": "There is an online application route for registered residents.",
            "reason": "The policy gives the route, and the scenario only reports residency.",
            "evidence_ids": evidence_ids,
        }
    )
    return SourceReviewCapture(request, reply, io._capture_receipt(io._digest(request), reply))


def assessment(capture, scope, evidence_ids=("c002", "c003")):
    return ScopeAssessment(
        request_sha256=capture.trusted_receipt["request_sha256"],
        raw_sha256=capture.trusted_receipt["raw_sha256"],
        scope=scope,
        evidence_ids=evidence_ids,
        reason="Evaluator assessment of the cited rule and premise.",
    )


def score(reviews, assessments, *, public=PUBLIC, **kwargs):
    result = score_source_audit(
        [SourceAuditCase(public, "test", {"direct": "abstain"}, reviews, **kwargs)],
        assessments,
        expected_case_ids=(public.id,),
        collection_closed=True,
    )
    return result["cases"][public.id]


def test_shared_conditional_answer_is_not_a_missed_binary():
    replies = captured(1), captured(2)
    result = score(replies, [assessment(r, "conditional_subanswer") for r in replies])
    assert result["classification"] == "conditional_only"
    assert result["arm_metrics"] == {"direct": "unadjudicated"}
    assert len(result["conditional_subanswers"]) == 2
    assert result["conditional_subanswers"][0]["yes_means"] == (
        "There is an online application route for registered residents."
    )


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_agreed_full_question_binary_is_scored(answer):
    public = replace_public("Does the policy provide an online application route?")
    replies = captured(1, answer, public=public), captured(2, answer, public=public)
    result = score(replies, [assessment(r, "full_question") for r in replies], public=public)
    assert result["classification"] == answer
    assert result["arm_metrics"] == {"direct": "missed_binary"}


def replace_public(question):
    return PUBLIC.model_copy(update={"question": question})


def test_missing_or_disputed_scope_cannot_qualify_binary():
    first, second = captured(1), captured(2)
    full = assessment(first, "full_question")
    assert score((first, second), [full])["classification"] == "scope_unresolved"
    mixed = score((first, second), [full, assessment(second, "conditional_subanswer")])
    assert mixed["classification"] == "scope_unresolved"
    assert len(mixed["conditional_subanswers"]) == 1


def test_abstentions_disagreement_and_failed_slot_stay_distinct():
    first, second = captured(1, "abstain"), captured(2, "abstain")
    records = [assessment(r, "full_question") for r in (first, second)]
    result = score((first, second), records)
    assert result["arm_metrics"] == {"direct": "justified_abstention"}
    assert score((first, captured(3, "no")), [records[0]])["classification"] == "split"
    assert score((first, None), [records[0]])["classification"] == "failure"


def test_review_binding_rejects_foreign_target_or_reused_capture():
    first, second = captured(1), captured(2, public=replace_public("Can my brother apply?"))
    with pytest.raises(ValueError, match="changed the original question"):
        score((first, second), [])
    with pytest.raises(ValueError, match="distinct captures"):
        score((first, first), [])
    with pytest.raises(ValueError, match="does not bind"):
        score((first, replace(second, trusted_receipt=first.trusted_receipt)), [])


def test_scope_binding_requires_the_exact_reply_and_its_own_citations():
    first, second = captured(1, evidence_ids=("c003",)), captured(2)
    with pytest.raises(ValueError, match="citations from the first response"):
        score((first, second), [assessment(first, "full_question", ("c002",))])
    swapped = assessment(first, "full_question", ("c003",)).model_copy(
        update={"raw_sha256": "f" * 64},
    )
    with pytest.raises(ValueError, match="different first response bytes"):
        score((first, second), [swapped])
    with pytest.raises(ValueError, match="no enrolled first response"):
        score((first, second), [assessment(captured(3), "full_question")])
