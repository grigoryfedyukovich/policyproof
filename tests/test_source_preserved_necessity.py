"""Independent preserved-necessity approval authorizes conditional NO only."""

from __future__ import annotations

import copy
from dataclasses import replace

import pytest
from app.dsl.ast import Expr
from app.translation import source_case_proof as cases
from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v36 as guarded
from app.translation import source_preserved_necessity as necessity
from test_source_frontend_scoped_v36 import guarded_fixture, native_review_for

from bench import source_preserved_necessity_observation as observation


def build_context(*, antecedent="can_obtain", consequent=None, modifying_exception=False):
    source, raw = guarded_fixture()
    raw["requirements"].append(
        dict(
            requirement_id="original_party_cap",
            kind="prerequisite",
            assertion=Expr(
                op="implies",
                antecedent=Expr.ref(antecedent),
                consequent=consequent
                or Expr(op="le", left=Expr.ref("count"), right=Expr.integer(5)),
            ).model_dump(mode="json"),
            applies_when=dict(kind="unconditional"),
            source_quote_ids=["policy"],
            interpretation="Synthetic original acquisition necessity: no more than five people.",
            scope=dict(program_id="offer", stage="acquisition"),
        )
    )
    if modifying_exception:
        raw["requirements"].append(
            dict(
                requirement_id="cap_exception",
                kind="exception",
                assertion=Expr(
                    op="implies", antecedent=Expr.ref("can_obtain"), consequent=Expr.boolean(True)
                ).model_dump(mode="json"),
                applies_when=dict(kind="unconditional"),
                source_quote_ids=["policy"],
                interpretation="Synthetic cap exception.",
                scope=dict(program_id="offer", stage="acquisition"),
                exception_links=[
                    dict(
                        requirement_id="original_party_cap",
                        source_quote_ids=["policy"],
                        basis="Synthetic exception",
                    )
                ],
            )
        )
    request = guarded.make_authoring_request(source)
    author_raw = guarded.canonical_bytes(raw)
    freeze = guarded.materialize_authoring_reply(source, request, author_raw)
    review_request = guarded.make_review_request(
        source, freeze, authoring_request=request, raw_response=author_raw
    )
    review = native_review_for(source, freeze, review_request)
    return cases.GuardedLoweredReviewedSourceContext(
        source=source,
        authoring_request=request,
        raw_author_response=author_raw,
        inventory_freeze=freeze,
        review_request=review_request,
        raw_review_response=native.canonical_bytes(
            guarded.ReviewResponse(
                request_sha256=review_request.request_sha256, source_review=review
            )
        ),
    )


@pytest.fixture(scope="module")
def context():
    return build_context()


def approved(context, *, approve=True, findings=()):
    envelope = necessity.make_envelope(context, ("original_party_cap",))
    request = necessity.make_review_request(context, envelope)
    review = necessity.Review(
        request_sha256=request.request_sha256,
        envelope_sha256=envelope.envelope_sha256,
        reviewed_gap_ids=envelope.gap_ids,
        reviewed_requirement_ids=envelope.requirement_ids,
        approved=approve,
        findings=findings,
        interpretation="Synthetic independent preservation adjudication.",
    )
    return envelope, native.canonical_bytes(review)


def rehash(value, field="sha256"):
    return {
        **{k: v for k, v in value.items() if k != field},
        field: native.digest({k: v for k, v in value.items() if k != field}),
    }


