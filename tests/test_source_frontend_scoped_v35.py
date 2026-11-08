"""Prospective V3.5 lowering/domain controls; no live source calls."""

from __future__ import annotations

import copy
import importlib.util

import pytest
from app.dsl.ast import Expr
from app.translation import source_case_proof as cases
from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v34 as v34
from app.translation import source_frontend_scoped_v35 as v35


def and_(*args: Expr) -> Expr:
    return Expr(op="and", args=args)


def authored_fixture(
    *,
    route_constant: bool = False,
    quantity_role: str | None = None,
    necessary_only: bool = False,
    gap: bool = False,
    explicit_gap_state: bool = False,
    duplicate_grant: bool = False,
) -> tuple[native.Discovery, dict]:
    policy = (
        "Eligible visitors may use the offered ticket route when tickets are available. "
        "Counts and any unresolved whole-party permission are stated separately."
    )
    target = native.TargetBinding(
        target_sha256="c" * 64,
        output_symbol_id="answer",
        output_description="Can I obtain tickets?",
        query=Expr.ref("answer"),
        program_id="offer",
        stages=["eligibility", "acquisition"],
        question_kind="feasible_acquisition",
    )
    source = native.make_source_request(
        target,
        policy_text=policy,
        citation_catalog=[dict(citation_id="policy", start=0, end=len(policy), quote=policy)],
    )
    predicates = [
        dict(
            predicate_id=pid,
            symbol_id=pid,
            sort=sort,
            role="fact" if semantic == "observation" else "derived",
            semantic_kind=semantic,
            value_domain=domain,
            description=pid,
            source_quote_ids=["policy"],
        )
        for pid, sort, semantic, domain in [
            ("active", "Bool", "observation", "boolean"),
            ("count", "Int", "observation", "integer"),
            ("available", "Bool", "observation", "boolean"),
            ("request_onsite", "Bool", "action", "boolean"),
            ("eligible", "Bool", "derived", "boolean"),
            ("can_obtain", "Bool", "derived", "boolean"),
            ("ticket_issued", "Bool", "result", "boolean"),
        ]
    ]
    if route_constant:
        predicates.append(
            dict(
                predicate_id="admission_free",
                symbol_id="admission_free",
                sort="Bool",
                role="derived",
                semantic_kind="derived",
                value_domain="boolean",
                description="Whether admission itself is free.",
                source_quote_ids=["policy"],
            )
        )
    if explicit_gap_state:
        predicates.append(
            dict(
                predicate_id="whole_party_grant",
                symbol_id="whole_party_grant",
                sort="Bool",
                role="derived",
                semantic_kind="derived",
                value_domain="boolean",
                description="Whether one requester may acquire the whole party's tickets.",
                source_quote_ids=["policy"],
            )
        )

    eligibility = Expr(
        op="eq",
        left=Expr.ref("eligible"),
        right=and_(
            Expr.ref("active"),
            Expr(op="le", left=Expr.ref("count"), right=Expr.integer(5)),
        ),
    )
    availability = Expr(
        op="implies", antecedent=Expr.ref("can_obtain"), consequent=Expr.ref("available")
    )
    requirements = [
        dict(
            requirement_id="eligibility",
            kind="definition",
            assertion=eligibility.model_dump(mode="json"),
            applies_when=dict(kind="unconditional"),
            source_quote_ids=["policy"],
            interpretation="Eligibility definition.",
            scope=dict(program_id="offer", stage="eligibility"),
        ),
        dict(
            requirement_id="availability",
            kind="prerequisite",
            assertion=availability.model_dump(mode="json"),
            applies_when=dict(kind="unconditional"),
            source_quote_ids=["policy"],
            interpretation="Availability is necessary for acquisition.",
            scope=dict(program_id="offer", stage="acquisition"),
        ),
    ]
    if route_constant:
        requirements.append(
            dict(
                requirement_id="admission_free_definition",
                kind="definition",
                assertion=Expr(
                    op="eq", left=Expr.ref("admission_free"), right=Expr.boolean(True)
                ).model_dump(mode="json"),
                applies_when=dict(kind="unconditional"),
                source_quote_ids=["policy"],
                interpretation="Admission is free.",
                scope=dict(program_id="offer", stage="acquisition"),
            )
        )
    if explicit_gap_state:
        grant = Expr(
            op="implies",
            antecedent=and_(
                Expr.ref("eligible"), Expr.ref("available"), Expr.ref("whole_party_grant")
            ),
            consequent=Expr.ref("can_obtain"),
        )
        requirements.append(
            dict(
                requirement_id="whole_party_conditional_grant",
                kind="prerequisite",
                assertion=grant.model_dump(mode="json"),
                applies_when=dict(kind="unconditional"),
                source_quote_ids=["policy"],
                interpretation="Acquisition is enabled only if the unresolved whole-party grant holds.",
                scope=dict(program_id="offer", stage="acquisition"),
            )
        )

    condition_args = [Expr.ref("eligible"), Expr.ref("available")]
    if route_constant:
        condition_args.append(Expr.ref("admission_free"))
    common = dict(
        scope=dict(program_id="offer", stage="acquisition"),
        eligibility_predicate_id="eligible",
        feasibility_predicate_id="can_obtain",
        result_predicate_id="ticket_issued",
        requirement_ids=["eligibility", "availability"],
        source_quote_ids=["policy"],
        interpretation="Synthetic route.",
    )
    relations = [
        dict(
            **common,
            relation_id="necessary",
            direction="necessary",
            condition=and_(*condition_args).model_dump(mode="json"),
        )
    ]
    if not necessary_only:
        enable_args = [*condition_args, Expr.ref("request_onsite")]
        if duplicate_grant:
            duplicate = Expr(
                op="implies",
                antecedent=and_(*enable_args),
                consequent=Expr.ref("can_obtain"),
            )
            requirements.append(
                dict(
                    requirement_id="complete_grant",
                    kind="constraint",
                    assertion=duplicate.model_dump(mode="json"),
                    applies_when=dict(kind="unconditional"),
                    source_quote_ids=["policy"],
                    interpretation="Redundant complete-plan grant.",
                    scope=dict(program_id="offer", stage="acquisition"),
                )
            )
            common["requirement_ids"] = ["eligibility", "availability", "complete_grant"]
        relations.append(
            dict(
                **common,
                relation_id="enable",
                direction="enables",
                condition=and_(*enable_args).model_dump(mode="json"),
            )
        )

    gaps = []
    if gap:
        gap_relation = "necessary" if necessary_only else "enable"
        gaps.append(
            dict(
                gap_id="whole_party_sufficiency",
                owner="policy_semantics",
                scope=dict(program_id="offer", stage="acquisition"),
                kind="missing_rule",
                unresolved_rule="Whether one requester may acquire the whole party's tickets is unresolved.",
                predicate_ids=["whole_party_grant"] if explicit_gap_state else [],
                requirement_ids=["whole_party_conditional_grant"] if explicit_gap_state else [],
                acquisition_relation_ids=[gap_relation],
                source_quote_ids=["policy"],
                reason="Whole-party grant sufficiency is not established.",
            )
        )

    raw = dict(
        source_request_sha256=source.request_sha256,
        target_sha256=target.target_sha256,
        citation_catalog_sha256=source.citation_catalog_sha256,
        predicates=predicates,
        programs=[dict(program_id="offer", description="Offer", source_quote_ids=["policy"])],
        requirements=requirements,
        fact_requests=[],
        gaps=gaps,
        alternatives=[],
        acquisition_relations=relations,
        source_interpretation="Synthetic V3.5 lowering control.",
        quantity_semantics=[],
    )
    if quantity_role is not None:
        raw["quantity_semantics"] = [
            dict(
                predicate_id="count",
                role=quantity_role,
                target_sha256=target.target_sha256,
                requirement_ids=["eligibility"],
                source_quote_ids=["policy"],
                interpretation="Explicit count semantics for this source/target.",
            )
        ]
    return source, raw


