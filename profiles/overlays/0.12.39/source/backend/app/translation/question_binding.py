"""Compile signed question targets, then diagnose their proposed meanings.

The shared source theory is inherited unchanged. Optional source definitions
are additive. English interpretation stays fallible: SAT comparisons check the
formal bindings, never certify that either binding means the English question.
"""

from __future__ import annotations

import copy
from collections import Counter
from fractions import Fraction
from typing import Literal

from pydantic import Field, model_validator

from app.dsl.ast import Expr
from app.translation.decision import Citation, InputCitation, Record
from app.translation.formula_models import FormulaRule, FormulaSymbol
from app.translation.sat_diagnostics import conjunction, evaluate, negate, probe, refs
from app.translation.shared_program import ContextObservation, diagnose, theory_core

Sign = Literal["positive", "negative"]


class Meaning(Record):
    actor: str = Field(min_length=1)
    action: str = Field(min_length=1)
    object: str = Field(min_length=1)
    modality: Literal[
        "fact",
        "permission",
        "obligation",
        "prohibition",
        "eligibility",
        "procedure",
        "quantity",
        "identity",
    ]
    stage: str = Field(min_length=1)
    time: str = Field(min_length=1)
    scope: tuple[str, ...]


class IntentAtom(Record):
    atom_id: str = Field(min_length=1)
    meaning: Meaning


class IntentComparison(Record):
    comparison_id: str = Field(min_length=1)
    relation: Literal["eq", "ne", "lt", "le", "gt", "ge"]
    domain: Literal["truth", "quantity", "entity"]
    unit: str | None = None
    left: Meaning
    right: Meaning


class TargetNode(Record):
    kind: Literal["atom", "compare", "all", "any", "if"]
    sign: Sign
    atom_id: str | None = None
    comparison_id: str | None = None
    args: tuple[TargetNode, ...] = ()
    antecedent: TargetNode | None = None
    consequent: TargetNode | None = None

    @model_validator(mode="after")
    def shape(self):
        used = {
            "atom_id": bool(self.atom_id),
            "comparison_id": bool(self.comparison_id),
            "args": bool(self.args),
            "antecedent": self.antecedent is not None,
            "consequent": self.consequent is not None,
        }
        expected = {
            "atom": {"atom_id"},
            "compare": {"comparison_id"},
            "all": {"args"},
            "any": {"args"},
            "if": {"antecedent", "consequent"},
        }[self.kind]
        if {k for k, v in used.items() if v} != expected:
            raise ValueError("Target node must provide exactly its kind's operands")
        return self


class QuestionIntent(Record):
    statement: str = Field(min_length=1)
    target: TargetNode
    atoms: tuple[IntentAtom, ...] = ()
    comparisons: tuple[IntentComparison, ...] = ()
    question_evidence: tuple[Citation, ...] = Field(min_length=1)


class AtomBinding(Record):
    atom_id: str = Field(min_length=1)
    symbol_id: str = Field(min_length=1)
    # Positive means symbol=true expresses the intent's POSITIVE proposition.
    # Negative means symbol=true expresses its negation. Question sign is
    # independently compiled by TargetNode, including double negation.
    symbol_sign: Sign
    meaning: Meaning
    evidence: tuple[InputCitation, ...] = Field(min_length=1)
    explanation: str = Field(min_length=1)


class TermBinding(Record):
    expression: Expr
    meaning: Meaning
    evidence: tuple[InputCitation, ...] = Field(min_length=1)
    explanation: str = Field(min_length=1)


class ComparisonBinding(Record):
    comparison_id: str = Field(min_length=1)
    left: TermBinding
    right: TermBinding


class QuestionCaseBinding(Record):
    id: str = Field(min_length=1)
    intent: QuestionIntent
    atoms: tuple[AtomBinding, ...] = ()
    comparisons: tuple[ComparisonBinding, ...] = ()
    observations: tuple[ContextObservation, ...] = ()
    disposition: Literal["bind", "abstain"]
    explanation: str = Field(min_length=1)
    uncertainties: tuple[str, ...] = ()


class BindingSymbol(FormulaSymbol):
    # Numeric dimensions are executable checks. "entity:authority" denotes a
    # nominal identity domain encoded with integers; arithmetic is forbidden.
    unit: str | None = None

    @model_validator(mode="after")
    def dimension(self):
        if self.sort == "Bool" and self.unit is not None:
            raise ValueError("Boolean declarations do not have numeric units")
        if self.sort != "Bool" and not self.unit:
            raise ValueError("Numeric/identity additions require explicit units")
        if (
            self.unit
            and self.unit.startswith("entity:")
            and (self.sort != "Int" or not self.unit[len("entity:") :])
        ):
            raise ValueError("Nominal identities require Int codes and a named domain")
        return self


