from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import z3

from app.compiler.evaluator import EvaluationError, evaluate, get_assignment_failures
from app.compiler.z3_compiler import (
    CompiledPolicy,
    compile_expr,
    compile_policy,
    decode_group_assignments,
    decode_model,
)
from app.dsl.ast import Claim, Expr, ExprOp, GroupInstantiation, PolicyModule, Rule
from app.dsl.canonicalize import canonicalize_expr
from app.dsl.hashes import module_semantic_hash
from app.dsl.typecheck import (
    DSLComplexityError,
    DSLValidationError,
    validate_claim,
    validate_claim_expressions,
    validate_group_instantiations,
)
from app.solvers.cvc5_runner import (
    CVC5Rechecker,
    RecheckStatus,
    ValidityRechecker,
)
from app.verifier.models import Evidence, Finding, VerificationResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class QueryResult:
    status: z3.CheckSatResult
    model: z3.ModelRef | None
    core_rule_ids: list[str]


@dataclass
class SmtDumpSession:
    """Stateful SMT2 dump sink for one benchmark item/run.

    Every verifier `_query()` invocation gets a distinct numbered file.
    A single session should be shared across the primary verification and any
    follow-up checks (confirmatory, heuristic, dual-check) so no dump is
    overwritten.
    """

    directory: Path
    stem: str
    _index: int = 0

    def next_path(self, label: str) -> Path:
        self._index += 1
        safe_label = "-".join(
            part for part in label.replace("_", "-").split() if part
        )
        return self.directory / f"{self.stem}-{self._index:03d}-{safe_label}.smt2"


def _dump_solver_query(
    path: Path,
    solver: z3.Solver,
    assumptions: list[z3.BoolRef],
) -> None:
    """Dump the exact Phase-3 solver query in SMT-LIB2 form.

    ``solver.to_smt2()`` contains the asserted constraints, while
    ``solver.check(*assumptions)`` supplies activation literals separately.
    Append the corresponding ``check-sat-assuming`` command so the file
    captures both parts of the actual query sent to Z3.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    text = solver.to_smt2().rstrip()
    # ``Solver.to_smt2()`` appends a plain ``(check-sat)`` command.
    # The live verifier calls ``solver.check(*assumptions)`` instead, so
    # remove that generated command and emit exactly one equivalent
    # ``check-sat-assuming`` command below.
    if text.endswith("(check-sat)"):
        text = text[: -len("(check-sat)")].rstrip()
    if assumptions:
        text += "\n(check-sat-assuming (" + " ".join(map(str, assumptions)) + "))"
    else:
        text += "\n(check-sat)"
    text += "\n"
    path.write_text(text, encoding="utf-8")



def _expr_symbol_refs(expr: Expr) -> set[str]:
    """Return all policy symbol IDs referenced by an expression."""
    refs: set[str] = set()

    def visit(node: Expr | None) -> None:
        if node is None:
            return
        if node.op.value == "ref" and node.symbol_id:
            refs.add(node.symbol_id)
            return
        for child in (
            node.arg,
            node.left,
            node.right,
            node.antecedent,
            node.consequent,
        ):
            visit(child)
        for child in node.args:
            visit(child)

    visit(expr)
    return refs


def _rule_antecedent(rule: Rule) -> Expr | None:
    """Return the rule assertion's condition/premise, if it has one."""
    assertion = rule.assertion
    if assertion.op == ExprOp.IMPLIES:
        return assertion.antecedent
    return None


def _rule_consequent(rule: Rule) -> Expr | None:
    """Return the part of a rule assertion that is being asserted."""
    assertion = rule.assertion
    if assertion.op == ExprOp.IMPLIES:
        return assertion.consequent
    return assertion