def compile_without_equivalence(source: native.Discovery, raw: dict):
    authored = v35.AuthoringInventory.model_validate(raw)
    _, substitutions, rewrites = v35._definition_substitutions(source, authored)
    lowered = v35._lowered_authoring(authored, rewrites)
    native_inventory, refs = v34.compile_authoring_inventory(source, lowered)
    return authored, substitutions, rewrites, lowered, native_inventory, refs


def test_getty_shaped_constant_is_lowered_before_unchanged_native_validation():
    source, raw = authored_fixture(route_constant=True)
    authored, substitutions, rewrites, lowered, inventory, _ = compile_without_equivalence(
        source, raw
    )
    assert [s.symbol_id for s in substitutions] == ["admission_free"]
    assert len(rewrites) == 2
    enable = next(r for r in inventory.acquisition_relations if r.relation_id == "enable")
    assert "admission_free" not in native.v2.refs(enable.condition)
    assert "admission_free" in native.v2.refs(authored.acquisition_relations[1].condition)
    # Every source predicate and assertion is retained; only route-condition occurrences change.
    assert [p.predicate_id for p in inventory.predicates] == [
        p.predicate_id for p in authored.predicates
    ]
    assert [r.assertion for r in inventory.requirements] == [
        r.assertion for r in authored.requirements
    ]
    assert (
        lowered.requirements
        == v34.AuthoringInventory.model_validate(
            authored.model_dump(mode="json", exclude={"quantity_semantics"})
        ).requirements
    )


