"""Cross-cutting route semantics; no benchmark IDs, answers or stored fills."""
from __future__ import annotations

import json

import pytest
from app.dsl.ast import Expr
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation.conditional_answers import decide_routes, support_preflight
from app.translation.decision import Citation, DecisionSymbol, Observation, PublicInput, Situation
from app.translation.route_compiler import (
    compile_routes,
    normalize_route_theory,
    route_semantic_hash,
)
from app.translation.route_models import (
    DecisionContract,
    DecisionRoute,
    ExhaustiveRoutes,
    Guard,
    HeadingScope,
    QuestionTarget,
    Requirement,
    RouteGoal,
    RouteTheory,
    TargetIdentity,
)
from app.translation.route_service import request_for, run_live, validate_response
from app.translation.source_outline import governing_headings, source_outline


def cite(text, quote=None):
    quote = text if quote is None else quote
    start = text.index(quote)
    return Citation(start=start, end=start + len(quote), quote=quote)


def symbol(name, kind="fact", **kw):
    return DecisionSymbol(symbol_id=name, kind=kind, description=name, actor="applicant",
                          object="application", **kw)


def case(*, force="sufficient", requirement=False, exhaustive=False, mode="conditional"):
    public = PublicInput(policy_text="Registered applicants may submit. Applicants must be adults. Only registered applicants may submit.",
                         question="May I submit an application?", scenario="I am registered. I am an adult.")
    target = TargetIdentity(symbol_id="submit", actor="applicant", action="submit",
                            object="application", level="application")
    goal = RouteGoal(symbols=(symbol("submit", "permission"),), query=Expr.ref("submit"),
                     question_evidence=(cite(public.question),), interpretation="Permission to apply.",
                     contract=DecisionContract(answer_mode=mode, targets=(QuestionTarget(
                         **target.model_dump(), evidence=(cite(public.question),)),),
                         interpretation="Application permission, with source-backed conditions."))
    registered = Guard(condition_id="registered_guard", assertion=Expr.ref("registered"),
                       evidence=(cite(public.policy_text, "Registered applicants may submit."),),
                       interpretation="Registered status.")
    route = DecisionRoute(route_id="registered_route", target=target, polarity="positive",
                          force=force, prerequisites=(registered,), evidence=registered.evidence,
                          interpretation="Registered applicants have permission to submit.")
    reqs = (Requirement(requirement_id="adult_requirement", target=target,
                         condition=Guard(condition_id="adult_guard", assertion=Expr.ref("adult"),
                                         evidence=(cite(public.policy_text, "Applicants must be adults."),),
                                         interpretation="Adult prerequisite."),
                         interpretation="Submission requires adulthood."),) if requirement else ()
    covers = (ExhaustiveRoutes(coverage_id="only_registered", target=target,
                               route_ids=(route.route_id,),
                               evidence=(cite(public.policy_text, "Only registered applicants may submit."),),
                               interpretation="Registration exhausts application permission."),) if exhaustive else ()
    theory = RouteTheory(symbols=(symbol("registered"), symbol("adult")), routes=(route,),
                         requirements=reqs, exhaustive=covers)
    return public, goal, theory


def situation(public, **facts):
    return Situation(observations=tuple(Observation(
        assertion=Expr.ref(s) if v else Expr(op="not", arg=Expr.ref(s)),
        evidence=(cite(public.scenario),), interpretation="Control observation.") for s, v in facts.items()))


def branches(result):
    return {b["answer"]: Expr.model_validate(b["condition"]) for b in result["conditional_branches"]}


