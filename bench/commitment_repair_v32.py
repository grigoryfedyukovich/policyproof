#!/usr/bin/env python3
"""Parent-bound repair v3.2 with explicit uncertainty relevance receipts.

Historical v1-v3.1 modules and their artifacts remain immutable. This successor
materializes declaration operations against a registered parent, resolves fact
withdrawals by operator-owned IDs, and can release only primitive-fact
uncertainty that is irrelevant across its complete encoded domain.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]

import commitment_repair_v31 as v31  # noqa: E402
from pydantic import Field, model_validator  # noqa: E402
from solver_first_measurement import FormulaSymbol  # noqa: E402

base = v31.base
v1 = base.v1
PROTOCOL = "parent-bound-commitment-repair-v3.2"
TRANSPORT_ADAPTER = "single-json-object-literal-backslash-n-v1"
canonical, digest = v1.canonical, v1.digest


class Acknowledgement(v1.Record):
    component: Literal["symbol", "rule", "query"]
    component_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def canonical_component_id(self):
        if self.component == "query" and self.component_id != "query":
            raise ValueError("query acknowledgement component_id must be 'query'")
        return self


def _check_acknowledgement_ownership(acknowledgements, evidence):
    sources = {citation.source for citation in evidence}
    if any(a.component == "query" for a in acknowledgements) and "question" not in sources:
        raise ValueError("query acknowledgement needs question evidence")
    if any(a.component == "rule" for a in acknowledgements) and "policy_text" not in sources:
        raise ValueError("rule acknowledgement needs policy evidence")


class DeclarationOperation(v1.Record):
    operation: Literal["add", "replace", "remove"]
    symbol_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    declaration: FormulaSymbol | None = None
    reason: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = Field(min_length=1)
    acknowledgements: tuple[Acknowledgement, ...] = ()

    @model_validator(mode="after")
    def operation_shape(self):
        if self.operation in {"add", "replace"}:
            if self.declaration is None or self.declaration.symbol_id != self.symbol_id:
                raise ValueError("add/replace must supply the named complete declaration")
        elif self.declaration is not None:
            raise ValueError("remove must not supply a declaration")
        expected = Acknowledgement(component="symbol", component_id=self.symbol_id)
        if self.operation in {"replace", "remove"} and expected not in self.acknowledgements:
            raise ValueError("replace/remove must acknowledge its exact symbol")
        if len(set(self.acknowledgements)) != len(self.acknowledgements):
            raise ValueError("duplicate declaration-operation acknowledgement")
        _check_acknowledgement_ownership(self.acknowledgements, self.evidence)
        return self


class Rationale(v1.Record):
    acknowledgements: tuple[Acknowledgement, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def acknowledgement_shape(self):
        if len(set(self.acknowledgements)) != len(self.acknowledgements):
            raise ValueError("duplicate rationale acknowledgement")
        _check_acknowledgement_ownership(self.acknowledgements, self.evidence)
        return self


class Withdrawal(v1.Record):
    prior_fact_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=1)
    evidence: tuple[v31.ObservationQuote, ...] = Field(min_length=1)


class BranchWithdrawal(v1.Record):
    """A branch-local withdrawal relative to the materialized main child.

    The branch candidate does not exist when the one-shot request is frozen, so
    the operator cannot truthfully pre-issue branch-scoped IDs.  Keep v2's
    assertion binding for this nested transition and resolve it only after the
    main child has been materialized.
    """

    assertion: v1.Expr
    reason: str = Field(min_length=1)
    evidence: tuple[v31.ObservationQuote, ...] = Field(min_length=1)


class FormulaPatch(v1.Record):
    declaration_operations: tuple[DeclarationOperation, ...] = ()
    rules: tuple[v31.Rule, ...] = ()
    premise: v1.Expr
    query: v1.Expr
    outputs: tuple[str, ...] = ()
    premise_evidence: tuple[v31.ObservationQuote, ...] = ()
    question_evidence: tuple[v31.QuestionQuote, ...] = ()
    interpretation: str = Field(min_length=1)


class FactualReading(v1.Record):
    reading_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    meaning: str = Field(min_length=1)
    premise: v1.Expr
    observations: tuple[v31.Observation, ...]
    withdrawals: tuple[BranchWithdrawal, ...] = ()
    evidence: tuple[v31.ObservationQuote, ...] = Field(min_length=1)
    unresolved: Literal[True]


class Uncertainty(v1.Record):
    uncertainty_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    kind: Literal["primitive_fact", "source_rule", "source_scope", "target_meaning"]
    issue: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = Field(min_length=1)
    affected_symbol_ids: tuple[str, ...] = ()
    affected_rule_ids: tuple[str, ...] = ()
    domain: v1.Expr | None = None
    factual_reading_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def uncertainty_shape(self):
        _unique(list(self.affected_symbol_ids), "affected uncertainty symbol")
        _unique(list(self.affected_rule_ids), "affected uncertainty rule")
        _unique(list(self.factual_reading_ids), "uncertainty factual reading")
        if self.kind == "primitive_fact":
            if not self.affected_symbol_ids or self.affected_rule_ids:
                raise ValueError("primitive-fact uncertainty needs facts and no rule IDs")
        elif self.domain is not None or self.factual_reading_ids:
            raise ValueError("only primitive-fact uncertainty may define a domain/readings")
        if self.kind == "source_rule" and not self.affected_rule_ids:
            raise ValueError("source-rule uncertainty needs an affected rule")
        permitted_sources = {
            "primitive_fact": {"question", "scenario"},
            "source_rule": {"policy_text"},
            "source_scope": {"policy_text"},
            "target_meaning": {"question"},
        }[self.kind]
        if any(citation.source not in permitted_sources for citation in self.evidence):
            raise ValueError(self.kind + " uncertainty uses an inappropriate evidence source")
        return self


class RepairReply(v1.Record):
    action: Literal["retain", "correct", "withdraw"]
    defect_kind: Literal[
        "none", "query_meaning", "source_semantics", "source_scope", "observation_support"
    ]
    reason: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = ()
    formula: FormulaPatch
    observations: tuple[v31.Observation, ...]
    target: v31.Target
    rationales: tuple[Rationale, ...] = ()
    withdrawals: tuple[Withdrawal, ...] = ()
    factual_readings: tuple[FactualReading, ...] = ()
    uncertainties: tuple[Uncertainty, ...] = ()

    @model_validator(mode="after")
    def unique_operator_bindings(self):
        _unique([o.symbol_id for o in self.formula.declaration_operations], "declaration operation")
        _unique([w.prior_fact_id for w in self.withdrawals], "withdrawal fact")
        _unique([r.reading_id for r in self.factual_readings], "factual reading")
        _unique([u.uncertainty_id for u in self.uncertainties], "uncertainty")
        reading_ids = {r.reading_id for r in self.factual_readings}
        referenced = [rid for u in self.uncertainties for rid in u.factual_reading_ids]
        if any(rid not in reading_ids for rid in referenced):
            raise ValueError("uncertainty references an unknown factual reading")
        _unique(referenced, "uncertainty factual-reading binding")
        unresolved = {r.reading_id for r in self.factual_readings if r.unresolved}
        if unresolved != set(referenced):
            raise ValueError("every unresolved factual reading needs one uncertainty binding")
        primitive_symbols = [
            sid
            for uncertainty in self.uncertainties
            if uncertainty.kind == "primitive_fact"
            for sid in uncertainty.affected_symbol_ids
        ]
        _unique(primitive_symbols, "primitive uncertainty symbol")
        return self


def _unique(values, what):
    if len(values) != len(set(values)):
        raise ValueError("duplicate " + what)


def _copy(value):
    return json.loads(canonical(value))


def _materialize(parent, patch):
    declarations = [_copy(value) for value in parent["declarations"]]
    positions = {value["symbol_id"]: index for index, value in enumerate(declarations)}
    operations = []
    for operation in patch.declaration_operations:
        exists = operation.symbol_id in positions
        if operation.operation == "add":
            if exists:
                raise ValueError("cannot add an existing declaration: " + operation.symbol_id)
            declarations.append(operation.declaration.model_dump(mode="json"))
            positions[operation.symbol_id] = len(declarations) - 1
        elif not exists:
            raise ValueError("cannot change a missing declaration: " + operation.symbol_id)
        elif operation.operation == "replace":
            declarations[positions[operation.symbol_id]] = operation.declaration.model_dump(
                mode="json"
            )
        else:
            declarations.pop(positions[operation.symbol_id])
            positions = {value["symbol_id"]: index for index, value in enumerate(declarations)}
        operations.append(
            dict(
                operation=operation.operation,
                symbol_id=operation.symbol_id,
                acknowledgement_count=len(operation.acknowledgements),
            )
        )
    authored_formula = dict(
        declarations=declarations,
        rules=[rule.model_dump(mode="json") for rule in patch.rules],
        premise=patch.premise.model_dump(mode="json"),
        query=patch.query.model_dump(mode="json"),
        outputs=list(patch.outputs),
        premise_evidence=[c.model_dump(mode="json") for c in patch.premise_evidence],
        question_evidence=[c.model_dump(mode="json") for c in patch.question_evidence],
        interpretation=patch.interpretation,
        uncertainties=[],
    )
    return authored_formula, operations


def _executable_formula(public, authored_formula):
    """Resolve authored quotes without weakening v3.1's native ownership checks."""

    resolved, _ = base.resolve_quotes(public, _copy(authored_formula))
    return v1._formula(base._native_formula(resolved))


