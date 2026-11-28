from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from bench import answer_specific_source_audit as source
from bench import portfolio_acquisition_event as events
from bench import portfolio_acquisition_policy as policy
from bench import portfolio_acquisition_scope as scope
from bench import portfolio_evidence_acquisition as acquisition
from bench.answer_specific_record_answer import DatedSourceText
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes
from tests.test_portfolio_evidence_acquisition import capture

DEADLINE = date(2025, 1, 31)
CUTOFF = date(2025, 3, 10)
END = date(2024, 3, 31)
PUBLIC = {
    "id": "c-000000000000000000000011",
    "question": "Was charity 123's annual return received by 31 January 2025?",
    "scenario": "The account statement covers the period ending 31 March 2024. Its annual return receipt is not reported.",
    "policy_text": "The filing rule allows ten months after the end of the reporting period.",
}
COMPACT = {"answer": "abstain"}
IDENTITY = events.EventIdentity("123", "annual return", END)
SCOPE = policy.ScopeKey("registry", "receive", "England and Wales", "charity statements")


def record(day: date, *, edition: date = CUTOFF) -> events.EventRecord:
    text = f"The annual return was received on {day.isoformat()}.\nThe page is public."
    start = text.index(day.isoformat())
    return events.EventRecord(
        SCOPE,
        IDENTITY,
        day,
        DatedSourceText(
            "publisher/event", edition, text.encode(), digest(text.encode()), ((0, len(text)),)
        ),
        (start, start + 10),
    )


def inputs(public=PUBLIC, *, outcome="by 31 January 2025"):
    fixed, _ = capture(
        source.prepare_source_review(public),
        basis="missing_fact",
        cites=[("question", "annual return"), ("policy_text", "filing rule")],
    )
    target = events.DeadlineTarget(SCOPE, IDENTITY, DEADLINE, CUTOFF)
    review = scope.TargetReview(
        digest(canonical(public)),
        scope.Operation("receive", "annual return for charity 123", outcome),
        public["question"],
    )
    return fixed, target, review


def admit(target, review, **changes):
    values = {
        "target_sha256": digest(canonical(target.pin(review))),
        "answer_kind": "event_on_or_before",
        "fact_role": "decides_answer",
        "entity_quote": "charity 123",
        "document_quote": "annual return",
        "period_quote": "31 March 2024",
        "deadline_rule_quote": "ten months after the end of the reporting period",
        "deadline_basis": "The ten-month rule applied to the March 2024 period end gives January 31.",
    }
    return events.EventAdmission(**(values | changes))


def select(fixed, target, review, catalogue):
    return events.choose(fixed, COMPACT, target, review, catalogue, admission=admit(target, review))


@pytest.mark.parametrize(
    "relative_days, expected",
    [(-1, "yes"), (0, "yes"), (1, "no")],
)
def test_receipt_predicate_keeps_late_events_and_uses_inclusive_deadline(relative_days, expected):
    fixed, target, review = inputs()
    entry = record(DEADLINE + timedelta(days=relative_days))
    choice = select(fixed, target, review, (entry,))
    assert choice.expected == expected
    assert choice.record_pin["document_date"] == CUTOFF.isoformat()
    assert choice.record_pin["event_on"] == entry.event_on.isoformat()
    plan = acquisition.prepare(fixed, choice.addition)
    assert plan is not None
    assert plan.request["public"]["scenario"].startswith(PUBLIC["scenario"])
    assert b"event_predicate_answer" not in canonical(plan.request)