def test_identical_imported_declarations_preserve_proofs_and_scenario_vocabulary():
    public, goal, theory = case(requirement=True)
    target = theory.routes[0].target
    repeated = theory.model_copy(update={"symbols": (*goal.symbols, *theory.symbols), "targets": (target,)})
    assert normalize_route_theory(goal, repeated) == theory
    assert normalize_route_theory(goal, normalize_route_theory(goal, repeated)) == theory
    assert compile_routes(public, goal, repeated) == compile_routes(public, goal, theory)
    assert route_semantic_hash(public, goal, repeated) == route_semantic_hash(public, goal, theory)
    raw = repeated.model_dump(mode="json")
    snapshot = json.dumps(raw)
    assert validate_response("policy", public, raw, goal) == theory
    assert json.dumps(raw) == snapshot
    assert request_for("scenario", public, goal, repeated) == request_for("scenario", public, goal, theory)
    for observed in ({}, {"registered": True}, {"adult": False}, {"registered": True, "adult": True}):
        facts = situation(public, **observed)
        imported_result = decide_routes(public, goal, repeated, facts)
        original_result = decide_routes(public, goal, theory, facts)
        # The raw proposal hashes retain their different input inventories.
        assert imported_result.pop("route_theory_sha256") != original_result.pop("route_theory_sha256")
        assert imported_result == original_result


@pytest.mark.parametrize("field,value", [
    ("kind", "eligibility"), ("actor", "someone else"), ("object", "another application"),
    ("description", "different meaning"), ("unit", "days"),
])
def test_repeated_question_symbol_cannot_change_any_bound_field(field, value):
    public, goal, theory = case()
    changed = goal.symbols[0].model_copy(update={field: value})
    repeated = theory.model_copy(update={"symbols": (changed, *theory.symbols)})
    with pytest.raises(ValueError, match="conflicts with a question symbol"):
        compile_routes(public, goal, repeated)


@pytest.mark.parametrize("field,value", [
    ("actor", "another applicant"), ("action", "approve"), ("object", "another application"),
    ("level", "award"),
])
def test_repeated_target_cannot_change_the_bound_decision(field, value):
    public, goal, theory = case()
    changed = theory.routes[0].target.model_copy(update={field: value})
    with pytest.raises(ValueError, match="conflicts with a bound decision target"):
        compile_routes(public, goal, theory.model_copy(update={"targets": (changed,)}))


@pytest.mark.parametrize("kind", ["imported_symbol", "local_symbol", "imported_target"])
def test_duplicate_declarations_inside_one_policy_are_still_errors(kind):
    public, goal, theory = case()
    if kind == "imported_target":
        target = theory.routes[0].target
        repeated = theory.model_copy(update={"targets": (target, target)})
    else:
        symbol = goal.symbols[0] if kind == "imported_symbol" else theory.symbols[0]
        repeated = theory.model_copy(update={"symbols": (symbol, symbol)})
    with pytest.raises(ValueError, match="duplicate policy"):
        compile_routes(public, goal, repeated)


def test_open_sufficient_route_returns_yes_if_and_never_closed_world_no():
    public, goal, theory = case()
    result = decide_routes(public, goal, theory, Situation())
    assert result["answer"] == "conditional"
    assert branches(result) == {"yes": Expr.ref("registered")}
    assert not result["conditional_coverage_complete"]
    assert decide_routes(public, goal, theory, situation(public, registered=False))["answer"] == "abstain"
    assert decide_routes(public, goal, theory, situation(public, registered=True))["answer"] == "yes"


def test_explicit_exhaustive_route_returns_both_answer_branches():
    public, goal, theory = case(exhaustive=True)
    result = decide_routes(public, goal, theory, Situation())
    assert result["answer"] == "conditional"
    assert branches(result) == {"yes": Expr.ref("registered"),
                                "no": Expr(op="not", arg=Expr.ref("registered"))}
    assert result["conditional_coverage_complete"]


def test_shared_requirement_is_joined_before_a_grant_can_infer_it():
    public, goal, theory = case(requirement=True)
    result = decide_routes(public, goal, theory, situation(public, registered=True))
    assert branches(result) == {"yes": Expr.ref("adult"), "no": Expr(op="not", arg=Expr.ref("adult"))}
    assert result["answer"] == "conditional"
    assert result["observations"] == [o.model_dump(mode="json") for o in situation(public, registered=True).observations]
    assert result["conditional_coverage_complete"]