def _receipt_rationales(reply):
    items = [
        (operation.acknowledgements, operation.reason, operation.evidence)
        for operation in reply.formula.declaration_operations
        if operation.acknowledgements
    ] + [
        (rationale.acknowledgements, rationale.reason, rationale.evidence)
        for rationale in reply.rationales
    ]
    return [
        dict(
            components=sorted({a.component for a in acknowledgements}),
            reason=reason,
            evidence=[citation.model_dump(mode="json") for citation in evidence],
        )
        for acknowledgements, reason, evidence in items
    ]


def _supplied_acknowledgements(reply):
    return [
        (ack.component, ack.component_id)
        for item in (*reply.formula.declaration_operations, *reply.rationales)
        for ack in item.acknowledgements
    ]


def _resolve_withdrawals(withdrawals, prior_facts):
    return [
        dict(
            assertion=prior_facts[withdrawal.prior_fact_id],
            reason=withdrawal.reason,
            evidence=[citation.model_dump(mode="json") for citation in withdrawal.evidence],
        )
        for withdrawal in withdrawals
    ]


def _fact_bindings(parent):
    """Return parent-scoped author IDs and legacy assertion-hash mappings."""

    parent_sha256 = digest(parent)
    scoped, legacy_to_scoped = {}, {}
    for legacy_id, assertion in v1.atoms(parent["premise"]).items():
        scoped_id = digest({"parent_sha256": parent_sha256, "assertion": v1.expression(assertion)})
        scoped[scoped_id] = assertion
        legacy_to_scoped[legacy_id] = scoped_id
    return scoped, legacy_to_scoped


