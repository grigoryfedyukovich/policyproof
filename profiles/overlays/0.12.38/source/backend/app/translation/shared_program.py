"""Project one proposed source program into independent T/P/Q solver cases.

Raw replies are never edited. Citation/review metadata is checked after literal
execution. Optional route completion is an explicitly separate hypothesis.
"""

from __future__ import annotations

import copy
from collections import Counter

from pydantic import Field

from app.dsl.ast import Expr
from app.translation.decision import Citation, InputCitation, Record, fingerprint
from app.translation.formula_models import FormulaRule, FormulaSymbol
from app.translation.proof_refinement import grounding_diagnostics
from app.translation.sat_diagnostics import boolean, conjunction, implies, local_slice, probe, refs


class ContextObservation(Record):
    assertion: Expr
    evidence: tuple[InputCitation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class SharedCaseBinding(Record):
    id: str = Field(min_length=1)
    query: Expr
    observations: tuple[ContextObservation, ...] = ()
    question_evidence: tuple[Citation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)
    uncertainties: tuple[str, ...] = ()


class RouteCompletion(Record):
    symbol_id: str = Field(min_length=1)
    route_rule_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence: tuple[Citation, ...] = Field(min_length=1)


class SharedProgramReply(Record):
    declarations: tuple[FormulaSymbol, ...] = Field(min_length=1)
    rules: tuple[FormulaRule, ...] = ()
    outputs: tuple[str, ...] = ()
    cases: tuple[SharedCaseBinding, ...] = Field(min_length=1)
    completions: tuple[RouteCompletion, ...] = ()
    interpretation: str = Field(min_length=1)
    uncertainties: tuple[str, ...] = ()


class CoreRule(Record):
    rule_id: str = Field(min_length=1)
    assertion: Expr


class CoreTheory(Record):
    declarations: tuple[FormulaSymbol, ...] = Field(min_length=1)
    rules: tuple[CoreRule, ...] = ()
    outputs: tuple[str, ...] = ()


class CoreObservation(Record):
    assertion: Expr


class CoreCase(Record):
    id: str = Field(min_length=1)
    query: Expr
    observations: tuple[CoreObservation, ...] = ()


def _records(value, name):
    if not isinstance(value, (list, tuple)) or any(not isinstance(x, dict) for x in value):
        raise ValueError(name + " must be a list of objects")
    return value


def theory_core(raw):
    rules = _records(raw.get("rules", []), "rules")
    declarations = _records(raw.get("declarations"), "declarations")
    return CoreTheory.model_validate(
        {
            "declarations": [
                {
                    "symbol_id": d.get("symbol_id"),
                    "sort": d.get("sort", "Bool"),
                    "role": d.get("role")
                    if d.get("role") in {"fact", "derived", "decision"}
                    else "fact",
                    "description": _text(
                        d.get("description"),
                        _text(d.get("symbol_id"), "Meaning metadata unavailable"),
                    ),
                }
                for d in declarations
            ],
            "rules": [{k: r[k] for k in ("rule_id", "assertion")} for r in rules],
            "outputs": raw.get("outputs", []),
        }
    )


def _case_core(raw):
    observations = _records(raw.get("observations", []), "observations")
    return CoreCase.model_validate(
        {
            "id": raw["id"],
            "query": raw["query"],
            "observations": [{"assertion": o["assertion"]} for o in observations],
        }
    )


def _text(value, default):
    return value if isinstance(value, str) and value else default


def _strings(value):
    return (
        value if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value) else []
    )


def project(theory, binding, raw):
    outputs = sorted(
        set(theory.outputs)
        | {d.symbol_id for d in theory.declarations if d.role in {"derived", "decision"}}
    )
    return {
        "declarations": [d.model_dump(mode="json") for d in theory.declarations],
        "rules": [r.model_dump(mode="json") for r in theory.rules],
        "outputs": outputs,
        "premise": conjunction(o.assertion.model_dump(mode="json") for o in binding.observations),
        "query": binding.query.model_dump(mode="json"),
        "interpretation": _text(
            raw.get("interpretation"), "Meaning metadata unavailable; inspect original reply"
        ),
        "uncertainties": list(_strings(raw.get("uncertainties", []))),
    }


def diagnose(formula):
    global_result = probe(formula)
    sliced = local_slice(formula)
    local_result = probe(sliced)
    chosen = global_result if global_result["answer"] in {"yes", "no"} else local_result
    return {
        "status": "PROVISIONAL"
        if chosen["answer"] in {"yes", "no"}
        else "ERROR"
        if global_result["status"] == "ERROR"
        else "ABSTAIN",
        "answer": chosen["answer"],
        "basis": "global" if chosen is global_result else "query_component",
        "global": global_result,
        "query_component": local_result,
        "grounding": grounding_diagnostics(formula),
    }


