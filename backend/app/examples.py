from __future__ import annotations

from app.dsl.ast import (
    BOOL,
    REAL,
    Claim,
    DeclarationStatus,
    Expr,
    ExprOp,
    PolicyModule,
    ReviewStatus,
    Rule,
    SourceRef,
    SymbolBounds,
    SymbolDecl,
)


def and_(*args: Expr) -> Expr:
    return Expr(op=ExprOp.AND, args=args)


def eq(left: Expr, right: Expr) -> Expr:
    return Expr(op=ExprOp.EQ, left=left, right=right)


def ge(left: Expr, right: Expr) -> Expr:
    return Expr(op=ExprOp.GE, left=left, right=right)


def lt(left: Expr, right: Expr) -> Expr:
    return Expr(op=ExprOp.LT, left=left, right=right)


def not_(arg: Expr) -> Expr:
    return Expr(op=ExprOp.NOT, arg=arg)


def park_policy() -> PolicyModule:
    source = SourceRef(span_id="park_policy", start=0, end=500)
    declarations = (
        SymbolDecl(
            symbol_id="is_low_season",
            name="is_low_season",
            sort=BOOL,
            description="Visit occurs in low season",
            provenance=(source,),
            status=DeclarationStatus.PUBLISHED,
        ),
        SymbolDecl(
            symbol_id="admission_fee",
            name="admission_fee",
            sort=REAL,
            description="Final admission fee",
            bounds=SymbolBounds(minimum="0"),
            provenance=(source,),
            status=DeclarationStatus.PUBLISHED,
        ),
        SymbolDecl(
            symbol_id="available_budget",
            name="available_budget",
            sort=REAL,
            description="Available budget",
            bounds=SymbolBounds(minimum="0"),
            provenance=(source,),
            status=DeclarationStatus.PUBLISHED,
        ),
        SymbolDecl(
            symbol_id="is_entry_allowed",
            name="is_entry_allowed",
            sort=BOOL,
            description="Whether entry is affordable",
            provenance=(source,),
            status=DeclarationStatus.PUBLISHED,
        ),
    )
    rules = (
        Rule(
            rule_id="low_season_fee",
            name="Low-season fee",
            guard=Expr.ref("is_low_season"),
            assertion=eq(Expr.ref("admission_fee"), Expr.rational(75, 2)),
            provenance=(source,),
            review_status=ReviewStatus.PUBLISHED,
            author="EXAMPLE",
        ),
        Rule(
            rule_id="regular_fee",
            name="Regular fee",
            guard=not_(Expr.ref("is_low_season")),
            assertion=eq(Expr.ref("admission_fee"), Expr.rational(50)),
            provenance=(source,),
            review_status=ReviewStatus.PUBLISHED,
            author="EXAMPLE",
        ),
        Rule(
            rule_id="entry_definition",
            name="Entry affordability",
            assertion=eq(
                Expr.ref("is_entry_allowed"),
                ge(Expr.ref("available_budget"), Expr.ref("admission_fee")),
            ),
            provenance=(source,),
            review_status=ReviewStatus.PUBLISHED,
            author="EXAMPLE",
        ),
    )
    return PolicyModule(
        module_id="park_policy_v1",
        source_document_ids=("park_policy",),
        declarations=declarations,
        rules=rules,
    )


def demo_claims() -> dict[str, Claim]:
    low_budget_40 = and_(
        Expr.ref("is_low_season"), eq(Expr.ref("available_budget"), Expr.rational(40))
    )
    return {
        "valid": Claim(
            claim_id="valid",
            premise=low_budget_40,
            conclusion=Expr.ref("is_entry_allowed"),
            source_text="In low season, a budget of $40 is enough.",
        ),
        "invalid": Claim(
            claim_id="invalid",
            premise=low_budget_40,
            conclusion=not_(Expr.ref("is_entry_allowed")),
            source_text="In low season, a budget of $40 is not enough.",
        ),
        "satisfiable": Claim(
            claim_id="satisfiable",
            premise=eq(Expr.ref("available_budget"), Expr.rational(40)),
            conclusion=Expr.ref("is_entry_allowed"),
            source_text="A budget of $40 is enough.",
        ),
        "impossible": Claim(
            claim_id="impossible",
            premise=lt(Expr.ref("available_budget"), Expr.rational(0)),
            conclusion=Expr.ref("is_entry_allowed"),
            source_text="With a negative budget, entry is allowed.",
        ),
    }
