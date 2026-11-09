"""V3.6 guarded-route conditional-requirement lowering controls."""

from __future__ import annotations

import copy
import importlib.util

import pytest
from app.dsl.ast import Expr
from app.translation import source_case_proof as cases
from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v36 as v36
from test_source_frontend_scoped_v35 import and_, authored_fixture

HAS_Z3 = importlib.util.find_spec("z3") is not None


def guarded_fixture(
    *,
    keep_necessary: bool = True,
    route_constant: bool = False,
    duplicate_grant: bool = False,
    quantity_role: str | None = "total_party_size",
):
    source, raw = authored_fixture(
        route_constant=route_constant,
        gap=True,
        explicit_gap_state=True,
        duplicate_grant=duplicate_grant,
        quantity_role=quantity_role,
    )
    # V3.6 tests the source-authored guarded relation directly.  The older V3.5
    # necessary-only workaround is intentionally removed from the reconstruction.
    raw["requirements"] = [
        r for r in raw["requirements"] if r["requirement_id"] != "whole_party_conditional_grant"
    ]
    raw["gaps"][0]["requirement_ids"] = []
    if not keep_necessary:
        raw["acquisition_relations"] = [
            r for r in raw["acquisition_relations"] if r["relation_id"] == "enable"
        ]
    enable = next(r for r in raw["acquisition_relations"] if r["relation_id"] == "enable")
    args = [Expr.ref("eligible"), Expr.ref("available")]
    if route_constant:
        args.append(Expr.ref("admission_free"))
    args.extend((Expr.ref("whole_party_grant"), Expr.ref("request_onsite")))
    condition = and_(*args)
    enable["condition"] = condition.model_dump(mode="json")
    if duplicate_grant:
        grant = next(r for r in raw["requirements"] if r["requirement_id"] == "complete_grant")
        grant["assertion"] = Expr(
            op="implies", antecedent=condition, consequent=Expr.ref("can_obtain")
        ).model_dump(mode="json")
    raw["source_interpretation"] = "Synthetic V3.6 guarded-route lowering control."
    return source, raw


def structural_lowering(source, raw):
    authored = v36.AuthoringInventory.model_validate(raw)
    _, substitutions, rewrites, unresolved = v36._definition_partition(source, authored)
    v36._preflight_original(source, authored, rewrites, unresolved)
    lowered = v36.v35._lowered_authoring(authored, rewrites)
    guarded = v36._route_lowerings(authored, lowered, unresolved)
    normalized, gap_rewrites, anchors = v36._normalize_inventory(authored, lowered, guarded)
    inventory, refs = v36.v34.compile_authoring_inventory(source, normalized)
    return (
        authored,
        substitutions,
        rewrites,
        guarded,
        normalized,
        gap_rewrites,
        anchors,
        inventory,
        refs,
    )


def test_guarded_enabling_route_becomes_projected_requirement_and_preserves_unknown_symbol():
    source, raw = guarded_fixture()
    authored, _, _, guarded, _, gap_rewrites, anchors, inventory, _ = structural_lowering(
        source, raw
    )
    assert len(guarded) == 1 and guarded[0].relation_id == "enable"
    item = guarded[0]
    assert item.normalized_requirement_id == "lowered_route_enable"
    assert item.action_predicate_ids == ("request_onsite",)
    assert item.unresolved_policy_predicate_ids == ("whole_party_grant",)
    assert "whole_party_grant" in native.v2.refs(item.normalized_assertion)
    assert "request_onsite" not in native.v2.refs(item.normalized_assertion)
    assert "whole_party_grant" in native.v2.refs(authored.acquisition_relations[1].condition)
    assert [r.relation_id for r in inventory.acquisition_relations] == [
        "necessary",
        "lowered_anchor_offer",
    ]
    gap = inventory.gaps[0]
    assert gap.requirement_ids == ("lowered_route_enable",)
    assert gap.acquisition_relation_ids == ("lowered_anchor_offer",)
    assert gap_rewrites[0].added_carrier_relation_ids == ("lowered_anchor_offer",)
    assert [a.relation_id for a in anchors] == ["lowered_anchor_offer"]
    assert "necessary" not in gap.acquisition_relation_ids