class QuestionBindingReply(Record):
    added_declarations: tuple[BindingSymbol, ...] = ()
    added_rules: tuple[FormulaRule, ...] = ()
    inherited_numeric_units: dict[str, str] = Field(default_factory=dict)
    cases: tuple[QuestionCaseBinding, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)
    uncertainties: tuple[str, ...] = ()


def records(value, label):
    if not isinstance(value, (list, tuple)) or any(not isinstance(v, dict) for v in value):
        raise ValueError(label + " must be a list of objects")
    return value


def index_unique(value, key, label):
    values = records(value, label)
    identifiers = [v.get(key) for v in values]
    if any(not isinstance(i, str) or not i for i in identifiers) or len(identifiers) != len(
        set(identifiers)
    ):
        raise ValueError(label + " needs unique nonempty IDs")
    return dict(zip(identifiers, values, strict=True))


def extend_program(program, raw):
    """Read executable fields independently of citation/meaning metadata."""
    base = theory_core(program)
    declarations = records(raw.get("added_declarations", []), "added_declarations")
    rules = records(raw.get("added_rules", []), "added_rules")
    base_ids = {d.symbol_id for d in base.declarations}
    new_ids = [d.get("symbol_id") for d in declarations]
    if (
        any(not isinstance(i, str) for i in new_ids)
        or len(set(new_ids)) != len(new_ids)
        or base_ids & set(new_ids)
    ):
        raise ValueError("Additions cannot redeclare or change inherited symbols")
    rule_ids = [r.get("rule_id") for r in rules]
    if (
        any(not isinstance(i, str) for i in rule_ids)
        or len(set(rule_ids)) != len(rule_ids)
        or {r.rule_id for r in base.rules} & set(rule_ids)
    ):
        raise ValueError("Additions cannot replace or duplicate inherited rules")
    extended = theory_core(
        {
            "declarations": [
                *[d.model_dump(mode="json") for d in base.declarations],
                *[
                    {**d, "role": d.get("role") if isinstance(d.get("role"), str) else None}
                    for d in declarations
                ],
            ],
            "rules": [*[r.model_dump(mode="json") for r in base.rules], *rules],
            "outputs": base.outputs,
        }
    )
    units = raw.get("inherited_numeric_units", {})
    if not isinstance(units, dict):
        units = {}
    units = {k: v for k, v in units.items() if k in base_ids and isinstance(v, str) and v}
    units = {**units, **{d["symbol_id"]: d.get("unit") for d in declarations}}
    return extended, units


def dimension(node, declarations, units):
    """Check physical/nominal dimensions separately from the kernel sorts."""
    op = node["op"]
    if op == "ref":
        d = declarations[node["symbol_id"]]
        if d.sort == "Bool":
            return "truth", None
        unit = units.get(d.symbol_id)
        if not isinstance(unit, str) or not unit:
            raise ValueError("Numeric terms require a stated source unit: " + d.symbol_id)
        if unit.startswith("entity:"):
            if d.sort != "Int" or not unit[len("entity:") :]:
                raise ValueError("An identity requires an Int code and a named entity domain")
            return "entity", unit[len("entity:") :]
        return "quantity", unit
    if op in {"int", "real"}:
        return "quantity", "scalar"
    if op == "bool":
        return "truth", None
    if op in {"and", "or", "not", "implies"}:
        children = (
            node.get("args", [])
            if op in {"and", "or"}
            else [node["arg"]]
            if op == "not"
            else [node["antecedent"], node["consequent"]]
        )
        if any(dimension(c, declarations, units)[0] != "truth" for c in children):
            raise ValueError("Logical term operands must be Boolean")
        return "truth", None
    if op in {"add", "sub", "mul", "div"}:
        children = node["args"] if op in {"add", "mul"} else [node["left"], node["right"]]
        dimensions = [dimension(c, declarations, units) for c in children]
        if any(k != "quantity" for k, _ in dimensions):
            raise ValueError("Nominal identities and Boolean terms cannot be arithmetic operands")
        meaningful = {u for _, u in dimensions if u != "scalar"}
        if len(meaningful) > 1:
            raise ValueError("Mixed units in a numeric term")
        if op == "mul" and sum(c["op"] not in {"int", "real"} for c in children) > 1:
            raise ValueError("Only literal scalar multiplication is supported")
        if op == "div":
            divisor = children[1]
            if divisor["op"] not in {"int", "real"} or evaluate(divisor, {}) == 0:
                raise ValueError("Division requires a nonzero literal scalar")
        return "quantity", next(iter(meaningful), "scalar")
    raise ValueError("A comparison operand must be a typed term, not an arbitrary Boolean query")


