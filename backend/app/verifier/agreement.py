from __future__ import annotations

import z3
from pydantic import BaseModel, ConfigDict, Field

from app.compiler.z3_compiler import compile_expr, compile_policy
from app.dsl.ast import Claim, PolicyModule
from app.dsl.canonicalize import canonicalize_expr, semantic_hash
from app.dsl.typecheck import validate_claim


class AgreementResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    representative_claim_id: str
    supporting_claim_ids: list[str]
    confidence_numerator: int
    confidence_denominator: int
    strict_equivalence: bool


def claims_strictly_equivalent(module: PolicyModule, left: Claim, right: Claim, *, timeout_ms: int = 2_000) -> bool:
    validate_claim(module, left.premise, left.conclusion)
    validate_claim(module, right.premise, right.conclusion)
    compiled = compile_policy(module)
    lp, lc = compile_expr(canonicalize_expr(left.premise), compiled.context), compile_expr(canonicalize_expr(left.conclusion), compiled.context)
    rp, rc = compile_expr(canonicalize_expr(right.premise), compiled.context), compile_expr(canonicalize_expr(right.conclusion), compiled.context)
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(compiled.all_constraints)
    for activation in compiled.activations.values():
        solver.add(activation)
    solver.push(); solver.add(z3.Xor(lp, rp)); premise_eq = solver.check() == z3.unsat; solver.pop()
    solver.push(); solver.add(lp, rp, z3.Xor(lc, rc)); conclusion_eq = solver.check() == z3.unsat; solver.pop()
    solver.push(); solver.add(lp); lp_sat = solver.check() == z3.sat; solver.pop()
    solver.push(); solver.add(rp); rp_sat = solver.check() == z3.sat; solver.pop()
    return premise_eq and conclusion_eq and lp_sat and rp_sat


def cluster_claims(module: PolicyModule, claims: list[Claim]) -> list[AgreementResult]:
    remaining = list(claims)
    clusters: list[AgreementResult] = []
    total = len(claims)
    while remaining:
        representative = remaining.pop(0)
        supporting = [representative]
        survivors: list[Claim] = []
        for candidate in remaining:
            if claims_strictly_equivalent(module, representative, candidate):
                supporting.append(candidate)
            else:
                survivors.append(candidate)
        remaining = survivors
        clusters.append(AgreementResult(
            representative_claim_id=representative.claim_id,
            supporting_claim_ids=[item.claim_id for item in supporting],
            confidence_numerator=len(supporting), confidence_denominator=total,
            strict_equivalence=True,
        ))
    return clusters
