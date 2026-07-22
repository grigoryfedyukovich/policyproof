from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from app.dsl.ast import (
    BOOL, INT, REAL, DeclarationStatus, EnumDecl, Expr, ExprOp, PolicyModule, ReviewStatus, Rule, Sort, SortKind, SymbolDecl,
)


class DSLValidationError(ValueError):
    pass


@dataclass(frozen=True)
class TypeEnvironment:
    symbols: dict[str, SymbolDecl]
    enums: dict[str, EnumDecl]

    @classmethod
    def from_module(cls, module: PolicyModule) -> "TypeEnvironment":
        symbols: dict[str, SymbolDecl] = {}
        enums: dict[str, EnumDecl] = {}
        declaration_ids: set[str] = set()
        names: set[str] = set()
        aliases: dict[str, str] = {}
        for declaration in module.declarations:
            identifier = declaration.enum_id if isinstance(declaration, EnumDecl) else declaration.symbol_id
            if identifier in declaration_ids:
                raise DSLValidationError(f"duplicate declaration id: {identifier}")
            declaration_ids.add(identifier)
            if declaration.name in names:
                raise DSLValidationError(f"duplicate declaration name: {declaration.name}")
            names.add(declaration.name)
            if isinstance(declaration, EnumDecl):
                enums[declaration.enum_id] = declaration
            else:
                symbols[declaration.symbol_id] = declaration
                for alias in declaration.aliases:
                    normalized = alias.casefold().strip()
                    if normalized in aliases and aliases[normalized] != declaration.symbol_id:
                        raise DSLValidationError(f"ambiguous alias: {alias}")
                    aliases[normalized] = declaration.symbol_id
        return cls(symbols=symbols, enums=enums)


def _is_numeric(sort: Sort) -> bool:
    return sort.kind in {SortKind.INT, SortKind.REAL}


def _promote(left: Sort, right: Sort) -> Sort:
    if not _is_numeric(left) or not _is_numeric(right):
        raise DSLValidationError(f"numeric operands required, got {left.kind} and {right.kind}")
    return REAL if SortKind.REAL in {left.kind, right.kind} else INT


def _compatible(left: Sort, right: Sort) -> bool:
    if left == right:
        return True
    return _is_numeric(left) and _is_numeric(right)


def infer_sort(expr: Expr, env: TypeEnvironment, *, depth: int = 0, max_depth: int = 64) -> Sort:
    if depth > max_depth:
        raise DSLValidationError(f"expression exceeds max depth {max_depth}")
    recurse = lambda item: infer_sort(item, env, depth=depth + 1, max_depth=max_depth)

    if expr.op == ExprOp.REF:
        if expr.symbol_id not in env.symbols:
            raise DSLValidationError(f"unknown symbol: {expr.symbol_id}")
        return env.symbols[expr.symbol_id].sort
    if expr.op == ExprOp.BOOL:
        return BOOL
    if expr.op == ExprOp.INT:
        return INT
    if expr.op == ExprOp.REAL:
        return REAL
    if expr.op == ExprOp.ENUM:
        enum = env.enums.get(expr.enum_id or "")
        if enum is None:
            raise DSLValidationError(f"unknown enum: {expr.enum_id}")
        if expr.enum_member not in enum.members:
            raise DSLValidationError(f"unknown member {expr.enum_member!r} for enum {enum.enum_id}")
        return Sort(kind=SortKind.ENUM, enum_id=enum.enum_id)
    if expr.op == ExprOp.NOT:
        _expect(recurse(expr.arg), BOOL, expr.op)
        return BOOL
    if expr.op in {ExprOp.AND, ExprOp.OR}:
        for arg in expr.args:
            _expect(recurse(arg), BOOL, expr.op)
        return BOOL
    if expr.op == ExprOp.IMPLIES:
        _expect(recurse(expr.antecedent), BOOL, expr.op)
        _expect(recurse(expr.consequent), BOOL, expr.op)
        return BOOL
    if expr.op in {ExprOp.EQ, ExprOp.NE}:
        left, right = recurse(expr.left), recurse(expr.right)
        if not _compatible(left, right):
            raise DSLValidationError(f"incompatible equality sorts: {left} and {right}")
        return BOOL
    if expr.op in {ExprOp.LT, ExprOp.LE, ExprOp.GT, ExprOp.GE}:
        _promote(recurse(expr.left), recurse(expr.right))
        return BOOL
    if expr.op in {ExprOp.ADD, ExprOp.MUL}:
        result = recurse(expr.args[0])
        for arg in expr.args[1:]:
            result = _promote(result, recurse(arg))
        if not _is_numeric(result):
            raise DSLValidationError(f"{expr.op} requires numeric arguments")
        return result
    if expr.op == ExprOp.SUB:
        return _promote(recurse(expr.left), recurse(expr.right))
    if expr.op == ExprOp.DIV:
        left, right = recurse(expr.left), recurse(expr.right)
        _promote(left, right)
        if expr.right.op == ExprOp.INT and expr.right.int_value == 0:
            raise DSLValidationError("static division by zero")
        if expr.right.op == ExprOp.REAL and expr.right.real_value.as_fraction() == 0:
            raise DSLValidationError("static division by zero")
        return REAL
    raise DSLValidationError(f"unsupported operation: {expr.op}")


