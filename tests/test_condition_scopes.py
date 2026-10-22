"""Source-bound reuse against actual Boolean verifier outcomes."""

from __future__ import annotations

import copy

import pytest
from app.dsl.ast import Claim, Expr, PolicyModule
from app.llm.frontend_review import audit_car
from app.llm.schemas import AtomListEnvelope
from app.llm.services import atom_to_answer_dict, coerce_atom_list_envelope
from app.policy_builder.relation_rules import (
    compose_envelope_from_atoms,
    default_action_id,
    default_condition_id,
)
from app.verifier.verification import verify_claim


def excerpt(source, text, *, start=0):
    at = source.index(text, start)
    return {"start": at, "end": at + len(text), "quote": text}


def fixture(*, direction="enables", modality="may", action="enter the laboratory"):
    heading = "Access conditions: trained and licensed"
    child = f"You {modality.replace("_", " ")} {action}."
    source = heading + "\n" + child
    scope = {"scope_id": "access", "direction": direction,
             "condition": {"expression": {"op": "and", "args": [
                 {"op": "fact", "label": "trained"}, {"op": "fact", "label": "licensed"}]}},
             "parents": [], "evidence": excerpt(source, heading), "members": [excerpt(source, child)]}
    atom = {"condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": action, "modality": modality}, "relation": direction,
            "source_quote": child, "source_evidence": excerpt(source, child), "scope_refs": ["access"]}
    return source, {"atoms": [atom], "scope_definitions": [scope]}


def compose(source, payload):
    parsed = AtomListEnvelope.model_validate(payload)
    return compose_envelope_from_atoms(
        [atom_to_answer_dict(a) for a in parsed.atoms],
        scope_definitions=[d.model_dump(exclude_none=True) for d in parsed.scope_definitions],
        source_text=source, proposal_id="p", document_id="d", span_id="s",
    )


def check(env, facts, *, action="enter the laboratory", modality="may"):
    module = PolicyModule(module_id="scoped", declarations=env["declarations"], rules=env["rules"])
    parts = [Expr.ref(default_condition_id(f)) if value else
             Expr(op="not", arg=Expr.ref(default_condition_id(f))) for f, value in facts.items()]
    premise = Expr(op="and", args=parts) if parts else Expr.boolean(True)
    claim = Claim(claim_id="c", source_text="Independent scope fixture", premise=premise, conclusion=Expr.ref(default_action_id(action, modality)))
    return verify_claim(claim=claim, module=module).finding.value


@pytest.mark.parametrize("action,modality", [
    ("enter the laboratory", "may"), ("request a sabbatical", "may"),
    ("renew the licence", "must"), ("download the statement", "may"),
])
@pytest.mark.parametrize("trained,licensed", [(False, False), (False, True), (True, False), (True, True)])
def test_reused_conjunction_requires_both_facts_in_unrelated_actions(action, modality, trained, licensed):
    source, payload = fixture(action=action, modality=modality)
    before = copy.deepcopy(payload)
    env = compose(source, payload)
    finding = check(env, {"trained": trained, "licensed": licensed}, action=action, modality=modality)
    assert finding == ("VALID" if trained and licensed else "SATISFIABLE_BUT_NOT_ENTAILED")
    assert not env["unsupported_fragments"]
    assert payload == before


def test_unknown_scope_fact_does_not_become_false_or_grant():
    source, payload = fixture()
    assert check(compose(source, payload), {"trained": True}) == "SATISFIABLE_BUT_NOT_ENTAILED"


def test_necessary_reference_refutes_on_explicit_negative_without_adding_sufficiency():
    source, payload = fixture(direction="necessary")
    env = compose(source, payload)
    assert check(env, {"trained": True, "licensed": True}) == "SATISFIABLE_BUT_NOT_ENTAILED"
    assert check(env, {"trained": True, "licensed": False}) == "INVALID"
    assert check(env, {}) == "SATISFIABLE_BUT_NOT_ENTAILED"


def test_negated_condition_and_disjunction_keep_their_formula():
    source, payload = fixture()
    payload["scope_definitions"][0]["condition"] = {"expression": {"op": "or", "args": [
        {"op": "not", "arg": {"op": "fact", "label": "licensed"}},
        {"op": "fact", "label": "trained"}]}}
    env = compose(source, payload)
    assert check(env, {"licensed": False}) == "VALID"
    assert check(env, {"licensed": True, "trained": False}) == "SATISFIABLE_BUT_NOT_ENTAILED"


