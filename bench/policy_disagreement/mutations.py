"""Enumerate logged, local alternatives to a typed decision expression."""

from __future__ import annotations

from dataclasses import dataclass

from app.dsl.ast import Expr, ExprOp
from app.dsl.typecheck import TypeEnvironment, infer_sort

STRICTNESS = {
    ExprOp.GT: ExprOp.GE,
    ExprOp.GE: ExprOp.GT,
    ExprOp.LT: ExprOp.LE,
    ExprOp.LE: ExprOp.LT,
}
CONNECTIVES = {ExprOp.AND: ExprOp.OR, ExprOp.OR: ExprOp.AND}
CHILDREN = ("arg", "left", "right", "antecedent", "consequent")


@dataclass(frozen=True)
class Edit:
    location: tuple[str | int, ...]
    kind: str
    before: Expr
    after: Expr
    alternative: Expr


def expr_data(expr: Expr) -> dict:
    return expr.model_dump(mode="json", exclude_defaults=True)


def combine(op: ExprOp, args: tuple[Expr, ...]) -> Expr:
    if len(args) == 1:
        return args[0]
    return Expr(op=op, args=args)


def scope_edits(node):
    """Move one condition between a common gate and one disjunct."""
    if node.op == ExprOp.AND and len(node.args) >= 2:
        for grant_index, grant in enumerate(node.args):
            if grant.op != ExprOp.OR or len(grant.args) < 2:
                continue
            for guard_index, guard in enumerate(node.args):
                if grant_index == guard_index:
                    continue
                for branch, selected in enumerate(grant.args):
                    internal = (
                        grant.args[:branch]
                        + (Expr(op=ExprOp.AND, args=(selected, guard)),)
                        + grant.args[branch + 1 :]
                    )
                    outer = tuple(
                        Expr(op=ExprOp.OR, args=internal) if index == grant_index else value
                        for index, value in enumerate(node.args)
                        if index != guard_index
                    )
                    yield "gate_one_branch", combine(ExprOp.AND, outer)
    elif node.op == ExprOp.OR and len(node.args) >= 2:
        for branch, selected in enumerate(node.args):
            if selected.op != ExprOp.AND or len(selected.args) < 2:
                continue
            for index, guard in enumerate(selected.args):
                subrule = combine(ExprOp.AND, selected.args[:index] + selected.args[index + 1 :])
                options = Expr(
                    op=ExprOp.OR, args=node.args[:branch] + (subrule,) + node.args[branch + 1 :]
                )
                yield "gate_all_branches", Expr(op=ExprOp.AND, args=(options, guard))


def local(node: Expr, env: TypeEnvironment):
    if node.op in STRICTNESS:
        yield "boundary_strictness", node.model_copy(update={"op": STRICTNESS[node.op]})
        for side in ("left", "right"):
            term = getattr(node, side)
            if term is not None and term.op == ExprOp.INT:
                for delta, label in ((-1, "down"), (1, "up")):
                    yield (
                        f"integer_bound_{label}",
                        node.model_copy(update={side: Expr.integer(term.int_value + delta)}),
                    )
    if node.op in CONNECTIVES and len(node.args) >= 2:
        yield "and_or", node.model_copy(update={"op": CONNECTIVES[node.op]})
        yield from scope_edits(node)
    if node.op == ExprOp.IMPLIES:
        yield (
            "implication_to_equivalence",
            Expr(op=ExprOp.EQ, left=node.antecedent, right=node.consequent),
        )
    if node.op == ExprOp.EQ and infer_sort(node.left, env).kind.value == "Bool":
        yield (
            "equivalence_to_implication_left",
            Expr(op=ExprOp.IMPLIES, antecedent=node.left, consequent=node.right),
        )
        yield (
            "equivalence_to_implication_right",
            Expr(op=ExprOp.IMPLIES, antecedent=node.right, consequent=node.left),
        )
    if node.op == ExprOp.NOT:
        yield "remove_polarity", node.arg
    if node.op == ExprOp.REF and infer_sort(node, env).kind.value == "Bool":
        yield "reverse_literal", Expr(op=ExprOp.NOT, arg=node)
    if node.op == ExprOp.BOOL:
        yield "reverse_constant", Expr.boolean(not node.bool_value)


def _edits(expr: Expr, env: TypeEnvironment, path: tuple[str | int, ...]):
    for kind, new in local(expr, env):
        yield Edit(path, kind, expr, new, new)
    for key in CHILDREN:
        child = getattr(expr, key)
        if child is None:
            continue
        for edit in _edits(child, env, (*path, key)):
            yield Edit(
                edit.location,
                edit.kind,
                edit.before,
                edit.after,
                expr.model_copy(update={key: edit.alternative}),
            )
    for index, child in enumerate(expr.args):
        for edit in _edits(child, env, (*path, "args", index)):
            args = expr.args[:index] + (edit.alternative,) + expr.args[index + 1 :]
            yield Edit(
                edit.location,
                edit.kind,
                edit.before,
                edit.after,
                expr.model_copy(update={"args": args}),
            )


def edits(expr: Expr, env: TypeEnvironment):
    """Preserve multiplicity and provenance. The caller groups behavior after validation."""
    if infer_sort(expr, env).kind.value != "Bool":
        raise ValueError("the original must be a Boolean decision")
    return _edits(expr, env, ())