@pytest.mark.parametrize(
    "mutation,code",
    [
        ("conditional", "definition_lowering"),
        ("dependency", "definition_lowering"),
        ("ambiguous", "definition_ownership"),
        ("conflicting", "definition_conflict"),
        ("observation", "definition_lowering"),
        ("action", "definition_lowering"),
        ("result", "definition_lowering"),
        ("scope", "definition_scope"),
    ],
)
def test_disallowed_route_substitutions_fail_closed(mutation, code):
    source, raw = authored_fixture(route_constant=True)
    definition = next(
        r for r in raw["requirements"] if r["requirement_id"] == "admission_free_definition"
    )
    predicate = next(p for p in raw["predicates"] if p["predicate_id"] == "admission_free")
    if mutation == "conditional":
        definition["applies_when"] = dict(
            kind="conditional", expression=Expr.ref("active").model_dump(mode="json")
        )
    elif mutation == "dependency":
        definition["assertion"] = Expr(
            op="eq", left=Expr.ref("admission_free"), right=Expr.ref("active")
        ).model_dump(mode="json")
    elif mutation in {"ambiguous", "conflicting"}:
        other = copy.deepcopy(definition)
        other["requirement_id"] = "admission_free_definition_2"
        if mutation == "conflicting":
            other["assertion"] = Expr(
                op="eq", left=Expr.ref("admission_free"), right=Expr.boolean(False)
            ).model_dump(mode="json")
        raw["requirements"].append(other)
    elif mutation in {"observation", "action", "result"}:
        predicate["semantic_kind"] = mutation
        predicate["role"] = "fact" if mutation == "observation" else "derived"
    elif mutation == "scope":
        definition["scope"] = dict(program_id="offer", stage="use")
    authored = v35.AuthoringInventory.model_validate(raw)
    with pytest.raises(native.Error, match=code):
        v35._definition_substitutions(source, authored)


def test_exception_modified_constant_is_not_lowered():
    source, raw = authored_fixture(route_constant=True)
    raw["requirements"].append(
        dict(
            requirement_id="free_exception",
            kind="exception",
            assertion=Expr.ref("active").model_dump(mode="json"),
            applies_when=dict(kind="unconditional"),
            source_quote_ids=["policy"],
            interpretation="Synthetic exception.",
            scope=dict(program_id="offer", stage="acquisition"),
            exception_links=[
                dict(
                    requirement_id="admission_free_definition",
                    source_quote_ids=["policy"],
                    basis="Exception modifies the constant definition.",
                )
            ],
        )
    )
    authored = v35.AuthoringInventory.model_validate(raw)
    with pytest.raises(native.Error, match="definition_lowering"):
        v35._definition_substitutions(source, authored)