def test_shared_requirement_applies_to_every_alternative_route():
    public, goal, theory = case(requirement=True)
    other = theory.routes[0].model_copy(update={"route_id": "other", "prerequisites": ()})
    theory = theory.model_copy(update={"routes": (*theory.routes, other)})
    result = decide_routes(public, goal, theory, Situation())
    assert branches(result)["yes"] == Expr.ref("adult")
    assert result["answer"] == "conditional"


def test_necessary_constraint_alone_can_refute_but_cannot_grant():
    public, goal, theory = case(requirement=True)
    theory = theory.model_copy(update={"routes": ()})
    result = decide_routes(public, goal, theory, Situation())
    assert branches(result) == {"no": Expr(op="not", arg=Expr.ref("adult"))}
    assert decide_routes(public, goal, theory, situation(public, adult=True))["answer"] == "abstain"
    assert decide_routes(public, goal, theory, situation(public, adult=False))["answer"] == "no"


def test_determinate_mode_stops_for_missing_information_without_refill():
    public, goal, theory = case(mode="determinate")
    result = decide_routes(public, goal, theory, Situation())
    assert result["answer"] == "abstain" and not result["conditional_branches"]
    assert result["repair_plan"]["action"] == "stop_missing_information"
    assert result["repair_plan"]["owner"] is None
    assert result["repair_plan"]["missing_symbols"] == ["registered"]


@pytest.mark.parametrize("changed", [{"level": "award"}, {"action": "approve"}, {"actor": "authority"}, {"object": "payment"}])
def test_source_routes_cannot_silently_change_the_question_decision(changed):
    public, goal, theory = case()
    route = theory.routes[0]
    theory = theory.model_copy(update={"routes": (route.model_copy(update={"target": route.target.model_copy(update=changed)}),)})
    with pytest.raises(ValueError, match="bound actor/action/object/decision level"):
        compile_routes(public, goal, theory)


def test_query_occurrence_inside_necessary_condition_is_not_positive_support():
    public, goal, theory = case(requirement=True)
    theory = theory.model_copy(update={"routes": ()})
    preflight = support_preflight(public, goal, theory)
    assert preflight["support"] == {"yes": "unsat", "no": "sat"}
    assert preflight["ready_for_scenario"]


def test_discretionary_outcome_stops_before_scenario_and_bounded_review_stops_noop():
    public, goal, theory = case(force="discretionary")
    assert not support_preflight(public, goal, theory)["ready_for_scenario"]
    with pytest.raises(ValueError, match="before scenario"):
        request_for("scenario", public, goal, theory)
    provider = FixtureStructuredOutputProvider([goal, theory, theory])
    result = run_live(public, provider)
    assert result["status"] == "policy_support_review"
    assert result["repair_plan"]["action"] == "stop_no_progress"
    assert [r["phase"] for r in result["receipts"]] == ["goal", "policy", "policy"]


def test_support_review_rebuilds_source_before_one_scenario_call():
    public, goal, bad = case(force="discretionary")
    good = bad.model_copy(update={"routes": (bad.routes[0].model_copy(update={"force": "sufficient"}),)})
    provider = FixtureStructuredOutputProvider([goal, bad, good, situation(public, registered=True)])
    result = run_live(public, provider)
    assert result["answer"] == "yes"
    assert [r["phase"] for r in result["receipts"]] == ["goal", "policy", "policy", "scenario"]


def test_conditional_guards_cannot_assume_query_or_another_decision():
    public, goal, theory = case()
    route = theory.routes[0]
    bad = route.prerequisites[0].model_copy(update={"assertion": Expr.ref("submit")})
    with pytest.raises(ValueError, match="never decision conclusions"):
        compile_routes(public, goal, theory.model_copy(update={"routes": (route.model_copy(update={"prerequisites": (bad,)}),)}))


