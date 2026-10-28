import itertools
import os
import subprocess
import sys
from pathlib import Path

import pytest
from app.translation import clause_plan_service as service
from app.translation import construct_service
from app.translation.clause_plan_compiler import compile_plan
from app.translation.clause_plan_models import ClausePlan, PlanSituation
from app.translation.decision import fingerprint

from bench.clause_plan_controls import alternative_fixture, fact_fixture, fixture, nested_fixture
from bench.obligation_controls import envelope

COMPLETE = {"registered": True, "age": 20, "local": True, "active": True, "suspended": False}


@pytest.mark.parametrize("action", ["enter", "receive_support", "operate"])
@pytest.mark.parametrize("alternative", [False, True])
def test_partial_observations_match_independent_possible_worlds(action, alternative):
    keys = ["local", "active", "emergency" if alternative else "suspended"]
    for values in itertools.product([None, False, True], repeat=3):
        observed = {
            "registered": True,
            "age": 20,
            **({"suspended": False} if alternative else {}),
            **{k: v for k, v in zip(keys, values, strict=True) if v is not None},
        }
        public, catalog, plan, scenario = (alternative_fixture if alternative else fixture)(
            observed, action
        )
        calls = []

        def take(phase, frame, calls=calls, plan=plan, scenario=scenario):
            calls.append(phase)
            return envelope(frame, plan if phase == service.ITEM_PHASE else scenario)

        result = service.run_item(public, catalog, take)
        possible = {
            (b and (a or c)) if alternative else (a and b and not c)
            for a, b, c in itertools.product(
                *[(v,) if v is not None else (False, True) for v in values]
            )
        }
        expected = "yes" if possible == {True} else "no" if possible == {False} else "conditional"
        assert result["answer"] == expected, result
        assert calls == [service.ITEM_PHASE, "scenario"]


def test_compiler_generates_complete_inventory_and_bindings():
    public, catalog, plan, scenario = fixture(COMPLETE)
    _, goal, policy = compile_plan(public, catalog, plan)
    assert construct_service.decide_routes(public, goal, policy, scenario)["answer"] == "yes"
    assert policy.routes[0].route_id == "r_entry"
    assert {g.condition_id for g in policy.routes[0].scope} == {"g_local_scope"}
    assert policy.requirements and policy.exhaustive and policy.definitions
    assert sum(len(u.unit_ids) for u in policy.units) == 5
    assert (
        not {"routes", "uses", "policy", "force", "polarity", "units"}
        & ClausePlan.model_fields.keys()
    )


@pytest.mark.parametrize(
    "cid", ["active_pass", "local_scope", "suspension", "qualified_definition"]
)
def test_governing_clauses_cannot_be_excluded(cid):
    public, catalog, plan, _ = fixture(COMPLETE)
    p = plan.model_dump(mode="json")
    p["clauses"] = [
        {
            "clause_id": cid,
            "kind": "excluded",
            "basis": "decision_facet",
            "interpretation": "This qualifier does not independently grant the requested permission.",
        }
        if m["clause_id"] == cid
        else m
        for m in p["clauses"]
    ]
    with pytest.raises(ValueError, match="governing closure"):
        compile_plan(public, catalog, p)


def test_explicit_negative_fact_completes_no_with_empty_grounding():
    public, catalog, plan = fact_fixture()
    text = "An assistance hotline does not exist."
    public = public.model_copy(update={"policy_text": text})
    raw = catalog.model_dump(mode="json")
    raw["source_sha256"] = fingerprint(text)
    raw["clauses"][0].update(kind="negative", statement=text)
    p = plan.model_copy(update={"catalog_sha256": fingerprint(raw)})
    result = service.run_item(public, raw, lambda phase, frame: envelope(frame, p))
    assert result["answer"] == "no" and result["status"] == "completed", result
    assert result[service.TRACE_KEY]["automatic_grounding"]


