# ruff: noqa: E402
"""Audit frozen translations without changing answers, observations or sessions.

Completion support asks whether SOME consistent factual assignment can make a
query entailed by the fixed theory. It is diagnostic, never a licence to insert
that assignment into a scenario or answer Yes to a merely possible outcome.
"""

import argparse
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", type=Path, required=True)
parser.add_argument("--run", type=Path, required=True)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--timeout-ms", type=int, default=2000)
parser.add_argument("--generation", choices=("current", "initial"), default="current")
args = parser.parse_args()
sys.path[:0] = [str(args.source), str(args.source / "backend")]
import z3
from app.compiler.z3_compiler import compile_expr, compile_policy
from app.translation.decision import build_claim, decide, refs

from bench import source_refinement as cli


def support(theory, query, normative, timeout):
    # Free factual variables are existentially chosen by the outer SMT query.
    # Both quantifiers range over normative symbols ONLY. Existence prevents
    # an inconsistent completion from satisfying entailment vacuously.
    exists = z3.Exists(normative, theory) if normative else theory
    forced = (
        z3.ForAll(normative, z3.Implies(theory, query)) if normative else z3.Implies(theory, query)
    )
    solver = z3.Solver()
    solver.set(timeout=timeout)
    solver.add(exists, forced)
    result = solver.check()
    return {
        "status": str(result),
        "reason_unknown": solver.reason_unknown() if result == z3.unknown else None,
    }


def check_controls():
    f, h, q, n = z3.Bools("control_f control_h control_q control_n")
    cases = [
        ("no_rule", z3.BoolVal(True), q, [f], [q]),
        ("sufficient", z3.Implies(f, q), q, [f], [q]),
        ("necessary", z3.Implies(q, f), q, [f], [q]),
        ("equivalent", q == f, q, [f], [q]),
        (
            "inconsistent_completion",
            z3.And(z3.Implies(f, q), z3.Implies(f, z3.Not(q))),
            q,
            [f],
            [q],
        ),
        ("known_fact", z3.And(z3.Not(f), z3.Implies(f, q)), q, [f], [q]),
        (
            "auxiliary",
            z3.And(z3.Implies(f, n), z3.Implies(n, q), z3.Implies(q, h)),
            q,
            [f, h],
            [q, n],
        ),
    ]
    results = []
    for name, theory, query, facts, norms in cases:
        for polarity in (True, False):
            target = query if polarity else z3.Not(query)
            expected = False
            for values in itertools.product((False, True), repeat=len(facts)):
                models = []
                for normative_values in itertools.product((False, True), repeat=len(norms)):
                    substitutions = [
                        (v, z3.BoolVal(x)) for v, x in zip(facts + norms, values + normative_values, strict=True)
                    ]
                    if z3.is_true(z3.simplify(z3.substitute(theory, *substitutions))):
                        models.append(
                            z3.is_true(z3.simplify(z3.substitute(target, *substitutions)))
                        )
                if models and all(models):
                    expected = True
            actual = support(theory, target, norms, args.timeout_ms)["status"]
            assert actual == ("sat" if expected else "unsat"), (name, polarity, actual, expected)
            results.append({"control": name, "polarity": polarity, "status": actual})
    return results


