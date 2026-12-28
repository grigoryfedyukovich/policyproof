"""Prove finite-domain preservation and replay signed change witnesses."""

from __future__ import annotations

from app.dsl.ast import Expr, ExprOp

from .scope import Scope
from .witness import Domain


def conjunction(*exprs):
    return Expr(op=ExprOp.AND, args=exprs)


def negate(expr):
    return Expr(op=ExprOp.NOT, arg=expr)


def restricted(original: Expr, proposal: Expr, scope: Scope) -> Expr:
    """Replace the original only inside the independently supplied scope."""
    return Expr(
        op=ExprOp.OR,
        args=(
            conjunction(scope.expression, proposal),
            conjunction(negate(scope.expression), original),
        ),
    )


def _verify_query(domain, term, expected, before, after, inside):
    result = domain.compare(Expr.boolean(False), term)
    status = result["status"]
    if status == "unknown":
        return {"status": "unknown", "reason": result["reason"]}
    if status == "equivalent":
        if expected:
            raise RuntimeError("UNSAT disagrees with the independent difference table")
        return {"status": "preserved"}
    if status != "distinguished":
        raise ValueError("preservation requires a consistent registered domain")
    index = domain.rows.index(result["facts"])
    if index not in expected:
        raise RuntimeError("SMT witness is absent from the independent difference table")
    return {
        "status": "violated",
        "index": index,
        "facts": result["facts"],
        "original": before[index],
        "proposal": after[index],
        "in_scope": inside[index],
    }


def check(original: Expr, proposal: Expr, scope: Scope | None, domain: Domain) -> dict:
    before, after = domain.table(original), domain.table(proposal)
    if not before:
        return {"status": "inconsistent_domain", "withdrawals": [], "additions": []}
    withdrawals = [
        index
        for index, (left, right) in enumerate(zip(before, after, strict=True))
        if left and not right
    ]
    additions = [
        index
        for index, (left, right) in enumerate(zip(before, after, strict=True))
        if right and not left
    ]
    detail = {"withdrawals": withdrawals, "additions": additions}
    if scope is None:
        return detail | {"status": "unknown_scope", "outside": None, "direction": None}

    inside = domain.table(scope.expression)
    outside = sorted(i for i in withdrawals + additions if not inside[i])
    removed, added = (
        conjunction(original, negate(proposal)),
        conjunction(negate(original), proposal),
    )
    difference = Expr(op=ExprOp.OR, args=(removed, added))
    outside_proof = _verify_query(
        domain, conjunction(difference, negate(scope.expression)), outside, before, after, inside
    )
    if scope.direction == "withdrawals":
        direction = _verify_query(domain, added, additions, before, after, inside)
    elif scope.direction == "additions":
        direction = _verify_query(domain, removed, withdrawals, before, after, inside)
    else:
        direction = {"status": "unrestricted_direction"}
    statuses = {outside_proof["status"], direction["status"]}
    state = (
        "violated"
        if "violated" in statuses
        else "unknown"
        if "unknown" in statuses
        else "preserved"
    )
    return detail | {
        "status": state,
        "outside_indices": outside,
        "outside": outside_proof,
        "direction": direction,
    }