def _positive_refs(node, positive=True):
    if node["op"] == "ref":
        return {node["symbol_id"]} if positive else set()
    if node["op"] == "not":
        return _positive_refs(node["arg"], not positive)
    if node["op"] == "implies":
        return _positive_refs(node["antecedent"], not positive) | _positive_refs(
            node["consequent"], positive
        )
    if node["op"] in {"and", "or"}:
        return set().union(*(_positive_refs(x, positive) for x in node["args"]))
    # An equality/other constraint may define a Boolean head in either polarity.
    return refs(node)


def complete_routes(theory, raw, policy_text):
    """Add H=>OR(bodies) only for explicitly proposed positive-route closure.

    Necessary-only rules never become grants. Missing/unmodeled heads never
    become false. The full-source exhaustiveness claim remains an assumption.
    """
    additions, applied, rejected = [], [], []
    declarations = {d.symbol_id: d for d in theory.declarations}
    routes = {}
    possible_positive_rules = {}
    for rule in theory.rules:
        a = rule.assertion.model_dump(mode="json")
        for sid in _positive_refs(a):
            possible_positive_rules.setdefault(sid, set()).add(rule.rule_id)
        if a["op"] == "ref":
            routes.setdefault(a["symbol_id"], {})[rule.rule_id] = boolean(True)
        elif a["op"] == "implies" and a["consequent"]["op"] == "ref":
            routes.setdefault(a["consequent"]["symbol_id"], {})[rule.rule_id] = a["antecedent"]
    values = raw.get("completions", [])
    if not isinstance(values, (list, tuple)):
        return [], [], [{"error": "completions must be a list"}]
    counts = Counter(
        x.get("symbol_id")
        for x in values
        if isinstance(x, dict) and isinstance(x.get("symbol_id"), str)
    )
    for value in values:
        try:
            proposal = RouteCompletion.model_validate(value)
            sid = proposal.symbol_id
            decl = declarations.get(sid)
            if counts[sid] != 1:
                raise ValueError("Duplicate completion target")
            if decl is None or decl.sort != "Bool" or decl.role not in {"decision", "derived"}:
                raise ValueError(
                    "Completion target must be a declared Boolean decision/derived symbol"
                )
            known = routes.get(sid, {})
            if possible_positive_rules.get(sid, set()) != set(known):
                raise ValueError(
                    "A possible positive defining rule is not a supported simple route; keep literal encoding"
                )
            if (
                not known
                or set(proposal.route_rule_ids) != set(known)
                or len(proposal.route_rule_ids) != len(known)
            ):
                raise ValueError(
                    "Name every positive defining route for this head; no detached/necessary-only completion"
                )
            if any(sid in refs(body) for body in known.values()):
                raise ValueError("Self-referential route cannot justify this completion")
            for cite in proposal.evidence:
                cite.check(policy_text)
            rid = "assumed_routes:" + sid
            if any(r.rule_id == rid for r in theory.rules):
                raise ValueError("Completion rule ID collides with a literal rule")
            additions.append(
                {
                    "rule_id": rid,
                    "assertion": implies(
                        {"op": "ref", "symbol_id": sid}, {"op": "or", "args": list(known.values())}
                    ),
                }
            )
            applied.append(
                proposal.model_dump(mode="json")
                | {
                    "added_rule_id": rid,
                    "assumption": "The listed positive routes exhaust this source-defined decision; not a source-faithfulness certificate",
                }
            )
        except (KeyError, TypeError, ValueError) as error:
            rejected.append({"proposal": value, "error": str(error)})
    return additions, applied, rejected


def _citations(value, texts, source, label, allowed=None):
    warnings = []
    if not isinstance(value, (list, tuple)) or not value:
        return [label + ": missing exact evidence"]
    for raw in value:
        try:
            cite = (
                InputCitation.model_validate(raw)
                if source is None
                else Citation.model_validate(raw)
            )
            actual = cite.source if source is None else source
            if allowed is not None and actual not in allowed:
                raise ValueError("observation evidence must come from question or scenario")
            cite.check(texts[actual])
        except (KeyError, TypeError, ValueError) as error:
            warnings.append(label + ": " + str(error))
    return warnings


