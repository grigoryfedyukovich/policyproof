from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from app.dsl.ast import (
    BOOL,
    INT,
    REAL,
    AliasDecl,
    DeclarationStatus,
    EnumDecl,
    Expr,
    ExprOp,
    GroupDecl,
    GroupInstantiation,
    PolicyModule,
    ReviewStatus,
    Rule,
    Sort,
    SortKind,
    SymbolDecl,
)

MAX_EXPRESSION_DEPTH = 64
MAX_EXPRESSION_NODES = 10_000
MAX_ARITHMETIC_DEGREE = 4
MAX_GROUP_MEMBERS = 64


class DSLValidationError(ValueError):
    pass


class DSLComplexityError(DSLValidationError):
    pass


@dataclass(frozen=True)
class TypeEnvironment:
    symbols: Mapping[str, SymbolDecl]
    enums: Mapping[str, EnumDecl]
    aliases: Mapping[str, str]
    groups: Mapping[str, GroupDecl]

    @classmethod
    def from_module(cls, module: PolicyModule) -> TypeEnvironment:
        symbols: dict[str, SymbolDecl] = {}
        enums: dict[str, EnumDecl] = {}
        groups: dict[str, GroupDecl] = {}
        alias_declarations: list[AliasDecl] = []
        declaration_ids: set[str] = set()
        names: set[str] = set()

        for declaration in module.declarations:
            if isinstance(declaration, EnumDecl):
                identifier = declaration.enum_id
            elif isinstance(declaration, SymbolDecl):
                identifier = declaration.symbol_id
            elif isinstance(declaration, GroupDecl):
                identifier = declaration.group_id
            else:
                identifier = declaration.alias_id
            if identifier in declaration_ids:
                raise DSLValidationError(f"duplicate declaration id: {identifier}")
            declaration_ids.add(identifier)

            normalized_name = declaration.name.casefold().strip()
            if not normalized_name:
                raise DSLValidationError(f"declaration {identifier} has an empty name")
            if normalized_name in names:
                raise DSLValidationError(f"duplicate declaration name: {declaration.name}")
            names.add(normalized_name)

            if isinstance(declaration, EnumDecl):
                enums[declaration.enum_id] = declaration
            elif isinstance(declaration, SymbolDecl):
                symbols[declaration.symbol_id] = declaration
            elif isinstance(declaration, GroupDecl):
                groups[declaration.group_id] = declaration
            else:
                alias_declarations.append(declaration)

        aliases: dict[str, str] = {}

        def register_alias(alias: str, target_symbol_id: str) -> None:
            normalized = alias.casefold().strip()
            if not normalized:
                raise DSLValidationError("aliases cannot be empty")
            previous = aliases.get(normalized)
            if previous is not None and previous != target_symbol_id:
                raise DSLValidationError(f"ambiguous alias: {alias}")
            aliases[normalized] = target_symbol_id

        for symbol in symbols.values():
            register_alias(symbol.name, symbol.symbol_id)
            for alias in symbol.aliases:
                register_alias(alias, symbol.symbol_id)

        for declaration in alias_declarations:
            if declaration.target_symbol_id not in symbols:
                raise DSLValidationError(
                    f"alias {declaration.alias_id} references unknown symbol "
                    f"{declaration.target_symbol_id}"
                )
            register_alias(declaration.name, declaration.target_symbol_id)

        return cls(
            symbols=MappingProxyType(symbols),
            enums=MappingProxyType(enums),
            aliases=MappingProxyType(aliases),
            groups=MappingProxyType(groups),
        )


@dataclass(frozen=True)
class ExpressionComplexity:
    node_count: int
    arithmetic_degree: int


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


def _children(expr: Expr) -> tuple[Expr, ...]:
    children = tuple(
        item
        for item in (expr.arg, expr.left, expr.right, expr.antecedent, expr.consequent)
        if item is not None
    )
    return children + expr.args


