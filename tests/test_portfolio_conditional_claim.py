from dataclasses import asdict, replace
from hashlib import sha256

import pytest

from bench.portfolio_conditional_claim import (
    ClaimCertificate,
    ClaimContract,
    ReviewedAnswer,
    ReviewedClaim,
    check_claim,
    check_source_bound_claim,
    render_reviewed_claim,
    render_source_bound_claim,
)

ELIGIBILITY = "eligibility_given"
OUTSIDE_NI = "outside_ni"
OUTSIDE_SCOTLAND = "outside_scotland"
GUARD = frozenset({OUTSIDE_NI, OUTSIDE_SCOTLAND})
TARGET = ClaimContract(
    "contact",
    "ordinary_phone_route",
    True,
    GUARD | {ELIGIBILITY},
    {
        "England or Wales": GUARD | {ELIGIBILITY},
        "Northern Ireland": frozenset({OUTSIDE_SCOTLAND, ELIGIBILITY}),
        "Scotland": frozenset({OUTSIDE_NI, ELIGIBILITY}),
    },
)


def certificate(*conditions, target="contact"):
    return ClaimCertificate(target, "ordinary_phone_route", frozenset(conditions))


def test_qualified_route_preserved_without_reopening_given_eligibility():
    result = check_claim(TARGET, certificate(*GUARD))
    assert result.disposition == "qualified_yes"
    assert set(result.supporting_guard) == GUARD
    assert result.discharged_omissions == (ELIGIBILITY,)


def test_same_qualified_rule_does_not_settle_personal_submission():
    personal = replace(TARGET, target="submit", accepts_qualified=False)
    held = check_claim(personal, certificate(*GUARD, target="submit"))
    assert held.disposition == "hold" and set(held.supporting_guard) == GUARD
    assert check_claim(personal, certificate(target="submit")).reason == "unsupported_promotion"
    assert check_claim(personal, certificate(*GUARD)).reason == "claim_substitution"


def test_scotland_omission_only_matters_when_it_broadens_the_claim():
    omission = certificate(OUTSIDE_NI)
    rejected = check_claim(TARGET, omission)
    assert rejected.disposition == "reject" and rejected.counterexample == "Scotland"
    england_wales = replace(
        TARGET, alternatives={"England or Wales": TARGET.alternatives["England or Wales"]}
    )
    justified = check_claim(england_wales, omission)
    assert justified.disposition == "yes"
    assert OUTSIDE_SCOTLAND in justified.discharged_omissions


def test_unrelated_approval_and_deadline_variants_do_not_block_contact():
    worlds = {
        f"{region}/{index}": facts | extra
        for region, facts in TARGET.alternatives.items()
        for index, extra in enumerate((set(), {"approved"}, {"timely"}, {"approved", "timely"}))
    }
    varied = replace(TARGET, alternatives=worlds)
    assert check_claim(varied, certificate(*GUARD)) == check_claim(TARGET, certificate(*GUARD))
    assert (
        check_claim(varied, certificate(*GUARD, "approved")).reason == "extra_unreviewed_condition"
    )


def test_no_applicable_ordinary_route_does_not_disprove_a_helpline():
    scotland = replace(TARGET, alternatives={"Scotland": TARGET.alternatives["Scotland"]})
    result = check_claim(scotland, certificate(*GUARD))
    assert result.disposition == "hold"
    assert result.supporting_guard == ()
    with pytest.raises(ValueError, match="admissible"):
        check_claim(replace(TARGET, alternatives={}), certificate(*GUARD))


PHONE = "Use the helpline for ordinary phone claims."
NI = "Northern Ireland uses a different procedure."
SCOTLAND = "Scotland uses a replacement scheme."
POLICY = "\n".join((PHONE, NI, SCOTLAND, "The guide also explains postal claims."))
PACKET = {
    "question": "Is there a helpline he can call?",
    "scenario": "He is eligible and lives in the UK.",
}
SOURCE = "original-policy"


def reviewed(policy=POLICY):
    def span(quote):
        start = policy.index(quote)
        return start, start + len(quote)

    return ReviewedClaim(
        TARGET,
        PACKET["question"],
        PACKET["scenario"],
        SOURCE,
        sha256(policy.encode()).hexdigest(),
        span(PHONE),
        {OUTSIDE_NI: span(NI), OUTSIDE_SCOTLAND: span(SCOTLAND)},
    )


