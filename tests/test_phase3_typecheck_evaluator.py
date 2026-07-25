from __future__ import annotations

from fractions import Fraction

import pytest
from app.compiler.evaluator import (
    EvaluationError,
    evaluate,
    evaluate_rule,
    get_assignment_failures,
    validate_assignment,
)
from app.dsl.ast import (
    BOOL,
    INT,
    REAL,
    AliasDecl,
    Ambiguity,
    DeclarationStatus,
    EnumDecl,
    Expr,
    ExprOp,
    PolicyModule,
    ReviewStatus,
    Rule,
    Sort,
    SortKind,
    SourceRef,
    SymbolBounds,
    SymbolDecl,
)
from app.dsl.typecheck import (
    DSLComplexityError,
    DSLValidationError,
    TypeEnvironment,
    expression_complexity,
    infer_sort,
    validate_claim,
    validate_expression_complexity,
    validate_module,
)
from pydantic import ValidationError


def binary(op: ExprOp, left: Expr, right: Expr) -> Expr:
    return Expr(op=op, left=left, right=right)


def logic_module(*, declarations: tuple = (), rules: tuple[Rule, ...] = ()) -> PolicyModule:
    if not declarations:
        declarations = (
            SymbolDecl(symbol_id="flag", name="Flag", sort=BOOL, description="flag"),
            SymbolDecl(symbol_id="count", name="Count", sort=INT, description="count"),
            SymbolDecl(symbol_id="ratio", name="Ratio", sort=REAL, description="ratio"),
            EnumDecl(enum_id="tier", name="Tier", members=("LOW", "HIGH")),
            SymbolDecl(
                symbol_id="level",
                name="Level",
                sort=Sort(kind=SortKind.ENUM, enum_id="tier"),
                description="level",
            ),
        )
    return PolicyModule(module_id="phase3", declarations=declarations, rules=rules)


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        (Expr.ref("flag"), BOOL),
        (Expr.boolean(True), BOOL),
        (Expr.integer(1), INT),
        (Expr.rational(1, 2), REAL),
        (Expr.enum_value("tier", "LOW"), Sort(kind=SortKind.ENUM, enum_id="tier")),
        (Expr(op=ExprOp.NOT, arg=Expr.ref("flag")), BOOL),
        (Expr(op=ExprOp.AND, args=(Expr.ref("flag"), Expr.boolean(True))), BOOL),
        (Expr(op=ExprOp.OR, args=(Expr.ref("flag"), Expr.boolean(False))), BOOL),
        (
            Expr(
                op=ExprOp.IMPLIES,
                antecedent=Expr.ref("flag"),
                consequent=Expr.boolean(True),
            ),
            BOOL,
        ),
        (binary(ExprOp.EQ, Expr.ref("count"), Expr.rational(2)), BOOL),
        (binary(ExprOp.NE, Expr.ref("level"), Expr.enum_value("tier", "HIGH")), BOOL),
        (binary(ExprOp.LT, Expr.ref("count"), Expr.ref("ratio")), BOOL),
        (binary(ExprOp.LE, Expr.ref("count"), Expr.integer(2)), BOOL),
        (binary(ExprOp.GT, Expr.ref("ratio"), Expr.integer(0)), BOOL),
        (binary(ExprOp.GE, Expr.ref("ratio"), Expr.rational(1, 3)), BOOL),
        (Expr(op=ExprOp.ADD, args=(Expr.ref("count"), Expr.integer(2))), INT),
        (Expr(op=ExprOp.ADD, args=(Expr.ref("count"), Expr.ref("ratio"))), REAL),
        (Expr(op=ExprOp.MUL, args=(Expr.ref("count"), Expr.integer(2))), INT),
        (binary(ExprOp.SUB, Expr.ref("ratio"), Expr.ref("count")), REAL),
        (binary(ExprOp.DIV, Expr.ref("count"), Expr.integer(2)), REAL),
    ],
)
def test_infer_sort_matrix(expr: Expr, expected: Sort) -> None:
    assert infer_sort(expr, TypeEnvironment.from_module(logic_module())) == expected


