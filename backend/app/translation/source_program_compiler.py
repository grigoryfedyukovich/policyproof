"""Compile shared source meaning; retain all executable rules when binding a query.

The observation slice is smaller than the formal theory. In particular, unrelated
signed conflicts must not disappear just because a question does not mention them.
Neither catalog roles nor English target mappings are semantic certificates.
"""

from __future__ import annotations

import json
from collections import defaultdict
from functools import lru_cache

from pydantic import ValidationError

from app.dsl.ast import Expr
from app.dsl.typecheck import validate_claim
from app.translation import construct_service
from app.translation.clause_plan_compiler import compile_plan as compile_clause_plan
from app.translation.clause_plan_models import ClausePlan, PlanGoal
from app.translation.construct_compiler import lower_constructs, source_units
from app.translation.decision import (
    Citation,
    DecisionSymbol,
    PublicInput,
    Theory,
    _units,
    build_module,
    fingerprint,
    refs,
)
from app.translation.obligation_compiler import (
    OPERATIVE,
    derive_inventory,
    governing_clauses,
    validate_catalog,
)
from app.translation.obligation_models import SourceCatalog
from app.translation.route_compiler import KIND_FOR_LEVEL, all_of, compile_routes, identity
from app.translation.route_models import TargetIdentity
from app.translation.source_program_models import QuestionBinding, SourceProgram


class PreflightFailure(ValueError):
    def __init__(self, report):
        self.report = report
        super().__init__(json.dumps(report, ensure_ascii=False, sort_keys=True))


def _report(owner):
    return {"owner": owner, "valid": True, "issues": [], "warnings": [], "checks": []}


def _issue(report, code, reason, *, clause_id=None, symbol_id=None, severity="error"):
    value = {"code": code, "reason": str(reason)}
    if clause_id is not None:
        value["clause_id"] = clause_id
    if symbol_id is not None:
        value["symbol_id"] = symbol_id
    key = "warnings" if severity == "warning" else "issues"
    if value not in report[key]:
        report[key].append(value)
    report["valid"] = not report["issues"]


def _parse(model, response, report):
    try:
        return model.model_validate(response)
    except ValidationError as error:
        for item in error.errors(include_url=False, include_context=False, include_input=False):
            _issue(report, "schema", ".".join(map(str, item["loc"])) + ": " + item["msg"])
        report["checks"].append({"name": "context", "status": "blocked_by_schema"})
        raise PreflightFailure(report) from error


def _normalized(value):
    return " ".join(value.split()).casefold()


def source_targets(catalog):
    """Targets are derived from catalog subjects, never invented per question."""
    result = {}
    for clause in catalog.clauses:
        if clause.subject is None:
            continue
        fields = clause.subject.model_dump()
        key = "t_" + fingerprint({k: _normalized(v) for k, v in fields.items()})[:20]
        row = result.setdefault(
            key,
            {
                "target": TargetIdentity(symbol_id=key, **fields),
                "clause_ids": [],
                "unit_ids": set(),
            },
        )
        row["clause_ids"].append(clause.clause_id)
        row["unit_ids"].update(clause.unit_ids)
    return {
        key: {
            "target": row["target"],
            "clause_ids": tuple(sorted(row["clause_ids"])),
            "unit_ids": tuple(sorted(row["unit_ids"])),
        }
        for key, row in sorted(result.items())
    }


def target_inventory(catalog):
    return [
        {
            "target": row["target"].model_dump(mode="json"),
            "clause_ids": list(row["clause_ids"]),
            "unit_ids": list(row["unit_ids"]),
        }
        for row in source_targets(catalog).values()
    ]


def catalog_diagnostics(catalog):
    """Known incompatible executable facets, not judgments of English truth.

    A procedure with governance can instead be a factual prerequisite. A
    standalone procedure cannot acquire an eligibility/award/obligation head
    merely because the old catalog gave it that subject level.
    """
    return [
        {
            "clause_id": c.clause_id,
            "code": "procedure_executable_facet"
            if c.kind == "procedure"
            else "fact_executable_facet",
            "source_unit_ids": list(c.unit_ids),
            "reason": "This catalog role/subject cannot be compiled as a standalone decision with that level. Supply a governing condition, a supported cited source revision, or an explicit gap; do not promote procedure to a grant.",
        }
        for c in catalog.clauses
        if c.subject is not None
        and (
            c.kind == "procedure"
            and c.subject.level not in {"application", "permission"}
            or c.kind == "fact"
            and c.subject.level != "fact"
        )
    ]