def collection(*scope_quotes, source=SOURCE):
    return {
        "answer": "abstain",
        "decisive_grounds": [{"evidence": [{"source": SOURCE, "quote": PHONE}]}],
        "scope_evidence": {
            "other_grounds": [
                {"evidence": [{"source": source, "quote": quote}]} for quote in scope_quotes
            ]
        },
    }


def test_source_bound_contact_requires_both_retained_geographic_passages():
    retained = collection(NI, SCOTLAND)
    bound = reviewed()
    check = check_source_bound_claim(
        bound, certificate(*GUARD), packet=PACKET, policy=POLICY, collected=retained
    )
    assert check.disposition == "qualified_yes"
    assert set(check.supporting_guard) == GUARD
    personal = replace(bound, contract=replace(TARGET, target="submit", accepts_qualified=False))
    bound_hold = check_source_bound_claim(
        personal,
        certificate(*GUARD, target="submit"),
        packet=PACKET,
        policy=POLICY,
        collected=retained,
    )
    assert bound_hold.disposition == "hold"
    assert set(bound_hold.supporting_guard) == GUARD


@pytest.mark.parametrize(
    "other_evidence",
    [
        collection(NI),
        collection(NI, SCOTLAND, source="supplement"),
        collection(NI, SCOTLAND + " Unsupported suffix."),
    ],
)
def test_missing_or_misattributed_scope_cannot_expose_supported_route(other_evidence):
    result = check_source_bound_claim(
        reviewed(),
        certificate(*GUARD),
        packet=PACKET,
        policy=POLICY,
        collected={**other_evidence, "rationale": SCOTLAND},
    )
    assert result.disposition == "hold"
    assert result.reason == "missing_retained_condition_evidence"
    assert result.supporting_guard == ()


def test_retained_guard_cannot_repair_broadened_certificate_or_substituted_target():
    kwargs = {"packet": PACKET, "policy": POLICY, "collected": collection(NI, SCOTLAND)}
    broadened = check_source_bound_claim(reviewed(), certificate(OUTSIDE_NI), **kwargs)
    assert broadened.disposition == "reject" and broadened.counterexample == "Scotland"
    wrong_target = check_source_bound_claim(
        reviewed(), certificate(*GUARD, target="submit"), **kwargs
    )
    assert wrong_target.reason == "claim_substitution"


def test_review_is_bound_to_exact_question_scenario_and_policy():
    for packet in (
        {**PACKET, "question": "Can he submit a claim through the helpline?"},
        {**PACKET, "scenario": "He lives in England."},
    ):
        result = check_source_bound_claim(
            reviewed(),
            certificate(*GUARD),
            packet=packet,
            policy=POLICY,
            collected=collection(NI, SCOTLAND),
        )
        assert result.reason == "reviewed_case_mismatch"
    changed_policy = check_source_bound_claim(
        reviewed(),
        certificate(*GUARD),
        packet=PACKET,
        policy=POLICY + "\n",
        collected=collection(NI, SCOTLAND),
    )
    assert changed_policy.reason == "reviewed_policy_mismatch"


def test_ambiguous_quote_needs_context_to_bind_reviewed_occurrence():
    duplicate = POLICY + "\n" + SCOTLAND
    bound = reviewed(duplicate)
    kwargs = {"packet": PACKET, "policy": duplicate}
    ambiguous = check_source_bound_claim(
        bound, certificate(*GUARD), collected=collection(NI, SCOTLAND), **kwargs
    )
    assert ambiguous.reason == "missing_retained_condition_evidence"
    unique = check_source_bound_claim(
        bound, certificate(*GUARD), collected=collection(NI, f"{NI}\n{SCOTLAND}"), **kwargs
    )
    assert unique.disposition == "qualified_yes"


def test_known_region_discharges_omission_but_route_still_needs_citation():
    england = "He is eligible and lives in England."
    contract = replace(TARGET, alternatives={"England": TARGET.alternatives["England or Wales"]})
    bound = replace(reviewed(), contract=contract, scenario=england)
    kwargs = {"packet": {**PACKET, "scenario": england}, "policy": POLICY}
    missing = check_source_bound_claim(bound, certificate(), collected={}, **kwargs)
    assert missing.reason == "missing_retained_route_evidence"
    definite = check_source_bound_claim(bound, certificate(), collected=collection(), **kwargs)
    assert definite.disposition == "yes"
    assert set(definite.discharged_omissions) == TARGET.required


