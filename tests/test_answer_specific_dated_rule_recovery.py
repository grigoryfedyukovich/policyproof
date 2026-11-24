"""Check one-shot new-rule recovery of a bound blind source abstention."""

from datetime import date

import pytest

from bench import answer_specific_dated_rule_recovery as recovery
from bench import answer_specific_denial_support as denial_support
from bench import answer_specific_experiment_io as io
from bench import answer_specific_record_answer as records
from bench import answer_specific_source_audit as source

DAY = date(2025, 7, 1)
PUBLIC = {
    "id": "c-" + "1" * 24,
    "question": "Can the club charge for searching its reservation records?",
    "scenario": "The club wants to charge me for a search of the records.",
    "policy_text": "Members may ask to inspect their reservation records.",
}
RULE = "The club must not charge members to search its reservation records."


def dated_rule(text=RULE, *, published=DAY, until=None):
    data = text.encode()
    return records.DatedPolicyText(
        records.DatedSourceText(
            "operative-rule", published, data, io._digest(data), ((0, len(text)),)
        ),
        DAY,
        until,
    )


def capture(request, *, answer="abstain", basis="missing_rule", use="base", rule_text=RULE):
    entries = request["citation_catalog"]
    question = next(row["citation_id"] for row in entries if row["source"] == "question")
    excerpt = next(
        row
        for row in entries
        if (rule_text in row["quote"]) == (use == "new") and row["source"] == "policy_text"
    )
    fields = {
        "answer": answer,
        "basis": basis,
        "yes_means": "The club is allowed to charge for the search described.",
        "reason": "The cited case and rule determine the disposition.",
        "evidence_ids": [question, excerpt["citation_id"]],
    }
    request_bytes, raw = io._canonical(request), io._canonical(fields)
    return source.SourceReviewCapture(
        request_bytes, raw, io._capture_receipt(io._digest(request_bytes), raw)
    )


def denial_capture(request, *, kind=None, quote=None):
    rule_id = request["eligible_rule_ids"][0]
    context = next(row for row in request["citation_catalog"] if row["source"] == "question")
    cited = next(row for row in request["citation_catalog"] if row["citation_id"] == rule_id)
    proof = None
    if kind is not None:
        proof = {
            "kind": kind,
            "rule_id": rule_id,
            "rule_quote": quote or cited["quote"],
            "fact_id": context["citation_id"] if kind == "failed_prerequisite" else None,
            "fact_quote": context["quote"] if kind == "failed_prerequisite" else None,
        }
    packet = io._canonical(request)
    reply = {"blocker": proof, "reason": "Authored test judgment."}
    if request["protocol"] == denial_support.COMBINED_PROTOCOL:
        reply.update(
            question_id=context["citation_id"],
            question_quote=context["quote"],
            yes_means="The applicant can file by email.",
        )
    raw = io._canonical(reply)
    return source.SourceReviewCapture(packet, raw, io._capture_receipt(io._digest(packet), raw))


def test_rule_recovery_preserves_the_literal_case_and_requires_new_rule():
    first = capture(source.prepare_source_review(PUBLIC))
    rule = dated_rule()
    plan = recovery.prepare_recovery(first, operative_on=DAY, rule=rule)
    for key in ("id", "question", "scenario"):
        assert plan.request["public"][key] == PUBLIC[key]
    followup = capture(plan.request, answer="no", basis="decisive", use="new")
    denial = recovery.prepare_denial_review(first, followup, operative_on=DAY, rule=rule)
    result = recovery.resolve_recovery(
        first,
        followup,
        operative_on=DAY,
        rule=rule,
        denial_review=denial_capture(denial, kind="prohibition"),
    )
    assert (result["first_answer"], result["answer"], result["reason"]) == (
        "abstain",
        "no",
        "recovered_with_new_rule",
    )
    weak = recovery.resolve_recovery(
        first, capture(plan.request, answer="no", basis="decisive"), operative_on=DAY, rule=rule
    )
    assert (weak["answer"], weak["reason"]) == ("abstain", "new_rule_citation_missing")
    with pytest.raises(ValueError, match="reconstructed request"):
        recovery.resolve_recovery(first, first, operative_on=DAY, rule=rule)