controls = check_controls()
manifest = cli.verify(args.run)
files_before = {
    str(p.relative_to(args.run)): cli.sha(p) for p in args.run.rglob("*") if p.is_file()
}
records = []
for item in manifest["ids"]:
    session = cli.load(args.run, item, manifest)
    g = session.snapshot.generation if args.generation == "current" else session.snapshot.history[0]
    public = session.snapshot.public
    actual = decide(public, g.goal, g.policy, g.scenario)
    cg = g.goal.model_copy(update={"issues": (), "diagnostics": ()})
    cp = g.policy.model_copy(update={"gaps": (), "diagnostics": ()})
    cs = g.scenario.model_copy(update={"issues": (), "diagnostics": ()})
    ablations = {
        "without_policy_blockers": decide(public, g.goal, cp, g.scenario),
        "without_goal_scenario_blockers": decide(public, cg, g.policy, cs),
        "without_all_blockers": decide(public, cg, cp, cs),
    }
    module, claim = build_claim(public, cg, cp, cs)
    compiled = compile_policy(module)
    theory = z3.And(*compiled.all_constraints, *compiled.activations.values())
    observed = compile_expr(claim.premise, compiled.context)
    query = compile_expr(claim.conclusion, compiled.context)
    symbols = (*cg.symbols, *cp.symbols)
    kinds_by_id = {s.symbol_id: s.kind for s in symbols}
    normative = [compiled.context.symbols[s.symbol_id] for s in symbols if s.kind != "fact"]
    factual_rules = [
        constraint
        for r, constraint in zip(cp.rules, compiled.rule_constraints, strict=True)
        if all(kinds_by_id[s] == "fact" for s in refs(r.condition) | refs(r.head))
    ]
    factual_background = z3.And(
        *compiled.base_constraints, *factual_rules, *compiled.activations.values(), observed
    )
    manufactured = []
    for rule in cp.rules:
        if (
            rule.relation != "necessary"
            or not refs(rule.condition)
            or any(kinds_by_id[s] != "fact" for s in refs(rule.condition))
        ):
            continue
        condition = compile_expr(rule.condition, compiled.context)
        full_solver, fact_solver = z3.Solver(), z3.Solver()
        full_solver.set(timeout=args.timeout_ms)
        fact_solver.set(timeout=args.timeout_ms)
        full_solver.add(theory, observed, z3.Not(condition))
        fact_solver.add(factual_background, z3.Not(condition))
        if full_solver.check() == z3.unsat and fact_solver.check() == z3.sat:
            manufactured.append(
                {
                    "rule_id": rule.rule_id,
                    "symbols": sorted(refs(rule.condition)),
                    "interpretation": rule.interpretation,
                    "quotes": [c.quote for c in rule.evidence],
                }
            )
    completion = {}
    for label, background in [
        ("with_observations", z3.And(theory, observed)),
        ("without_observations", theory),
    ]:
        completion[label] = {
            "yes": support(background, query, normative, args.timeout_ms),
            "no": support(background, z3.Not(query), normative, args.timeout_ms),
        }
    query_symbols = refs(g.goal.query)
    head_support = []
    for r in g.policy.rules:
        head = r.head.arg.symbol_id if r.head.op == "not" else r.head.symbol_id
        if head in query_symbols:
            head_support.append(
                {
                    "rule_id": r.rule_id,
                    "head_symbol": head,
                    "head_polarity": "negative" if r.head.op == "not" else "positive",
                    "relation": r.relation,
                    "quotes": [c.quote for c in r.evidence],
                    "interpretation": r.interpretation,
                }
            )
    kinds = sorted({s.kind for s in g.goal.symbols})
    record = {
        "id": item,
        "question": public.question,
        "goal_interpretation": g.goal.interpretation,
        "goal_kinds": kinds,
        "actual_answer": actual["answer"],
        "finding": actual["verification"]["finding"],
        "stop_reason": session.snapshot.controller.stop_reason,
        "blockers": actual["blockers"],
        "query_coverage": actual["query_coverage"],
        "query_head_rules": head_support,
        "rules": len(g.policy.rules),
        "observations": len(g.scenario.observations),
        "gaps": len(g.policy.gaps),
        "active_gaps": sum(d["blocking"] for d in actual["gap_dispositions"]),
        "semantic_diagnostics": [d for d in actual["issue_dispositions"] if d["blocking"]],
        "missing_fact_diagnostics": [
            d for d in actual["issue_dispositions"] if d["kind"] == "missing_fact"
        ],
        "legacy_issues": list(g.goal.issues) + list(g.scenario.issues),
        "ablations": {
            name: {"answer": r["answer"], "finding": r["verification"]["finding"]}
            for name, r in ablations.items()
        },
        "factual_completion": completion,
        "normative_dependent_factual_conditions": manufactured,
        "receipts": len(session.snapshot.receipts) if args.generation == "current" else 0,
        "targeted_reviews": len(session.snapshot.controller.requests)
        if args.generation == "current"
        else 0,
        "promotions": len(session.snapshot.history) - 1 if args.generation == "current" else 0,
    }
    records.append(record)
    print(
        item,
        actual["answer"],
        "ungated=" + record["ablations"]["without_all_blockers"]["answer"],
        "completion_yes=" + completion["without_observations"]["yes"]["status"],
        flush=True,
    )

assert files_before == {
    str(p.relative_to(args.run)): cli.sha(p) for p in args.run.rglob("*") if p.is_file()
}
abstain = [r for r in records if r["actual_answer"] == "abstain"]
summary = {
    "generation": args.generation,
    "items": len(records),
    "actual_answers": dict(Counter(r["actual_answer"] for r in records)),
    "ablations": {
        name: dict(Counter(r["ablations"][name]["answer"] for r in records)) for name in ablations
    },
    "completion_yes_any_facts": dict(
        Counter(r["factual_completion"]["without_observations"]["yes"]["status"] for r in records)
    ),
    "abstentions_yes_unreachable_any_facts": [
        r["id"]
        for r in abstain
        if r["factual_completion"]["without_observations"]["yes"]["status"] == "unsat"
    ],
    "abstentions_no_unreachable_any_facts": [
        r["id"]
        for r in abstain
        if r["factual_completion"]["without_observations"]["no"]["status"] == "unsat"
    ],
    "abstentions_neither_polarity_reachable_any_facts": [
        r["id"]
        for r in abstain
        if all(
            r["factual_completion"]["without_observations"][p]["status"] == "unsat"
            for p in ("yes", "no")
        )
    ],
    "abstentions_positive_reachable_with_observations": [
        r["id"]
        for r in abstain
        if r["factual_completion"]["with_observations"]["yes"]["status"] == "sat"
    ],
    "active_gap_cases": [r["id"] for r in records if r["active_gaps"]],
    "semantic_diagnostic_cases": [
        r["id"] for r in records if r["semantic_diagnostics"] or r["legacy_issues"]
    ],
    "missing_fact_diagnostic_cases": [r["id"] for r in records if r["missing_fact_diagnostics"]],
    "normative_dependent_factual_condition_cases": [
        r["id"] for r in records if r["normative_dependent_factual_conditions"]
    ],
    "admitted_replies": sum(r["receipts"] for r in records),
    "targeted_reviews": sum(r["targeted_reviews"] for r in records),
    "promotions": sum(r["promotions"] for r in records),
    "controls_passed": len(controls),
    "run_files_unchanged": True,
    "counterfactual_facts_admitted": False,
    "counterfactual_answers_used_as_predictions": False,
}
cli.write(args.out, {"summary": summary, "controls": controls, "records": records})
print(json.dumps(summary, indent=2))