def test_guarded_route_gets_neutral_anchor_only_when_no_native_relation_survives():
    source, raw = guarded_fixture(keep_necessary=False)
    _, _, _, guarded, _, gap_rewrites, anchors, inventory, _ = structural_lowering(source, raw)
    assert [x.relation_id for x in guarded] == ["enable"]
    assert [x.relation_id for x in anchors] == ["lowered_anchor_offer"]
    anchor = inventory.acquisition_relations[0]
    assert anchor.relation_id == "lowered_anchor_offer"
    assert anchor.direction == "necessary" and anchor.condition == Expr.boolean(True)
    assert inventory.gaps[0].acquisition_relation_ids == ("lowered_anchor_offer",)
    assert gap_rewrites[0].added_carrier_relation_ids == ("lowered_anchor_offer",)


def test_exact_constant_lowering_composes_with_unknown_guard_without_deciding_it():
    source, raw = guarded_fixture(route_constant=True)
    _, substitutions, rewrites, guarded, _, _, _, inventory, _ = structural_lowering(source, raw)
    assert [s.symbol_id for s in substitutions] == ["admission_free"]
    assert {r.relation_id for r in rewrites} == {"necessary", "enable"}
    normalized = guarded[0].normalized_assertion
    assert "admission_free" not in native.v2.refs(normalized)
    assert "whole_party_grant" in native.v2.refs(normalized)
    # Every source assertion remains present in the native inventory.
    assert {r.requirement_id for r in inventory.requirements} >= {
        "eligibility",
        "availability",
        "admission_free_definition",
        "lowered_route_enable",
    }


def test_v36_reuses_v35_lowering_when_no_guarded_route_capability_is_needed():
    source, raw = authored_fixture()
    authored = v36.AuthoringInventory.model_validate(raw)
    (
        normalized,
        inventory,
        _refs,
        substitutions,
        rewrites,
        guarded,
        gap_rewrites,
        anchors,
        quantity_rules,
        legacy_diagnostics,
        guard_diagnostics,
        definition_checks,
        route_checks,
    ) = v36.lower_authoring_inventory(source, authored)
    old = v36.v35.lower_authoring_inventory(source, authored)
    assert normalized == old[0] and inventory == old[1]
    assert substitutions == old[3] and rewrites == old[4]
    assert quantity_rules == old[5] and legacy_diagnostics == old[6]
    assert definition_checks == old[7]
    assert guarded == gap_rewrites == anchors == guard_diagnostics == route_checks == ()


@pytest.mark.parametrize("shape", ["tautology", "bypass", "negative"])
def test_policy_guard_must_be_a_mandatory_positive_route_conjunct(shape):
    source, raw = guarded_fixture()
    enable = next(r for r in raw["acquisition_relations"] if r["relation_id"] == "enable")
    guard = Expr.ref("whole_party_grant")
    if shape == "tautology":
        guard = Expr(op="or", args=(guard, Expr(op="not", arg=guard)))
    elif shape == "bypass":
        guard = Expr(op="or", args=(guard, Expr.ref("active")))
    else:
        guard = Expr(op="not", arg=guard)
    enable["condition"] = and_(
        Expr.ref("eligible"), Expr.ref("available"), guard, Expr.ref("request_onsite")
    ).model_dump(mode="json")
    authored = v36.AuthoringInventory.model_validate(raw)
    _, _, rewrites, unresolved = v36._definition_partition(source, authored)
    v36._preflight_original(source, authored, rewrites, unresolved)
    lowered = v36.v35._lowered_authoring(authored, rewrites)
    with pytest.raises(native.Error, match="guard_gap"):
        v36._route_lowerings(authored, lowered, unresolved)


def test_unknown_guard_must_be_gap_owned_and_linked_to_the_original_route():
    source, raw = guarded_fixture()
    raw["gaps"][0]["acquisition_relation_ids"] = ["necessary"]
    authored = v36.AuthoringInventory.model_validate(raw)
    with pytest.raises(native.Error, match="guard_gap"):
        v36._definition_partition(source, authored)


