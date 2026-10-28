"""Join source obligations to executable guards before invoking the existing kernel.

These checks certify graph/binding consistency, not the truth of English
extractions or exclusions. No item ID, label, lexical veto or solver outcome
participates in assembly.
"""

from __future__ import annotations

from collections import defaultdict

from app.translation import construct_service as service
from app.translation.construct_compiler import _constructs, source_units
from app.translation.construct_models import ConstructTheory, SourceBinding, UnitDisposition
from app.translation.decision import Citation, fingerprint, refs
from app.translation.obligation_models import SourceAssembly, SourceCatalog

OPERATIVE = {"grant", "negative", "discretion", "fact", "procedure"}
QUALIFIERS = {"necessary", "condition", "scope", "exception", "temporal"}
GUARDS = {"necessary", "prerequisite", "scope", "exception"}
GAPS = {"gap", "diagnostic"}


def validate_catalog(policy_text, response):
    catalog = SourceCatalog.model_validate(response)
    if catalog.source_sha256 != fingerprint(policy_text):
        raise ValueError("source catalog does not bind the complete source bytes")
    units = {u["unit_id"] for u in source_units(policy_text)}
    clauses = {c.clause_id: c for c in catalog.clauses}
    if len(clauses) != len(catalog.clauses):
        raise ValueError("duplicate source clause identity")
    covered = set()
    for clause in catalog.clauses:
        ids = set(clause.unit_ids)
        if len(ids) != len(clause.unit_ids) or not ids <= units:
            raise ValueError("source clause has duplicate or unknown unit IDs")
        covered |= ids
        if (
            len(set(clause.governs)) != len(clause.governs)
            or not set(clause.governs) <= clauses.keys()
            or clause.clause_id in clause.governs
        ):
            raise ValueError("source clause has duplicate, missing or self-referential governance")
        if clause.kind in OPERATIVE and clause.subject is None:
            raise ValueError("operative source clauses need their own actor/action/object/facet")
        if clause.kind in QUALIFIERS and not clause.governs and clause.subject is None:
            raise ValueError("a qualifier needs a governed clause or a standalone decision subject")
        if clause.kind in {"context", "structural"} and clause.governs:
            raise ValueError("governing meaning cannot be classified as background or structure")
        if any(clauses[c].kind in {"context", "structural"} for c in clause.governs):
            raise ValueError("source obligations must govern meaning, not background labels")
    if covered != units:
        raise ValueError("source extraction must account for every original unit")
    return catalog


def governing_clauses(catalog, clause_id):
    """Finite reverse reachability, including shared or cyclic source relationships."""
    reverse = defaultdict(set)
    for clause in catalog.clauses:
        for governed in clause.governs:
            reverse[governed].add(clause.clause_id)
    seen, pending = set(), list(reverse[clause_id])
    while pending:
        current = pending.pop()
        if current == clause_id or current in seen:
            continue
        seen.add(current)
        pending.extend(reverse[current] - seen)
    return seen


def derive_inventory(public, policy, unused_reasons):
    """Materialize the exact canonical evidence intersections, never model owner hints."""
    units = source_units(public.policy_text)
    bindings = defaultdict(list)
    for (kind, owner, condition), evidence in _constructs(policy).items():
        for citation in evidence:
            citation.check(public.policy_text)
        for unit in units:
            c = Citation.model_validate(unit["citation"])
            if any(e.start < c.end and e.end > c.start for e in evidence):
                bindings[unit["unit_id"]].append(
                    SourceBinding(kind=kind, owner_id=owner, condition_id=condition)
                )
    dispositions = []
    for unit in units:
        uid = unit["unit_id"]
        values = tuple(bindings[uid])
        if values:
            kind = "unsupported" if all(b.kind in GAPS for b in values) else "structured"
            reason = (
                "Bindings derived from executable construct identity and exact source evidence."
            )
        else:
            if uid not in unused_reasons:
                raise ValueError("unrepresented applicable source unit: " + uid)
            kind, reason = "irrelevant", unused_reasons[uid]
        dispositions.append(
            UnitDisposition(unit_ids=(uid,), disposition=kind, bindings=values, reason=reason)
        )
    return tuple(dispositions)


