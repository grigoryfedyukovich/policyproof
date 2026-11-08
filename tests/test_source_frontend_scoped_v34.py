"""Prospective V3.4 authoring controls; frozen V3.3 evidence is not rewritten."""

from __future__ import annotations

import copy

import pytest
import test_source_frontend_scoped as legacy
from app.translation import source_frontend_scoped as v33
from app.translation import source_frontend_scoped_v34 as v34

from bench import source_frontend_scoped_v34_pilot as pilot


def authoring_dict(inv: v33.Inventory) -> dict:
    raw = inv.model_dump(mode="json")
    for requirement in raw["requirements"]:
        requirement.pop("predicate_ids")
        if requirement["applies_when"]["kind"] == "conditional":
            requirement["applies_when"].pop("predicate_ids")
    for relation in raw["acquisition_relations"]:
        relation.pop("action_predicate_ids")
        relation.pop("external_predicate_ids")
    return raw


def relation_fixture():
    target, source, inv, _, _ = legacy.fixture()
    raw = inv.model_dump(mode="json")
    raw["predicates"].extend(
        [
            dict(
                predicate_id="eligible",
                symbol_id="eligible",
                sort="Bool",
                role="derived",
                semantic_kind="derived",
                value_domain="boolean",
                description="Policy eligibility result.",
                source_quote_ids=["policy"],
            ),
            dict(
                predicate_id="feasible",
                symbol_id="feasible",
                sort="Bool",
                role="derived",
                semantic_kind="derived",
                value_domain="boolean",
                description="Feasible acquisition result.",
                source_quote_ids=["policy"],
            ),
            dict(
                predicate_id="issued",
                symbol_id="issued",
                sort="Bool",
                role="derived",
                semantic_kind="result",
                value_domain="boolean",
                description="Realized issuance result.",
                source_quote_ids=["policy"],
            ),
            dict(
                predicate_id="visit_desk",
                symbol_id="visit_desk",
                sort="Bool",
                role="derived",
                semantic_kind="action",
                value_domain="boolean",
                description="Visit the ticket desk.",
                source_quote_ids=["policy"],
            ),
        ]
    )
    raw["requirements"].append(
        dict(
            requirement_id="eligible_rule",
            kind="definition",
            assertion=dict(op="ref", symbol_id="eligible"),
            predicate_ids=["eligible"],
            applies_when=dict(
                kind="conditional",
                expression=dict(op="ref", symbol_id="blue_dates"),
                predicate_ids=["blue_dates"],
            ),
            source_quote_ids=["policy"],
            interpretation="Eligibility applies on the cited dates.",
            scope=dict(program_id="offer", stage="eligibility"),
            exception_links=[],
        )
    )
    raw["acquisition_relations"] = [
        dict(
            relation_id="desk_route",
            scope=dict(program_id="offer", stage="acquisition"),
            direction="enables",
            eligibility_predicate_id="eligible",
            feasibility_predicate_id="feasible",
            result_predicate_id="issued",
            condition=dict(
                op="and",
                args=[
                    dict(op="ref", symbol_id="eligible"),
                    dict(op="ref", symbol_id="visit_desk"),
                    dict(op="ref", symbol_id="available"),
                ],
            ),
            action_predicate_ids=["visit_desk"],
            external_predicate_ids=["available"],
            requirement_ids=["eligible_rule", "availability"],
            source_quote_ids=["policy"],
            interpretation=(
                "An eligible party can use the cited desk route when tickets are available."
            ),
        )
    ]
    native = v33.Inventory.model_validate(raw)
    return target, source, native


def freeze_for(source: v33.Discovery, native: v33.Inventory) -> v34.InventoryFreeze:
    request = v34.make_authoring_request(source)
    raw = v34.canonical_bytes(authoring_dict(native))
    return v34.materialize_authoring_reply(source, request, raw)


def test_authoring_schema_omits_only_expression_derived_reference_lists():
    target, source, _, _, _ = legacy.fixture()
    request = v34.make_authoring_request(source)
    defs = request.inventory_schema["$defs"]
    requirement = defs["AuthoringRequirement"]["properties"]
    conditional = defs["AuthoringConditionalFactualGuard"]["properties"]
    relation = defs["AuthoringAcquisitionRelation"]["properties"]
    assert "predicate_ids" not in requirement
    assert "predicate_ids" not in conditional
    assert "action_predicate_ids" not in relation
    assert "external_predicate_ids" not in relation
    # Semantic link fields that are not a pure function of one expression remain authored.
    assert "predicate_ids" in defs["FactRequest"]["properties"]
    assert "predicate_ids" in defs["PolicyGap"]["properties"]
    assert request.target == target


