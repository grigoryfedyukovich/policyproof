"""Check a native formula against independently grounded semantic expectations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import z3
from app.dsl.ast import Expr, Rational
from app.dsl.canonicalize import canonicalize_expr
from app.translation.decision import Citation, Observation, PublicInput, Record, SourceRule, refs
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol
from app.translation.route_compiler import all_of, any_of, identity, negate
from app.translation.route_models import Guard, QuestionTarget, TargetIdentity
from app.translation.sat_diagnostics import Logic, local_slice, probe
from app.translation.sat_diagnostics import refs as node_refs
from pydantic import Field, StrictInt, model_validator


class QuantityThreshold(Record):
    symbol_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    quantity: str = Field(min_length=1)
    operator: Literal["eq", "ne", "lt", "le", "gt", "ge"]
    bound: StrictInt | Rational
    evidence: tuple[Citation, ...] = Field(min_length=1)


class QuestionExpectation(QuestionTarget):
    polarity: Literal["positive", "negative"]
    threshold: QuantityThreshold | None = Field(
        default=None, exclude_if=lambda threshold: threshold is None
    )


class CompoundQuestionExpectation(Record):
    operator: Literal["and", "or"]
    components: tuple[QuestionExpectation, ...] = Field(min_length=2)
    evidence: tuple[Citation, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def distinct_components(self) -> CompoundQuestionExpectation:
        if len({part.symbol_id for part in self.components}) != len(self.components):
            raise ValueError("Compound question components require distinct symbols")
        return self


Question = QuestionExpectation | CompoundQuestionExpectation
OppositeAnswers = Literal["possible", "impossible", "unknown", "not_open"]


class RuleExpectation(SourceRule):
    scope: tuple[Guard, ...] = ()
    exceptions: tuple[Guard, ...] = ()


class SemanticContract(Record):
    question: Question
    rules: tuple[RuleExpectation, ...] = ()
    observations: tuple[Observation, ...] = ()
    symbols: tuple[FormulaSymbol, ...] = ()
    query_definition_rule_ids: tuple[str, ...] = Field(default=(), exclude_if=lambda ids: not ids)


@dataclass(frozen=True)
class SemanticIssue:
    code: str
    subject: str


@dataclass(frozen=True)
class ConditionalFinding:
    rule_id: str
    condition: Expr
    if_true: str
    if_false: str


@dataclass(frozen=True)
class QuestionObservationFinding:
    observation_index: int
    premise_finding: str
    query_finding_if_observed: str
    reviewed_query_finding_if_observed: str | None = None


@dataclass(frozen=True)
class SemanticResult:
    issues: tuple[SemanticIssue, ...]
    contract_query_finding: str
    reviewed_query_finding: str
    reviewed_rule_ids: tuple[str, ...]
    reviewed_observation_indices: tuple[int, ...]
    reviewed_supports_saved_answer: bool
    reviewed_conditionals: tuple[ConditionalFinding, ...]
    query_only_symbols: tuple[str, ...]
    disconnected_premise_symbols: tuple[str, ...]
    branch_compatibility: dict[str, dict[str, dict[str, str]]]


@dataclass(frozen=True)
class QuestionObservationResult(SemanticResult):
    question_observation_findings: tuple[QuestionObservationFinding, ...]


@dataclass(frozen=True)
class ReadingResult:
    question: Question
    semantics: SemanticResult


@dataclass(frozen=True)
class ReadingsResult:
    readings: tuple[ReadingResult, ...]
    reviewed_decision: Literal["yes", "no"] | None
    reviewed_supports_saved_answer: bool


@dataclass(frozen=True)
class ReviewedWitnessPair:
    yes: dict[str, bool | int | str]
    no: dict[str, bool | int | str]
    differing_facts: tuple[str, ...]


@dataclass(frozen=True)
class ReviewedBranchDiagnosis:
    semantics: SemanticResult
    witness_probe_finding: str | None
    witnesses: ReviewedWitnessPair | None


@dataclass(frozen=True)
class SameFactDiagnosis:
    semantics: SemanticResult
    shared_facts: tuple[str, ...]
    opposite_answers: OppositeAnswers


@dataclass(frozen=True)
class SavedInputCondition:
    symbol_id: str
    if_true: str
    if_false: str


@dataclass(frozen=True)
class GuardDefinition:
    symbol_id: str
    rule_id: str
    expression: Expr


@dataclass(frozen=True)
class DefinedGuardFinding(ConditionalFinding):
    definitions: tuple[GuardDefinition, ...]
    input_symbols: tuple[str, ...]


@dataclass(frozen=True)
class SavedQueryDiagnosis:
    finding: str
    query_only_symbols: tuple[str, ...]
    query_completely_disconnected: bool
    shared_inputs: tuple[str, ...]
    opposite_answers_with_shared_inputs: OppositeAnswers
    opposite_answers_varying_query_symbols: OppositeAnswers
    other_decisive_outputs: dict[str, str]
    inconclusive_output_symbols: tuple[str, ...]
    input_conditions: tuple[SavedInputCondition, ...]
    inconclusive_input_symbols: tuple[str, ...]
    rule_conditions: tuple[ConditionalFinding, ...]
    inconclusive_rule_ids: tuple[str, ...]
    defined_rule_conditions: tuple[DefinedGuardFinding, ...]
    inconclusive_defined_rule_ids: tuple[str, ...]


@dataclass(frozen=True)
class PremiseRemovalCheck:
    assertion: Expr
    opposite_status: str


@dataclass(frozen=True)
class SavedProofDiagnosis:
    finding: str
    premise_checks: tuple[PremiseRemovalCheck, ...]
    rule_checks: dict[str, str]


@dataclass(frozen=True)
class SavedProofSupport:
    finding: str
    premise_indices: tuple[int, ...]
    rule_ids: tuple[str, ...]
    branch_statuses: dict[str, str]
    inclusion_minimal: bool


def _applicability(rule: RuleExpectation) -> tuple[Expr, ...]:
    return tuple(g.assertion for g in rule.scope) + tuple(
        negate(g.assertion) for g in rule.exceptions
    )


def _assertion(rule: RuleExpectation, *, reverse: bool = False) -> Expr:
    left, right = rule.condition, rule.head
    if (rule.relation == "necessary") != reverse:
        left, right = right, left
    if rule.relation == "equivalent":
        body = Expr(op="eq", left=left, right=right)
    else:
        body = Expr(op="implies", antecedent=left, consequent=right)
    guards = _applicability(rule)
    return Expr(op="implies", antecedent=all_of(guards), consequent=body) if guards else body


def _component_query(target: QuestionExpectation) -> Expr:
    affirmative = Expr.ref(target.symbol_id)
    if (threshold := target.threshold) is not None:
        bound = threshold.bound
        value = (
            Expr.integer(bound)
            if isinstance(bound, int)
            else Expr.rational(bound.numerator, bound.denominator)
        )
        comparison = Expr(op=threshold.operator, left=Expr.ref(threshold.symbol_id), right=value)
        affirmative = all_of((affirmative, comparison))
    return affirmative if target.polarity == "positive" else negate(affirmative)


def _query(question: Question) -> Expr:
    if isinstance(question, QuestionExpectation):
        return _component_query(question)
    components = (_component_query(part) for part in question.components)
    return all_of(components) if question.operator == "and" else any_of(components)


def _validate_evidence(public: PublicInput, contract: SemanticContract) -> None:
    for citation in contract.question.evidence:
        citation.check(public.question)
    compound = isinstance(contract.question, CompoundQuestionExpectation)
    targets = contract.question.components if compound else (contract.question,)
    for part in targets:
        if compound:
            for citation in part.evidence:
                citation.check(public.question)
        if part.threshold is not None:
            for citation in part.threshold.evidence:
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


def _finding(statuses: dict[str, str]) -> str:
    return {
        ("sat", "sat"): "OPEN",
        ("sat", "unsat"): "ENTAILED",
        ("unsat", "sat"): "REFUTED",
        ("unsat", "unsat"): "INCONSISTENT",
    }.get((statuses["yes"], statuses["no"]), "UNKNOWN")


def _saved_finding(logic: Logic, query: z3.BoolRef, *assumptions: z3.BoolRef) -> str:
    return _finding(
        {
            "yes": logic.check(logic.observed, *assumptions, query)["status"],
            "no": logic.check(logic.observed, *assumptions, z3.Not(query))["status"],
        }
    )


def check_semantics(
    public: PublicInput,
    formula: FormulaReply,
    contract: SemanticContract,
    *,
    candidate_target: TargetIdentity | None = None,
    query_definition_rule_id: str | None = None,
    query_definition_rule_ids: Sequence[str] = (),
    question_observations: Sequence[Observation] = (),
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
    factual_symbols = {symbol.symbol_id for symbol in formula.declarations if symbol.role == "fact"}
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
            if symbol.role == "fact":
                factual_symbols.add(symbol.symbol_id)
    logic = Logic(native, timeout_ms)
    issues = []
    reviewed_rules = {}
    reviewed_observations = {}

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
    scalar_question = isinstance(question, QuestionExpectation)
    subject = question.symbol_id if scalar_question else "query"
    targets = (question,) if scalar_question else question.components
    target_symbols = {target.symbol_id for target in targets}
    for target in targets:
        if sorts.get(target.symbol_id) != "Bool":
            raise ValueError("Question target must use a declared Boolean symbol")
        if target.threshold is not None and sorts.get(target.threshold.symbol_id) not in {
            "Int",
            "Real",
        }:
            raise ValueError("Question threshold must use a declared numeric symbol")
    expected_query = _query(question)
    expected_refs = refs(expected_query)
    query = term(expected_query)
    # Decision outputs and reviewed rule heads cannot be used as factual inputs.
    factual_symbols -= expected_refs.union(formula.outputs, *(refs(r.head) for r in contract.rules))
    definition_ids = tuple(query_definition_rule_ids)
    if query_definition_rule_id is not None:
        definition_ids = (query_definition_rule_id, *definition_ids)
    if definition_ids and contract.query_definition_rule_ids:
        raise ValueError(
            "Supply query definitions through either the contract or checker arguments"
        )
    definition_ids = definition_ids or contract.query_definition_rule_ids
    if definition_ids:
        expectations = {rule.rule_id: rule for rule in contract.rules}
        defined_targets = set()
        for key in definition_ids:
            definition = expectations.get(key)
            if (
                definition is None
                or definition.relation != "equivalent"
                or definition.head.op != "ref"
                or definition.head.symbol_id not in target_symbols
                or definition.scope
                or definition.exceptions
            ):
                raise ValueError(
                    "Query definition must be an unguarded equivalence for the question target"
                )
            target = definition.head.symbol_id
            if target in defined_targets:
                raise ValueError("Select only one query definition per target")
            defined_targets.add(target)
            inputs = refs(definition.condition)
            if not inputs or not inputs <= factual_symbols:
                raise ValueError("Query definition must use factual inputs")
            term(definition.condition)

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
            reviewed_rules[key] = asserted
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

    if candidate_target is not None and (
        not scalar_question or candidate_target != identity(question)
    ):
        issues.insert(0, SemanticIssue("query_target_mismatch", subject))
    else:
        definition_scope = tuple(
            reviewed_rules[key] for key in definition_ids if key in reviewed_rules
        )
        comparison = structural_status(*definition_scope, z3.Xor(logic.query, query))
        if comparison == "unknown":
            issues.insert(0, SemanticIssue("comparison_inconclusive", "query"))
        elif comparison == "sat":
            opposite = structural_status(*definition_scope, logic.query == query)
            code = "query_polarity_mismatch" if opposite == "unsat" else "query_target_mismatch"
            issues.insert(0, SemanticIssue(code, subject))

    premise_status = structural_status(logic.observed)
    for index, observation in enumerate(contract.observations):
        assertion = term(observation.assertion)
        if premise_status == "sat":
            comparison = structural_status(logic.observed, z3.Not(assertion))
            if comparison == "unsat":
                reviewed_observations[index] = assertion
            else:
                code = "observation_missing" if comparison == "sat" else "comparison_inconclusive"
                issues.append(SemanticIssue(code, f"observation[{index}]"))
        elif premise_status == "unknown":
            issues.append(SemanticIssue("comparison_inconclusive", f"observation[{index}]"))

    selected = local_slice(native | {"query": expected_query.model_dump(mode="json")})["rules"]
    connected = expected_refs.union(*(node_refs(rule["assertion"]) for rule in selected))

    # Diagnose the independently specified question under the saved theory and premise.
    branches = {"yes": query, "no": z3.Not(query)}
    finding = _saved_finding(logic, query)
    reviewed_assertions = (*reviewed_rules.values(), *reviewed_observations.values())

    def reviewed_result(*assumptions):
        return _finding(
            {
                name: structural_status(*reviewed_assertions, *assumptions, branch)
                for name, branch in branches.items()
            }
        )

    question_findings = []
    for index, observation in enumerate(question_observations):
        for citation in observation.evidence:
            citation.check(public.question)
        symbols = refs(observation.assertion)
        if not symbols or not symbols <= factual_symbols - query_refs:
            raise ValueError("Question observations must use independent factual inputs")
        assertion = term(observation.assertion)
        question_findings.append(
            QuestionObservationFinding(
                index,
                _finding(
                    {
                        "yes": structural_status(logic.observed, assertion),
                        "no": structural_status(logic.observed, z3.Not(assertion)),
                    }
                ),
                _saved_finding(logic, query, assertion),
                reviewed_result(assertion),
            )
        )

    reviewed_finding = reviewed_result()
    conditionals = []
    if reviewed_finding == "OPEN":
        for rule in contract.rules:
            if rule.rule_id not in reviewed_rules:
                continue
            inputs = tuple(
                part
                for part in (rule.condition, *_applicability(rule))
                if refs(part)
                and refs(part) <= factual_symbols
                and z3.is_bool(logic.term(part.model_dump(mode="json")))
            )
            candidates = (*inputs, all_of(inputs)) if len(inputs) > 1 else inputs
            seen = set()
            for original in dict.fromkeys(candidates):
                assertion = term(original)
                condition = canonicalize_expr(original)
                if (
                    condition != original
                    and structural_status(z3.Xor(assertion, term(condition))) != "unsat"
                ):
                    condition = original
                if condition in seen:
                    continue
                seen.add(condition)
                if_true, if_false = reviewed_result(assertion), reviewed_result(z3.Not(assertion))
                possible = {"OPEN", "ENTAILED", "REFUTED"}
                if if_true != if_false and {if_true, if_false} <= possible:
                    conditionals.append(
                        ConditionalFinding(rule.rule_id, condition, if_true, if_false)
                    )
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
    result = SemanticResult(
        issues=tuple(issues),
        contract_query_finding=finding,
        reviewed_query_finding=reviewed_finding,
        reviewed_rule_ids=tuple(sorted(reviewed_rules)),
        reviewed_observation_indices=tuple(reviewed_observations),
        reviewed_supports_saved_answer=(
            not issues and finding == reviewed_finding and finding in {"ENTAILED", "REFUTED"}
        ),
        reviewed_conditionals=tuple(conditionals),
        query_only_symbols=tuple(sorted(query_refs - rule_refs - premise_refs)),
        disconnected_premise_symbols=tuple(sorted(premise_refs - connected)),
        branch_compatibility=compatibility,
    )
    if question_findings:
        return QuestionObservationResult(
            **vars(result), question_observation_findings=tuple(question_findings)
        )
    return result


def check_readings(
    public: PublicInput,
    formula: FormulaReply,
    contracts: Sequence[SemanticContract],
    *,
    candidate_target: TargetIdentity | None = None,
    timeout_ms: int = 500,
) -> ReadingsResult:
    """Evaluate independently reviewed alternatives without combining their theories."""
    targets = {canonicalize_expr(_query(item.question)) for item in contracts}
    if len(contracts) < 2 or len(targets) != len(contracts):
        raise ValueError("Supply at least two distinct signed question targets")
    readings = tuple(
        ReadingResult(
            contract.question,
            check_semantics(
                public, formula, contract, candidate_target=candidate_target, timeout_ms=timeout_ms
            ),
        )
        for contract in contracts
    )
    findings = {item.semantics.reviewed_query_finding for item in readings}
    decision: Literal["yes", "no"] | None = None
    if findings == {"ENTAILED"}:
        decision = "yes"
    elif findings == {"REFUTED"}:
        decision = "no"

    # An alternative reading can differ from the saved query even when its own proof agrees.
    all_sources_match = all(
        issue.code in {"query_target_mismatch", "query_polarity_mismatch"}
        for item in readings
        for issue in item.semantics.issues
    )
    return ReadingsResult(
        readings=readings,
        reviewed_decision=decision,
        reviewed_supports_saved_answer=(
            decision is not None
            and all_sources_match
            and any(item.semantics.reviewed_supports_saved_answer for item in readings)
        ),
    )


def _reviewed_program(
    formula: FormulaReply, contract: SemanticContract, semantics: SemanticResult
) -> FormulaReply:
    symbols = {item.symbol_id: item for item in (*contract.symbols, *formula.declarations)}
    return formula.model_copy(
        update={
            "declarations": tuple(symbols.values()),
            "rules": tuple(
                rule for rule in formula.rules if rule.rule_id in semantics.reviewed_rule_ids
            ),
            "premise": all_of(
                contract.observations[index].assertion
                for index in semantics.reviewed_observation_indices
            ),
            "query": _query(contract.question),
        }
    )


def diagnose_reviewed_branches(
    public: PublicInput,
    formula: FormulaReply,
    contract: SemanticContract,
    *,
    candidate_target: TargetIdentity | None = None,
    timeout_ms: int = 500,
) -> ReviewedBranchDiagnosis:
    """Find checked models of both answers using only the reviewed theory and facts."""
    semantics = check_semantics(
        public, formula, contract, candidate_target=candidate_target, timeout_ms=timeout_ms
    )
    if semantics.reviewed_query_finding != "OPEN":
        return ReviewedBranchDiagnosis(semantics, None, None)

    reviewed = _reviewed_program(formula, contract, semantics)
    program = reviewed.model_dump(mode="json")
    result = probe(program, timeout_ms=timeout_ms, support=False)
    if result["finding"] != "OPEN":
        return ReviewedBranchDiagnosis(semantics, result["finding"], None)

    # Include observation links when tracing what can be relevant to the question.
    observation_links = [
        {
            "rule_id": f"observation[{index}]",
            "assertion": contract.observations[index].assertion.model_dump(mode="json"),
        }
        for index in semantics.reviewed_observation_indices
    ]
    relevant_rules = local_slice(program | {"rules": [*program["rules"], *observation_links]})[
        "rules"
    ]
    relevant_symbols = refs(reviewed.query).union(
        *(node_refs(rule["assertion"]) for rule in relevant_rules)
    )
    decisions = refs(reviewed.query).union(
        formula.outputs, *(refs(rule.head) for rule in contract.rules)
    )
    yes, no = result["yes"]["model"], result["no"]["model"]
    differing_facts = tuple(
        sorted(
            item.symbol_id
            for item in reviewed.declarations
            if item.role == "fact"
            and item.symbol_id in relevant_symbols - decisions
            and yes[item.symbol_id] != no[item.symbol_id]
        )
    )
    return ReviewedBranchDiagnosis(
        semantics, result["finding"], ReviewedWitnessPair(yes, no, differing_facts)
    )


def check_same_fact_answers(
    public: PublicInput,
    formula: FormulaReply,
    contract: SemanticContract,
    *,
    candidate_target: TargetIdentity | None = None,
    timeout_ms: int = 500,
) -> SameFactDiagnosis:
    """Test whether the reviewed theory allows both answers for any shared fact assignment."""
    semantics = check_semantics(
        public, formula, contract, candidate_target=candidate_target, timeout_ms=timeout_ms
    )
    if semantics.reviewed_query_finding != "OPEN":
        status = "unknown" if semantics.reviewed_query_finding == "UNKNOWN" else "not_open"
        return SameFactDiagnosis(semantics, (), status)

    reviewed = _reviewed_program(formula, contract, semantics)
    targets = (
        (contract.question,)
        if isinstance(contract.question, QuestionExpectation)
        else contract.question.components
    )
    nonfactual = {target.symbol_id for target in targets if target.level != "fact"}.union(
        formula.outputs, *(refs(rule.head) for rule in contract.rules)
    )
    shared = {
        item.symbol_id
        for item in reviewed.declarations
        if item.role == "fact" and item.symbol_id not in nonfactual
    }
    logic = Logic(reviewed.model_dump(mode="json"), timeout_ms)
    return SameFactDiagnosis(semantics, tuple(sorted(shared)), _opposite_answers(logic, shared))


def _opposite_answers(logic: Logic, shared: set[str]) -> OppositeAnswers:
    renamed = tuple(
        (term, z3.FreshConst(term.sort()))
        for key, term in logic.symbols.items()
        if key not in shared
    )
    opposite = tuple(
        z3.substitute(term, *renamed) if renamed else term
        for term in (
            *logic.base,
            *(assertion for _, assertion in logic.rules),
            logic.observed,
            z3.Not(logic.query),
        )
    )
    status = logic.check(logic.observed, logic.query, *opposite)["status"]
    if status == "sat":
        return "possible"
    return "impossible" if status == "unsat" else "unknown"


def _condition_findings(logic: Logic, condition: z3.BoolRef) -> tuple[str, str]:
    return (
        _saved_finding(logic, logic.query, condition),
        _saved_finding(logic, logic.query, z3.Not(condition)),
    )


def _saved_input_conditions(
    logic: Logic, inputs: set[str]
) -> tuple[tuple[SavedInputCondition, ...], tuple[str, ...]]:
    conditions = []
    inconclusive = []
    for name in sorted(inputs):
        if logic.sorts[name] != "Bool":
            continue
        if_true, if_false = _condition_findings(logic, logic.symbols[name])
        outcomes = {if_true, if_false}
        if "UNKNOWN" in outcomes:
            inconclusive.append(name)
        elif len(outcomes) == 2 and "INCONSISTENT" not in outcomes:
            conditions.append(SavedInputCondition(name, if_true, if_false))
    return tuple(conditions), tuple(inconclusive)


def _saved_rule_conditions(
    logic: Logic, rules: Sequence[FormulaRule], inputs: set[str]
) -> tuple[tuple[ConditionalFinding, ...], tuple[str, ...]]:
    conditions = []
    inconclusive = []
    checked: dict[Expr, tuple[str, str]] = {}
    for rule in rules:
        antecedent = rule.assertion.antecedent
        if rule.assertion.op != "implies" or antecedent is None:
            continue
        symbols = refs(antecedent)
        if len(symbols) < 2 or not symbols <= inputs:
            continue
        if antecedent not in checked:
            checked[antecedent] = _condition_findings(
                logic, logic.term(antecedent.model_dump(mode="json"))
            )
        if_true, if_false = checked[antecedent]
        outcomes = {if_true, if_false}
        if "UNKNOWN" in outcomes:
            inconclusive.append(rule.rule_id)
        elif len(outcomes) == 2 and "INCONSISTENT" not in outcomes:
            conditions.append(ConditionalFinding(rule.rule_id, antecedent, if_true, if_false))
    return tuple(conditions), tuple(inconclusive)


def _input_definitions(
    rules: Sequence[FormulaRule], derived: set[str], inputs: set[str]
) -> dict[str, GuardDefinition]:
    definitions = {}
    for rule in rules:
        assertion = rule.assertion
        if assertion.op != "eq" or assertion.left is None or assertion.right is None:
            continue
        for reference, expression in (
            (assertion.left, assertion.right),
            (assertion.right, assertion.left),
        ):
            symbol = reference.symbol_id
            used_inputs = refs(expression)
            if symbol is not None and symbol in derived and used_inputs and used_inputs <= inputs:
                definitions.setdefault(symbol, GuardDefinition(symbol, rule.rule_id, expression))
    return definitions


def _saved_defined_rule_conditions(
    logic: Logic,
    rules: Sequence[FormulaRule],
    inputs: set[str],
    definitions: dict[str, GuardDefinition],
) -> tuple[tuple[DefinedGuardFinding, ...], tuple[str, ...]]:
    conditions = []
    inconclusive = []
    for rule in rules:
        antecedent = rule.assertion.antecedent
        if rule.assertion.op != "implies" or antecedent is None:
            continue
        symbols = refs(antecedent)
        derived = symbols - inputs
        if not derived or not derived <= definitions.keys():
            continue
        used = tuple(definitions[name] for name in sorted(derived))
        resolved_inputs = (symbols & inputs).union(*(refs(item.expression) for item in used))
        if len(resolved_inputs) < 2:
            continue
        guard = logic.term(antecedent.model_dump(mode="json"))
        expanded = z3.substitute(
            guard,
            *(
                (logic.symbols[item.symbol_id], logic.term(item.expression.model_dump(mode="json")))
                for item in used
            ),
        )
        equivalence = logic.check(z3.Xor(guard, expanded))["status"]
        if equivalence == "unknown":
            inconclusive.append(rule.rule_id)
            continue
        if equivalence != "unsat":
            raise ValueError(f"Guard definitions do not preserve saved rule {rule.rule_id}")
        if_true, if_false = _condition_findings(logic, expanded)
        outcomes = {if_true, if_false}
        if "UNKNOWN" in outcomes:
            inconclusive.append(rule.rule_id)
        elif len(outcomes) == 2 and "INCONSISTENT" not in outcomes:
            conditions.append(
                DefinedGuardFinding(
                    rule.rule_id,
                    antecedent,
                    if_true,
                    if_false,
                    used,
                    tuple(sorted(resolved_inputs)),
                )
            )
    return tuple(conditions), tuple(inconclusive)


def diagnose_saved_query(formula: FormulaReply, *, timeout_ms: int = 500) -> SavedQueryDiagnosis:
    """Locate open query dependencies within a submitted formula's own rules and premise."""
    if timeout_ms <= 0:
        raise ValueError("Solver timeout must be positive")
    query_refs = refs(formula.query)
    if not query_refs:
        raise ValueError("Saved query must reference a declared symbol")
    assertion_refs = refs(formula.premise).union(*(refs(rule.assertion) for rule in formula.rules))
    declared = {item.symbol_id for item in formula.declarations}
    outputs = set(formula.outputs) | {
        item.symbol_id for item in formula.declarations if item.role in {"decision", "derived"}
    }
    if missing := (query_refs | assertion_refs | outputs) - declared:
        raise ValueError(f"Saved formula uses undeclared symbols: {', '.join(sorted(missing))}")

    logic = Logic(formula.model_dump(mode="json"), timeout_ms)
    finding = _saved_finding(logic, logic.query)
    query_only = query_refs - assertion_refs
    disconnected = query_only == query_refs
    shared = declared - outputs
    shared_result: OppositeAnswers = "unknown" if finding == "UNKNOWN" else "not_open"
    query_result = shared_result
    other_outputs = {}
    inconclusive = []
    conditions, inconclusive_inputs = (), ()
    rule_conditions, inconclusive_rules = (), ()
    defined_conditions, inconclusive_definitions = (), ()
    if finding == "OPEN":
        shared_result = _opposite_answers(logic, shared)
        query_result = _opposite_answers(logic, declared - query_refs)
        program = logic.formula
        linked = local_slice(
            program
            | {"rules": [*program["rules"], {"rule_id": "", "assertion": program["premise"]}]}
        )["rules"]
        linked_ids = {rule["rule_id"] for rule in linked}
        linked_rules = [rule for rule in formula.rules if rule.rule_id in linked_ids]
        inputs = shared - query_refs
        related = set().union(*(node_refs(rule["assertion"]) for rule in linked))
        conditions, inconclusive_inputs = _saved_input_conditions(logic, inputs & related)
        rule_conditions, inconclusive_rules = _saved_rule_conditions(logic, linked_rules, inputs)
        derived = {
            item.symbol_id
            for item in formula.declarations
            if item.role == "derived" and item.sort == "Bool"
        } - query_refs
        definitions = _input_definitions(linked_rules, derived, inputs)
        defined_conditions, inconclusive_definitions = _saved_defined_rule_conditions(
            logic, linked_rules, inputs, definitions
        )
        if disconnected:
            for name in sorted(outputs - query_refs):
                if logic.sorts[name] != "Bool":
                    continue
                result = _saved_finding(logic, logic.symbols[name])
                if result in {"ENTAILED", "REFUTED"}:
                    other_outputs[name] = "yes" if result == "ENTAILED" else "no"
                elif result == "UNKNOWN":
                    inconclusive.append(name)

    return SavedQueryDiagnosis(
        finding=finding,
        query_only_symbols=tuple(sorted(query_only)),
        query_completely_disconnected=disconnected,
        shared_inputs=tuple(sorted(shared)),
        opposite_answers_with_shared_inputs=shared_result,
        opposite_answers_varying_query_symbols=query_result,
        other_decisive_outputs=other_outputs,
        inconclusive_output_symbols=tuple(inconclusive),
        input_conditions=conditions,
        inconclusive_input_symbols=inconclusive_inputs,
        rule_conditions=rule_conditions,
        inconclusive_rule_ids=inconclusive_rules,
        defined_rule_conditions=defined_conditions,
        inconclusive_defined_rule_ids=inconclusive_definitions,
    )