def compile_target(binding, theory, units):
    intent = binding["intent"]
    if not isinstance(intent, dict):
        raise ValueError("intent must be an object")
    target = TargetNode.model_validate(intent["target"])
    atoms = index_unique(intent.get("atoms", []), "atom_id", "intent atoms")
    comparisons = index_unique(intent.get("comparisons", []), "comparison_id", "intent comparisons")
    atom_bindings = index_unique(binding.get("atoms", []), "atom_id", "atom bindings")
    comparison_bindings = index_unique(
        binding.get("comparisons", []), "comparison_id", "comparison bindings"
    )
    declarations = {d.symbol_id: d for d in theory.declarations}
    used_atoms, used_comparisons = set(), set()

    def compile_node(n):
        if n.kind == "atom":
            if n.atom_id not in atoms:
                raise ValueError("Target atom lacks its independent intent entry")
            b = atom_bindings[n.atom_id]
            sid, sign = b["symbol_id"], b["symbol_sign"]
            if sign not in {"positive", "negative"} or declarations[sid].sort != "Bool":
                raise ValueError("An atom requires a Boolean symbol and explicit source sign")
            expression = {"op": "ref", "symbol_id": sid}
            if sign == "negative":
                expression = negate(expression)
            used_atoms.add(n.atom_id)
        elif n.kind == "compare":
            c = comparisons[n.comparison_id]
            b = comparison_bindings[n.comparison_id]
            relation, domain, unit = c["relation"], c["domain"], c.get("unit")
            if relation not in {"eq", "ne", "lt", "le", "gt", "ge"} or domain not in {
                "truth",
                "quantity",
                "entity",
            }:
                raise ValueError("Explicit comparison relation and domain required")
            left = Expr.model_validate(b["left"]["expression"]).model_dump(mode="json")
            right = Expr.model_validate(b["right"]["expression"]).model_dump(mode="json")
            dims = [dimension(t, declarations, units) for t in (left, right)]
            if domain == "truth":
                if (
                    relation not in {"eq", "ne"}
                    or any(k != "truth" for k, _ in dims)
                    or unit is not None
                ):
                    raise ValueError("Truth comparison requires two Boolean terms and eq/ne")
            elif domain == "entity":
                if (
                    relation not in {"eq", "ne"}
                    or not unit
                    or any(k != "entity" or u != unit for k, u in dims)
                ):
                    raise ValueError(
                        "Entity comparison requires two identity terms in the same named domain"
                    )
            elif not unit or any(k != "quantity" or u not in {unit, "scalar"} for k, u in dims):
                raise ValueError("Quantity comparison requires compatible explicit units")
            expression = {"op": relation, "left": left, "right": right}
            used_comparisons.add(n.comparison_id)
        elif n.kind in {"all", "any"}:
            expression = {
                "op": "and" if n.kind == "all" else "or",
                "args": [compile_node(c) for c in n.args],
            }
        else:
            expression = {
                "op": "implies",
                "antecedent": compile_node(n.antecedent),
                "consequent": compile_node(n.consequent),
            }
        return negate(expression) if n.sign == "negative" else expression

    query = compile_node(target)
    if not refs(query):
        raise ValueError(
            "Bind a source-defined nonconstant target; literal verdicts are not question bindings"
        )
    return query, {
        "used_atom_ids": sorted(used_atoms),
        "used_comparison_ids": sorted(used_comparisons),
        "unused_intent_atom_ids": sorted(atoms.keys() - used_atoms),
        "unused_intent_comparison_ids": sorted(comparisons.keys() - used_comparisons),
    }


def citation_warnings(value, texts, label, *, question=False, observations=False):
    warnings = []
    if not isinstance(value, (list, tuple)) or not value:
        return [label + ": missing exact evidence"]
    for v in value:
        try:
            cite = Citation.model_validate(v) if question else InputCitation.model_validate(v)
            source = "question" if question else cite.source
            if observations and source not in {"question", "scenario"}:
                raise ValueError("observations require question/scenario evidence")
            cite.check(texts[source])
        except (KeyError, TypeError, ValueError) as e:
            warnings.append(label + ": " + str(e))
    return warnings


