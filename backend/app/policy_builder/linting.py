from __future__ import annotations

from enum import StrEnum

import z3
from pydantic import BaseModel, ConfigDict, Field

from app.compiler.z3_compiler import compile_policy
from app.dsl.ast import Expr, ExprOp, PolicyModule, SymbolDecl
from app.dsl.canonicalize import canonicalize_rule, semantic_hash
from app.dsl.typecheck import DSLValidationError, validate_module


class Severity(StrEnum):
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


class LintFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    severity: Severity
    message: str
    related_ids: list[str] = Field(default_factory=list)


def _refs(expr: Expr) -> set[str]:
    found: set[str] = set()
    if expr.op == ExprOp.REF:
        found.add(expr.symbol_id)
    for child in [expr.arg, expr.left, expr.right, expr.antecedent, expr.consequent]:
        if child is not None:
            found |= _refs(child)
    for child in expr.args:
        found |= _refs(child)
    return found


def lint_module(module: PolicyModule, *, timeout_ms: int = 2_000) -> list[LintFinding]:
    findings: list[LintFinding] = []
    try:
        validate_module(module)
    except DSLValidationError as error:
        return [LintFinding(code="TYPECHECK", severity=Severity.ERROR, message=str(error))]

    used: set[str] = set()
    seen_rules: dict[str, str] = {}
    for rule in module.rules:
        used |= _refs(rule.guard) | _refs(rule.assertion)
        for exception in rule.exceptions:
            used |= _refs(exception)
        digest = semantic_hash(canonicalize_rule(rule))
        if digest in seen_rules:
            findings.append(LintFinding(
                code="DUPLICATE_RULE", severity=Severity.WARNING,
                message=f"Rule {rule.rule_id} duplicates {seen_rules[digest]}",
                related_ids=[seen_rules[digest], rule.rule_id],
            ))
        else:
            seen_rules[digest] = rule.rule_id
    for declaration in module.declarations:
        if isinstance(declaration, SymbolDecl) and declaration.symbol_id not in used:
            findings.append(LintFinding(
                code="UNUSED_SYMBOL", severity=Severity.WARNING,
                message=f"Symbol {declaration.symbol_id} is not referenced by any rule.",
                related_ids=[declaration.symbol_id],
            ))

    compiled = compile_policy(module)
    solver = z3.Solver(); solver.set(timeout=timeout_ms)
    solver.add(compiled.all_constraints)
    status = solver.check(*compiled.activations.values())
    if status == z3.unsat:
        findings.append(LintFinding(code="CONTRADICTORY_MODEL", severity=Severity.ERROR, message="All rules together are unsatisfiable."))
    elif status == z3.unknown:
        findings.append(LintFinding(code="MODEL_CHECK_UNKNOWN", severity=Severity.WARNING, message="Consistency check timed out or returned unknown."))
    if any(item.blocking for item in module.ambiguities):
        findings.append(LintFinding(code="BLOCKING_AMBIGUITY", severity=Severity.ERROR, message="Module contains unresolved blocking ambiguities."))
    return findings
