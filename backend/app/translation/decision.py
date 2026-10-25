"""Question-first, source-grounded translation into the existing typed kernel.

This path deliberately does not use the legacy CAR output inventory as its
question vocabulary. Natural-language interpretation remains a model proposal;
exact citations and a solver proof do not certify that interpretation.
"""
from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dsl.ast import (
    BOOL,
    INT,
    REAL,
    Claim,
    Expr,
    ExprOp,
    PolicyModule,
    Rule,
    SourceRef,
    SymbolDecl,
)
from app.dsl.typecheck import validate_claim
from app.verifier.models import Finding
from app.verifier.verification import verify_claim


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Citation(Record):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)

    def check(self, text: str) -> None:
        if not 0 <= self.start < self.end <= len(text) or text[self.start:self.end] != self.quote:
            raise ValueError("citation does not match its bound input")


class DecisionSymbol(Record):
    symbol_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    kind: Literal["fact", "eligibility", "permission", "obligation"]
    description: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    object: str = Field(min_length=1)
    sort: Literal["Bool", "Int", "Real"] = "Bool"
    unit: str | None = None

    @model_validator(mode="after")
    def numeric_facts(self) -> DecisionSymbol:
        if self.sort != "Bool" and (self.kind != "fact" or not self.unit):
            raise ValueError("numeric symbols must be facts with an explicit unit")
        return self


class InputCitation(Citation):
    source: Literal["policy_text", "question", "scenario"]


class ReferenceBinding(Record):
    mention: Citation
    referent: str = Field(min_length=1)
    evidence: tuple[InputCitation, ...] = Field(min_length=1)


class DecisionIssue(Record):
    issue_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    owner: Literal["goal", "policy", "scenario"]
    kind: Literal["missing_fact", "unresolved_reference", "unsupported_semantics", "ambiguous_observation"]
    symbols: tuple[str, ...] = ()
    reason: str = Field(min_length=1)
    evidence: tuple[InputCitation, ...] = ()


class Goal(Record):
    symbols: tuple[DecisionSymbol, ...] = Field(min_length=1)
    query: Expr
    question_evidence: tuple[Citation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)
    bindings: tuple[ReferenceBinding, ...] = ()
    diagnostics: tuple[DecisionIssue, ...] = ()
    # Historical string issues remain blocking. New proposals use diagnostics.
    issues: tuple[str, ...] = ()


