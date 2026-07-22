from __future__ import annotations

from enum import StrEnum
from typing import Any

import z3
from pydantic import BaseModel, ConfigDict

from app.compiler.evaluator import get_assignment_failures
from app.compiler.z3_compiler import CompiledPolicy, compile_expr, compile_policy, decode_model
from app.dsl.ast import Claim, Expr, ExprOp, PolicyModule, Rule
from app.dsl.canonicalize import canonicalize_expr
from app.verifier.models import Finding, VerificationResult
from app.verifier.verification import verify_claim


class TestOrigin(StrEnum):
    MANUAL = "MANUAL"
    GENERATED = "GENERATED"


class PolicyTestCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    test_id: str
    claim: Claim
    expected_finding: Finding
    origin: TestOrigin = TestOrigin.MANUAL
    target_rule_id: str | None = None
    description: str | None = None


class PolicyTestResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    test_case: PolicyTestCase
    actual: VerificationResult
    passed: bool


class GeneratedRuleTest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    rule_id: str
    entailment_test: PolicyTestCase
    entailment_result: VerificationResult
    non_vacuous: bool
    satisfying_assignment: dict[str, Any] | None = None
    violating_assignment_without_rule: dict[str, Any] | None = None
    notes: tuple[str, ...] = ()


class GeneratedPolicyTestSuite(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    policy_model_id: str
    tests: tuple[GeneratedRuleTest, ...]
    all_entailment_tests_passed: bool


def _effective_guard(rule: Rule) -> Expr:
    terms: list[Expr] = [rule.guard]
    if rule.exceptions:
        terms.append(
            Expr(
                op=ExprOp.NOT,
                arg=Expr(op=ExprOp.OR, args=rule.exceptions),
            )
        )
    return terms[0] if len(terms) == 1 else Expr(op=ExprOp.AND, args=tuple(terms))


def run_policy_tests(
    module: PolicyModule,
    cases: list[PolicyTestCase],
    *,
    timeout_ms: int = 2_000,
) -> tuple[PolicyTestResult, ...]:
    compiled = compile_policy(module)
    return tuple(
        PolicyTestResult(
            test_case=case,
            actual=(
                result := verify_claim(
                    module,
                    case.claim,
                    timeout_ms=timeout_ms,
                    compiled=compiled,
                )
            ),
            passed=result.finding == case.expected_finding,
        )
        for case in cases
    )


def _model_for(
    module: PolicyModule,
    compiled: CompiledPolicy,
    *,
    extra: list[z3.BoolRef],
    disabled_rule_id: str | None = None,
    timeout_ms: int,
) -> tuple[z3.CheckSatResult, dict[str, Any] | None]:
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(compiled.base_constraints)
    solver.add(compiled.rule_constraints)
    solver.add(extra)
    assumptions = [
        activation
        for rule_id, activation in compiled.activations.items()
        if rule_id != disabled_rule_id
    ]
    status = solver.check(*assumptions)
    if status != z3.sat:
        return status, None
    assignment = decode_model(compiled, solver.model())
    if get_assignment_failures(module, assignment) and disabled_rule_id is None:
        return z3.unknown, None
    return status, assignment


def generate_policy_tests(
    module: PolicyModule,
    *,
    timeout_ms: int = 2_000,
) -> GeneratedPolicyTestSuite:
    compiled = compile_policy(module)
    generated: list[GeneratedRuleTest] = []
    for rule in module.rules:
        guard = canonicalize_expr(_effective_guard(rule))
        assertion = canonicalize_expr(rule.assertion)
        claim = Claim(
            claim_id=f"generated_entailment__{rule.rule_id}",
            premise=guard,
            conclusion=assertion,
            source_text=f"Generated entailment test for rule {rule.rule_id}",
            source_spans=rule.provenance,
        )
        case = PolicyTestCase(
            test_id=f"test_entailment__{rule.rule_id}",
            claim=claim,
            expected_finding=Finding.VALID,
            origin=TestOrigin.GENERATED,
            target_rule_id=rule.rule_id,
            description="The effective rule guard must entail its assertion.",
        )
        result = verify_claim(module, claim, timeout_ms=timeout_ms, compiled=compiled)
        z3_guard = compile_expr(guard, compiled.context)
        z3_assertion = compile_expr(assertion, compiled.context)
        status, satisfying = _model_for(
            module,
            compiled,
            extra=[z3_guard, z3_assertion],
            timeout_ms=timeout_ms,
        )
        violating_status, violating = _model_for(
            module,
            compiled,
            extra=[z3_guard, z3.Not(z3_assertion)],
            disabled_rule_id=rule.rule_id,
            timeout_ms=timeout_ms,
        )
        notes: list[str] = []
        if status == z3.unsat:
            notes.append("Rule guard is vacuous under the complete policy model.")
        elif status == z3.unknown:
            notes.append("Solver could not establish a satisfying rule scenario.")
        if violating_status == z3.unsat:
            notes.append("The assertion remains entailed even with this rule disabled.")
        elif violating_status == z3.unknown:
            notes.append("Solver could not search for a violating scenario without the rule.")
        generated.append(
            GeneratedRuleTest(
                rule_id=rule.rule_id,
                entailment_test=case,
                entailment_result=result,
                non_vacuous=status == z3.sat,
                satisfying_assignment=satisfying,
                violating_assignment_without_rule=violating,
                notes=tuple(notes),
            )
        )
    return GeneratedPolicyTestSuite(
        policy_model_id=module.module_id,
        tests=tuple(generated),
        all_entailment_tests_passed=all(
            item.entailment_result.finding == Finding.VALID for item in generated
        ),
    )


class PolicyTestSuiteStatus(StrEnum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class PolicyTestSuite(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    suite_id: str
    version_id: str
    name: str
    mandatory: bool = True
    status: PolicyTestSuiteStatus = PolicyTestSuiteStatus.DRAFT
    cases: tuple[PolicyTestCase, ...]
    created_by: str
    created_at: str


class PolicyTestSuiteRun(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    run_id: str
    suite_id: str
    version_id: str
    results: tuple[PolicyTestResult, ...]
    passed: bool
    runner: str
    created_at: str
