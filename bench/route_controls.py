#!/usr/bin/env python3
"""Exhaustive finite semantic controls, not an LLM or dataset accuracy benchmark."""
# ruff: noqa: E402
from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.dsl.ast import Expr
from app.translation.conditional_answers import decide_routes
from app.translation.decision import Citation, DecisionSymbol, Observation, PublicInput, Situation
from app.translation.route_models import (
    DecisionContract,
    DecisionRoute,
    ExhaustiveRoutes,
    Guard,
    QuestionTarget,
    Requirement,
    RouteGoal,
    RouteTheory,
    TargetIdentity,
)

FAMILIES = ("open_grant", "necessary_only", "shared_requirement", "alternatives", "exception", "conflict")


def fixture(family, observed):
    sentences = {
        "a": "An applicant with A may submit.", "b": "An applicant with B may submit.",
        "required": "Submission requires C.", "only": "Submission is available only through these routes.",
        "exception": "An applicant with A may submit unless B holds.",
        "negative": "An applicant with B may not submit.",
    }
    selected = {"open_grant": ("a",), "necessary_only": ("required",),
                "shared_requirement": ("a", "required"), "alternatives": ("a", "b", "only"),
                "exception": ("exception", "only"), "conflict": ("a", "negative")}[family]
    public = PublicInput(policy_text="\n".join(sentences[s] for s in selected),
                         question="May the applicant submit?", scenario="; ".join(
                             f"{s.upper()} is {v}" for s, v in observed.items()) or "No factual status is supplied.")

    def citation(text):
        start = public.policy_text.index(text)
        return Citation(start=start, end=start + len(text), quote=text)

    def fact(s):
        return DecisionSymbol(symbol_id=s, kind="fact", description=s.upper(), actor="applicant", object="application")

    target = TargetIdentity(symbol_id="submit", actor="applicant", action="submit", object="application", level="application")
    q = Citation(start=0, end=len(public.question), quote=public.question)
    goal = RouteGoal(symbols=(DecisionSymbol(symbol_id="submit", kind="permission", description="Application submission",
                                            actor="applicant", object="application"),),
                     query=Expr.ref("submit"), question_evidence=(q,), interpretation="Application permission.",
                     contract=DecisionContract(answer_mode="conditional", targets=(QuestionTarget(
                         **target.model_dump(), evidence=(q,)),), interpretation="Conditional permission."))

    def route(rid, s, sentence, polarity="positive", exceptions=()):
        c = citation(sentences[sentence])
        g = Guard(condition_id=rid + "_guard", assertion=Expr.ref(s), evidence=(c,), interpretation="Source guard.")
        return DecisionRoute(route_id=rid, target=target, polarity=polarity, force="sufficient",
                             prerequisites=(g,), exceptions=exceptions, evidence=(c,), interpretation="Control route.")

    routes = []
    if family in ("open_grant", "shared_requirement", "alternatives", "conflict"):
        routes.append(route("a_route", "a", "a"))
    if family == "alternatives":
        routes.append(route("b_route", "b", "b"))
    if family == "conflict":
        routes.append(route("negative_route", "b", "negative", "negative"))
    if family == "exception":
        exception = Guard(condition_id="except_b", assertion=Expr.ref("b"),
                          evidence=(citation(sentences["exception"]),), interpretation="Exception B.")
        routes.append(route("exception_route", "a", "exception", exceptions=(exception,)))
    reqs = ()
    if family in ("necessary_only", "shared_requirement"):
        reqs = (Requirement(requirement_id="c_required", target=target,
                             condition=Guard(condition_id="c_guard", assertion=Expr.ref("c"),
                                             evidence=(citation(sentences["required"]),), interpretation="Required C."),
                             interpretation="Necessary condition."),)
    exhaustive = ()
    if family in ("alternatives", "exception"):
        exhaustive = (ExhaustiveRoutes(coverage_id="all_routes", target=target,
                                       route_ids=tuple(r.route_id for r in routes),
                                       evidence=(citation(sentences["only"]),), interpretation="Exhaustive source alternatives."),)
    theory = RouteTheory(symbols=tuple(fact(s) for s in "abc"), routes=tuple(routes),
                         requirements=reqs, exhaustive=exhaustive)
    situation = Situation(observations=tuple(Observation(
        assertion=Expr.ref(s) if value else Expr(op="not", arg=Expr.ref(s)),
        evidence=(Citation(start=0, end=len(public.scenario), quote=public.scenario),),
        interpretation="Explicit control observation.") for s, value in observed.items()))
    return public, goal, theory, situation