def test_private_case_fact_does_not_authorize_rule_lookup():
    capture_fact = capture(source.prepare_source_review(PUBLIC), basis="missing_fact")
    assert recovery.route_gap(capture_fact).action == "clarify_fact"
    assert recovery.prepare_recovery(capture_fact, operative_on=DAY, rule=dated_rule()) is None


def test_duplicate_expired_and_future_rules_do_not_qualify():
    first = capture(source.prepare_source_review(PUBLIC))
    assert (
        recovery.prepare_recovery(first, operative_on=DAY, rule=dated_rule(PUBLIC["policy_text"]))
        is None
    )
    with pytest.raises(ValueError, match="outside"):
        recovery.prepare_recovery(
            first, operative_on=date(2025, 7, 3), rule=dated_rule(until=date(2025, 7, 3))
        )
    with pytest.raises(ValueError, match="published after"):
        recovery.prepare_recovery(
            first, operative_on=DAY, rule=dated_rule(published=date(2025, 7, 3))
        )


@pytest.mark.parametrize(
    ("question", "role"),
    [
        ("Can we write to the agency about missing the tax payment deadline?", "contact_channel"),
        ("Can I pay by post?", "payment_channel"),
        ("Is sending a letter enough to set up an installment plan?", "arrangement_procedure"),
        ("Did the agency accept a payment arrangement?", "case_decision"),
        ("Can I reclaim VAT charged on this vehicle?", "substantive_rule"),
        ("Must we post a notice for employees?", "substantive_rule"),
    ],
)
def test_lookup_role_distinguishes_action_from_topic(question, role):
    assert recovery.lookup_role(question) == role


def test_rank_skips_duplicate_inoperative_and_wrong_role_excerpts():
    public = {
        **PUBLIC,
        "question": "Can we write a letter to the agency about payment?",
        "policy_text": "Write a letter to the agency for a previous payment receipt.",
    }
    first = capture(source.prepare_source_review(public))
    duplicate = recovery.RuleCandidate(dated_rule(public["policy_text"]), "contact_channel")
    expired = recovery.RuleCandidate(
        dated_rule("Write for general enquiries.", until=date(2025, 7, 2)), "contact_channel"
    )
    pay = recovery.RuleCandidate(
        dated_rule("Pay the agency by post if you prefer."), "payment_channel"
    )
    contact = recovery.RuleCandidate(
        dated_rule("The agency takes general enquiries by post."), "contact_channel"
    )
    ranked = recovery.rank_rule_candidates(
        first,
        operative_on=date(2025, 7, 3),
        candidates=(duplicate, expired, pay, contact, contact),
    )
    assert ranked == (contact,)


def test_contact_evidence_does_not_route_to_arrangement_or_actual_decision():
    contact = recovery.RuleCandidate(
        dated_rule("Write to the agency about general enquiries."), "contact_channel"
    )
    procedure = recovery.RuleCandidate(
        dated_rule("Call the agency to arrange instalments."), "arrangement_procedure"
    )
    first = capture(
        source.prepare_source_review(
            {**PUBLIC, "question": "Is sending a letter enough to arrange instalments?"}
        )
    )
    assert recovery.rank_rule_candidates(
        first, operative_on=DAY, candidates=(contact, procedure)
    ) == (procedure,)
    first = capture(
        source.prepare_source_review(
            {**PUBLIC, "question": "Did the agency approve our arrangement?"}
        )
    )
    assert (
        recovery.rank_rule_candidates(first, operative_on=DAY, candidates=(contact, procedure))
        == ()
    )


