from __future__ import annotations

from enum import StrEnum

import z3
from pydantic import BaseModel, ConfigDict

from app.compiler.z3_compiler import CompiledPolicy, compile_expr, compile_policy
from app.dsl.ast import Claim, PolicyModule
from app.dsl.canonicalize import canonicalize_expr
from app.dsl.typecheck import validate_claim, validate_claim_expressions


class AgreementSolverUnknown(RuntimeError):
    """Raised when semantic agreement cannot be decided within the solver budget."""


class EquivalenceStatus(StrEnum):
    EQUIVALENT = "EQUIVALENT"
    DIFFERENT = "DIFFERENT"
    VACUOUS = "VACUOUS"
    UNKNOWN = "UNKNOWN"


class ClaimComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left_claim_id: str
    right_claim_id: str
    status: EquivalenceStatus
    premise_equivalent: bool | None = None
    conclusion_equivalent: bool | None = None
    left_premise_satisfiable: bool | None = None
    right_premise_satisfiable: bool | None = None


class AgreementResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    representative_claim_id: str
    supporting_claim_ids: list[str]
    confidence_numerator: int
    confidence_denominator: int
    strict_equivalence: bool


def _check(solver: z3.Solver, expression: z3.BoolRef) -> z3.CheckSatResult:
    solver.push()
    try:
        solver.add(expression)
        return solver.check()
    finally:
        solver.pop()


def compare_claims(
    module: PolicyModule,
    left: Claim,
    right: Claim,
    *,
    timeout_ms: int = 2_000,
    compiled: CompiledPolicy | None = None,
) -> ClaimComparison:
    if compiled is None:
        env = validate_claim(module, left.premise, left.conclusion)
        validate_claim_expressions(right.premise, right.conclusion, env)
        compiled = compile_policy(module, env=env)
    else:
        validate_claim_expressions(left.premise, left.conclusion, compiled.env)
        validate_claim_expressions(right.premise, right.conclusion, compiled.env)

    lp = compile_expr(canonicalize_expr(left.premise), compiled.context)
    lc = compile_expr(canonicalize_expr(left.conclusion), compiled.context)
    rp = compile_expr(canonicalize_expr(right.premise), compiled.context)
    rc = compile_expr(canonicalize_expr(right.conclusion), compiled.context)

    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(compiled.all_constraints)
    for activation in compiled.activations.values():
        solver.add(activation)

    premise_diff = _check(solver, z3.Xor(lp, rp))
    conclusion_diff = _check(solver, z3.And(lp, rp, z3.Xor(lc, rc)))
    left_sat = _check(solver, lp)
    right_sat = _check(solver, rp)

    statuses = (premise_diff, conclusion_diff, left_sat, right_sat)
    if any(status == z3.unknown for status in statuses):
        return ClaimComparison(
            left_claim_id=left.claim_id,
            right_claim_id=right.claim_id,
            status=EquivalenceStatus.UNKNOWN,
        )

    premise_eq = premise_diff == z3.unsat
    conclusion_eq = conclusion_diff == z3.unsat
    lp_sat = left_sat == z3.sat
    rp_sat = right_sat == z3.sat
    if not lp_sat or not rp_sat:
        status = EquivalenceStatus.VACUOUS
    elif premise_eq and conclusion_eq:
        status = EquivalenceStatus.EQUIVALENT
    else:
        status = EquivalenceStatus.DIFFERENT
    return ClaimComparison(
        left_claim_id=left.claim_id,
        right_claim_id=right.claim_id,
        status=status,
        premise_equivalent=premise_eq,
        conclusion_equivalent=conclusion_eq,
        left_premise_satisfiable=lp_sat,
        right_premise_satisfiable=rp_sat,
    )


def claims_strictly_equivalent(
    module: PolicyModule,
    left: Claim,
    right: Claim,
    *,
    timeout_ms: int = 2_000,
    compiled: CompiledPolicy | None = None,
) -> bool:
    comparison = compare_claims(
        module,
        left,
        right,
        timeout_ms=timeout_ms,
        compiled=compiled,
    )
    if comparison.status == EquivalenceStatus.UNKNOWN:
        raise AgreementSolverUnknown(
            f"semantic comparison timed out for {left.claim_id} and {right.claim_id}"
        )
    return comparison.status == EquivalenceStatus.EQUIVALENT


def cluster_claims(
    module: PolicyModule,
    claims: list[Claim],
    *,
    timeout_ms: int = 2_000,
) -> list[AgreementResult]:
    if not claims:
        return []
    env = validate_claim(module, claims[0].premise, claims[0].conclusion)
    for claim in claims[1:]:
        validate_claim_expressions(claim.premise, claim.conclusion, env)
    compiled = compile_policy(module, env=env)

    remaining = list(claims)
    clusters: list[AgreementResult] = []
    total = len(claims)
    while remaining:
        representative = remaining.pop(0)
        supporting = [representative]
        survivors: list[Claim] = []
        for candidate in remaining:
            if claims_strictly_equivalent(
                module,
                representative,
                candidate,
                timeout_ms=timeout_ms,
                compiled=compiled,
            ):
                supporting.append(candidate)
            else:
                survivors.append(candidate)
        remaining = survivors
        clusters.append(
            AgreementResult(
                representative_claim_id=representative.claim_id,
                supporting_claim_ids=[item.claim_id for item in supporting],
                confidence_numerator=len(supporting),
                confidence_denominator=total,
                strict_equivalence=True,
            )
        )
    return clusters
