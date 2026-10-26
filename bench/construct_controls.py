#!/usr/bin/env python3
"""Independent partial-observation truth tables and a complete offline example."""
# ruff: noqa: E402
from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.dsl.ast import Expr
from app.translation import construct_service
from app.translation.construct_models import ConstructTheory
from app.translation.decision import Citation, DecisionSymbol, Observation, PublicInput
from app.translation.route_models import (
    DecisionContract,
    DecisionRoute,
    ExhaustiveRoutes,
    Guard,
    HeadingScope,
    QuestionTarget,
    Requirement,
    RouteGoal,
    TargetIdentity,
)


def fixture(observed=None, action="enter"):
    observed = observed or {}
    lines = ["# Participant policy", "Qualified means registered and aged at least 18.",
             f"Qualified local participants may {action} unless suspended.",
             f"Participants may {action} only with an active pass.",
             f"The qualified local route with an active pass and no suspension is the only way to {action}."]
    statements = [f"My age is {value} years." if name == "age" else
                  f"My {name} status is {'true' if value else 'false'}." for name, value in observed.items()]
    public = PublicInput(policy_text="\n".join(lines), question=f"May I {action}?",
                         scenario=" ".join(statements) or "I am asking about the service.")
    def cite(quote, text=public.policy_text):
        start = text.index(quote)
        return Citation(start=start, end=start + len(quote), quote=quote)
    c = [cite(line) for line in lines]
    scope = (HeadingScope(heading=c[0], treatment="descriptive", reason="Document title."),)
    def symbol(name, kind="fact", **options):
        return DecisionSymbol(symbol_id=name, kind=kind, description=name, actor="participant", object="service", **options)
    target = TargetIdentity(symbol_id="allowed", actor="participant", action=action, object="service", level="permission")
    goal = RouteGoal(symbols=(symbol("allowed", "permission"),), query=Expr.ref("allowed"),
        question_evidence=(cite(public.question, public.question),), interpretation="Permission for this participant.",
        contract=DecisionContract(answer_mode="conditional", targets=(QuestionTarget(**target.model_dump(),
            evidence=(cite(public.question, public.question),)),), interpretation="Permission, not an obligation."))
    def guard(sid):
        return Guard(condition_id="guard_" + sid, assertion=Expr.ref(sid), evidence=(c[2],), interpretation=sid)
    route = DecisionRoute(route_id="qualified_route", target=target, polarity="positive", force="sufficient",
        prerequisites=(guard("qualified"),), scope=(guard("local"),), exceptions=(guard("suspended"),),
        evidence=(c[2],), heading_scope=scope, interpretation="Qualified local nonsuspended route.")
    requirement = Requirement(requirement_id="active_required", target=target,
        condition=Guard(condition_id="guard_active", assertion=Expr.ref("active"), evidence=(c[3],), interpretation="Active pass required."),
        heading_scope=scope, interpretation="A shared necessary constraint.")
    exhaustive = ExhaustiveRoutes(coverage_id="only_route", target=target, route_ids=(route.route_id,),
        evidence=(c[4],), heading_scope=scope, interpretation="Separate evidence closes the alternatives.")
    symbols = [symbol(sid).model_dump(mode="json") for sid in ("registered", "local", "active", "suspended", "qualified")]
    symbols.append(symbol("age", sort="Int", unit="years").model_dump(mode="json"))
    evidence = {"registered": 1, "age": 1, "qualified": 1, "local": 2, "suspended": 2, "active": 3}
    facts = [{"symbol_id": sid, "role": "derived" if sid == "qualified" else "primitive",
              "observation_question": None if sid == "qualified" else "What is the scenario value of " + sid + "?",
              "evidence": [c[n].model_dump(mode="json")]} for sid, n in evidence.items()]
    definition = {"definition_id": "qualified_definition", "symbol_id": "qualified", "relation": "equivalent",
        "expression": Expr(op="and", args=(Expr.ref("registered"), Expr(op="ge", left=Expr.ref("age"), right=Expr.integer(18)))).model_dump(mode="json"),
        "evidence": [c[1].model_dump(mode="json")], "heading_scope": [s.model_dump(mode="json") for s in scope],
        "interpretation": "Exact global factual definition, including the threshold."}
    def binding(kind, owner, condition=None):
        return {"kind": kind, "owner_id": owner, "condition_id": condition}
    # Explicit fixture inventory; it does not call the implementation's collector.
    bindings = [[], [binding("definition", "definition:qualified_definition"), *[binding("fact", "fact:" + s) for s in ("registered", "age", "qualified")]],
        [binding("sufficient", "route:qualified_route"), binding("prerequisite", "route:qualified_route", "guard_qualified"),
         binding("scope", "route:qualified_route", "guard_local"), binding("exception", "route:qualified_route", "guard_suspended"),
         binding("fact", "fact:local"), binding("fact", "fact:suspended")],
        [binding("necessary", "requirement:active_required"), binding("fact", "fact:active")],
        [binding("exhaustive", "coverage:only_route")]]
    units = [{"unit_ids": [f"u{i + 1:04d}"], "disposition": "structured" if values else "irrelevant",
              "bindings": values, "reason": "Explicit source relation." if values else "Document title."} for i, values in enumerate(bindings)]
    theory = ConstructTheory.model_validate({"symbols": symbols, "routes": [route.model_dump(mode="json")],
        "requirements": [requirement.model_dump(mode="json")], "exhaustive": [exhaustive.model_dump(mode="json")],
        "units": units, "facts": facts, "definitions": [definition]})
    observations = []
    for name, value in (observed or {}).items():
        assertion = (Expr(op="eq", left=Expr.ref(name), right=Expr.integer(value)) if name == "age" else
                     Expr.ref(name) if value else Expr(op="not", arg=Expr.ref(name)))
        observations.append(Observation(assertion=assertion, evidence=(cite(public.scenario, public.scenario),), interpretation="Control observation."))
    scenario = construct_service.SCHEMAS["scenario"](observations=tuple(observations))
    return public, goal, theory, scenario