def meaning_differences(intent, binding, label):
    try:
        a, b = Meaning.model_validate(intent), Meaning.model_validate(binding)
        return [
            {
                "binding": label,
                "field": k,
                "intent": getattr(a, k),
                "binding_meaning": getattr(b, k),
            }
            for k in Meaning.model_fields
            if getattr(a, k) != getattr(b, k)
        ]
    except (TypeError, ValueError) as e:
        return [{"binding": label, "error": "Meaning metadata unavailable: " + str(e)}]


def compare_queries(formula, inherited_query):
    comparison = {
        **formula,
        "query": {"op": "eq", "left": formula["query"], "right": inherited_query},
    }
    result = probe(comparison, support=False)
    finding = result["finding"]
    status = {
        "ENTAILED": "equivalent_in_this_context",
        "REFUTED": "always_disagree_in_this_context",
        "OPEN": "can_disagree_in_this_context",
        "INCONSISTENT": "undefined_inconsistent_context",
    }.get(finding, "unknown_or_unexecutable")
    witness = result.get("no", {})
    values = None
    if witness.get("status") == "sat":
        assignment = {
            k: Fraction(v) if isinstance(v, str) else v for k, v in witness["model"].items()
        }
        values = {
            "compiled_query": evaluate(formula["query"], assignment),
            "inherited_query": evaluate(inherited_query, assignment),
        }
        if values["compiled_query"] == values["inherited_query"]:
            raise ValueError("Independent disagreement witness check failed")
    return {
        "status": status,
        "diagnostic": result,
        "countermodel_query_values": values,
        "qualification": "Formal comparison under the new T/P; neither binding is an English-faithfulness certificate or an automatic winner",
    }