def test_quantity_roles_derive_domains_without_rewriting_native_count_types():
    source, raw = authored_fixture(quantity_role="total_party_size")
    request = v35.make_authoring_request(source)
    freeze = v35.materialize_authoring_reply(source, request, v35.canonical_bytes(raw))
    rule = freeze.quantity_domain_rules[0]
    assert rule.minimum == 1 and rule.role == "total_party_size"
    assert (
        next(
            p for p in freeze.native_inventory.predicates if p.predicate_id == "count"
        ).value_domain
        == "integer"
    )
    with pytest.raises(native.Error, match="observation_domain"):
        v35.validate_quantity_observations(freeze, {"count": 0})
    v35.validate_quantity_observations(freeze, {"count": 1})


@pytest.mark.parametrize("role,minimum", [("accompanying_guests", 0), ("ticket_quantity", 0)])
def test_nonnegative_quantity_roles_allow_zero(role, minimum):
    source, raw = authored_fixture(quantity_role=role)
    freeze = v35.materialize_authoring_reply(
        source, v35.make_authoring_request(source), v35.canonical_bytes(raw)
    )
    assert freeze.quantity_domain_rules[0].minimum == minimum
    v35.validate_quantity_observations(freeze, {"count": 0})


def test_quantity_semantics_are_bound_to_target_citations_and_linked_use():
    source, raw = authored_fixture(quantity_role="total_party_size")
    raw["quantity_semantics"][0]["target_sha256"] = "d" * 64
    with pytest.raises(native.Error, match="quantity_binding"):
        v35._quantity_rules(source, v35.AuthoringInventory.model_validate(raw))

    source, raw = authored_fixture(quantity_role="total_party_size")
    raw["quantity_semantics"][0]["requirement_ids"] = ["availability"]
    with pytest.raises(native.Error, match="quantity_binding"):
        v35._quantity_rules(source, v35.AuthoringInventory.model_validate(raw))


def test_unresolved_sufficiency_cannot_coexist_with_complete_enabling_relation():
    source, raw = authored_fixture(gap=True)
    authored = v35.AuthoringInventory.model_validate(raw)
    lowered = v35._lowered_authoring(authored, ())
    inventory, _ = v34.compile_authoring_inventory(source, lowered)
    with pytest.raises(native.Error, match="grant_gap"):
        v35._grant_gap_checks(inventory)


def test_necessary_only_gap_can_bind_explicit_derived_policy_state():
    source, raw = authored_fixture(necessary_only=True, gap=True, explicit_gap_state=True)
    authored = v35.AuthoringInventory.model_validate(raw)
    lowered = v35._lowered_authoring(authored, ())
    inventory, _ = v34.compile_authoring_inventory(source, lowered)
    diagnostics = v35._grant_gap_checks(inventory)
    assert diagnostics[0].relation_id == "necessary"
    assert diagnostics[0].explicit_policy_predicate_ids == ("whole_party_grant",)
    # The derived state remains unknown source state; it is not rewritten into a primitive fact.
    assert (
        next(p for p in inventory.predicates if p.predicate_id == "whole_party_grant").semantic_kind
        == "derived"
    )


def test_exact_duplicate_complete_grant_is_supported_but_not_compiled_twice():
    source, raw = authored_fixture(route_constant=True, duplicate_grant=True)
    authored = v35.AuthoringInventory.model_validate(raw)
    _, _, rewrites = v35._definition_substitutions(source, authored)
    lowered = v35._lowered_authoring(authored, rewrites)
    inventory, _ = v34.compile_authoring_inventory(source, lowered)
    originals = {rewrite.relation_id: rewrite.original_condition for rewrite in rewrites}
    cases._validate_reviewed_case_fragment(
        source,
        inventory,
        allow_duplicate_complete_grants=True,
        duplicate_grant_original_conditions=originals,
    )
    formula = cases.compile_case_formula(
        source,
        inventory,
        {},
        allow_duplicate_complete_grants=True,
        duplicate_grant_original_conditions=originals,
    )
    ids = {rule.rule_id for rule in formula.rules}
    assert "sf_acquisition_enable" in ids
    assert "source_requirement_complete_grant" not in ids