def effective_catalog(policy_text, catalog, program):
    """Apply only explicit, source-owned revisions of diagnosed catalog clauses.

    Original IDs, statements and complete unit accounting remain immutable.
    Corrected roles/subjects/edges pass the same catalog and compiler checks.
    This is a recorded English proposal, never an automatic force/facet repair.
    """
    report = _report("source_program")
    clauses = {c.clause_id: c for c in catalog.clauses}
    flagged = {d["clause_id"] for d in catalog_diagnostics(catalog)}
    revisions = {r.clause_id: r for r in program.catalog_revisions}
    if len(revisions) != len(program.catalog_revisions):
        _issue(
            report,
            "duplicate_catalog_revision",
            "one revision per diagnosed source clause is permitted",
        )
    ledger = []
    for cid, revision in sorted(revisions.items()):
        if cid not in flagged:
            _issue(
                report,
                "unjustified_catalog_revision",
                "only diagnosed procedure/fact executable-facet conflicts can be revised",
                clause_id=cid,
            )
            continue
        original = clauses[cid]
        if len(set(revision.evidence_unit_ids)) != len(revision.evidence_unit_ids) or set(
            revision.evidence_unit_ids
        ) != set(original.unit_ids):
            _issue(
                report,
                "catalog_revision_evidence",
                "a revision must bind every original source unit exactly once",
                clause_id=cid,
            )
        replacement = original.model_copy(
            update={"kind": revision.kind, "subject": revision.subject, "governs": revision.governs}
        )
        clauses[cid] = replacement
        ledger.append(
            {
                "clause_id": cid,
                "source_unit_ids": list(original.unit_ids),
                "original": original.model_dump(mode="json"),
                "replacement": replacement.model_dump(mode="json"),
                "interpretation": revision.interpretation,
            }
        )
    if not report["valid"]:
        raise PreflightFailure(report)
    proposed = catalog.model_copy(
        update={"clauses": tuple(clauses[c.clause_id] for c in catalog.clauses)}
    )
    try:
        proposed = validate_catalog(policy_text, proposed)
    except ValueError as error:
        _issue(report, "catalog_revision_contract", error)
        raise PreflightFailure(report) from error
    return proposed, {
        "original_catalog_sha256": fingerprint(catalog),
        "effective_catalog_sha256": fingerprint(proposed),
        "diagnosed_clauses": catalog_diagnostics(catalog),
        "revisions": ledger,
        "qualification": "Explicit source interpretation revisions, not certified English semantics. Original source bytes and attempts are preserved.",
    }


def affected_targets(catalog, clause_id):
    """Forward source edges plus explicit subjects, with a finite visited set."""
    clauses = {c.clause_id: c for c in catalog.clauses}
    target_by_clause = {
        cid: sid for sid, row in source_targets(catalog).items() for cid in row["clause_ids"]
    }
    seen, pending, result = set(), {clause_id}, set()
    while pending:
        cid = min(pending)
        pending.remove(cid)
        if cid in seen:
            continue
        seen.add(cid)
        if cid in target_by_clause:
            result.add(target_by_clause[cid])
        pending.update(set(clauses[cid].governs) - seen)
    return result


def _source_context(policy_text, catalog):
    targets = source_targets(catalog)
    # A document with no decision subject still needs a well-typed local goal
    # to check gaps/definitions. This sentinel never becomes source support.
    values = [row["target"] for row in targets.values()] or [
        TargetIdentity(
            symbol_id="source_support_sentinel",
            actor="source",
            action="support",
            object="decision",
            level="fact",
        )
    ]
    question = "Review source targets.\n" + "\n".join(t.symbol_id for t in values)
    citation = Citation(start=0, end=len(question), quote=question)
    goal = PlanGoal(
        symbols=tuple(
            DecisionSymbol(
                symbol_id=t.symbol_id,
                kind=KIND_FOR_LEVEL[t.level],
                actor=t.actor,
                object=t.object,
                description=t.action,
            )
            for t in values
        ),
        query=all_of(Expr.ref(t.symbol_id) for t in values),
        question_evidence=(citation,),
        interpretation="Validate the complete document program without a user question or scenario.",
        contract={
            "answer_mode": "conditional",
            "targets": [
                {**t.model_dump(mode="json"), "evidence": [citation.model_dump(mode="json")]}
                for t in values
            ],
            "interpretation": "Compiler-generated source identities, with no inferred modal bridge.",
        },
    )
    return PublicInput(policy_text=policy_text, question=question, scenario=""), goal