def _footprint(policy, key, constructs):
    """Actual guards/requirements/definitions feeding this construct, not citation proximity."""
    kind, owner, _ = key
    result = {key}
    expressions = []
    if owner.startswith("route:"):
        route = next(r for r in policy.routes if "route:" + r.route_id == owner)
        result |= {k for k in constructs if k[1] == owner}
        expressions.extend(
            g.assertion for g in (*route.prerequisites, *route.scope, *route.exceptions)
        )
        result |= {
            k
            for k in constructs
            if k[0] == "exhaustive"
            and any(
                "coverage:" + c.coverage_id == k[1]
                and route.route_id in c.route_ids
                and c.target == route.target
                and c.polarity == route.polarity
                for c in policy.exhaustive
            )
        }
        for requirement in policy.requirements:
            if requirement.target == route.target and requirement.polarity == route.polarity:
                rid = "requirement:" + requirement.requirement_id
                result |= {k for k in constructs if k[1] == rid}
                expressions.extend(
                    g.assertion for g in (requirement.condition, *requirement.applies_when)
                )
    elif owner.startswith("requirement:"):
        requirement = next(
            r for r in policy.requirements if "requirement:" + r.requirement_id == owner
        )
        result |= {k for k in constructs if k[1] == owner}
        expressions.extend(g.assertion for g in (requirement.condition, *requirement.applies_when))
    elif kind == "exhaustive":
        coverage = next(c for c in policy.exhaustive if "coverage:" + c.coverage_id == owner)
        for route_id in coverage.route_ids:
            root = next(
                (k for k in constructs if k[1] == "route:" + route_id and k[2] is None), None
            )
            if root is None:
                raise ValueError("exhaustive coverage names an unknown source route")
            result |= _footprint(policy, root, constructs)
    elif kind == "definition":
        definition = next(d for d in policy.definitions if "definition:" + d.definition_id == owner)
        expressions.append(definition.expression)
    definitions = {d.symbol_id: d for d in policy.definitions}
    pending = set().union(*(refs(e) for e in expressions))
    seen = set()
    while pending:
        sid = pending.pop()
        if sid in seen:
            continue
        seen.add(sid)
        if sid in definitions:
            definition = definitions[sid]
            result.add(("definition", "definition:" + definition.definition_id, None))
            pending |= refs(definition.expression) - seen
    return result


def _check_role(clause, key, policy):
    kind, owner, _ = key
    if kind in GAPS:
        if clause.kind in {"context", "structural"}:
            raise ValueError("background labels cannot manufacture source gaps")
        return
    allowed = {
        "grant": {"sufficient"},
        "negative": {"negative"},
        "discretion": {"discretionary"},
        "fact": {"sufficient"},
        "procedure": {"sufficient", *GUARDS},
        "necessary": GUARDS,
        "condition": GUARDS,
        "scope": GUARDS,
        "exception": GUARDS,
        "temporal": GUARDS,
        "definition": {"definition", *GUARDS},
        "exhaustive": {"exhaustive"},
        "unsupported": set(),
        "context": set(),
        "structural": set(),
    }
    if kind not in allowed[clause.kind]:
        raise ValueError(
            f"source clause {clause.clause_id} has incompatible executable force {kind}"
        )
    if kind in {"sufficient", "negative", "discretionary", "necessary", "exhaustive"}:
        group = (
            policy.routes
            if owner.startswith("route:")
            else policy.requirements
            if owner.startswith("requirement:")
            else policy.exhaustive
        )
        target = next(
            x.target
            for x in group
            if owner.split(":", 1)[1]
            == getattr(x, "route_id", getattr(x, "requirement_id", getattr(x, "coverage_id", None)))
        )
        if clause.subject:
            levels = {clause.subject.level, target.level}
            if clause.subject.level != target.level and not levels <= {"application", "permission"}:
                raise ValueError("source/question decision-facet mismatch: " + clause.clause_id)
        if clause.kind == "fact" and target.level != "fact":
            raise ValueError("a descriptive source fact cannot grant a normative decision")
        if clause.kind == "procedure" and target.level not in {"application", "permission"}:
            raise ValueError("a procedure cannot grant eligibility, approval or an award")