@pytest.mark.parametrize(
    ("question", "heading"),
    [
        ("Can I contact the office by post for help with my application?", "Post"),
        ("Can I write to the office about my application?", "Post"),
        ("Can I email my application rather than send it by post?", "E-mail"),
        ("Rather than post it, can I email my application?", "E-mail"),
        ("Can I telephone the office about my application?", "Phone"),
        ("Is live chat available for questions about my application?", "Webchat"),
        ("Can I use an online form to contact the office?", "Online forms"),
    ],
)
def test_requested_channel_outranks_lexical_similarity_within_role(question, heading):
    first = capture(source.prepare_source_review({**PUBLIC, "question": question}))
    wanted = recovery.RuleCandidate(
        dated_rule("The public service provides this channel for applicants."),
        "contact_channel",
        recovery.channel_labels(heading),
    )
    distractor = recovery.RuleCandidate(
        dated_rule(question + " Use this service to ask about other ways to make contact."),
        "contact_channel",
        recovery.channel_labels("Webchat" if heading != "Webchat" else "Phone"),
    )
    assert (
        recovery.rank_rule_candidates(first, operative_on=DAY, candidates=(distractor, wanted))[0]
        == wanted
    )


def test_written_request_can_select_email_and_channel_metadata_survives_deduplication():
    first = capture(
        source.prepare_source_review({**PUBLIC, "question": "Can I write to the office?"})
    )
    text = dated_rule("The office answers enquiries about applications.")
    chat = recovery.RuleCandidate(text, "contact_channel", recovery.channel_labels("Webchat"))
    email = recovery.RuleCandidate(text, "contact_channel", recovery.channel_labels("Email"))
    assert recovery.rank_rule_candidates(first, operative_on=DAY, candidates=(chat, email)) == (
        email,
    )
    assert recovery.channel_labels("E-mail") == {"email"}


def test_incidental_phone_mention_does_not_change_ranking_without_channel_metadata():
    first = capture(
        source.prepare_source_review(
            {**PUBLIC, "question": "Can I call in to make an oral argument on my appeal?"}
        )
    )
    governing_rule = recovery.RuleCandidate(
        dated_rule("An oral argument is unavailable on the appeal."), "contact_channel"
    )
    unrelated = recovery.RuleCandidate(
        dated_rule("When initially applying, please provide a telephone number and address."),
        "contact_channel",
    )
    assert (
        recovery.rank_rule_candidates(
            first, operative_on=DAY, candidates=(unrelated, governing_rule)
        )[0]
        == governing_rule
    )


def test_named_channel_without_matching_evidence_cannot_fall_back_to_another_channel():
    first = capture(
        source.prepare_source_review(
            {**PUBLIC, "question": "Can I email the office rather than send a letter by post?"}
        )
    )
    other_channels = (
        recovery.RuleCandidate(
            dated_rule("Contact the office by post about your application."),
            "contact_channel",
            recovery.channel_labels("Post"),
            channel_scope_complete=True,
        ),
        recovery.RuleCandidate(
            dated_rule("Use webchat to ask the office about email enquiries."),
            "contact_channel",
            recovery.channel_labels("Webchat"),
            channel_scope_complete=True,
        ),
    )
    assert recovery.rank_rule_candidates(first, operative_on=DAY, candidates=other_channels) == ()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Covered employers must post a notice for employees.", set()),
        ("The film is in post-production.", set()),
        ("The representative may serve a notice of penalty by certified mail.", {"postal"}),
        (
            "Make submissions through the World Wide Web unless DOT approved an e-mail exception.",
            {"web_form", "email"},
        ),
        (
            "Contact the Records Management Policy and Standards Team at rmstandards@nara.gov.",
            {"email"},
        ),
        ("Post", {"postal"}),
        ("Can I send a letter by post?", {"postal"}),
    ],
)
def test_channel_labels_distinguish_channels_from_workplace_notices(text, expected):
    assert recovery.channel_labels(text) == expected