def expression_complexity(expr: Expr, env: TypeEnvironment) -> ExpressionComplexity:
    """Return AST size and a conservative polynomial arithmetic degree.

    Numeric references have degree one, constants degree zero, addition takes
    the maximum, and multiplication sums degrees. Division by a non-constant is
    deliberately classified above the supported bound because it leaves the
    polynomial fragment and is expensive for SMT solving.
    """

    child_metrics = [expression_complexity(child, env) for child in _children(expr)]
    node_count = 1 + sum(item.node_count for item in child_metrics)

    if expr.op == ExprOp.REF:
        declaration = env.symbols.get(expr.symbol_id or "")
        degree = 1 if declaration is not None and _is_numeric(declaration.sort) else 0
    elif expr.op in {ExprOp.INT, ExprOp.REAL, ExprOp.BOOL, ExprOp.ENUM}:
        degree = 0
    elif expr.op == ExprOp.MUL:
        degree = sum(item.arithmetic_degree for item in child_metrics)
    elif expr.op == ExprOp.DIV:
        numerator_degree = child_metrics[0].arithmetic_degree
        denominator_degree = child_metrics[1].arithmetic_degree
        degree = numerator_degree if denominator_degree == 0 else MAX_ARITHMETIC_DEGREE + 1
    else:
        degree = max((item.arithmetic_degree for item in child_metrics), default=0)
    return ExpressionComplexity(node_count=node_count, arithmetic_degree=degree)


def validate_expression_complexity(
    expr: Expr,
    env: TypeEnvironment,
    *,
    max_nodes: int = MAX_EXPRESSION_NODES,
    max_arithmetic_degree: int = MAX_ARITHMETIC_DEGREE,
) -> ExpressionComplexity:
    metrics = expression_complexity(expr, env)
    if metrics.node_count > max_nodes:
        raise DSLComplexityError(
            f"expression exceeds max node count {max_nodes}: {metrics.node_count}"
        )
    if metrics.arithmetic_degree > max_arithmetic_degree:
        raise DSLComplexityError(
            "expression exceeds supported arithmetic degree "
            f"{max_arithmetic_degree}: {metrics.arithmetic_degree}"
        )
    return metrics


def infer_sort(
    expr: Expr,
    env: TypeEnvironment,
    *,
    depth: int = 0,
    max_depth: int = MAX_EXPRESSION_DEPTH,
) -> Sort:
    if depth > max_depth:
        raise DSLComplexityError(f"expression exceeds max depth {max_depth}")

    def recurse(item: Expr) -> Sort:
        return infer_sort(item, env, depth=depth + 1, max_depth=max_depth)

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
    if expr.op in {ExprOp.FORALL, ExprOp.EXISTS}:
        group = env.groups.get(expr.group_id or "")
        if group is None:
            raise DSLValidationError(f"unknown group: {expr.group_id}")
        if expr.attribute not in group.attributes:
            raise DSLValidationError(
                f"unknown attribute {expr.attribute!r} for group {group.group_id}"
            )
        return BOOL
    raise DSLValidationError(f"unsupported operation: {expr.op}")


def _expect(actual: Sort, expected: Sort, op: ExprOp) -> None:
    if actual != expected:
        raise DSLValidationError(f"{op} requires {expected.kind}, got {actual.kind}")


def _reject_group_refs(expr: Expr, context: str) -> None:
    if expr.group_id:
        raise DSLValidationError(
            f"{context} cannot use forall/exists: rules are compiled once and "
            "reused across many claims, but a group's cardinality is only "
            "known per-claim (via Claim.group_instantiations). Move this "
            "quantifier into the claim's premise or conclusion instead."
        )
    for child in _children(expr):
        _reject_group_refs(child, context)


def validate_rule(rule: Rule, env: TypeEnvironment) -> None:
    validate_expression_complexity(rule.guard, env)
    _expect(infer_sort(rule.guard, env), BOOL, ExprOp.IMPLIES)
    _reject_group_refs(rule.guard, f"rule {rule.rule_id} guard")
    for exception in rule.exceptions:
        validate_expression_complexity(exception, env)
        _expect(infer_sort(exception, env), BOOL, ExprOp.NOT)
        _reject_group_refs(exception, f"rule {rule.rule_id} exception")
    validate_expression_complexity(rule.assertion, env)
    _expect(infer_sort(rule.assertion, env), BOOL, ExprOp.IMPLIES)
    _reject_group_refs(rule.assertion, f"rule {rule.rule_id} assertion")


