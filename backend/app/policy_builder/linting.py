from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import z3
from pydantic import BaseModel, ConfigDict, Field

from app.compiler.z3_compiler import compile_expr, compile_policy
from app.dsl.ast import AliasDecl, EnumDecl, Expr, ExprOp, PolicyModule, SortKind, SymbolDecl
from app.dsl.canonicalize import canonicalize_rule, semantic_hash
from app.dsl.typecheck import DSLValidationError, expression_complexity, validate_module
from app.policy_builder.relation_rules import find_unconditional_overrides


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
        if not rule.provenance:
            findings.append(
                LintFinding(
                    code="MISSING_PROVENANCE",
                    severity=Severity.WARNING,
                    message=f"Rule {rule.rule_id} has no source provenance.",
                    related_ids=[rule.rule_id],
                )
            )
        rule_degree = max(
            expression_complexity(expression, env).arithmetic_degree
            for expression in (rule.guard, *rule.exceptions, rule.assertion)
        )
        if rule_degree > 1:
            findings.append(
                LintFinding(
                    code="NONLINEAR_ESCALATION",
                    severity=Severity.WARNING,
                    message=(
                        f"Rule {rule.rule_id} uses arithmetic degree {rule_degree}; "
                        "review solver performance and semantics."
                    ),
                    related_ids=[rule.rule_id],
                )
            )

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

    alias_targets = {
        item.alias_id: item.target_symbol_id
        for item in module.declarations
        if isinstance(item, AliasDecl)
    }

    def canonical_symbols(symbols: set[str]) -> set[str]:
        return {alias_targets.get(symbol_id, symbol_id) for symbol_id in symbols}

    rule_symbol_sets: dict[str, set[str]] = {}
    for rule in module.rules:
        guard_usage = _usage(rule.guard)
        assertion_usage = _usage(rule.assertion)
        exception_usage = _Usage()
        for exception in rule.exceptions:
            exception_usage.merge(_usage(exception))
        rule_symbol_sets[rule.rule_id] = canonical_symbols(
            guard_usage.symbols | assertion_usage.symbols | exception_usage.symbols
        )

        effective_guard = compile_expr(rule.guard, compiled.context)
        if rule.exceptions:
            effective_guard = z3.And(
                effective_guard,
                z3.Not(z3.Or([compile_expr(item, compiled.context) for item in rule.exceptions])),
            )
        active_others = [
            activation
            for rule_id, activation in compiled.activations.items()
            if rule_id != rule.rule_id
        ]

        solver.push()
        individual_status = solver.check(compiled.activations[rule.rule_id])
        solver.pop()
        if individual_status == z3.unsat:
            findings.append(
                LintFinding(
                    code="UNSATISFIABLE_RULE",
                    severity=Severity.ERROR,
                    message=f"Rule {rule.rule_id} is unsatisfiable even in isolation.",
                    related_ids=[rule.rule_id],
                )
            )
        elif individual_status == z3.unknown:
            findings.append(
                LintFinding(
                    code="RULE_CHECK_UNKNOWN",
                    severity=Severity.WARNING,
                    message=f"Solver could not check rule {rule.rule_id} in isolation.",
                    related_ids=[rule.rule_id],
                )
            )

        solver.push()
        solver.add(effective_guard)
        vacuity_status = solver.check(*compiled.activations.values())
        solver.pop()
        if vacuity_status == z3.unsat:
            findings.append(
                LintFinding(
                    code="VACUOUS_IMPLICATION",
                    severity=Severity.WARNING,
                    message=f"Rule {rule.rule_id} can never activate under the complete model.",
                    related_ids=[rule.rule_id],
                )
            )

        implication = z3.Implies(effective_guard, compile_expr(rule.assertion, compiled.context))
        solver.push()
        solver.add(z3.Not(implication))
        redundancy_status = solver.check(*active_others)
        solver.pop()
        if redundancy_status == z3.unsat:
            findings.append(
                LintFinding(
                    code="TAUTOLOGICAL_OR_REDUNDANT_RULE",
                    severity=Severity.INFO,
                    message=(
                        f"Rule {rule.rule_id} is already entailed without activating that rule."
                    ),
                    related_ids=[rule.rule_id],
                )
            )

    for item in find_unconditional_overrides(
        [rule.model_dump(mode="json") for rule in module.rules]
    ):
        cond_ids = item["conditional_rule_ids"]
        uncond_ids = item["unconditional_rule_ids"]
        if item["shape"] == "redundant":
            message = (
                f"Symbol {item['symbol_id']} is unconditionally asserted by rule(s) "
                f"{', '.join(uncond_ids)}, making the condition on rule(s) "
                f"{', '.join(cond_ids)} redundant — the symbol is already forced "
                f"regardless of whether that condition holds."
            )
        else:
            message = (
                f"Symbol {item['symbol_id']} is unconditionally asserted one way by "
                f"rule(s) {', '.join(uncond_ids)}, while rule(s) {', '.join(cond_ids)} "
                f"assert it the other way under a real condition — that condition can "
                f"never actually hold without contradicting the unconditional rule; "
                f"it is being silently pinned rather than left to the scenario."
            )
        findings.append(
            LintFinding(
                code="UNCONDITIONAL_OVERRIDE",
                severity=Severity.WARNING,
                message=message,
                related_ids=[*uncond_ids, *cond_ids],
            )
        )

    components: list[set[str]] = []
    unvisited = set(rule_symbol_sets)
    while unvisited:
        seed = unvisited.pop()
        component = {seed}
        frontier = [seed]
        while frontier:
            current = frontier.pop()
            connected = {
                candidate
                for candidate in unvisited
                if rule_symbol_sets[current] & rule_symbol_sets[candidate]
            }
            unvisited -= connected
            component |= connected
            frontier.extend(connected)
        components.append(component)
    if len(components) > 1:
        findings.append(
            LintFinding(
                code="DISCONNECTED_RULE_COMPONENTS",
                severity=Severity.INFO,
                message=f"Policy contains {len(components)} disconnected rule components.",
                related_ids=sorted(item for component in components for item in component),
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
