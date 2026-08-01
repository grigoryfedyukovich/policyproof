from __future__ import annotations

from enum import StrEnum

import z3

from app.compiler.z3_compiler import CompiledPolicy, compile_expr, compile_policy
from app.dsl.ast import Claim, PolicyModule
from app.dsl.canonicalize import canonicalize_expr


class VerificationQueryKind(StrEnum):
    PREMISES = "PREMISES"
    PREMISES_AND_CONCLUSION = "PREMISES_AND_CONCLUSION"
    PREMISES_AND_NOT_CONCLUSION = "PREMISES_AND_NOT_CONCLUSION"


def policy_to_smt2(module: PolicyModule, *, compiled: CompiledPolicy | None = None) -> str:
    compiled_policy = compiled or compile_policy(module)
    solver = z3.Solver()
    solver.add(compiled_policy.base_constraints)
    solver.add(compiled_policy.rule_constraints)
    solver.add(list(compiled_policy.activations.values()))
    return str(solver.to_smt2())


def verification_query_to_smt2(
    module: PolicyModule,
    claim: Claim,
    kind: VerificationQueryKind,
    *,
    compiled: CompiledPolicy | None = None,
) -> str:
    compiled_policy = compiled or compile_policy(module)
    gi_by_id = {inst.group_id: inst for inst in claim.group_instantiations}
    premise = compile_expr(
        canonicalize_expr(claim.premise), compiled_policy.context, group_instantiations=gi_by_id
    )
    conclusion = compile_expr(
        canonicalize_expr(claim.conclusion),
        compiled_policy.context,
        group_instantiations=gi_by_id,
    )
    solver = z3.Solver()
    solver.add(compiled_policy.base_constraints)
    solver.add(compiled_policy.rule_constraints)
    solver.add(list(compiled_policy.activations.values()))
    solver.add(premise)
    if kind == VerificationQueryKind.PREMISES:
        pass
    elif kind == VerificationQueryKind.PREMISES_AND_CONCLUSION:
        solver.add(conclusion)
    elif kind == VerificationQueryKind.PREMISES_AND_NOT_CONCLUSION:
        solver.add(z3.Not(conclusion))
    else:
        raise ValueError(f"unsupported verification query kind: {kind!r}")
    return str(solver.to_smt2())