@pytest.mark.parametrize(
    ("expr", "message"),
    [
        (Expr.ref("missing"), "unknown symbol"),
        (Expr.enum_value("missing", "LOW"), "unknown enum"),
        (Expr.enum_value("tier", "UNKNOWN"), "unknown member"),
        (Expr(op=ExprOp.NOT, arg=Expr.integer(1)), "requires Bool"),
        (Expr(op=ExprOp.AND, args=(Expr.boolean(True), Expr.integer(1))), "requires Bool"),
        (
            Expr(
                op=ExprOp.IMPLIES,
                antecedent=Expr.boolean(True),
                consequent=Expr.integer(1),
            ),
            "requires Bool",
        ),
        (binary(ExprOp.EQ, Expr.ref("flag"), Expr.integer(1)), "incompatible equality"),
        (binary(ExprOp.LT, Expr.ref("flag"), Expr.integer(1)), "numeric operands"),
        (Expr(op=ExprOp.ADD, args=(Expr.ref("flag"), Expr.boolean(True))), "numeric operands"),
        (binary(ExprOp.SUB, Expr.ref("flag"), Expr.integer(1)), "numeric operands"),
        (binary(ExprOp.DIV, Expr.integer(1), Expr.integer(0)), "division by zero"),
        (binary(ExprOp.DIV, Expr.integer(1), Expr.rational(0)), "division by zero"),
    ],
)
def test_infer_sort_rejects_invalid_expressions(expr: Expr, message: str) -> None:
    with pytest.raises(DSLValidationError, match=message):
        infer_sort(expr, TypeEnvironment.from_module(logic_module()))


@pytest.mark.parametrize(
    ("declarations", "message"),
    [
        (
            (
                SymbolDecl(symbol_id="x", name="X", sort=BOOL, description="x"),
                SymbolDecl(symbol_id="x", name="Y", sort=BOOL, description="y"),
            ),
            "duplicate declaration id",
        ),
        (
            (
                SymbolDecl(symbol_id="x", name="Same", sort=BOOL, description="x"),
                SymbolDecl(symbol_id="y", name=" same ", sort=BOOL, description="y"),
            ),
            "duplicate declaration name",
        ),
        (
            (SymbolDecl(symbol_id="x", name="   ", sort=BOOL, description="x"),),
            "empty name",
        ),
        (
            (
                SymbolDecl(
                    symbol_id="x",
                    name="X",
                    sort=BOOL,
                    description="x",
                    aliases=("shared",),
                ),
                SymbolDecl(
                    symbol_id="y",
                    name="Y",
                    sort=BOOL,
                    description="y",
                    aliases=("SHARED",),
                ),
            ),
            "ambiguous alias",
        ),
        (
            (AliasDecl(alias_id="a", name="alias", target_symbol_id="missing"),),
            "unknown symbol",
        ),
    ],
)
def test_type_environment_rejects_invalid_declarations(declarations: tuple, message: str) -> None:
    with pytest.raises(DSLValidationError, match=message):
        TypeEnvironment.from_module(logic_module(declarations=declarations))


def test_type_environment_normalizes_aliases_and_is_immutable() -> None:
    module = logic_module(
        declarations=(
            SymbolDecl(
                symbol_id="x",
                name="Primary Name",
                sort=BOOL,
                description="x",
                aliases=("Alternative",),
            ),
            AliasDecl(alias_id="a", name="Reviewed Alias", target_symbol_id="x"),
        )
    )
    env = TypeEnvironment.from_module(module)
    assert env.aliases["primary name"] == "x"
    assert env.aliases["alternative"] == "x"
    assert env.aliases["reviewed alias"] == "x"
    with pytest.raises(TypeError):
        env.aliases["new"] = "x"  # type: ignore[index]


