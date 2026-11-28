from datetime import date

import pytest

from bench import answer_specific_dated_rule_recovery as dated
from bench import answer_specific_experiment_io as io
from bench import answer_specific_source_audit as source
from bench import portfolio_evidence_acquisition as acquisition
from bench.answer_specific_record_answer import DatedPolicyText, DatedSourceText

DAY = date(2021, 10, 12)
PUBLIC = {
    "id": "c-000000000000000000000001",
    "question": "Can the payroll clerk submit the refund request by email?",
    "scenario": "The clerk is seeking a refund for a workplace payment.",
    "policy_text": "A clerk may request a refund for a workplace payment.",
}
RULE = "The clerk can submit this refund request by email."
COMPACT = {
    "answer": "abstain",
    "rationale": "The policy gives a refund route. The submission channel is unknown.",
    "gap": "Whether email is permitted.",
}


def capture(request, *, answer="abstain", basis="missing_rule", cites):
    catalog = request["citation_catalog"]
    ids = [
        item["citation_id"]
        for field, fragment in cites
        for item in [
            next(row for row in catalog if row["source"] == field and fragment in row["quote"])
        ]
    ]
    raw = io._canonical(
        {
            "answer": answer,
            "basis": basis,
            "yes_means": request["public"]["question"],
            "reason": "Fixture review of the fixed question.",
            "evidence_ids": ids,
        }
    )
    wire = io._canonical(request)
    return source.SourceReviewCapture(wire, raw, io._capture_receipt(io._digest(wire), raw)), ids


def assessment(captured, ids, scope="full_question"):
    return source.ScopeAssessment(
        **{key: captured.trusted_receipt[key] for key in ("request_sha256", "raw_sha256")},
        scope=scope,
        evidence_ids=tuple(ids),
        reason="Fixture scope reviewer.",
    )


def rule(text=RULE, *, published=DAY):
    raw = text.encode()
    return acquisition.AddedRule(
        DAY,
        DatedPolicyText(
            DatedSourceText(
                "dated-refund-guide", published, raw, io._digest(raw), ((0, len(text)),)
            ),
            published,
        ),
    )


def test_pinned_source_addition_needs_new_clause_and_full_question_review():
    fixed, _ = capture(source.prepare_source_review(PUBLIC), cites=[("question", "refund")])
    addition = rule()
    plan = acquisition.prepare(fixed, addition)
    assert plan is not None
    assert "compact" not in plan.request
    for field in ("question", "scenario"):
        assert plan.request["public"][field] == PUBLIC[field]
    assert plan.request["public"]["policy_text"].startswith(PUBLIC["policy_text"])
    yes, ids = capture(
        plan.request,
        answer="yes",
        basis="decisive",
        cites=[("question", "refund"), ("policy_text", RULE)],
    )
    pending = acquisition.evaluate(fixed, COMPACT, addition, yes)
    assert pending["reason"] == "full_question_review_required"
    result = acquisition.evaluate(fixed, COMPACT, addition, yes, assessment(yes, ids))
    assert result["fixed_evidence_answer"] == "abstain"
    assert result["added_evidence_answer"] == "yes"
    assert result["outcome"] == "binary_after_added_evidence"
    assert result["compact"] == COMPACT

    wrong, ids = capture(
        plan.request,
        answer="yes",
        basis="decisive",
        cites=[("question", "refund"), ("policy_text", PUBLIC["policy_text"])],
    )
    result = acquisition.evaluate(fixed, COMPACT, addition, wrong, assessment(wrong, ids))
    assert result["added_evidence_answer"] is None
    assert result["reason"] == "new_rule_citation_missing"
    assert acquisition.prepare(fixed, rule(PUBLIC["policy_text"])) is None
    with pytest.raises(ValueError, match="published after"):
        acquisition.prepare(fixed, rule(published=date(2021, 10, 13)))


def test_case_fact_addition_keeps_policy_and_requires_citation_of_the_report():
    policy = "A clerk cannot submit a refund by email when the account is closed."
    public = {**PUBLIC, "policy_text": policy}
    fixed, _ = capture(
        source.prepare_source_review(public),
        basis="missing_fact",
        cites=[("question", "refund"), ("policy_text", policy)],
    )
    report = acquisition.ReportedFact("case-report-1", "The account is closed.")
    plan = acquisition.prepare(fixed, report)
    assert plan is not None
    assert plan.request["public"]["policy_text"] == policy
    assert plan.request["public"]["scenario"].startswith(PUBLIC["scenario"])
    assert plan.request["public"]["question"] == PUBLIC["question"]
    no, ids = capture(
        plan.request,
        answer="no",
        basis="decisive",
        cites=[("policy_text", policy), ("scenario", report.text)],
    )
    result = acquisition.evaluate(fixed, COMPACT, report, no, assessment(no, ids))
    assert result["added_evidence_answer"] == "no"
    assert result["outcome"] == "binary_after_added_evidence"
    refused = acquisition.evaluate(fixed, COMPACT, report, no, assessment(no, ids[:1]))
    assert refused["reason"] == "new_fact_citation_missing"
    partial = acquisition.evaluate(
        fixed, COMPACT, report, no, assessment(no, ids, "conditional_subanswer")
    )
    assert partial["added_evidence_answer"] is None
    with pytest.raises(ValueError, match="reconstructed request"):
        acquisition.evaluate(
            fixed, COMPACT, acquisition.ReportedFact("different-report", report.text), no
        )
    assert acquisition.prepare(fixed, rule()) is None
    assert (
        acquisition.prepare(fixed, acquisition.ReportedFact("repeat", PUBLIC["scenario"])) is None
    )