def _affected_rule_acknowledgements(parent, changed_symbols):
    return {
        ("rule", rule["rule_id"])
        for rule in parent["rules"]
        if v1.refs(rule["assertion"]) & changed_symbols
    }


def _preflight_receipts(parent, child, reply, timeout_ms, parent_target):
    required, checks, target_changed = v1._deltas(parent, child, timeout_ms)
    old_declarations = {item["symbol_id"]: item for item in parent["declarations"]}
    new_declarations = {item["symbol_id"]: item for item in child["declarations"]}
    changed_symbols = {
        symbol
        for symbol in old_declarations
        if old_declarations[symbol] != new_declarations.get(symbol)
    }
    required |= _affected_rule_acknowledgements(parent, changed_symbols)
    if parent_target is not None:
        previous = v1.Target.model_validate(parent_target)
        if any(
            getattr(previous, key) != getattr(reply.target, key)
            for key in ("meaning", "mode", "actor", "scope")
        ):
            required.add(("query", "query"))
            target_changed = True
    expected_acknowledgements = {item for item in required if item[0] != "fact"}
    supplied_list = _supplied_acknowledgements(reply)
    supplied_acknowledgements = set(supplied_list)
    _, legacy_to_scoped = _fact_bindings(parent)
    expected_withdrawals = {legacy_to_scoped[key] for kind, key in required if kind == "fact"}
    supplied_withdrawals = {item.prior_fact_id for item in reply.withdrawals}
    errors = dict(
        missing_acknowledgements=sorted(expected_acknowledgements - supplied_acknowledgements),
        extra_acknowledgements=sorted(supplied_acknowledgements - expected_acknowledgements),
        duplicate_acknowledgements=sorted(
            {item for item in supplied_list if supplied_list.count(item) > 1}
        ),
        missing_withdrawals=sorted(expected_withdrawals - supplied_withdrawals),
        extra_withdrawals=sorted(supplied_withdrawals - expected_withdrawals),
    )
    if any(errors.values()):
        raise ValueError("receipt preflight failed: " + canonical(errors).decode())
    return dict(
        required_changes=[
            [kind, legacy_to_scoped[key] if kind == "fact" else key]
            for kind, key in sorted(required)
        ],
        fact_retention_checks={
            legacy_to_scoped.get(fact_id, fact_id): status for fact_id, status in checks.items()
        },
        target_changed=bool(target_changed),
    )


def _branch_withdrawals(parent, child, withdrawals, timeout_ms):
    required, checks, _ = v1._deltas(parent, child, timeout_ms)
    expected = {key for kind, key in required if kind == "fact"}
    supplied = [v1.fact_id(item.assertion.model_dump(mode="json")) for item in withdrawals]
    if len(supplied) != len(set(supplied)) or set(supplied) != expected:
        raise ValueError(
            "branch withdrawals must identify exactly the lost/meaning-changed main-child facts"
        )
    if any(kind != "fact" for kind, _ in required):
        raise ValueError("factual branch may change only the premise")
    return checks


def _translate(reply, parent, child, authored_formula, timeout_ms, parent_target):
    preflight = _preflight_receipts(parent, child, reply, timeout_ms, parent_target)
    prior_facts, _ = _fact_bindings(parent)
    factual_readings = []
    for reading in reply.factual_readings:
        candidate = {**child, "premise": reading.premise.model_dump(mode="json")}
        _branch_withdrawals(child, candidate, reading.withdrawals, timeout_ms)
        factual_readings.append(
            dict(
                meaning=reading.meaning,
                premise=reading.premise.model_dump(mode="json"),
                observations=[o.model_dump(mode="json") for o in reading.observations],
                withdrawals=[item.model_dump(mode="json") for item in reading.withdrawals],
                evidence=[c.model_dump(mode="json") for c in reading.evidence],
                # V3.2 performs the blocking/materiality decision after v3.1 has
                # validated the branch ledger.  Preserve the authored flag in
                # the V3.2 reply and suppress only v3.1's blanket release veto.
                unresolved=False,
            )
        )
    translated = dict(
        action=reply.action,
        defect_kind=reply.defect_kind,
        reason=reply.reason,
        evidence=[citation.model_dump(mode="json") for citation in reply.evidence],
        formula=authored_formula,
        observations=[observation.model_dump(mode="json") for observation in reply.observations],
        target=reply.target.model_dump(mode="json"),
        rationales=_receipt_rationales(reply),
        withdrawals=_resolve_withdrawals(reply.withdrawals, prior_facts),
        factual_readings=factual_readings,
        unresolved=False,
    )
    return translated, preflight