def oracle(family, f, q):
    # Direct truth conditions, independent of route assembly and SMT results.
    if family == "open_grant":
        return not f["a"] or q
    if family == "necessary_only":
        return not q or f["c"]
    if family == "shared_requirement":
        return (not (f["a"] and f["c"]) or q) and (not q or f["c"])
    if family == "alternatives":
        return q == (f["a"] or f["b"])
    if family == "exception":
        return q == (f["a"] and not f["b"])
    if family == "conflict":
        return (not f["a"] or q) and (not f["b"] or not q)
    raise ValueError(family)


def evaluate(expr, facts):
    if expr.op == "ref":
        return facts[expr.symbol_id]
    if expr.op == "bool":
        return expr.bool_value
    if expr.op == "not":
        return not evaluate(expr.arg, facts)
    if expr.op == "and":
        return all(evaluate(c, facts) for c in expr.args)
    if expr.op == "or":
        return any(evaluate(c, facts) for c in expr.args)
    if expr.op == "implies":
        return not evaluate(expr.antecedent, facts) or evaluate(expr.consequent, facts)
    raise ValueError("unexpected Boolean control operation")


def run_controls():
    start = time.perf_counter()
    rows = []
    worlds_checked = branches_checked = 0
    for family in FAMILIES:
        for partial in itertools.product((None, False, True), repeat=3):
            observed = {s: v for s, v in zip("abc", partial, strict=True) if v is not None}
            result = decide_routes(*fixture(family, observed))
            worlds = [dict(zip("abc", values, strict=True)) for values in itertools.product((False, True), repeat=3)
                      if all(dict(zip("abc", values, strict=True))[s] == v for s, v in observed.items())]
            models = [(f, [q for q in (False, True) if oracle(family, f, q)]) for f in worlds]
            all_consistent = all(qs for _, qs in models)
            forced_yes = all_consistent and all(qs == [True] for _, qs in models)
            forced_no = all_consistent and all(qs == [False] for _, qs in models)
            if result["answer"] in ("yes", "no"):
                assert forced_yes if result["answer"] == "yes" else forced_no, (family, observed, result["answer"])
            if forced_yes or forced_no:
                assert result["answer"] == ("yes" if forced_yes else "no"), (family, observed)
            for branch in result["conditional_branches"]:
                active = [(f, qs) for f, qs in models if evaluate(Expr.model_validate(branch["condition"]), f)]
                assert active, (family, observed, "vacuous condition")
                assert all(qs and qs == [branch["answer"] == "yes"] for _, qs in active), (family, observed, branch)
                branches_checked += 1
                worlds_checked += len(active)
            covered = bool(result["conditional_branches"]) and all(any(
                evaluate(Expr.model_validate(b["condition"]), f) for b in result["conditional_branches"]) for f in worlds)
            assert result["conditional_coverage_complete"] == covered
            rows.append({"family": family, "observed": observed, "answer": result["answer"],
                         "branches": len(result["conditional_branches"]), "complete": covered})
    return {"qualification": "exhaustive synthetic semantics; no LLM or dataset accuracy claim",
            "families": len(FAMILIES), "cases": len(rows), "proved_branches_checked": branches_checked,
            "branch_world_checks": worlds_checked, "external_provider_calls": 0,
            "elapsed_seconds": time.perf_counter() - start, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--example", type=Path, help="Write a complete synthetic offline example to a new directory")
    args = parser.parse_args()
    if args.out and args.out.exists() or args.example and args.example.exists():
        parser.error("use new output paths")
    report = run_controls()
    if args.example:
        from bench.source_decision import consume_route_phases
        public, goal, policy, scenario = fixture("shared_requirement", {"a": True})
        args.example.mkdir(parents=True)
        (args.example / "input.json").write_text(public.model_dump_json(indent=2) + "\n", encoding="utf-8")
        for phase, value in (("goal", goal), ("policy", policy), ("scenario", scenario)):
            consume_route_phases(public, args.example, prepare=True)
            request = json.loads((args.example / f"{phase}.request.json").read_text())
            (args.example / f"{phase}.response.json").write_text(json.dumps({
                "request_sha256": request["request_sha256"], "provider": "deterministic-fixture",
                "model": "synthetic-control-builder", "response": value.model_dump(mode="json")}, indent=2) + "\n", encoding="utf-8")
        example = consume_route_phases(public, args.example, prepare=False)
        assert example["answer"] == "conditional"
        (args.example / "result.json").write_text(json.dumps(example, indent=2) + "\n", encoding="utf-8")
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}))


if __name__ == "__main__":
    main()