def _rule_fires_in_witness(
    rule: Rule,
    assignment: Mapping[str, Any],
    *,
    group_instantiations: Mapping[str, GroupInstantiation] | None = None,
) -> tuple[bool | None, str]:
    """Evaluate whether ``rule`` actually fires under ``assignment``.

    Mirrors the compiled Z3 activation constraint exactly (see
    app.compiler.z3_compiler.compile_policy):
        activation => ((guard AND NOT(any exception)) => assertion)
    so the real firing precondition is ``guard AND NOT(exceptions) AND
    antecedent`` -- the antecedent only exists when the assertion itself is
    an ``implies``; a bare-fact assertion is gated by guard/exceptions alone.
    A prior version of this check looked only at ``assertion.antecedent``,
    which silently ignored the guard and exceptions entirely: a rule blocked
    by a false guard (or a triggered exception) was never reported as
    suspect even though that is exactly the situation this check exists to
    surface, and a bare-fact rule (no top-level ``implies``) was skipped
    outright regardless of its guard.

    Returns ``(fires, reason)``. ``fires`` is ``None`` when some part of the
    firing condition could not be evaluated reliably -- the caller should
    not report a rule it can't reason about. ``reason`` is a short,
    human-readable explanation of which part evaluated FALSE, populated
    only when ``fires`` is ``False``.
    """
    try:
        guard_value = bool(
            evaluate(rule.guard, assignment, group_instantiations=group_instantiations)
        )
    except Exception:
        return None, ""
    if not guard_value:
        return False, "guard evaluated FALSE in the SAT model"

    for exception in rule.exceptions:
        try:
            exception_value = bool(
                evaluate(exception, assignment, group_instantiations=group_instantiations)
            )
        except Exception:
            return None, ""
        if exception_value:
            return False, "an exception evaluated TRUE in the SAT model"

    antecedent = _rule_antecedent(rule)
    if antecedent is None:
        return True, ""
    try:
        antecedent_value = bool(
            evaluate(antecedent, assignment, group_instantiations=group_instantiations)
        )
    except Exception:
        return None, ""
    if not antecedent_value:
        return False, "premise/antecedent evaluated FALSE in the SAT model"
    return True, ""


def _literal_value(expr: Expr) -> Any:
    if expr.op == ExprOp.BOOL:
        return expr.bool_value
    if expr.op == ExprOp.INT:
        return expr.int_value
    if expr.op == ExprOp.REAL:
        return expr.real_value.as_fraction()
    if expr.op == ExprOp.ENUM:
        return expr.enum_member
    raise ValueError(f"not a literal: {expr.op}")


_LITERAL_OPS = (ExprOp.BOOL, ExprOp.INT, ExprOp.REAL, ExprOp.ENUM)


def _consequent_pin(consequent: Expr) -> tuple[str, Any] | None:
    """If ``consequent`` is a single boolean ref, its negation, or an
    equality between a ref and a literal, return the ``(symbol_id, value)``
    it forces when it holds. Returns ``None`` for anything more complex (a
    conjunction/disjunction of several facts, a comparison other than
    equality, etc.) -- callers then fall back to the conservative
    symbol-overlap heuristic rather than guess what the consequent pins.
    """
    if consequent.op == ExprOp.REF and consequent.symbol_id:
        return consequent.symbol_id, True
    if (
        consequent.op == ExprOp.NOT
        and consequent.arg is not None
        and consequent.arg.op == ExprOp.REF
        and consequent.arg.symbol_id
    ):
        return consequent.arg.symbol_id, False
    if consequent.op == ExprOp.EQ and consequent.left is not None and consequent.right is not None:
        left, right = consequent.left, consequent.right
        if left.op == ExprOp.REF and left.symbol_id and right.op in _LITERAL_OPS:
            return left.symbol_id, _literal_value(right)
        if right.op == ExprOp.REF and right.symbol_id and left.op in _LITERAL_OPS:
            return right.symbol_id, _literal_value(left)
    return None