@pytest.mark.parametrize("replacement", [True, False])
def test_explicit_unknown_guard_cannot_be_reclassified_as_a_constant(replacement):
    source, raw = guarded_fixture()
    raw["requirements"].append(
        dict(
            requirement_id="forced_permission",
            kind="definition",
            assertion=Expr(
                op="eq", left=Expr.ref("whole_party_grant"), right=Expr.boolean(replacement)
            ).model_dump(mode="json"),
            applies_when=dict(kind="unconditional"),
            source_quote_ids=["policy"],
            interpretation="Synthetic forbidden policy-state collapse.",
            scope=dict(program_id="offer", stage="acquisition"),
        )
    )
    authored = v36.AuthoringInventory.model_validate(raw)
    _, _, _rewrites, unresolved = v36._definition_partition(source, authored)
    assert not unresolved
    # The new lineage cannot be used simply because the route became a constant;
    # after the old V3.5 grant/gap rejection there is no guarded unknown left to
    # authorize V3.6 normalization.
    with pytest.raises(native.Error, match="guard_gap"):
        v36.lower_authoring_inventory(source, authored)


def test_nonconstant_definition_cannot_masquerade_as_unknown_policy_state():
    source, raw = guarded_fixture()
    raw["requirements"].append(
        dict(
            requirement_id="permission_cycle",
            kind="definition",
            assertion=Expr(
                op="eq",
                left=Expr.ref("whole_party_grant"),
                right=and_(Expr.ref("whole_party_grant"), Expr.ref("active")),
            ).model_dump(mode="json"),
            applies_when=dict(kind="unconditional"),
            source_quote_ids=["policy"],
            interpretation="Synthetic cycle.",
            scope=dict(program_id="offer", stage="acquisition"),
        )
    )
    authored = v36.AuthoringInventory.model_validate(raw)
    with pytest.raises(native.Error, match="definition_lowering"):
        v36._definition_partition(source, authored)


def test_generated_requirement_and_anchor_ids_are_collision_checked():
    source, raw = guarded_fixture(keep_necessary=False)
    raw["requirements"].append(
        dict(
            requirement_id="lowered_route_enable",
            kind="constraint",
            assertion=Expr(
                op="implies", antecedent=Expr.ref("can_obtain"), consequent=Expr.ref("available")
            ).model_dump(mode="json"),
            applies_when=dict(kind="unconditional"),
            source_quote_ids=["policy"],
            interpretation="Collision fixture.",
            scope=dict(program_id="offer", stage="acquisition"),
        )
    )
    authored = v36.AuthoringInventory.model_validate(raw)
    _, _, rewrites, unresolved = v36._definition_partition(source, authored)
    v36._preflight_original(source, authored, rewrites, unresolved)
    lowered = v36.v35._lowered_authoring(authored, rewrites)
    with pytest.raises(native.Error, match="route_lowering_id_collision"):
        v36._route_lowerings(authored, lowered, unresolved)


def test_only_exact_original_complete_plan_is_redundant_after_route_move():
    source, raw = guarded_fixture(duplicate_grant=True)
    _, _, _, guarded, _, _, _, inventory, _ = structural_lowering(source, raw)
    grant = next(r for r in inventory.requirements if r.requirement_id == "complete_grant")
    moved = tuple(x.original_relation for x in guarded)
    assert cases._duplicate_complete_grant(grant, inventory, moved_relations=moved)

    changed = grant.model_copy(
        update={
            "assertion": Expr(
                op="implies",
                antecedent=Expr.ref("request_onsite"),
                consequent=Expr.ref("can_obtain"),
            )
        }
    )
    assert not cases._duplicate_complete_grant(changed, inventory, moved_relations=moved)


@pytest.mark.parametrize("semantic_kind", ["observation", "action"])
def test_gap_owned_policy_guard_cannot_be_reclassified_as_native_input(semantic_kind):
    source, raw = guarded_fixture()
    guard = next(p for p in raw["predicates"] if p["predicate_id"] == "whole_party_grant")
    guard["semantic_kind"] = semantic_kind
    guard["role"] = "fact" if semantic_kind == "observation" else "derived"
    authored = v36.AuthoringInventory.model_validate(raw)
    with pytest.raises(native.Error, match="guard_gap"):
        v36.lower_authoring_inventory(source, authored)


