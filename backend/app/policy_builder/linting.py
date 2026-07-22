from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import z3
from pydantic import BaseModel, ConfigDict, Field

from app.compiler.z3_compiler import compile_policy
from app.dsl.ast import EnumDecl, Expr, ExprOp, PolicyModule, SortKind, SymbolDecl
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


@dataclass
class _Usage:
    symbols: set[str] = field(default_factory=set)
    enum_members: dict[str, set[str]] = field(default_factory=dict)

    def merge(self, other: _Usage) -> None:
        self.symbols |= other.symbols
        for enum_id, members in other.enum_members.items():
            self.enum_members.setdefault(enum_id, set()).update(members)


def _usage(expr: Expr) -> _Usage:
    usage = _Usage()
    if expr.op == ExprOp.REF:
        usage.symbols.add(expr.symbol_id)
    elif expr.op == ExprOp.ENUM:
        usage.enum_members.setdefault(expr.enum_id, set()).add(expr.enum_member)
    for child in (
        expr.arg,
        expr.left,
        expr.right,
        expr.antecedent,
        expr.consequent,
    ):
        if child is not None:
            usage.merge(_usage(child))
    for child in expr.args:
        usage.merge(_usage(child))
    return usage


def lint_module(
    module: PolicyModule,
    *,
    timeout_ms: int = 2_000,
) -> list[LintFinding]:
    findings: list[LintFinding] = []
    try:
        env = validate_module(module)
    except DSLValidationError as error:
        return [
            LintFinding(
                code="TYPECHECK",
                severity=Severity.ERROR,
                message=str(error),
            )
        ]

    used = _Usage()
    seen_rules: dict[str, str] = {}
    for rule in module.rules:
        used.merge(_usage(rule.guard))
        used.merge(_usage(rule.assertion))
        for exception in rule.exceptions:
            used.merge(_usage(exception))
        digest = semantic_hash(canonicalize_rule(rule))
        if digest in seen_rules:
            findings.append(
                LintFinding(
                    code="DUPLICATE_RULE",
                    severity=Severity.WARNING,
                    message=(f"Rule {rule.rule_id} duplicates {seen_rules[digest]}"),
                    related_ids=[seen_rules[digest], rule.rule_id],
                )
            )
        else:
            seen_rules[digest] = rule.rule_id

    enum_ids_used_by_symbols = {
        declaration.sort.enum_id
        for declaration in module.declarations
        if isinstance(declaration, SymbolDecl) and declaration.sort.kind == SortKind.ENUM
    }
    for declaration in module.declarations:
        if isinstance(declaration, SymbolDecl) and declaration.symbol_id not in used.symbols:
            findings.append(
                LintFinding(
                    code="UNUSED_SYMBOL",
                    severity=Severity.WARNING,
                    message=(f"Symbol {declaration.symbol_id} is not referenced by any rule."),
                    related_ids=[declaration.symbol_id],
                )
            )
        elif isinstance(declaration, EnumDecl):
            referenced_members = used.enum_members.get(declaration.enum_id, set())
            enum_is_used = declaration.enum_id in enum_ids_used_by_symbols or bool(
                referenced_members
            )
            if not enum_is_used:
                findings.append(
                    LintFinding(
                        code="UNUSED_ENUM",
                        severity=Severity.WARNING,
                        message=(
                            f"Enum {declaration.enum_id} is not referenced by any symbol or rule."
                        ),
                        related_ids=[declaration.enum_id],
                    )
                )
            for member in declaration.members:
                if member not in referenced_members:
                    findings.append(
                        LintFinding(
                            code="UNUSED_ENUM_MEMBER",
                            severity=Severity.INFO,
                            message=(
                                f"Enum member {declaration.enum_id}.{member} is not "
                                "referenced by any rule."
                            ),
                            related_ids=[declaration.enum_id, member],
                        )
                    )

    compiled = compile_policy(module, env=env)
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(compiled.all_constraints)
    status = solver.check(*compiled.activations.values())
    if status == z3.unsat:
        findings.append(
            LintFinding(
                code="CONTRADICTORY_MODEL",
                severity=Severity.ERROR,
                message="All rules together are unsatisfiable.",
            )
        )
    elif status == z3.unknown:
        findings.append(
            LintFinding(
                code="MODEL_CHECK_UNKNOWN",
                severity=Severity.WARNING,
                message="Consistency check timed out or returned unknown.",
            )
        )
    if any(item.blocking for item in module.ambiguities):
        findings.append(
            LintFinding(
                code="BLOCKING_AMBIGUITY",
                severity=Severity.ERROR,
                message="Module contains unresolved blocking ambiguities.",
            )
        )
    return findings