def execute_program(policy_text, cases, raw):
    """Execute the shared core and each usable binding, then check metadata.

    A malformed binding affects that case only. Shared executable syntax errors
    affect the policy's cases. Citation/completion/review metadata never prevents
    literal SAT. Missing or duplicate case IDs become explicit execution errors.
    """
    results = []
    if not isinstance(raw, dict):
        error = (
            "SharedProgramReply must be an object; the original malformed first reply is preserved"
        )
        return {
            "items": [
                {"id": c["id"], "status": "ERROR", "answer": "abstain", "error": error}
                for c in cases
            ],
            "shared_core_error": error,
            "full_reply_schema_valid": False,
        }
    try:
        theory = theory_core(raw)
    except (KeyError, TypeError, ValueError) as error:
        return {
            "items": [
                {"id": c["id"], "status": "ERROR", "answer": "abstain", "error": str(error)}
                for c in cases
            ],
            "shared_core_error": str(error),
            "full_reply_schema_valid": False,
        }
    bindings = raw.get("cases", [])
    binding_error = None
    if not isinstance(bindings, (list, tuple)):
        bindings = []
        binding_error = "cases must be a list"
    ids = Counter(
        b.get("id") for b in bindings if isinstance(b, dict) and isinstance(b.get("id"), str)
    )
    index = {b["id"]: b for b in bindings if isinstance(b, dict) and isinstance(b.get("id"), str)}
    formulas = {}
    for case in cases:
        item = case["id"]
        try:
            if ids[item] != 1:
                raise ValueError("Exactly one binding is required for this case")
            binding = _case_core(index[item])
            formula = project(theory, binding, index[item])
            formulas[item] = formula
            # Literal SAT precedes completion and source/observation citations.
            results.append({"id": item, **diagnose(formula), "literal_formula": formula})
        except (KeyError, TypeError, ValueError) as error:
            results.append(
                {"id": item, "status": "ERROR", "answer": "abstain", "error": str(error)}
            )
    additions, applied, rejected = complete_routes(theory, raw, policy_text)
    texts = {"policy_text": policy_text}
    source_warnings = []
    for declaration in raw.get("declarations", []):
        if (
            not isinstance(declaration.get("description"), str)
            or not declaration["description"].strip()
        ):
            source_warnings.append(
                "Declaration meaning metadata missing or unusable: "
                + str(declaration.get("symbol_id"))
            )
        if declaration.get("role", "fact") not in {"fact", "derived", "decision"}:
            source_warnings.append(
                "Declaration role metadata unusable; no role meaning certified: "
                + str(declaration.get("symbol_id"))
            )
    for rule in raw.get("rules", []):
        source_warnings += _citations(
            rule.get("evidence"), texts, "policy_text", "rule " + rule["rule_id"]
        )
    expected = {c["id"] for c in cases}
    if (
        set(ids) != expected
        or any(n != 1 for n in ids.values())
        or any(not isinstance(b, dict) for b in bindings)
    ):
        source_warnings.append("Case bindings differ from the exact requested cohort")
    if binding_error:
        source_warnings.append(binding_error)
    if not isinstance(raw.get("interpretation"), str) or not raw["interpretation"].strip():
        source_warnings.append("Shared interpretation metadata missing")
    for case, result in zip(cases, results, strict=True):
        item = case["id"]
        if item not in formulas:
            result["route_completed"] = {
                "status": "ERROR",
                "answer": "abstain",
                "error": result["error"],
            }
            continue
        formula = formulas[item]
        augmented = copy.deepcopy(formula)
        augmented["rules"] += additions
        result["route_completed"] = diagnose(augmented) | {
            "formula": augmented,
            "assumptions": applied,
        }
        warnings = list(source_warnings)
        values = {**texts, "question": case["question"], "scenario": case["scenario"]}
        binding = index[item]
        warnings += _citations(binding.get("question_evidence"), values, "question", "question")
        for n, obs in enumerate(binding.get("observations", [])):
            warnings += _citations(
                obs.get("evidence"), values, None, "observation " + str(n), {"question", "scenario"}
            )
            if refs(obs["assertion"]) & set(formula["outputs"]):
                warnings.append("Observation asserts a derived/decision output")
        if result["grounding"]["query_symbols_absent_from_source_rules"]:
            warnings.append(
                "Question has symbols absent from the source theory; construct a supported route"
            )
        if result["grounding"]["unused_observation_symbols"]:
            warnings.append("Some observations do not touch the query component")
        if result["grounding"]["omitted_rule_ids"]:
            warnings.append(
                "Query-component prediction omits disconnected source rules; not a whole-policy proof"
            )
        result["warnings"] = warnings
        result["observation_evidence"] = [
            obs.get("evidence", []) for obs in binding.get("observations", [])
        ]
        result["question_evidence"] = binding.get("question_evidence", [])
    try:
        SharedProgramReply.model_validate(raw)
        full_error = None
    except ValueError as error:
        full_error = str(error)
    return {
        "items": results,
        "shared_core": theory.model_dump(mode="json"),
        "shared_core_sha256": fingerprint(theory),
        "source_warnings": source_warnings,
        "completion_assumptions": applied,
        "rejected_completion_proposals": rejected,
        "full_reply_schema_valid": full_error is None,
        "full_reply_schema_error": full_error,
        "qualification": "Proposed English interpretation. Literal and route-completed hypotheses are separate; no automatic promotion",
    }
