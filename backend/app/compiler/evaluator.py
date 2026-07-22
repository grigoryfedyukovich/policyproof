from __future__ import annotations

from fractions import Fraction
from typing import Any

from app.dsl.ast import Expr, ExprOp, PolicyModule, Rule, SortKind, SymbolDecl


class EvaluationError(ValueError):
    pass


def evaluate(expr: Expr, assignment: dict[str, Any]) -> Any:
    if expr.op == ExprOp.REF:
        if expr.symbol_id not in assignment:
            raise EvaluationError(f"missing assignment for {expr.symbol_id}")
        return assignment[expr.symbol_id]
    if expr.op == ExprOp.BOOL:
        return expr.bool_value
    if expr.op == ExprOp.INT:
        return expr.int_value
    if expr.op == ExprOp.REAL:
        return expr.real_value.as_fraction()
    if expr.op == ExprOp.ENUM:
        return expr.enum_member
    if expr.op == ExprOp.NOT:
        return not bool(evaluate(expr.arg, assignment))
    if expr.op == ExprOp.AND:
        return all(bool(evaluate(arg, assignment)) for arg in expr.args)
    if expr.op == ExprOp.OR:
        return any(bool(evaluate(arg, assignment)) for arg in expr.args)
    if expr.op == ExprOp.IMPLIES:
        return (not bool(evaluate(expr.antecedent, assignment))) or bool(
            evaluate(expr.consequent, assignment)
        )
    if expr.op in {
        ExprOp.EQ,
        ExprOp.NE,
        ExprOp.LT,
        ExprOp.LE,
        ExprOp.GT,
        ExprOp.GE,
        ExprOp.SUB,
        ExprOp.DIV,
    }:
        left = evaluate(expr.left, assignment)
        right = evaluate(expr.right, assignment)
        if expr.op == ExprOp.EQ:
            return left == right
        if expr.op == ExprOp.NE:
            return left != right
        if expr.op == ExprOp.LT:
            return left < right
        if expr.op == ExprOp.LE:
            return left <= right
        if expr.op == ExprOp.GT:
            return left > right
        if expr.op == ExprOp.GE:
            return left >= right
        if expr.op == ExprOp.SUB:
            return left - right
        if right == 0:
            raise EvaluationError("division by zero")
        return (
            Fraction(left, right)
            if isinstance(left, int) and isinstance(right, int)
            else left / right
        )
    if expr.op == ExprOp.ADD:
        return sum((evaluate(arg, assignment) for arg in expr.args), start=0)
    if expr.op == ExprOp.MUL:
        values = [evaluate(arg, assignment) for arg in expr.args]
        result: int | Fraction = (
            Fraction(1, 1) if any(isinstance(value, Fraction) for value in values) else 1
        )
        for value in values:
            result *= value
        return result
    raise EvaluationError(f"unsupported op {expr.op}")


def evaluate_rule(rule: Rule, assignment: dict[str, Any]) -> bool:
    guard = bool(evaluate(rule.guard, assignment))
    excepted = any(bool(evaluate(item, assignment)) for item in rule.exceptions)
    return (not guard) or excepted or bool(evaluate(rule.assertion, assignment))


def get_assignment_failures(
    module: PolicyModule,
    assignment: dict[str, Any],
) -> list[str]:
    """Return deterministic assignment and rule-evaluation failures."""

    failures: list[str] = []
    enum_members = {
        declaration.enum_id: set(declaration.members)
        for declaration in module.declarations
        if declaration.kind == "enum"
    }
    for declaration in module.declarations:
        if not isinstance(declaration, SymbolDecl):
            continue
        if declaration.symbol_id not in assignment:
            failures.append(f"missing symbol {declaration.symbol_id}")
            continue
        value = assignment[declaration.symbol_id]
        if declaration.sort.kind == SortKind.BOOL and not isinstance(value, bool):
            failures.append(f"{declaration.symbol_id} must be Bool")
        elif declaration.sort.kind == SortKind.INT and (
            not isinstance(value, int) or isinstance(value, bool)
        ):
            failures.append(f"{declaration.symbol_id} must be Int")
        elif declaration.sort.kind == SortKind.REAL and not isinstance(
            value,
            (int, Fraction),
        ):
            failures.append(f"{declaration.symbol_id} must be Real")
        elif declaration.sort.kind == SortKind.ENUM:
            if not isinstance(value, str):
                failures.append(f"{declaration.symbol_id} must be Enum member")
            elif value not in enum_members.get(declaration.sort.enum_id, set()):
                failures.append(f"{declaration.symbol_id} has unknown enum member {value!r}")
        if declaration.bounds and isinstance(value, (int, Fraction)):
            if declaration.bounds.minimum is not None and value < Fraction(
                declaration.bounds.minimum
            ):
                failures.append(
                    f"{declaration.symbol_id} is below minimum {declaration.bounds.minimum}"
                )
            if declaration.bounds.maximum is not None and value > Fraction(
                declaration.bounds.maximum
            ):
                failures.append(
                    f"{declaration.symbol_id} is above maximum {declaration.bounds.maximum}"
                )
    for rule in module.rules:
        try:
            if not evaluate_rule(rule, assignment):
                failures.append(f"rule failed: {rule.rule_id}")
        except EvaluationError as error:
            failures.append(f"rule {rule.rule_id}: {error}")
    return failures


def validate_assignment(module: PolicyModule, assignment: dict[str, Any]) -> list[str]:
    """Backward-compatible alias; prefer :func:`get_assignment_failures`."""

    return get_assignment_failures(module, assignment)