def _contains(expression, predicate):
    if expression == predicate:
        return True
    return any(
        _contains(child, predicate)
        for child in (
            expression.arg,
            expression.left,
            expression.right,
            expression.antecedent,
            expression.consequent,
            *expression.args,
        )
        if child is not None
    )


def _expressions(meaning):
    return [
        (field, getattr(meaning, field))
        for field in ("when", "assertion", "applies_when", "expression")
        if getattr(meaning, field, None) is not None
    ]


def _audit_program(policy_text, catalog, program, *, original_catalog_sha256=None):
    report = _report("source_program")
    if program.source_sha256 != fingerprint(policy_text):
        _issue(report, "source_binding", "program does not bind the complete source bytes")
    if program.catalog_sha256 != (original_catalog_sha256 or fingerprint(catalog)):
        _issue(report, "catalog_binding", "program does not bind the exact source catalog")
    clauses = {c.clause_id: c for c in catalog.clauses}
    meanings = {m.clause_id: m for m in program.clauses}
    if len(meanings) != len(program.clauses):
        _issue(report, "duplicate_meaning", "each source clause needs one meaning")
    for cid in sorted(clauses.keys() - meanings.keys()):
        _issue(report, "missing_meaning", "catalog clause has no program meaning", clause_id=cid)
    for cid in sorted(meanings.keys() - clauses.keys()):
        _issue(report, "unknown_clause", "meaning names no catalog clause", clause_id=cid)
    predicates = {p.symbol.symbol_id: p for p in program.predicates}
    if len(predicates) != len(program.predicates):
        _issue(report, "duplicate_primitive", "primitive symbol IDs must be unique")
    definitions = {m.symbol.symbol_id: m for m in program.clauses if m.kind == "definition"}
    if len(definitions) != sum(m.kind == "definition" for m in program.clauses):
        _issue(report, "duplicate_definition", "defined factual symbol IDs must be unique")
    protected = set(source_targets(catalog)) | {"source_support_sentinel"}
    units = {u["unit_id"] for u in source_units(policy_text)}
    for sid, predicate in sorted(predicates.items()):
        if sid in protected or sid in definitions:
            _issue(
                report,
                "primitive_role",
                "an output or computed definition cannot be an observation",
                symbol_id=sid,
            )
        if predicate.subject != predicate.symbol.actor:
            _issue(
                report,
                "observation_subject",
                "observation subject differs from its factual actor",
                symbol_id=sid,
            )
        if (
            len(set(predicate.unit_ids)) != len(predicate.unit_ids)
            or not set(predicate.unit_ids) <= units
        ):
            _issue(
                report, "primitive_evidence", "duplicate or unknown source unit IDs", symbol_id=sid
            )
    referenced = set()
    symbols = {sid: p.symbol for sid, p in predicates.items()}
    symbols.update({sid: m.symbol for sid, m in definitions.items()})
    source_public, source_goal = _source_context(policy_text, catalog)
    module = build_module(
        source_public,
        source_goal,
        Theory(symbols=tuple(s for sid, s in symbols.items() if sid not in protected)),
    )
    for cid, meaning in sorted(meanings.items()):
        if cid not in clauses:
            continue
        clause = clauses[cid]
        allowed = {
            "decision": clause.kind in OPERATIVE,
            "condition": clause.kind
            in {"necessary", "condition", "scope", "exception", "temporal", "procedure"},
            "definition": clause.kind == "definition",
            "exhaustive": clause.kind == "exhaustive",
            "context": clause.kind in {"context", "structural"},
            "unsupported": clause.kind not in {"context", "structural"},
        }
        if not allowed[meaning.kind]:
            _issue(report, "catalog_role", "meaning conflicts with the catalog role", clause_id=cid)
        if meaning.kind == "decision" and clause.subject:
            if clause.kind == "fact" and clause.subject.level != "fact":
                _issue(
                    report,
                    "fact_facet",
                    "a descriptive fact cannot grant a normative decision",
                    clause_id=cid,
                )
            if clause.kind == "procedure" and clause.subject.level not in {
                "application",
                "permission",
            }:
                _issue(
                    report,
                    "procedure_facet",
                    "procedure cannot grant eligibility, approval or award",
                    clause_id=cid,
                )
        if (
            meaning.kind == "unsupported"
            and meaning.scope == "catalog_targets"
            and not affected_targets(catalog, cid)
        ):
            _issue(
                report,
                "gap_scope",
                "target-complete gap scope needs a catalog subject or governance path",
                clause_id=cid,
            )
        if meaning.kind == "condition":
            if not clause.governs and clause.kind != "necessary":
                _issue(
                    report,
                    "unattached_condition",
                    "a standalone decision restriction must be a necessary constraint or an explicit unsupported meaning",
                    clause_id=cid,
                )
            if clause.kind != "necessary" and meaning.applies_when is not None:
                _issue(
                    report,
                    "condition_scope",
                    "only necessary constraints use applies_when",
                    clause_id=cid,
                )
            if clause.kind == "temporal":
                if meaning.temporal_anchor is None:
                    _issue(
                        report,
                        "temporal_anchor",
                        "temporal condition needs an event and reference",
                        clause_id=cid,
                    )
                elif not any(
                    s in predicates and predicates[s].temporal_anchor == meaning.temporal_anchor
                    for s in refs(meaning.assertion)
                ):
                    _issue(
                        report,
                        "temporal_observation",
                        "temporal condition needs a primitive with the same anchor",
                        clause_id=cid,
                    )
            # Direct guards attach to routes in code. Qualifiers of qualifiers
            # must already be composed in the parent's factual expression.
            parents = [
                clauses[x]
                for x in clause.governs
                if x in meanings and meanings[x].kind == "condition"
            ]
            for parent in parents:
                if not any(
                    _contains(expr, meaning.assertion)
                    for _, expr in _expressions(meanings[parent.clause_id])
                ):
                    _issue(
                        report,
                        "nested_composition",
                        "governing predicate is absent from its parent's assertion/applicability: "
                        + parent.clause_id,
                        clause_id=cid,
                    )
        if meaning.kind == "exhaustive":
            signed_routes = {
                (next(iter(affected_targets(catalog, root))), clauses[root].kind == "negative")
                for root, value in meanings.items()
                if root in clauses
                and value.kind == "decision"
                and cid in governing_clauses(catalog, root)
                and len(affected_targets(catalog, root)) == 1
            }
            if len(signed_routes) != 1:
                _issue(
                    report,
                    "exhaustive_target",
                    "source closure must govern routes for exactly one signed target",
                    clause_id=cid,
                )
            if any(
                value.kind == "decision"
                and clauses[root].kind == "discretion"
                and cid in governing_clauses(catalog, root)
                for root, value in meanings.items()
                if root in clauses
            ):
                _issue(
                    report,
                    "exhaustive_force",
                    "discretionary alternatives cannot establish exhaustive sufficient routes",
                    clause_id=cid,
                )
        for field, expression in _expressions(meaning):
            used = refs(expression)
            referenced |= used
            for sid in sorted(used - symbols.keys()):
                _issue(
                    report,
                    "missing_primitive",
                    "executable reference has no factual declaration",
                    clause_id=cid,
                    symbol_id=sid,
                )
            if used & protected:
                _issue(
                    report,
                    "decision_in_guard",
                    "factual expressions cannot reference source decision outputs",
                    clause_id=cid,
                )
            if used <= symbols.keys() and not used & protected:
                try:
                    _units(expression, symbols)
                    validate_claim(module, Expr.boolean(True), expression)
                except ValueError as error:
                    _issue(report, "expression_type", field + ": " + str(error), clause_id=cid)
    for sid in sorted(predicates.keys() - referenced):
        _issue(
            report,
            "surplus_primitive",
            "unused declaration is retained in the proposal but is not an observation",
            symbol_id=sid,
            severity="warning",
        )
    # Collect all independent cycles, without an unbounded recursive walk.
    for sid, meaning in sorted(definitions.items()):
        seen, pending = set(), set(refs(meaning.expression))
        while pending:
            node = min(pending)
            pending.remove(node)
            if node == sid:
                _issue(
                    report,
                    "definition_cycle",
                    "global factual definitions must be acyclic",
                    clause_id=meaning.clause_id,
                    symbol_id=sid,
                )
                break
            if node in seen:
                continue
            seen.add(node)
            if node in definitions:
                pending |= refs(definitions[node].expression) - seen
    for cid, clause in sorted(clauses.items()):
        seen, pending = set(), set(clause.governs)
        while pending:
            node = min(pending)
            pending.remove(node)
            if node == cid:
                _issue(
                    report,
                    "governance_cycle",
                    "cyclic governance needs an explicit supported acyclic meaning",
                    clause_id=cid,
                )
                break
            if node not in seen:
                seen.add(node)
                pending |= set(clauses[node].governs) - seen
    report["checks"].append({"name": "all_static_program_checks", "status": "completed"})
    return report