@pytest.mark.parametrize(
    ("expr", "nodes", "degree"),
    [
        (Expr.integer(1), 1, 0),
        (Expr.ref("count"), 1, 1),
        (Expr(op=ExprOp.ADD, args=(Expr.ref("count"), Expr.integer(2))), 3, 1),
        (Expr(op=ExprOp.MUL, args=(Expr.ref("count"), Expr.ref("ratio"))), 3, 2),
        (
            Expr(
                op=ExprOp.MUL,
                args=(Expr.ref("count"), Expr.ref("ratio"), Expr.ref("count")),
            ),
            4,
            3,
        ),
        (binary(ExprOp.DIV, Expr.ref("count"), Expr.integer(2)), 3, 1),
        (binary(ExprOp.DIV, Expr.ref("count"), Expr.ref("ratio")), 3, 5),
        (Expr(op=ExprOp.NOT, arg=Expr.ref("flag")), 2, 0),
    ],
)
def test_expression_complexity_matrix(expr: Expr, nodes: int, degree: int) -> None:
    metrics = expression_complexity(expr, TypeEnvironment.from_module(logic_module()))
    assert (metrics.node_count, metrics.arithmetic_degree) == (nodes, degree)


def test_expression_complexity_enforces_node_limit() -> None:
    expr = Expr(op=ExprOp.AND, args=(Expr.boolean(True), Expr.boolean(False)))
    with pytest.raises(DSLComplexityError, match="max node count 2"):
        validate_expression_complexity(
            expr,
            TypeEnvironment.from_module(logic_module()),
            max_nodes=2,
        )


def test_expression_complexity_enforces_arithmetic_degree() -> None:
    expr = Expr(op=ExprOp.MUL, args=(Expr.ref("count"), Expr.ref("ratio")))
    with pytest.raises(DSLComplexityError, match="arithmetic degree 1"):
        validate_expression_complexity(
            expr,
            TypeEnvironment.from_module(logic_module()),
            max_arithmetic_degree=1,
        )


def test_infer_sort_enforces_depth_limit() -> None:
    expr = Expr(op=ExprOp.NOT, arg=Expr(op=ExprOp.NOT, arg=Expr.ref("flag")))
    with pytest.raises(DSLComplexityError, match="max depth 1"):
        infer_sort(expr, TypeEnvironment.from_module(logic_module()), max_depth=1)


@pytest.mark.parametrize(
    ("module", "message"),
    [
        (
            logic_module(
                declarations=(
                    SymbolDecl(
                        symbol_id="x",
                        name="X",
                        sort=Sort(kind=SortKind.ENUM, enum_id="missing"),
                        description="x",
                    ),
                )
            ),
            "unknown enum",
        ),
        (
            logic_module(
                declarations=(
                    SymbolDecl(
                        symbol_id="x",
                        name="X",
                        sort=BOOL,
                        description="x",
                        bounds=SymbolBounds(minimum="0"),
                    ),
                )
            ),
            "bounds only allowed",
        ),
        (
            logic_module(
                declarations=(
                    SymbolDecl(
                        symbol_id="x",
                        name="X",
                        sort=INT,
                        description="x",
                        bounds=SymbolBounds(minimum="1/2"),
                    ),
                )
            ),
            "integer bound must be integral",
        ),
        (
            logic_module(
                rules=(
                    Rule(rule_id="r", name="r1", assertion=Expr.boolean(True)),
                    Rule(rule_id="r", name="r2", assertion=Expr.boolean(True)),
                )
            ),
            "duplicate rule id",
        ),
        (
            logic_module(
                rules=(
                    Rule(
                        rule_id="r", name="r", guard=Expr.integer(1), assertion=Expr.boolean(True)
                    ),
                )
            ),
            "requires Bool",
        ),
        (
            logic_module(rules=(Rule(rule_id="r", name="r", assertion=Expr.integer(1)),)),
            "requires Bool",
        ),
    ],
)
def test_validate_module_rejects_invalid_models(module: PolicyModule, message: str) -> None:
    with pytest.raises(DSLValidationError, match=message):
        validate_module(module)


