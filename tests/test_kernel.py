from __future__ import annotations

from app.dsl.ast import Expr, ExprOp
from app.dsl.canonicalize import canonicalize_expr, semantic_hash
from app.dsl.renderer import render_expr
from app.examples import and_, demo_claims, park_policy
from app.policy_builder.linting import lint_module
from app.verifier.models import Finding
from app.verifier.verification import verify_claim


def test_rational_and_renderer() -> None:
    value = Expr.rational(10, -20)
    assert value.real_value.numerator == -1
    assert value.real_value.denominator == 2
    assert render_expr(value) == "-1/2"


def test_canonicalization_is_idempotent_and_commutative() -> None:
    a, b = Expr.ref("is_low_season"), Expr.ref("is_entry_allowed")
    first = Expr(op=ExprOp.AND, args=(a, b, a))
    second = Expr(op=ExprOp.AND, args=(b, a))
    canonical = canonicalize_expr(first)
    assert canonicalize_expr(canonical) == canonical
    assert semantic_hash(canonical) == semantic_hash(canonicalize_expr(second))


def test_linter_accepts_example() -> None:
    assert lint_module(park_policy()) == []


def test_verdict_precedence_and_witnesses() -> None:
    module = park_policy()
    expected = {
        "valid": Finding.VALID,
        "invalid": Finding.INVALID,
        "satisfiable": Finding.SATISFIABLE_BUT_NOT_ENTAILED,
        "impossible": Finding.IMPOSSIBLE_PREMISES,
    }
    for name, claim in demo_claims().items():
        result = verify_claim(module, claim)
        assert result.finding == expected[name]
        assert result.independently_validated, result.model_dump()
    satisfiable = verify_claim(module, demo_claims()["satisfiable"])
    assert satisfiable.evidence.supports_conclusion is not None
    assert satisfiable.evidence.refutes_conclusion is not None