def test_native_reference_lists_are_derived_and_inventory_is_frozen_before_review():
    _, source, native = relation_fixture()
    authored = authoring_dict(native)
    original = copy.deepcopy(authored)
    request = v34.make_authoring_request(source)
    freeze = v34.materialize_authoring_reply(source, request, v34.canonical_bytes(authored))
    assert authored == original
    materialized = freeze.native_inventory
    reqs = {r.requirement_id: r for r in materialized.requirements}
    relations = {r.relation_id: r for r in materialized.acquisition_relations}
    assert reqs["eligible_rule"].predicate_ids == ("eligible",)
    assert reqs["eligible_rule"].applies_when.predicate_ids == ("blue_dates",)
    assert relations["desk_route"].action_predicate_ids == ("visit_desk",)
    assert relations["desk_route"].external_predicate_ids == ("available",)
    assert freeze.derived_references.requirement_predicate_ids["eligible_rule"] == ("eligible",)
    assert freeze.derived_references.guard_predicate_ids["eligible_rule"] == ("blue_dates",)
    assert freeze.native_inventory_sha256 == v34.digest(materialized)
    raw_response = v34.canonical_bytes(authored)
    review = v34.make_review_request(
        source, freeze, authoring_request=request, raw_response=raw_response
    )
    assert review.source_inventory == materialized
    v34.verify_materialization(source, request, raw_response, freeze)
    with pytest.raises(v33.Error, match="authoring_replay"):
        v34.verify_materialization(source, request, raw_response + b"\n", freeze)


def test_materialization_preserves_expression_gap_alternative_and_citation_bytes():
    _, source, inv, _, _ = legacy.fixture(gaps=[legacy.gap()], alternatives=True)
    authored = v34.AuthoringInventory.model_validate(authoring_dict(inv))
    freeze = v34.materialize_authoring_reply(
        source, v34.make_authoring_request(source), v34.canonical_bytes(authored)
    )
    native = freeze.native_inventory
    authored_requirements = {r.requirement_id: r for r in authored.requirements}
    native_requirements = {r.requirement_id: r for r in native.requirements}
    for rid, requirement in authored_requirements.items():
        assert v34.canonical_bytes(requirement.assertion) == v34.canonical_bytes(
            native_requirements[rid].assertion
        )
        assert requirement.source_quote_ids == native_requirements[rid].source_quote_ids
    assert [g.model_dump(mode="json") for g in authored.gaps] == [
        g.model_dump(mode="json") for g in native.gaps
    ]
    assert [a.model_dump(mode="json") for a in authored.alternatives] == [
        a.model_dump(mode="json") for a in native.alternatives
    ]


@pytest.mark.parametrize(
    "field", ["predicate_ids", "action_predicate_ids", "external_predicate_ids"]
)
def test_model_cannot_supply_redundant_reference_metadata(field):
    _, _, native = relation_fixture()
    raw = authoring_dict(native)
    if field == "predicate_ids":
        raw["requirements"][0][field] = ["available", "visit_desk"]
    else:
        raw["acquisition_relations"][0][field] = ["visit_desk"]
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        v34.AuthoringInventory.model_validate(raw)


def test_unknown_symbols_and_role_errors_still_fail_closed():
    _, source, native = relation_fixture()
    raw = authoring_dict(native)
    raw["requirements"][0]["assertion"] = dict(op="ref", symbol_id="invented")
    with pytest.raises(ValueError, match="unbound executable symbols"):
        v34.compile_authoring_inventory(source, v34.AuthoringInventory.model_validate(raw))

    raw = authoring_dict(native)
    for predicate in raw["predicates"]:
        if predicate["predicate_id"] == "visit_desk":
            predicate["semantic_kind"] = "observation"
            predicate["role"] = "fact"
    with pytest.raises(ValueError):
        v34.compile_authoring_inventory(source, v34.AuthoringInventory.model_validate(raw))