def test_failed_open_grants_do_not_imply_no():
    public, catalog, plan, scenario = fixture({**COMPLETE, "local": False})
    public = public.model_copy(
        update={"policy_text": "\n".join(public.policy_text.split("\n")[:-1])}
    )
    raw = catalog.model_dump(mode="json")
    raw["clauses"] = [c for c in raw["clauses"] if c["clause_id"] != "complete_routes"]
    raw["source_sha256"] = fingerprint(public.policy_text)
    p = plan.model_dump(mode="json")
    p["clauses"] = [m for m in p["clauses"] if m["clause_id"] != "complete_routes"]
    p["catalog_sha256"] = fingerprint(raw)
    result = service.run_item(
        public,
        raw,
        lambda phase, frame: envelope(frame, p if phase == service.ITEM_PHASE else scenario),
    )
    assert result["answer"] == "abstain", result


def test_catalog_discretion_is_not_model_overridable():
    public, catalog, plan, _ = fixture(COMPLETE)
    raw = catalog.model_dump(mode="json")
    p = plan.model_dump(mode="json")
    next(c for c in raw["clauses"] if c["clause_id"] == "entry")["kind"] = "discretion"
    next(c for c in raw["clauses"] if c["clause_id"] == "complete_routes").update(
        kind="structural", governs=[], subject=None
    )
    p["clauses"] = [
        {
            "clause_id": "complete_routes",
            "kind": "excluded",
            "basis": "structural",
            "interpretation": "This control removes the independently asserted exhaustive closure.",
        }
        if m["clause_id"] == "complete_routes"
        else m
        for m in p["clauses"]
    ]
    p["catalog_sha256"] = fingerprint(raw)
    _, _, policy = compile_plan(public, raw, p)
    assert policy.routes[0].force == "discretionary"
    result = service.run_item(public, raw, lambda phase, frame: envelope(frame, p))
    assert result["answer"] == "abstain"


@pytest.mark.parametrize("defect", ["force", "facet", "predicate_head", "missing_clause"])
def test_source_force_facet_and_factual_boundaries_remain_checked(defect):
    public, catalog, plan, _ = fixture(COMPLETE)
    raw = catalog.model_dump(mode="json")
    p = plan.model_dump(mode="json")
    if defect == "force":
        next(m for m in p["clauses"] if m["clause_id"] == "entry")["force"] = "sufficient"
    elif defect == "facet":
        next(c for c in raw["clauses"] if c["clause_id"] == "entry")["subject"]["level"] = "award"
        p["catalog_sha256"] = fingerprint(raw)
    elif defect == "predicate_head":
        p["predicates"][0]["symbol"]["kind"] = "eligibility"
    else:
        p["clauses"].pop()
    with pytest.raises(ValueError):
        compile_plan(public, raw, p)


def test_temporal_antecedent_requires_matching_primitive_anchor():
    public, catalog, plan, _ = fixture(COMPLETE)
    raw = catalog.model_dump(mode="json")
    p = plan.model_dump(mode="json")
    next(c for c in raw["clauses"] if c["clause_id"] == "local_scope")["kind"] = "temporal"
    p["catalog_sha256"] = fingerprint(raw)
    with pytest.raises(ValueError, match="event and reference"):
        compile_plan(public, raw, p)
    anchor = {"event": "submission of the application", "reference": "the date of registration"}
    next(m for m in p["clauses"] if m["clause_id"] == "local_scope")["temporal_anchor"] = anchor
    with pytest.raises(ValueError, match="same temporal anchor"):
        compile_plan(public, raw, p)
    next(v for v in p["predicates"] if v["symbol"]["symbol_id"] == "local")["temporal_anchor"] = (
        anchor
    )
    accepted, goal, policy = compile_plan(public, raw, p)
    frame = service.scenario_request(public, goal, policy, accepted)
    assert (
        next(v for v in frame["payload"]["facts"] if v["symbol_id"] == "local")[
            "observation_context"
        ]["temporal_anchor"]
        == anchor
    )


def test_unsupported_effect_is_a_gap_not_an_eligibility_guard():
    public, catalog, plan, _ = fixture(COMPLETE)
    p = plan.model_dump(mode="json")
    p["predicates"] = [v for v in p["predicates"] if v["symbol"]["symbol_id"] != "local"]
    p["clauses"] = [
        {
            "clause_id": "local_scope",
            "kind": "unsupported",
            "cause": "unsupported_effect",
            "interpretation": "This effect cannot be represented as an eligibility prerequisite.",
        }
        if m["clause_id"] == "local_scope"
        else m
        for m in p["clauses"]
    ]
    calls = []

    def take(phase, frame):
        calls.append(phase)
        return envelope(frame, p)

    r = service.run_item(public, catalog, take)
    assert r["stop_code"] == "unconditional_source_gap" and calls == [service.ITEM_PHASE]