def _find_suspect_rules(
    module: PolicyModule,
    assignment: Mapping[str, Any],
    conclusion: Expr,
    *,
    group_instantiations: Mapping[str, GroupInstantiation] | None = None,
) -> tuple[tuple[str, ...], dict[str, str]]:
    """Find rules that could explain a false conclusion but cannot fire.

    A rule is suspect when all of the following hold:
      1. its asserted conclusion shares a symbol with the question conclusion;
      2. forcing that consequent's symbol to the value it pins would actually
         make ``conclusion`` evaluate to TRUE (skipped -- i.e. NOT filtered
         out -- whenever the consequent is too complex for `_consequent_pin`
         to pin down a definite value; see that function). Without this
         check, a rule whose consequent asserts the OPPOSITE of what's
         needed (e.g. a denial rule) was flagged as suspect merely for
         sharing a symbol with the conclusion, even though firing it could
         never have made the conclusion true;
      3. the rule does not actually fire in the witness model, once its
         guard, exceptions, and (if present) antecedent are ALL accounted
         for -- see `_rule_fires_in_witness` (a prior version looked only at
         the antecedent, missing guard/exception-gated rules entirely).

    This is a debugging aid, not a proof that the rule is wrong. Returns
    ``(suspect_rule_ids, reasons)`` where ``reasons`` maps each suspect id to
    a short explanation of why it didn't fire.
    """
    question_refs = _expr_symbol_refs(conclusion)
    if not question_refs:
        return (), {}

    suspect_ids: list[str] = []
    reasons: dict[str, str] = {}
    for rule in module.rules:
        consequent = _rule_consequent(rule)
        if consequent is None:
            continue
        assertion_refs = _expr_symbol_refs(consequent)
        if not (assertion_refs & question_refs):
            continue

        pin = _consequent_pin(consequent)
        if pin is not None:
            pinned_symbol, pinned_value = pin
            hypothetical = dict(assignment)
            hypothetical[pinned_symbol] = pinned_value
            try:
                would_satisfy = bool(
                    evaluate(conclusion, hypothetical, group_instantiations=group_instantiations)
                )
            except Exception:
                # Cannot determine either way; stay conservative and don't
                # filter this rule out on that basis.
                would_satisfy = True
            if not would_satisfy:
                # Firing this rule could not have made the conclusion true
                # (e.g. it asserts the opposite of what's needed) -- not a
                # meaningful "should have fired" candidate.
                continue

        fires, reason = _rule_fires_in_witness(
            rule, assignment, group_instantiations=group_instantiations
        )
        if fires is None:
            # Some part of the firing condition could not be evaluated
            # reliably; do not report a rule we can't reason about.
            continue
        if not fires:
            suspect_ids.append(rule.rule_id)
            reasons[rule.rule_id] = reason
    return tuple(suspect_ids), reasons

def _query(
    compiled: CompiledPolicy,
    extra: list[z3.BoolRef],
    timeout_ms: int,
    *,
    dump_session: SmtDumpSession | None = None,
    dump_label: str | None = None,
) -> QueryResult:
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.set(unsat_core=True)
    solver.add(compiled.base_constraints)
    solver.add(compiled.rule_constraints)
    solver.add(extra)
    assumptions = list(compiled.activations.values())
    if dump_session is not None:
        dump_path = dump_session.next_path(dump_label or "query")
        _dump_solver_query(dump_path, solver, assumptions)
    status = solver.check(*assumptions)
    if status == z3.sat:
        return QueryResult(status=status, model=solver.model(), core_rule_ids=[])
    if status == z3.unsat:
        core_names = {str(item) for item in solver.unsat_core()}
        core_ids = [
            rule_id
            for rule_id, activation in compiled.activations.items()
            if str(activation) in core_names
        ]
        return QueryResult(
            status=status,
            model=None,
            core_rule_ids=_shrink_core(compiled, extra, core_ids, timeout_ms),
        )
    return QueryResult(status=status, model=None, core_rule_ids=[])