def assemble(
    public,
    catalog,
    response,
    *,
    answer_mode="conditional",
    generated_antecedents=None,
    output_symbols=(),
):
    catalog = validate_catalog(public.policy_text, catalog)
    assembly = SourceAssembly.model_validate(response)
    if assembly.catalog_sha256 != fingerprint(catalog):
        raise ValueError("assembly does not bind the exact source catalog")
    goal = service.validate_response(
        "goal", public, assembly.goal.model_dump(mode="json"), answer_mode=answer_mode
    )
    body = service._align(public, assembly.policy, "policy_text")
    constructs = _constructs(body)
    lookup = {(owner, condition): key for key in constructs for _, owner, condition in [key]}
    clauses = {c.clause_id: c for c in catalog.clauses}
    uses = {u.clause_id: u for u in assembly.uses}
    antecedents = {}
    for cid, guard in (generated_antecedents or {}).items():
        if cid not in clauses or clauses[cid].kind not in OPERATIVE:
            raise ValueError("generated antecedent requires an operative source clause")
        owner = "route:r_" + cid
        key = lookup.get((owner, "when_" + cid))
        route = next((r for r in body.routes if "route:" + r.route_id == owner), None)
        if (
            key != ("prerequisite", owner, "when_" + cid)
            or route is None
            or guard not in route.prerequisites
        ):
            raise ValueError("generated antecedent differs from its compiled factual guard")
        antecedents[cid] = key
    if len(uses) != len(assembly.uses) or set(uses) != set(clauses):
        raise ValueError("assembly must assess every catalog clause exactly once")
    bound, represented = {}, set()
    unit_evidence = {
        u["unit_id"]: Citation.model_validate(u["citation"])
        for u in source_units(public.policy_text)
    }
    for cid, use in uses.items():
        clause = clauses[cid]
        if use.relevance == "excluded":
            if use.bindings or use.exclusion_basis is None:
                raise ValueError("excluded clauses need a boundary and cannot bind constructs")
            bound[cid] = set()
            continue
        if use.exclusion_basis is not None or not use.bindings:
            raise ValueError("applicable clauses need an executable binding or an explicit gap")
        keys = []
        for reference in use.bindings:
            key = lookup.get((reference.owner_id, reference.condition_id))
            if key is None:
                raise ValueError("unknown construct/guard for source clause " + cid)
            if key != antecedents.get(cid):
                _check_role(clause, key, body)
            keys.append(key)
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate source-clause construct binding")
        evidence = [e for key in keys for e in constructs[key]]
        if not all(
            any(
                e.start < unit_evidence[uid].end and e.end > unit_evidence[uid].start
                for e in evidence
            )
            for uid in clause.unit_ids
        ):
            raise ValueError("source clause binding does not cover its cited units: " + cid)
        bound[cid] = set(keys)
        represented |= set(keys)
    if {k for k in constructs if k[0] != "fact"} - represented:
        raise ValueError("every executable construct must originate in the source catalog")
    for cid, keys in bound.items():
        for key in sorted(keys, key=lambda k: (k[0], k[1], k[2] or "")):
            if key[0] in GAPS:
                continue
            footprint = _footprint(body, key, constructs)
            for required in sorted(governing_clauses(catalog, cid)):
                candidates = bound[required]
                if not candidates or not any(k[0] in GAPS or k in footprint for k in candidates):
                    raise ValueError(
                        f"missing governing clause {required} for {key[1]} (from {cid})"
                    )
    unused = {}
    for uid in unit_evidence:
        accounts = [uses[c.clause_id] for c in catalog.clauses if uid in c.unit_ids]
        if all(u.relevance == "excluded" for u in accounts):
            unused[uid] = " ".join(dict.fromkeys(u.rationale for u in accounts))
    policy = ConstructTheory(**body.model_dump(), units=derive_inventory(public, body, unused))
    policy = service.validate_response(
        "policy",
        public,
        policy.model_dump(mode="json"),
        goal,
        answer_mode=answer_mode,
        output_symbols=output_symbols,
    )
    return assembly, goal, policy
