"""Project proved residual predicates to original source units without labels.

Source-unit identity does not encode predicate polarity or logical meaning.
Keep the signed logical conditions beside this textual projection.
"""
from __future__ import annotations

from app.compiler.z3_compiler import compile_expr
from app.dsl.ast import Expr, ExprOp
from app.translation.conditional_answers import RouteLogic
from app.translation.decision import Citation, fingerprint
from app.translation.route_compiler import any_of, compile_routes


def units_from_contents(contents):
    if not isinstance(contents, list) or not contents or any(not isinstance(x, str) for x in contents):
        raise ValueError("source contents must be a nonempty list of original text units")
    units = []
    offset = 0
    for text in contents:
        if text:
            units.append(Citation(start=offset, end=offset + len(text), quote=text))
        offset += len(text) + 1
    return tuple(units)


def validate_units(text, units):
    cursor = 0
    for unit in units:
        unit.check(text)
        if unit.start < cursor or text[cursor:unit.start].strip():
            raise ValueError("source units must cover the unchanged source in order without overlap")
        cursor = unit.end
    if not units or text[cursor:].strip():
        raise ValueError("source unit inventory is incomplete")


def project_source_answers(public, goal, proposal, situation, result, units, *, timeout_ms=2000):
    """Consume a verified route result; never inspect evaluation annotations."""
    units = tuple(Citation.model_validate(u) for u in units)
    validate_units(public.policy_text, units)
    if result.get("answer") in {"yes", "no", "conditional"} and any(
            result.get(key) != fingerprint(value) for key, value in (
                ("input_sha256", public), ("goal_sha256", goal),
                ("route_theory_sha256", proposal), ("situation_sha256", situation))):
        raise ValueError("decision result is not bound to these source/translation inputs")
    if result.get("answer") in {"yes", "no"}:
        return {"answers": [[result["answer"], []]], "complete": True,
                "groups": [], "unmapped": [], "contract": "residual-source-units-v1"}
    if result.get("answer") != "conditional":
        return {"answers": [], "complete": True, "groups": [], "unmapped": [],
                "contract": "residual-source-units-v1"}
    routes = compile_routes(public, goal, proposal)
    logic = RouteLogic(public, goal, routes, situation, timeout_ms)
    guards = [g for r in proposal.routes for g in (*r.prerequisites, *r.scope, *r.exceptions)]
    guards += [g for r in proposal.requirements for g in (r.condition, *r.applies_when)]
    groups, unmapped = {}, []

    def projected(node, provenance):
        if node.op == ExprOp.BOOL:
            return []
        term = compile_expr(node, logic.context)
        matches = []
        for guard in guards:
            if not all(any(p.start <= c.start and c.end <= p.end for p in provenance) for c in guard.evidence):
                continue
            residual = logic.residual(guard.assertion)
            if residual.op == ExprOp.BOOL:
                continue
            other = compile_expr(residual, logic.context)
            # Match the same predicate or its complement. Store the signed
            # formula separately: textual source labels alone lose polarity.
            same = logic.check(logic.base, logic.observed, term != other) == "unsat"
            opposite = not same and logic.check(logic.base, logic.observed, term == other) == "unsat"
            if same or opposite:
                selected = tuple(u for u in units if any(u.start < c.end and c.start < u.end for c in guard.evidence))
                matches.append((selected, guard, "same" if same else "opposite"))
        if matches:
            chosen, guard, polarity = min(matches, key=lambda x: (
                len(x[0]), sum(len(c.quote) for c in x[1].evidence), tuple(u.start for u in x[0])))
            return [{"predicate": node.model_dump(mode="json"), "condition_id": guard.condition_id,
                     "polarity": polarity, "units": [u.model_dump(mode="json") for u in chosen]}]
        if node.op in (ExprOp.AND, ExprOp.OR):
            children = node.args
        elif node.op == ExprOp.NOT:
            children = (node.arg,)
        else:
            raise ValueError("no source guard maps the residual predicate")
        return [item for child in children for item in projected(child, provenance)]

    for branch in result["conditional_branches"]:
        if branch.get("verification", {}).get("finding") != "VALID":
            raise ValueError("conditional projection requires a kernel-verified branch")
        condition = Expr.model_validate(branch["condition"])
        try:
            mappings = projected(condition, tuple(Citation.model_validate(c) for c in branch["source_evidence"]))
        except ValueError as error:
            unmapped.append({"answer": branch["answer"], "condition": branch["condition"], "reason": str(error)})
            continue
        group = groups.setdefault(branch["answer"], {"conditions": [], "units": {}, "mappings": []})
        group["conditions"].append(condition)
        group["mappings"].extend(mappings)
        for mapping in mappings:
            for unit in mapping["units"]:
                group["units"][unit["start"]] = unit
    answers, details = [], []
    for answer, group in sorted(groups.items()):
        condition = any_of(group["conditions"])
        # Multiple proved routes for the SAME answer form a disjunction, not a
        # conjunction or extra duplicate answer branches in text evaluation.
        selected = [group["units"][k] for k in sorted(group["units"])]
        answers.append([answer, [u["quote"] for u in selected]])
        details.append({"answer": answer, "logical_condition": condition.model_dump(mode="json"),
                        "source_units": selected, "mappings": group["mappings"]})
    return {"answers": answers, "complete": not unmapped, "groups": details, "unmapped": unmapped,
            "contract": "residual-source-units-v1"}
