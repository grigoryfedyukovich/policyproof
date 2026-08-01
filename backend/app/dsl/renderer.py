from __future__ import annotations

from collections.abc import Mapping

from app.dsl.ast import AliasDecl, Expr, ExprOp, PolicyModule, Rule, SymbolDecl

PRECEDENCE = {
    ExprOp.IMPLIES: 1,
    ExprOp.OR: 2,
    ExprOp.AND: 3,
    ExprOp.EQ: 4,
    ExprOp.NE: 4,
    ExprOp.LT: 4,
    ExprOp.LE: 4,
    ExprOp.GT: 4,
    ExprOp.GE: 4,
    ExprOp.ADD: 5,
    ExprOp.SUB: 5,
    ExprOp.MUL: 6,
    ExprOp.DIV: 6,
    ExprOp.NOT: 7,
}
SYMBOLS = {
    ExprOp.EQ: "=",
    ExprOp.NE: "!=",
    ExprOp.LT: "<",
    ExprOp.LE: "<=",
    ExprOp.GT: ">",
    ExprOp.GE: ">=",
    ExprOp.SUB: "-",
    ExprOp.DIV: "/",
}


def render_expr(
    expr: Expr,
    parent_precedence: int = 0,
    name_map: Mapping[str, str] | None = None,
) -> str:
    """Render an expression without changing its parse tree.

    ``name_map`` lets module rendering expose author-facing names while retaining
    stable IDs in the canonical AST. Standalone rendering falls back to IDs.
    """

    if expr.op == ExprOp.REF:
        return (name_map or {}).get(expr.symbol_id, expr.symbol_id)
    if expr.op == ExprOp.BOOL:
        return "TRUE" if expr.bool_value else "FALSE"
    if expr.op == ExprOp.INT:
        return str(expr.int_value)
    if expr.op == ExprOp.REAL:
        value = expr.real_value
        return (
            str(value.numerator)
            if value.denominator == 1
            else f"{value.numerator}/{value.denominator}"
        )
    if expr.op == ExprOp.ENUM:
        return f"{expr.enum_id}.{expr.enum_member}"
    if expr.op == ExprOp.FORALL:
        return f"FOR ALL members OF {expr.group_id}: {expr.attribute}"
    if expr.op == ExprOp.EXISTS:
        return f"EXISTS a member OF {expr.group_id}: {expr.attribute}"
    if expr.op == ExprOp.NOT:
        text = f"NOT {render_expr(expr.arg, PRECEDENCE[expr.op], name_map)}"
    elif expr.op in {ExprOp.AND, ExprOp.OR, ExprOp.ADD, ExprOp.MUL}:
        separator = {
            ExprOp.AND: " AND ",
            ExprOp.OR: " OR ",
            ExprOp.ADD: " + ",
            ExprOp.MUL: " * ",
        }[expr.op]
        text = separator.join(render_expr(arg, PRECEDENCE[expr.op], name_map) for arg in expr.args)
    elif expr.op == ExprOp.IMPLIES:
        precedence = PRECEDENCE[ExprOp.IMPLIES]
        # Implication is right-associative. A left-nested implication therefore
        # needs parentheses to preserve ``(A -> B) -> C``.
        text = (
            f"{render_expr(expr.antecedent, precedence + 1, name_map)}"
            f" IMPLIES "
            f"{render_expr(expr.consequent, precedence, name_map)}"
        )
    else:
        precedence = PRECEDENCE[expr.op]
        text = (
            f"{render_expr(expr.left, precedence, name_map)} "
            f"{SYMBOLS[expr.op]} "
            f"{render_expr(expr.right, precedence + 1, name_map)}"
        )
    if PRECEDENCE.get(expr.op, 99) < parent_precedence:
        return f"({text})"
    return text


def render_rule(rule: Rule, name_map: Mapping[str, str] | None = None) -> str:
    lines = [
        f'RULE {rule.rule_id} "{rule.name}"',
        f"WHEN {render_expr(rule.guard, name_map=name_map)}",
    ]
    for exception in rule.exceptions:
        lines.append(f"EXCEPT WHEN {render_expr(exception, name_map=name_map)}")
    lines.append(f"ASSERT {render_expr(rule.assertion, name_map=name_map)}")
    if rule.provenance:
        lines.append("SOURCE " + ", ".join(item.span_id for item in rule.provenance))
    return "\n".join(lines)


def render_module(module: PolicyModule) -> str:
    name_map = {
        item.symbol_id: item.name for item in module.declarations if isinstance(item, SymbolDecl)
    }
    declarations: list[str] = []
    for item in module.declarations:
        if item.kind == "enum":
            declarations.append(f"ENUM {item.enum_id} = {{" + ", ".join(item.members) + "}")
        elif isinstance(item, SymbolDecl):
            sort = item.sort.kind.value + (f"({item.sort.enum_id})" if item.sort.enum_id else "")
            declarations.append(
                f"SYMBOL {item.symbol_id}: {sort}  # {item.name}: {item.description}"
            )
        elif isinstance(item, AliasDecl):
            suffix = f"  # {item.description}" if item.description else ""
            declarations.append(
                f'ALIAS {item.alias_id} "{item.name}" -> {item.target_symbol_id}{suffix}'
            )
        elif item.kind == "group":
            attrs = ", ".join(item.attributes)
            declarations.append(f"GROUP {item.group_id} {{{attrs}}}  # {item.name}")
    rules = "\n\n".join(render_rule(rule, name_map) for rule in module.rules)
    return (
        f"MODULE {module.module_id}\n" + "\n".join(declarations) + ("\n\n" + rules if rules else "")
    )