def test_evidence_date_identity_and_ambiguity_are_independent():
    fixed, target, review = inputs()
    early = record(DEADLINE - timedelta(days=1))
    wrong = (
        replace(early, identity=replace(IDENTITY, entity_id="124")),
        replace(early, identity=replace(IDENTITY, document_type="Accounts and TAR")),
        replace(early, identity=replace(IDENTITY, period_end=END - timedelta(days=1))),
        replace(early, scope=replace(SCOPE, jurisdiction="Scotland")),
        record(DEADLINE, edition=CUTOFF + timedelta(days=1)),
    )
    absent = select(fixed, target, review, wrong)
    assert absent.reason == "record_unavailable" and absent.expected is None
    assert select(fixed, target, review, (*wrong, early)).expected == "yes"
    assert (
        select(fixed, target, review, (early, record(DEADLINE + timedelta(days=1)))).reason
        == "record_identity_ambiguous"
    )
    assert (
        select(
            fixed,
            replace(target, evidence_cutoff=CUTOFF - timedelta(days=1)),
            review,
            (early,),
        ).addition
        is None
    )
    # An authenticated early receipt can answer a deadline later than the evidence cutoff.
    same_day = record(DEADLINE - timedelta(days=1), edition=DEADLINE - timedelta(days=1))
    assert (
        select(
            fixed, replace(target, evidence_cutoff=same_day.event_on), review, (same_day,)
        ).expected
        == "yes"
    )


def test_event_date_inside_exact_source_span_is_required():
    good = record(DEADLINE)
    with pytest.raises(ValueError, match="pinned ISO date span"):
        replace(good, event_on=DEADLINE + timedelta(days=1))
    with pytest.raises(ValueError, match="no later"):
        replace(good, source=replace(good.source, document_date=DEADLINE - timedelta(days=1)))
    with pytest.raises(ValueError, match="SHA-256"):
        replace(good, source=replace(good.source, text=b"stale witness"))


def test_release_requires_the_actual_event_date_and_correct_polarity():
    fixed, target, review = inputs()
    choice = select(fixed, target, review, (record(DEADLINE),))
    plan = acquisition.prepare(fixed, choice.addition)
    assert plan is not None
    policy_cite = ("policy_text", "filing rule")
    wrong, _ = capture(
        plan.request,
        answer="no",
        basis="decisive",
        cites=[policy_cite, ("scenario", DEADLINE.isoformat())],
    )
    rejected = events._check_result(fixed, COMPACT, choice, wrong, None)
    assert rejected["reason"] == "event_predicate_disagreed"
    assert rejected["added_evidence_answer"] is None

    for quote, expected in (
        ("page is public", "event_date_uncited"),
        (DEADLINE.isoformat(), "recovered_with_reported_fact"),
    ):
        cites = [policy_cite, ("scenario", quote)]
        followup, _ = capture(plan.request, answer="yes", basis="decisive", cites=cites)
        pending = events._check_result(fixed, COMPACT, choice, followup, None)
        assert pending["reason"] == "full_question_review_required"
        request = acquisition.prepare_scope_review(fixed, choice.addition, followup)
        independent, _ = capture(request, answer="yes", basis="decisive", cites=cites)
        result = events._check_result(fixed, COMPACT, choice, followup, independent)
        assert result["reason"] == expected
        assert result["added_evidence_answer"] == ("yes" if quote == DEADLINE.isoformat() else None)


def save(root: Path, name: str, review: source.SourceReviewCapture):
    fields = {
        "request": review.request_bytes,
        "reply": review.raw_reply,
        "receipt": canonical(review.trusted_receipt),
    }
    paths = {key: f"{name}-{key}.json" for key in fields}
    for key, data in fields.items():
        seal_bytes(root / paths[key], data)
    return paths