def publishable_module() -> PolicyModule:
    source = SourceRef(span_id="s", start=0, end=1)
    return PolicyModule(
        module_id="published",
        source_document_ids=("doc",),
        declarations=(
            SymbolDecl(
                symbol_id="flag",
                name="Flag",
                sort=BOOL,
                description="flag",
                provenance=(source,),
                status=DeclarationStatus.PUBLISHED,
            ),
        ),
        rules=(
            Rule(
                rule_id="r",
                name="r",
                assertion=Expr.ref("flag"),
                provenance=(source,),
                review_status=ReviewStatus.PUBLISHED,
                author="reviewer",
            ),
        ),
    )


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        (lambda m: m.model_copy(update={"source_document_ids": ()}), "source document"),
        (
            lambda m: m.model_copy(
                update={"ambiguities": (Ambiguity(ambiguity_id="a", message="open"),)}
            ),
            "blocking ambiguities",
        ),
        (
            lambda m: m.model_copy(
                update={"declarations": (m.declarations[0].model_copy(update={"provenance": ()}),)}
            ),
            "requires provenance",
        ),
        (
            lambda m: m.model_copy(
                update={
                    "declarations": (
                        m.declarations[0].model_copy(update={"status": DeclarationStatus.DRAFT}),
                    )
                }
            ),
            "still DRAFT",
        ),
        (
            lambda m: m.model_copy(
                update={"rules": (m.rules[0].model_copy(update={"provenance": ()}),)}
            ),
            "requires provenance",
        ),
        (
            lambda m: m.model_copy(
                update={
                    "rules": (m.rules[0].model_copy(update={"review_status": ReviewStatus.DRAFT}),)
                }
            ),
            "still DRAFT",
        ),
        (
            lambda m: m.model_copy(
                update={"rules": (m.rules[0].model_copy(update={"author": " unknown "}),)}
            ),
            "identified reviewer",
        ),
    ],
)
def test_publishability_matrix(mutator, message: str) -> None:
    with pytest.raises(DSLValidationError, match=message):
        validate_module(mutator(publishable_module()), require_publishable=True)


def test_publishable_module_passes() -> None:
    validate_module(publishable_module(), require_publishable=True)


@pytest.mark.parametrize(
    ("expr", "assignment", "expected"),
    [
        (Expr.ref("x"), {"x": 3}, 3),
        (Expr.boolean(True), {}, True),
        (Expr.integer(2), {}, 2),
        (Expr.rational(1, 2), {}, Fraction(1, 2)),
        (Expr.enum_value("tier", "LOW"), {}, "LOW"),
        (Expr(op=ExprOp.NOT, arg=Expr.boolean(True)), {}, False),
        (Expr(op=ExprOp.AND, args=(Expr.boolean(True), Expr.boolean(False))), {}, False),
        (Expr(op=ExprOp.OR, args=(Expr.boolean(False), Expr.boolean(True))), {}, True),
        (
            Expr(op=ExprOp.IMPLIES, antecedent=Expr.boolean(False), consequent=Expr.boolean(False)),
            {},
            True,
        ),
        (binary(ExprOp.EQ, Expr.integer(1), Expr.integer(1)), {}, True),
        (binary(ExprOp.NE, Expr.integer(1), Expr.integer(2)), {}, True),
        (binary(ExprOp.LT, Expr.integer(1), Expr.integer(2)), {}, True),
        (binary(ExprOp.LE, Expr.integer(2), Expr.integer(2)), {}, True),
        (binary(ExprOp.GT, Expr.integer(2), Expr.integer(1)), {}, True),
        (binary(ExprOp.GE, Expr.integer(2), Expr.integer(2)), {}, True),
        (binary(ExprOp.SUB, Expr.integer(5), Expr.integer(2)), {}, 3),
        (binary(ExprOp.DIV, Expr.integer(3), Expr.integer(2)), {}, Fraction(3, 2)),
        (
            binary(ExprOp.DIV, Expr.rational(3, 2), Expr.integer(2)),
            {},
            Fraction(3, 4),
        ),
        (Expr(op=ExprOp.ADD, args=(Expr.integer(1), Expr.rational(1, 2))), {}, Fraction(3, 2)),
        (Expr(op=ExprOp.MUL, args=(Expr.integer(3), Expr.rational(1, 2))), {}, Fraction(3, 2)),
    ],
)
def test_evaluator_operation_matrix(expr: Expr, assignment: dict, expected) -> None:
    assert evaluate(expr, assignment) == expected


