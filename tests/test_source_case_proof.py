"""Native source-only case proof controls; review approvals here are synthetic."""

import copy

import pytest
from app.translation import source_case_proof as p
from app.translation import source_review_correction as c
from test_source_frontend_scoped import review_for
from test_source_frontend_scoped_v34 import authoring_dict
from test_source_review_correction import fixture


def setup(effect="value_only", *, calendar=False):
    evidence, repairs = fixture(calendar=calendar)
    child = c.apply_corrections(evidence, repairs)
    envelope = p.make_envelope(
        evidence,
        child,
        (
            p.GapEffect(
                gap_id="month_gap",
                effect_class=effect,
                unresolved_predicate_ids=("month_scope",) if effect == "value_only" else (),
                source_quote_ids=("policy",),
                basis="Synthetic audited hypothesis: only month-membership value varies; all other cited source clauses remain fixed.",
            ),
        ),
    )
    request = p.make_review_request(evidence, child, envelope)
    source_review = review_for(
        evidence.source, child.child_inventory, request.native_source_review_request
    )
    review = p.CombinedReview(
        request_sha256=request.request_sha256,
        source_review=source_review,
        effect_review=p.EffectReview(
            envelope_sha256=envelope.envelope_sha256,
            reviewed_gap_ids=("month_gap",),
            approved=True,
            interpretation="Synthetic independent effect approval.",
        ),
    )
    return evidence, child, envelope, p.native.canonical_bytes(review)


def reviewed_setup(effect="value_only", *, calendar=False):
    """Re-author the qualified child as an ordinary V3.4 inventory; no correction lineage is used by the case path."""
    parent, repairs = fixture(calendar=calendar)
    corrected = c.apply_corrections(parent, repairs)
    source = parent.source
    inventory = corrected.child_inventory
    authoring_request = p.authoring.make_authoring_request(source)
    raw_author = p.native.canonical_bytes(authoring_dict(inventory))
    freeze = p.authoring.materialize_authoring_reply(source, authoring_request, raw_author)
    source_review_request = p.authoring.make_review_request(
        source,
        freeze,
        authoring_request=authoring_request,
        raw_response=raw_author,
    )
    source_review = review_for(source, freeze.native_inventory, source_review_request)
    context = p.ReviewedSourceContext(
        source,
        authoring_request,
        raw_author,
        freeze,
        source_review_request,
        p.native.canonical_bytes(source_review),
    )
    envelope = p.make_reviewed_envelope(
        context,
        (
            p.GapEffect(
                gap_id="month_gap",
                effect_class=effect,
                unresolved_predicate_ids=("month_scope",) if effect == "value_only" else (),
                source_quote_ids=("policy",),
                basis="Synthetic audited hypothesis: only month-membership value varies; all other cited source clauses remain fixed.",
            ),
        ),
    )
    request = p.make_reviewed_effect_review_request(context, envelope)
    effect_review = p.ReviewedEffectReview(
        request_sha256=request.request_sha256,
        effect_review=p.EffectReview(
            envelope_sha256=envelope.envelope_sha256,
            reviewed_gap_ids=("month_gap",),
            approved=True,
            interpretation="Synthetic independent effect approval.",
        ),
    )
    return context, envelope, p.native.canonical_bytes(effect_review)


@pytest.mark.parametrize(
    "facts,expected",
    [
        ({"active": True, "guests": 1, "available": True}, "yes"),
        ({"available": False}, "no"),
        ({"active": True, "guests": 1}, "unknown"),
        ({"active": False, "guests": 1, "available": True}, "unknown"),
    ],
)
def test_case_proofs_preserve_policy_uncertainty_and_open_positive_routes(facts, expected):
    evidence, child, envelope, review = setup()
    proof = p.prove_case(evidence, child, envelope, facts, raw_review=review)
    assert proof["mathematical_answer"] == expected
    assert proof["source_hypothesis_qualified"]
    assert proof["unresolved_gap_ids"] == ["month_gap"]
    assert all(r["status"] == "sat" for r in proof["policy_value_checks"])
    assert proof["answer"] == "abstain" and not proof["release_authority"]
    p.verify_case(evidence, child, envelope, proof, raw_review=review)


def test_unreviewed_proof_is_diagnostic_even_when_the_native_answer_is_definite():
    evidence, child, envelope, _ = setup()
    proof = p.prove_case(evidence, child, envelope, {"available": False})
    assert proof["mathematical_answer"] == "no" and not proof["source_hypothesis_qualified"]
    assert proof["blocking_reasons"] == ["fresh_source_effect_review_required"]


@pytest.mark.parametrize("effect", ["unknown", "possible_override"])
def test_unbounded_source_effects_never_clear_from_a_negative_proof(effect):
    evidence, child, envelope, review = setup(effect)
    proof = p.prove_case(evidence, child, envelope, {"available": False}, raw_review=review)
    assert proof["mathematical_answer"] == "no"
    assert (
        not proof["source_hypothesis_qualified"]
        and "unbounded_source_effect" in proof["blocking_reasons"]
    )