def _expect(actual: Sort, expected: Sort, op: ExprOp) -> None:
    if actual != expected:
        raise DSLValidationError(f"{op} requires {expected.kind}, got {actual.kind}")


def validate_rule(rule: Rule, env: TypeEnvironment) -> None:
    _expect(infer_sort(rule.guard, env), BOOL, ExprOp.IMPLIES)
    for exception in rule.exceptions:
        _expect(infer_sort(exception, env), BOOL, ExprOp.NOT)
    _expect(infer_sort(rule.assertion, env), BOOL, ExprOp.IMPLIES)


def validate_module(module: PolicyModule, *, require_publishable: bool = False) -> TypeEnvironment:
    env = TypeEnvironment.from_module(module)
    rule_ids: set[str] = set()
    for symbol in env.symbols.values():
        if symbol.sort.kind == SortKind.ENUM and symbol.sort.enum_id not in env.enums:
            raise DSLValidationError(f"symbol {symbol.symbol_id} references unknown enum {symbol.sort.enum_id}")
        if symbol.bounds and symbol.sort.kind not in {SortKind.INT, SortKind.REAL}:
            raise DSLValidationError(f"bounds only allowed on numeric symbol {symbol.symbol_id}")
        if symbol.bounds and symbol.sort.kind == SortKind.INT:
            for value in (symbol.bounds.minimum, symbol.bounds.maximum):
                if value is not None and Fraction(value).denominator != 1:
                    raise DSLValidationError(f"integer bound must be integral for {symbol.symbol_id}")
    for rule in module.rules:
        if rule.rule_id in rule_ids:
            raise DSLValidationError(f"duplicate rule id: {rule.rule_id}")
        rule_ids.add(rule.rule_id)
        validate_rule(rule, env)
    if require_publishable:
        if not module.source_document_ids:
            raise DSLValidationError("published module must reference at least one source document")
        if any(item.blocking for item in module.ambiguities):
            raise DSLValidationError("published module cannot contain blocking ambiguities")
        for declaration in module.declarations:
            if not declaration.provenance:
                identifier = declaration.enum_id if isinstance(declaration, EnumDecl) else declaration.symbol_id
                raise DSLValidationError(f"published declaration {identifier} requires provenance")
            if isinstance(declaration, SymbolDecl) and declaration.status == DeclarationStatus.DRAFT:
                raise DSLValidationError(f"published symbol {declaration.symbol_id} is still DRAFT")
        for rule in module.rules:
            if not rule.provenance:
                raise DSLValidationError(f"published rule {rule.rule_id} requires provenance")
            if rule.review_status == ReviewStatus.DRAFT:
                raise DSLValidationError(f"published rule {rule.rule_id} is still DRAFT")
    return env


def validate_claim(module: PolicyModule, premise: Expr, conclusion: Expr) -> TypeEnvironment:
    env = validate_module(module)
    _expect(infer_sort(premise, env), BOOL, ExprOp.AND)
    _expect(infer_sort(conclusion, env), BOOL, ExprOp.AND)
    return env