def _and(left, right):
    return v1.expression({"op": "and", "args": [left, right]})


class _RobustnessBudget:
    def __init__(self, max_checks, timeout_ms):
        if type(max_checks) is not int or not 1 <= max_checks <= 256:
            raise ValueError("robustness check budget must be an integer from 1 to 256")
        if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
            raise ValueError("robustness timeout budget must be an integer from 1 to 60000")
        self.maximum = max_checks
        self.used = 0
        self.timeout_ms = timeout_ms
        self.deadline = time.monotonic() + timeout_ms / 1000

    def check(self, *terms):
        remaining_ms = int((self.deadline - time.monotonic()) * 1000)
        if self.used >= self.maximum:
            return {"status": "budget_exhausted"}
        if remaining_ms < 1:
            return {"status": "deadline_exhausted"}
        self.used += 1
        solver = v1.z3.Solver()
        solver.set(timeout=remaining_ms)
        solver.add(*terms)
        checked = solver.check()
        result = {"status": str(checked)}
        if checked == v1.z3.sat:
            result["model"] = solver.model()
        return result

    def receipt(self):
        return {
            "maximum_solver_checks": self.maximum,
            "used_solver_checks": self.used,
            "total_timeout_ms": self.timeout_ms,
        }


def _model_values(model, logic, symbol_ids):
    return {
        symbol: str(model.eval(logic.symbols[symbol], model_completion=True))
        for symbol in symbol_ids
    }


def _robustness_check(child, authored, after, domain, budget, timeout_ms):
    """Prove extension consistency and polarity across the complete encoded domain."""

    logic = v1.Logic(child, min(timeout_ms, budget.timeout_ms))
    complement = [
        variable
        for symbol, variable in logic.symbols.items()
        if symbol not in set(authored.affected_symbol_ids)
    ]
    domain_term = logic.term(domain)
    theory = v1.z3.And(
        *logic.base,
        *[assertion for _, assertion in logic.rules],
        logic.observed,
    )
    extension = v1.z3.Exists(complement, theory) if complement else theory

    nonempty = budget.check(domain_term, *logic.base)
    if nonempty["status"] != "sat":
        return (
            "check_failed",
            "encoded domain is empty or its satisfiability check did not complete",
            {"domain_nonempty": {"status": nonempty["status"]}},
        )

    hole = budget.check(domain_term, v1.z3.Not(extension))
    if hole["status"] == "sat":
        return (
            "check_failed",
            "the encoded domain contains a fact valuation with no consistent policy extension",
            {
                "domain_nonempty": {"status": nonempty["status"]},
                "pointwise_extension": {
                    "status": "counterexample",
                    "affected_values": _model_values(
                        hole["model"], logic, authored.affected_symbol_ids
                    ),
                },
            },
        )
    if hole["status"] != "unsat":
        return (
            "check_failed",
            "pointwise consistency check did not complete",
            {
                "domain_nonempty": {"status": nonempty["status"]},
                "pointwise_extension": {"status": hole["status"]},
            },
        )

    opposite = v1.z3.Not(logic.query) if after["answer"] == "yes" else logic.query
    polarity = budget.check(theory, domain_term, opposite)
    checks = {
        "domain_nonempty": {"status": nonempty["status"]},
        "pointwise_extension": {"status": "proved"},
        "opposite_polarity": {"status": polarity["status"]},
    }
    if polarity["status"] == "sat":
        checks["opposite_polarity"]["affected_values"] = _model_values(
            polarity["model"], logic, authored.affected_symbol_ids
        )
        return "material", "the encoded domain admits a different or open polarity", checks
    if polarity["status"] != "unsat":
        return "check_failed", "polarity check did not complete", checks
    return (
        "irrelevant_within_encoding",
        "every admitted fact valuation has a consistent extension with the same polarity",
        checks,
    )