def _shrink_core(
    compiled: CompiledPolicy,
    extra: list[z3.BoolRef],
    core_ids: list[str],
    timeout_ms: int,
) -> list[str]:
    current = list(core_ids)
    for candidate in list(current):
        trial = [item for item in current if item != candidate]
        solver = z3.Solver()
        solver.set(timeout=max(250, timeout_ms // 2))
        solver.add(compiled.base_constraints)
        solver.add(compiled.rule_constraints)
        solver.add(extra)
        status = solver.check(*[compiled.activations[item] for item in trial])
        if status == z3.unsat:
            current = trial
    return current


def verify_claim(
    module: PolicyModule,
    claim: Claim,
    *,
    timeout_ms: int = 2_000,
    compiled: CompiledPolicy | None = None,
    high_assurance: bool = False,
    secondary_timeout_ms: int | None = None,
    secondary_rechecker: ValidityRechecker | None = None,
    smt_dump_session: SmtDumpSession | None = None,
) -> VerificationResult:
    policy_hash = module_semantic_hash(module)
    try:
        if compiled is None:
            env = validate_claim(
                module, claim.premise, claim.conclusion, claim.group_instantiations
            )
            compiled_policy = compile_policy(module, env=env)
        else:
            if compiled.semantic_hash != policy_hash:
                raise DSLValidationError(
                    "compiled policy does not match the supplied policy module"
                )
            validate_claim_expressions(
                claim.premise,
                claim.conclusion,
                compiled.env,
            )
            validate_group_instantiations(
                claim.premise,
                claim.conclusion,
                compiled.env,
                claim.group_instantiations,
            )
            # Rule IDs do not affect denotation but do identify proof evidence.
            # Recompile if cached provenance uses different rule identities.
            compiled_policy = (compiled if compiled.module.rules == module.rules
                               else compile_policy(module))
        premise = canonicalize_expr(claim.premise)
        conclusion = canonicalize_expr(claim.conclusion)
    except DSLComplexityError as error:
        return VerificationResult(
            finding=Finding.TOO_COMPLEX,
            claim_id=claim.claim_id,
            policy_model_id=module.module_id,
            policy_semantic_hash=policy_hash,
            evidence=Evidence(note="Policy or claim exceeded configured complexity limits."),
            independently_validated=False,
            error=str(error),
        )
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

    gi_by_id = {inst.group_id: inst for inst in claim.group_instantiations}
    p = compile_expr(premise, compiled_policy.context, group_instantiations=gi_by_id)
    c = compile_expr(conclusion, compiled_policy.context, group_instantiations=gi_by_id)
    q_p = _query(
        compiled_policy,
        [p],
        timeout_ms,
        dump_session=smt_dump_session,
        dump_label="premises",
    )
    statuses = {"premises": str(q_p.status)}
    if q_p.status == z3.unknown:
        return _unknown(module, claim, policy_hash, statuses)
    if q_p.status == z3.unsat:
        evidence = Evidence(
            note="UNSAT core rechecked with the same compiler and solver; not an independent translation proof.",
            sufficient_rule_ids=tuple(q_p.core_rule_ids),
            solver_statuses=statuses,
        )
        if not _recheck_unsat_core(
            compiled_policy,
            [p],
            q_p.core_rule_ids,
            timeout_ms,
        ):
            return _internal_error(
                module,
                claim,
                policy_hash,
                evidence,
                "independent recheck failed for impossible premises",
            )
        return VerificationResult(
            finding=Finding.IMPOSSIBLE_PREMISES,
            claim_id=claim.claim_id,
            policy_model_id=module.module_id,
            policy_semantic_hash=policy_hash,
            evidence=evidence,
            independently_validated=True,
        )

    q_true = _query(
        compiled_policy,
        [p, c],
        timeout_ms,
        dump_session=smt_dump_session,
        dump_label="premises-and-conclusion",
    )
    statuses["premises_and_conclusion"] = str(q_true.status)
    if q_true.status == z3.unknown:
        return _unknown(module, claim, policy_hash, statuses)
    if q_true.status == z3.unsat:
        evidence = Evidence(
            note="UNSAT core rechecked with the same compiler and solver; not an independent translation proof.",
            sufficient_rule_ids=tuple(q_true.core_rule_ids),
            solver_statuses=statuses,
        )
        if not _recheck_unsat_core(
            compiled_policy,
            [p, c],
            q_true.core_rule_ids,
            timeout_ms,
        ):
            return _internal_error(
                module,
                claim,
                policy_hash,
                evidence,
                "independent recheck failed for invalid conclusion",
            )
        return VerificationResult(
            finding=Finding.INVALID,
            claim_id=claim.claim_id,
            policy_model_id=module.module_id,
            policy_semantic_hash=policy_hash,
            evidence=evidence,
            independently_validated=True,
        )

    q_false = _query(
        compiled_policy,
        [p, z3.Not(c)],
        timeout_ms,
        dump_session=smt_dump_session,
        dump_label="premises-and-not-conclusion",
    )
    statuses["premises_and_not_conclusion"] = str(q_false.status)
    if q_false.status == z3.unknown:
        return _unknown(module, claim, policy_hash, statuses)
    if q_false.status == z3.unsat:
        evidence = Evidence(
            note="UNSAT core rechecked with the same compiler and solver; not an independent translation proof.",
            sufficient_rule_ids=tuple(q_false.core_rule_ids),
            solver_statuses=statuses,
        )
        if not _recheck_unsat_core(
            compiled_policy,
            [p, z3.Not(c)],
            q_false.core_rule_ids,
            timeout_ms,
        ):
            return _internal_error(
                module,
                claim,
                policy_hash,
                evidence,
                "independent recheck failed for valid conclusion",
            )

        rechecker = secondary_rechecker
        if high_assurance and rechecker is None:
            rechecker = CVC5Rechecker()
        if rechecker is not None:
            recheck = rechecker.recheck_validity(
                module,
                claim,
                timeout_ms=secondary_timeout_ms or timeout_ms,
            )
            statuses["secondary_validity"] = recheck.status.value
            evidence = Evidence(
                sufficient_rule_ids=tuple(q_false.core_rule_ids),
                solver_statuses=statuses,
                secondary_solver_recheck=recheck,
            )
            if recheck.status == RecheckStatus.DISAGREED_SAT:
                return _internal_error(
                    module,
                    claim,
                    policy_hash,
                    evidence,
                    "independent solver disagreed with the primary VALID verdict",
                )
            if recheck.status == RecheckStatus.ERROR:
                return _internal_error(
                    module,
                    claim,
                    policy_hash,
                    evidence,
                    recheck.detail or "independent solver replay failed",
                )
            if high_assurance and recheck.status != RecheckStatus.CONFIRMED_UNSAT:
                return VerificationResult(
                    finding=Finding.SOLVER_UNKNOWN,
                    claim_id=claim.claim_id,
                    policy_model_id=module.module_id,
                    policy_semantic_hash=policy_hash,
                    evidence=evidence,
                    independently_validated=False,
                    error=recheck.detail or "independent solver did not confirm validity",
                )

        return VerificationResult(
            finding=Finding.VALID,
            claim_id=claim.claim_id,
            policy_model_id=module.module_id,
            policy_semantic_hash=policy_hash,
            evidence=evidence,
            independently_validated=True,
        )

    if q_true.model is None or q_false.model is None:
        return _internal_error(
            module,
            claim,
            policy_hash,
            Evidence(solver_statuses=statuses),
            "solver reported SAT without returning both witness models",
        )

    true_assignment = decode_model(compiled_policy, q_true.model)
    false_assignment = decode_model(compiled_policy, q_false.model)
    if gi_by_id:
        true_assignment = {
            **true_assignment,
            **decode_group_assignments(gi_by_id, compiled_policy.env.groups, q_true.model),
        }
        false_assignment = {
            **false_assignment,
            **decode_group_assignments(gi_by_id, compiled_policy.env.groups, q_false.model),
        }
    valid_true, true_error = _validate_witness(
        module,
        premise,
        conclusion,
        true_assignment,
        expected_conclusion=True,
        group_instantiations=gi_by_id,
    )
    valid_false, false_error = _validate_witness(
        module,
        premise,
        conclusion,
        false_assignment,
        expected_conclusion=False,
        group_instantiations=gi_by_id,
    )
    suspect_rule_ids, suspect_rule_reasons = _find_suspect_rules(
        module,
        false_assignment,
        conclusion,
        group_instantiations=gi_by_id,
    )
    evidence = Evidence(
        supports_conclusion=true_assignment,
        refutes_conclusion=false_assignment,
        solver_statuses=statuses,
        suspect_rule_ids=suspect_rule_ids,
        suspect_rule_reasons=suspect_rule_reasons,
        note="Both assignments were checked by the independent AST evaluator.",
    )
    if not valid_true or not valid_false:
        details = (
            "; ".join(item for item in (true_error, false_error) if item)
            or "independent witness validation failed"
        )
        return _internal_error(
            module,
            claim,
            policy_hash,
            evidence,
            details,
        )
    return VerificationResult(
        finding=Finding.SATISFIABLE_BUT_NOT_ENTAILED,
        claim_id=claim.claim_id,
        policy_model_id=module.module_id,
        policy_semantic_hash=policy_hash,
        evidence=evidence,
        independently_validated=True,
    )


def _recheck_unsat_core(
    compiled: CompiledPolicy,
    extra: list[z3.BoolRef],
    core_ids: list[str],
    timeout_ms: int,
) -> bool:
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(compiled.base_constraints)
    solver.add(compiled.rule_constraints)
    solver.add(extra)
    status = solver.check(*[compiled.activations[item] for item in core_ids])
    return bool(status == z3.unsat)


def _validate_witness(
    module: PolicyModule,
    premise: Expr,
    conclusion: Expr,
    assignment: dict[str, Any],
    *,
    expected_conclusion: bool,
    group_instantiations: Mapping[str, GroupInstantiation] | None = None,
) -> tuple[bool, str | None]:
    failures = get_assignment_failures(module, assignment)
    if failures:
        return False, ", ".join(failures)
    try:
        premise_value = bool(
            evaluate(premise, assignment, group_instantiations=group_instantiations)
        )
        conclusion_value = bool(
            evaluate(conclusion, assignment, group_instantiations=group_instantiations)
        )
        if not premise_value:
            return False, "witness does not satisfy the premise"
        if conclusion_value is not expected_conclusion:
            return (
                False,
                "witness conclusion value disagrees with the solver result",
            )
        return True, None
    except EvaluationError as error:
        logger.error("witness validation failed: %s", error)
        return False, str(error)
    except Exception as error:  # defensive boundary around independent checker
        logger.exception("unexpected error in witness validation")
        return False, f"unexpected evaluator error: {type(error).__name__}"


def _internal_error(
    module: PolicyModule,
    claim: Claim,
    policy_hash: str,
    evidence: Evidence,
    message: str,
) -> VerificationResult:
    logger.error(
        "internal validation error for policy=%s claim=%s: %s",
        module.module_id,
        claim.claim_id,
        message,
    )
    return VerificationResult(
        finding=Finding.INTERNAL_VALIDATION_ERROR,
        claim_id=claim.claim_id,
        policy_model_id=module.module_id,
        policy_semantic_hash=policy_hash,
        evidence=evidence,
        independently_validated=False,
        error=message,
    )


def _unknown(
    module: PolicyModule,
    claim: Claim,
    policy_hash: str,
    statuses: dict[str, str],
) -> VerificationResult:
    return VerificationResult(
        finding=Finding.SOLVER_UNKNOWN,
        claim_id=claim.claim_id,
        policy_model_id=module.module_id,
        policy_semantic_hash=policy_hash,
        evidence=Evidence(
            solver_statuses=statuses,
            note="Solver returned unknown or timed out.",
        ),
        independently_validated=False,
    )