def test_out_of_bounds_review_span_is_rejected():
    with pytest.raises(ValueError, match="invalid reviewed policy span"):
        check_source_bound_claim(
            replace(reviewed(), route_span=(0, len(POLICY) + 1)),
            certificate(*GUARD),
            packet=PACKET,
            policy=POLICY,
            collected=collection(NI, SCOTLAND),
        )


ROUTE_CLAUSE = "the guide lists a helpline for ordinary phone claims"
CONDITION_CLAUSES = {
    OUTSIDE_NI: "he lives outside Northern Ireland",
    OUTSIDE_SCOTLAND: "he lives outside Scotland",
}
QUALIFIED_TEXT = (
    "If he lives outside Northern Ireland and he lives outside Scotland, "
    "the guide lists a helpline for ordinary phone claims."
)


def test_renderer_keeps_every_unresolved_condition_in_the_same_sentence():
    answer = ReviewedAnswer(reviewed(), ROUTE_CLAUSE, CONDITION_CLAUSES)
    result = render_source_bound_claim(
        answer,
        certificate(*GUARD),
        packet=PACKET,
        policy=POLICY,
        collected={**collection(NI, SCOTLAND), "rationale": "He may file through every procedure."},
    )
    assert result.check.disposition == "qualified_yes"
    assert result.answer_text == QUALIFIED_TEXT


def test_renderer_holds_personal_applicability_and_keeps_qualified_route_visible():
    bound = replace(reviewed(), contract=replace(TARGET, target="submit", accepts_qualified=False))
    answer = ReviewedAnswer(bound, ROUTE_CLAUSE, CONDITION_CLAUSES)
    result = render_source_bound_claim(
        answer,
        certificate(*GUARD, target="submit"),
        packet=PACKET,
        policy=POLICY,
        collected=collection(NI, SCOTLAND),
    )
    assert result.check.disposition == "hold"
    assert result.answer_text == (
        "The scenario leaves this person's ability to use the route unresolved. " + QUALIFIED_TEXT
    )


def test_renderer_exposes_no_route_for_missing_citations_or_broadened_guard():
    answer = ReviewedAnswer(reviewed(), ROUTE_CLAUSE, CONDITION_CLAUSES)
    held = render_source_bound_claim(
        answer, certificate(*GUARD), packet=PACKET, policy=POLICY, collected=collection(NI)
    )
    assert held.check.reason == "missing_retained_condition_evidence"
    assert held.answer_text == "The available evidence leaves the answer unresolved."
    rejected = render_source_bound_claim(
        answer,
        certificate(OUTSIDE_NI),
        packet=PACKET,
        policy=POLICY,
        collected=collection(NI, SCOTLAND),
    )
    assert rejected.check.counterexample == "Scotland"
    assert rejected.answer_text is None


def test_renderer_omits_conditions_discharged_by_the_reviewed_scenario():
    england = "He is eligible and lives in England."
    contract = replace(TARGET, alternatives={"England": TARGET.alternatives["England or Wales"]})
    bound = replace(reviewed(), contract=contract, scenario=england)
    result = render_source_bound_claim(
        ReviewedAnswer(bound, ROUTE_CLAUSE, {}),
        certificate(),
        packet={**PACKET, "scenario": england},
        policy=POLICY,
        collected=collection(),
    )
    assert result.check.disposition == "yes"
    assert result.answer_text == "The guide lists a helpline for ordinary phone claims."


def test_missing_condition_wording_cannot_produce_affirmative_text():
    answer = ReviewedAnswer(reviewed(), ROUTE_CLAUSE, {OUTSIDE_NI: CONDITION_CLAUSES[OUTSIDE_NI]})
    with pytest.raises(ValueError, match="reviewed wording is missing"):
        render_source_bound_claim(
            answer,
            certificate(*GUARD),
            packet=PACKET,
            policy=POLICY,
            collected=collection(NI, SCOTLAND),
        )


COMPACT_ROUTE = {"answer": "yes", "evidence": {"source": SOURCE, "quote": PHONE}}


def test_compact_reply_recovers_only_missing_approved_policy_spans():
    claim = replace(reviewed(), approved_policy_conditions=GUARD)
    answer = ReviewedAnswer(claim, ROUTE_CLAUSE, CONDITION_CLAUSES)
    bound = render_source_bound_claim(
        answer, certificate(*GUARD), packet=PACKET, policy=POLICY, collected=COMPACT_ROUTE
    )
    assert bound.check.disposition == "qualified_yes"
    assert bound.answer_text == QUALIFIED_TEXT
    assert asdict(bound.check)["recovered_condition_spans"] == claim.condition_spans
    retained_ni = render_source_bound_claim(
        answer, certificate(*GUARD), packet=PACKET, policy=POLICY, collected=collection(NI)
    )
    assert asdict(retained_ni.check)["recovered_condition_spans"] == {
        OUTSIDE_SCOTLAND: claim.condition_spans[OUTSIDE_SCOTLAND]
    }
    retained_all = render_source_bound_claim(
        answer,
        certificate(*GUARD),
        packet=PACKET,
        policy=POLICY,
        collected=collection(NI, SCOTLAND),
    )
    assert "recovered_condition_spans" not in asdict(retained_all.check)