def _uncertainty_receipts(
    public,
    child,
    reply,
    after,
    checked_readings,
    timeout_ms,
    robustness_check_budget,
    robustness_timeout_ms,
):
    resolved, quote_receipts = base.resolve_quotes(
        public, [uncertainty.model_dump(mode="json") for uncertainty in reply.uncertainties]
    )
    declarations = {item["symbol_id"]: item for item in child["declarations"]}
    rules = {item["rule_id"] for item in child["rules"]}
    readings = {reading.reading_id: reading for reading in reply.factual_readings}
    checked = {
        reading.reading_id: result
        for reading, result in zip(reply.factual_readings, checked_readings, strict=True)
    }
    budget = _RobustnessBudget(robustness_check_budget, robustness_timeout_ms)
    receipts, blocking = [], []
    for authored, uncertainty in zip(reply.uncertainties, resolved, strict=True):
        receipt = dict(
            uncertainty_id=authored.uncertainty_id,
            kind=authored.kind,
            public_sha256=digest(public),
            formula_sha256=digest(child),
            result="unassessed",
            reason="semantic source/target uncertainty remains blocking",
            affected_symbol_ids=list(authored.affected_symbol_ids),
            affected_rule_ids=list(authored.affected_rule_ids),
            factual_reading_sha256=[
                digest(readings[reading_id].model_dump(mode="json"))
                for reading_id in authored.factual_reading_ids
            ],
            factual_reading_checks=[
                {
                    "reading_id": reading_id,
                    "diagnostic": checked.get(reading_id, {}).get("diagnostic"),
                    "change_receipts": checked.get(reading_id, {}).get("change_receipts"),
                }
                for reading_id in authored.factual_reading_ids
            ],
            evidence=uncertainty["evidence"],
            robustness_budget=budget.receipt(),
        )
        if any(symbol not in declarations for symbol in authored.affected_symbol_ids):
            receipt.update(result="check_failed", reason="uncertainty names an unknown symbol")
        elif any(rule not in rules for rule in authored.affected_rule_ids):
            receipt.update(result="check_failed", reason="uncertainty names an unknown rule")
        elif authored.kind != "primitive_fact":
            pass
        elif any(declarations[symbol]["role"] != "fact" for symbol in authored.affected_symbol_ids):
            receipt.update(result="check_failed", reason="uncertainty names a non-fact symbol")
        elif set(authored.affected_symbol_ids) & v1.refs(child["premise"]):
            receipt.update(
                result="check_failed",
                reason="an uncertain primitive fact remains asserted in the candidate premise",
            )
        else:
            material_readings = [
                item
                for item in receipt["factual_reading_checks"]
                if not isinstance(item["diagnostic"], dict)
                or item["diagnostic"].get("answer") != after.get("answer")
                or item["diagnostic"].get("answer") not in {"yes", "no"}
            ]
            if material_readings:
                receipt.update(
                    result="material",
                    reason="a validated factual reading changes or opens the candidate answer",
                    material_factual_reading_ids=[item["reading_id"] for item in material_readings],
                )
                receipts.append(receipt)
                blocking.append(receipt)
                continue
            sorts = {declarations[symbol]["sort"] for symbol in authored.affected_symbol_ids}
            if authored.domain is None:
                if sorts != {"Bool"}:
                    receipt.update(
                        result="unassessed",
                        reason="numeric primitive uncertainty needs a complete encoded domain",
                    )
                    receipts.append(receipt)
                    blocking.append(receipt)
                    continue
                domain = {"op": "bool", "bool_value": True}
                domain_kind = "complete_boolean_domain"
            else:
                domain = v1.expression(authored.domain.model_dump(mode="json"))
                domain_refs = v1.refs(domain)
                if not domain_refs or not domain_refs <= set(authored.affected_symbol_ids):
                    receipt.update(
                        result="check_failed",
                        reason="encoded domain must constrain only and at least one affected fact",
                    )
                    receipts.append(receipt)
                    blocking.append(receipt)
                    continue
                domain_kind = "source_cited_encoded_domain"
            receipt.update(domain_kind=domain_kind, domain_sha256=digest(domain))
            if after.get("answer") not in {"yes", "no"}:
                receipt.update(result="unassessed", reason="candidate itself is not decisive")
            else:
                outcome, reason, checks = _robustness_check(
                    child, authored, after, domain, budget, timeout_ms
                )
                receipt.update(result=outcome, reason=reason, robustness_checks=checks)
        receipt["robustness_budget"] = budget.receipt()
        receipts.append(receipt)
        if receipt["result"] != "irrelevant_within_encoding":
            blocking.append(receipt)
    return receipts, quote_receipts, blocking