def test_weakened_bound_proves_no_with_availability_omitted(context):
    envelope, raw_review = approved(context)
    proof = necessity.prove_case(context, envelope, {"count": 6}, raw_review=raw_review)
    assert proof["mathematical_answer"] == "no"
    assert proof["source_hypothesis_qualified"]
    assert proof["answer"] == "abstain" and not proof["release_authority"]
    assert not proof["candidate_dispatch_authorized"]
    assert proof["witness_scope"] == "weakened_preserved_necessity_theory_only"
    assert proof["unresolved_gap_ids"] == [
        g.gap_id for g in context.inventory_freeze.native_inventory.gaps
    ]
    assert all(r["rule_id"].startswith(("pn_", "sf_quantity_")) for r in proof["formula"]["rules"])
    assert "eligibility" in proof["omitted_native_requirement_ids"]
    necessity.verify_case(context, envelope, proof, raw_review=raw_review)
    decision = observation.qualify_structured_case(
        context,
        envelope,
        proof,
        b'{"count":6}',
        case_id="over_cap",
        quantifier="all",
        raw_review=raw_review,
    )
    assert decision["answer"] == "no" and decision["release_authority"]
    assert not decision["candidate_dispatch_authorized"]
    assert decision["observation_qualification"]["status"] == "qualified"
    assert any(x["uncertainty_id"] == "missing_available" for x in decision["uncertainties"])
    observation.verify_decision(context, envelope, decision, raw_review=raw_review)


@pytest.mark.parametrize(
    "facts", [{"count": 1}, {}, {"count": 1, "active": True, "available": True}]
)
def test_weak_theory_cannot_establish_yes(context, facts):
    envelope, raw_review = approved(context)
    proof = necessity.prove_case(context, envelope, facts, raw_review=raw_review)
    assert proof["mathematical_answer"] == "unknown"
    decision = observation.qualify_structured_case(
        context,
        envelope,
        proof,
        native.canonical_bytes(facts),
        case_id="not_a_denial",
        quantifier="all",
        raw_review=raw_review,
    )
    assert decision["answer"] == "abstain" and not decision["release_authority"]


@pytest.mark.parametrize("kind", ["missing", "rejected", "findings"])
def test_independent_necessity_review_is_required_even_for_no(context, kind):
    findings = (
        (
            necessity.Finding(
                gap_ids=("whole_party_sufficiency",),
                requirement_ids=("original_party_cap",),
                source_quote_ids=("policy",),
                reason="Possible override must remain blocking.",
            ),
        )
        if kind == "findings"
        else ()
    )
    envelope, review = approved(context, approve=kind != "rejected", findings=findings)
    review = None if kind == "missing" else review
    proof = necessity.prove_case(context, envelope, {"count": 6}, raw_review=review)
    assert proof["mathematical_answer"] == "no" and not proof["source_hypothesis_qualified"]
    decision = observation.qualify_structured_case(
        context, envelope, proof, b'{"count":6}', case_id=kind, quantifier="all", raw_review=review
    )
    assert decision["answer"] == "abstain" and not decision["release_authority"]


@pytest.mark.parametrize(
    "pid", ["whole_party_grant", "request_onsite", "ticket_issued", "can_obtain", "answer"]
)
def test_only_primitive_observations_allowed(context, pid):
    envelope, raw = approved(context)
    with pytest.raises(native.Error, match="observation_role"):
        necessity.prove_case(context, envelope, {pid: True}, raw_review=raw)


def test_zero_party_is_input_error_not_policy_denial(context):
    envelope, raw = approved(context)
    with pytest.raises(native.Error, match="observation_domain"):
        necessity.prove_case(context, envelope, {"count": 0}, raw_review=raw)


@pytest.mark.parametrize("rid", ["missing", "lowered_route_enable", "eligibility"])
def test_only_original_feasibility_necessities_can_be_nominated(context, rid):
    with pytest.raises(native.Error, match="necessity_"):
        necessity.make_envelope(context, (rid,))


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(antecedent="eligible"),
        dict(consequent=Expr.ref("whole_party_grant")),
        dict(consequent=Expr.ref("request_onsite")),
        dict(consequent=Expr.ref("ticket_issued")),
    ],
)
def test_nonfeasibility_or_nonprimitive_bounds_rejected(kwargs):
    with pytest.raises(native.Error, match="necessity_shape"):
        necessity.make_envelope(build_context(**kwargs), ("original_party_cap",))