def test_headings_require_explicit_scope_accounting_and_keep_exact_offsets():
    public, goal, theory = case()
    policy = "<h1>Applicants</h1>\n<h2>Adults</h2>\nRegistered applicants may submit."
    public = public.model_copy(update={"policy_text": policy})
    route = theory.routes[0]
    evidence = (cite(policy, "Registered applicants may submit."),)
    g = route.prerequisites[0].model_copy(update={"evidence": evidence})
    route = route.model_copy(update={"prerequisites": (g,), "evidence": evidence})
    theory = theory.model_copy(update={"routes": (route,)})
    assert len(governing_headings(policy, evidence)) == 2
    with pytest.raises(ValueError, match="heading"):
        compile_routes(public, goal, theory)
    scopes = tuple(HeadingScope(heading=c, treatment="governing", condition_ids=(g.condition_id,),
                               reason="Control parent scope.") for c in governing_headings(policy, evidence))
    compile_routes(public, goal, theory.model_copy(update={"routes": (route.model_copy(update={"heading_scope": scopes}),)}))
    assert [h["parent_starts"] for h in source_outline(policy)] == [[], [0]]


def test_numeric_scenario_bounds_are_not_invented_exact_values():
    public, goal, theory = case()
    route = theory.routes[0]
    condition = Expr(op="ge", left=Expr.ref("age"), right=Expr.integer(18))
    g = route.prerequisites[0].model_copy(update={"assertion": condition})
    theory = theory.model_copy(update={"symbols": (symbol("age", sort="Int", unit="years"),),
                                      "routes": (route.model_copy(update={"prerequisites": (g,)}),)})
    observed = Situation(observations=(Observation(assertion=Expr(op="ge", left=Expr.ref("age"), right=Expr.integer(20)),
                                                  evidence=(cite(public.scenario),), interpretation="At least twenty."),))
    assert decide_routes(public, goal, theory, observed)["answer"] == "yes"
    assert branches(decide_routes(public, goal, theory, Situation()))["yes"] == condition


def test_overlapping_opposite_grants_do_not_get_vacuous_conditional_proofs():
    public, goal, theory = case()
    opposite = theory.routes[0].model_copy(update={"route_id": "negative", "polarity": "negative"})
    theory = theory.model_copy(update={"routes": (*theory.routes, opposite)})
    result = decide_routes(public, goal, theory, Situation())
    assert result["answer"] == "abstain"
    assert not result["conditional_branches"]
    assert result["rejected_conditions"]
    assert result["repair_plan"]["owner"] == "policy"


def test_payloads_keep_annotations_and_scenario_evidence_out_of_policy():
    public, goal, theory = case()
    policy = request_for("policy", public, goal)
    scenario = request_for("scenario", public, goal, theory)
    assert set(policy["payload"]) == {"policy_text", "source_outline", "goal"}
    assert set(scenario["payload"]) == {"scenario", "symbols"}
    assert "gold" not in json.dumps(policy)
    assert validate_response("policy", public, theory.model_dump(mode="json"), goal) == theory


def test_composite_question_keeps_conjunction_and_negative_alternatives():
    public, goal, theory = case(exhaustive=True)
    second = TargetIdentity(symbol_id="other", actor="applicant", action="renew", object="application", level="application")
    goal = goal.model_copy(update={"symbols": (*goal.symbols, symbol("other", "permission")),
                                  "query": Expr(op="and", args=(goal.query, Expr.ref("other"))),
                                  "contract": goal.contract.model_copy(update={"targets": (*goal.contract.targets,
                                      QuestionTarget(**second.model_dump(), evidence=(cite(public.question),)))})})
    route = theory.routes[0].model_copy(update={"route_id": "second", "target": second,
        "prerequisites": (theory.routes[0].prerequisites[0].model_copy(update={"condition_id": "other_guard", "assertion": Expr.ref("adult")}),)})
    cover = theory.exhaustive[0].model_copy(update={"coverage_id": "second_coverage", "target": second,
                                                  "route_ids": ("second",)})
    theory = theory.model_copy(update={"routes": (*theory.routes, route), "exhaustive": (*theory.exhaustive, cover)})
    result = decide_routes(public, goal, theory, Situation())
    assert result["answer"] == "conditional"
    assert len(result["conditional_branches"]) == 3
    assert result["conditional_coverage_complete"]