def assess(
    public_raw,
    parent_raw,
    raw,
    *,
    timeout_ms=2000,
    parent_target=None,
    robustness_check_budget=64,
    robustness_timeout_ms=None,
):
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise ValueError("invalid timeout budget")
    if robustness_timeout_ms is None:
        robustness_timeout_ms = timeout_ms
    if type(robustness_check_budget) is not int or not 1 <= robustness_check_budget <= 256:
        raise ValueError("invalid robustness check budget")
    if type(robustness_timeout_ms) is not int or not 1 <= robustness_timeout_ms <= 60000:
        raise ValueError("invalid robustness timeout budget")
    public = v1.RepairInput.model_validate(public_raw).model_dump(mode="json")
    parent = v1._formula(parent_raw)
    result = dict(
        protocol=PROTOCOL,
        parent=parent,
        parent_sha256=digest(parent),
        parent_preserved=True,
        before=base._diagnose(parent, timeout_ms),
        after=dict(status="ERROR", answer="abstain", finding="UNEXECUTABLE"),
        applied=False,
        newly_validated=False,
        answer="abstain",
        answer_origin="withheld",
        disposition="REJECTED_PARENT_PRESERVED",
        errors=[],
    )
    result["parent_answer"] = result["before"]["answer"]
    try:
        reply = RepairReply.model_validate(raw)
        authored_formula, operations = _materialize(parent, reply.formula)
        child = _executable_formula(public, authored_formula)
        result["after"] = base._diagnose(child, timeout_ms)
        translated, preflight = _translate(
            reply, parent, child, authored_formula, timeout_ms, parent_target
        )
        assessed = v31.assess(
            public, parent, translated, timeout_ms=timeout_ms, parent_target=parent_target
        )
        assessed.update(
            protocol=PROTOCOL,
            receipt_preflight=preflight,
            materialization_receipt=dict(
                parent_sha256=digest(parent),
                child_sha256=digest(child),
                operations=operations,
                unchanged_declarations=[
                    item["symbol_id"]
                    for item in parent["declarations"]
                    if item in child["declarations"]
                ],
            ),
        )
        if assessed.get("errors") or not assessed.get("applied"):
            assessed.update(uncertainty_receipts=[], uncertainty_review_reasons=[])
            return assessed
        receipts, citations, blocking = _uncertainty_receipts(
            public,
            child,
            reply,
            assessed["after"],
            assessed.get("factual_readings", []),
            timeout_ms,
            robustness_check_budget,
            robustness_timeout_ms,
        )
        assessed["quote_receipts"].extend(
            [{**citation, "path": "uncertainties" + citation["path"][8:]} for citation in citations]
        )
        assessed.update(uncertainty_receipts=receipts, uncertainty_review_reasons=[])
        if blocking:
            kinds = {receipt["kind"] for receipt in blocking}
            disposition = (
                "NEEDS_TARGET_REVIEW"
                if "target_meaning" in kinds
                else "NEEDS_SOURCE_REVIEW"
                if kinds & {"source_rule", "source_scope"}
                else "NEEDS_FACT_REVIEW"
            )
            assessed.update(
                applied=False,
                newly_validated=False,
                answer="abstain",
                answer_origin="withheld",
                disposition=disposition,
                uncertainty_review_reasons=sorted(kinds),
            )
        return assessed
    except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        result["errors"] = [str(error)]
        return result


REPAIR_PROMPT = """Return one RepairReply JSON object. The operator binds the
immutable parent and owns hashes, coordinates, transition tags and validation.
Use only the complete supplied historical policy, question and scenario. No
evaluator, desired verdict, solver/schema feedback, outside knowledge, retries
or other agents.

Omitted declarations are retained byte-for-byte. Use declaration_operations
only for a real add/replace/remove. Every replace/remove acknowledges its exact
symbol; acknowledge every actually affected query/rule with question/policy
evidence. Rules, premise, query, observations and target remain complete.
Withdraw a prior fact by the supplied prior_fact_id with actual question/scenario
evidence; never reconstruct its ID or assertion. Factual-reading withdrawals
remain assertion-based because they are relative to the newly materialized main
child. Exact unique quotes use their schema-owned source. Unknown facts stay
free; never observe outputs.

Record every substantive uncertainty structurally. primitive_fact identifies
the fact symbols and may give one complete source-supported domain expression;
omit domain only for the full domain of Boolean facts. source_rule, source_scope
and target_meaning remain blocking. Do not claim completeness from a few numeric
samples. An uncertain fact cannot remain asserted in the premise. Literal
question mode, actor and scope control; permission, eligibility, guidance and
guaranteed outcome are distinct. Return the first submission once.
"""


def check_schema(schema):
    return base.check_schema(schema)


def source_identity():
    identity = _copy(v31.source_identity())
    identity["files"]["bench/commitment_repair_v32.py"] = hashlib.sha256(
        Path(__file__).read_bytes()
    ).hexdigest()
    return identity


def _inventory(parent):
    declarations = {item["symbol_id"]: item for item in parent["declarations"]}
    scoped, legacy_to_scoped = _fact_bindings(parent)
    scoped_to_legacy = {scoped_id: legacy for legacy, scoped_id in legacy_to_scoped.items()}
    return dict(
        declarations=declarations,
        prior_facts=[
            dict(
                prior_fact_id=fact_id,
                legacy_fact_sha256=scoped_to_legacy[fact_id],
                assertion=assertion,
                referenced_declarations={
                    symbol: declarations[symbol]
                    for symbol in sorted(v1.refs(assertion))
                    if symbol in declarations
                },
                inherited_provenance=dict(
                    status="missing",
                    evidence=[],
                    qualification="The parent format does not bind citations to individual premise atoms.",
                ),
            )
            for fact_id, assertion in sorted(scoped.items())
        ],
    )