def test_rehashed_envelope_formula_and_proof_edits_reject(context):
    envelope, raw = approved(context)
    edited = envelope.model_dump(mode="json")
    edited["original_requirements"][0]["assertion"]["consequent"]["right"] = Expr.integer(
        1
    ).model_dump(mode="json")
    altered = necessity.Envelope.model_validate(rehash(edited, "envelope_sha256"))
    with pytest.raises(native.Error, match="necessity_binding"):
        necessity.prove_case(context, altered, {"count": 6}, raw_review=raw)
    proof = necessity.prove_case(context, envelope, {"count": 6}, raw_review=raw)
    for field in (
        "formula",
        "source_context_sha256",
        "omitted_native_requirement_ids",
        "release_authority",
    ):
        mutation = copy.deepcopy(proof)
        if field == "formula":
            mutation["formula"]["rules"] = mutation["formula"]["rules"][:-1]
            mutation["formula_sha256"] = native.digest(mutation["formula"])
        elif field == "source_context_sha256":
            mutation[field] = "f" * 64
        elif field == "omitted_native_requirement_ids":
            mutation[field] = []
        else:
            mutation[field] = True
        with pytest.raises(native.Error, match="necessity_replay"):
            necessity.verify_case(context, envelope, rehash(mutation), raw_review=raw)


def test_old_reviews_cannot_substitute_and_new_review_bindings_are_strict(context):
    envelope, raw = approved(context)
    with pytest.raises(ValueError):
        necessity.prove_case(
            context, envelope, {"count": 6}, raw_review=context.raw_review_response
        )
    old_effect = cases.ReviewedEffectReview(
        request_sha256="f" * 64,
        effect_review=cases.EffectReview(
            envelope_sha256="f" * 64,
            reviewed_gap_ids=(),
            approved=True,
            findings=(),
            interpretation="Old effect response.",
        ),
    )
    with pytest.raises(ValueError):
        necessity.prove_case(
            context, envelope, {"count": 6}, raw_review=native.canonical_bytes(old_effect)
        )
    review = necessity.Review.model_validate_json(raw)
    for updates in (
        {"approved": "true"},
        {"reviewed_gap_ids": ()},
        {"reviewed_requirement_ids": ("eligibility",)},
        {"request_sha256": "f" * 64},
        {"envelope_sha256": "f" * 64},
    ):
        tampered = {**review.model_dump(mode="json"), **updates}
        with pytest.raises((ValueError, native.Error)):
            necessity.prove_case(
                context, envelope, {"count": 6}, raw_review=native.canonical_bytes(tampered)
            )


def test_source_edit_and_rehashed_decision_rejected(context):
    envelope, raw = approved(context)
    source = context.source.model_copy(
        update={"policy_text": context.source.policy_text + " changed"}
    )
    with pytest.raises((ValueError, native.Error)):
        necessity.prove_case(
            replace(context, source=source), envelope, {"count": 6}, raw_review=raw
        )
    proof = necessity.prove_case(context, envelope, {"count": 6}, raw_review=raw)
    decision = observation.qualify_structured_case(
        context,
        envelope,
        proof,
        b'{"count":6}',
        case_id="tampered",
        quantifier="all",
        raw_review=raw,
    )
    decision["answer"] = "yes"
    with pytest.raises(native.Error, match="necessity_decision_replay"):
        observation.verify_decision(context, envelope, rehash(decision), raw_review=raw)


def test_review_packet_contains_full_lineage_and_no_case_observations(context):
    envelope, _ = approved(context)
    request = necessity.make_review_request(context, envelope)
    assert request.guarded_source_review_request == context.review_request
    assert request.envelope.gap_ids == tuple(
        sorted(g.gap_id for g in context.inventory_freeze.native_inventory.gaps)
    )
    assert "EVERY completion" in request.review_contract
    assert "observations" not in request.model_dump(mode="json")