def test_deadline_and_cutoff_bind_the_request_and_close_is_resumable(tmp_path):
    fixed, target, review = inputs()
    entry = record(DEADLINE + timedelta(days=1))
    choice = select(fixed, target, review, (entry,))
    spec = {"compact": COMPACT}
    out = tmp_path / "out"
    events.run("prepare", spec, fixed, choice, out, None)
    plan = read(out / "followup-request.json")
    cites = [("policy_text", "filing rule"), ("scenario", entry.event_on.isoformat())]
    followup, _ = capture(plan, answer="no", basis="decisive", cites=cites)
    paths = {"followup": save(tmp_path, "follow", followup)}
    seal(tmp_path / "followup.json", paths)
    pending = events.run("evaluate", spec, fixed, choice, out, tmp_path / "followup.json")
    assert pending["reason"] == "full_question_review_required"
    request = read(out / "scope-review-request.json")
    independent, _ = capture(request, answer="no", basis="decisive", cites=cites)
    paths["scope_review"] = save(tmp_path, "scope", independent)
    seal(tmp_path / "reviews.json", paths)
    result = events.run("evaluate", spec, fixed, choice, out, tmp_path / "reviews.json")
    assert result["added_evidence_answer"] == "no"
    assert events.run("evaluate", spec, fixed, choice, out, tmp_path / "reviews.json") == result
    for variant in (
        replace(target, deadline_on=entry.event_on),
        replace(target, evidence_cutoff=CUTOFF + timedelta(days=1)),
    ):
        stale = events.choose(
            fixed, COMPACT, variant, review, (entry,), admission=admit(target, review)
        )
        assert stale.reason == "event_admission_target_mismatch" and stale.addition is None
        other = select(fixed, variant, review, (entry,))
        assert other.addition.record_id != choice.addition.record_id
        with pytest.raises(ValueError, match="frozen registration"):
            events.run("evaluate", spec, fixed, other, out, tmp_path / "reviews.json")


@pytest.mark.parametrize(
    "changes, reason",
    [
        ({"entity_quote": None}, "event_admission_anchors_missing"),
        ({"entity_quote": "charity 1234"}, "event_case_anchor_unverified"),
        ({"entity_quote": "account statement"}, "event_entity_unbound"),
        ({"document_quote": "account statement"}, "event_document_unbound"),
        ({"period_quote": "31 January 2025"}, "event_period_unbound"),
        ({"deadline_rule_quote": "three months"}, "event_deadline_rule_unverified"),
        ({"fact_role": "intermediate"}, "event_fact_not_decisive"),
        ({"answer_kind": "other_binary"}, "event_answer_kind_unsupported"),
    ],
)
def test_event_admission_holds_before_preparing_followup(changes, reason):
    fixed, target, review = inputs()
    choice = events.choose(
        fixed,
        COMPACT,
        target,
        review,
        (record(DEADLINE),),
        admission=admit(target, review, **changes),
    )
    assert choice.reason == reason and choice.addition is None and choice.matches == 0


def test_correct_entity_cannot_turn_penalty_question_into_receipt_question(tmp_path):
    public = PUBLIC | {"question": "How much is charity 123's penalty for a late annual return?"}
    fixed, target, review = inputs(public, outcome="amount due")
    catalogue = (record(DEADLINE),)
    missing = events.choose(fixed, COMPACT, target, review, catalogue)
    assert missing.reason == "event_admission_required"
    choice = events.choose(
        fixed,
        COMPACT,
        target,
        review,
        catalogue,
        admission=admit(target, review, answer_kind="penalty", fact_role="intermediate"),
    )
    events.run("prepare", {"compact": COMPACT}, fixed, choice, tmp_path, None)
    result = events.run("evaluate", {"compact": COMPACT}, fixed, choice, tmp_path, None)
    assert result["reason"] == "event_answer_kind_unsupported"
    assert result["added_evidence_answer"] is None
    assert not (tmp_path / "followup-request.json").exists()


def test_case_alias_needs_pinned_matching_mapping():
    public = PUBLIC | {"question": PUBLIC["question"].replace("charity 123", "Example Trust")}
    fixed, target, review = inputs(public)
    excerpt = "Example Trust has registered charity number 123."
    mapping = events.EntityMapping("registry/123", "2025-03-01", digest(excerpt.encode()), excerpt)
    for evidence, reason in (
        (None, "event_entity_unbound"),
        (replace(mapping, source_date="2025-03-11"), "event_entity_unbound"),
        (replace(mapping, excerpt=excerpt.replace("123", "1234")), "event_entity_unbound"),
        (mapping, "selected_exact_dated_event"),
    ):
        choice = events.choose(
            fixed,
            COMPACT,
            target,
            review,
            (record(DEADLINE),),
            admission=admit(target, review, entity_quote="Example Trust", entity_mapping=evidence),
        )
        assert choice.reason == reason