def prepare(
    public_path,
    out,
    *,
    parent_path,
    parent_target_path=None,
    timeout_ms=2000,
    robustness_check_budget=64,
    robustness_timeout_ms=None,
    requested_model="unassigned",
    cohort=None,
    development=False,
):
    out = v1._safe(out)
    if out.exists():
        raise ValueError("prepare needs a new job directory")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise ValueError("invalid timeout budget")
    if robustness_timeout_ms is None:
        robustness_timeout_ms = timeout_ms
    if type(robustness_check_budget) is not int or not 1 <= robustness_check_budget <= 256:
        raise ValueError("invalid robustness check budget")
    if type(robustness_timeout_ms) is not int or not 1 <= robustness_timeout_ms <= 60000:
        raise ValueError("invalid robustness timeout budget")
    if not isinstance(requested_model, str) or not requested_model.strip():
        raise ValueError("requested model must be an explicit nonempty string")
    public = v1.RepairInput.model_validate(v1._decode(public_path.read_bytes())).model_dump(
        mode="json"
    )
    if cohort is None and not development:
        raise ValueError("repair preparation requires a frozen cohort or explicit development mode")
    payload = {"public": public}
    if cohort is not None:
        admitted, binding = base.cohort_public(cohort, public["id"])
        if admitted != public:
            raise ValueError("public input differs from the frozen cohort")
        payload["cohort_sha256"] = binding
    parent = v1._formula(v1._decode(parent_path.read_bytes()))
    inventory = _inventory(parent)
    parent_target = (
        v1.Target.model_validate(v1._decode(parent_target_path.read_bytes()))
        if parent_target_path
        else None
    )
    if parent_target is not None:
        v1._citations(
            parent_target.question_evidence,
            v1.RepairInput.model_validate(public),
            sources={"question"},
        )
    payload.update(
        parent=parent,
        parent_sha256=digest(parent),
        declaration_inventory=inventory["declarations"],
        prior_fact_inventory=inventory["prior_facts"],
        diagnostics=base._diagnose(parent, timeout_ms),
        parent_target=parent_target.model_dump(mode="json") if parent_target else None,
    )
    schema = RepairReply.model_json_schema()
    check_schema(schema)
    request = dict(
        protocol=PROTOCOL,
        kind="repair",
        prompt=REPAIR_PROMPT,
        payload=payload,
        schema=schema,
    )
    request["request_sha256"] = digest(request)
    registration = dict(
        protocol=PROTOCOL,
        source_identity=source_identity(),
        timeout_ms=timeout_ms,
        robustness_check_budget=robustness_check_budget,
        robustness_timeout_ms=robustness_timeout_ms,
        request_bytes_sha256=hashlib.sha256(canonical(request)).hexdigest(),
        attempt_budget=1,
        transport_adapter=TRANSPORT_ADAPTER,
        operator_metadata=dict(
            requested_model=requested_model,
            actual_model="unavailable",
            provider="unavailable",
            settings="not exposed",
        ),
        development=development,
    )
    out.mkdir(parents=True)
    v1._write(out / "request.json", canonical(request))
    v1._write(out / "registration.json", canonical(registration))
    return dict(job=str(out), request_sha256=request["request_sha256"])


ARTIFACTS = (
    "registration.json",
    "request.json",
    "response.json",
    "captured-response.json",
    "adapted-response.json",
    "parsed-response.json",
    "collection-start.json",
    "result.json",
    "done.json",
    "collect.lock",
)


def _decode_authored(raw):
    adapted = raw
    try:
        parsed = v1._decode(raw.decode("utf-8"))
        adapter = "standard-json-whitespace"
    except (UnicodeError, ValueError):
        if not raw.endswith(b"\\n") or raw.endswith(b"\\n\\n"):
            raise
        adapted = raw[:-2]
        parsed = v1._decode(adapted.decode("utf-8"))
        adapter = TRANSPORT_ADAPTER
    if type(parsed) is not dict:
        raise ValueError("response must be exactly one JSON object")
    normalized = canonical(parsed)
    return (
        parsed,
        adapted,
        normalized,
        dict(
            status="accepted",
            adapter=adapter,
            raw_sha256=hashlib.sha256(raw).hexdigest(),
            adapted_sha256=hashlib.sha256(adapted).hexdigest(),
            canonical_object_sha256=hashlib.sha256(normalized).hexdigest(),
            semantic_sha256=digest(parsed),
        ),
    )


def collect(out):
    out = v1._safe(out)
    for name in ARTIFACTS:
        v1._file(out, name)
    lock = out / "collect.lock"
    with lock.open("x") as stream:
        stream.write("Exclusive collection; preserve an interrupted operation.\n")
    try:
        return _collect_locked(out)
    finally:
        lock.unlink()