def _premise_conjuncts(expression: Expr) -> tuple[Expr, ...]:
    if expression.op != "and":
        return (expression,)
    return tuple(item for child in expression.args for item in _premise_conjuncts(child))


def _saved_proof_problem(formula: FormulaReply, timeout_ms: int) -> tuple[Logic, str]:
    if timeout_ms <= 0:
        raise ValueError("Solver timeout must be positive")
    if not refs(formula.query):
        raise ValueError("Saved query must reference a declared symbol")
    logic = Logic(formula.model_dump(mode="json"), timeout_ms)
    return logic, _saved_finding(logic, logic.query)


def diagnose_saved_proof(formula: FormulaReply, *, timeout_ms: int = 500) -> SavedProofDiagnosis:
    """Check which single removals make the opposite of a saved binary satisfiable."""
    logic, finding = _saved_proof_problem(formula, timeout_ms)
    if finding not in {"ENTAILED", "REFUTED"}:
        return SavedProofDiagnosis(finding, (), {})

    # Removing constraints preserves the satisfying branch of the original proof.
    opposite = z3.Not(logic.query) if finding == "ENTAILED" else logic.query
    conjuncts = _premise_conjuncts(formula.premise)
    observed = tuple(logic.term(expr.model_dump(mode="json")) for expr in conjuncts)
    premise_checks = tuple(
        PremiseRemovalCheck(
            expr,
            logic.check(opposite, *observed[:i], *observed[i + 1 :])["status"],
        )
        for i, expr in enumerate(conjuncts)
    )
    rule_checks = {
        rule_id: logic.check(
            logic.observed,
            opposite,
            *(assertion for other_id, assertion in logic.rules if other_id != rule_id),
            rules=False,
        )["status"]
        for rule_id, _ in logic.rules
    }
    return SavedProofDiagnosis(finding, premise_checks, rule_checks)