@pytest.mark.parametrize("defect", ["missing", "cycle", "direction", "offset", "member", "duplicate", "parent"])
def test_invalid_binding_rejects_the_whole_generation(defect):
    source, payload = fixture()
    scope = payload["scope_definitions"][0]
    if defect == "missing":
        payload["atoms"][0]["scope_refs"] = ["absent"]
    elif defect == "cycle":
        scope["parents"] = ["access"]
    elif defect == "direction":
        scope["direction"] = "necessary"
    elif defect == "offset":
        scope["evidence"]["start"] += 1
        scope["evidence"]["end"] += 1
    elif defect == "member":
        scope["members"] = [excerpt(source, "You may")]
    elif defect == "duplicate":
        payload["scope_definitions"].append(copy.deepcopy(scope))
    else:
        scope["parents"] = ["absent"]
    with pytest.raises(ValueError):
        compose(source, payload)


def test_shared_reference_preserves_same_predicate_ids_in_multiple_rules():
    source, payload = fixture()
    more = "You may inspect the ledger."
    source += "\n" + more
    atom = copy.deepcopy(payload["atoms"][0])
    atom.update(source_quote=more, source_evidence=excerpt(source, more),
                action={"label": "inspect the ledger", "modality": "may"})
    payload["atoms"].append(atom)
    payload["scope_definitions"][0]["members"].append(excerpt(source, more))
    env = compose(source, payload)
    conditions = [d for d in env["declarations"] if d.get("symbol_id", "").startswith("has_")]
    assert len(conditions) == 2 and len(env["rules"]) == 2
    assert check(env, {"trained": True, "licensed": True}, action="inspect the ledger") == "VALID"
    assert check(env, {"trained": True}, action="inspect the ledger") == "SATISFIABLE_BUT_NOT_ENTAILED"


def test_nested_scopes_are_explicit_and_expand_parent_conditions_once():
    source, payload = fixture()
    prefix = "Active accounts\n"
    source = prefix + source
    scope = payload["scope_definitions"][0]
    for evidence in [scope["evidence"], *scope["members"], payload["atoms"][0]["source_evidence"]]:
        evidence["start"] += len(prefix)
        evidence["end"] += len(prefix)
    parent = {"scope_id": "account", "direction": "enables", "condition": {"label": "active account"},
              "evidence": excerpt(source, "Active accounts"), "members": copy.deepcopy(scope["members"])}
    scope["parents"] = ["account"]
    payload["scope_definitions"].append(parent)
    env = compose(source, payload)
    assert check(env, {"trained": True, "licensed": True}) == "SATISFIABLE_BUT_NOT_ENTAILED"
    assert check(env, {"trained": True, "licensed": True, "active account": True}) == "VALID"


def test_exact_member_offsets_disambiguate_repeated_rule_quotes():
    source, payload = fixture()
    prefix = payload["atoms"][0]["source_quote"] + "\n"
    source = prefix + source
    scope = payload["scope_definitions"][0]
    for evidence in [scope["evidence"], *scope["members"], payload["atoms"][0]["source_evidence"]]:
        evidence["start"] += len(prefix)
        evidence["end"] += len(prefix)
    env = compose(source, payload)
    assert env["rules"][0]["provenance"][-1]["start"] == len(prefix) + len(scope["evidence"]["quote"]) + 1
    review = audit_car(source, payload["atoms"], scope_definitions=payload["scope_definitions"])
    assert review["units"][0]["citation_status"] == "unreferenced"
    assert not review["semantic_fidelity_certified"]


def test_coercion_cannot_strip_scope_contract_or_bad_direction():
    source, payload = fixture()
    assert compose(source, coerce_atom_list_envelope(payload)) == compose(source, payload)
    payload["scope_definitions"][0]["direction"] = "equivalent"
    with pytest.raises(ValueError):
        compose(source, coerce_atom_list_envelope(payload))


def test_citation_preflight_reports_invalid_reference_as_an_error():
    source, payload = fixture()
    payload["atoms"][0]["scope_refs"] = ["missing"]
    review = audit_car(source, payload["atoms"], scope_definitions=payload["scope_definitions"])
    assert any(i["code"] == "invalid_condition_scope" and i["severity"] == "error" for i in review["issues"])