def test_separate_action_constraint_remains_blocked():
    source, raw = authored_fixture()
    raw["predicates"].append(
        dict(
            predicate_id="desk_open",
            symbol_id="desk_open",
            sort="Bool",
            role="fact",
            semantic_kind="observation",
            value_domain="boolean",
            description="Desk open.",
            source_quote_ids=["policy"],
        )
    )
    raw["requirements"].append(
        dict(
            requirement_id="desk_constraint",
            kind="constraint",
            assertion=Expr(
                op="implies",
                antecedent=Expr.ref("request_onsite"),
                consequent=Expr.ref("desk_open"),
            ).model_dump(mode="json"),
            applies_when=dict(kind="unconditional"),
            source_quote_ids=["policy"],
            interpretation="Desk must be open for onsite request.",
            scope=dict(program_id="offer", stage="acquisition"),
        )
    )
    authored = v35.AuthoringInventory.model_validate(raw)
    lowered = v35._lowered_authoring(authored, ())
    inventory, _ = v34.compile_authoring_inventory(source, lowered)
    with pytest.raises(native.Error, match="case_fragment"):
        cases._validate_reviewed_case_fragment(source, inventory)


@pytest.mark.skipif(importlib.util.find_spec("z3") is None, reason="z3 Python binding unavailable")
def test_native_equivalence_and_complete_lowering_replay_reject_rehashed_mutation():
    source, raw = authored_fixture(route_constant=True)
    request = v35.make_authoring_request(source)
    raw_response = v35.canonical_bytes(raw)
    freeze = v35.materialize_authoring_reply(source, request, raw_response)
    assert freeze.equivalence_checks[0].observed == "unsat"
    review_request = v35.make_review_request(
        source, freeze, authoring_request=request, raw_response=raw_response
    )
    assert review_request.lowering_freeze == freeze
    assert review_request.native_review_request.source_inventory == freeze.native_inventory

    changed = freeze.model_dump(mode="json")
    changed["route_rewrites"][0]["lowered_condition"] = Expr.boolean(False).model_dump(mode="json")
    changed["route_rewrites"][0]["lowered_condition_sha256"] = v35.digest(Expr.boolean(False))
    changed["freeze_sha256"] = v35.digest(
        {k: v for k, v in changed.items() if k != "freeze_sha256"}
    )
    forged = v35.LoweringFreeze.model_validate(changed)
    with pytest.raises(native.Error, match="authoring_replay"):
        v35.verify_materialization(source, request, raw_response, forged)


def native_review_for(
    source: native.Discovery,
    freeze: v35.LoweringFreeze,
    request: v35.ReviewRequest,
) -> native.Review:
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
        interpretation="Synthetic independent review control.",
    )


def lowered_context(*, quantity_role: str | None = None) -> cases.LoweredReviewedSourceContext:
    source, raw = authored_fixture(quantity_role=quantity_role)
    request = v35.make_authoring_request(source)
    raw_author = v35.canonical_bytes(raw)
    freeze = v35.materialize_authoring_reply(source, request, raw_author)
    review_request = v35.make_review_request(
        source, freeze, authoring_request=request, raw_response=raw_author
    )
    review = native_review_for(source, freeze, review_request)
    return cases.LoweredReviewedSourceContext(
        source=source,
        authoring_request=request,
        raw_author_response=raw_author,
        inventory_freeze=freeze,
        review_request=review_request,
        raw_review_response=native.canonical_bytes(
            v35.ReviewResponse(request_sha256=review_request.request_sha256, source_review=review)
        ),
    )