def validate_module(module: PolicyModule, *, require_publishable: bool = False) -> TypeEnvironment:
    env = TypeEnvironment.from_module(module)
    rule_ids: set[str] = set()
    for symbol in env.symbols.values():
        if symbol.sort.kind == SortKind.ENUM and symbol.sort.enum_id not in env.enums:
            raise DSLValidationError(
                f"symbol {symbol.symbol_id} references unknown enum {symbol.sort.enum_id}"
            )
        if symbol.bounds and symbol.sort.kind not in {SortKind.INT, SortKind.REAL}:
            raise DSLValidationError(f"bounds only allowed on numeric symbol {symbol.symbol_id}")
        if symbol.bounds and symbol.sort.kind == SortKind.INT:
            for value in (symbol.bounds.minimum, symbol.bounds.maximum):
                if value is not None and Fraction(value).denominator != 1:
                    raise DSLValidationError(
                        f"integer bound must be integral for {symbol.symbol_id}"
                    )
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
                if isinstance(declaration, EnumDecl):
                    identifier = declaration.enum_id
                elif isinstance(declaration, SymbolDecl):
                    identifier = declaration.symbol_id
                elif isinstance(declaration, GroupDecl):
                    identifier = declaration.group_id
                else:
                    identifier = declaration.alias_id
                raise DSLValidationError(f"published declaration {identifier} requires provenance")
            if (
                isinstance(declaration, (SymbolDecl, AliasDecl, GroupDecl))
                and declaration.status == DeclarationStatus.DRAFT
            ):
                if isinstance(declaration, SymbolDecl):
                    identifier = declaration.symbol_id
                elif isinstance(declaration, GroupDecl):
                    identifier = declaration.group_id
                else:
                    identifier = declaration.alias_id
                raise DSLValidationError(f"published declaration {identifier} is still DRAFT")
        for rule in module.rules:
            if not rule.provenance:
                raise DSLValidationError(f"published rule {rule.rule_id} requires provenance")
            if rule.review_status == ReviewStatus.DRAFT:
                raise DSLValidationError(f"published rule {rule.rule_id} is still DRAFT")
            if not rule.author.strip() or rule.author.strip().upper() == "UNKNOWN":
                raise DSLValidationError(
                    f"published rule {rule.rule_id} requires an identified reviewer or author"
                )
    return env


def validate_claim_expressions(
    premise: Expr,
    conclusion: Expr,
    env: TypeEnvironment,
) -> None:
    validate_expression_complexity(premise, env)
    validate_expression_complexity(conclusion, env)
    _expect(infer_sort(premise, env), BOOL, ExprOp.AND)
    _expect(infer_sort(conclusion, env), BOOL, ExprOp.AND)


def _collect_group_refs(expr: Expr) -> set[str]:
    """Recursively collect every group_id referenced via forall/exists."""
    refs: set[str] = {expr.group_id} if expr.group_id else set()
    for child in _children(expr):
        refs |= _collect_group_refs(child)
    return refs


def validate_group_instantiations(
    premise: Expr,
    conclusion: Expr,
    env: TypeEnvironment,
    group_instantiations: tuple[GroupInstantiation, ...],
) -> None:
    """Every group forall/exists reference must have a matching instantiation.

    Cardinality is never assumed -- omitting an instantiation for a group a
    claim actually quantifies over is a validation error, not an implicit
    "zero members" or "unknown, treat as vacuously true" default.
    """
    referenced = _collect_group_refs(premise) | _collect_group_refs(conclusion)
    supplied = {gi.group_id: gi for gi in group_instantiations}
    for group_id in referenced:
        if group_id not in supplied:
            raise DSLValidationError(
                f"group {group_id} is referenced but has no GroupInstantiation "
                "-- cardinality for this scenario is unknown"
            )
        group = env.groups[group_id]
        instantiation = supplied[group_id]
        if len(instantiation.members) > MAX_GROUP_MEMBERS:
            raise DSLComplexityError(
                f"group {group_id} instantiation exceeds max members "
                f"{MAX_GROUP_MEMBERS}: {len(instantiation.members)}"
            )
        for member in instantiation.members:
            for attr_name, _ in member.values:
                if attr_name not in group.attributes:
                    raise DSLValidationError(
                        f"member {member.member_id} of group {group_id} has a "
                        f"value for undeclared attribute {attr_name!r}"
                    )


def validate_claim(
    module: PolicyModule,
    premise: Expr,
    conclusion: Expr,
    group_instantiations: tuple[GroupInstantiation, ...] = (),
) -> TypeEnvironment:
    env = validate_module(module)
    validate_claim_expressions(premise, conclusion, env)
    validate_group_instantiations(premise, conclusion, env, group_instantiations)
    return env