def test_unapproved_recovery_holds_even_if_claimed_by_compact_reply():
    approval = replace(reviewed(), approved_policy_conditions=frozenset({OUTSIDE_NI}))
    result = check_source_bound_claim(
        approval,
        certificate(*GUARD),
        packet=PACKET,
        policy=POLICY,
        collected={**COMPACT_ROUTE, "approved_policy_conditions": sorted(GUARD)},
    )
    assert result.disposition == "hold"
    assert result.reason == "missing_retained_condition_evidence"
    assert result.supporting_guard == ()


@pytest.mark.parametrize(
    "collected",
    [
        {},
        {"evidence": {"source": "another-source", "quote": PHONE}},
        {"evidence": {"source": SOURCE, "quote": PHONE + " An invented exception."}},
    ],
)
def test_approved_policy_conditions_cannot_supply_missing_route(collected):
    result = check_source_bound_claim(
        replace(reviewed(), approved_policy_conditions=GUARD),
        certificate(*GUARD),
        packet=PACKET,
        policy=POLICY,
        collected=collected,
    )
    assert result.reason == "missing_retained_route_evidence"


def test_policy_approval_respects_case_source_and_proposed_guard():
    approved = replace(reviewed(), approved_policy_conditions=GUARD)
    kwargs = {"packet": PACKET, "policy": POLICY, "collected": COMPACT_ROUTE}
    broadened = check_source_bound_claim(approved, certificate(OUTSIDE_NI), **kwargs)
    assert broadened.counterexample == "Scotland"
    assert broadened.reason == "unsupported_promotion"
    changed_case = check_source_bound_claim(
        approved, certificate(*GUARD), **{**kwargs, "packet": {**PACKET, "scenario": "Unknown."}}
    )
    assert changed_case.reason == "reviewed_case_mismatch"
    changed_policy = check_source_bound_claim(
        approved, certificate(*GUARD), **{**kwargs, "policy": POLICY + "\n"}
    )
    assert changed_policy.reason == "reviewed_policy_mismatch"


def test_policy_approval_preserves_personal_hold():
    approved = replace(
        reviewed(),
        contract=replace(TARGET, target="submit", accepts_qualified=False),
        approved_policy_conditions=GUARD,
    )
    answer = ReviewedAnswer(approved, ROUTE_CLAUSE, CONDITION_CLAUSES)
    rendered = render_source_bound_claim(
        answer,
        certificate(*GUARD, target="submit"),
        packet=PACKET,
        policy=POLICY,
        collected=COMPACT_ROUTE,
    )
    assert rendered.check.disposition == "hold"
    assert rendered.answer_text == (
        "The scenario leaves this person's ability to use the route unresolved. " + QUALIFIED_TEXT
    )


def test_policy_approval_requires_an_existing_reviewed_span():
    approved = replace(reviewed(), approved_policy_conditions=GUARD | {"timeliness"})
    with pytest.raises(ValueError, match="invalid reviewed condition spans"):
        check_source_bound_claim(
            approved, certificate(*GUARD), packet=PACKET, policy=POLICY, collected=COMPACT_ROUTE
        )


ALTERNATIVE_ROUTE = "The ordinary telephone service also accepts these claims."
TOPIC_ONLY = "The guide also explains postal claims."
POLICY_WITH_ALTERNATIVE = POLICY + "\n" + ALTERNATIVE_ROUTE


def review_alternative(policy=POLICY_WITH_ALTERNATIVE):
    start = policy.index(ALTERNATIVE_ROUTE)
    return replace(
        reviewed(policy),
        alternative_route_spans=((start, start + len(ALTERNATIVE_ROUTE)),),
    )