def _collect_locked(out):
    registration = v1._decode((out / "registration.json").read_bytes())
    if (
        registration["protocol"] != PROTOCOL
        or registration["source_identity"] != source_identity()
        or registration.get("transport_adapter") != TRANSPORT_ADAPTER
    ):
        raise ValueError("registered source/environment/transport changed")
    request_bytes = (out / "request.json").read_bytes()
    if hashlib.sha256(request_bytes).hexdigest() != registration["request_bytes_sha256"]:
        raise ValueError("registered request changed")
    request = v1._decode(request_bytes)
    if request["request_sha256"] != digest(
        {key: value for key, value in request.items() if key != "request_sha256"}
    ):
        raise ValueError("invalid request binding")
    raw = (out / "response.json").read_bytes()
    binding = dict(
        request_sha256=request["request_sha256"],
        raw_response_sha256=hashlib.sha256(raw).hexdigest(),
        registration_sha256=hashlib.sha256((out / "registration.json").read_bytes()).hexdigest(),
    )
    if (out / "result.json").exists():
        if (
            not (out / "captured-response.json").exists()
            or hashlib.sha256((out / "captured-response.json").read_bytes()).hexdigest()
            != binding["raw_response_sha256"]
        ):
            raise ValueError("captured response is missing or changed")
        if v1._decode((out / "done.json").read_bytes()) != {
            **binding,
            "result_sha256": hashlib.sha256((out / "result.json").read_bytes()).hexdigest(),
        }:
            raise ValueError("completed result or binding changed")
        result = v1._decode((out / "result.json").read_bytes())
        receipt = result.get("transport_receipt", {})
        if (out / "collection-start.json").read_bytes() != canonical(binding):
            raise ValueError("collection-start binding changed")
        if receipt.get("status") == "accepted":
            if (
                not (out / "adapted-response.json").exists()
                or not (out / "parsed-response.json").exists()
            ):
                raise ValueError("accepted transport artifacts are incomplete")
            if hashlib.sha256(
                (out / "adapted-response.json").read_bytes()
            ).hexdigest() != receipt.get("adapted_sha256"):
                raise ValueError("adapted response changed")
            if hashlib.sha256(
                (out / "parsed-response.json").read_bytes()
            ).hexdigest() != receipt.get("canonical_object_sha256"):
                raise ValueError("parsed response changed")
        elif (out / "adapted-response.json").exists() or (out / "parsed-response.json").exists():
            raise ValueError("rejected transport unexpectedly has parsed artifacts")
        return result
    if (out / "collection-start.json").exists() or (out / "done.json").exists():
        raise ValueError("incomplete collection; inspect first capture before recovery")
    v1._write(out / "captured-response.json", raw)
    v1._write(out / "collection-start.json", canonical(binding))
    try:
        body, adapted, normalized, transport = _decode_authored(raw)
    except (TypeError, UnicodeError, ValueError) as error:
        transport = dict(
            status="rejected",
            adapter=TRANSPORT_ADAPTER,
            raw_sha256=hashlib.sha256(raw).hexdigest(),
            error=str(error),
        )
        result = dict(
            protocol=PROTOCOL,
            disposition="TRANSPORT_REJECTED",
            applied=False,
            newly_validated=False,
            answer="abstain",
            answer_origin="withheld",
            errors=[str(error)],
        )
    else:
        v1._write(out / "adapted-response.json", adapted)
        v1._write(out / "parsed-response.json", normalized)
        try:
            result = assess(
                request["payload"]["public"],
                request["payload"]["parent"],
                body,
                timeout_ms=registration["timeout_ms"],
                parent_target=request["payload"]["parent_target"],
                robustness_check_budget=registration["robustness_check_budget"],
                robustness_timeout_ms=registration["robustness_timeout_ms"],
            )
        except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
            result = dict(
                protocol=PROTOCOL,
                disposition="ASSESSMENT_REJECTED",
                applied=False,
                newly_validated=False,
                answer="abstain",
                answer_origin="withheld",
                errors=[str(error)],
            )
    result.update(
        **binding,
        transport_receipt=transport,
        operator_metadata=registration["operator_metadata"],
        new_dispatch_retry=False,
    )
    v1._write(out / "result.json", canonical(result))
    v1._write(
        out / "done.json",
        canonical(
            {
                **binding,
                "result_sha256": hashlib.sha256((out / "result.json").read_bytes()).hexdigest(),
            }
        ),
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("--public", type=Path, required=True)
    prepare_parser.add_argument("--parent", type=Path, required=True)
    prepare_parser.add_argument("--parent-target", type=Path)
    prepare_parser.add_argument("--out", type=Path, required=True)
    prepare_parser.add_argument("--timeout-ms", type=int, default=2000)
    prepare_parser.add_argument("--robustness-check-budget", type=int, default=64)
    prepare_parser.add_argument("--robustness-timeout-ms", type=int)
    prepare_parser.add_argument("--requested-model", default="unassigned")
    prepare_parser.add_argument("--cohort", type=Path)
    prepare_parser.add_argument("--development", action="store_true")
    collect_parser = commands.add_parser("collect")
    collect_parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = (
            collect(args.out)
            if args.action == "collect"
            else prepare(
                args.public,
                args.out,
                parent_path=args.parent,
                parent_target_path=args.parent_target,
                timeout_ms=args.timeout_ms,
                robustness_check_budget=args.robustness_check_budget,
                robustness_timeout_ms=args.robustness_timeout_ms,
                requested_model=args.requested_model,
                cohort=args.cohort,
                development=args.development,
            )
        )
        print(json.dumps(result, indent=2, sort_keys=True))
    except (OSError, KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        print(json.dumps({"error": str(error)}, indent=2), file=sys.stderr)
        raise SystemExit(2) from error


if __name__ == "__main__":
    main()
