from __future__ import annotations

from dataclasses import dataclass

import z3

from app.compiler.evaluator import evaluate, validate_assignment
from app.compiler.z3_compiler import CompiledPolicy, compile_expr, compile_policy, decode_model
from app.dsl.ast import Claim, Expr, ExprOp, PolicyModule
from app.dsl.canonicalize import canonicalize_expr
from app.dsl.hashes import module_semantic_hash
from app.dsl.typecheck import DSLValidationError, validate_claim
from app.verifier.models import Evidence, Finding, VerificationResult


@dataclass
class QueryResult:
    status: z3.CheckSatResult
    model: z3.ModelRef | None
    core_rule_ids: list[str]


def _query(compiled: CompiledPolicy, extra: list[z3.BoolRef], timeout_ms: int) -> QueryResult:
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.set(unsat_core=True)
    solver.add(compiled.base_constraints)
    solver.add(compiled.rule_constraints)
    solver.add(extra)
    assumptions = list(compiled.activations.values())
    status = solver.check(*assumptions)
    if status == z3.sat:
        return QueryResult(status=status, model=solver.model(), core_rule_ids=[])
    if status == z3.unsat:
        core_names = {str(item) for item in solver.unsat_core()}
        core_ids = [rule_id for rule_id, activation in compiled.activations.items() if str(activation) in core_names]
        return QueryResult(status=status, model=None, core_rule_ids=_shrink_core(compiled, extra, core_ids, timeout_ms))
    return QueryResult(status=status, model=None, core_rule_ids=[])


def _shrink_core(compiled: CompiledPolicy, extra: list[z3.BoolRef], core_ids: list[str], timeout_ms: int) -> list[str]:
    current = list(core_ids)
    for candidate in list(current):
        trial = [item for item in current if item != candidate]
        solver = z3.Solver()
        solver.set(timeout=max(50, timeout_ms // 4))
        solver.add(compiled.base_constraints)
        solver.add(compiled.rule_constraints)
        solver.add(extra)
        status = solver.check(*[compiled.activations[item] for item in trial])
        if status == z3.unsat:
            current = trial
    return current


def verify_claim(module: PolicyModule, claim: Claim, *, timeout_ms: int = 2_000) -> VerificationResult:
    policy_hash = module_semantic_hash(module)
    try:
        validate_claim(module, claim.premise, claim.conclusion)
        premise = canonicalize_expr(claim.premise)
        conclusion = canonicalize_expr(claim.conclusion)
        compiled = compile_policy(module)
    except (DSLValidationError, ValueError) as error:
        return VerificationResult(
            finding=Finding.POLICY_MODEL_INVALID,
            claim_id=claim.claim_id,
            policy_model_id=module.module_id,
            policy_semantic_hash=policy_hash,
            evidence=Evidence(note="Policy or claim did not pass deterministic validation."),
            independently_validated=False,
            error=str(error),
        )

    p = compile_expr(premise, compiled.context)
    c = compile_expr(conclusion, compiled.context)
    q_p = _query(compiled, [p], timeout_ms)
    statuses = {"premises": str(q_p.status)}
    if q_p.status == z3.unknown:
        return _unknown(module, claim, policy_hash, statuses)
    if q_p.status == z3.unsat:
        return VerificationResult(
            finding=Finding.IMPOSSIBLE_PREMISES, claim_id=claim.claim_id,
            policy_model_id=module.module_id, policy_semantic_hash=policy_hash,
            evidence=Evidence(sufficient_rule_ids=q_p.core_rule_ids, solver_statuses=statuses),
            independently_validated=_recheck_unsat_core(compiled, [p], q_p.core_rule_ids, timeout_ms),
        )

    q_true = _query(compiled, [p, c], timeout_ms)
    statuses["premises_and_conclusion"] = str(q_true.status)
    if q_true.status == z3.unknown:
        return _unknown(module, claim, policy_hash, statuses)
    if q_true.status == z3.unsat:
        return VerificationResult(
            finding=Finding.INVALID, claim_id=claim.claim_id,
            policy_model_id=module.module_id, policy_semantic_hash=policy_hash,
            evidence=Evidence(sufficient_rule_ids=q_true.core_rule_ids, solver_statuses=statuses),
            independently_validated=_recheck_unsat_core(compiled, [p, c], q_true.core_rule_ids, timeout_ms),
        )

    q_false = _query(compiled, [p, z3.Not(c)], timeout_ms)
    statuses["premises_and_not_conclusion"] = str(q_false.status)
    if q_false.status == z3.unknown:
        return _unknown(module, claim, policy_hash, statuses)
    if q_false.status == z3.unsat:
        return VerificationResult(
            finding=Finding.VALID, claim_id=claim.claim_id,
            policy_model_id=module.module_id, policy_semantic_hash=policy_hash,
            evidence=Evidence(sufficient_rule_ids=q_false.core_rule_ids, solver_statuses=statuses),
            independently_validated=_recheck_unsat_core(compiled, [p, z3.Not(c)], q_false.core_rule_ids, timeout_ms),
        )

    true_assignment = decode_model(compiled, q_true.model)
    false_assignment = decode_model(compiled, q_false.model)
    valid_true = _validate_witness(module, premise, conclusion, true_assignment, expected_conclusion=True)
    valid_false = _validate_witness(module, premise, conclusion, false_assignment, expected_conclusion=False)
    return VerificationResult(
        finding=Finding.SATISFIABLE_BUT_NOT_ENTAILED, claim_id=claim.claim_id,
        policy_model_id=module.module_id, policy_semantic_hash=policy_hash,
        evidence=Evidence(
            supports_conclusion=true_assignment,
            refutes_conclusion=false_assignment,
            solver_statuses=statuses,
            note="Both assignments were checked by the independent AST evaluator.",
        ),
        independently_validated=valid_true and valid_false,
        error=None if valid_true and valid_false else "independent witness validation failed",
    )


def _recheck_unsat_core(compiled: CompiledPolicy, extra: list[z3.BoolRef], core_ids: list[str], timeout_ms: int) -> bool:
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(compiled.base_constraints)
    solver.add(compiled.rule_constraints)
    solver.add(extra)
    return solver.check(*[compiled.activations[item] for item in core_ids]) == z3.unsat


def _validate_witness(module: PolicyModule, premise: Expr, conclusion: Expr, assignment: dict, *, expected_conclusion: bool) -> bool:
    if validate_assignment(module, assignment):
        return False
    try:
        return bool(evaluate(premise, assignment)) and bool(evaluate(conclusion, assignment)) is expected_conclusion
    except Exception:
        return False


def _unknown(module: PolicyModule, claim: Claim, policy_hash: str, statuses: dict[str, str]) -> VerificationResult:
    return VerificationResult(
        finding=Finding.SOLVER_UNKNOWN, claim_id=claim.claim_id,
        policy_model_id=module.module_id, policy_semantic_hash=policy_hash,
        evidence=Evidence(solver_statuses=statuses, note="Solver returned unknown or timed out."),
        independently_validated=False,
    )
