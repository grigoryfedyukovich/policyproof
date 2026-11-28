from dataclasses import replace
from datetime import date

import pytest

from bench import answer_specific_dated_rule_recovery as dated
from bench import answer_specific_experiment_io as io
from bench import answer_specific_source_audit as source
from bench import portfolio_acquisition_policy as policy
from bench import portfolio_evidence_acquisition as acquisition
from bench.answer_specific_record_answer import DatedSourceText
from bench.roadmap_full_inputs import canonical, digest
from tests.test_portfolio_evidence_acquisition import COMPACT, DAY, PUBLIC, RULE, capture, rule


def target(public=PUBLIC, *, record_key=None):
    return policy.Target(
        digest(canonical(public)),
        policy.ScopeKey("tax office", "email refund", "GB", "workplace refund"),
        DAY,
        record_key,
    )


def test_one_ranked_lookup_preserves_exact_scope_and_cutoff():
    fixed, _ = capture(source.prepare_source_review(PUBLIC), cites=[("question", "refund")])
    case = target()
    unrelated = replace(case.scope, action="submit a complaint")
    valid = policy.RuleEntry(
        case.scope, dated.RuleCandidate(rule().rule, "contact_channel", frozenset({"email"}))
    )
    late = policy.RuleEntry(
        case.scope,
        dated.RuleCandidate(
            rule("Email is required for the refund.", published=date(2021, 10, 13)).rule,
            "contact_channel",
        ),
    )
    catalogue = (replace(valid, scope=unrelated), late, valid)
    choice = policy.choose(fixed, COMPACT, case, catalogue)
    assert choice.addition == acquisition.AddedRule(DAY, valid.candidate.rule)
    assert choice.ledger()["lookups"] == choice.ledger()["matches"] == 1
    assert (
        policy.choose(fixed, COMPACT, case, catalogue[:2]).reason == "no_applicable_ranked_clause"
    )
    assert policy.choose(fixed, COMPACT | {"answer": "yes"}, case, catalogue).lookups == 0
    with pytest.raises(ValueError, match="original case"):
        policy.choose(fixed, COMPACT, replace(case, public_sha256="0" * 64), catalogue)


def test_record_join_holds_for_ambiguity_and_supports_only_exact_identity():
    rule_text = "A clerk cannot submit a refund by email when the account is closed."
    public = {**PUBLIC, "policy_text": rule_text}
    fixed, _ = capture(
        source.prepare_source_review(public),
        basis="missing_fact",
        cites=[("question", "refund"), ("policy_text", rule_text)],
    )
    case = target(public, record_key="account-124:closure")
    text = "The account is closed."
    raw = text.encode()
    record = policy.RecordEntry(
        case.scope,
        "account-124:closure",
        DAY,
        DatedSourceText("issuer/account-124", DAY, raw, digest(raw), ((0, len(text)),)),
    )
    catalogue = (
        replace(record, record_key="account-125:closure"),
        replace(record, observed_on=date(2021, 10, 11)),
        replace(record, source=replace(record.source, document_date=date(2021, 10, 13))),
        record,
    )
    assert policy.choose(fixed, COMPACT, case, catalogue[:3]).reason == "record_unavailable"
    choice = policy.choose(fixed, COMPACT, case, catalogue)
    assert choice.reason == "selected_exact_record"
    assert isinstance(choice.addition, acquisition.ReportedFact)
    assert (
        policy.choose(fixed, COMPACT, case, catalogue + (record,)).reason
        == "record_identity_ambiguous"
    )
    assert (
        policy.choose(fixed, COMPACT, replace(case, record_key=None), catalogue).action
        == "clarify_fact"
    )

    plan = acquisition.prepare(fixed, choice.addition)
    assert plan is not None
    cites = [("policy_text", rule_text), ("scenario", text)]
    follow, _ = capture(plan.request, answer="no", basis="decisive", cites=cites)
    scope_request = acquisition.prepare_scope_review(fixed, choice.addition, follow)
    assert scope_request is not None
    independent, _ = capture(scope_request, answer="no", basis="decisive", cites=cites)
    result = acquisition.evaluate(fixed, COMPACT, choice.addition, follow, scope_review=independent)
    assert result["added_evidence_answer"] == "no"
    assert result["scope_review_receipt"] == independent.trusted_receipt

    disagree, _ = capture(scope_request, basis="missing_fact", cites=[("policy_text", rule_text)])
    held = acquisition.evaluate(fixed, COMPACT, choice.addition, follow, scope_review=disagree)
    assert held["reason"] == "scope_review_disagreed"


def test_pending_case_closes_with_all_arms_and_refuses_later_first_reply(tmp_path):
    fixed, _ = capture(source.prepare_source_review(PUBLIC), cites=[("question", "refund")])
    addition = rule()
    spec = {"compact": COMPACT}
    ledger = {"action": "lookup_rule", "lookups": 1}
    out = tmp_path / "run"
    acquisition.run("prepare", spec, fixed, addition, out, None, selection=ledger)
    acquisition.run("close", spec, fixed, addition, out, None, selection=ledger)
    acquisition.run("close", spec, fixed, addition, out, None, selection=ledger)
    result = source.qa._strict((out / "result.json").read_bytes())
    assert result["terminal"] == "incomplete_reviews"
    assert result["arm_answers"] == {
        "compact": "abstain",
        "routing_read": "abstain",
        "direct_augmented": None,
        "verified_augmented": "abstain",
    }
    plan = acquisition.prepare(fixed, addition)
    assert plan is not None
    followup, _ = capture(
        plan.request,
        answer="yes",
        basis="decisive",
        cites=[("question", "refund"), ("policy_text", RULE)],
    )
    (tmp_path / "req.json").write_bytes(followup.request_bytes)
    (tmp_path / "raw.json").write_bytes(followup.raw_reply)
    (tmp_path / "receipt.json").write_bytes(io._canonical(followup.trusted_receipt))
    reviews = tmp_path / "reviews.json"
    reviews.write_bytes(
        canonical(
            {
                "followup": {"request": "req.json", "reply": "raw.json", "receipt": "receipt.json"},
            }
        )
    )
    with pytest.raises(ValueError, match="closed acquisition"):
        acquisition.run("evaluate", spec, fixed, addition, out, reviews, selection=ledger)
    assert not (out / "followup-receipt.json").exists()