def test_partial_channel_tags_keep_a_relevant_rule_eligible():
    first = capture(
        source.prepare_source_review(
            {**PUBLIC, "question": "Can the airline submit its annual report through the web form?"}
        )
    )
    rule = dated_rule(
        "The airline must submit its annual report through the World Wide Web unless DOT "
        "approves an email exception."
    )
    incomplete = recovery.RuleCandidate(rule, "contact_channel", frozenset({"email"}))
    complete = recovery.RuleCandidate(
        rule,
        "contact_channel",
        recovery.channel_labels(rule.source.text.decode()),
        channel_scope_complete=True,
    )
    for candidate in (incomplete, complete):
        assert recovery.rank_rule_candidates(first, operative_on=DAY, candidates=(candidate,)) == (
            candidate,
        )


def test_channel_scope_includes_a_rule_that_expressly_forbids_the_requested_channel():
    first = capture(
        source.prepare_source_review({**PUBLIC, "question": "Can I email my application?"})
    )
    policy = "Do not email your application. File it by certified mail."
    candidate = recovery.RuleCandidate(
        dated_rule(policy),
        "contact_channel",
        recovery.channel_labels(policy),
        channel_scope_complete=True,
    )
    assert recovery.rank_rule_candidates(first, operative_on=DAY, candidates=(candidate,)) == (
        candidate,
    )


def channel_followup(question, rule_text, answer, *, citation=None):
    first = capture(source.prepare_source_review({**PUBLIC, "question": question}))
    rule = dated_rule(rule_text)
    plan = recovery.prepare_recovery(first, operative_on=DAY, rule=rule)
    reply = capture(
        plan.request, answer=answer, basis="decisive", use="new", rule_text=citation or rule_text
    )
    return first, reply, rule


@pytest.mark.parametrize(
    ("question", "policy", "answer", "expected"),
    [
        (
            "Can I email the application?",
            "Use webchat to ask about email enquiries.",
            "no",
            "abstain",
        ),
        (
            "Can I email the application?",
            "Applications must include a contact email address.",
            "yes",
            "abstain",
        ),
        (
            "Can I file my application by email?",
            "Applicants may ask about application status by email.",
            "yes",
            "abstain",
        ),
        (
            "Can I file my appeal by email?",
            "The initial request must not be filed by email.",
            "no",
            "abstain",
        ),
        (
            "Can I give oral argument on my appeal by telephone?",
            "An appellant may request a status update by telephone.",
            "yes",
            "abstain",
        ),
        (
            "Can I write to file my appeal?",
            "You may write to ask for a copy of the initial decision.",
            "yes",
            "abstain",
        ),
        (
            "Can I pay the filing fee by check?",
            "You may pay the filing fee by check.",
            "yes",
            "yes",
        ),
        (
            "Can I set up an installment plan by telephone?",
            "You may arrange an installment plan by telephone.",
            "yes",
            "yes",
        ),
        (
            "Can I email the application?",
            "You may submit the application by email.",
            "yes",
            "yes",
        ),
        (
            "Can I email the application?",
            "Do not email your application. Apply by certified mail.",
            "no",
            "no",
        ),
        (
            "Can I email the annual report without an approved exception?",
            "Reports must be submitted through the World Wide Web unless DOT approves "
            "an exception to submit via paper copies, disks, or e-mail.",
            "no",
            "no",
        ),
    ],
)
def test_procedure_scope_is_required_before_release(question, policy, answer, expected):
    first, followup, rule = channel_followup(question, policy, answer)
    held = recovery.resolve_recovery(first, followup, operative_on=DAY, rule=rule)
    assert (held["answer"], held["reason"]) == ("abstain", "procedure_scope_required")
    scope = source.ScopeAssessment(
        request_sha256=followup.trusted_receipt["request_sha256"],
        raw_sha256=followup.trusted_receipt["raw_sha256"],
        scope="unresolved" if expected == "abstain" else "full_question",
        reason="The assessment compares the cited rule to the procedure and channel asked about.",
        evidence_ids=source.SourceReviewReply.model_validate_json(followup.raw_reply).evidence_ids,
    )
    result = recovery.resolve_recovery(first, followup, operative_on=DAY, rule=rule, scope=scope)
    if expected == "no":
        assert (result["answer"], result["reason"]) == ("abstain", "denial_review_required")
        return
    assert result["answer"] == expected
    assert result["reason"] == (
        "rule_scope_unconfirmed" if expected == "abstain" else "recovered_with_new_rule"
    )