def test_lowered_review_packet_exposes_original_native_and_replay_lineage():
    context = lowered_context(quantity_role="accompanying_guests")
    review = cases.verify_reviewed_context(context)
    assert review.inventory_sha256 == context.inventory_freeze.native_inventory_sha256
    assert context.review_request.lowering_freeze.authored_inventory.quantity_semantics
    assert (
        context.review_request.native_review_request.source_inventory
        == context.inventory_freeze.native_inventory
    )
    assert cases.reviewed_inventory(context) == context.inventory_freeze.native_inventory
    envelope = cases.make_reviewed_envelope(context)
    effect_request = cases.make_reviewed_effect_review_request(context, envelope)
    assert (
        effect_request.native_source_review_request == context.review_request.native_review_request
    )


def test_total_party_zero_is_rejected_before_policy_solving():
    context = lowered_context(quantity_role="total_party_size")
    envelope = cases.make_reviewed_envelope(context)
    with pytest.raises(native.Error, match="observation_domain"):
        cases.prove_reviewed_case(context, envelope, {"count": 0, "active": True})


def test_explicit_gap_state_remains_in_case_formula_and_is_not_a_primitive_observation():
    source, raw = authored_fixture(necessary_only=True, gap=True, explicit_gap_state=True)
    authored = v35.AuthoringInventory.model_validate(raw)
    lowered = v35._lowered_authoring(authored, ())
    inventory, _ = v34.compile_authoring_inventory(source, lowered)
    cases._validate_reviewed_case_fragment(source, inventory)
    formula = cases.compile_case_formula(source, inventory, {"active": True, "available": True})
    grant_rule = next(
        rule
        for rule in formula.rules
        if rule.rule_id == "source_requirement_whole_party_conditional_grant"
    )
    assert "whole_party_grant" in native.v2.refs(grant_rule.assertion)
    assert (
        next(p for p in inventory.predicates if p.predicate_id == "whole_party_grant").semantic_kind
        == "derived"
    )


@pytest.mark.parametrize("mutation", ["definition", "condition"])
def test_rehashed_definition_or_condition_mutation_cannot_pass_lowering_replay(mutation):
    source, raw = authored_fixture()
    request = v35.make_authoring_request(source)
    raw_response = v35.canonical_bytes(raw)
    freeze = v35.materialize_authoring_reply(source, request, raw_response)
    forged = freeze.model_dump(mode="json")
    if mutation == "definition":
        changed = Expr(op="eq", left=Expr.ref("eligible"), right=Expr.boolean(False)).model_dump(
            mode="json"
        )
        forged["authored_inventory"]["requirements"][0]["assertion"] = changed
        forged["authored_inventory_sha256"] = v35.digest(
            v35.AuthoringInventory.model_validate(forged["authored_inventory"])
        )
    else:
        changed = and_(Expr.ref("eligible"), Expr.ref("available"), Expr.boolean(True))
        forged["lowered_authoring_inventory"]["acquisition_relations"][0]["condition"] = (
            changed.model_dump(mode="json")
        )
        forged["lowered_authoring_inventory_sha256"] = v35.digest(
            v34.AuthoringInventory.model_validate(forged["lowered_authoring_inventory"])
        )
    forged["freeze_sha256"] = v35.digest(
        {key: value for key, value in forged.items() if key != "freeze_sha256"}
    )
    forged_model = v35.LoweringFreeze.model_validate(forged)
    with pytest.raises(native.Error, match="authoring_replay"):
        v35.verify_materialization(source, request, raw_response, forged_model)


def test_requirement_linked_gap_cannot_escape_complete_grant_check():
    source, raw = authored_fixture(gap=True, explicit_gap_state=True, duplicate_grant=True)
    raw["gaps"][0]["acquisition_relation_ids"] = []
    raw["gaps"][0]["requirement_ids"] = ["complete_grant"]
    with pytest.raises(native.Error, match="grant_gap"):
        v35.materialize_authoring_reply(
            source, v35.make_authoring_request(source), v35.canonical_bytes(raw)
        )