def execute_bindings(program, cases, inherited_formulas, raw):
    """Execute inherited formulas first and every usable signed binding next.

    Metadata warnings never veto compiled formulas. Missing/malformed executable
    fields give explicit proposed-binding errors while retaining inherited SAT
    evidence. A separately marked execution-fallback view may reuse the inherited
    answer only on such errors; it never overrides an explicit abstention or a
    logically OPEN proposed binding.
    """
    inherited = {c["id"]: diagnose(inherited_formulas[c["id"]]) for c in cases}
    shared_error = None
    try:
        if not isinstance(raw, dict):
            raise ValueError("QuestionBindingReply must be an object")
        theory, units = extend_program(program, raw)
        bindings = records(raw.get("cases", []), "cases")
    except (KeyError, TypeError, ValueError) as e:
        shared_error = str(e)
        bindings = []
    ids = Counter(b.get("id") for b in bindings if isinstance(b.get("id"), str))
    index = {b["id"]: b for b in bindings if isinstance(b.get("id"), str)}
    results = []
    for case in cases:
        iid = case["id"]
        prior = inherited[iid]
        try:
            if shared_error:
                raise ValueError(shared_error)
            if ids[iid] != 1:
                raise ValueError("Exactly one signed binding is required for this case")
            binding = index[iid]
            query, compilation = compile_target(binding, theory, units)
            observations = records(binding.get("observations", []), "observations")
            premise = conjunction(
                Expr.model_validate(o["assertion"]).model_dump(mode="json") for o in observations
            )
            formula = {
                "declarations": [d.model_dump(mode="json") for d in theory.declarations],
                "rules": [r.model_dump(mode="json") for r in theory.rules],
                "outputs": sorted(
                    set(theory.outputs)
                    | {
                        d.symbol_id
                        for d in theory.declarations
                        if d.role in {"derived", "decision"}
                    }
                ),
                "premise": premise,
                "query": query,
                "interpretation": "Compiled signed target; inspect original intent and source bindings",
                "uncertainties": [],
            }
            proposed = diagnose(formula)
            comparison = compare_queries(formula, inherited_formulas[iid]["query"])
            result = {
                "id": iid,
                **proposed,
                "formula": formula,
                "compilation": compilation,
                "compiled_diagnostic": copy.deepcopy(proposed),
                "inherited": prior,
                "inherited_query_comparison": comparison,
            }
            # Semantic/evidence metadata is inspected only AFTER SAT above.
            texts = {
                "policy_text": case["policy_text"],
                "question": case["question"],
                "scenario": case["scenario"],
            }
            warnings = citation_warnings(
                binding["intent"].get("question_evidence"), texts, "question", question=True
            )
            for declaration in raw.get("added_declarations", []):
                try:
                    BindingSymbol.model_validate(declaration)
                except ValueError as error:
                    warnings.append("Added declaration metadata: " + str(error))
            differences = []
            a = {
                x.get("atom_id"): x
                for x in records(binding["intent"].get("atoms", []), "intent atoms")
            }
            cb = {
                x.get("comparison_id"): x
                for x in records(binding["intent"].get("comparisons", []), "intent comparisons")
            }
            for b in records(binding.get("atoms", []), "atom bindings"):
                if b.get("atom_id") in compilation["used_atom_ids"]:
                    differences += meaning_differences(
                        a[b["atom_id"]].get("meaning"), b.get("meaning"), b["atom_id"]
                    )
                    warnings += citation_warnings(b.get("evidence"), texts, "atom " + b["atom_id"])
            for b in records(binding.get("comparisons", []), "comparison bindings"):
                if b.get("comparison_id") in compilation["used_comparison_ids"]:
                    intent_comparison = cb[b["comparison_id"]]
                    expected_modality = {"entity": "identity", "quantity": "quantity"}.get(
                        intent_comparison.get("domain")
                    )
                    modalities = [
                        intent_comparison.get(side, {}).get("modality")
                        if isinstance(intent_comparison.get(side), dict)
                        else None
                        for side in ("left", "right")
                    ]
                    if (
                        expected_modality
                        and any(m != expected_modality for m in modalities)
                        or intent_comparison.get("domain") == "truth"
                        and any(m in {"identity", "quantity"} for m in modalities)
                    ):
                        warnings.append(
                            "Comparison domain differs from its operand meaning modalities"
                        )
                    for side in ("left", "right"):
                        differences += meaning_differences(
                            cb[b["comparison_id"]].get(side),
                            b[side].get("meaning"),
                            b["comparison_id"] + ":" + side,
                        )
                        warnings += citation_warnings(
                            b[side].get("evidence"),
                            texts,
                            "comparison " + b["comparison_id"] + ":" + side,
                        )
            for n, observation in enumerate(observations):
                warnings += citation_warnings(
                    observation.get("evidence"), texts, "observation " + str(n), observations=True
                )
                if refs(observation["assertion"]) & set(formula["outputs"]):
                    warnings.append("Observation asserts a derived/decision output")
            for rule in raw.get("added_rules", []):
                citations = rule.get("evidence", [])
                # Added rule citations are policy-only Citation records.
                warnings += citation_warnings(
                    [
                        {**c, "source": "policy_text"} if isinstance(c, dict) else c
                        for c in citations
                    ]
                    if isinstance(citations, (tuple, list))
                    else citations,
                    texts,
                    "added rule " + rule["rule_id"],
                )
            if binding.get("disposition") not in ("bind", "abstain"):
                warnings.append(
                    "Missing/invalid disposition; executable binding retained provisionally"
                )
            if binding.get("disposition") == "abstain":
                result.update(
                    status="ABSTAIN",
                    answer="abstain",
                    withheld_after_sat=True,
                    withholding_reason=binding.get("explanation", "Explicit abstention"),
                )
            if any(
                compilation[k] for k in ("unused_intent_atom_ids", "unused_intent_comparison_ids")
            ):
                warnings.append(
                    "Some independent intent components were not used by the compiled target"
                )
            target = binding["intent"]["target"]
            if (
                target.get("kind") == "if"
                and target.get("sign") == "positive"
                and query["op"] == "implies"
            ):
                antecedent = probe({**formula, "query": query["antecedent"]}, support=False)
                if antecedent["finding"] == "REFUTED":
                    warnings.append(
                        "Conditional target is vacuous under current observations; review the intended hypothetical"
                    )
                result["conditional_antecedent_diagnostic"] = antecedent
            result.update(warnings=warnings, semantic_differences=differences)
        except (KeyError, TypeError, ValueError) as e:
            result = {
                "id": iid,
                "status": "ERROR",
                "answer": "abstain",
                "error": str(e),
                "inherited": prior,
            }
        result["execution_fallback"] = (
            {
                "status": prior["status"],
                "answer": prior["answer"],
                "basis": "inherited_after_unexecutable_binding",
                "new_binding_error": result.get("error"),
            }
            if result["status"] == "ERROR"
            else {
                "status": result["status"],
                "answer": result["answer"],
                "basis": "compiled_binding",
            }
        )
        results.append(result)
    try:
        QuestionBindingReply.model_validate(raw)
        full_error = None
    except (TypeError, ValueError) as e:
        full_error = str(e)
    return {
        "items": results,
        "full_reply_schema_valid": full_error is None,
        "full_reply_schema_error": full_error,
        "shared_extension_error": shared_error,
        "unknown_or_duplicate_case_ids": sorted(
            i for i, n in ids.items() if n != 1 or i not in {c["id"] for c in cases}
        ),
        "qualification": "Compiled question hypotheses with inherited shared T and additive definitions; provisional, not English-certified; fallback is a separate explicitly marked view",
    }