def test_scope_cannot_use_a_passage_omitted_from_the_followup_citations():
    receipt = "Use webchat to ask about the status of your application."
    first, followup, rule = channel_followup(
        "Can I email my application?",
        receipt + "\n\nYou may submit applications by email.",
        "yes",
        citation=receipt,
    )
    plan = recovery.prepare_recovery(first, operative_on=DAY, rule=rule)
    operative_id = next(
        row["citation_id"]
        for row in plan.request["citation_catalog"]
        if "You may submit applications by email." in row["quote"] and receipt not in row["quote"]
    )
    assessment = source.ScopeAssessment(
        request_sha256=followup.trusted_receipt["request_sha256"],
        raw_sha256=followup.trusted_receipt["raw_sha256"],
        scope="full_question",
        reason="The separate filing provision is explicit.",
        evidence_ids=(operative_id,),
    )
    with pytest.raises(ValueError, match="citations from the first response"):
        recovery.resolve_recovery(first, followup, operative_on=DAY, rule=rule, scope=assessment)


def test_explicitly_exhaustive_restriction_can_be_released_with_bound_scope():
    first, followup, rule = channel_followup(
        "Can I email my application?",
        "Applications must be filed through the online portal. No other filing channel is allowed.",
        "no",
    )
    assessment = source.ScopeAssessment(
        request_sha256=followup.trusted_receipt["request_sha256"],
        raw_sha256=followup.trusted_receipt["raw_sha256"],
        scope="full_question",
        reason="The cited filing rule excludes all alternatives to the online portal.",
        evidence_ids=source.SourceReviewReply.model_validate_json(followup.raw_reply).evidence_ids,
    )
    held = recovery.resolve_recovery(first, followup, operative_on=DAY, rule=rule)
    assert (held["answer"], held["reason"]) == ("abstain", "procedure_scope_required")
    denial = recovery.prepare_denial_review(
        first, followup, operative_on=DAY, rule=rule, scope=assessment
    )
    accepted = recovery.resolve_recovery(
        first,
        followup,
        operative_on=DAY,
        rule=rule,
        scope=assessment,
        denial_review=denial_capture(denial, kind="exhaustive_rule"),
    )
    assert (accepted["answer"], accepted["reason"]) == ("no", "recovered_with_new_rule")
    assert accepted["scope_assessment"] == assessment.model_dump(mode="json")
    for receipt_key, failure in (
        ("request_sha256", "different follow-up request"),
        ("raw_sha256", "different first response bytes"),
    ):
        broken = assessment.model_copy(update={receipt_key: "0" * 64})
        with pytest.raises(ValueError, match=failure):
            recovery.resolve_recovery(first, followup, operative_on=DAY, rule=rule, scope=broken)
    for update in (
        {"scope": "unresolved"},
        {"evidence_ids": assessment.evidence_ids[:1]},
    ):
        insufficient = assessment.model_copy(update=update)
        result = recovery.resolve_recovery(
            first, followup, operative_on=DAY, rule=rule, scope=insufficient
        )
        assert (result["answer"], result["reason"]) == ("abstain", "rule_scope_unconfirmed")