def _lower_program(policy_text, catalog, program):
    public, goal = _source_context(policy_text, catalog)
    targets = source_targets(catalog)
    clause_targets = {cid: sid for sid, row in targets.items() for cid in row["clause_ids"]}
    converted = []
    for meaning in program.clauses:
        raw = meaning.model_dump(mode="json")
        clause = next(c for c in catalog.clauses if c.clause_id == meaning.clause_id)
        if meaning.kind == "decision":
            raw["target_symbol_id"] = clause_targets[meaning.clause_id]
        elif (
            meaning.kind == "condition"
            and clause.kind == "necessary"
            and not clause.governs
            and clause.subject
        ):
            raw["target_symbol_id"] = clause_targets[meaning.clause_id]
        elif meaning.kind == "exhaustive":
            covered = affected_targets(catalog, meaning.clause_id)
            if len(covered) != 1:
                raise ValueError(
                    "exhaustive clause must govern exactly one source target: " + meaning.clause_id
                )
            raw["target_symbol_id"] = next(iter(covered))
        elif meaning.kind == "context":
            raw.update(
                kind="excluded", basis="structural" if clause.kind == "structural" else "background"
            )
        elif meaning.kind == "unsupported":
            raw.pop("scope")
        converted.append(raw)
    plan = ClausePlan(
        catalog_sha256=fingerprint(catalog),
        goal=goal,
        predicates=program.predicates,
        clauses=converted,
        alignment=program.interpretation,
    )
    _, goal, policy = compile_clause_plan(
        public, catalog, plan, allow_surplus_predicates=True, allow_procedure_conditions=True
    )
    return public, goal, policy