def test_evaluator_rejects_missing_assignment() -> None:
    with pytest.raises(EvaluationError, match="missing assignment"):
        evaluate(Expr.ref("missing"), {})


def test_evaluator_rejects_division_by_zero() -> None:
    with pytest.raises(EvaluationError, match="division by zero"):
        evaluate(binary(ExprOp.DIV, Expr.integer(1), Expr.integer(0)), {})


@pytest.mark.parametrize(
    ("guard", "exception", "assertion", "expected"),
    [
        (False, False, False, True),
        (True, True, False, True),
        (True, False, True, True),
        (True, False, False, False),
    ],
)
def test_evaluate_rule_truth_table(
    guard: bool, exception: bool, assertion: bool, expected: bool
) -> None:
    rule = Rule(
        rule_id="r",
        name="r",
        guard=Expr.boolean(guard),
        exceptions=(Expr.boolean(exception),),
        assertion=Expr.boolean(assertion),
    )
    assert evaluate_rule(rule, {}) is expected


def assignment_module() -> PolicyModule:
    return logic_module(
        declarations=(
            SymbolDecl(symbol_id="flag", name="Flag", sort=BOOL, description="flag"),
            SymbolDecl(
                symbol_id="count",
                name="Count",
                sort=INT,
                description="count",
                bounds=SymbolBounds(minimum="0", maximum="10"),
            ),
            SymbolDecl(
                symbol_id="ratio",
                name="Ratio",
                sort=REAL,
                description="ratio",
                bounds=SymbolBounds(minimum="0", maximum="2"),
            ),
            EnumDecl(enum_id="tier", name="Tier", members=("LOW", "HIGH")),
            SymbolDecl(
                symbol_id="level",
                name="Level",
                sort=Sort(kind=SortKind.ENUM, enum_id="tier"),
                description="level",
            ),
        ),
        rules=(Rule(rule_id="r", name="r", assertion=Expr.ref("flag")),),
    )


@pytest.mark.parametrize(
    ("assignment", "expected_fragment"),
    [
        ({}, "missing symbol flag"),
        ({"flag": 1, "count": 1, "ratio": 1, "level": "LOW"}, "flag must be Bool"),
        ({"flag": True, "count": True, "ratio": 1, "level": "LOW"}, "count must be Int"),
        ({"flag": True, "count": 1.5, "ratio": 1, "level": "LOW"}, "count must be Int"),
        ({"flag": True, "count": -1, "ratio": 1, "level": "LOW"}, "below minimum"),
        ({"flag": True, "count": 11, "ratio": 1, "level": "LOW"}, "above maximum"),
        ({"flag": True, "count": 1, "ratio": "1", "level": "LOW"}, "ratio must be Real"),
        ({"flag": True, "count": 1, "ratio": -1, "level": "LOW"}, "below minimum"),
        ({"flag": True, "count": 1, "ratio": 3, "level": "LOW"}, "above maximum"),
        ({"flag": True, "count": 1, "ratio": 1, "level": 1}, "level must be Enum member"),
        ({"flag": True, "count": 1, "ratio": 1, "level": "UNKNOWN"}, "unknown enum member"),
        ({"flag": False, "count": 1, "ratio": 1, "level": "LOW"}, "rule failed: r"),
    ],
)
def test_assignment_failure_matrix(assignment: dict, expected_fragment: str) -> None:
    failures = get_assignment_failures(assignment_module(), assignment)
    assert any(expected_fragment in item for item in failures)
    assert validate_assignment(assignment_module(), assignment) == failures


def test_valid_assignment_has_no_failures() -> None:
    assignment = {"flag": True, "count": 2, "ratio": Fraction(3, 2), "level": "HIGH"}
    assert get_assignment_failures(assignment_module(), assignment) == []


def test_claim_validation_requires_boolean_expressions() -> None:
    with pytest.raises(DSLValidationError, match="requires Bool"):
        validate_claim(logic_module(), Expr.integer(1), Expr.boolean(True))


def test_ast_shape_validation_rejects_extraneous_fields() -> None:
    with pytest.raises(ValidationError, match="fields not permitted"):
        Expr(op=ExprOp.BOOL, bool_value=True, symbol_id="x")
