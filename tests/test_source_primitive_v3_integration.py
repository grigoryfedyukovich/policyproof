"""Exercise the typed V3 release path with native solving and exact decision replay."""

from __future__ import annotations

import copy

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_primitive_preservation_v3 as v3
from app.translation import source_quantity_role_binding as roles
from test_source_measurement_binding import typed_context
from test_source_primitive_preservation import raw_review as preservation_review
from test_source_quantity_role_binding import (
    duration_context,
    quantity_pair,
    raw_review,
    role_binding,
)

from bench import source_primitive_preservation_observation_v3 as observation


def decide(context, facts, rb, role_raw, *, qt=None, case_id="integration"):
    base = typed.base_context(context)
    raw = preservation_review(base, quantity_target=qt)
    proof = v3.prove_case(
        context,
        facts,
        role_binding=rb,
        raw_preservation_review=raw,
        raw_role_review=role_raw,
        quantity_target=qt,
    )
    v3.verify_case(
        context,
        proof,
        role_binding=rb,
        raw_preservation_review=raw,
        raw_role_review=role_raw,
        quantity_target=qt,
    )
    decision = observation.qualify_structured_case(
        context,
        proof,
        native.canonical_bytes(facts),
        case_id=case_id,
        quantifier="individual",
        role_binding=rb,
        raw_preservation_review=raw,
        raw_role_review=role_raw,
        quantity_target=qt,
    )
    observation.verify_decision(
        context,
        decision,
        role_binding=rb,
        raw_preservation_review=raw,
        raw_role_review=role_raw,
        quantity_target=qt,
    )
    assert not proof["release_authority"] and not decision["candidate_dispatch_authorized"]
    return proof, decision, raw


@pytest.mark.parametrize(
    "facts,expected", [({"age": 11}, "no"), ({"age": 12}, "abstain"), ({}, "abstain")]
)
def test_canonical_age_releases_only_below_bound_without_unit_aliases(facts, expected):
    ctx = typed_context()
    rb = roles.make_binding_set(
        ctx, [dict(measurement_id="age", target_role="age_at_reference_time")]
    )
    req = roles.make_review_request(ctx, rb)
    rr = native.canonical_bytes(
        dict(
            protocol=roles.REVIEW_PROTOCOL,
            request_sha256=req.request_sha256,
            role_binding_sha256=rb.binding_sha256,
            assessments=[
                dict(
                    claim_id="minimum_age",
                    measurement_id="age",
                    source_role="age_at_reference_time",
                    source_quote_ids=["policy"],
                    reason="Synthetic review: same traveller completed age at departure.",
                )
            ],
            interpretation="Synthetic independent role review.",
        )
    )
    _, decision, _ = decide(ctx, facts, rb, rr)
    assert decision["answer"] == expected
    assert decision["release_authority"] == (expected == "no")
    assert decision["observation_qualification"]["status"] == "qualified"
    if not facts:
        assert [u["uncertainty_id"] for u in decision["uncertainties"]] == ["missing_age"]


def test_actual_use_cannot_release_reserved_duration_even_with_approved_v2_hypothesis():
    ctx = duration_context(operator="le", bound=20160)
    rb = role_binding(ctx)
    rr = raw_review(ctx, rb, "actual_use_duration")
    proof, decision, pr = decide(ctx, {"requested_minutes": 20161}, rb, rr)
    assert proof["mathematical_answer"] == "no" and proof["preservation_v2_qualified"]
    assert not proof["quantity_role_qualified"] and not proof["source_hypothesis_qualified"]
    assert decision["answer"] == "abstain" and not decision["release_authority"]
    forged = copy.deepcopy(decision)
    forged.update(answer="no", release_authority=True)
    forged["sha256"] = native.digest({k: v for k, v in forged.items() if k != "sha256"})
    with pytest.raises(native.Error, match="differs from replay"):
        observation.verify_decision(
            ctx, forged, role_binding=rb, raw_preservation_review=pr, raw_role_review=rr
        )


@pytest.mark.parametrize(
    "relationship,releases", [("exact_request", True), ("minimum_coverage", False)]
)
def test_slot_minimum_transfer_depends_on_frozen_quantity_relation(relationship, releases):
    ctx, qt = quantity_pair(duration_context(operator="ge", bound=30), relationship)
    rb = role_binding(ctx)
    rr = raw_review(ctx, rb, "reserved_interval_duration", quantity_target=qt)
    proof, decision, _ = decide(ctx, {"requested_minutes": 29}, rb, rr, qt=qt)
    assert proof["mathematical_answer"] == "no"
    assert decision["release_authority"] is releases
    assert decision["answer"] == ("no" if releases else "abstain")
