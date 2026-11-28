from dataclasses import replace
from datetime import timedelta

import pytest

from bench import answer_specific_dated_rule_recovery as dated
from bench import answer_specific_source_audit as source
from bench import portfolio_acquisition_policy as policy
from bench import portfolio_acquisition_scope as scope
from bench.roadmap_full_inputs import canonical, digest
from tests.test_portfolio_evidence_acquisition import COMPACT, DAY, PUBLIC, RULE, capture, rule


def fixture():
    public = PUBLIC
    op = scope.Operation("submit by email", "workplace refund request", "permitted submission")
    key = policy.ScopeKey("payroll", "contact_channel", "GB", "refund requests")
    target = policy.Target(digest(canonical(public)), key, DAY)
    review = scope.TargetReview(target.public_sha256, op, public["question"])
    fixed, _ = capture(source.prepare_source_review(public), cites=[("question", "refund")])
    return public, target, review, fixed


def clause(target, reviewed_target, text, *, operation=None, relation="governs", quote=None):
    entry = policy.RuleEntry(
        target.scope, dated.RuleCandidate(rule(text).rule, "contact_channel", frozenset({"email"}))
    )
    return entry, scope.ClauseReview(
        scope.target_pin(target, reviewed_target),
        scope.clause_pin(entry),
        operation or reviewed_target.operation,
        relation,
        quote or text,
        "Author-reviewed evidence for this operation control.",
    )


def test_reviewed_operation_admission_retains_full_clause_with_conditions():
    _, target, reviewed, fixed = fixture()
    text = RULE + " This applies only when the account is open."
    good, approval = clause(target, reviewed, text, quote=RULE)
    # Same channel, topic, action and outcome, but a different object.
    wrong, misclassified = clause(
        target,
        reviewed,
        "The clerk can submit a complaint about this refund request by email.",
        operation=replace(reviewed.operation, object="complaint"),
    )
    result = scope.choose(
        fixed, COMPACT, target, reviewed, (wrong, good), (misclassified, approval)
    )
    assert result.addition is not None
    assert result.addition.rule.source.text.decode() == text
    assert result.reason == "ranked_after_reviewed_operation_match"


def test_related_and_missing_coverage_are_distinct_and_do_not_generate_additions():
    public, target, reviewed, fixed = fixture()
    candidate, reading = clause(target, reviewed, "Email contact is available.", relation="related")
    result = scope.review_coverage(public, target, reviewed, (candidate,), (reading,))
    assert result.state == "related_only"
    assert not result.eligible
    assert scope.choose(fixed, COMPACT, target, reviewed, (candidate,), (reading,)).addition is None
    assert scope.review_coverage(public, target, reviewed, (), ()).state == "no_applicable_entry"
    assert (
        scope.review_coverage(public, target, reviewed, (candidate,), ()).state == "review_needed"
    )
    out = replace(reading, relation="outside")
    assert (
        scope.review_coverage(public, target, reviewed, (candidate,), (out,)).state
        == "no_applicable_entry"
    )


def test_clauses_for_a_different_action_or_requested_outcome_remain_related():
    public, target, review, _ = fixture()
    for changed in (
        replace(review.operation, action="pay by email"),
        replace(review.operation, outcome="refund eligibility"),
    ):
        candidate, reading = clause(target, review, RULE, operation=changed)
        evidence = scope.review_coverage(public, target, review, (candidate,), (reading,))
        assert evidence.state == "related_only"
        assert not evidence.eligible


def test_target_source_window_and_quote_bindings():
    public, target, reviewed, _ = fixture()
    entry, reading = clause(target, reviewed, RULE)
    for tampered in (
        replace(reading, rule_quote="Invented words"),
        replace(reading, target_sha256="0" * 64),
    ):
        with pytest.raises(ValueError, match="ground"):
            scope.review_coverage(public, target, reviewed, (entry,), (tampered,))
    with pytest.raises(ValueError, match="exact original"):
        scope.review_coverage(
            public | {"scenario": "Different"}, target, reviewed, (entry,), (reading,)
        )
    with pytest.raises(ValueError, match="unbound"):
        scope.review_coverage(
            public, target, reviewed, (entry,), (replace(reading, clause_sha256="0" * 64),)
        )
    expiry = replace(entry.candidate.rule, effective_until=DAY + timedelta(days=1))
    expiring = replace(entry, candidate=replace(entry.candidate, rule=expiry))
    later = replace(target, operative_on=DAY + timedelta(days=1))
    pinned_expiry = replace(
        reading,
        clause_sha256=scope.clause_pin(expiring),
        target_sha256=scope.target_pin(later, reviewed),
    )
    assert (
        scope.review_coverage(public, later, reviewed, (expiring,), (pinned_expiry,)).state
        == "no_applicable_entry"
    )