def compile_program(policy_text, catalog, response):
    catalog = validate_catalog(policy_text, catalog)
    program = _parse(SourceProgram, response, _report("source_program"))
    program, goal, policy, serialized_report = _compiled_program(
        policy_text, catalog.model_dump_json(), program.model_dump_json()
    )
    # The cached compiler output is frozen. Reports are returned as independent
    # values so a caller cannot change later preflights or another question.
    return program, goal, policy, json.loads(serialized_report)


@lru_cache(maxsize=64)
def _compiled_program(policy_text, catalog_json, program_json):
    """Compile once per exact immutable document proposal in this process.

    This caches deterministic compiler work, never model calls/attempts or
    question-dependent relevance. Complete source/catalog/program bytes form
    the key; no labels, IDs, outcomes or semantic similarity participate.
    """
    catalog = SourceCatalog.model_validate_json(catalog_json)
    program = SourceProgram.model_validate_json(program_json)
    original_sha256 = fingerprint(catalog)
    try:
        catalog, review = effective_catalog(policy_text, catalog, program)
    except PreflightFailure as error:
        report = _audit_program(policy_text, catalog, program)
        for issue in error.report["issues"]:
            if issue not in report["issues"]:
                report["issues"].append(issue)
        report["valid"] = False
        report["checks"].extend(
            [
                {"name": "catalog_revision", "status": "failed"},
                {"name": "checked_kernel_lowering", "status": "blocked_by_structural_errors"},
            ]
        )
        raise PreflightFailure(report) from error
    report = _audit_program(policy_text, catalog, program, original_catalog_sha256=original_sha256)
    report["catalog_review"] = review
    if not report["valid"]:
        report["checks"].append(
            {"name": "checked_kernel_lowering", "status": "blocked_by_structural_errors"}
        )
        raise PreflightFailure(report)
    try:
        public, goal, policy = _lower_program(policy_text, catalog, program)
    except (ValueError, KeyError) as error:
        _issue(report, "checked_kernel_contract", error)
        raise PreflightFailure(report) from error
    report["checks"].append({"name": "checked_kernel_lowering", "status": "completed"})
    return program, goal, policy, json.dumps(report, ensure_ascii=False, sort_keys=True)