def test_scoped_gap_keeps_factual_scope_and_source_evidence():
    public, catalog, plan, _ = fixture(COMPLETE)
    p = plan.model_dump(mode="json")
    p["clauses"] = [
        {
            "clause_id": "local_scope",
            "kind": "unsupported",
            "cause": "ambiguous_scope",
            "applies_when": {"op": "ref", "symbol_id": "local"},
            "interpretation": "The local scope has a specific unresolved source interpretation.",
        }
        if m["clause_id"] == "local_scope"
        else m
        for m in p["clauses"]
    ]
    _, _, policy = compile_plan(public, catalog, p)
    assert policy.gaps[0].applies_when.symbol_id == "local" and policy.gaps[0].scope_evidence


def test_source_absence_requires_the_whole_catalog():
    public, catalog, plan, _ = fixture(COMPLETE)
    p = plan.model_dump(mode="json")
    p["predicates"] = []
    p["clauses"] = [
        {
            "clause_id": m["clause_id"],
            "kind": "excluded",
            "basis": "structural" if m["clause_id"] == "title" else "decision_facet",
            "interpretation": "This clause is outside the selected question decision boundary.",
        }
        for m in p["clauses"]
    ]
    p["source_absence"] = {
        "reviewed_clause_ids": ["entry"],
        "reason": "This single excerpt is not independently enough to decide the query.",
    }
    with pytest.raises(ValueError, match="complete catalog"):
        compile_plan(public, catalog, p)


def test_missing_source_for_a_factual_question_never_becomes_an_observation():
    public, catalog, plan = fact_fixture()
    q = "Is there a web portal?"
    public = public.model_copy(update={"question": q})
    p = plan.model_dump(mode="json")
    g = p["goal"]
    citation = {"start": 0, "end": len(q), "quote": q}
    g["symbols"][0].update(
        symbol_id="portal", object="web portal", description="A web portal exists."
    )
    g["query"] = {"op": "ref", "symbol_id": "portal"}
    g["question_evidence"] = [citation]
    g["contract"]["targets"][0].update(symbol_id="portal", object="web portal", evidence=[citation])
    p["clauses"] = [
        {
            "clause_id": "contact",
            "kind": "excluded",
            "basis": "object",
            "interpretation": "The hotline is a different object from the queried web portal.",
        }
    ]
    p["source_absence"] = {
        "reviewed_clause_ids": ["contact"],
        "reason": "The complete source describes a telephone hotline rather than a web portal.",
    }
    r = service.run_item(public, catalog, lambda phase, frame: envelope(frame, p))
    assert r["answer"] == "abstain" and r["stop_code"] == "source_support_stop", r


def test_scope_cannot_create_an_unstated_implication_antecedent():
    public, catalog, plan, _ = fixture(COMPLETE)
    p = plan.model_dump(mode="json")
    next(m for m in p["clauses"] if m["clause_id"] == "local_scope")["applies_when"] = {
        "op": "ref",
        "symbol_id": "active",
    }
    with pytest.raises(ValueError, match="necessary constraint"):
        compile_plan(public, catalog, p)


def test_phase_specific_schema_and_no_binding_table():
    with pytest.raises(ValueError):
        PlanSituation.model_validate(
            {
                "diagnostics": [
                    {
                        "issue_id": "reference",
                        "owner": "scenario",
                        "kind": "unresolved_reference",
                        "reason": "The observation has an unresolved reference.",
                    }
                ]
            }
        )
    _, _, plan, _ = fixture(COMPLETE)
    with pytest.raises(ValueError):
        ClausePlan.model_validate({**plan.model_dump(mode="json"), "uses": []})


def test_order_and_governing_cycles_are_deterministic():
    public, catalog, plan, _ = fixture(COMPLETE)
    p = plan.model_dump(mode="json")
    p["clauses"].reverse()
    p["predicates"].reverse()
    assert compile_plan(public, catalog, p)[2] == compile_plan(public, catalog, plan)[2]
    raw = catalog.model_dump(mode="json")
    next(c for c in raw["clauses"] if c["clause_id"] == "qualification")["governs"].append(
        "local_scope"
    )
    next(c for c in raw["clauses"] if c["clause_id"] == "local_scope")["governs"].append(
        "qualification"
    )
    assert compile_plan(public, raw, plan.model_copy(update={"catalog_sha256": fingerprint(raw)}))[
        2
    ].routes