def test_exhaustive_constraints_cannot_manufacture_an_unobserved_alternative():
    public, goal, theory = case(exhaustive=True)
    extra = theory.routes[0].model_copy(update={"route_id": "extra", "prerequisites": (
        theory.routes[0].prerequisites[0].model_copy(update={"condition_id": "extra_guard", "assertion": Expr.ref("adult")}),)})
    theory = theory.model_copy(update={"routes": (*theory.routes, extra)})
    result = decide_routes(public, goal, theory, situation(public, adult=True))
    assert result["answer"] == "conditional"
    assert branches(result) == {"yes": Expr.ref("registered"), "no": Expr(op="not", arg=Expr.ref("registered"))}


def test_unknown_exception_is_returned_as_an_explicit_residual_guard():
    public, goal, theory = case()
    route = theory.routes[0]
    exception = route.prerequisites[0].model_copy(update={"condition_id": "exception_guard", "assertion": Expr.ref("adult")})
    theory = theory.model_copy(update={"routes": (route.model_copy(update={"exceptions": (exception,)}),)})
    result = decide_routes(public, goal, theory, situation(public, registered=True))
    assert branches(result) == {"yes": Expr(op="not", arg=Expr.ref("adult"))}
    assert result["answer"] == "conditional"


def test_conditional_proof_uses_the_kernel_and_does_not_mutate_observations():
    public, goal, theory = case(requirement=True)
    observed = situation(public, registered=True)
    before = observed.model_dump_json()
    result = decide_routes(public, goal, theory, observed)
    assert observed.model_dump_json() == before
    for branch in result["conditional_branches"]:
        assert branch["verification"]["finding"] == "VALID"
        assert branch["verification"]["independently_validated"]
        assert [s["symbol_id"] for s in branch["condition_symbols"]] == ["adult"]


def test_contradictory_observations_are_owned_by_scenario():
    public, goal, theory = case()
    observed = Situation(observations=(*situation(public, registered=True).observations,
                                       *situation(public, registered=False).observations))
    result = decide_routes(public, goal, theory, observed)
    assert result["answer"] == "abstain" and not result["conditional_branches"]
    assert result["repair_plan"] == {"owner": "scenario", "action": "review_contradictory_observations"}


def test_raw_html_and_markdown_offsets_keep_section_boundaries():
    text = "# Parent\n## First\nOne.\n## Second\nTwo."
    first = governing_headings(text, (cite(text, "One."),))
    second = governing_headings(text, (cite(text, "Two."),))
    assert [c.quote for c in first] == ["# Parent", "## First"]
    assert [c.quote for c in second] == ["# Parent", "## Second"]
    assert all(text[c.start:c.end] == c.quote for c in (*first, *second))


def test_discretionary_guard_still_requires_a_well_typed_boolean_expression():
    public, goal, theory = case(force="discretionary")
    route = theory.routes[0]
    g = route.prerequisites[0].model_copy(update={"assertion": Expr.integer(3)})
    with pytest.raises(ValueError):
        compile_routes(public, goal, theory.model_copy(update={"routes": (route.model_copy(update={"prerequisites": (g,)}),)}))


def test_reused_condition_id_cannot_change_meaning():
    public, goal, theory = case()
    route = theory.routes[0]
    other = route.model_copy(update={"route_id": "second", "prerequisites": (
        route.prerequisites[0].model_copy(update={"assertion": Expr.ref("adult")}),)})
    with pytest.raises(ValueError, match="reused condition id"):
        compile_routes(public, goal, theory.model_copy(update={"routes": (*theory.routes, other)}))