@pytest.mark.parametrize("action,kind", [
    ("enter the laboratory", "YES_NO_PERMISSION"),
    ("request a sabbatical", "YES_NO_PERMISSION"),
    ("renew the licence", "YES_NO_OBLIGATION"),
    ("download the statement", "YES_NO_PERMISSION"),
])
def test_cli_rebuild_uses_shared_formula_with_unknown_and_complete_scenarios(tmp_path, action, kind):
    import json

    from test_frontend_pilot import execute, fill_phase2, seed
    from test_frontend_pilot import payload as phase_payload

    modality = "must" if kind == "YES_NO_OBLIGATION" else "may"
    source, car = fixture(action=action, modality=modality)
    base, bundle = seed(tmp_path, source, car["atoms"], question=f"{'Must' if modality == 'must' else 'May'} I {action}?")
    (bundle / "formalize_car.json").write_text(json.dumps(car))
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict")
    ids = {d["symbol_id"] for d in phase_payload(bundle, "scenario")["policy_vocabulary"]["symbols"]}
    assert {default_condition_id("trained"), default_condition_id("licensed")} <= ids
    fill_phase2(bundle, premise={"op": "ref", "symbol_id": default_condition_id("trained")}, kind=kind)
    assert "Score           : ABSTAIN" in execute(base, bundle, "--consume-bundle")
    fill_phase2(bundle, premise={"op": "and", "args": [
        {"op": "ref", "symbol_id": default_condition_id("trained")},
        {"op": "ref", "symbol_id": default_condition_id("licensed")}]}, kind=kind)
    assert "Score           : TP" in execute(base, bundle, "--consume-bundle")


def test_cli_rejects_missing_scopes_before_dependent_fills(tmp_path):
    import json

    from test_frontend_pilot import execute, seed

    source, car = fixture()
    base, bundle = seed(tmp_path, source, car["atoms"], question="May I enter the laboratory?")
    car["scope_definitions"] = []
    (bundle / "formalize_car.json").write_text(json.dumps(car))
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict", success=False)
    assert not (bundle / "question.prompt.txt").exists()
    assert not (bundle / "scenario.prompt.txt").exists()


def test_shared_conditions_do_not_erase_explicit_exceptions():
    source, car = fixture()
    car["atoms"][0]["exceptions"] = [{"label": "equipment unsafe"}]
    env = compose(source, car)
    assert check(env, {"trained": True, "licensed": True, "equipment unsafe": False}) == "VALID"
    assert check(env, {"trained": True, "licensed": True, "equipment unsafe": True}) == "SATISFIABLE_BUT_NOT_ENTAILED"
    assert check(env, {"trained": True, "licensed": True}) == "SATISFIABLE_BUT_NOT_ENTAILED"


def test_scope_evidence_roundtrips_unicode_and_crlf_offsets():
    source, car = fixture()
    prefix = "Résumé — £5\r\n"
    source = prefix + source
    scope = car["scope_definitions"][0]
    for evidence in [scope["evidence"], *scope["members"], car["atoms"][0]["source_evidence"]]:
        evidence["start"] += len(prefix)
        evidence["end"] += len(prefix)
    assert check(compose(source, car), {"trained": True, "licensed": True}) == "VALID"


