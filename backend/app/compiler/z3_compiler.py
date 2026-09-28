from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

import z3

from app.dsl.ast import (
    Expr,
    ExprOp,
    GroupDecl,
    GroupInstantiation,
    PolicyModule,
    Rule,
    SortKind,
    SymbolDecl,
)
from app.dsl.deontic import (
    build_deontic_axiom_rules,
    module_already_has_deontic_axioms,
)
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
    # Shared deontic exclusion contract (must_not_X → ¬may_X / ¬must_X).
    # Verification-time only: not added to the PolicyModule that sink-inference
    # sees. Skip if the caller already attached axiom rules to the module.
    if not module_already_has_deontic_axioms(module):
        for axiom in build_deontic_axiom_rules(module, rule_cls=Rule, expr_cls=Expr):
            rid = axiom.rule_id
            if rid in activations:
                continue
            activation = z3.Bool(f"activate__{rid}")
            activations[rid] = activation
            assertion = compile_expr(axiom.assertion, context)
            rules.append(z3.Implies(activation, assertion))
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


def compile_expr(
    expr: Expr,
    context: Z3Context,
    *,
    group_instantiations: Mapping[str, GroupInstantiation] | None = None,
) -> z3.ExprRef:
    """Compile one Expr to a Z3 term.

    group_instantiations is only ever needed for forall/exists, which never
    appear inside a compiled module's rules (validate_rule forbids it there)
    -- only in a claim's premise/conclusion, compiled per-verification. It is
    threaded through recursively so a forall/exists nested inside e.g. an
    `and` still resolves correctly.
    """
    gi = group_instantiations or {}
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
        return z3.Not(compile_expr(expr.arg, context, group_instantiations=gi))
    if expr.op == ExprOp.AND:
        return z3.And([compile_expr(arg, context, group_instantiations=gi) for arg in expr.args])
    if expr.op == ExprOp.OR:
        return z3.Or([compile_expr(arg, context, group_instantiations=gi) for arg in expr.args])
    if expr.op == ExprOp.IMPLIES:
        return z3.Implies(
            compile_expr(expr.antecedent, context, group_instantiations=gi),
            compile_expr(expr.consequent, context, group_instantiations=gi),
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
        left = compile_expr(expr.left, context, group_instantiations=gi)
        right = compile_expr(expr.right, context, group_instantiations=gi)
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
        return z3.Sum([compile_expr(arg, context, group_instantiations=gi) for arg in expr.args])
    if expr.op == ExprOp.MUL:
        args = [compile_expr(arg, context, group_instantiations=gi) for arg in expr.args]
        is_real = any(arg.sort() == z3.RealSort() for arg in args)
        result: z3.ArithRef = z3.RealVal(1) if is_real else z3.IntVal(1)
        for arg in args:
            result = result * arg
        return result
    if expr.op in (ExprOp.FORALL, ExprOp.EXISTS):
        return _compile_quantifier(expr, gi)
    raise ValueError(f"unsupported op {expr.op}")


def _compile_quantifier(expr: Expr, gi: Mapping[str, GroupInstantiation]) -> z3.BoolRef:
    instantiation = gi.get(expr.group_id or "")
    if instantiation is None:
        # validate_group_instantiations already rejects this before compilation
        # is ever reached; this is a defensive backstop, not the primary check.
        raise ValueError(f"no GroupInstantiation supplied for group {expr.group_id!r}")

    member_terms: list[z3.BoolRef] = []
    for member in instantiation.members:
        known = dict(member.values)
        if expr.attribute in known:
            member_terms.append(z3.BoolVal(known[expr.attribute]))
        else:
            # Unknown for this member: a genuinely free variable, named by
            # (group, member, attribute) so repeated references to the same
            # unknown -- e.g. once in the premise, once in the conclusion --
            # resolve to the identical Z3 variable rather than independent
            # fresh ones.
            member_terms.append(
                z3.Bool(f"__group__{expr.group_id}__{member.member_id}__{expr.attribute}")
            )

    if expr.op == ExprOp.FORALL:
        # Universally quantifying over zero members is vacuously true.
        return z3.And(member_terms) if member_terms else z3.BoolVal(True)
    # Existentially quantifying over zero members is vacuously false: no
    # witness can exist.
    return z3.Or(member_terms) if member_terms else z3.BoolVal(False)


def decode_group_assignments(
    group_instantiations: Mapping[str, GroupInstantiation],
    groups: Mapping[str, GroupDecl],
    model: z3.ModelRef,
) -> dict[str, bool]:
    """Decode the synthetic per-member Bool variables _compile_quantifier
    created for unknown group-member attributes, so the independent evaluator
    can see what Z3 chose for them. Known attribute values need no entry here
    -- the evaluator reads those directly off the GroupInstantiation, exactly
    as the compiler does; this only covers the genuinely free variables.
    """
    decoded: dict[str, bool] = {}
    for group_id, instantiation in group_instantiations.items():
        group = groups.get(group_id)
        if group is None:
            continue
        for member in instantiation.members:
            known_attrs = {name for name, _ in member.values}
            for attribute in group.attributes:
                if attribute in known_attrs:
                    continue
                key = f"__group__{group_id}__{member.member_id}__{attribute}"
                value = model.eval(z3.Bool(key), model_completion=True)
                decoded[key] = z3.is_true(value)
    return decoded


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
