from __future__ import annotations

import pytest
from app.compiler.smtlib_compiler import VerificationQueryKind, verification_query_to_smt2
from app.dsl.ast import (
    BOOL,
    Claim,
    Expr,
    ExprOp,
    GroupDecl,
    GroupInstantiation,
    GroupMember,
    PolicyModule,
    Rule,
    SymbolDecl,
)
from app.dsl.canonicalize import canonicalize_expr, semantic_hash
from app.dsl.hashes import module_semantic_hash
from app.dsl.renderer import render_expr, render_module
from app.dsl.typecheck import (
    MAX_GROUP_MEMBERS,
    DSLComplexityError,
    DSLValidationError,
    TypeEnvironment,
    infer_sort,
    validate_claim,
    validate_group_instantiations,
    validate_module,
)
from app.verifier.models import Finding
from app.verifier.verification import verify_claim
from pydantic import ValidationError


def sym(symbol_id: str) -> SymbolDecl:
    return SymbolDecl(symbol_id=symbol_id, name=symbol_id, sort=BOOL, description=symbol_id)


def ref(symbol_id: str) -> Expr:
    return Expr.ref(symbol_id)


def group_module(
    *, attributes: tuple[str, ...] = ("consents",), extra_rules: tuple[Rule, ...] = ()
) -> tuple[PolicyModule, GroupDecl]:
    group = GroupDecl(
        group_id="parental_resp",
        name="Parental responsibility holders",
        attributes=attributes,
        description="everyone with parental responsibility for the child",
    )
    module = PolicyModule(
        module_id="surname-change",
        declarations=(sym("all_consent"), sym("outcome"), group),
        rules=(
            Rule(
                rule_id="r1",
                name="consent authorises the outcome",
                assertion=Expr(
                    op=ExprOp.IMPLIES, antecedent=ref("all_consent"), consequent=ref("outcome")
                ),
            ),
            *extra_rules,
        ),
    )
    return module, group


# ── AST-level validation ─────────────────────────────────────────────────────


def test_group_decl_requires_at_least_one_attribute() -> None:
    with pytest.raises(ValidationError, match="at least one attribute"):
        GroupDecl(group_id="g", name="G", attributes=())


def test_group_decl_rejects_duplicate_attributes() -> None:
    with pytest.raises(ValidationError, match="unique"):
        GroupDecl(group_id="g", name="G", attributes=("consents", "consents"))


@pytest.mark.parametrize("op", [ExprOp.FORALL, ExprOp.EXISTS])
def test_forall_exists_require_group_and_attribute(op: ExprOp) -> None:
    with pytest.raises(ValidationError, match="group_id and attribute"):
        Expr(op=op, group_id="g")
    with pytest.raises(ValidationError, match="group_id and attribute"):
        Expr(op=op, attribute="a")


def test_forall_rejects_unrelated_extra_field() -> None:
    with pytest.raises(ValidationError):
        Expr(op=ExprOp.FORALL, group_id="g", attribute="a", symbol_id="x")


def test_forall_exists_helper_constructors() -> None:
    assert Expr.forall("g", "a") == Expr(op=ExprOp.FORALL, group_id="g", attribute="a")
    assert Expr.exists("g", "a") == Expr(op=ExprOp.EXISTS, group_id="g", attribute="a")


def test_group_member_rejects_duplicate_attribute_values() -> None:
    with pytest.raises(ValidationError, match="duplicate attribute"):
        GroupMember(member_id="m1", values=(("consents", True), ("consents", False)))


def test_group_instantiation_rejects_duplicate_member_ids() -> None:
    with pytest.raises(ValidationError, match="duplicate member_id"):
        GroupInstantiation(
            group_id="g",
            members=(GroupMember(member_id="m1"), GroupMember(member_id="m1")),
        )


def test_claim_rejects_duplicate_group_ids_in_instantiations() -> None:
    with pytest.raises(ValidationError, match="duplicate group_id"):
        Claim(
            claim_id="c1",
            premise=Expr.boolean(True),
            conclusion=Expr.boolean(True),
            source_text="x",
            group_instantiations=(
                GroupInstantiation(group_id="g"),
                GroupInstantiation(group_id="g"),
            ),
        )


# ── typecheck ─────────────────────────────────────────────────────────────────


def test_infer_sort_forall_exists_returns_bool() -> None:
    module, _group = group_module()
    env = TypeEnvironment.from_module(module)
    assert infer_sort(Expr.forall("parental_resp", "consents"), env) == BOOL
    assert infer_sort(Expr.exists("parental_resp", "consents"), env) == BOOL


def test_infer_sort_rejects_unknown_group() -> None:
    module, _group = group_module()
    env = TypeEnvironment.from_module(module)
    with pytest.raises(DSLValidationError, match="unknown group"):
        infer_sort(Expr.forall("no_such_group", "consents"), env)


def test_infer_sort_rejects_unknown_attribute() -> None:
    module, _group = group_module()
    env = TypeEnvironment.from_module(module)
    with pytest.raises(DSLValidationError, match="unknown attribute"):
        infer_sort(Expr.forall("parental_resp", "no_such_attribute"), env)


