from __future__ import annotations

from fractions import Fraction

import pytest
import z3
from app.compiler.z3_compiler import compile_expr, compile_policy
from app.dsl.ast import (
    BOOL,
    INT,
    REAL,
    EnumDecl,
    Expr,
    ExprOp,
    PolicyModule,
    Rule,
    Sort,
    SortKind,
    SymbolBounds,
    SymbolDecl,
)
from app.dsl.hashes import module_semantic_hash
from app.dsl.renderer import render_expr, render_module
from app.dsl.typecheck import (
    DSLValidationError,
    TypeEnvironment,
    validate_expression_complexity,
)
from app.examples import demo_claims, park_policy
from app.llm.schemas import TranslationEnvelope
from app.policy_builder.linting import lint_module
from app.verifier.agreement import (
    AgreementSolverUnknown,
    ClaimComparison,
    EquivalenceStatus,
    cluster_claims,
)
from app.verifier.alignment import AlignmentStatus
from app.verifier.ensemble import verify_translation_batch_ensemble
from app.verifier.models import Finding
from app.verifier.verification import verify_claim


def _empty_module(*declarations: SymbolDecl | EnumDecl) -> PolicyModule:
    return PolicyModule(
        module_id="review_test",
        declarations=tuple(declarations),
        rules=(),
    )


def test_renderer_preserves_left_nested_implication_and_uses_names() -> None:
    a = Expr.ref("sym_a")
    b = Expr.ref("sym_b")
    c = Expr.ref("sym_c")
    nested = Expr(
        op=ExprOp.IMPLIES,
        antecedent=Expr(op=ExprOp.IMPLIES, antecedent=a, consequent=b),
        consequent=c,
    )
    assert render_expr(nested) == "(sym_a IMPLIES sym_b) IMPLIES sym_c"

    module = PolicyModule(
        module_id="names",
        declarations=(
            SymbolDecl(symbol_id="sym_a", name="alpha", sort=BOOL, description="A"),
            SymbolDecl(symbol_id="sym_b", name="beta", sort=BOOL, description="B"),
            SymbolDecl(symbol_id="sym_c", name="gamma", sort=BOOL, description="C"),
        ),
        rules=(Rule(rule_id="r", name="r", assertion=nested),),
    )
    rendered = render_module(module)
    assert "(alpha IMPLIES beta) IMPLIES gamma" in rendered
    assert "ASSERT (sym_a" not in rendered


def test_module_hash_is_stable_under_declaration_and_rule_reordering() -> None:
    module = park_policy()
    reordered = module.model_copy(
        update={
            "declarations": tuple(reversed(module.declarations)),
            "rules": tuple(reversed(module.rules)),
        }
    )
    assert module_semantic_hash(module) == module_semantic_hash(reordered)


def test_int_bounds_and_exact_division_use_correct_z3_sorts() -> None:
    module = _empty_module(
        SymbolDecl(
            symbol_id="a",
            name="a",
            sort=INT,
            description="a",
            bounds=SymbolBounds(minimum="0", maximum="10"),
        ),
        SymbolDecl(symbol_id="b", name="b", sort=INT, description="b"),
    )
    compiled = compile_policy(module)
    assert all(
        constraint.children()[1].sort() == z3.IntSort() for constraint in compiled.base_constraints
    )

    division = Expr(op=ExprOp.DIV, left=Expr.ref("a"), right=Expr.ref("b"))
    z3_division = compile_expr(division, compiled.context)
    assert z3_division.sort() == z3.RealSort()
    solver = z3.Solver()
    solver.add(compiled.context.symbols["a"] == 3)
    solver.add(compiled.context.symbols["b"] == 2)
    assert solver.check() == z3.sat
    value = solver.model().eval(z3_division)
    assert Fraction(value.numerator_as_long(), value.denominator_as_long()) == Fraction(3, 2)


def test_real_multiplication_starts_with_real_identity() -> None:
    module = _empty_module(
        SymbolDecl(symbol_id="x", name="x", sort=REAL, description="x"),
    )
    compiled = compile_policy(module)
    expression = Expr(
        op=ExprOp.MUL,
        args=(Expr.rational(1, 2), Expr.ref("x")),
    )
    assert compile_expr(expression, compiled.context).sort() == z3.RealSort()


def test_agreement_unknown_is_surfaced_not_clustered(monkeypatch: pytest.MonkeyPatch) -> None:
    module = park_policy()
    left = demo_claims()["valid"]
    right = left.model_copy(update={"claim_id": "valid_2"})

    def unknown_comparison(*args, **kwargs) -> ClaimComparison:
        return ClaimComparison(
            left_claim_id=left.claim_id,
            right_claim_id=right.claim_id,
            status=EquivalenceStatus.UNKNOWN,
        )

    monkeypatch.setattr("app.verifier.agreement.compare_claims", unknown_comparison)
    with pytest.raises(AgreementSolverUnknown):
        cluster_claims(module, [left, right])


