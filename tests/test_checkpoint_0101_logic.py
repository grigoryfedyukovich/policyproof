from __future__ import annotations

from fractions import Fraction
from itertools import permutations

import pytest
import z3
from app.compiler.evaluator import evaluate
from app.compiler.z3_compiler import compile_expr, compile_policy
from app.dsl.ast import (
    BOOL,
    AliasDecl,
    Claim,
    Expr,
    ExprOp,
    PolicyModule,
    ReviewStatus,
    Rule,
    SourceRef,
    SymbolDecl,
)
from app.dsl.canonicalize import canonicalize_expr, semantic_hash
from app.dsl.hashes import module_semantic_hash
from app.verifier.models import Finding
from app.verifier.verification import verify_claim


def _binary(op: ExprOp, left: Expr, right: Expr) -> Expr:
    return Expr(op=op, left=left, right=right)


def _policy(*, reverse: bool = False) -> PolicyModule:
    declarations = (
        SymbolDecl(symbol_id="a", name="A", sort=BOOL, description="A"),
        SymbolDecl(symbol_id="b", name="B", sort=BOOL, description="B"),
        AliasDecl(alias_id="alias_a", name="first condition", target_symbol_id="a"),
    )
    rules = (
        Rule(
            rule_id="r1",
            name="A implies B",
            guard=Expr.ref("a"),
            assertion=Expr.ref("b"),
            review_status=ReviewStatus.PUBLISHED,
            author="reviewer",
        ),
        Rule(
            rule_id="r2",
            name="true is true",
            assertion=Expr.boolean(True),
            review_status=ReviewStatus.PUBLISHED,
            author="reviewer",
        ),
    )
    return PolicyModule(
        module_id="logic-matrix",
        declarations=tuple(reversed(declarations)) if reverse else declarations,
        rules=tuple(reversed(rules)) if reverse else rules,
    )


def test_module_semantic_hash_ignores_declaration_rule_and_alias_order() -> None:
    assert module_semantic_hash(_policy()) == module_semantic_hash(_policy(reverse=True))


def test_module_semantic_hash_ignores_review_and_provenance_metadata() -> None:
    base = _policy()
    changed_rule = base.rules[0].model_copy(
        update={
            "author": "different-reviewer",
            "review_status": ReviewStatus.REVIEWED,
            "provenance": (SourceRef(span_id="span", start=0, end=1),),
        }
    )
    changed = base.model_copy(update={"rules": (changed_rule, base.rules[1])})
    assert module_semantic_hash(base) == module_semantic_hash(changed)


def test_module_semantic_hash_changes_with_logical_content() -> None:
    base = _policy()
    changed_rule = base.rules[0].model_copy(
        update={"assertion": Expr(op=ExprOp.NOT, arg=Expr.ref("b"))}
    )
    changed = base.model_copy(update={"rules": (changed_rule, base.rules[1])})
    assert module_semantic_hash(base) != module_semantic_hash(changed)


@pytest.mark.parametrize("op", [ExprOp.AND, ExprOp.OR, ExprOp.ADD, ExprOp.MUL])
def test_commutative_canonicalization_is_permutation_invariant(op: ExprOp) -> None:
    values = (
        Expr.integer(1) if op in {ExprOp.ADD, ExprOp.MUL} else Expr.boolean(True),
        Expr.integer(2) if op in {ExprOp.ADD, ExprOp.MUL} else Expr.boolean(False),
        Expr.integer(3)
        if op in {ExprOp.ADD, ExprOp.MUL}
        else Expr(op=ExprOp.NOT, arg=Expr.boolean(False)),
    )
    hashes = {
        semantic_hash(canonicalize_expr(Expr(op=op, args=tuple(order))))
        for order in permutations(values)
    }
    assert len(hashes) == 1


def test_canonicalization_is_idempotent_and_flattens_duplicates() -> None:
    nested = Expr(
        op=ExprOp.AND,
        args=(
            Expr.ref("a"),
            Expr(op=ExprOp.AND, args=(Expr.ref("a"), Expr.ref("b"))),
        ),
    )
    once = canonicalize_expr(nested)
    twice = canonicalize_expr(once)
    assert once == twice
    assert once.op == ExprOp.AND
    assert len(once.args) == 2


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            _binary(ExprOp.GT, Expr.ref("a"), Expr.ref("b")),
            _binary(ExprOp.LT, Expr.ref("b"), Expr.ref("a")),
        ),
        (
            _binary(ExprOp.GE, Expr.ref("a"), Expr.ref("b")),
            _binary(ExprOp.LE, Expr.ref("b"), Expr.ref("a")),
        ),
    ],
)
def test_directional_comparisons_have_one_canonical_form(source: Expr, expected: Expr) -> None:
    assert canonicalize_expr(source) == canonicalize_expr(expected)


def test_double_negation_canonicalizes_to_original_expression() -> None:
    expression = Expr(op=ExprOp.NOT, arg=Expr(op=ExprOp.NOT, arg=Expr.ref("a")))
    assert canonicalize_expr(expression) == Expr.ref("a")


def test_integer_division_is_exact_in_solver_and_evaluator() -> None:
    module = PolicyModule(module_id="empty", declarations=(), rules=())
    compiled = compile_policy(module)
    expression = _binary(ExprOp.DIV, Expr.integer(3), Expr.integer(2))
    z3_value = z3.simplify(compile_expr(expression, compiled.context))
    assert str(z3_value) == "3/2"
    assert evaluate(expression, {}) == Fraction(3, 2)


@pytest.mark.parametrize(
    ("premise", "conclusion", "expected"),
    [
        (Expr.ref("a"), Expr.ref("b"), Finding.VALID),
        (Expr.ref("a"), Expr(op=ExprOp.NOT, arg=Expr.ref("b")), Finding.INVALID),
        (
            Expr(op=ExprOp.AND, args=(Expr.ref("a"), Expr(op=ExprOp.NOT, arg=Expr.ref("b")))),
            Expr.ref("b"),
            Finding.IMPOSSIBLE_PREMISES,
        ),
        (Expr.boolean(True), Expr.ref("a"), Finding.SATISFIABLE_BUT_NOT_ENTAILED),
    ],
)
def test_verdict_precedence_matrix(premise: Expr, conclusion: Expr, expected: Finding) -> None:
    claim = Claim(claim_id="claim", premise=premise, conclusion=conclusion, source_text="test")
    result = verify_claim(_policy(), claim)
    assert result.finding == expected
    assert result.independently_validated


def test_compiled_policy_hash_guard_rejects_mismatched_module() -> None:
    compiled = compile_policy(_policy())
    changed = _policy().model_copy(
        update={
            "rules": (_policy().rules[0].model_copy(update={"assertion": Expr.boolean(False)}),)
        }
    )
    claim = Claim(
        claim_id="claim",
        premise=Expr.boolean(True),
        conclusion=Expr.boolean(True),
        source_text="test",
    )
    result = verify_claim(changed, claim, compiled=compiled)
    assert result.finding == Finding.POLICY_MODEL_INVALID
    assert "compiled policy" in (result.error or "")


def test_build_metadata_is_canonical_and_serializes_as_object() -> None:
    module = PolicyModule(
        module_id="metadata",
        declarations=(),
        rules=(),
        build_metadata={"z": 1, "a": "first"},
    )
    assert module.build_metadata == (("a", "first"), ("z", 1))
    assert module.model_dump(mode="json")["build_metadata"] == {"a": "first", "z": 1}
