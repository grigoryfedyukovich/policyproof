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
    BOOL, INT, REAL, Claim, Expr, ExprOp, PolicyModule, Rule, SourceRef, SymbolDecl,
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


class Goal(Record):
    symbols: tuple[DecisionSymbol, ...] = Field(min_length=1)
    query: Expr
    question_evidence: tuple[Citation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)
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


class Theory(Record):
    symbols: tuple[DecisionSymbol, ...] = ()
    rules: tuple[SourceRule, ...] = ()
    gaps: tuple[SourceGap, ...] = ()


class Observation(Record):
    assertion: Expr
    evidence: tuple[Citation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class Situation(Record):
    observations: tuple[Observation, ...] = ()
    issues: tuple[str, ...] = ()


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
    return module


def build_claim(public: PublicInput, goal: Goal, theory: Theory,
                situation: Situation) -> tuple[PolicyModule, Claim]:
    module = build_module(public, goal, theory)
    kinds = {s.symbol_id: s for s in (*goal.symbols, *theory.symbols)}
    for observation in situation.observations:
        _units(observation.assertion, kinds)
        for c in observation.evidence:
            c.check(public.scenario)
        expr = observation.assertion
        if expr.op == ExprOp.EQ:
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


def decide(public: PublicInput, goal: Goal, theory: Theory, situation: Situation,
           *, timeout_ms: int = 2_000) -> dict:
    module, claim = build_claim(public, goal, theory, situation)
    result = verify_claim(module, claim, timeout_ms=timeout_ms)
    blockers = [*goal.issues, *situation.issues,
                *(g.reason for g in theory.gaps if g.affects_query)]
    answer = ("yes" if result.finding == Finding.VALID else
              "no" if result.finding == Finding.INVALID else "abstain")
    if blockers:
        answer = "abstain"
    used_rules = set(result.evidence.sufficient_rule_ids)
    return {"answer": answer, "decision_text": goal.interpretation, "blockers": blockers,
            "proof_source": [{"rule_id": r.rule_id, "relation": r.relation,
                              "interpretation": r.interpretation,
                              "evidence": [c.model_dump() for c in r.evidence]}
                             for r in theory.rules if r.rule_id in used_rules],
            "observations": [o.model_dump(mode="json") for o in situation.observations],
            "verification": result.model_dump(mode="json"),
            "input_sha256": fingerprint(public), "goal_sha256": fingerprint(goal),
            "theory_sha256": fingerprint(theory), "situation_sha256": fingerprint(situation),
            "module": module.model_dump(mode="json"), "claim": claim.model_dump(mode="json")}