def test_failed_independent_recheck_emits_internal_validation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.verifier.verification._recheck_unsat_core",
        lambda *args, **kwargs: False,
    )
    result = verify_claim(park_policy(), demo_claims()["valid"])
    assert result.finding == Finding.INTERNAL_VALIDATION_ERROR
    assert not result.independently_validated


def test_type_environment_and_build_metadata_are_deeply_immutable() -> None:
    module = PolicyModule(
        module_id="immutable",
        declarations=(SymbolDecl(symbol_id="flag", name="flag", sort=BOOL, description="flag"),),
        rules=(),
        build_metadata={"build": 1, "source": "test"},
    )
    env = TypeEnvironment.from_module(module)
    with pytest.raises(TypeError):
        env.symbols["other"] = module.declarations[0]  # type: ignore[index]
    assert dict(module.build_metadata) == {"build": 1, "source": "test"}
    assert isinstance(hash(module), int)
    dumped = module.model_dump(mode="json")
    assert dumped["build_metadata"] == {"build": 1, "source": "test"}
    schema = PolicyModule.model_json_schema()
    metadata_ref = schema["properties"]["build_metadata"]["$ref"].split("/")[-1]
    assert schema["$defs"][metadata_ref]["type"] == "object"


def test_complexity_validator_enforces_node_count_and_arithmetic_degree() -> None:
    module = _empty_module(
        SymbolDecl(symbol_id="x", name="x", sort=INT, description="x"),
    )
    env = TypeEnvironment.from_module(module)
    wide = Expr(op=ExprOp.ADD, args=(Expr.ref("x"), Expr.integer(1), Expr.integer(2)))
    with pytest.raises(DSLValidationError, match="node count"):
        validate_expression_complexity(wide, env, max_nodes=3)

    degree_five = Expr(op=ExprOp.MUL, args=tuple(Expr.ref("x") for _ in range(5)))
    with pytest.raises(DSLValidationError, match="arithmetic degree"):
        validate_expression_complexity(degree_five, env)


def test_permissive_quorum_with_one_intake_error_is_partial_not_ambiguous() -> None:
    module = park_policy()
    claim = demo_claims()["valid"]

    def output(translator_id: str) -> str:
        return TranslationEnvelope(
            claims=(claim.model_copy(update={"claim_id": translator_id}),),
            translator_id=translator_id,
            policy_model_id=module.module_id,
            policy_semantic_hash=module_semantic_hash(module),
        ).model_dump_json()

    result = verify_translation_batch_ensemble(
        module,
        [output("a"), output("b"), "not json"],
        required_agreement=2,
    )
    assert result.status == AlignmentStatus.DEGRADED
    assert result.groups[0].group.accepted
    assert result.groups[0].finding == Finding.VALID
    assert result.intake_errors


def test_linter_tracks_enum_declarations_and_members() -> None:
    enum = EnumDecl(
        enum_id="tier",
        name="tier",
        members=("BASIC", "PREMIUM"),
    )
    tier_sort = Sort(kind=SortKind.ENUM, enum_id="tier")
    symbol = SymbolDecl(
        symbol_id="customer_tier",
        name="customer_tier",
        sort=tier_sort,
        description="Customer tier",
    )
    module = PolicyModule(
        module_id="enum_lint",
        declarations=(enum, symbol),
        rules=(
            Rule(
                rule_id="premium",
                name="premium",
                assertion=Expr(
                    op=ExprOp.EQ,
                    left=Expr.ref("customer_tier"),
                    right=Expr.enum_value("tier", "PREMIUM"),
                ),
            ),
        ),
    )
    findings = lint_module(module)
    codes = [(item.code, item.related_ids) for item in findings]
    assert ("UNUSED_ENUM_MEMBER", ["tier", "BASIC"]) in codes
    assert ("UNUSED_ENUM_MEMBER", ["tier", "PREMIUM"]) not in codes


def test_global_exception_handler_returns_sanitized_error() -> None:
    from app.main import create_app
    from fastapi.testclient import TestClient

    application = create_app()

    @application.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret implementation detail")

    with TestClient(application, raise_server_exceptions=False) as client:
        response = client.get("/boom")
    assert response.status_code == 500
    assert response.json() == {
        "detail": "An internal server error occurred.",
        "error_code": "INTERNAL_SERVER_ERROR",
    }
    assert "secret implementation detail" not in response.text