def _audit_binding(public, catalog, program, response, answer_mode):
    report = _report("question_binding")
    binding = _parse(QuestionBinding, response, report)
    if binding.program_sha256 != fingerprint(program):
        _issue(report, "program_binding", "question must bind the exact admitted source program")
    try:
        goal = construct_service.validate_response(
            "goal", public, binding.goal.model_dump(mode="json"), answer_mode=answer_mode
        )
    except ValueError as error:
        _issue(report, "question_goal", error)
        goal = binding.goal
    targets = source_targets(catalog)
    links = {link.source_target_id: link for link in binding.links}
    if len(links) != len(binding.links):
        _issue(report, "duplicate_target_link", "each source target needs exactly one disposition")
    for sid in sorted(targets.keys() - links.keys()):
        _issue(report, "missing_target_link", "every source target must be reviewed: " + sid)
    for sid in sorted(links.keys() - targets.keys()):
        _issue(report, "unknown_target_link", "link names no derived source target: " + sid)
    questions = {t.symbol_id: t for t in goal.contract.targets}
    source_ids = (
        set(targets)
        | {p.symbol.symbol_id for p in program.predicates}
        | {m.symbol.symbol_id for m in program.clauses if m.kind == "definition"}
    )
    if source_ids & refs(goal.query):
        _issue(
            report,
            "question_symbol_collision",
            "question symbols must be separate from the shared source vocabulary",
        )
    for sid, link in sorted(links.items()):
        if sid not in targets:
            continue
        for citation in link.question_evidence:
            try:
                citation.check(public.question)
            except ValueError as error:
                _issue(report, "question_evidence", error, symbol_id=sid)
        source = targets[sid]["target"]
        if link.disposition == "mapped":
            if link.exclusion_basis is not None or link.question_symbol_id not in questions:
                _issue(
                    report,
                    "target_mapping",
                    "mapped targets need a bound question symbol and no exclusion",
                    symbol_id=sid,
                )
                continue
            target = questions[link.question_symbol_id]
            if source.level != target.level and {source.level, target.level} != {
                "application",
                "permission",
            }:
                _issue(
                    report,
                    "decision_facet",
                    "source and question decision levels cannot be bridged",
                    symbol_id=sid,
                )
        else:
            if link.question_symbol_id is not None:
                _issue(
                    report,
                    "unmapped_target",
                    "excluded/unresolved links cannot rebind a question symbol",
                    symbol_id=sid,
                )
            if link.disposition == "excluded":
                if link.exclusion_basis is None:
                    _issue(
                        report,
                        "exclusion_boundary",
                        "exclusion needs actor/action/object/decision-facet evidence",
                        symbol_id=sid,
                    )
                else:
                    field = (
                        "level"
                        if link.exclusion_basis == "decision_facet"
                        else link.exclusion_basis
                    )
                    for target in questions.values():
                        equal = _normalized(getattr(source, field)) == _normalized(
                            getattr(target, field)
                        )
                        if field == "level" and {source.level, target.level} <= {
                            "application",
                            "permission",
                        }:
                            equal = True
                        if equal:
                            _issue(
                                report,
                                "unsupported_exclusion",
                                "claimed boundary is identical to a question target",
                                symbol_id=sid,
                            )
            elif link.exclusion_basis is not None:
                _issue(
                    report,
                    "unresolved_boundary",
                    "uncertain relevance cannot assert a definite exclusion",
                    symbol_id=sid,
                )
    for field in ("actor", "object"):
        instantiations = defaultdict(set)
        for sid, link in links.items():
            if (
                sid in targets
                and link.disposition == "mapped"
                and link.question_symbol_id in questions
            ):
                instantiations[_normalized(getattr(targets[sid]["target"], field))].add(
                    _normalized(getattr(questions[link.question_symbol_id], field))
                )
        if any(len(values) > 1 for values in instantiations.values()):
            _issue(
                report,
                "multiple_source_instances",
                "One shared source "
                + field
                + " cannot instantiate multiple question entities with a single factual vocabulary. Use unresolved relevance and a goal unsupported-semantics diagnostic for this unsupported multi-instance query.",
            )
    report["checks"].append({"name": "all_static_binding_checks", "status": "completed"})
    if not report["valid"]:
        raise PreflightFailure(report)
    return binding, goal, report


