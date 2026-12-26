"""Compile and compare registered total Boolean decisions over bounded inputs."""

from __future__ import annotations

import ast
from itertools import product

import z3
from app.compiler.z3_compiler import Z3Context, compile_expr
from app.dsl.ast import Expr, ExprOp

from .design import CEDAR_FIELDS, SARA_VOCABULARY, WITNESS_SCOPE

COMPARISONS = {
    ast.Eq: ExprOp.EQ,
    ast.NotEq: ExprOp.NE,
    ast.Lt: ExprOp.LT,
    ast.LtE: ExprOp.LE,
    ast.Gt: ExprOp.GT,
    ast.GtE: ExprOp.GE,
}
INTEGER_FIELDS = {"tax_year", "agi_usd"}


def parse_node(node, fields):
    if isinstance(node, ast.Name) and node.id in fields:
        return Expr.ref(node.id), fields[node.id]
    if isinstance(node, ast.Constant):
        if type(node.value) is bool:
            return Expr.boolean(node.value), bool
        if type(node.value) is int and abs(node.value) <= 1_000_000:
            return Expr.integer(node.value), int
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        arg = parse_node(node.operand, fields)
        if arg[1] is bool:
            return Expr(op=ExprOp.NOT, arg=arg[0]), bool
    if isinstance(node, ast.BoolOp):
        args = [parse_node(value, fields) for value in node.values]
        if all(kind is bool for _, kind in args):
            operator = ExprOp.AND if isinstance(node.op, ast.And) else ExprOp.OR
            return Expr(op=operator, args=tuple(expr for expr, _ in args)), bool
    if isinstance(node, ast.Compare):
        args = [parse_node(value, fields) for value in [node.left, *node.comparators]]
        clauses = []
        for operator, (left, left_type), (right, right_type) in zip(
            node.ops, args[:-1], args[1:], strict=True
        ):
            op = COMPARISONS.get(type(operator))
            if (
                op is None
                or left_type is not right_type
                or (left_type is bool and op not in (ExprOp.EQ, ExprOp.NE))
            ):
                raise ValueError("comparison has an unsupported operator or operand types")
            clauses.append(Expr(op=op, left=left, right=right))
        return (clauses[0] if len(clauses) == 1 else Expr(op=ExprOp.AND, args=tuple(clauses))), bool
    raise ValueError("expected an expression in the registered Boolean language")


def formula(text, fields):
    if type(text) is not str or len(text) > 2000:
        raise ValueError("invalid formula length or type")
    try:
        tree = ast.parse(text.strip(), mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 180:
            raise ValueError("formula exceeds node limit")
        expr, kind = parse_node(tree.body, fields)
        if kind is not bool:
            raise ValueError("decision is not Boolean")
        return expr
    except (SyntaxError, RecursionError) as error:
        raise ValueError("invalid formula syntax") from error


def profile_id(facts):
    return "".join(str(int(facts[key])) for key in CEDAR_FIELDS)


class Domain:
    def __init__(self, family):
        self.family = family
        names = CEDAR_FIELDS if family == "cedar" else SARA_VOCABULARY
        self.fields = {name: int if name in INTEGER_FIELDS else bool for name in names}
        self.variables = {
            name: z3.Int(name) if kind is int else z3.Bool(name)
            for name, kind in self.fields.items()
        }
        self.context = Z3Context(self.variables, {})
        self.constraints = []
        if family == "sara":
            year, income = self.variables["tax_year"], self.variables["agi_usd"]
            self.constraints = [
                year >= 2013,
                year <= 2030,
                income >= 0,
                income <= 700000,
                z3.Not(z3.And(self.variables["joint_return"], self.variables["surviving_spouse"])),
            ]

    def term(self, text):
        return compile_expr(formula(text, self.fields), self.context)

    def check_facts(self, facts):
        if not isinstance(facts, dict) or any(
            name not in self.fields or type(value) is not self.fields[name]
            for name, value in facts.items()
        ):
            raise ValueError("facts use unknown fields or incorrect types")
        return [self.variables[name] == value for name, value in facts.items()]

    def solver(self, *constraints):
        solver = z3.Solver()
        solver.set(timeout=2000)
        solver.add(*self.constraints, *constraints)
        return solver

    def check(self, solver):
        status = solver.check()
        if status == z3.unknown:
            raise RuntimeError(f"solver unresolved: {solver.reason_unknown()}")
        return status == z3.sat

    def verdict(self, text, facts):
        decision = self.term(text)
        premise = self.check_facts(facts)
        yes = self.check(self.solver(*premise, decision))
        no = self.check(self.solver(*premise, z3.Not(decision)))
        return {
            (True, False): "yes",
            (False, True): "no",
            (True, True): "open",
            (False, False): "inconsistent",
        }[yes, no]

    def development(self):
        if self.family == "sara":
            return z3.Or(
                *(
                    self.variables["tax_year"] == year
                    for year in WITNESS_SCOPE["sara"]["development_years"]
                )
            )
        reserved = WITNESS_SCOPE["cedar"]["reserved_groups"]
        return z3.And(
            *(
                z3.Not(
                    z3.And(
                        *(
                            self.variables[key] == (bit == "1")
                            for key, bit in zip(CEDAR_FIELDS[:3], group, strict=True)
                        )
                    )
                )
                for group in reserved
            )
        )

    def witness(self, pair, excluded=()):
        for target, (left, right) in pair.items():
            first, second = self.term(left), self.term(right)
            blocks = [z3.Not(z3.And(*self.check_facts(facts))) for facts in excluded]
            solver = self.solver(self.development(), z3.Xor(first, second), *blocks)
            if self.check(solver):
                model = solver.model()
                facts = {
                    name: (z3.is_true(value) if self.fields[name] is bool else value.as_long())
                    for name, var in self.variables.items()
                    for value in [model.eval(var, model_completion=True)]
                }
                choices = [self.verdict(text, facts) for text in (left, right)]
                if set(choices) != {"yes", "no"}:
                    raise RuntimeError("distinguishing assignment failed replay")
                return {"target": target, "facts": facts, "verdicts": choices}
        return None

    def cedar_profiles(self, heldout):
        reserved = WITNESS_SCOPE["cedar"]["reserved_groups"]
        for values in product((False, True), repeat=len(CEDAR_FIELDS)):
            facts = dict(zip(CEDAR_FIELDS, values, strict=True))
            if (profile_id(facts)[:3] in reserved) == heldout:
                yield facts