def test_offline_dependent_phases_and_stale_receipts(tmp_path):
    from bench.source_decision import consume_route_phases
    public, goal, theory = case(requirement=True)
    def consumer():
        return consume_route_phases(public, tmp_path, prepare=True)
    assert consumer()["status"] == "awaiting_goal"
    for phase, value in (("goal", goal), ("policy", theory), ("scenario", situation(public, registered=True))):
        request = json.loads((tmp_path / f"{phase}.request.json").read_text())
        (tmp_path / f"{phase}.response.json").write_text(json.dumps({
            "request_sha256": request["request_sha256"], "model": "fixture-v1", "provider": "fixture",
            "response": value.model_dump(mode="json")}))
        result = consumer()
    assert result["answer"] == "conditional"
    assert {r["phase"] for r in result["receipts"]} == {"goal", "policy", "scenario"}
    stale = json.loads((tmp_path / "goal.response.json").read_text())
    stale["request_sha256"] = "wrong-protocol-or-input"
    (tmp_path / "goal.response.json").write_text(json.dumps(stale))
    with pytest.raises(ValueError, match="stale goal response"):
        consumer()


def test_offline_support_review_finishes_without_creating_a_scenario_request(tmp_path):
    from bench.source_decision import consume_route_phases
    public, goal, theory = case(force="discretionary")
    for name, value in (("goal", goal), ("policy", theory), ("policy.review", theory)):
        result = consume_route_phases(public, tmp_path, prepare=True)
        assert result["status"] == "awaiting_" + name.replace(".", "_")
        request = json.loads((tmp_path / f"{name}.request.json").read_text())
        (tmp_path / f"{name}.response.json").write_text(json.dumps({
            "request_sha256": request["request_sha256"], "model": "fixture-v1", "provider": "fixture",
            "response": value.model_dump(mode="json")}))
    result = consume_route_phases(public, tmp_path, prepare=True)
    assert result["repair_plan"]["action"] == "stop_no_progress"
    assert not (tmp_path / "scenario.request.json").exists()