def evaluate(expr, values):
    op = expr["op"]
    if op == "ref":
        return values[expr["symbol_id"]]
    if op in {"bool", "int"}:
        return expr[op + "_value"]
    if op == "not":
        return not evaluate(expr["arg"], values)
    if op == "and":
        return all(evaluate(v, values) for v in expr["args"])
    if op == "or":
        return any(evaluate(v, values) for v in expr["args"])
    left, right = evaluate(expr["left"], values), evaluate(expr["right"], values)
    return {"eq": left == right, "ge": left >= right, "gt": left > right,
            "le": left <= right, "lt": left < right}[op]


def run_controls(actions=("enter", "receive_support", "operate")):
    names = ("registered", "local", "active", "suspended", "age")
    checked = branches = 0
    for action in actions:
        for partial in itertools.product((None, False, True), repeat=4):
            for age in (None, 17, 18):
                observed = {n: v for n, v in zip(names[:4], partial, strict=True) if v is not None}
                if age is not None:
                    observed["age"] = age
                public, goal, theory, scenario = fixture(observed, action)
                result = construct_service.decide_routes(public, goal, theory, scenario)
                completions = []
                for values in itertools.product(*[(observed[n],) if n in observed else (17, 18) if n == "age" else (False, True) for n in names]):
                    row = dict(zip(names, values, strict=True))
                    answer = row["registered"] and row["local"] and row["active"] and not row["suspended"] and row["age"] >= 18
                    completions.append((row, answer))
                answers = {answer for _, answer in completions}
                expected = "yes" if answers == {True} else "no" if answers == {False} else "conditional"
                assert result["answer"] == expected
                assert result["conditional_coverage_complete"]
                for row, expected in completions:
                    matching = [branch for branch in result["conditional_branches"] if evaluate(branch["condition"], row)]
                    assert matching and all((branch["answer"] == "yes") == expected for branch in matching)
                checked += 1
                branches += len(result["conditional_branches"])
    return {"partial_observation_cases": checked, "checked_branches": branches, "families": len(actions),
            "oracle": "independent truth-table formula over five primitive facts", "external_model_calls": 0}


def offline_example(out):
    from bench.source_decision import consume_route_phases
    if out.exists():
        raise ValueError("use a new example directory")
    out.mkdir(parents=True)
    public, goal, theory, scenario = fixture({"registered": True, "local": True, "age": 18, "suspended": False})
    for value, phase in ((goal, "goal"), (theory, "policy"), (scenario, "scenario")):
        result = consume_route_phases(public, out, prepare=True, service=construct_service)
        assert result["status"] == "awaiting_" + phase
        request = json.loads((out / f"{phase}.request.json").read_text())
        receipt = {"request_sha256": request["request_sha256"], "provider": "fixture", "model": "deterministic-construct-controls", "response": value.model_dump(mode="json")}
        (out / f"{phase}.response.json").write_text(json.dumps(receipt, indent=2) + "\n")
    result = consume_route_phases(public, out, prepare=False, service=construct_service)
    assert result["answer"] == "conditional"
    assert {tuple(b["required_facts"]) for b in result["conditional_branches"]} == {("active",)}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    return {"status": "completed", "answer": result["answer"], "required_facts": ["active"], "external_model_calls": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--example", type=Path, required=True)
    args = parser.parse_args()
    report = {"truth_tables": run_controls(), "offline": offline_example(args.example)}
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
