#!/usr/bin/env python3
"""Step 3I: frozen scenario-to-core-antecedent Boolean sufficiency audit.

Uses replay-bound Step 3G/H witnesses, and checks whether the frozen scenario
*alone* entails their Boolean activation conditions. Pure bounded enumeration is
used to ensure this audit does not depend on a solver backend or secretly use
policy rules to manufacture scenario evidence. Unknown operations, inconsistent
premises, unbound traces and excessive vocabularies fail closed.

No score, gate, source-fidelity status or frozen file is modified. This is NOT a
source-level release certificate; source completeness and applicability still
require separate review.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path
from typing import Any

from app.dsl.ast import Expr
from bench.b0plus_step3e_audit import _sha256, verify_snapshot
from bench.b0plus_step3g_core_review import _safe_dest, canonical_sha, run as run_core_review

MAX_VARIABLES = 14
BOOLEAN_OPS = {"bool", "ref", "not", "and", "or", "implies"}


class UnsupportedBooleanExpression(ValueError):
    pass


def canonical_expr(value: Any) -> dict[str, Any]:
    """Validate the exact AST; reject numeric, quantified and nonboolean ops."""
    expr = Expr.model_validate(value)
    result = expr.model_dump(mode="json", exclude_none=True)
    # Model defaults, if present, are harmless, but no implicit coercions.
    refs(result)
    return result


def refs(node: dict[str, Any]) -> set[str]:
    op = node.get("op")
    if op not in BOOLEAN_OPS:
        raise UnsupportedBooleanExpression(f"unsupported operation: {op}")
    if op == "ref":
        symbol = node.get("symbol_id")
        if not isinstance(symbol, str) or not symbol:
            raise UnsupportedBooleanExpression("malformed reference")
        return {symbol}
    if op == "bool":
        if not isinstance(node.get("bool_value"), bool):
            raise UnsupportedBooleanExpression("malformed Boolean constant")
        return set()
    if op == "not":
        return refs(node["arg"])
    if op in {"and", "or"}:
        union: set[str] = set()
        for child in node.get("args", []):
            union.update(refs(child))
        return union
    return refs(node["antecedent"]) | refs(node["consequent"])


def evaluate(node: dict[str, Any], assignment: dict[str, bool]) -> bool:
    op = node["op"]
    if op == "bool":
        return node["bool_value"]
    if op == "ref":
        return assignment[node["symbol_id"]]
    if op == "not":
        return not evaluate(node["arg"], assignment)
    if op == "and":
        return all(evaluate(x, assignment) for x in node.get("args", []))
    if op == "or":
        return any(evaluate(x, assignment) for x in node.get("args", []))
    if op == "implies":
        return not evaluate(node["antecedent"], assignment) or evaluate(node["consequent"], assignment)
    raise UnsupportedBooleanExpression(f"unsupported operation: {op}")


def antecedent_for_rule(witness: dict[str, Any]) -> dict[str, Any]:
    """Construct the exact rule-enabling Boolean expression, not the conclusion.

    Exceptions are disjunctive defeaters. A rule is enabled only if no
    exception condition holds. Keep both the assertion antecedent and guard.
    """
    antecedent = canonical_expr(witness["assertion_antecedent"])
    guard = canonical_expr(witness["guard"])
    exceptions = [canonical_expr(e) for e in witness.get("exceptions", [])]
    children = [antecedent, guard]
    if exceptions:
        children.append({"op": "not", "arg": {"op": "or", "args": exceptions}})
    return {"op": "and", "args": children}


def entails_boolean(premise: Any, consequent: Any, *, max_variables: int = MAX_VARIABLES) -> dict[str, Any]:
    """Sound exhaustive countermodel search for this small propositional subset.

    A false premise never counts as successful entailment. This avoids
    misleading evidence on inconsistent translated scenarios.
    """
    try:
        p = canonical_expr(premise)
        c = canonical_expr(consequent)
        names = sorted(refs(p) | refs(c))
    except (UnsupportedBooleanExpression, ValueError, KeyError, TypeError) as exc:
        return {"status": "unsupported_logic", "reason": str(exc), "variables": []}
    if len(names) > max_variables:
        return {"status": "vocabulary_limit", "variable_count": len(names),
                "limit": max_variables, "variables": names}
    found_premise = False
    for values in itertools.product((False, True), repeat=len(names)):
        assignment = dict(zip(names, values))
        if not evaluate(p, assignment):
            continue
        found_premise = True
        if not evaluate(c, assignment):
            return {"status": "not_entailed", "variables": names,
                    "countermodel": assignment, "variable_count": len(names)}
    if not found_premise:
        return {"status": "inconsistent_premise", "variables": names,
                "variable_count": len(names)}
    return {"status": "entailed", "variables": names,
            "variable_count": len(names)}


def analyze_dossier(root: Path, dossier: dict[str, Any]) -> dict[str, Any]:
    item, mode = dossier["item"], dossier["mode"]
    frozen = root / "frozen" / item
    scenario_path = frozen / "scenario.json"
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
    proof_rules: list[dict[str, Any]] = []
    for rule in dossier["core_witnesses"]:
        try:
            enabling = antecedent_for_rule(rule)
            result = entails_boolean(scenario["premise"], enabling)
        except (UnsupportedBooleanExpression, ValueError, KeyError, TypeError) as exc:
            enabling = None
            result = {"status": "unsupported_logic", "reason": str(exc), "variables": []}
        try:
            premise_symbols = sorted(refs(canonical_expr(scenario["premise"])))
            enabling_symbols = sorted(refs(enabling)) if enabling is not None else []
        except (UnsupportedBooleanExpression, ValueError, KeyError, TypeError):
            premise_symbols, enabling_symbols = [], []
        proof_rules.append({"rule_id": rule["rule_id"],
                            "source_quote": rule["source_quote"],
                            "modal_relationship": rule["relationship"],
                            "enabling_expr": enabling,
                            "scenario_symbols": premise_symbols,
                            "enabling_symbols": enabling_symbols,
                            "scenario_independent_rule": bool(enabling is not None and not enabling_symbols),
                            "premise_check": result})
    trace_bound = dossier.get("trace_consistent") is True
    every_rule_entailed = bool(proof_rules) and all(
        r["premise_check"]["status"] == "entailed" for r in proof_rules)
    # These are diagnostic names. They are NOT a certification of source
    # scope, modal closure proof, actor identity, or fragment irrelevance.
    status = ("trace_unbound" if not trace_bound else
              "scenario_supports_recorded_core" if every_rule_entailed else
              "scenario_does_not_establish_all_core_conditions")
    evidence = {"item": item, "mode": mode,
                "source_evidence_sha256": dossier["evidence_sha256"],
                "scenario_sha256": _sha256(scenario_path),
                "trace_bound": trace_bound, "status": status,
                "rules": proof_rules,
                "unresolved_fragments": len(dossier["overlapping_fragments"]),
                "source_applicability_certified": False,
                "release_certified": False}
    evidence["evidence_sha256"] = canonical_sha(evidence)
    return evidence


def write_report(output: Path, records: list[dict[str, Any]]) -> None:
    if not records:
        raise ValueError("no dossiers to audit")
    (output / "premise_support.json").write_text(
        json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    fields = ["item", "mode", "trace_bound", "status", "core_ids", "premise_statuses",
              "unresolved_fragments", "source_applicability_certified", "release_certified", "evidence_sha256"]
    with (output / "premise_frontier.csv").open("w", newline="", encoding="utf-8") as fp:
        w = csv.DictWriter(fp, fieldnames=fields)
        w.writeheader()
        for d in records:
            w.writerow({"item": d["item"], "mode": d["mode"],
                        "trace_bound": d["trace_bound"], "status": d["status"],
                        "core_ids": ",".join(x["rule_id"] for x in d["rules"]),
                        "premise_statuses": ",".join(x["premise_check"]["status"] for x in d["rules"]),
                        "unresolved_fragments": d["unresolved_fragments"],
                        "source_applicability_certified": False,
                        "release_certified": False,
                        "evidence_sha256": d["evidence_sha256"]})
    md = ["# Step 3I — Frozen scenario and proof-condition sufficiency", "",
          "**Research diagnostics only. No source-fidelity certification or answer releases.**", "",
          "The check enumerates Boolean valuations of the frozen scenario premise and",
          "the recorded proof rule's antecedent, guard and exception constraints.",
          "An entailed condition establishes Boolean sufficiency **within the encoded vocabulary**.",
          "It does not establish omitted eligibility, actor identity, source completeness,",
          "or non-defeating unsupported fragments.", "",
          "| Item | Mode | Core | Condition check | Unresolved fragments | Release |",
          "|---|---|---|---|---:|---|"]
    for d in records:
        parts = ", ".join(f'{r["rule_id"]}: {r["premise_check"]["status"]}' for r in d["rules"])
        md.append(f'| {d["item"]} | {d["mode"]} | {",".join(r["rule_id"] for r in d["rules"])} | '
                  f'{parts or "none"} | {d["unresolved_fragments"]} | false |')
    md.extend(["", "A countermodel indicates which independent encoded facts can make",
               "the scenario true while disabling a rule. For inconsistent premises or",
               "unsupported expressions, no entailment is claimed.", ""])
    (output / "premise_support.md").write_text("\n".join(md), encoding="utf-8")


def run(root: Path, output: Path, items: list[str], modes: list[str]) -> list[dict[str, Any]]:
    verify_snapshot(root)
    # Rebuild and revalidate the Step 3H-bound dossiers in a *new* analysis
    # destination, so stale report files cannot be trusted as evidence.
    run_core_review(root, output, items, modes)
    dossiers = json.loads((output / "core_dossiers.json").read_text(encoding="utf-8"))
    records = [analyze_dossier(root, d) for d in dossiers]
    write_report(output, records)
    return records


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--item", action="append", default=[])
    p.add_argument("--mode", choices=("classical", "normal-case", "both"), default="both")
    a = p.parse_args()
    root = a.root.resolve()
    output = _safe_dest(root, a.output or root / "analysis" / "step3i")
    modes = ["classical", "normal-case"] if a.mode == "both" else [a.mode]
    result = run(root, output, a.item, modes)
    print(f'Step 3I: {len(result)} reports; '
          f'{sum(r["status"] == "scenario_supports_recorded_core" for r in result)} '
          f'scenario-supported; no releases; output {output}')


if __name__ == "__main__":
    main()