def test_freeze_detects_native_inventory_or_hash_tampering():
    _, source, native = relation_fixture()
    freeze = freeze_for(source, native)
    raw = freeze.model_dump(mode="json")
    raw["native_inventory_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="native inventory hash changed"):
        v34.InventoryFreeze.model_validate(raw)


def test_v34_pilot_never_dispatches_review_for_invalid_author_materialization():
    target, source, native = relation_fixture()
    raw = authoring_dict(native)
    raw["requirements"][0]["assertion"] = dict(op="ref", symbol_id="invented")
    seen = []

    result = pilot.run_case(
        target=target,
        policy_text=source.policy_text,
        question="Question",
        scenario="Unknown",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=lambda request: v34.canonical_bytes(raw),
        source_reviewer=lambda request: seen.append(request) or {},
    )
    assert result["status"] == "SOURCE_ADMISSION_FAILED"
    assert result["phase"] == "inventory_materialization"
    assert result["calls"] == dict(
        source_contract=1, source_reference=0, initial=0, repair=0, total=1
    )
    assert seen == []


def test_v34_pilot_reviews_exact_frozen_inventory_not_authoring_ir():
    target, source, native = relation_fixture()
    authored = authoring_dict(native)
    seen = []

    def reviewer(request):
        seen.append(request)
        return legacy.review_for(
            request.source_request, request.source_inventory, request
        ).model_dump(mode="json")

    result = pilot.run_case(
        target=target,
        policy_text=source.policy_text,
        question="Question",
        scenario="Unknown",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=lambda request: v34.canonical_bytes(authored),
        source_reviewer=reviewer,
    )
    assert result["status"] == "SOURCE_ADMITTED"
    assert result["calls"]["source_reference"] == 1
    assert len(seen) == 1
    frozen = v34.InventoryFreeze.model_validate(result["inventory_freeze"])
    assert seen[0].source_inventory == frozen.native_inventory
    assert seen[0].source_inventory.requirements[0].predicate_ids == ("available",)


def test_derived_action_budget_and_citation_validation_remain_native_blockers():
    _, source, native = relation_fixture()
    raw = authoring_dict(native)
    for i in range(7):
        pid = f"action_{i}"
        raw["predicates"].append(
            dict(
                predicate_id=pid,
                symbol_id=pid,
                sort="Bool",
                role="derived",
                semantic_kind="action",
                value_domain="boolean",
                description=pid,
                source_quote_ids=["policy"],
            )
        )
        raw["acquisition_relations"][0]["condition"]["args"].append(dict(op="ref", symbol_id=pid))
    with pytest.raises(ValueError):
        v34.compile_authoring_inventory(source, v34.AuthoringInventory.model_validate(raw))

    raw = authoring_dict(native)
    raw["programs"][0]["source_quote_ids"] = ["invented"]
    with pytest.raises(v33.Error, match="source_citation"):
        v34.compile_authoring_inventory(source, v34.AuthoringInventory.model_validate(raw))


@pytest.mark.parametrize("mutation", ["assertion", "reference_table", "raw_hash"])
def test_review_requires_exact_raw_lineage_even_when_freeze_is_rehashed(mutation):
    _, source, native = relation_fixture()
    request = v34.make_authoring_request(source)
    raw_response = v34.canonical_bytes(authoring_dict(native))
    freeze = v34.materialize_authoring_reply(source, request, raw_response)
    raw = freeze.model_dump(mode="json")
    if mutation == "assertion":
        raw["native_inventory"]["requirements"][0]["assertion"] = dict(
            op="not", arg=dict(op="ref", symbol_id="available")
        )
        changed = v33.Inventory.model_validate(raw["native_inventory"])
        raw["native_inventory"] = changed.model_dump(mode="json")
        raw["native_inventory_sha256"] = v34.digest(changed)
    elif mutation == "reference_table":
        raw["derived_references"]["requirement_predicate_ids"]["availability"] = ["eligible"]
    else:
        raw["raw_response_sha256"] = "0" * 64
    raw["freeze_sha256"] = v34.digest({k: v for k, v in raw.items() if k != "freeze_sha256"})
    forged = v34.InventoryFreeze.model_validate(raw)
    with pytest.raises(v33.Error, match="authoring_replay"):
        v34.make_review_request(
            source, forged, authoring_request=request, raw_response=raw_response
        )


def test_reference_lists_come_only_from_assertions_not_nearby_plan_actions():
    # Fresh mechanism reconstruction, not an adapter for any frozen response.
    _, source, native = relation_fixture()
    authored = authoring_dict(native)
    authored["requirements"][0]["assertion"] = dict(
        op="implies",
        antecedent=dict(op="ref", symbol_id="feasible"),
        consequent=dict(op="ref", symbol_id="available"),
    )
    request = v34.make_authoring_request(source)
    raw = v34.canonical_bytes(authored)
    freeze = v34.materialize_authoring_reply(source, request, raw)
    requirement = freeze.native_inventory.requirements[0]
    assert requirement.predicate_ids == ("available", "feasible")
    assert "visit_desk" not in requirement.predicate_ids
    assert freeze.derived_references.acquisition_action_predicate_ids["desk_route"] == (
        "visit_desk",
    )
    parsed = v34.AuthoringInventory.model_validate(authored)
    assert v34.canonical_bytes(requirement.assertion) == v34.canonical_bytes(
        parsed.requirements[0].assertion
    )
    assert freeze.raw_response_sha256 == v33.v2.bytes_digest(raw)


def test_reference_derivation_maps_symbols_to_distinct_predicate_ids():
    _, source, native = relation_fixture()
    authored = authoring_dict(native)
    next(p for p in authored["predicates"] if p["predicate_id"] == "available")["predicate_id"] = (
        "availability_fact"
    )
    authored["fact_requests"][0]["predicate_ids"] = ["availability_fact"]
    freeze = v34.materialize_authoring_reply(
        source, v34.make_authoring_request(source), v34.canonical_bytes(authored)
    )
    assert freeze.native_inventory.requirements[0].predicate_ids == ("availability_fact",)
    assert freeze.derived_references.acquisition_external_predicate_ids["desk_route"] == (
        "availability_fact",
    )


@pytest.mark.parametrize(
    "mutation", ["duplicate_id", "duplicate_symbol", "non_boolean", "derived_guard", "result_input"]
)
def test_materialization_preserves_native_reference_type_and_role_rejections(mutation):
    _, source, native = relation_fixture()
    authored = authoring_dict(native)
    if mutation == "duplicate_id":
        other = copy.deepcopy(authored["predicates"][0])
        other["symbol_id"] = "other_symbol"
        authored["predicates"].append(other)
    elif mutation == "duplicate_symbol":
        other = copy.deepcopy(authored["predicates"][0])
        other["predicate_id"] = "other_predicate"
        authored["predicates"].append(other)
    elif mutation == "non_boolean":
        authored["predicates"].append(
            dict(
                predicate_id="count",
                symbol_id="count",
                sort="Int",
                role="fact",
                semantic_kind="observation",
                value_domain="nonnegative_integer",
                description="A count",
                source_quote_ids=["policy"],
            )
        )
        authored["requirements"][0]["assertion"] = dict(op="ref", symbol_id="count")
    elif mutation == "derived_guard":
        authored["requirements"][1]["applies_when"]["expression"] = dict(
            op="ref", symbol_id="eligible"
        )
    else:
        authored["acquisition_relations"][0]["condition"]["args"].append(
            dict(op="ref", symbol_id="issued")
        )
    with pytest.raises(ValueError):
        v34.materialize_authoring_reply(
            source, v34.make_authoring_request(source), v34.canonical_bytes(authored)
        )


def test_duplicate_json_keys_are_not_normalized_into_an_authoring_reply():
    _, source, native = relation_fixture()
    raw = v34.canonical_bytes(authoring_dict(native))
    duplicate = b'{"source_request_sha256":"' + source.request_sha256.encode() + b'",' + raw[1:]
    with pytest.raises(ValueError, match="duplicate"):
        v34.materialize_authoring_reply(source, v34.make_authoring_request(source), duplicate)


@pytest.mark.parametrize("blocker", ["policy_gap", "finding"])
def test_v34_review_does_not_turn_preserved_source_uncertainty_into_dispatch(blocker):
    target, source, inv, _, _ = legacy.fixture(
        gaps=[legacy.gap()] if blocker == "policy_gap" else ()
    )
    seen = []

    def reviewer(request):
        findings = (
            [
                dict(
                    finding_id="unqualified_meaning",
                    kind="misclassified_policy_gap",
                    source_quote_ids=["policy"],
                    reason="Synthetic source meaning remains unqualified.",
                )
            ]
            if blocker == "finding"
            else []
        )
        return legacy.review_for(
            request.source_request, request.source_inventory, request, findings
        ).model_dump(mode="json")

    result = pilot.run_case(
        target=target,
        policy_text=source.policy_text,
        question="Question",
        scenario="Unknown",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=lambda request: v34.canonical_bytes(authoring_dict(inv)),
        source_reviewer=reviewer,
        initial_dispatcher=seen.append,
    )
    expected = (
        "VOCABULARY_READY_SOURCE_PENDING" if blocker == "policy_gap" else "SOURCE_ADMISSION_FAILED"
    )
    assert result["status"] == expected and not seen and not result["release_authority"]
    assert result["calls"] == dict(
        source_contract=1, source_reference=1, initial=0, repair=0, total=2
    )


@pytest.mark.parametrize("mutation", ["author_request", "review_request", "freeze_table"])
def test_callback_mutation_stops_the_v34_pipeline_and_preserves_attempt_counts(
    mutation, monkeypatch
):
    target, source, native = relation_fixture()
    captured = []
    materialize = v34.materialize_authoring_reply

    def capture(*args, **kwargs):
        freeze = materialize(*args, **kwargs)
        captured.append(freeze)
        return freeze

    monkeypatch.setattr(v34, "materialize_authoring_reply", capture)

    def author(request):
        if mutation == "author_request":
            request.inventory_schema.clear()
        return v34.canonical_bytes(authoring_dict(native))

    def reviewer(request):
        if mutation == "review_request":
            request.review_schema.clear()
        elif mutation == "freeze_table":
            captured[0].derived_references.requirement_predicate_ids.clear()
        return legacy.review_for(
            request.source_request, request.source_inventory, request
        ).model_dump(mode="json")

    result = pilot.run_case(
        target=target,
        policy_text=source.policy_text,
        question="Question",
        scenario="Unknown",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=author,
        source_reviewer=reviewer,
    )
    assert result["status"] == "SOURCE_ADMISSION_FAILED" and result["error_code"] == "byte_binding"
    assert result["calls"]["total"] == (1 if mutation == "author_request" else 2)
    assert result["calls"]["initial"] == 0


@pytest.mark.parametrize(
    "phase,total", [("author", 1), ("review", 2), ("initial", 3), ("valid", 3)]
)
def test_v34_dispatch_replays_raw_materialization_and_preserves_failure_counts(phase, total):
    target, source, native = relation_fixture()
    seen = []

    def author(request):
        if phase == "author":
            raise RuntimeError("Synthetic source-provider failure")
        return v34.canonical_bytes(authoring_dict(native))

    def reviewer(request):
        if phase == "review":
            raise RuntimeError("Synthetic reviewer failure")
        return legacy.review_for(
            request.source_request, request.source_inventory, request
        ).model_dump(mode="json")

    def initial(request):
        seen.append(request)
        if phase == "initial":
            raise RuntimeError("Synthetic initial-provider failure")
        return dict(
            declarations=[d.model_dump(mode="json") for d in request.declarations],
            rules=[r.model_dump(mode="json") for r in request.mandatory_rules],
            premise=dict(op="bool", bool_value=True),
            query=request.fixed_query.model_dump(mode="json"),
            outputs=[request.fixed_query.symbol_id],
            interpretation="Authored native control.",
        )

    result = pilot.run_case(
        target=target,
        policy_text=source.policy_text,
        question="Question",
        scenario="Unknown",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=author,
        source_reviewer=reviewer,
        initial_dispatcher=initial,
    )
    assert result["calls"]["total"] == total and not result["release_authority"]
    assert len(seen) == (1 if phase in {"initial", "valid"} else 0)
    expected = (
        "INITIAL_DISPATCHED"
        if phase == "valid"
        else "INITIAL_DISPATCH_FAILED"
        if phase == "initial"
        else "SOURCE_ADMISSION_FAILED"
    )
    assert result["status"] == expected