def minimize_saved_proof(formula: FormulaReply, *, timeout_ms: int = 500) -> SavedProofSupport:
    """Find one sufficient support by removing premise conjuncts and then rules."""
    logic, finding = _saved_proof_problem(formula, timeout_ms)
    if finding not in {"ENTAILED", "REFUTED"}:
        return SavedProofSupport(finding, (), (), {}, False)

    opposite = z3.Not(logic.query) if finding == "ENTAILED" else logic.query
    premises = tuple(
        logic.term(expr.model_dump(mode="json")) for expr in _premise_conjuncts(formula.premise)
    )
    assertions = premises + tuple(assertion for _, assertion in logic.rules)
    retained = dict(enumerate(assertions))
    unknown_removal = False
    for index in range(len(assertions)):
        remaining = (term for key, term in retained.items() if key != index)
        status = logic.check(opposite, *remaining, rules=False)["status"]
        if status == "unsat":
            del retained[index]
        elif status == "unknown":
            unknown_removal = True

    branches = {
        side: logic.check(query, *retained.values(), rules=False)["status"]
        for side, query in (("yes", logic.query), ("no", z3.Not(logic.query)))
    }
    retained_finding = _finding(branches)
    if retained_finding not in {finding, "UNKNOWN"}:
        raise ValueError("The retained assertions did not preserve the saved proof")
    return SavedProofSupport(
        finding=finding,
        premise_indices=tuple(index for index in retained if index < len(premises)),
        rule_ids=tuple(
            logic.rules[index - len(premises)][0] for index in retained if index >= len(premises)
        ),
        branch_statuses=branches,
        # A trial that was satisfiable stays satisfiable after later deletions.
        inclusion_minimal=retained_finding == finding and not unknown_removal,
    )