@pytest.mark.parametrize(
    "make_rule",
    [
        lambda: Rule(
            rule_id="bad",
            name="bad",
            guard=Expr.forall("parental_resp", "consents"),
            assertion=Expr(
                op=ExprOp.IMPLIES, antecedent=Expr.boolean(True), consequent=ref("outcome")
            ),
        ),
        lambda: Rule(
            rule_id="bad",
            name="bad",
            exceptions=(Expr.forall("parental_resp", "consents"),),
            assertion=Expr(
                op=ExprOp.IMPLIES, antecedent=Expr.boolean(True), consequent=ref("outcome")
            ),
        ),
        lambda: Rule(
            rule_id="bad",
            name="bad",
            assertion=Expr(
                op=ExprOp.IMPLIES,
                antecedent=Expr.forall("parental_resp", "consents"),
                consequent=ref("outcome"),
            ),
        ),
    ],
    ids=["guard", "exception", "assertion"],
)
def test_validate_rule_rejects_group_ref_anywhere_in_a_rule(make_rule) -> None:
    group = GroupDecl(
        group_id="parental_resp", name="Group", attributes=("consents",), description="x"
    )
    module = PolicyModule(
        module_id="m",
        declarations=(sym("outcome"), group),
        rules=(make_rule(),),
    )
    with pytest.raises(DSLValidationError, match="cannot use forall/exists"):
        validate_module(module)


def test_validate_rule_accepts_ordinary_aggregate_symbol_in_a_rule() -> None:
    # The correct pattern: a flat aggregate boolean in the rule; the
    # quantifier only ever appears in a claim's premise, never here.
    module, _group = group_module()
    validate_module(module)  # must not raise


def test_validate_group_instantiations_rejects_missing_instantiation() -> None:
    module, _group = group_module()
    env = validate_module(module)
    premise = Expr.forall("parental_resp", "consents")
    with pytest.raises(DSLValidationError, match="no GroupInstantiation"):
        validate_group_instantiations(premise, ref("outcome"), env, ())


def test_validate_group_instantiations_rejects_oversized_group() -> None:
    module, _group = group_module()
    env = validate_module(module)
    premise = Expr.forall("parental_resp", "consents")
    too_many = GroupInstantiation(
        group_id="parental_resp",
        members=tuple(
            GroupMember(member_id=f"m{i}", values=(("consents", True),))
            for i in range(MAX_GROUP_MEMBERS + 1)
        ),
    )
    with pytest.raises(DSLComplexityError, match="exceeds max members"):
        validate_group_instantiations(premise, ref("outcome"), env, (too_many,))


def test_validate_group_instantiations_rejects_undeclared_attribute() -> None:
    module, _group = group_module()
    env = validate_module(module)
    premise = Expr.forall("parental_resp", "consents")
    bad = GroupInstantiation(
        group_id="parental_resp",
        members=(GroupMember(member_id="m1", values=(("bogus", True),)),),
    )
    with pytest.raises(DSLValidationError, match="undeclared attribute"):
        validate_group_instantiations(premise, ref("outcome"), env, (bad,))


def test_validate_claim_accepts_valid_group_usage() -> None:
    module, _group = group_module()
    premise = Expr(
        op=ExprOp.EQ, left=ref("all_consent"), right=Expr.forall("parental_resp", "consents")
    )
    instantiation = GroupInstantiation(
        group_id="parental_resp",
        members=(GroupMember(member_id="m1", values=(("consents", True),)),),
    )
    validate_claim(module, premise, ref("outcome"), (instantiation,))  # must not raise


# ── live solver integration (Z3 + independent evaluator) ────────────────────


def _forall_claim(members: tuple[GroupMember, ...]) -> Claim:
    return Claim(
        claim_id="c1",
        premise=Expr(
            op=ExprOp.EQ, left=ref("all_consent"), right=Expr.forall("parental_resp", "consents")
        ),
        conclusion=ref("outcome"),
        source_text="x",
        group_instantiations=(GroupInstantiation(group_id="parental_resp", members=members),),
    )


def _exists_claim(members: tuple[GroupMember, ...]) -> Claim:
    return Claim(
        claim_id="c1",
        premise=Expr(
            op=ExprOp.EQ, left=ref("all_consent"), right=Expr.exists("parental_resp", "consents")
        ),
        conclusion=ref("outcome"),
        source_text="x",
        group_instantiations=(GroupInstantiation(group_id="parental_resp", members=members),),
    )