def test_fixed_evidence_disagreement_remains_separate_from_added_evidence():
    fixed, _ = capture(
        source.prepare_source_review(PUBLIC),
        answer="no",
        basis="decisive",
        cites=[("question", "refund"), ("policy_text", "request a refund")],
    )
    original = COMPACT | {"answer": "yes"}
    result = acquisition.evaluate(fixed, original, rule())
    assert result["outcome"] == "fixed_evidence_disagreement"
    assert result["fixed_evidence_answer"] == "no"
    assert result["compact"] == original
    assert result["added_evidence_answer"] is None


def test_source_denial_still_requires_the_pinned_prohibition_review():
    prohibition = "The clerk may not submit a refund request by email."
    fixed, _ = capture(source.prepare_source_review(PUBLIC), cites=[("question", "refund")])
    addition = rule(prohibition)
    plan = acquisition.prepare(fixed, addition)
    assert plan is not None
    reply, ids = capture(
        plan.request,
        answer="no",
        basis="decisive",
        cites=[("question", "refund"), ("policy_text", prohibition)],
    )
    scope = assessment(reply, ids)
    pending = acquisition.evaluate(fixed, COMPACT, addition, reply, scope)
    assert pending["reason"] == "denial_review_required"
    assert pending["added_evidence_answer"] is None
    request = dated.prepare_denial_review(
        fixed, reply, operative_on=DAY, rule=addition.rule, scope=scope
    )
    assert request is not None
    (rule_id,) = request["eligible_rule_ids"]
    wire = io._canonical(request)
    raw = io._canonical(
        {
            "blocker": {
                "kind": "prohibition",
                "rule_id": rule_id,
                "rule_quote": prohibition,
                "fact_id": None,
                "fact_quote": None,
            },
            "reason": "The supplied rule directly prohibits the requested channel.",
        }
    )
    denial = source.SourceReviewCapture(wire, raw, io._capture_receipt(io._digest(wire), raw))
    result = acquisition.evaluate(fixed, COMPACT, addition, reply, scope, denial_review=denial)
    assert result["outcome"] == "binary_after_added_evidence"
    assert result["added_evidence_answer"] == "no"


def test_independent_scope_receipt_stays_bound_to_the_original_denial():
    from dataclasses import replace

    prohibition = "The clerk may not submit a refund request by email."
    fixed, _ = capture(source.prepare_source_review(PUBLIC), cites=[("question", "refund")])
    addition = rule(prohibition)
    plan = acquisition.prepare(fixed, addition)
    assert plan is not None
    cites = [("question", "refund"), ("policy_text", prohibition)]
    reply, _ = capture(plan.request, answer="no", basis="decisive", cites=cites)
    scope_request = acquisition.prepare_scope_review(fixed, addition, reply)
    assert scope_request is not None
    scope, _ = capture(scope_request, answer="no", basis="decisive", cites=cites)
    options = {"operative_on": DAY, "rule": addition.rule}
    denial_request = dated.prepare_denial_review(fixed, reply, **options, scope_review=scope)
    assert denial_request is not None
    pending = acquisition.evaluate(fixed, COMPACT, addition, reply, scope_review=scope)
    assert pending["reason"] == "denial_review_required"
    (rule_id,) = denial_request["eligible_rule_ids"]
    wire = io._canonical(denial_request)
    raw = io._canonical(
        {
            "blocker": {
                "kind": "prohibition",
                "rule_id": rule_id,
                "rule_quote": prohibition,
                "fact_id": None,
                "fact_quote": None,
            },
            "reason": "The source directly prohibits email.",
        }
    )
    denial = source.SourceReviewCapture(wire, raw, io._capture_receipt(io._digest(wire), raw))
    result = acquisition.evaluate(
        fixed, COMPACT, addition, reply, scope_review=scope, denial_review=denial
    )
    assert result["added_evidence_answer"] == "no"
    assert result["scope_review_receipt"] == scope.trusted_receipt
    assert result["denial_review_receipt"] == denial.trusted_receipt

    # Same parsed judgment, different first-response bytes and scope receipt.
    different_raw = scope.raw_reply + b"\n"
    different_scope = replace(
        scope,
        raw_reply=different_raw,
        trusted_receipt=io._capture_receipt(io._digest(scope.request_bytes), different_raw),
    )
    with pytest.raises(ValueError, match="denial review does not match"):
        acquisition.evaluate(
            fixed, COMPACT, addition, reply, scope_review=different_scope, denial_review=denial
        )
    with pytest.raises(ValueError, match="receipt"):
        acquisition.evaluate(
            fixed,
            COMPACT,
            addition,
            reply,
            scope_review=replace(scope, trusted_receipt=different_scope.trusted_receipt),
            denial_review=denial,
        )
    different_reply = replace(
        reply,
        raw_reply=reply.raw_reply + b"\n",
        trusted_receipt=io._capture_receipt(
            io._digest(reply.request_bytes), reply.raw_reply + b"\n"
        ),
    )
    with pytest.raises(ValueError, match="reconstructed request"):
        acquisition.evaluate(
            fixed, COMPACT, addition, different_reply, scope_review=scope, denial_review=denial
        )
    with pytest.raises(ValueError, match="reconstructed request"):
        acquisition.evaluate(
            fixed,
            COMPACT,
            replace(addition, operative_on=date(2021, 10, 13)),
            reply,
            scope_review=scope,
            denial_review=denial,
        )
