"""Check a native formula against independently grounded semantic expectations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import z3
from app.dsl.ast import Expr
from app.translation.decision import Observation, PublicInput, Record, SourceRule, refs
from app.translation.formula_models import FormulaReply, FormulaSymbol
from app.translation.route_compiler import all_of, identity, negate, signed
from app.translation.route_models import Guard, QuestionTarget, TargetIdentity
from app.translation.sat_diagnostics import Logic, local_slice
from app.translation.sat_diagnostics import refs as node_refs


class QuestionExpectation(QuestionTarget):
    polarity: Literal["positive", "negative"]


class RuleExpectation(SourceRule):
    scope: tuple[Guard, ...] = ()
    exceptions: tuple[Guard, ...] = ()


class SemanticContract(Record):
    question: QuestionExpectation
    rules: tuple[RuleExpectation, ...] = ()
    observations: tuple[Observation, ...] = ()
    symbols: tuple[FormulaSymbol, ...] = ()


@dataclass(frozen=True)
class SemanticIssue:
    code: str
    subject: str


@dataclass(frozen=True)
class SemanticResult:
    issues: tuple[SemanticIssue, ...]
    contract_query_finding: str
    query_only_symbols: tuple[str, ...]
    disconnected_premise_symbols: tuple[str, ...]
    branch_compatibility: dict[str, dict[str, dict[str, str]]]


def _assertion(rule: RuleExpectation, *, reverse: bool = False) -> Expr:
    left, right = rule.condition, rule.head
    if (rule.relation == "necessary") != reverse:
        left, right = right, left
    if rule.relation == "equivalent":
        body = Expr(op="eq", left=left, right=right)
    else:
        body = Expr(op="implies", antecedent=left, consequent=right)
    guards = [g.assertion for g in rule.scope] + [negate(g.assertion) for g in rule.exceptions]
    return Expr(op="implies", antecedent=all_of(guards), consequent=body) if guards else body


def _validate_evidence(public: PublicInput, contract: SemanticContract) -> None:
    for citation in contract.question.evidence:
        citation.check(public.question)
    for rule in contract.rules:
        for citation in rule.evidence:
            citation.check(public.policy_text)
        for guard in (*rule.scope, *rule.exceptions):
            for citation in guard.evidence:
                citation.check(public.policy_text)
    for observation in contract.observations:
        for citation in observation.evidence:
            citation.check(public.scenario)


def check_semantics(
    public: PublicInput,
    formula: FormulaReply,
    contract: SemanticContract,
    *,
    candidate_target: TargetIdentity | None = None,
    timeout_ms: int = 500,
) -> SemanticResult:
    """Report mismatches and branch diagnostics without changing the formula."""
    if timeout_ms <= 0:
        raise ValueError("Solver timeout must be positive")
    _validate_evidence(public, contract)
    if len({rule.rule_id for rule in contract.rules}) != len(contract.rules):
        raise ValueError("Expected policy rule IDs must be unique")

    native = formula.model_dump(mode="json")
    sorts = {symbol.symbol_id: symbol.sort for symbol in formula.declarations}
    rule_refs = set().union(*(refs(rule.assertion) for rule in formula.rules))
    premise_refs, query_refs = refs(formula.premise), refs(formula.query)
    if missing := (rule_refs | premise_refs | query_refs) - sorts.keys():
        raise ValueError(f"Saved formula uses undeclared symbols: {', '.join(sorted(missing))}")
    for symbol in contract.symbols:
        if symbol.symbol_id in sorts:
            if sorts[symbol.symbol_id] != symbol.sort:
                raise ValueError(f"Conflicting sort for {symbol.symbol_id}")
        else:
            native["declarations"].append(symbol.model_dump(mode="json"))
            sorts[symbol.symbol_id] = symbol.sort
    logic = Logic(native, timeout_ms)
    issues = []

    def term(expression: Expr):
        undeclared = refs(expression) - sorts.keys()
        if undeclared:
            raise ValueError(
                f"Expected expression uses undeclared symbols: {', '.join(sorted(undeclared))}"
            )
        value = logic.term(expression.model_dump(mode="json"))
        if not z3.is_bool(value):
            raise ValueError("Expected semantic expressions must be Boolean")
        return value

    def structural_status(*constraints):
        return logic.check(*constraints, rules=False)["status"]

    question = contract.question
    expected_query = signed(question, question.polarity)
    query = term(expected_query)
    if candidate_target is not None and candidate_target != identity(question):
        issues.append(SemanticIssue("query_target_mismatch", question.symbol_id))
    else:
        comparison = structural_status(z3.Xor(logic.query, query))
        if comparison == "unknown":
            issues.append(SemanticIssue("comparison_inconclusive", "query"))
        elif comparison == "sat":
            opposite = structural_status(logic.query == query)
            code = "query_polarity_mismatch" if opposite == "unsat" else "query_target_mismatch"
            issues.append(SemanticIssue(code, question.symbol_id))

    rules = dict(logic.rules)
    for expected in contract.rules:
        key = expected.rule_id
        asserted = rules.get(key)
        intended = term(_assertion(expected))
        if asserted is None:
            issues.append(SemanticIssue("missing_rule", key))
            continue
        comparison = structural_status(z3.Xor(asserted, intended))
        if comparison == "unsat":
            continue
        if comparison == "unknown":
            issues.append(SemanticIssue("comparison_inconclusive", key))
            continue
        if (
            expected.relation != "equivalent"
            and structural_status(z3.Xor(asserted, term(_assertion(expected, reverse=True))))
            == "unsat"
        ):
            issues.append(SemanticIssue("reversed_rule_direction", key))
            continue
        scope = term(all_of(g.assertion for g in expected.scope))
        unguarded_exception = any(
            structural_status(scope, term(g.assertion), z3.Not(asserted)) == "sat"
            for g in expected.exceptions
        )
        if unguarded_exception:
            issues.append(SemanticIssue("rule_applies_during_exception", key))
        elif expected.scope and structural_status(z3.Not(scope), z3.Not(asserted)) == "sat":
            issues.append(SemanticIssue("rule_applies_outside_scope", key))
        else:
            issues.append(SemanticIssue("rule_assertion_mismatch", key))

    premise_status = structural_status(logic.observed)
    for index, observation in enumerate(contract.observations):
        assertion = term(observation.assertion)
        if premise_status == "sat":
            comparison = structural_status(logic.observed, z3.Not(assertion))
            if comparison != "unsat":
                code = "observation_missing" if comparison == "sat" else "comparison_inconclusive"
                issues.append(SemanticIssue(code, f"observation[{index}]"))

    expected_refs = refs(expected_query)
    selected = local_slice(native | {"query": expected_query.model_dump(mode="json")})["rules"]
    connected = expected_refs.union(*(node_refs(rule["assertion"]) for rule in selected))

    # Diagnose the independently specified question under the saved theory and premise.
    branches = {"yes": query, "no": z3.Not(query)}
    statuses = {
        name: logic.check(logic.observed, branch)["status"] for name, branch in branches.items()
    }
    finding = {
        ("sat", "sat"): "OPEN",
        ("sat", "unsat"): "ENTAILED",
        ("unsat", "sat"): "REFUTED",
        ("unsat", "unsat"): "INCONSISTENT",
    }.get((statuses["yes"], statuses["no"]), "UNKNOWN")
    compatibility = {}
    if finding == "OPEN":
        for symbol in sorted(connected - expected_refs):
            if sorts[symbol] != "Bool":
                continue
            value = logic.symbols[symbol]
            results = {
                name: {
                    "true": logic.check(logic.observed, branch, value)["status"],
                    "false": logic.check(logic.observed, branch, z3.Not(value))["status"],
                }
                for name, branch in branches.items()
            }
            if results["yes"] != results["no"]:
                compatibility[symbol] = results
    return SemanticResult(
        tuple(issues),
        finding,
        tuple(sorted(query_refs - rule_refs - premise_refs)),
        tuple(sorted(premise_refs - connected)),
        compatibility,
    )