def _unused_reasons(policy_text, catalog, reason):
    return {u["unit_id"]: reason for u in source_units(policy_text)}


def compile_binding(public, document, response, *, answer_mode="conditional"):
    """Retain the complete supported theory; only observations are sliced."""
    catalog = validate_catalog(public.policy_text, document["catalog"])
    program, source_goal, source_policy, program_report = compile_program(
        public.policy_text, catalog, document["program"]
    )
    catalog, _ = effective_catalog(public.policy_text, catalog, program)
    if document.get("program_sha256") != fingerprint(program):
        raise ValueError("admitted document program hash changed")
    binding, goal, report = _audit_binding(public, catalog, program, response, answer_mode)
    links = {link.source_target_id: link for link in binding.links}
    query_targets = {t.symbol_id: identity(t) for t in goal.contract.targets}
    replacements = {
        sid: query_targets[link.question_symbol_id]
        for sid, link in links.items()
        if link.disposition == "mapped"
    }

    def rebound(item):
        return item.model_copy(
            update={"target": replacements.get(item.target.symbol_id, item.target)}
        )

    routes = tuple(rebound(r) for r in source_policy.routes)
    requirements = tuple(rebound(r) for r in source_policy.requirements)
    coverage = tuple(rebound(r) for r in source_policy.exhaustive)
    heads = {r.target.symbol_id for r in (*routes, *requirements, *coverage)}
    source_symbols = {s.symbol_id: s for s in source_goal.symbols}
    extra_targets = tuple(
        row["target"]
        for sid, row in source_targets(catalog).items()
        if sid not in replacements and sid in heads
    )
    symbols = (*source_policy.symbols, *(source_symbols[t.symbol_id] for t in extra_targets))
    relevant_gaps, gap_ledger = [], []
    meanings = {m.clause_id: m for m in program.clauses}
    for gap in source_policy.gaps:
        cid = gap.gap_id.removeprefix("gap_")
        meaning = meanings[cid]
        affected = affected_targets(catalog, cid)
        unknown = meaning.scope == "unknown" or any(
            links[sid].disposition == "unresolved" for sid in affected
        )
        relevant = unknown or any(sid in replacements for sid in affected)
        if relevant:
            relevant_gaps.append(gap)
        gap_ledger.append(
            {
                "clause_id": cid,
                "source_unit_ids": list(
                    next(c.unit_ids for c in catalog.clauses if c.clause_id == cid)
                ),
                "scope": meaning.scope,
                "affected_source_targets": sorted(affected),
                "query_relevant": relevant,
                "unknown_relevance": unknown,
            }
        )
    policy = source_policy.model_copy(
        update={
            "routes": routes,
            "requirements": requirements,
            "exhaustive": coverage,
            "symbols": tuple(symbols),
            "targets": extra_targets,
            "gaps": tuple(relevant_gaps),
        }
    )
    policy = policy.model_copy(
        update={
            "units": derive_inventory(
                public,
                policy,
                _unused_reasons(
                    public.policy_text,
                    catalog,
                    "Retained source program; this unit has no executable binding in the bound theory. See the immutable question dependency ledger.",
                ),
            )
        }
    )
    try:
        policy = construct_service.validate_response(
            "policy",
            public,
            policy.model_dump(mode="json"),
            goal,
            answer_mode=answer_mode,
            output_symbols=refs(goal.query),
        )
        lowered = lower_constructs(public, goal, policy, output_symbols=refs(goal.query))
        compiled = compile_routes(public, goal, lowered.theory)
    except (ValueError, KeyError) as error:
        _issue(report, "checked_kernel_contract", error)
        raise PreflightFailure(report) from error
    # Each formal rule has one signed output and a factual guard. A component
    # with only one forcing polarity has an extension for every input valuation.
    # Observe all guards of components with both polarities, even if unrelated
    # to this query, so slicing cannot hide a scenario-dependent contradiction.
    by_head = defaultdict(lambda: {"positive": [], "negative": []})
    for support in compiled.supports:
        expression = support["head"]
        if expression.op.value == "ref":
            sid, polarity = expression.symbol_id, "positive"
        elif expression.op.value == "not" and expression.arg.op.value == "ref":
            sid, polarity = expression.arg.symbol_id, "negative"
        else:
            raise ValueError("source program supports must have a single signed decision head")
        by_head[sid][polarity].append(support["condition"])
    query_heads = refs(goal.query)
    consistency_heads = {sid for sid, signs in by_head.items() if all(signs.values())}
    needed = set()
    for sid in query_heads | consistency_heads:
        for conditions in by_head[sid].values():
            for expression in conditions:
                needed |= refs(expression)
    for gap, lowered_gap in zip(relevant_gaps, lowered.theory.gaps, strict=True):
        if gap.applies_when is not None:
            # Expanded scopes, rather than a computed definition card.
            needed |= refs(lowered_gap.applies_when)
    primitive_ids = {card["symbol_id"] for card in lowered.primitive_facts}
    if not needed <= primitive_ids:
        raise ValueError("dependency closure contains a non-observable input")
    active_roots = {
        cid
        for cid, m in meanings.items()
        if m.kind in {"decision", "condition", "exhaustive"}
        and affected_targets(catalog, cid) & replacements.keys()
    }
    active_clauses = set(active_roots)
    for cid in sorted(active_roots):
        active_clauses |= governing_clauses(catalog, cid)
    active_definitions = {d.symbol_id: d for d in source_policy.definitions}
    pending = {
        sid for cid in active_clauses for _, e in _expressions(meanings[cid]) for sid in refs(e)
    }
    seen = set()
    while pending:
        sid = min(pending)
        pending.remove(sid)
        if sid in seen:
            continue
        seen.add(sid)
        if sid in active_definitions:
            definition = active_definitions[sid]
            active_clauses.add(definition.definition_id.removeprefix("def_"))
            pending |= refs(definition.expression) - seen
    report["checks"].append({"name": "checked_kernel_lowering", "status": "completed"})
    ledger = {
        "program_sha256": fingerprint(program),
        "binding_sha256": fingerprint(binding),
        "source_preflight": program_report,
        "binding_preflight": report,
        "target_bindings": [
            {
                "source": source_targets(catalog)[sid]["target"].model_dump(mode="json"),
                "question": query_targets[link.question_symbol_id].model_dump(mode="json"),
                "source_unit_ids": list(source_targets(catalog)[sid]["unit_ids"]),
                "question_evidence": [c.model_dump(mode="json") for c in link.question_evidence],
            }
            for sid, link in sorted(links.items())
            if link.disposition == "mapped"
        ],
        "query_clause_ids": sorted(active_clauses),
        "observation_symbols": sorted(needed),
        "all_primitive_symbols": sorted(primitive_ids),
        "consistency_target_ids": sorted(consistency_heads - query_heads),
        "executable_rules_retained": len(compiled.theory.rules),
        "gap_relevance": gap_ledger,
        "unresolved_source_targets": sorted(
            sid for sid, link in links.items() if link.disposition == "unresolved"
        ),
        "query_has_source_support": bool(
            query_heads & {r.target.symbol_id for r in (*routes, *requirements)}
        ),
    }
    return binding, goal, policy, ledger
