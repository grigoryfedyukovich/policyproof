from __future__ import annotations

import hashlib
import json

from app.dsl.ast import Expr, ExprOp, Rational, Rule

COMMUTATIVE = {ExprOp.AND, ExprOp.OR, ExprOp.ADD, ExprOp.MUL}


def canonicalize_expr(expr: Expr) -> Expr:
    if expr.op == ExprOp.NOT:
        arg = canonicalize_expr(expr.arg)
        if arg.op == ExprOp.NOT:
            return canonicalize_expr(arg.arg)
        return Expr(op=ExprOp.NOT, arg=arg)
    if expr.op in COMMUTATIVE:
        items: list[Expr] = []
        for arg in expr.args:
            canonical = canonicalize_expr(arg)
            if canonical.op == expr.op:
                items.extend(canonical.args)
            else:
                items.append(canonical)
        # Repeating a Boolean operand has no effect. Arithmetic counts every occurrence.
        if expr.op in {ExprOp.AND, ExprOp.OR}:
            items = list({semantic_hash(item): item for item in items}.values())
        ordered = tuple(sorted(items, key=semantic_hash))
        if len(ordered) == 1:
            return ordered[0]
        return Expr(op=expr.op, args=ordered)
    if expr.op == ExprOp.IMPLIES:
        return Expr(
            op=expr.op,
            antecedent=canonicalize_expr(expr.antecedent),
            consequent=canonicalize_expr(expr.consequent),
        )
    if expr.op in {ExprOp.GT, ExprOp.GE}:
        normalized_op = ExprOp.LT if expr.op == ExprOp.GT else ExprOp.LE
        return Expr(
            op=normalized_op,
            left=canonicalize_expr(expr.right),
            right=canonicalize_expr(expr.left),
        )
    if expr.left is not None and expr.right is not None:
        left, right = canonicalize_expr(expr.left), canonicalize_expr(expr.right)
        if expr.op in {ExprOp.EQ, ExprOp.NE} and semantic_hash(right) < semantic_hash(left):
            left, right = right, left
        return Expr(op=expr.op, left=left, right=right)
    if expr.op == ExprOp.REAL:
        value = expr.real_value
        return Expr(
            op=ExprOp.REAL,
            real_value=Rational(numerator=value.numerator, denominator=value.denominator),
        )
    return expr


def canonicalize_rule(rule: Rule) -> Rule:
    return rule.model_copy(
        update={
            "guard": canonicalize_expr(rule.guard),
            "exceptions": tuple(
                sorted((canonicalize_expr(item) for item in rule.exceptions), key=semantic_hash)
            ),
            "assertion": canonicalize_expr(rule.assertion),
        }
    )


def semantic_hash(value: Expr | Rule | dict) -> str:
    if isinstance(value, Expr):
        payload = value.model_dump(mode="json", exclude_none=True)
    elif isinstance(value, Rule):
        payload = value.model_dump(
            mode="json",
            exclude_none=True,
            exclude={"name", "provenance", "review_status", "author", "rule_id", "source_relation", "source_condition", "source_outcome", "source_atom_index", "source_quote", "source_transform"},
        )
    else:
        payload = value
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()