def test_original_complete_plan_implication_is_excluded_from_guard_consistency_context():
    source, raw = guarded_fixture(duplicate_grant=True)
    _, _, _, guarded, _, _, _, inventory, _ = structural_lowering(source, raw)
    requirement = next(r for r in inventory.requirements if r.requirement_id == "complete_grant")
    predicates = {p.predicate_id: p for p in inventory.predicates}
    assert v36._is_original_complete_plan_implication(requirement, guarded[0], predicates)
    changed = requirement.model_copy(
        update={
            "assertion": Expr(
                op="implies",
                antecedent=Expr.ref("request_onsite"),
                consequent=Expr.ref("can_obtain"),
            )
        }
    )
    assert not v36._is_original_complete_plan_implication(changed, guarded[0], predicates)


def test_unrelated_action_constraint_remains_blocking_after_route_move():
    source, raw = guarded_fixture()
    raw["requirements"].append(
        dict(
            requirement_id="unrelated_action_constraint",
            kind="constraint",
            assertion=Expr(
                op="implies",
                antecedent=Expr.ref("request_onsite"),
                consequent=Expr.ref("available"),
            ).model_dump(mode="json"),
            applies_when=dict(kind="unconditional"),
            source_quote_ids=["policy"],
            interpretation="Synthetic unrelated action constraint.",
            scope=dict(program_id="offer", stage="acquisition"),
        )
    )
    _, _, _, guarded, _, _, _, inventory, _ = structural_lowering(source, raw)
    with pytest.raises(native.Error, match="case_fragment"):
        cases._validate_reviewed_case_fragment(
            source,
            inventory,
            allow_duplicate_complete_grants=True,
            duplicate_grant_moved_relations=tuple(x.original_relation for x in guarded),
        )


def native_review_for(source, freeze, request):
    inventory = freeze.native_inventory
    native_request = request.native_review_request
    return native.Review(
        source_request_sha256=source.request_sha256,
        review_request_sha256=native_request.request_sha256,
        target_sha256=source.target.target_sha256,
        inventory_sha256=native.digest(inventory),
        reviewed_predicate_ids=[p.predicate_id for p in inventory.predicates],
        reviewed_requirement_ids=[r.requirement_id for r in inventory.requirements],
        reviewed_program_ids=[p.program_id for p in inventory.programs],
        reviewed_fact_request_ids=[f.request_id for f in inventory.fact_requests],
        reviewed_policy_gap_ids=[g.gap_id for g in inventory.gaps],
        reviewed_alternative_ids=[a.group_id for a in inventory.alternatives],
        reviewed_acquisition_relation_ids=[r.relation_id for r in inventory.acquisition_relations],
        classification_complete=True,
        findings=[],
        interpretation="Synthetic independent V3.6 source review.",
    )


def guarded_context():
    source, raw = guarded_fixture()
    request = v36.make_authoring_request(source)
    raw_author = v36.canonical_bytes(raw)
    freeze = v36.materialize_authoring_reply(source, request, raw_author)
    review_request = v36.make_review_request(
        source, freeze, authoring_request=request, raw_response=raw_author
    )
    review = native_review_for(source, freeze, review_request)
    return cases.GuardedLoweredReviewedSourceContext(
        source=source,
        authoring_request=request,
        raw_author_response=raw_author,
        inventory_freeze=freeze,
        review_request=review_request,
        raw_review_response=native.canonical_bytes(
            v36.ReviewResponse(request_sha256=review_request.request_sha256, source_review=review)
        ),
    )


def approved_effect(context):
    effect = cases.GapEffect(
        gap_id="whole_party_sufficiency",
        effect_class="value_only",
        unresolved_predicate_ids=("whole_party_grant",),
        source_quote_ids=("policy",),
        basis="Synthetic independently reviewed value-only policy gap.",
    )
    envelope = cases.make_reviewed_envelope(context, (effect,))
    request = cases.make_reviewed_effect_review_request(context, envelope)
    review = cases.ReviewedEffectReview(
        request_sha256=request.request_sha256,
        effect_review=cases.EffectReview(
            envelope_sha256=envelope.envelope_sha256,
            reviewed_gap_ids=(effect.gap_id,),
            approved=True,
            findings=(),
            interpretation="Synthetic independent effect restriction review.",
        ),
    )
    return envelope, native.canonical_bytes(review)


