from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Any

import z3

from app.dsl.ast import Expr, ExprOp, PolicyModule, SortKind, SymbolDecl
from app.dsl.hashes import module_semantic_hash
from app.dsl.typecheck import TypeEnvironment, validate_module


@dataclass(frozen=True)
class Z3Context:
    symbols: dict[str, z3.ExprRef]
    enums: dict[str, dict[str, int]]


@dataclass(frozen=True)
class CompiledPolicy:
    module: PolicyModule
    env: TypeEnvironment
    context: Z3Context
    base_constraints: list[z3.BoolRef]
    rule_constraints: list[z3.BoolRef]
    activations: dict[str, z3.BoolRef]
    semantic_hash: str

    @property
    def all_constraints(self) -> list[z3.BoolRef]:
        return self.base_constraints + self.rule_constraints


def _z3_sort(symbol: SymbolDecl, enums: dict[str, dict[str, int]]) -> z3.SortRef:
    if symbol.sort.kind == SortKind.BOOL:
        return z3.BoolSort()
    if symbol.sort.kind == SortKind.INT:
        return z3.IntSort()
    if symbol.sort.kind == SortKind.REAL:
        return z3.RealSort()
    if symbol.sort.kind == SortKind.ENUM:
        if symbol.sort.enum_id not in enums:
            raise ValueError(f"unknown enum {symbol.sort.enum_id}")
        return z3.IntSort()
    raise ValueError(symbol.sort.kind)


def compile_policy(
    module: PolicyModule,
    *,
    env: TypeEnvironment | None = None,
) -> CompiledPolicy:
    validated_env = env or validate_module(module)
    enum_values = {
        enum_id: {member: index for index, member in enumerate(enum.members)}
        for enum_id, enum in validated_env.enums.items()
    }
    symbols = {
        symbol_id: z3.Const(symbol_id, _z3_sort(symbol, enum_values))
        for symbol_id, symbol in validated_env.symbols.items()
    }
    context = Z3Context(symbols=symbols, enums=enum_values)
    base: list[z3.BoolRef] = []
    for symbol_id, declaration in validated_env.symbols.items():
        variable = symbols[symbol_id]
        if declaration.sort.kind == SortKind.ENUM:
            members = enum_values[declaration.sort.enum_id]
            base.append(z3.Or([variable == value for value in members.values()]))
        if declaration.bounds:
            if declaration.bounds.minimum is not None:
                base.append(
                    variable
                    >= _bound_value(
                        Fraction(declaration.bounds.minimum),
                        declaration.sort.kind,
                    )
                )
            if declaration.bounds.maximum is not None:
                base.append(
                    variable
                    <= _bound_value(
                        Fraction(declaration.bounds.maximum),
                        declaration.sort.kind,
                    )
                )
    activations: dict[str, z3.BoolRef] = {}
    rules: list[z3.BoolRef] = []
    for rule in module.rules:
        activation = z3.Bool(f"activate__{rule.rule_id}")
        activations[rule.rule_id] = activation
        guard = compile_expr(rule.guard, context)
        excepted = (
            z3.Or([compile_expr(item, context) for item in rule.exceptions])
            if rule.exceptions
            else z3.BoolVal(False)
        )
        assertion = compile_expr(rule.assertion, context)
        rules.append(
            z3.Implies(
                activation,
                z3.Implies(z3.And(guard, z3.Not(excepted)), assertion),
            )
        )
    return CompiledPolicy(
        module=module,
        env=validated_env,
        context=context,
        base_constraints=base,
        rule_constraints=rules,
        activations=activations,
        semantic_hash=module_semantic_hash(module),
    )


def _fraction_value(value: Fraction) -> z3.ArithRef:
    return z3.Q(value.numerator, value.denominator)


def _bound_value(value: Fraction, sort_kind: SortKind) -> z3.ArithRef:
    if sort_kind == SortKind.INT:
        if value.denominator != 1:
            raise ValueError("integer bounds must be integral")
        return z3.IntVal(value.numerator)
    return _fraction_value(value)


def _as_real(value: z3.ArithRef) -> z3.ArithRef:
    return z3.ToReal(value) if value.sort() == z3.IntSort() else value


def compile_expr(expr: Expr, context: Z3Context) -> z3.ExprRef:
    if expr.op == ExprOp.REF:
        return context.symbols[expr.symbol_id]
    if expr.op == ExprOp.BOOL:
        return z3.BoolVal(expr.bool_value)
    if expr.op == ExprOp.INT:
        return z3.IntVal(expr.int_value)
    if expr.op == ExprOp.REAL:
        return _fraction_value(expr.real_value.as_fraction())
    if expr.op == ExprOp.ENUM:
        return z3.IntVal(context.enums[expr.enum_id][expr.enum_member])
    if expr.op == ExprOp.NOT:
        return z3.Not(compile_expr(expr.arg, context))
    if expr.op == ExprOp.AND:
        return z3.And([compile_expr(arg, context) for arg in expr.args])
    if expr.op == ExprOp.OR:
        return z3.Or([compile_expr(arg, context) for arg in expr.args])
    if expr.op == ExprOp.IMPLIES:
        return z3.Implies(
            compile_expr(expr.antecedent, context),
            compile_expr(expr.consequent, context),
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
        left = compile_expr(expr.left, context)
        right = compile_expr(expr.right, context)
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
        # The DSL defines DIV as exact Real division even when both operands are
        # Int-sort expressions. Explicit coercion keeps Z3 aligned with the
        # independent Fraction-based evaluator.
        return _as_real(left) / _as_real(right)
    if expr.op == ExprOp.ADD:
        return z3.Sum([compile_expr(arg, context) for arg in expr.args])
    if expr.op == ExprOp.MUL:
        args = [compile_expr(arg, context) for arg in expr.args]
        is_real = any(arg.sort() == z3.RealSort() for arg in args)
        result: z3.ArithRef = z3.RealVal(1) if is_real else z3.IntVal(1)
        for arg in args:
            result = result * arg
        return result
    raise ValueError(f"unsupported op {expr.op}")


def decode_model(compiled: CompiledPolicy, model: z3.ModelRef) -> dict[str, Any]:
    assignment: dict[str, Any] = {}
    for symbol_id, declaration in compiled.env.symbols.items():
        value = model.eval(
            compiled.context.symbols[symbol_id],
            model_completion=True,
        )
        if declaration.sort.kind == SortKind.BOOL:
            assignment[symbol_id] = z3.is_true(value)
        elif declaration.sort.kind == SortKind.INT:
            assignment[symbol_id] = value.as_long()
        elif declaration.sort.kind == SortKind.REAL:
            assignment[symbol_id] = Fraction(
                value.numerator_as_long(),
                value.denominator_as_long(),
            )
        elif declaration.sort.kind == SortKind.ENUM:
            ordinal = value.as_long()
            reverse = {
                index: member
                for member, index in compiled.context.enums[declaration.sort.enum_id].items()
            }
            assignment[symbol_id] = reverse[ordinal]
    return assignment