def test_alternative_route_needs_explicit_review_and_preserves_condition_proof():
    approval = review_alternative()
    candidate = {"evidence": {"source": SOURCE, "quote": ALTERNATIVE_ROUTE}}
    args = {"packet": PACKET, "policy": POLICY_WITH_ALTERNATIVE, "collected": candidate}
    legacy = check_source_bound_claim(
        replace(approval, alternative_route_spans=()), certificate(*GUARD), **args
    )
    assert legacy.reason == "missing_retained_route_evidence"
    route_only = check_source_bound_claim(approval, certificate(*GUARD), **args)
    assert route_only.reason == "missing_retained_condition_evidence"

    bound = replace(approval, approved_policy_conditions=GUARD)
    result = render_source_bound_claim(
        ReviewedAnswer(bound, ROUTE_CLAUSE, CONDITION_CLAUSES), certificate(*GUARD), **args
    )
    assert result.answer_text == QUALIFIED_TEXT
    assert asdict(result.check)["matched_route_span"] == bound.alternative_route_spans[0]
    assert asdict(result.check)["recovered_condition_spans"] == bound.condition_spans


def test_primary_route_remains_preferred_when_both_are_retained():
    candidate = {
        **collection(NI, SCOTLAND),
        "evidence": {"source": SOURCE, "quote": ALTERNATIVE_ROUTE},
    }
    result = check_source_bound_claim(
        review_alternative(),
        certificate(*GUARD),
        packet=PACKET,
        policy=POLICY_WITH_ALTERNATIVE,
        collected=candidate,
    )
    assert result.disposition == "qualified_yes"
    assert "matched_route_span" not in asdict(result)


@pytest.mark.parametrize(
    "source, quote",
    [
        (SOURCE, TOPIC_ONLY),
        (SOURCE, SCOTLAND),
        ("another-policy", ALTERNATIVE_ROUTE),
    ],
)
def test_decoy_quotes_cannot_match_alternative_route(source, quote):
    candidate = {"evidence": {"source": source, "quote": quote}}
    result = check_source_bound_claim(
        replace(review_alternative(), approved_policy_conditions=GUARD),
        certificate(*GUARD),
        packet=PACKET,
        policy=POLICY_WITH_ALTERNATIVE,
        collected=candidate,
    )
    assert result.reason == "missing_retained_route_evidence"


def test_ambiguous_alternative_quote_requires_position_context():
    policy = POLICY_WITH_ALTERNATIVE + "\n\n" + ALTERNATIVE_ROUTE
    bound = replace(review_alternative(policy), approved_policy_conditions=GUARD)
    retained = {"evidence": {"source": SOURCE, "quote": ALTERNATIVE_ROUTE}}
    result = check_source_bound_claim(
        bound, certificate(*GUARD), packet=PACKET, policy=policy, collected=retained
    )
    assert result.reason == "missing_retained_route_evidence"
    unambiguous = {"evidence": {"source": SOURCE, "quote": f"{TOPIC_ONLY}\n{ALTERNATIVE_ROUTE}"}}
    result = check_source_bound_claim(
        bound, certificate(*GUARD), packet=PACKET, policy=policy, collected=unambiguous
    )
    assert result.disposition == "qualified_yes"


def test_alternative_citation_does_not_validate_broadened_guard():
    candidate = {"evidence": {"source": SOURCE, "quote": ALTERNATIVE_ROUTE}}
    result = render_source_bound_claim(
        ReviewedAnswer(
            replace(review_alternative(), approved_policy_conditions=GUARD),
            ROUTE_CLAUSE,
            CONDITION_CLAUSES,
        ),
        certificate(OUTSIDE_NI),
        packet=PACKET,
        policy=POLICY_WITH_ALTERNATIVE,
        collected=candidate,
    )
    assert result.check.reason == "unsupported_promotion"
    assert result.check.counterexample == "Scotland" and result.answer_text is None


def test_reviewed_only_control_uses_pinned_offsets_and_same_guard_check():
    policy = f"{POLICY}\n{POLICY}"
    bound = reviewed(policy)
    answer = ReviewedAnswer(bound, ROUTE_CLAUSE, CONDITION_CLAUSES)
    result = render_reviewed_claim(answer, certificate(*GUARD), packet=PACKET, policy=policy)
    assert result.answer_text == QUALIFIED_TEXT
    assert result.check.disposition == "qualified_yes"
    assert (
        render_reviewed_claim(
            answer, certificate(OUTSIDE_NI), packet=PACKET, policy=policy
        ).check.reason
        == "unsupported_promotion"
    )
    assert (
        render_reviewed_claim(
            answer, certificate(*GUARD), packet=PACKET, policy=POLICY
        ).check.reason
        == "reviewed_policy_mismatch"
    )
