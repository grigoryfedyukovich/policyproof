from __future__ import annotations

from app.dsl.ast import Expr, ExprOp, PolicyModule, Rule


PRECEDENCE = {
    ExprOp.IMPLIES: 1, ExprOp.OR: 2, ExprOp.AND: 3,
    ExprOp.EQ: 4, ExprOp.NE: 4, ExprOp.LT: 4, ExprOp.LE: 4, ExprOp.GT: 4, ExprOp.GE: 4,
    ExprOp.ADD: 5, ExprOp.SUB: 5, ExprOp.MUL: 6, ExprOp.DIV: 6, ExprOp.NOT: 7,
}
SYMBOLS = {
    ExprOp.EQ: "=", ExprOp.NE: "!=", ExprOp.LT: "<", ExprOp.LE: "<=",
    ExprOp.GT: ">", ExprOp.GE: ">=", ExprOp.SUB: "-", ExprOp.DIV: "/",
}


def render_expr(expr: Expr, parent_precedence: int = 0) -> str:
    if expr.op == ExprOp.REF:
        return expr.symbol_id
    if expr.op == ExprOp.BOOL:
        return "TRUE" if expr.bool_value else "FALSE"
    if expr.op == ExprOp.INT:
        return str(expr.int_value)
    if expr.op == ExprOp.REAL:
        value = expr.real_value
        return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"
    if expr.op == ExprOp.ENUM:
        return f"{expr.enum_id}.{expr.enum_member}"
    if expr.op == ExprOp.NOT:
        text = f"NOT {render_expr(expr.arg, PRECEDENCE[expr.op])}"
    elif expr.op in {ExprOp.AND, ExprOp.OR, ExprOp.ADD, ExprOp.MUL}:
        separator = {ExprOp.AND: " AND ", ExprOp.OR: " OR ", ExprOp.ADD: " + ", ExprOp.MUL: " * "}[expr.op]
        text = separator.join(render_expr(arg, PRECEDENCE[expr.op]) for arg in expr.args)
    elif expr.op == ExprOp.IMPLIES:
        text = f"{render_expr(expr.antecedent, 1)} IMPLIES {render_expr(expr.consequent, 1)}"
    else:
        text = f"{render_expr(expr.left, PRECEDENCE[expr.op])} {SYMBOLS[expr.op]} {render_expr(expr.right, PRECEDENCE[expr.op] + 1)}"
    if PRECEDENCE.get(expr.op, 99) < parent_precedence:
        return f"({text})"
    return text


def render_rule(rule: Rule) -> str:
    lines = [f"RULE {rule.rule_id} \"{rule.name}\"", f"WHEN {render_expr(rule.guard)}"]
    for exception in rule.exceptions:
        lines.append(f"EXCEPT WHEN {render_expr(exception)}")
    lines.append(f"ASSERT {render_expr(rule.assertion)}")
    if rule.provenance:
        lines.append("SOURCE " + ", ".join(item.span_id for item in rule.provenance))
    return "\n".join(lines)


def render_module(module: PolicyModule) -> str:
    declarations: list[str] = []
    for item in module.declarations:
        if item.kind == "enum":
            declarations.append(f"ENUM {item.enum_id} = {{" + ", ".join(item.members) + "}")
        else:
            sort = item.sort.kind.value + (f"({item.sort.enum_id})" if item.sort.enum_id else "")
            declarations.append(f"SYMBOL {item.symbol_id}: {sort}  # {item.description}")
    rules = "\n\n".join(render_rule(rule) for rule in module.rules)
    return f"MODULE {module.module_id}\n" + "\n".join(declarations) + ("\n\n" + rules if rules else "")