def test_definition_only_refinement_is_persisted_and_invalidates_dependents(tmp_path, monkeypatch):
    import json
    from functools import partial

    from app.documents.normalization import normalize_document
    from test_frontend_pilot import execute, fill_phase2, seed

    from bench import arc_bench as arc
    from bench.refinement_runtime import RefinementRuntime

    source, corrected = fixture()
    initial = copy.deepcopy(corrected)
    initial["scope_definitions"][0]["condition"] = {"label": "trained"}
    question = "May I enter the laboratory?"
    base, bundle = seed(tmp_path, source, initial["atoms"], question=question)
    (bundle / "formalize_car.json").write_text(json.dumps(initial))
    execute(base, bundle, "--advance-bundle")
    fill_phase2(bundle, premise={"op": "ref", "symbol_id": default_condition_id("trained")})
    assert "Score           : TP" in execute(base, bundle, "--consume-bundle")
    meta = json.loads((bundle / "manifest.json").read_text())
    document = normalize_document(source, source_name="https://synthetic.invalid/pilot")
    runtime = RefinementRuntime(
        bundle, policy=source, scenario="INPUT_SCENARIO_PRIVATE_MARKER", question=question,
        semantic_view=arc._refinement_semantic_view, split_prompt=arc._split_phase_prompt_file,
        validate_generation=partial(arc._validate_refinement_candidate, norm_doc=document,
            span_id=document.spans[0].span_id, proposal_id=meta["proposal_id"],
            document_id=document.document_id, source_text=source),
    )
    with monkeypatch.context() as patch:
        patch.setattr(arc, "_ACTIVE_REFINEMENT_RUNTIME", runtime)
        arc.write_refine_bundle(bundle, existing_atoms_payload=initial,
            targets=[{"target_type": "unsupported_fragment", "text": source,
                      "reason": "Retain both explicit source conditions."}],
            proposal_id=meta["proposal_id"], policy_text=source)
    (bundle / "refine_car.json").write_text(json.dumps(corrected))
    preview = execute(base, bundle, "--apply-refine-car")
    assert "CAR refinement previewed" in preview
    assert json.loads((bundle / "formalize_car.json").read_text()) == initial
    assert json.loads((bundle / "refine_scenario.json").read_text()).get("_fill_me")
    from test_refinement_workflow import fill_phase2 as fill_rebuilt
    fill_rebuilt(bundle, Expr.ref(default_condition_id("trained")), "enter the laboratory", refinement=True)
    output = execute(base, bundle, "--apply-refine-all")
    assert "Score           : ABSTAIN" in output
    saved = json.loads((bundle / "formalize_car.json").read_text())
    assert saved["scope_definitions"] == corrected["scope_definitions"]
    assert saved["atoms"] == initial["atoms"]
    state = json.loads((bundle / ".refinement_controller.json").read_text())
    assert state["requests"][0]["status"] == "accepted"
    assert len(state["seen_generations"]) == 2
    assert "Score           : ABSTAIN" in execute(base, bundle, "--consume-bundle")


def test_different_actors_do_not_share_a_condition_identity():
    source, car = fixture()
    car["atoms"][0]["condition"] = {"label": "licensed"}
    car["scope_definitions"][0]["condition"] = {"label": "licensed", "actor": "employer"}
    env = compose(source, car)
    assert check(env, {"licensed": True}) == "SATISFIABLE_BUT_NOT_ENTAILED"
    employer = next(d["symbol_id"] for d in env["declarations"] if d.get("actor") == "employer")
    assert employer != default_condition_id("licensed")
    module = PolicyModule(module_id="roles", declarations=env["declarations"], rules=env["rules"])
    claim = Claim(claim_id="c", source_text="Explicit independent role facts",
        premise=Expr(op="and", args=[Expr.ref(employer), Expr.ref(default_condition_id("licensed"))]),
        conclusion=Expr.ref(default_action_id("enter the laboratory", "may")))
    assert verify_claim(claim=claim, module=module).finding.value == "VALID"


def test_scope_depth_limit_cannot_be_bypassed_by_cached_parents():
    source, car = fixture()
    child = car["atoms"][0]["source_quote"]
    headings = [f"Scope level {i}" for i in range(65)]
    source = "\n".join([*headings, child])
    car["atoms"][0]["source_evidence"] = excerpt(source, child)
    car["atoms"][0]["scope_refs"] = ["level64"]
    car["scope_definitions"] = [{
        "scope_id": f"level{i}", "direction": "enables", "condition": {"label": "trained"},
        "parents": [f"level{i-1}"] if i else [], "evidence": excerpt(source, heading),
        "members": [excerpt(source, child)],
    } for i, heading in enumerate(headings)]
    with pytest.raises(ValueError, match="nesting limit"):
        compose(source, car)


def test_unbound_tree_path_cannot_ignore_scope_references():
    from app.policy_builder.relation_rules import compose_envelope_from_trees

    _, car = fixture()
    with pytest.raises(ValueError, match="monolithic"):
        compose_envelope_from_trees(trees=[], answers={"leaf": car["atoms"][0]},
                                    proposal_id="p", document_id="d", span_id="s")


def test_scoped_prohibition_still_refutes_permission(tmp_path):
    import json

    from test_frontend_pilot import execute, fill_phase2, seed

    source, car = fixture(modality="must_not")
    base, bundle = seed(tmp_path, source, car["atoms"], question="May I enter the laboratory?", gold="no")
    (bundle / "formalize_car.json").write_text(json.dumps(car))
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict")
    fill_phase2(bundle, premise={"op": "and", "args": [
        {"op": "ref", "symbol_id": default_condition_id("trained")},
        {"op": "ref", "symbol_id": default_condition_id("licensed")}]})
    assert "Score           : TN" in execute(base, bundle, "--consume-bundle")