@pytest.mark.skipif(not HAS_Z3, reason="z3 Python binding unavailable in this sandbox")
def test_unknown_permission_stays_unknown_but_capacity_violation_is_fixed_no():
    context = guarded_context()
    envelope, raw_effect_review = approved_effect(context)
    unknown = cases.prove_reviewed_case(
        context,
        envelope,
        {"active": True, "count": 1, "available": True},
        raw_effect_review=raw_effect_review,
    )
    assert unknown["mathematical_answer"] == "unknown"
    assert unknown["source_hypothesis_qualified"]
    assert {x["status"] for x in unknown["policy_value_checks"]} == {"sat"}

    fixed_no = cases.prove_reviewed_case(
        context,
        envelope,
        {"active": True, "count": 6, "available": True},
        raw_effect_review=raw_effect_review,
    )
    assert fixed_no["mathematical_answer"] == "no"
    assert fixed_no["source_hypothesis_qualified"]
    cases.verify_reviewed_case(context, envelope, fixed_no, raw_effect_review=raw_effect_review)


@pytest.mark.skipif(not HAS_Z3, reason="z3 Python binding unavailable in this sandbox")
def test_total_party_zero_still_rejects_and_v4_decision_replays():
    from bench import source_case_observation_bridge as bridge

    context = guarded_context()
    envelope, raw_effect_review = approved_effect(context)
    with pytest.raises(native.Error, match="observation_domain"):
        cases.prove_reviewed_case(
            context,
            envelope,
            {"active": True, "count": 0, "available": True},
            raw_effect_review=raw_effect_review,
        )
    proof = cases.prove_reviewed_case(
        context,
        envelope,
        {"active": True, "count": 6, "available": True},
        raw_effect_review=raw_effect_review,
    )
    decision = bridge.qualify_reviewed_structured_case(
        context,
        envelope,
        proof,
        native.canonical_bytes({"active": True, "count": 6, "available": True}),
        case_id="v36_guarded_capacity",
        quantifier="all",
        raw_effect_review=raw_effect_review,
    )
    assert proof["protocol"] == "source-case-proof-v4"
    assert decision["protocol"] == "structured-source-case-decision-v4"
    assert decision["answer"] == "no" and decision["release_authority"]
    bridge.verify_reviewed_decision(
        context, envelope, decision, raw_effect_review=raw_effect_review
    )


def test_moved_route_does_not_exempt_gap_linked_unguarded_sibling():
    source, raw = guarded_fixture()
    sibling = copy.deepcopy(
        next(r for r in raw["acquisition_relations"] if r["relation_id"] == "enable")
    )
    sibling["relation_id"] = "unguarded_bypass"
    sibling["condition"] = and_(
        Expr.ref("eligible"), Expr.ref("available"), Expr.ref("request_onsite")
    ).model_dump(mode="json")
    raw["acquisition_relations"].append(sibling)
    raw["gaps"][0]["acquisition_relation_ids"].append("unguarded_bypass")
    with pytest.raises(native.Error, match="grant_gap"):
        v36.materialize_authoring_reply(
            source, v36.make_authoring_request(source), v36.canonical_bytes(raw)
        )


@pytest.mark.parametrize("value", [True, False])
def test_second_unknown_cannot_launder_a_constant_gap_owned_guard(value):
    source, raw = guarded_fixture()
    other = copy.deepcopy(
        next(p for p in raw["predicates"] if p["predicate_id"] == "whole_party_grant")
    )
    other.update(predicate_id="other_unknown", symbol_id="other_unknown")
    raw["predicates"].append(other)
    enable = next(r for r in raw["acquisition_relations"] if r["relation_id"] == "enable")
    enable["condition"]["args"].append(Expr.ref("other_unknown").model_dump(mode="json"))
    raw["gaps"][0]["predicate_ids"].append("other_unknown")
    raw["requirements"].append(
        dict(
            requirement_id="known_guard",
            kind="definition",
            assertion=Expr(
                op="eq", left=Expr.ref("whole_party_grant"), right=Expr.boolean(value)
            ).model_dump(mode="json"),
            source_quote_ids=["policy"],
            interpretation="Contradicts asserted policy uncertainty.",
            scope=dict(program_id="offer", stage="acquisition"),
        )
    )
    with pytest.raises(native.Error, match="guard_gap"):
        v36.materialize_authoring_reply(
            source, v36.make_authoring_request(source), v36.canonical_bytes(raw)
        )