def test_independent_scope_request_binds_both_replies_without_showing_the_candidate():
    policy = "Applications may be submitted by email."
    first, followup, rule = channel_followup("Can I email my application?", policy, "yes")
    request = recovery.prepare_scope_review(first, followup, operative_on=DAY, rule=rule)
    original = recovery.prepare_recovery(first, operative_on=DAY, rule=rule).request
    assert request == source.prepare_source_review(
        {**original["public"], "id": request["public"]["id"]}
    )
    assert request["public"]["id"] != original["public"]["id"]
    independent = capture(request, answer="yes", basis="decisive", use="new", rule_text=policy)
    outcome = recovery.resolve_recovery(
        first, followup, operative_on=DAY, rule=rule, scope_review=independent
    )
    assert (outcome["answer"], outcome["reason"]) == ("yes", "recovered_with_new_rule")
    assert outcome["scope_review_receipt"] == independent.trusted_receipt
    assert outcome["scope_assessment"]["raw_sha256"] == followup.trusted_receipt["raw_sha256"]
    modified_raw = followup.raw_reply + b" "
    different = source.SourceReviewCapture(
        followup.request_bytes,
        modified_raw,
        io._capture_receipt(io._digest(followup.request_bytes), modified_raw),
    )
    with pytest.raises(ValueError, match="reconstructed request"):
        recovery.resolve_recovery(
            first, different, operative_on=DAY, rule=rule, scope_review=independent
        )


@pytest.mark.parametrize(
    ("answer", "basis", "use", "reason"),
    [
        ("abstain", "missing_rule", "new", "scope_review_disagreed"),
        ("no", "decisive", "new", "scope_review_disagreed"),
        ("yes", "decisive", "base", "scope_review_new_rule_uncited"),
    ],
)
def test_scope_review_requires_agreement_on_the_answer_and_new_rule(answer, basis, use, reason):
    policy = "Applications may be submitted by email."
    first, followup, rule = channel_followup("Can I email my application?", policy, "yes")
    request = recovery.prepare_scope_review(first, followup, operative_on=DAY, rule=rule)
    independent = capture(request, answer=answer, basis=basis, use=use, rule_text=policy)
    outcome = recovery.resolve_recovery(
        first, followup, operative_on=DAY, rule=rule, scope_review=independent
    )
    assert (outcome["answer"], outcome["reason"]) == ("abstain", reason)


def test_scope_review_enrolls_only_eligible_procedure_binaries():
    first = capture(source.prepare_source_review(PUBLIC))
    plan = recovery.prepare_recovery(first, operative_on=DAY, rule=dated_rule())
    followup = capture(plan.request, answer="no", basis="decisive", use="new")
    assert (
        recovery.prepare_scope_review(first, followup, operative_on=DAY, rule=dated_rule()) is None
    )
    first, followup, rule = channel_followup(
        "Can I email my application?", "Applications may be submitted by email.", "yes"
    )
    assert recovery.prepare_scope_review(first, None, operative_on=DAY, rule=rule) is None
    plan = recovery.prepare_recovery(first, operative_on=DAY, rule=rule)
    base_only = capture(plan.request, answer="yes", basis="decisive")
    assert recovery.prepare_scope_review(first, base_only, operative_on=DAY, rule=rule) is None


@pytest.mark.parametrize(
    ("question", "policy", "kind", "expected"),
    [
        (
            "Can I submit an application by email?",
            "Use webchat for application enquiries.",
            None,
            "abstain",
        ),
        (
            "Can I submit an application by email without an approved exception?",
            "Apply through the online portal unless DOT has approved an email exception.",
            "failed_prerequisite",
            "no",
        ),
        (
            "Can I give oral argument by telephone on this appeal?",
            "No oral argument is allowed on this appeal.",
            "prohibition",
            "no",
        ),
    ],
)
def test_denial_review_requires_a_blocker_after_independent_agreement(
    question, policy, kind, expected
):
    first, followup, rule = channel_followup(question, policy, "no")
    packet = recovery.prepare_scope_review(first, followup, operative_on=DAY, rule=rule)
    scope = capture(packet, answer="no", basis="decisive", use="new", rule_text=policy)
    assert recovery.prepare_denial_review(first, followup, operative_on=DAY, rule=rule) is None
    request = recovery.prepare_denial_review(
        first, followup, operative_on=DAY, rule=rule, scope_review=scope
    )
    assert request["public"]["question"] == question
    assert request["protocol"] == denial_support.PROTOCOL
    assert request["public"]["id"] != packet["public"]["id"]
    assert "candidate" not in request
    held = recovery.resolve_recovery(
        first, followup, operative_on=DAY, rule=rule, scope_review=scope
    )
    assert (held["answer"], held["reason"]) == ("abstain", "denial_review_required")
    denial = denial_capture(request, kind=kind)
    resolved = recovery.resolve_recovery(
        first, followup, operative_on=DAY, rule=rule, scope_review=scope, denial_review=denial
    )
    assert resolved["answer"] == expected
    assert resolved["denial_review_receipt"] == denial.trusted_receipt
    bad = denial_capture(
        request, kind="prohibition", quote="This sentence is absent from the rule."
    )
    with pytest.raises(ValueError, match="must quote an eligible policy citation"):
        recovery.resolve_recovery(
            first, followup, operative_on=DAY, rule=rule, scope_review=scope, denial_review=bad
        )
    changed = scope.raw_reply + b" "
    other_scope = source.SourceReviewCapture(
        scope.request_bytes, changed, io._capture_receipt(io._digest(scope.request_bytes), changed)
    )
    with pytest.raises(ValueError, match="denial review does not match"):
        recovery.resolve_recovery(
            first,
            followup,
            operative_on=DAY,
            rule=rule,
            scope_review=other_scope,
            denial_review=denial,
        )


