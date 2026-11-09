"""Native V4 proof and observation replay, including dependency-only clearance."""

import copy

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_preservation_adjudication as adjudication
from app.translation import source_primitive_preservation_v4 as v4
from app.translation import source_quantity_role_binding as roles
from test_source_measurement_binding import typed_context
from test_source_primitive_preservation_v4 import combined_review
from test_source_quantity_role_binding import duration_context, quantity_pair, role_binding

from bench import source_primitive_preservation_observation_v4 as observation


def decide(ctx, facts, rb, raw, *, qt=None, dependencies=None):
    kwargs = dict(
        role_binding=rb, raw_review=raw, quantity_target=qt, source_adjudications=dependencies
    )
    proof = v4.prove_case(ctx, facts, **kwargs)
    v4.verify_case(ctx, proof, **kwargs)
    decision = observation.qualify_structured_case(
        ctx,
        proof,
        native.canonical_bytes(facts),
        case_id="native_v4",
        quantifier="individual",
        **kwargs,
    )
    observation.verify_decision(ctx, decision, **kwargs)
    assert not proof["release_authority"] and not decision["candidate_dispatch_authorized"]
    return proof, decision


@pytest.mark.parametrize(
    "facts,answer", [({"age": 11}, "no"), ({"age": 12}, "abstain"), ({}, "abstain")]
)
def test_age_native_release_and_decision_replay(facts, answer):
    ctx = typed_context()
    rb = roles.make_binding_set(
        ctx, [dict(measurement_id="age", target_role="age_at_reference_time")]
    )
    raw = combined_review(ctx, rb, "age_at_reference_time")
    _, decision = decide(ctx, facts, rb, raw)
    assert decision["answer"] == answer
    assert decision["release_authority"] == (answer == "no")
    forged = copy.deepcopy(decision)
    forged["release_authority"] = not decision["release_authority"]
    forged["sha256"] = native.digest({k: v for k, v in forged.items() if k != "sha256"})
    with pytest.raises(native.Error, match="differs from replay"):
        observation.verify_decision(ctx, forged, role_binding=rb, raw_review=raw)


@pytest.mark.parametrize(
    "relation,releases", [("exact_request", True), ("minimum_coverage", False)]
)
def test_duration_role_transfer_still_uses_code_owned_relationship(relation, releases):
    ctx, qt = quantity_pair(duration_context(operator="ge", bound=30), relation)
    rb = role_binding(ctx)
    raw = combined_review(ctx, rb, "reserved_interval_duration", quantity_target=qt)
    proof, decision = decide(ctx, {"requested_minutes": 29}, rb, raw, qt=qt)
    assert proof["mathematical_answer"] == "no"
    assert decision["release_authority"] == releases


def test_actual_use_cannot_authorize_requested_duration_through_native_release():
    ctx = duration_context(operator="le", bound=20160)
    rb = role_binding(ctx)
    raw = combined_review(ctx, rb, "actual_use_duration")
    proof, decision = decide(ctx, {"requested_minutes": 20161}, rb, raw)
    assert proof["mathematical_answer"] == "no"
    assert not proof["quantity_role_qualified"]
    assert decision["answer"] == "abstain" and not decision["release_authority"]


@pytest.mark.parametrize(
    "outcome,clears",
    [("cannot_weaken_bound", True), ("unknown", False), ("concrete_override", False)],
)
def test_dependency_clearance_native_release_preserves_unrelated_blockers(outcome, clears):
    ctx = typed_context()
    rb = roles.make_binding_set(
        ctx, [dict(measurement_id="age", target_role="age_at_reference_time")]
    )
    draft = dict(
        finding_id="named_dependency",
        instrument_name="Fixture external instrument",
        precedence_trigger_quote_ids=["policy"],
        affected_claim_ids=["minimum_age"],
        missing_applicability_fact="Fixture applicability missing.",
        reason="Synthetic gate test.",
    )
    raw = combined_review(ctx, rb, "age_at_reference_time", needs_source=[draft])
    item = v4._review(ctx, rb, raw, None)[3][0]
    text = "Only the fixture's named target applicability is adjudicated here."
    primary = adjudication.freeze_primary_material(
        item,
        source_locator="fixture:primary",
        source_text=text,
        citation_catalog=[dict(citation_id="primary", start=0, end=len(text), quote=text)],
    )
    request = adjudication.make_adjudication_request(item, primary)
    reply = native.canonical_bytes(
        dict(
            protocol=adjudication.ADJUDICATION_PROTOCOL,
            request_sha256=request.request_sha256,
            finding_sha256=item.finding_sha256,
            material_sha256=primary.material_sha256,
            outcome=outcome,
            source_quote_ids=["primary"],
            reason="Fixture-only cited outcome.",
            concrete_override_effect="Fixture bound can weaken."
            if outcome == "concrete_override"
            else None,
        )
    )
    blocked, blocked_decision = decide(ctx, {"age": 11}, rb, raw)
    assert not blocked["source_hypothesis_qualified"] and blocked_decision["answer"] == "abstain"
    proof, decision = decide(
        ctx, {"age": 11}, rb, raw, dependencies={item.finding_id: (primary, reply)}
    )
    assert proof["source_dependencies_qualified"] == clears
    assert decision["release_authority"] == clears
    # A dependent claim left unknown is a separate blocker, not automatically cleared.
    unknown_raw = combined_review(
        ctx, rb, "age_at_reference_time", preservation_status="unknown", needs_source=[draft]
    )
    unknown, unknown_decision = decide(
        ctx, {"age": 11}, rb, unknown_raw, dependencies={item.finding_id: (primary, reply)}
    )
    assert "claim:minimum_age:unknown" in unknown["blocking_reasons"]
    assert not unknown["source_hypothesis_qualified"] and unknown_decision["answer"] == "abstain"