@pytest.mark.parametrize(
    ("claim", "expected"),
    [
        pytest.param(_forall_claim(()), Finding.VALID, id="forall-empty-vacuously-true"),
        pytest.param(
            _forall_claim((GroupMember(member_id="m1", values=(("consents", True),)),)),
            Finding.VALID,
            id="forall-one-true-member",
        ),
        pytest.param(
            _forall_claim(
                (
                    GroupMember(member_id="m1", values=(("consents", True),)),
                    GroupMember(member_id="m2", values=(("consents", False),)),
                )
            ),
            Finding.SATISFIABLE_BUT_NOT_ENTAILED,
            id="forall-one-false-member",
        ),
        pytest.param(
            _forall_claim((GroupMember(member_id="m1"),)),
            Finding.SATISFIABLE_BUT_NOT_ENTAILED,
            id="forall-unknown-member-is-free-variable",
        ),
        pytest.param(
            _exists_claim(()),
            Finding.SATISFIABLE_BUT_NOT_ENTAILED,
            id="exists-empty-vacuously-false",
        ),
        pytest.param(
            _exists_claim(
                (
                    GroupMember(member_id="m1", values=(("consents", False),)),
                    GroupMember(member_id="m2", values=(("consents", True),)),
                )
            ),
            Finding.VALID,
            id="exists-one-true-member",
        ),
    ],
)
def test_verify_claim_quantifier_semantics(claim: Claim, expected: Finding) -> None:
    module, _group = group_module()
    result = verify_claim(module, claim, timeout_ms=3_000)
    assert result.finding == expected, result.error
    # The independent (non-Z3) evaluator must agree, not just the compiler.
    assert result.independently_validated, result.model_dump()


def test_mixed_known_and_unknown_members_only_unknown_one_is_free() -> None:
    module, _group = group_module()
    claim = _forall_claim(
        (
            GroupMember(member_id="m1", values=(("consents", True),)),
            GroupMember(member_id="m2"),  # unknown -- can go either way
        )
    )
    result = verify_claim(module, claim, timeout_ms=3_000)
    assert result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED
    assert result.independently_validated, result.model_dump()


def test_forall_referencing_a_group_with_no_instantiation_is_policy_model_invalid() -> None:
    module, _group = group_module()
    claim = Claim(
        claim_id="c1",
        premise=Expr.forall("parental_resp", "consents"),
        conclusion=ref("outcome"),
        source_text="x",
        group_instantiations=(),  # referenced but never instantiated
    )
    result = verify_claim(module, claim, timeout_ms=3_000)
    assert result.finding == Finding.POLICY_MODEL_INVALID


def test_nested_forall_inside_and() -> None:
    module, _group = group_module()
    claim = Claim(
        claim_id="c1",
        premise=Expr(
            op=ExprOp.EQ,
            left=ref("all_consent"),
            right=Expr(
                op=ExprOp.AND,
                args=(Expr.forall("parental_resp", "consents"), Expr.boolean(True)),
            ),
        ),
        conclusion=ref("outcome"),
        source_text="x",
        group_instantiations=(
            GroupInstantiation(
                group_id="parental_resp",
                members=(GroupMember(member_id="m1", values=(("consents", True),)),),
            ),
        ),
    )
    result = verify_claim(module, claim, timeout_ms=3_000)
    assert result.finding == Finding.VALID
    assert result.independently_validated, result.model_dump()


# ── SMT-LIB / cvc5 cross-check path ──────────────────────────────────────────


def test_verification_query_to_smt2_handles_group_claim() -> None:
    module, _group = group_module()
    claim = _forall_claim((GroupMember(member_id="m1", values=(("consents", True),)),))
    smt2 = verification_query_to_smt2(module, claim, VerificationQueryKind.PREMISES_AND_CONCLUSION)
    assert "(check-sat)" in smt2


# ── renderer ──────────────────────────────────────────────────────────────────


def test_render_forall_exists() -> None:
    assert render_expr(Expr.forall("parental_resp", "consents")) == (
        "FOR ALL members OF parental_resp: consents"
    )
    assert render_expr(Expr.exists("parental_resp", "consents")) == (
        "EXISTS a member OF parental_resp: consents"
    )


def test_render_not_forall_does_not_raise() -> None:
    text = render_expr(Expr(op=ExprOp.NOT, arg=Expr.forall("g", "a")))
    assert "FOR ALL" in text


def test_render_module_includes_group_decl() -> None:
    module, _group = group_module()
    text = render_module(module)
    assert "GROUP parental_resp {consents}" in text


# ── hashing / canonicalization ───────────────────────────────────────────────


def test_group_decl_hash_ignores_attribute_declaration_order() -> None:
    a = GroupDecl(group_id="g", name="G", attributes=("x", "y"), description="d")
    b = GroupDecl(group_id="g", name="G", attributes=("y", "x"), description="d")
    module_a = PolicyModule(module_id="m", declarations=(a,), rules=())
    module_b = PolicyModule(module_id="m", declarations=(b,), rules=())
    assert module_semantic_hash(module_a) == module_semantic_hash(module_b)


def test_canonicalize_expr_leaves_forall_exists_unchanged() -> None:
    expr = Expr.forall("g", "a")
    assert canonicalize_expr(expr) == expr


def test_semantic_hash_distinguishes_forall_from_exists() -> None:
    assert semantic_hash(Expr.forall("g", "a")) != semantic_hash(Expr.exists("g", "a"))


def test_semantic_hash_distinguishes_different_groups() -> None:
    assert semantic_hash(Expr.forall("g1", "a")) != semantic_hash(Expr.forall("g2", "a"))
