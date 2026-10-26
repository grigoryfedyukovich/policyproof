"""Compile factual route guards, shared requirements and certified alternatives.

All source interpretation is explicit in the IR. Exact quotations and typed
identities constrain a proposal; they cannot certify its English fidelity.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.dsl.ast import Expr, ExprOp
from app.dsl.canonicalize import canonicalize_expr
from app.dsl.typecheck import validate_claim
from app.translation.decision import (
    PublicInput,
    SourceRule,
    Theory,
    _units,
    build_module,
    fingerprint,
    refs,
    validate_goal,
)
from app.translation.route_models import RouteGoal, RouteTheory, TargetIdentity
from app.translation.source_outline import governing_headings

KIND_FOR_LEVEL = {"application": "permission", "permission": "permission",
                  "possible_route": "eligibility", "eligibility": "eligibility", "approval": "eligibility",
                  "award": "eligibility", "obligation": "obligation", "fact": "fact"}


def all_of(items) -> Expr:
    items = tuple(items)
    return Expr(op="and", args=items) if items else Expr.boolean(True)


def any_of(items) -> Expr:
    items = tuple(items)
    return Expr(op="or", args=items) if items else Expr.boolean(False)


def negate(expr: Expr) -> Expr:
    return expr.arg if expr.op == ExprOp.NOT else Expr(op="not", arg=expr)


def identity(value) -> TargetIdentity:
    return TargetIdentity.model_validate({k: getattr(value, k) for k in TargetIdentity.model_fields})


def signed(target, polarity) -> Expr:
    expr = Expr.ref(target.symbol_id)
    return expr if polarity == "positive" else negate(expr)


def validate_route_goal(public: PublicInput, goal: RouteGoal) -> None:
    validate_goal(public, goal)
    ids = [t.symbol_id for t in goal.contract.targets]
    if len(ids) != len(set(ids)) or set(ids) != refs(goal.query):
        raise ValueError("decision contract must bind exactly the question symbols")
    by_id = {s.symbol_id: s for s in goal.symbols}
    for target in goal.contract.targets:
        _validate_target(target, by_id)
        for c in target.evidence:
            c.check(public.question)


def _validate_target(target, symbols):
    s = symbols.get(target.symbol_id)
    if s is None or (s.actor, s.object) != (target.actor, target.object):
        raise ValueError("target actor/object must match its declared symbol")
    if s.kind != KIND_FOR_LEVEL[target.level]:
        raise ValueError("target decision level disagrees with proposition kind")


def _check_headings(public, citations, scopes, condition_ids):
    expected = {fingerprint(c) for c in governing_headings(public.policy_text, tuple(citations))}
    actual = [fingerprint(s.heading) for s in scopes]
    if len(actual) != len(set(actual)) or set(actual) != expected:
        raise ValueError("every governing heading needs exactly one scope disposition")
    for scope in scopes:
        scope.heading.check(public.policy_text)
        if scope.treatment == "governing":
            if not scope.condition_ids or not set(scope.condition_ids) <= condition_ids:
                raise ValueError("governing heading must bind declared factual conditions")
        elif scope.condition_ids:
            raise ValueError("descriptive heading cannot bind governing conditions")


@dataclass(frozen=True)
class CompiledRoutes:
    theory: Theory
    guards: dict[str, Expr]
    # Each entry is an independently source-supported sufficient condition for
    # its signed head. Negative entries may come from a necessary constraint.
    supports: tuple[dict, ...]
    targets: dict[str, TargetIdentity]


def route_semantic_hash(public, goal, proposal):
    """Ignore rewritten explanations/IDs/offsets, preserve formulas and meanings."""
    proposal = normalize_route_theory(goal, proposal)
    compiled = compile_routes(public, goal, proposal)
    rules = [{"relation": r.relation,
              "condition": canonicalize_expr(r.condition).model_dump(mode="json"),
              "head": canonicalize_expr(r.head).model_dump(mode="json"),
              "quotes": sorted(c.quote for c in r.evidence)} for r in compiled.theory.rules]
    return fingerprint({"targets": {k: t.model_dump(mode="json") for k, t in compiled.targets.items()},
                        "symbols": sorted((s.model_dump(mode="json") for s in proposal.symbols), key=fingerprint),
                        "rules": sorted(rules, key=fingerprint),
                        "gaps": [{"quote": g.evidence.quote, "affects_query": g.affects_query,
                                  "scope": canonicalize_expr(g.applies_when).model_dump(mode="json") if g.applies_when else None,
                                  "scope_quotes": sorted(c.quote for c in g.scope_evidence)} for g in proposal.gaps],
                        "diagnostics": [(d.owner, d.kind, sorted(d.symbols), sorted(c.quote for c in d.evidence))
                                        for d in proposal.diagnostics]})


def normalize_route_theory(goal: RouteGoal, proposal: RouteTheory) -> RouteTheory:
    """Import identical bound declarations once; reject any changed meaning.

    Both self-contained and additional-declarations-only policy proposals are
    valid. Equality includes every typed field after schema defaults. Repeated
    declarations inside the policy itself are still an error.
    """
    for values, label in ((proposal.symbols, "symbol"), (proposal.targets, "target")):
        ids = [v.symbol_id for v in values]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate policy " + label + " declaration")
    bound_symbols = {s.symbol_id: s for s in goal.symbols}
    bound_targets = {t.symbol_id: identity(t) for t in goal.contract.targets}
    symbols, targets = [], []
    for symbol in proposal.symbols:
        if symbol.symbol_id in bound_symbols:
            if symbol != bound_symbols[symbol.symbol_id]:
                raise ValueError("route theory conflicts with a question symbol")
        else:
            symbols.append(symbol)
    for target in proposal.targets:
        if target.symbol_id in bound_targets:
            if target != bound_targets[target.symbol_id]:
                raise ValueError("route theory conflicts with a bound decision target")
        else:
            targets.append(target)
    return proposal.model_copy(update={"symbols": tuple(symbols), "targets": tuple(targets)})


def compile_routes(public: PublicInput, goal: RouteGoal, proposal: RouteTheory) -> CompiledRoutes:
    validate_route_goal(public, goal)
    proposal = normalize_route_theory(goal, proposal)
    symbols = (*goal.symbols, *proposal.symbols)
    by_id = {s.symbol_id: s for s in symbols}
    if len(by_id) != len(symbols):
        raise ValueError("route theory cannot redeclare a question symbol")
    targets = {t.symbol_id: identity(t) for t in goal.contract.targets}
    for target in proposal.targets:
        if target.symbol_id in targets:
            raise ValueError("route theory cannot redeclare a bound decision target")
        _validate_target(target, by_id)
        targets[target.symbol_id] = target
    heads = {r.target.symbol_id for r in (*proposal.routes, *proposal.requirements, *proposal.exhaustive)}
    if not heads <= targets.keys():
        raise ValueError("every route head needs a typed decision target")
    protected = set(targets) | refs(goal.query)
    guards_seen = {}

    def check_target(item):
        if identity(item.target) != targets[item.target.symbol_id]:
            raise ValueError("route changes the bound actor/action/object/decision level")
        if by_id[item.target.symbol_id].sort != "Bool":
            raise ValueError("decision route heads must be Boolean")

    def guard(g):
        if g.condition_id in guards_seen:
            if guards_seen[g.condition_id] != g:
                raise ValueError("a reused condition id must preserve its complete factual meaning and evidence")
            return
        guards_seen[g.condition_id] = g
        used = refs(g.assertion)
        if used & protected or any(s not in by_id or by_id[s].kind != "fact" for s in used):
            raise ValueError("route conditions must be factual inputs, never decision conclusions")
        for c in g.evidence:
            c.check(public.policy_text)

    def distinct(items, field):
        ids = [getattr(x, field) for x in items]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate " + field)

    distinct(proposal.routes, "route_id")
    distinct(proposal.requirements, "requirement_id")
    distinct(proposal.exhaustive, "coverage_id")
    requirements = {}
    rules = []
    supports = []

    def emit(rule_id, condition, head, relation, citations, interpretation):
        rules.append(SourceRule(rule_id=rule_id, relation=relation, condition=condition, head=head,
                                evidence=tuple(dict.fromkeys(citations)), interpretation=interpretation))
        if relation == "sufficient":
            supports.append({"head": head, "condition": condition, "rule_ids": (rule_id,),
                             "evidence": tuple(dict.fromkeys(citations))})
        else:
            supports.append({"head": negate(head), "condition": negate(condition),
                             "rule_ids": (rule_id,), "evidence": tuple(dict.fromkeys(citations))})

    for item in proposal.requirements:
        check_target(item)
        for g in (item.condition, *item.applies_when):
            guard(g)
        evidence = tuple(c for g in (item.condition, *item.applies_when) for c in g.evidence)
        _check_headings(public, evidence, item.heading_scope,
                        {g.condition_id for g in (item.condition, *item.applies_when)})
        condition = (Expr(op="implies", antecedent=all_of(g.assertion for g in item.applies_when),
                          consequent=item.condition.assertion) if item.applies_when else item.condition.assertion)
        key = (item.target.symbol_id, item.polarity)
        requirements.setdefault(key, []).append((condition, evidence))
        emit("requirement_" + item.requirement_id, condition, signed(item.target, item.polarity),
             "necessary", evidence, item.interpretation)

    base_guards = {}
    by_route = {r.route_id: r for r in proposal.routes}
    route_evidence = {}
    for item in proposal.routes:
        check_target(item)
        local = (*item.prerequisites, *item.scope, *item.exceptions)
        for g in local:
            guard(g)
        for c in item.evidence:
            c.check(public.policy_text)
        evidence = (*item.evidence, *(c for g in local for c in g.evidence))
        relevant = requirements.get((item.target.symbol_id, item.polarity), [])
        ids = {g.condition_id for g in local} | {
            g.condition_id for r in proposal.requirements
            if (r.target.symbol_id, r.polarity) == (item.target.symbol_id, item.polarity)
            for g in (r.condition, *r.applies_when)}
        _check_headings(public, evidence, item.heading_scope, ids)
        base_guards[item.route_id] = all_of([
            *(g.assertion for g in (*item.prerequisites, *item.scope)),
            *(negate(g.assertion) for g in item.exceptions), *(c for c, _ in relevant)])
        route_evidence[item.route_id] = (*evidence, *(c for _, cs in relevant for c in cs))

    closed = {}
    for item in proposal.exhaustive:
        check_target(item)
        if len(set(item.route_ids)) != len(item.route_ids) or not set(item.route_ids) <= by_route.keys():
            raise ValueError("exhaustive coverage must name distinct existing routes")
        selected = [by_route[r] for r in item.route_ids]
        if any(r.force != "sufficient" or r.target != item.target or r.polarity != item.polarity
               for r in selected):
            raise ValueError("exhaustive alternatives must be sufficient routes for the same signed target")
        for c in item.evidence:
            c.check(public.policy_text)
        ids = {g.condition_id for r in selected for g in (*r.prerequisites, *r.scope, *r.exceptions)}
        ids |= {g.condition_id for r in proposal.requirements
                if r.target == item.target and r.polarity == item.polarity
                for g in (r.condition, *r.applies_when)}
        _check_headings(public, item.evidence, item.heading_scope, ids)
        condition = any_of(base_guards[r] for r in item.route_ids)
        evidence = (*item.evidence, *(c for rid in item.route_ids for c in route_evidence[rid]))
        closed.setdefault((item.target.symbol_id, item.polarity), []).append((condition, evidence))
        emit("exhaustive_" + item.coverage_id, condition, signed(item.target, item.polarity),
             "necessary", evidence, item.interpretation)

    compiled_guards = {}
    for item in proposal.routes:
        key = (item.target.symbol_id, item.polarity)
        # Even an extra sufficient route cannot manufacture a factual branch
        # through a separately asserted exhaustive/necessary constraint.
        closures = closed.get(key, [])
        condition = all_of([base_guards[item.route_id], *(c for c, _ in closures)])
        compiled_guards[item.route_id] = condition
        if item.force == "sufficient":
            evidence = (*route_evidence[item.route_id], *(c for _, cs in closures for c in cs))
            emit("route_" + item.route_id, condition, signed(item.target, item.polarity),
                 "sufficient", evidence, item.interpretation)
    theory = Theory(symbols=proposal.symbols, rules=tuple(rules), gaps=proposal.gaps,
                    diagnostics=proposal.diagnostics)
    module = build_module(public, goal, theory)
    for condition in compiled_guards.values():
        _units(condition, by_id)
        validate_claim(module, Expr.boolean(True), condition)
    return CompiledRoutes(theory, compiled_guards, tuple(supports), targets)