@pytest.mark.parametrize(
    "mutation", ["tautology", "bypass", "forced_true", "forced_false", "missing_state"]
)
def test_unresolved_state_must_guard_the_grant_and_remain_source_unresolved(mutation):
    source, raw = authored_fixture(necessary_only=True, gap=True, explicit_gap_state=True)
    grant = next(
        r for r in raw["requirements"] if r["requirement_id"] == "whole_party_conditional_grant"
    )
    if mutation in {"tautology", "bypass", "missing_state"}:
        policy = Expr.ref("whole_party_grant")
        if mutation == "tautology":
            policy = Expr(op="or", args=(policy, Expr(op="not", arg=policy)))
        elif mutation == "bypass":
            policy = Expr(op="or", args=(policy, Expr.ref("active")))
        else:
            policy = Expr.boolean(True)
        grant["assertion"]["antecedent"] = and_(
            Expr.ref("eligible"), Expr.ref("available"), policy
        ).model_dump(mode="json")
    else:
        raw["requirements"].append(
            dict(
                requirement_id="forced_policy",
                kind="definition",
                assertion=Expr(
                    op="eq",
                    left=Expr.ref("whole_party_grant"),
                    right=Expr.boolean(mutation == "forced_true"),
                ).model_dump(mode="json"),
                source_quote_ids=["policy"],
                interpretation="Contradicts declared unresolved state.",
                scope=dict(program_id="offer", stage="acquisition"),
            )
        )
    with pytest.raises(native.Error, match="grant_gap"):
        v35.materialize_authoring_reply(
            source, v35.make_authoring_request(source), v35.canonical_bytes(raw)
        )


def test_lowering_cannot_assume_a_definition_outside_the_target_scope():
    source, raw = authored_fixture(route_constant=True)
    target = source.target.model_copy(update={"stages": ("acquisition",)})
    source = native.make_source_request(
        target,
        policy_text=source.policy_text,
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
    )
    raw["source_request_sha256"] = source.request_sha256
    definition = next(
        r for r in raw["requirements"] if r["requirement_id"] == "admission_free_definition"
    )
    definition["scope"]["stage"] = "eligibility"
    definition["assertion"]["right"] = Expr.boolean(False).model_dump(mode="json")
    with pytest.raises(native.Error, match="definition_scope"):
        v35.materialize_authoring_reply(
            source, v35.make_authoring_request(source), v35.canonical_bytes(raw)
        )


def test_unresolved_guard_checks_include_native_acquisition_constraints():
    source, raw = authored_fixture(necessary_only=True, gap=True, explicit_gap_state=True)
    raw["requirements"][0]["assertion"] = Expr(
        op="eq", left=Expr.ref("eligible"), right=Expr.ref("whole_party_grant")
    ).model_dump(mode="json")
    raw["requirements"].append(
        dict(
            requirement_id="other_grant",
            kind="alternative",
            assertion=Expr(
                op="implies",
                antecedent=Expr(op="not", arg=Expr.ref("whole_party_grant")),
                consequent=Expr.ref("can_obtain"),
            ).model_dump(mode="json"),
            source_quote_ids=["policy"],
            interpretation="Synthetic conflict visible only with the native necessary relation.",
            scope=dict(program_id="offer", stage="acquisition"),
        )
    )
    with pytest.raises(native.Error, match="grant_gap"):
        v35.materialize_authoring_reply(
            source, v35.make_authoring_request(source), v35.canonical_bytes(raw)
        )


def context_from(source, raw):
    request = v35.make_authoring_request(source)
    raw_author = v35.canonical_bytes(raw)
    freeze = v35.materialize_authoring_reply(source, request, raw_author)
    review_request = v35.make_review_request(
        source, freeze, authoring_request=request, raw_response=raw_author
    )
    review = native_review_for(source, freeze, review_request)
    return cases.LoweredReviewedSourceContext(
        source,
        request,
        raw_author,
        freeze,
        review_request,
        v35.canonical_bytes(
            v35.ReviewResponse(request_sha256=review_request.request_sha256, source_review=review)
        ),
    )