def test_source_cli_preserves_the_explicit_route_contract(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    public, _, _ = case()
    source = tmp_path / "public.json"
    source.write_text(public.model_dump_json())
    result = subprocess.run([sys.executable, "bench/source_decision.py", "--protocol", "routes", "--input", str(source),
                             "--out", str(tmp_path / "run"), "--action", "prepare"],
                            cwd=Path(__file__).parents[1], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    request = json.loads((tmp_path / "run/item-0/goal.request.json").read_text())
    assert request["protocol"] == "source-routes-v1"
    assert "contract" in request["schema"]["required"]


def test_conditional_numeric_bounds_do_not_mix_units():
    public, goal, theory = case()
    route = theory.routes[0]
    g = route.prerequisites[0].model_copy(update={"assertion": Expr(op="lt", left=Expr.ref("mass"), right=Expr.ref("age"))})
    theory = theory.model_copy(update={"symbols": (symbol("mass", sort="Real", unit="kg"),
                                                   symbol("age", sort="Int", unit="years")),
                                      "routes": (route.model_copy(update={"prerequisites": (g,)}),)})
    with pytest.raises(ValueError, match="mixed numeric units"):
        decide_routes(public, goal, theory, Situation())


def test_reworded_explanations_are_not_semantic_refinement_progress():
    public, goal, theory = case(force="discretionary")
    reworded = theory.model_copy(update={"routes": (theory.routes[0].model_copy(
        update={"route_id": "renamed", "interpretation": "A new explanation with unchanged meaning."}),)})
    result = run_live(public, FixtureStructuredOutputProvider([goal, theory, reworded]))
    assert result["repair_plan"]["action"] == "stop_no_progress"


def test_overlapping_routes_are_diagnosed_before_any_scenario_request():
    public, goal, theory = case()
    opposite = theory.routes[0].model_copy(update={"route_id": "negative", "polarity": "negative"})
    theory = theory.model_copy(update={"routes": (*theory.routes, opposite)})
    result = support_preflight(public, goal, theory)
    assert not result["ready_for_scenario"] and result["next_owner"] == "policy"
    assert any(p["kind"] == "inconsistent_source_route" for p in result["problems"])


@pytest.mark.parametrize("op", ["or", "implies", "eq", "ne"])
def test_boolean_question_composition_has_proved_conditional_branches(op):
    public, goal, theory = case(exhaustive=True)
    q = goal.query
    # Repeating q avoids adding an unrelated target. Each expression retains
    # exact Boolean semantics, including tautology and contradiction.
    expression = (Expr(op=op, args=(q, Expr(op="not", arg=q))) if op == "or" else
                  Expr(op=op, antecedent=q, consequent=q) if op == "implies" else
                  Expr(op=op, left=q, right=Expr(op="not", arg=q)))
    goal = goal.model_copy(update={"query": expression})
    result = decide_routes(public, goal, theory, Situation())
    assert result["answer"] == ("no" if op == "eq" else "yes")
    assert result["conditional_coverage_complete"]
    assert all(b["verification"]["finding"] == "VALID" for b in result["conditional_branches"])


def test_model_cannot_change_the_callers_answer_mode():
    public, goal, _ = case(mode="determinate")
    with pytest.raises(ValueError, match="caller's answer mode"):
        validate_response("goal", public, goal.model_dump(mode="json"), answer_mode="conditional")


def test_new_route_proposals_cannot_mark_a_gap_as_legacy_unrelated():
    public, _, theory = case()
    raw = theory.model_dump(mode="json")
    raw["gaps"] = [{"evidence": cite(public.policy_text).model_dump(), "reason": "Unsupported source.",
                    "affects_query": False}]
    with pytest.raises(ValueError):
        RouteTheory.model_validate(raw)


def test_paired_first_pass_uses_routes_without_semantic_reviews(tmp_path):
    from bench.paired_decision import source_item
    public, goal, theory = case(mode="determinate")
    row = {**public.model_dump(), "id": "control"}
    result = source_item(row, tmp_path, FixtureStructuredOutputProvider([
        goal, theory, situation(public, registered=True)]), {"fixture": True}, 12000,
        source_protocol="source-routes-v1")
    assert result["answer"] == "yes" and result["status"] == "completed"
    assert len(result["receipts"]) == 3
    assert json.loads((tmp_path / "goal.request.json").read_text())["payload"]["answer_mode"] == "determinate"


def test_paired_structural_abstention_is_terminal_without_a_scenario_fill(tmp_path):
    from bench.paired_decision import source_item
    public, goal, theory = case(mode="determinate", force="discretionary")
    row = {**public.model_dump(), "id": "control"}
    result = source_item(row, tmp_path, FixtureStructuredOutputProvider([goal, theory]),
                         {"fixture": True}, 12000, source_protocol="source-routes-v1")
    assert result["answer"] == "abstain" and result["status"] == "completed"
    assert result["repair_plan"]["owner"] == "policy"
    assert len(result["receipts"]) == 2
    assert not (tmp_path / "scenario.request.json").exists()


def test_source_defined_factual_relations_can_constrain_facts_without_modal_laundering():
    public, goal, theory = case(requirement=True)
    target = theory.routes[0].target.model_copy(update={"level": "fact"})
    goal = goal.model_copy(update={"symbols": (symbol("submit"),),
        "contract": goal.contract.model_copy(update={"targets": (QuestionTarget(
            **target.model_dump(), evidence=(cite(public.question),)),)})})
    theory = theory.model_copy(update={
        "routes": (theory.routes[0].model_copy(update={"target": target}),),
        "requirements": (theory.requirements[0].model_copy(update={"target": target}),)})
    result = decide_routes(public, goal, theory, situation(public, submit=True))
    assert result["answer"] == "yes"
    assert not result["blockers"]
    assert result["conditional_coverage_complete"]