class SourceRule(Record):
    rule_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    relation: Literal["sufficient", "necessary", "equivalent"]
    condition: Expr
    head: Expr
    evidence: tuple[Citation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class SourceGap(Record):
    evidence: Citation
    reason: str = Field(min_length=1)
    affects_query: bool
    applies_when: Expr | None = None
    scope_evidence: tuple[Citation, ...] = ()


class Theory(Record):
    symbols: tuple[DecisionSymbol, ...] = ()
    rules: tuple[SourceRule, ...] = ()
    gaps: tuple[SourceGap, ...] = ()
    diagnostics: tuple[DecisionIssue, ...] = ()


class Observation(Record):
    assertion: Expr
    evidence: tuple[Citation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class Situation(Record):
    observations: tuple[Observation, ...] = ()
    issues: tuple[str, ...] = ()
    diagnostics: tuple[DecisionIssue, ...] = ()


class PublicInput(Record):
    policy_text: str = Field(min_length=1)
    question: str = Field(min_length=1)
    scenario: str


def fingerprint(value: object) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def refs(expr: Expr) -> set[str]:
    result = {expr.symbol_id} if expr.symbol_id else set()
    for child in (expr.arg, expr.left, expr.right, expr.antecedent, expr.consequent, *expr.args):
        if child is not None:
            result |= refs(child)
    return result


def conjunction(expressions: tuple[Expr, ...]) -> Expr:
    return Expr(op="and", args=expressions)


def _literal(expr: Expr) -> str:
    if expr.op == ExprOp.REF:
        return expr.symbol_id
    if expr.op == ExprOp.NOT and expr.arg.op == ExprOp.REF:
        return expr.arg.symbol_id
    raise ValueError("rule heads and scenario Boolean observations must be signed symbols")


def _units(expr: Expr, symbols: dict[str, DecisionSymbol]) -> str | None:
    """Reject mixed units and nonlinear arithmetic before kernel typechecking.

    A numeric literal in a comparison is in the adjacent symbol's stated unit.
    Multiplication is restricted to a literal scalar times one expression.
    """
    if expr.op == ExprOp.REF:
        if expr.symbol_id not in symbols:
            raise ValueError("undeclared symbol: " + expr.symbol_id)
        s = symbols[expr.symbol_id]
        return None if s.sort == "Bool" else s.unit
    if expr.op in (ExprOp.INT, ExprOp.REAL):
        return "scalar"
    if expr.op == ExprOp.BOOL:
        return None
    children = [c for c in (expr.arg, expr.left, expr.right, expr.antecedent,
                            expr.consequent, *expr.args) if c is not None]
    units = [_units(c, symbols) for c in children]
    if expr.op in (ExprOp.ADD, ExprOp.SUB, ExprOp.MUL):
        if None in units:
            raise ValueError("arithmetic requires numeric operands")
        dimensional = {u for u in units if u != "scalar"}
        if len(dimensional) > 1:
            raise ValueError("mixed numeric units")
        if expr.op == ExprOp.MUL and sum(c.op not in (ExprOp.INT, ExprOp.REAL)
                                         for c in children) > 1:
            raise ValueError("only literal scalar multiplication is supported")
        return next(iter(dimensional), "scalar")
    if expr.op in (ExprOp.EQ, ExprOp.NE, ExprOp.LT, ExprOp.LE, ExprOp.GT, ExprOp.GE):
        if len({u for u in units if u not in (None, "scalar")}) > 1:
            raise ValueError("mixed numeric units in comparison")
        return None
    if expr.op in (ExprOp.NOT, ExprOp.AND, ExprOp.OR, ExprOp.IMPLIES):
        return None
    raise ValueError("unsupported operation in source decision path: " + expr.op)


def validate_goal(public: PublicInput, goal: Goal) -> None:
    for citation in goal.question_evidence:
        citation.check(public.question)
    for binding in goal.bindings:
        binding.mention.check(public.question)
        if not any(c.source != "question" for c in binding.evidence):
            raise ValueError("a reference binding needs policy or scenario context")
        for c in binding.evidence:
            c.check(getattr(public, c.source))
    ids = [s.symbol_id for s in goal.symbols]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate goal symbol")
    if not refs(goal.query) or set(ids) != refs(goal.query):
        raise ValueError("goal must declare exactly the symbols in its nonconstant query")
    _units(goal.query, {s.symbol_id: s for s in goal.symbols})
    module = PolicyModule(module_id="goal", declarations=tuple(
        SymbolDecl(symbol_id=s.symbol_id, name=s.symbol_id, description=s.description,
                   sort={"Bool": BOOL, "Int": INT, "Real": REAL}[s.sort]) for s in goal.symbols
    ), rules=())
    validate_claim(module, Expr.boolean(True), goal.query)
    validate_issues(public, goal.diagnostics, "goal", {s.symbol_id: s for s in goal.symbols})


def validate_issues(public, issues, owner, symbols):
    ids = [issue.issue_id for issue in issues]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate issue id within a phase")
    for issue in issues:
        if issue.owner != owner:
            raise ValueError("issue belongs to a different phase owner")
        if not set(issue.symbols) <= symbols.keys():
            raise ValueError("issue references undeclared symbols")
        if issue.kind == "missing_fact":
            if not issue.symbols or any(symbols[s].kind != "fact" for s in issue.symbols):
                raise ValueError("missing_fact must name declared factual symbols")
        elif not issue.evidence:
            raise ValueError("semantic issues require bound source evidence")
        if issue.kind == "unresolved_reference" and owner != "goal":
            raise ValueError("unresolved references belong to the goal owner")
        if issue.kind == "ambiguous_observation" and owner != "scenario":
            raise ValueError("observation ambiguity belongs to the scenario owner")
        allowed_sources = ({"policy_text", "question", "scenario"} if owner == "goal" else
                           {"policy_text"} if owner == "policy" else {"scenario"})
        for c in issue.evidence:
            if c.source not in allowed_sources:
                raise ValueError("issue evidence crosses phase input boundaries")
            c.check(getattr(public, c.source))


def build_module(public: PublicInput, goal: Goal, theory: Theory) -> PolicyModule:
    validate_goal(public, goal)
    symbols = (*goal.symbols, *theory.symbols)
    by_id = {s.symbol_id: s for s in symbols}
    if len(by_id) != len(symbols):
        raise ValueError("theory cannot redeclare or change a goal symbol")
    ids = [r.rule_id for r in theory.rules]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate rule id")
    rules = []
    for r in theory.rules:
        _units(r.condition, by_id)
        _units(r.head, by_id)
        head_id = _literal(r.head)
        if head_id not in by_id or by_id[head_id].sort != "Bool":
            raise ValueError("rule head must reference a declared Boolean symbol")
        for citation in r.evidence:
            citation.check(public.policy_text)
        assertion = (Expr(op="implies", antecedent=r.condition, consequent=r.head)
                     if r.relation == "sufficient" else
                     Expr(op="implies", antecedent=r.head, consequent=r.condition)
                     if r.relation == "necessary" else
                     Expr(op="eq", left=r.condition, right=r.head))
        rules.append(Rule(rule_id=r.rule_id, name=r.interpretation, assertion=assertion,
                          provenance=tuple(SourceRef(span_id="policy", start=c.start, end=c.end)
                                           for c in r.evidence), source_quote=r.evidence[0].quote,
                          source_transform="source_decision_" + r.relation))
    for gap in theory.gaps:
        gap.evidence.check(public.policy_text)
        for c in gap.scope_evidence:
            c.check(public.policy_text)
        if gap.applies_when is not None:
            used = refs(gap.applies_when)
            if not used or not gap.scope_evidence or any(
                    s not in by_id or by_id[s].kind != "fact" for s in used):
                raise ValueError("gap scope needs factual symbols and cited source scope")
            _units(gap.applies_when, by_id)
    # Preserve typed kinds in build metadata and in the separately hashed
    # translation records; the kernel semantic hash covers logical formulas.
    # No implicit modal siblings or must=>may axiom is introduced here.
    module = PolicyModule(module_id="source-" + fingerprint({"goal": goal.model_dump(mode="json"),
                                                            "theory": theory.model_dump(mode="json")})[:20],
                          declarations=tuple(SymbolDecl(
                              symbol_id=s.symbol_id, name=s.symbol_id, description=s.description,
                              sort={"Bool": BOOL, "Int": INT, "Real": REAL}[s.sort]
                          ) for s in symbols), rules=tuple(rules),
                          build_metadata={"decision_symbols": json.dumps(
                              [s.model_dump(mode="json") for s in symbols], sort_keys=True)})
    validate_claim(module, Expr.boolean(True), goal.query)
    validate_issues(public, theory.diagnostics, "policy", by_id)
    for gap in theory.gaps:
        if gap.applies_when is not None:
            validate_claim(module, Expr.boolean(True), gap.applies_when)
    return module


def build_claim(public: PublicInput, goal: Goal, theory: Theory,
                situation: Situation, *, allow_numeric_bounds: bool = False) -> tuple[PolicyModule, Claim]:
    module = build_module(public, goal, theory)
    kinds = {s.symbol_id: s for s in (*goal.symbols, *theory.symbols)}
    validate_issues(public, situation.diagnostics, "scenario", kinds)
    for observation in situation.observations:
        _units(observation.assertion, kinds)
        for c in observation.evidence:
            c.check(public.scenario)
        expr = observation.assertion
        if expr.op == ExprOp.EQ or allow_numeric_bounds and expr.op in (
                ExprOp.LT, ExprOp.LE, ExprOp.GT, ExprOp.GE):
            if expr.left.op != ExprOp.REF or expr.right.op not in (ExprOp.INT, ExprOp.REAL):
                raise ValueError("numeric observation must bind one symbol to a number")
            sid = expr.left.symbol_id
        else:
            sid = _literal(expr)
        if sid not in kinds or kinds[sid].kind != "fact":
            raise ValueError("scenario may assert factual observations, not policy conclusions")
    claim = Claim(claim_id="source-decision", premise=conjunction(tuple(
        o.assertion for o in situation.observations)), conclusion=goal.query,
        source_text=public.question)
    validate_claim(module, claim.premise, claim.conclusion)
    return module, claim


def query_coverage(goal: Goal, theory: Theory) -> dict:
    used = set()
    for rule in theory.rules:
        used |= refs(rule.condition) | refs(rule.head)
    query = refs(goal.query)
    missing = query - used
    return {"query_symbols": sorted(query), "absent_from_policy_rules": sorted(missing),
            "unconnected_nonfactual_symbols": sorted(s.symbol_id for s in goal.symbols
                                                     if s.kind != "fact" and s.symbol_id in missing),
            "entire_nonfactual_query_unconnected": bool(missing) and missing == query and
            all(s.kind != "fact" for s in goal.symbols)}


def decide(public: PublicInput, goal: Goal, theory: Theory, situation: Situation,
           *, timeout_ms: int = 2_000, allow_numeric_bounds: bool = False) -> dict:
    module, claim = build_claim(public, goal, theory, situation,
                                allow_numeric_bounds=allow_numeric_bounds)
    result = verify_claim(module, claim, timeout_ms=timeout_ms)
    blockers = [*goal.issues, *situation.issues]
    dispositions = []
    for issue in (*goal.diagnostics, *theory.diagnostics, *situation.diagnostics):
        blocking = issue.kind != "missing_fact"
        dispositions.append({"issue_id": issue.issue_id, "owner": issue.owner,
                             "kind": issue.kind, "symbols": list(issue.symbols),
                             "blocking": blocking,
                             "disposition": "unresolved_semantics" if blocking else "fact_left_to_logic",
                             "reason": issue.reason})
        if blocking:
            blockers.append(issue.reason)
    gap_dispositions = []
    # An unsupported clause cannot exclude itself through policy rules. Prove
    # its stated factual scope false using scenario observations alone.
    scope_module = module.model_copy(update={"rules": ()})
    for index, gap in enumerate(theory.gaps):
        blocking = gap.affects_query
        scope_result = None
        if blocking and gap.applies_when is not None:
            scope_result = verify_claim(scope_module, Claim(
                claim_id="scope-" + str(index), premise=claim.premise,
                conclusion=Expr(op="not", arg=gap.applies_when),
                source_text=gap.evidence.quote), timeout_ms=timeout_ms)
            if scope_result.finding == Finding.VALID:
                blocking = False
        gap_dispositions.append({"index": index, "blocking": blocking,
                                 "disposition": "outside_observed_source_scope" if
                                 gap.affects_query and not blocking else
                                 "legacy_unrelated_annotation" if not gap.affects_query else "unresolved_source_gap",
                                 "reason": gap.reason,
                                 "scope_verification": scope_result.model_dump(mode="json") if scope_result else None})
        if blocking:
            blockers.append(gap.reason)
    answer = ("yes" if result.finding == Finding.VALID else
              "no" if result.finding == Finding.INVALID else "abstain")
    if blockers:
        answer = "abstain"
    used_rules = set(result.evidence.sufficient_rule_ids)
    return {"answer": answer, "decision_text": goal.interpretation, "blockers": blockers,
            "issue_dispositions": dispositions, "gap_dispositions": gap_dispositions,
            "query_coverage": query_coverage(goal, theory),
            "proof_source": [{"rule_id": r.rule_id, "relation": r.relation,
                              "interpretation": r.interpretation,
                              "evidence": [c.model_dump() for c in r.evidence]}
                             for r in theory.rules if r.rule_id in used_rules],
            "observations": [o.model_dump(mode="json") for o in situation.observations],
            "verification": result.model_dump(mode="json"),
            "input_sha256": fingerprint(public), "goal_sha256": fingerprint(goal),
            "theory_sha256": fingerprint(theory), "situation_sha256": fingerprint(situation),
            "module": module.model_dump(mode="json"), "claim": claim.model_dump(mode="json")}
