"""Check declared source coverage and lower acyclic factual definitions.

Coverage certifies consistency with the proposed inventory, not English fidelity.
Definitions expand into primitive expressions; they never become observations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.dsl.ast import Expr, ExprOp
from app.dsl.typecheck import validate_claim
from app.translation.construct_models import ConstructTheory
from app.translation.decision import Citation, _units, build_module, fingerprint, refs
from app.translation.route_compiler import _check_headings, compile_routes, normalize_route_theory
from app.translation.route_models import RouteTheory
from app.translation.source_outline import governing_headings


def source_units(text):
    """Stable nonblank original lines; citations retain every source character."""
    units = []
    for match in re.finditer(r"[^\n]+", text):
        if not match[0].strip():
            continue
        citation = Citation(start=match.start(), end=match.end(), quote=match[0])
        units.append(
            {
                "unit_id": f"u{len(units) + 1:04d}",
                "citation": citation.model_dump(mode="json"),
                "headings": [
                    c.model_dump(mode="json") for c in governing_headings(text, (citation,))
                ],
            }
        )
    if not units:
        raise ValueError("source inventory requires nonblank policy text")
    return units


def _distinct(values, key, label):
    result = {getattr(v, key): v for v in values}
    if len(result) != len(values):
        raise ValueError("duplicate " + label)
    return result


def _constructs(proposal):
    result = {}

    def add(kind, owner, evidence, condition=None):
        key = (kind, owner, condition)
        if key in result:
            raise ValueError("duplicate source construct identity")
        result[key] = tuple(evidence)

    for route in proposal.routes:
        kind = (
            "discretionary"
            if route.force == "discretionary"
            else "negative"
            if route.polarity == "negative"
            else "sufficient"
        )
        add(kind, "route:" + route.route_id, route.evidence)
        for field, kind in (
            ("prerequisites", "prerequisite"),
            ("scope", "scope"),
            ("exceptions", "exception"),
        ):
            for guard in getattr(route, field):
                add(kind, "route:" + route.route_id, guard.evidence, guard.condition_id)
    for requirement in proposal.requirements:
        add(
            "necessary", "requirement:" + requirement.requirement_id, requirement.condition.evidence
        )
        for guard in requirement.applies_when:
            add(
                "scope",
                "requirement:" + requirement.requirement_id,
                guard.evidence,
                guard.condition_id,
            )
    for coverage in proposal.exhaustive:
        add("exhaustive", "coverage:" + coverage.coverage_id, coverage.evidence)
    for definition in proposal.definitions:
        add("definition", "definition:" + definition.definition_id, definition.evidence)
    for fact in proposal.facts:
        add("fact", "fact:" + fact.symbol_id, fact.evidence)
    for gap in proposal.gaps:
        add("gap", "gap:" + gap.gap_id, (gap.evidence, *gap.scope_evidence))
    for diagnostic in proposal.diagnostics:
        if diagnostic.kind == "unsupported_semantics":
            add("diagnostic", "diagnostic:" + diagnostic.issue_id, diagnostic.evidence)
    return result


def validate_inventory(public, proposal):
    units = {
        u["unit_id"]: Citation.model_validate(u["citation"])
        for u in source_units(public.policy_text)
    }
    actual = {}
    for disposition in proposal.units:
        for uid in disposition.unit_ids:
            if uid in actual:
                raise ValueError("duplicate source unit disposition")
            actual[uid] = disposition
    if set(actual) != set(units):
        raise ValueError("source inventory must dispose every original unit exactly once")
    constructs = _constructs(proposal)
    required = set()
    for key, citations in constructs.items():
        if not citations:
            raise ValueError("source constructs need source evidence")
        for citation in citations:
            citation.check(public.policy_text)
            for uid, unit in units.items():
                if citation.start < unit.end and citation.end > unit.start:
                    required.add((uid, key))
    seen, raw_seen = set(), set()
    for uid, item in actual.items():
        if item.disposition == "irrelevant":
            if item.bindings:
                raise ValueError("irrelevant source units cannot bind constructs")
            continue
        if not item.bindings:
            raise ValueError("structured or unsupported units need source bindings")
        for binding in item.bindings:
            raw_key = (binding.kind, binding.owner_id, binding.condition_id)
            if (uid, raw_key) in raw_seen:
                raise ValueError("duplicate source unit binding")
            raw_seen.add((uid, raw_key))
            # Only guard bindings address a condition. Whole-construct owners
            # already identify their complete relation; extra condition hints
            # do not change that executable meaning or its source evidence.
            condition = (
                binding.condition_id
                if binding.kind in {"prerequisite", "scope", "exception"}
                else None
            )
            key = (binding.kind, binding.owner_id, condition)
            pair = (uid, key)
            if pair not in required:
                raise ValueError("source binding has wrong relation, owner, guard or evidence unit")
            if item.disposition == "unsupported" and binding.kind not in {"gap", "diagnostic"}:
                raise ValueError(
                    "unsupported units must bind an explicit gap or semantic diagnostic"
                )
            seen.add(pair)
    if seen != required:
        raise ValueError("source constructs must bind every unit touched by their evidence")
    return {
        "units": len(units),
        "dispositions": {
            name: sum(x.disposition == name for x in actual.values())
            for name in ("structured", "irrelevant", "unsupported")
        },
        "constructs": len(constructs),
        "qualification": "declared construct coverage; not a proof of English-source fidelity",
    }


@dataclass(frozen=True)
class LoweredConstructs:
    theory: RouteTheory
    primitive_facts: tuple[dict, ...]
    coverage: dict
    definitions: dict[str, Expr]


def lower_constructs(public, goal, proposal: ConstructTheory, *, output_symbols=()):
    proposal = normalize_route_theory(goal, proposal)
    coverage = validate_inventory(public, proposal)
    symbols = {s.symbol_id: s for s in (*goal.symbols, *proposal.symbols)}
    cards = _distinct(proposal.facts, "symbol_id", "fact card")
    facts = {sid for sid, s in symbols.items() if s.kind == "fact"}
    heads = {
        r.target.symbol_id for r in (*proposal.routes, *proposal.requirements, *proposal.exhaustive)
    }
    if not set(output_symbols) <= refs(goal.query):
        raise ValueError("only explicit question outputs may be excluded from primitive cards")
    if set(cards) != facts - heads - set(output_symbols):
        raise ValueError(
            "fact cards must bind exactly the factual inputs, excluding source decision heads"
        )
    definitions = _distinct(proposal.definitions, "symbol_id", "derived fact definition")
    _distinct(proposal.definitions, "definition_id", "definition id")
    _distinct(proposal.gaps, "gap_id", "gap id")
    if len(definitions) > 128:
        raise ValueError("at most 128 acyclic factual definitions are supported")
    if set(definitions) != {sid for sid, c in cards.items() if c.role == "derived"}:
        raise ValueError("every derived fact needs exactly one definition")
    protected = (
        {s.symbol_id for s in goal.symbols} | {t.symbol_id for t in proposal.targets} | heads
    )
    if set(definitions) & protected:
        raise ValueError("factual definitions cannot redefine query or decision heads")
    for definition in definitions.values():
        if (
            symbols[definition.symbol_id].sort != "Bool"
            or not refs(definition.expression) <= facts - protected
        ):
            raise ValueError(
                "definitions require Boolean heads and factual inputs, never decisions"
            )
        _check_headings(public, definition.evidence, definition.heading_scope, set())
        if any(s.treatment == "governing" for s in definition.heading_scope):
            raise ValueError(
                "scoped definitions require an explicit unsupported gap; only global equivalence is supported"
            )
    expanded, provenance, sizes, visiting = {}, {}, {}, set()

    def expand(expr):
        if expr.op == ExprOp.REF and expr.symbol_id in definitions:
            sid = expr.symbol_id
            if sid in visiting:
                raise ValueError("cycle in factual definitions")
            if sid not in expanded:
                visiting.add(sid)
                value, evidence, size = expand(definitions[sid].expression)
                visiting.remove(sid)
                expanded[sid], sizes[sid] = value, size
                provenance[sid] = tuple(dict.fromkeys((*definitions[sid].evidence, *evidence)))
            return expanded[sid], provenance[sid], sizes[sid]
        changes, evidence, size = {}, [], 1
        for field in ("arg", "left", "right", "antecedent", "consequent"):
            child = getattr(expr, field)
            if child is not None:
                value, cites, n = expand(child)
                changes[field] = value
                evidence.extend(cites)
                size += n
        args = []
        for child in expr.args:
            value, cites, n = expand(child)
            args.append(value)
            evidence.extend(cites)
            size += n
        if args:
            changes["args"] = tuple(args)
        if size > 4096:
            raise ValueError("expanded factual expression exceeds 4096 nodes")
        return expr.model_copy(update=changes), tuple(dict.fromkeys(evidence)), size

    for sid in definitions:
        expand(Expr.ref(sid))

    def guard(value):
        expression, evidence, _ = expand(value.assertion)
        return value.model_copy(
            update={
                "assertion": expression,
                "evidence": tuple(dict.fromkeys((*value.evidence, *evidence))),
            }
        )

    routes = tuple(
        r.model_copy(
            update={
                field: tuple(guard(g) for g in getattr(r, field))
                for field in ("prerequisites", "scope", "exceptions")
            }
        )
        for r in proposal.routes
    )
    requirements = tuple(
        r.model_copy(
            update={
                "condition": guard(r.condition),
                "applies_when": tuple(guard(g) for g in r.applies_when),
            }
        )
        for r in proposal.requirements
    )
    gaps = []
    for gap in proposal.gaps:
        raw = gap.model_dump(mode="json", exclude={"gap_id"})
        if gap.applies_when is not None:
            expression, evidence, _ = expand(gap.applies_when)
            raw.update(
                applies_when=expression.model_dump(mode="json"),
                scope_evidence=[
                    c.model_dump(mode="json")
                    for c in dict.fromkeys((*gap.scope_evidence, *evidence))
                ],
            )
        gaps.append(raw)
    raw = proposal.model_dump(mode="json", exclude={"units", "facts", "definitions", "gaps"})
    raw.update(
        symbols=[
            s.model_dump(mode="json") for s in proposal.symbols if s.symbol_id not in definitions
        ],
        routes=[r.model_dump(mode="json") for r in routes],
        requirements=[r.model_dump(mode="json") for r in requirements],
        gaps=gaps,
    )
    # Policy diagnostics also refer to the primitive vocabulary after lowering.
    diagnostics = []
    for item in proposal.diagnostics:
        used = set()
        for sid in item.symbols:
            used.update(refs(expanded[sid]) if sid in expanded else (sid,))
        diagnostics.append(
            item.model_copy(update={"symbols": tuple(sorted(used))}).model_dump(mode="json")
        )
    raw["diagnostics"] = diagnostics
    theory = RouteTheory.model_validate(raw)
    compiled = compile_routes(public, goal, theory)
    module = build_module(public, goal, compiled.theory)
    for expression in expanded.values():
        _units(expression, symbols)
        validate_claim(module, Expr.boolean(True), expression)
    primitive = tuple(
        {
            **symbols[sid].model_dump(mode="json"),
            "observation_question": cards[sid].observation_question,
        }
        for sid in cards
        if cards[sid].role == "primitive" and sid not in heads
    )
    return LoweredConstructs(theory, primitive, coverage, expanded)


def semantic_hash(public, goal, proposal):
    from app.translation.route_compiler import route_semantic_hash

    lowered = lower_constructs(public, goal, proposal)
    return fingerprint(
        {
            "executable": route_semantic_hash(public, goal, lowered.theory),
            "definitions": {
                k: v.model_dump(mode="json") for k, v in sorted(lowered.definitions.items())
            },
            "primitive_facts": list(lowered.primitive_facts),
        }
    )