def test_contradictory_guarded_plan_is_not_accepted_vacuously():
    source, raw = guarded_fixture()
    enable = next(r for r in raw["acquisition_relations"] if r["relation_id"] == "enable")
    enable["condition"]["args"].append(
        Expr(op="not", arg=Expr.ref("whole_party_grant")).model_dump(mode="json")
    )
    with pytest.raises(native.Error, match="guard_gap"):
        v36.materialize_authoring_reply(
            source, v36.make_authoring_request(source), v36.canonical_bytes(raw)
        )


def test_guard_mandatory_in_every_disjunction_branch_is_preserved():
    source, raw = guarded_fixture()
    enable = next(r for r in raw["acquisition_relations"] if r["relation_id"] == "enable")
    branch = Expr.model_validate(enable["condition"])
    enable["condition"] = Expr(op="or", args=(branch, and_(branch, Expr.boolean(True)))).model_dump(
        mode="json"
    )
    freeze = v36.materialize_authoring_reply(
        source, v36.make_authoring_request(source), v36.canonical_bytes(raw)
    )
    assert freeze.guard_gap_diagnostics[0].explicit_policy_predicate_ids == ("whole_party_grant",)


@pytest.mark.parametrize("timeout", [0, -1, True, "2000", 60001])
def test_guarded_lowering_requires_a_bounded_solver_budget(timeout):
    source, raw = guarded_fixture()
    with pytest.raises(native.Error, match="solver_budget"):
        v36.materialize_authoring_reply(
            source,
            v36.make_authoring_request(source),
            v36.canonical_bytes(raw),
            equivalence_timeout_ms=timeout,
        )


def test_mixed_literal_and_nonliteral_constant_owners_are_rejected():
    source, raw = guarded_fixture(route_constant=True)
    definition = copy.deepcopy(
        next(r for r in raw["requirements"] if r["requirement_id"] == "admission_free_definition")
    )
    definition["requirement_id"] = "other_free_definition"
    definition["assertion"]["right"] = Expr.ref("active").model_dump(mode="json")
    raw["requirements"].append(definition)
    with pytest.raises(native.Error, match="definition_ownership"):
        v36.materialize_authoring_reply(
            source, v36.make_authoring_request(source), v36.canonical_bytes(raw)
        )


def test_multiple_eligibility_routes_get_distinct_neutral_anchor_ids():
    source, raw = guarded_fixture(keep_necessary=False)
    predicate = copy.deepcopy(next(p for p in raw["predicates"] if p["predicate_id"] == "eligible"))
    predicate.update(predicate_id="eligible_other", symbol_id="eligible_other")
    raw["predicates"].append(predicate)
    definition = copy.deepcopy(raw["requirements"][0])
    definition["requirement_id"] = "other_eligibility"
    definition["assertion"]["left"] = Expr.ref("eligible_other").model_dump(mode="json")
    raw["requirements"].append(definition)
    relation = copy.deepcopy(raw["acquisition_relations"][0])
    relation.update(
        relation_id="other_enable",
        eligibility_predicate_id="eligible_other",
        requirement_ids=["other_eligibility", "availability"],
    )
    relation["condition"]["args"][0] = Expr.ref("eligible_other").model_dump(mode="json")
    raw["acquisition_relations"].append(relation)
    raw["gaps"][0]["acquisition_relation_ids"].append("other_enable")
    _, _, _, _, _, _, anchors, _, _ = structural_lowering(source, raw)
    assert len(anchors) == 2 and len({a.relation_id for a in anchors}) == 2


def test_preflight_preserves_integer_comparisons_in_guarded_route_conditions():
    source, raw = guarded_fixture()
    enable = next(r for r in raw["acquisition_relations"] if r["relation_id"] == "enable")
    enable["condition"]["args"].append(
        Expr(op="le", left=Expr.ref("count"), right=Expr.integer(5)).model_dump(mode="json")
    )
    freeze = v36.materialize_authoring_reply(
        source, v36.make_authoring_request(source), v36.canonical_bytes(raw)
    )
    assert "count" in native.v2.refs(freeze.guarded_route_lowerings[0].projected_condition)