@pytest.mark.parametrize(
    "facts",
    [
        {"month_scope": True},
        {"request_onsite": True},
        {"ticket_issued": True},
        {"guests": -1},
        {"available": 1},
    ],
)
def test_case_inputs_cannot_select_policy_meaning_or_invent_action_results(facts):
    evidence, child, envelope, _ = setup()
    with pytest.raises(p.native.Error):
        p.prove_case(evidence, child, envelope, facts)


@pytest.mark.parametrize("change", ["answer", "witness", "formula", "extra", "protocol"])
def test_rehashed_case_proofs_are_checked_by_native_replay_and_evaluation(change):
    evidence, child, envelope, review = setup()
    proof = p.prove_case(
        evidence,
        child,
        envelope,
        {"active": True, "guests": 1, "available": True},
        raw_review=review,
    )
    forged = copy.deepcopy(proof)
    if change == "answer":
        forged["mathematical_answer"] = "no"
    if change == "formula":
        forged["formula"]["rules"] = []
    if change == "extra":
        forged["release_override"] = True
    if change == "protocol":
        forged["protocol"] = "unbound-protocol"
    if change == "witness":
        forged["solver_checks"][0]["witness"]["available"] = False
    forged["sha256"] = p.native.digest({k: v for k, v in forged.items() if k != "sha256"})
    with pytest.raises(p.native.Error):
        p.verify_case(evidence, child, envelope, forged, raw_review=review)


def test_review_of_a_different_effect_envelope_cannot_qualify_a_proof():
    evidence, child, envelope, review = setup()
    altered = p.make_envelope(
        evidence,
        child,
        (
            p.GapEffect(
                gap_id="month_gap",
                effect_class="unknown",
                source_quote_ids=("policy",),
                basis="Unknown effect.",
            ),
        ),
    )
    with pytest.raises(p.native.Error, match="case_review_binding"):
        p.prove_case(evidence, child, altered, {"available": False}, raw_review=review)


@pytest.mark.parametrize(
    "facts,expected",
    [
        ({"visit_month": 7, "active": True, "guests": 2, "available": True}, "yes"),
        ({"visit_month": 10, "active": True, "guests": 1, "available": True}, "yes"),
        (
            {
                "visit_month": 5,
                "season_period": False,
                "active": True,
                "guests": 1,
                "available": True,
            },
            "unknown",
        ),
        ({"visit_month": 10, "season_period": True, "available": True}, "inconsistent"),
    ],
)
def test_calendar_facts_restore_known_season_and_offseason_without_resolving_boundaries(
    facts, expected
):
    evidence, child, envelope, review = setup(calendar=True)
    proof = p.prove_case(evidence, child, envelope, facts, raw_review=review)
    assert proof["mathematical_answer"] == expected
    assert proof["unresolved_gap_ids"] == ["month_gap"]
    assert proof["source_hypothesis_qualified"] == (expected != "inconsistent")
    if facts["visit_month"] == 5:
        assert [r["status"] for r in proof["policy_value_checks"]] == ["sat", "sat"]
    p.verify_case(evidence, child, envelope, proof, raw_review=review)


@pytest.mark.parametrize("month", [0, 13, True, "7"])
def test_invalid_month_is_an_observation_error_not_a_policy_denial(month):
    evidence, child, envelope, _ = setup(calendar=True)
    with pytest.raises(p.native.Error):
        p.prove_case(evidence, child, envelope, {"visit_month": month})


@pytest.mark.parametrize(
    "facts,expected",
    [
        ({"active": True, "guests": 1, "available": True}, "yes"),
        ({"available": False}, "no"),
        ({"active": True, "guests": 1}, "unknown"),
    ],
)
def test_normally_reviewed_inventory_uses_same_case_proof_without_correction_lineage(
    facts, expected
):
    context, envelope, review = reviewed_setup()
    proof = p.prove_reviewed_case(context, envelope, facts, raw_effect_review=review)
    assert proof["protocol"] == "source-case-proof-v2"
    assert "correction_sha256" not in proof
    assert proof["mathematical_answer"] == expected
    assert proof["source_hypothesis_qualified"]
    assert proof["unresolved_gap_ids"] == ["month_gap"]
    p.verify_reviewed_case(context, envelope, proof, raw_effect_review=review)


@pytest.mark.parametrize("effect", ["unknown", "possible_override"])
def test_normally_reviewed_inventory_keeps_unbounded_effects_blocking(effect):
    context, envelope, review = reviewed_setup(effect)
    proof = p.prove_reviewed_case(context, envelope, {"available": False}, raw_effect_review=review)
    assert proof["mathematical_answer"] == "no"
    assert not proof["source_hypothesis_qualified"]
    assert "unbounded_source_effect" in proof["blocking_reasons"]


def test_reviewed_case_replay_rejects_rehashed_changes():
    context, envelope, review = reviewed_setup()
    proof = p.prove_reviewed_case(context, envelope, {"available": False}, raw_effect_review=review)
    forged = copy.deepcopy(proof)
    forged["source_context_sha256"] = "0" * 64
    forged["sha256"] = p.native.digest({k: v for k, v in forged.items() if k != "sha256"})
    with pytest.raises(p.native.Error, match="case_replay"):
        p.verify_reviewed_case(context, envelope, forged, raw_effect_review=review)
