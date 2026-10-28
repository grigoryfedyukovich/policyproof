"""Generate source bindings from typed meanings, retaining the existing checked kernel path."""

from __future__ import annotations

from collections import defaultdict

from app.dsl.ast import Expr
from app.translation.clause_plan_models import ClausePlan
from app.translation.construct_compiler import source_units
from app.translation.construct_models import FactCard, FactDefinition, NamedGap
from app.translation.decision import Citation, fingerprint, refs
from app.translation.obligation_compiler import (
    OPERATIVE,
    assemble,
    governing_clauses,
    validate_catalog,
)
from app.translation.obligation_models import (
    AssemblyPolicy,
    ClauseUse,
    ConstructReference,
    SourceAssembly,
)
from app.translation.route_compiler import identity
from app.translation.route_models import (
    DecisionRoute,
    ExhaustiveRoutes,
    Guard,
    HeadingScope,
    Requirement,
)
from app.translation.source_outline import governing_headings


def compile_plan(
    public,
    catalog,
    response,
    *,
    answer_mode="conditional",
    allow_surplus_predicates=False,
    allow_procedure_conditions=False,
):
    catalog = validate_catalog(public.policy_text, catalog)
    plan = ClausePlan.model_validate(response)
    if plan.catalog_sha256 != fingerprint(catalog):
        raise ValueError("plan does not bind the exact source catalog")
    clauses = {c.clause_id: c for c in catalog.clauses}
    meanings = {m.clause_id: m for m in plan.clauses}
    if len(meanings) != len(plan.clauses) or set(meanings) != set(clauses):
        raise ValueError("plan must account for each source clause exactly once")
    targets = {t.symbol_id: identity(t) for t in plan.goal.contract.targets}
    units = {
        u["unit_id"]: Citation.model_validate(u["citation"])
        for u in source_units(public.policy_text)
    }
    bindings = defaultdict(list)

    def citations(ids):
        if len(set(ids)) != len(ids) or not set(ids) <= units.keys():
            raise ValueError("predicate has duplicate or unknown source unit IDs")
        return tuple(units[u] for u in sorted(ids))

    def evidence(cid):
        return citations(clauses[cid].unit_ids)

    def bind(cid, owner, condition=None):
        value = ConstructReference(owner_id=owner, condition_id=condition)
        if value not in bindings[cid]:
            bindings[cid].append(value)

    def target(sid):
        if sid not in targets:
            raise ValueError("plan names an unbound question target: " + str(sid))
        return targets[sid]

    def condition(cid, *, implication=False):
        m = meanings[cid]
        if m.kind != "condition":
            raise ValueError("governing clause needs a typed condition: " + cid)
        assertion = m.assertion
        if implication and m.applies_when is not None:
            assertion = Expr(op="implies", antecedent=m.applies_when, consequent=assertion)
        return Guard(
            condition_id="g_" + cid,
            assertion=assertion,
            evidence=evidence(cid),
            interpretation=m.interpretation,
        )

    def contains(expression, predicate):
        if expression == predicate:
            return True
        children = [
            getattr(expression, f) for f in ("arg", "left", "right", "antecedent", "consequent")
        ]
        return any(
            contains(child, predicate)
            for child in (*children, *expression.args)
            if child is not None
        )

    def embedded_governors(cid, guards, covered=()):
        """Bind nested meaning where its declared predicate actually occurs.

        An exception to a requirement is not an exception to the whole grant.
        Its composition belongs in the parent's assertion/applicability AST;
        code never invents that Boolean relationship from a governance edge.
        """
        guards = list(guards)
        attached = []
        for governor in sorted(governing_clauses(catalog, cid)):
            gm = meanings[governor]
            if gm.kind != "condition":
                continue
            candidates = [i for i, g in enumerate(guards) if contains(g.assertion, gm.assertion)]
            if not candidates:
                if governor in covered:
                    continue
                raise ValueError(
                    "nested governing predicate must be explicit in its parent's assertion or applicability scope: "
                    + governor
                    + " -> "
                    + cid
                )
            index = candidates[0]
            guards[index] = guards[index].model_copy(
                update={
                    "evidence": tuple(dict.fromkeys((*guards[index].evidence, *evidence(governor))))
                }
            )
            attached.append((governor, index))
        return guards, attached

    def headings(cites, guards=()):
        result = []
        for heading in governing_headings(public.policy_text, tuple(cites)):
            ids = tuple(
                sorted(
                    {
                        g.condition_id
                        for g in guards
                        if any(c.start < heading.end and c.end > heading.start for c in g.evidence)
                    }
                )
            )
            result.append(
                HeadingScope(
                    heading=heading,
                    treatment="governing" if ids else "descriptive",
                    condition_ids=ids,
                    reason="Derived from active catalog heading conditions and exact evidence."
                    if ids
                    else "No active catalog condition interprets this heading as a factual restriction.",
                )
            )
        return tuple(result)

    predicates = {p.symbol.symbol_id: p for p in plan.predicates}
    if len(predicates) != len(plan.predicates):
        raise ValueError("duplicate primitive predicate")
    for p in predicates.values():
        if p.symbol.symbol_id in targets:
            raise ValueError("primitive predicates must be factual inputs, never decision heads")
        citations(p.unit_ids)
        if p.subject != p.symbol.actor:
            raise ValueError("primitive observation subject must match its factual actor")
    for cid, m in meanings.items():
        clause = clauses[cid]
        allowed = {
            "decision": clause.kind in OPERATIVE,
            "condition": clause.kind in {"necessary", "condition", "scope", "exception", "temporal"}
            or allow_procedure_conditions
            and clause.kind == "procedure"
            and bool(clause.governs),
            "definition": clause.kind == "definition",
            "exhaustive": clause.kind == "exhaustive",
            "excluded": True,
            "unsupported": clause.kind not in {"context", "structural"},
        }
        if not allowed[m.kind]:
            raise ValueError("clause meaning conflicts with catalog role: " + cid)
        if (
            m.kind == "excluded"
            and clause.kind in OPERATIVE
            and m.basis in {"background", "structural"}
        ):
            raise ValueError("operative clauses need an explicit applicability boundary")
        if m.kind == "condition":
            if clause.kind == "temporal" and m.temporal_anchor is None:
                raise ValueError("a temporal antecedent needs its event and reference anchor")
            if clause.kind == "temporal" and not any(
                sid in predicates and predicates[sid].temporal_anchor == m.temporal_anchor
                for sid in refs(m.assertion)
            ):
                raise ValueError(
                    "a temporal antecedent must bind an observation with the same temporal anchor"
                )
            if clause.kind != "necessary" and m.target_symbol_id is not None:
                raise ValueError("only standalone necessary conditions may name a decision target")
            if m.target_symbol_id is not None and (clause.governs or clause.subject is None):
                raise ValueError(
                    "a governing necessary clause inherits its target; only a standalone constraint may name one"
                )
            if clause.kind != "necessary" and m.applies_when is not None:
                raise ValueError(
                    "applies_when scopes a necessary constraint; put a route qualifier's complete factual scope in its assertion"
                )
    decisions = {cid: m for cid, m in meanings.items() if m.kind == "decision"}
    active = set(decisions) | {
        cid
        for cid, m in meanings.items()
        if m.kind == "unsupported" or m.kind == "condition" and m.target_symbol_id is not None
    }
    for cid in sorted(active):
        active |= governing_clauses(catalog, cid)
    definitions = {m.symbol.symbol_id: m for m in meanings.values() if m.kind == "definition"}
    if len(definitions) != sum(m.kind == "definition" for m in meanings.values()):
        raise ValueError("duplicate defined factual symbol")
    expressions = [
        getattr(meanings[cid], f)
        for cid in sorted(active)
        for f in ["when", "assertion", "applies_when", "expression"]
        if getattr(meanings[cid], f, None) is not None
    ]
    pending = set().union(*(refs(e) for e in expressions))
    seen = set()
    while pending:
        sid = min(pending)
        pending.remove(sid)
        if sid in seen:
            continue
        seen.add(sid)
        if sid in definitions:
            m = definitions[sid]
            active.add(m.clause_id)
            active |= governing_clauses(catalog, m.clause_id)
            pending |= refs(m.expression) - seen
    for cid in sorted(active):
        if meanings[cid].kind == "excluded":
            raise ValueError("a selected clause's governing closure cannot be excluded: " + cid)
    if plan.source_absence is not None:
        reviewed = plan.source_absence.reviewed_clause_ids
        if len(set(reviewed)) != len(reviewed) or set(reviewed) != set(clauses):
            raise ValueError("source absence must review the complete catalog, not one excerpt")
        if active or any(m.kind != "excluded" for m in meanings.values()):
            raise ValueError(
                "source absence requires explicit dispositions and cannot replace selected meaning"
            )

    def definition_evidence(expression):
        cites = []
        seen = set()
        pending = set(refs(expression))
        while pending:
            sid = min(pending)
            pending.remove(sid)
            if sid in seen:
                continue
            seen.add(sid)
            if sid in definitions:
                dm = definitions[sid]
                cites.extend(evidence(dm.clause_id))
                pending |= refs(dm.expression) - seen
        return tuple(dict.fromkeys(cites))

    routes = []
    requirements = []
    coverage = []
    derived = []
    gaps = []
    antecedents = {}
    used_symbols = set()
    for cid in sorted(active):
        m = meanings[cid]
        if m.kind == "unsupported":
            cites = evidence(cid)
            scope_cites = cites[1:]
            if m.applies_when is not None:
                scope_cites = tuple(
                    dict.fromkeys(
                        (
                            *cites,
                            *definition_evidence(m.applies_when),
                            *(
                                c
                                for sid in sorted(refs(m.applies_when))
                                if sid in predicates
                                for c in citations(predicates[sid].unit_ids)
                            ),
                        )
                    )
                )
                used_symbols |= refs(m.applies_when)
            gap = NamedGap(
                gap_id="gap_" + cid,
                evidence=cites[0],
                scope_evidence=scope_cites,
                reason=m.cause + ": " + m.interpretation,
                affects_query=True,
                applies_when=m.applies_when,
            )
            gaps.append(gap)
            bind(cid, "gap:" + gap.gap_id)
        elif m.kind == "definition":
            if m.symbol.symbol_id in targets or m.symbol.symbol_id in predicates:
                raise ValueError("definitions need distinct factual symbols, never decision heads")
            d = FactDefinition(
                definition_id="def_" + cid,
                symbol_id=m.symbol.symbol_id,
                relation="equivalent",
                expression=m.expression,
                evidence=evidence(cid),
                heading_scope=headings(evidence(cid)),
                interpretation=m.interpretation,
            )
            derived.append(d)
            bind(cid, "definition:" + d.definition_id)
            used_symbols |= refs(m.expression)
    for cid, m in sorted(decisions.items()):
        clause = clauses[cid]
        t = target(m.target_symbol_id)
        rid = "r_" + cid
        local = {"prerequisites": [], "scope": [], "exceptions": []}
        base = Guard(
            condition_id="when_" + cid,
            assertion=m.when,
            evidence=evidence(cid),
            interpretation=m.interpretation,
        )
        local["prerequisites"].append(base)
        bind(cid, "route:" + rid, base.condition_id)
        antecedents[cid] = base
        used_symbols |= refs(m.when)
        direct = {
            gov
            for gov in governing_clauses(catalog, cid)
            if cid in clauses[gov].governs
            and meanings[gov].kind == "condition"
            and not (clauses[gov].kind == "necessary" and clauses[gov].subject is not None)
        }
        for governor in sorted(direct):
            gm, gc = meanings[governor], clauses[governor]
            if gm.kind != "condition" or gc.kind == "necessary" and gc.subject is not None:
                continue
            field = (
                "exceptions"
                if gc.kind == "exception"
                else "scope"
                if gc.kind in {"scope", "temporal"}
                else "prerequisites"
            )
            g = condition(governor, implication=True)
            (g,), nested = embedded_governors(governor, [g], covered=direct)
            local[field].append(g)
            bind(governor, "route:" + rid, g.condition_id)
            for nested_id, _ in nested:
                bind(nested_id, "route:" + rid, g.condition_id)
            used_symbols |= refs(g.assertion)
        guards = tuple(g for values in local.values() for g in values)
        cites = (
            *evidence(cid),
            *(c for g in guards for c in (*g.evidence, *definition_evidence(g.assertion))),
        )
        routes.append(
            DecisionRoute(
                route_id=rid,
                target=t,
                polarity="negative" if clause.kind == "negative" else "positive",
                force="discretionary" if clause.kind == "discretion" else "sufficient",
                **{k: tuple(v) for k, v in local.items()},
                evidence=evidence(cid),
                heading_scope=headings(cites, guards),
                interpretation=m.interpretation,
            )
        )
        bind(cid, "route:" + rid)
    for cid in sorted(active):
        m, clause = meanings[cid], clauses[cid]
        if m.kind != "condition" or clause.kind != "necessary" or clause.subject is None:
            continue
        bound_targets = {
            (r.target.symbol_id, r.polarity)
            for root, r in zip(sorted(decisions), routes, strict=True)
            if cid in governing_clauses(catalog, root)
        }
        if m.target_symbol_id is not None:
            if clause.governs:
                raise ValueError(
                    "a governing necessary clause inherits targets; it must not rebind one"
                )
            bound_targets.add((m.target_symbol_id, "positive"))
        if not bound_targets:
            raise ValueError("a standalone necessary clause needs its question target")
        for sid, polarity in sorted(bound_targets):
            t = target(sid)
            guard = condition(cid)
            scope = []
            if m.applies_when is not None:
                scope.append(
                    Guard(
                        condition_id="when_" + cid,
                        assertion=m.applies_when,
                        evidence=evidence(cid),
                        interpretation=m.interpretation,
                    )
                )
            composed, extra = embedded_governors(cid, [guard, *scope])
            guard, scope = composed[0], composed[1:]
            qid = "req_" + fingerprint([cid, sid, polarity])[:20]
            all_guards = (guard, *scope)
            cites = tuple(
                c for g in all_guards for c in (*g.evidence, *definition_evidence(g.assertion))
            )
            requirements.append(
                Requirement(
                    requirement_id=qid,
                    target=t,
                    polarity=polarity,
                    condition=guard,
                    applies_when=tuple(scope),
                    heading_scope=headings(cites, all_guards),
                    interpretation=m.interpretation,
                )
            )
            bind(cid, "requirement:" + qid)
            if m.applies_when is not None:
                bind(cid, "requirement:" + qid, "when_" + cid)
            for governor, index in extra:
                bind(
                    governor, "requirement:" + qid, composed[index].condition_id if index else None
                )
            used_symbols |= set().union(*(refs(g.assertion) for g in all_guards))
    for cid in sorted(active):
        m = meanings[cid]
        if m.kind != "exhaustive":
            continue
        selected = [
            r
            for root, r in zip(sorted(decisions), routes, strict=True)
            if cid in governing_clauses(catalog, root)
        ]
        t = target(m.target_symbol_id)
        if (
            not selected
            or any(r.target != t for r in selected)
            or len({r.polarity for r in selected}) != 1
        ):
            raise ValueError("exhaustive source clause must govern routes for one signed target")
        guards = tuple(
            g for r in selected for g in (*r.prerequisites, *r.scope, *r.exceptions)
        ) + tuple(g for q in requirements if q.target == t for g in (q.condition, *q.applies_when))
        value = ExhaustiveRoutes(
            coverage_id="cover_" + cid,
            target=t,
            polarity=selected[0].polarity,
            route_ids=tuple(r.route_id for r in selected),
            evidence=evidence(cid),
            heading_scope=headings(evidence(cid), guards),
            interpretation=m.interpretation,
        )
        coverage.append(value)
        bind(cid, "coverage:" + value.coverage_id)
    used_symbols -= targets.keys()
    defined = {d.symbol_id for d in derived}
    required_primitives = used_symbols - defined
    if allow_surplus_predicates and required_primitives <= predicates.keys():
        predicates = {sid: p for sid, p in predicates.items() if sid in required_primitives}
    if set(predicates) != required_primitives:
        raise ValueError(
            "declare exactly the primitive predicates used by the selected clause plan"
        )
    cards = [
        FactCard(
            symbol_id=sid,
            role="primitive",
            observation_question=p.observation_question,
            evidence=citations(p.unit_ids),
        )
        for sid, p in sorted(predicates.items())
    ]
    cards += [
        FactCard(
            symbol_id=d.symbol_id, role="derived", observation_question=None, evidence=d.evidence
        )
        for d in derived
    ]
    symbols = [p.symbol for _, p in sorted(predicates.items())] + [
        definitions[d.symbol_id].symbol for d in derived
    ]
    uses = []
    for cid, m in sorted(meanings.items()):
        if bindings[cid]:
            uses.append(
                ClauseUse(
                    clause_id=cid,
                    relevance="applies",
                    bindings=tuple(bindings[cid]),
                    rationale=m.interpretation,
                )
            )
        else:
            if cid in active and m.kind != "condition":
                raise ValueError("active source meaning lacks a generated construct: " + cid)
            uses.append(
                ClauseUse(
                    clause_id=cid,
                    relevance="excluded",
                    exclusion_basis=m.basis if m.kind == "excluded" else "scope",
                    rationale=m.interpretation,
                )
            )
    policy = AssemblyPolicy(
        symbols=tuple(symbols),
        routes=tuple(routes),
        requirements=tuple(requirements),
        exhaustive=tuple(coverage),
        facts=tuple(cards),
        definitions=tuple(derived),
        gaps=tuple(gaps),
    )
    assembly = SourceAssembly(
        catalog_sha256=fingerprint(catalog),
        goal=plan.goal,
        policy=policy,
        uses=tuple(uses),
        alignment=plan.alignment,
    )
    _, goal, complete = assemble(
        public,
        catalog,
        assembly,
        answer_mode=answer_mode,
        generated_antecedents=antecedents,
        output_symbols=refs(plan.goal.query),
    )
    return plan, goal, complete