def test_repair_frame_is_stable_across_hash_seeds():
    root = Path(__file__).resolve().parents[1]
    program = """from bench.clause_plan_controls import fixture
from bench.obligation_controls import envelope
from app.translation.clause_plan_service import run_item,ITEM_PHASE
p,c,a,s=fixture();raw=a.model_dump(mode="json")
for m in raw["clauses"]:
 if m["clause_id"] in {"local_scope","suspension"}:
  cid=m["clause_id"];m.clear();m.update(clause_id=cid,kind="excluded",basis="scope",interpretation="A governing predicate was wrongly excluded from this proposed route.")
frames=[]
def take(phase,frame):
 frames.append(frame)
 return envelope(frame,raw) if phase==ITEM_PHASE else None
run_item(p,c,take)
print(frames[-1]["request_sha256"])
"""
    hashes = []
    for seed in ["1", "2"]:
        env = {
            **os.environ,
            "PYTHONHASHSEED": seed,
            "PYTHONPATH": os.pathsep.join([str(root), str(root / "backend")]),
        }
        hashes.append(
            subprocess.run(
                [sys.executable, "-c", program],
                cwd=root,
                env=env,
                text=True,
                capture_output=True,
                check=True,
            ).stdout.strip()
        )
    assert hashes[0] == hashes[1]


@pytest.mark.parametrize("action", ["enter", "receive_support", "operate"])
def test_exception_to_necessary_constraint_is_not_a_grant_exception(action):
    for values in itertools.product([None, False, True], repeat=2):
        observed = {
            "registered": True,
            "age": 20,
            "local": True,
            "suspended": False,
            **{k: v for k, v in zip(["active", "exempt"], values, strict=True) if v is not None},
        }
        public, catalog, plan, scenario = nested_fixture(observed, action)
        result = service.run_item(
            public,
            catalog,
            lambda phase, frame, plan=plan, scenario=scenario: envelope(
                frame, plan if phase == service.ITEM_PHASE else scenario
            ),
        )
        possible = {
            active or exempt
            for active, exempt in itertools.product(
                *[(v,) if v is not None else (False, True) for v in values]
            )
        }
        expected = "yes" if possible == {True} else "no" if possible == {False} else "conditional"
        assert result["answer"] == expected, result
        _, _, policy = compile_plan(public, catalog, plan)
        assert {g.condition_id for g in policy.routes[0].exceptions} == {"g_suspension"}


def test_nested_exception_requires_explicit_parent_composition():
    public, catalog, plan, _ = nested_fixture({**COMPLETE, "active": False, "exempt": True})
    raw = plan.model_dump(mode="json")
    next(m for m in raw["clauses"] if m["clause_id"] == "active_pass")["applies_when"] = None
    with pytest.raises(ValueError, match="nested governing predicate"):
        compile_plan(public, catalog, raw)


def test_nested_local_qualifier_uses_its_declared_boolean_expression():
    public, catalog, plan, scenario = nested_fixture(
        {**COMPLETE, "local": False, "exempt": True}, parent="local_scope"
    )
    result = service.run_item(
        public,
        catalog,
        lambda phase, frame: envelope(frame, plan if phase == service.ITEM_PHASE else scenario),
    )
    assert result["answer"] == "yes", result


def test_governing_necessary_condition_cannot_supply_an_ignored_target_hint():
    public, catalog, plan, _ = fixture(COMPLETE)
    raw = catalog.model_dump(mode="json")
    p = plan.model_dump(mode="json")
    next(c for c in raw["clauses"] if c["clause_id"] == "active_pass")["subject"] = None
    p["catalog_sha256"] = fingerprint(raw)
    next(m for m in p["clauses"] if m["clause_id"] == "active_pass")["target_symbol_id"] = (
        "unbound_target"
    )
    with pytest.raises(ValueError, match="inherits its target"):
        compile_plan(public, raw, p)