def test_effect_review_exposes_lowering_lineage_and_quantity_domains():
    context = lowered_context(quantity_role="total_party_size")
    request = cases.make_reviewed_effect_review_request(
        context, cases.make_reviewed_envelope(context)
    )
    assert isinstance(request, cases.LoweredEffectReviewRequest)
    assert request.protocol == "source-case-effect-review-v2"
    assert request.lowered_source_review_request == context.review_request
    assert (
        request.lowered_source_review_request.lowering_freeze.quantity_domain_rules[0].minimum == 1
    )


@pytest.mark.parametrize("kind", ["alternative", "definition", "constraint", "prerequisite"])
def test_duplicate_complete_grants_support_all_nonexception_source_kinds(kind):
    source, raw = authored_fixture(route_constant=True, duplicate_grant=True)
    next(r for r in raw["requirements"] if r["requirement_id"] == "complete_grant")["kind"] = kind
    context = context_from(source, raw)
    envelope = cases.make_reviewed_envelope(context)
    proof = cases.prove_reviewed_case(
        context, envelope, {"active": True, "count": 1, "available": True}
    )
    assert proof["mathematical_answer"] == "yes" and proof["source_hypothesis_qualified"]
    cases.verify_reviewed_case(context, envelope, proof)


@pytest.mark.parametrize("available,answer", [(True, "yes"), (False, "no"), (None, "abstain")])
def test_v35_full_source_and_observation_path_replays(available, answer):
    from bench import source_case_observation_bridge as bridge

    source, raw = authored_fixture(
        route_constant=True, quantity_role="total_party_size", duplicate_grant=True
    )
    context = context_from(source, raw)
    envelope = cases.make_reviewed_envelope(context)
    facts = {"active": True, "count": 1}
    if available is not None:
        facts["available"] = available
    proof = cases.prove_reviewed_case(context, envelope, facts)
    decision = bridge.qualify_reviewed_structured_case(
        context,
        envelope,
        proof,
        native.canonical_bytes(facts),
        case_id="v35_complete",
        quantifier="all",
    )
    assert decision["answer"] == answer and decision["release_authority"] == (answer != "abstain")
    assert proof["protocol"] == "source-case-proof-v3"
    assert decision["protocol"] == "structured-source-case-decision-v3"
    bridge.verify_reviewed_decision(context, envelope, decision)


def test_explicit_unknown_grant_preserves_a_fixed_negative_without_forcing_positive():
    source, raw = authored_fixture(
        necessary_only=True, gap=True, explicit_gap_state=True, quantity_role="total_party_size"
    )
    context = context_from(source, raw)
    effect = cases.GapEffect(
        gap_id="whole_party_sufficiency",
        effect_class="value_only",
        unresolved_predicate_ids=("whole_party_grant",),
        source_quote_ids=("policy",),
        basis="Synthetic cited guard restriction.",
    )
    envelope = cases.make_reviewed_envelope(context, (effect,))
    request = cases.make_reviewed_effect_review_request(context, envelope)
    review = cases.ReviewedEffectReview(
        request_sha256=request.request_sha256,
        effect_review=cases.EffectReview(
            envelope_sha256=envelope.envelope_sha256,
            reviewed_gap_ids=(effect.gap_id,),
            approved=True,
            interpretation="Synthetic effect approval.",
        ),
    )
    raw_effect = native.canonical_bytes(review)
    for available, expected in [(True, "unknown"), (False, "no")]:
        proof = cases.prove_reviewed_case(
            context,
            envelope,
            {"active": True, "count": 1, "available": available},
            raw_effect_review=raw_effect,
        )
        assert proof["mathematical_answer"] == expected and proof["source_hypothesis_qualified"]
        assert [check["status"] for check in proof["policy_value_checks"]] == ["sat", "sat"]
        cases.verify_reviewed_case(context, envelope, proof, raw_effect_review=raw_effect)