def test_failed_prerequisite_cannot_substitute_policy_text_for_a_reported_fact():
    first, followup, rule = channel_followup(
        "Can I file by email without agency approval?",
        "File via the web form unless the agency approves an email exception.",
        "no",
    )
    scope_request = recovery.prepare_scope_review(first, followup, operative_on=DAY, rule=rule)
    scope = capture(
        scope_request, answer="no", basis="decisive", use="new", rule_text="File via the web form"
    )
    request = recovery.prepare_denial_review(
        first, followup, operative_on=DAY, rule=rule, scope_review=scope
    )
    capture_with_fact = denial_capture(request, kind="failed_prerequisite")
    original = recovery.qa._strict(capture_with_fact.raw_reply)
    blocker = original["blocker"]
    for fact_id, fact_quote in (
        (blocker["rule_id"], blocker["rule_quote"]),
        (blocker["fact_id"], "The agency denied the exception."),
        (None, None),
    ):
        bad = {
            **original,
            "blocker": {**blocker, "fact_id": fact_id, "fact_quote": fact_quote},
        }
        with pytest.raises(ValueError, match="requires a quoted case fact"):
            denial_support.validate_reply(request, io._canonical(bad))


@pytest.mark.parametrize("kind", [None, "exhaustive_rule"])
def test_combined_denial_is_bound_to_the_question_and_replaces_both_review_slots(kind):
    first, followup, rule = channel_followup(
        "Can I file by email?",
        "File applications by postal mail only.",
        "no",
    )
    request = recovery.prepare_denial_review(
        first, followup, operative_on=DAY, rule=rule, combined=True
    )
    assert request["protocol"] == denial_support.COMBINED_PROTOCOL
    assert recovery.prepare_denial_review(first, followup, operative_on=DAY, rule=rule) is None
    options = dict(operative_on=DAY, rule=rule, combined_denial=True)
    held = recovery.resolve_recovery(first, followup, **options)
    assert (held["answer"], held["reason"]) == ("abstain", "combined_denial_review_required")
    combined = denial_capture(request, kind=kind)
    results = recovery.resolve_recovery(first, followup, denial_review=combined, **options)
    assert results["answer"] == ("no" if kind else "abstain")
    assert results["denial_review_receipt"] == combined.trusted_receipt
    assert "scope_review_receipt" not in results

    malformed = recovery.qa._strict(combined.raw_reply)
    malformed["question_quote"] = "May I check the status by email?"
    raw = io._canonical(malformed)
    wrong_target = source.SourceReviewCapture(
        combined.request_bytes, raw, io._capture_receipt(io._digest(combined.request_bytes), raw)
    )
    with pytest.raises(ValueError, match="quote the original question"):
        recovery.resolve_recovery(first, followup, denial_review=wrong_target, **options)
