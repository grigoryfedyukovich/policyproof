"""Independent source readings and traceable substitution of saved question symbols."""

from __future__ import annotations

from typing import Annotated, Literal

from app.dsl.ast import Expr, Sort, SymbolDecl
from app.dsl.typecheck import TypeEnvironment, infer_sort
from app.translation.decision import InputCitation, PublicInput, refs
from app.translation.formula_models import Citation as FormulaCitation
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol, Record
from app.translation.route_compiler import all_of
from pydantic import Field

from bench.formula_semantics import SemanticContract, _assertion, _query, _validate_evidence
from bench.formula_submission import check_formula

SourceField = Literal["policy_text", "question", "scenario"]
Evidence = Annotated[tuple[InputCitation, ...], Field(min_length=1)]


class SourceReading(Record):
    reading_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    literal_yes: str = Field(min_length=1)
    symbol_evidence: dict[str, Evidence]
    contract: SemanticContract


class SourceReview(Record):
    readings: tuple[SourceReading, ...] = Field(min_length=1)
    unresolved: str = ""


class SavedTarget(Record):
    query: Expr
    symbols: tuple[FormulaSymbol, ...] = Field(min_length=1)


class SymbolBinding(Record):
    saved_symbol: str
    source_expression: Expr
    evidence: Evidence
    explanation: str = Field(min_length=1)


class Bound(Record):
    status: Literal["bound"]
    bindings: tuple[SymbolBinding, ...] = Field(min_length=1)


class Unbound(Record):
    status: Literal["unbound"]
    reason: str = Field(min_length=1)


Mapping = Annotated[Bound | Unbound, Field(discriminator="status")]


def _check_spans(public: PublicInput, evidence: Evidence) -> None:
    for citation in evidence:
        citation.check(getattr(public, citation.source))


def span(public: PublicInput, source: SourceField, quote: str) -> InputCitation:
    """Locate a unique exact quotation in the frozen text."""
    text = getattr(public, source)
    start = text.find(quote)
    if not quote or start < 0 or text.find(quote, start + 1) >= 0:
        raise ValueError("Citation requires an exact unique quotation or explicit offsets")
    return InputCitation(source=source, start=start, end=start + len(quote), quote=quote)


def reviewed_program(public: PublicInput, reading: SourceReading) -> FormulaReply:
    contract = reading.contract
    _validate_evidence(public, contract)
    if set(reading.symbol_evidence) != {symbol.symbol_id for symbol in contract.symbols}:
        raise ValueError("Every reviewed symbol requires exact source evidence")
    for citations in reading.symbol_evidence.values():
        _check_spans(public, citations)
    definitions = set(contract.query_definition_rule_ids)
    permitted_definitions = {
        rule.rule_id
        for rule in contract.rules
        if rule.relation == "equivalent" and not rule.scope and not rule.exceptions
    }
    if not definitions <= permitted_definitions:
        raise ValueError("Query definitions must be grounded, unguarded equivalences")

    program = FormulaReply(
        declarations=contract.symbols,
        rules=tuple(
            FormulaRule(
                rule_id=rule.rule_id,
                assertion=_assertion(rule),
                evidence=tuple(
                    FormulaCitation(**citation.model_dump()) for citation in rule.evidence
                ),
            )
            for rule in contract.rules
        ),
        premise=all_of(fact.assertion for fact in contract.observations),
        query=_query(contract.question),
        outputs=tuple(symbol.symbol_id for symbol in contract.symbols if symbol.role != "fact"),
        interpretation=reading.literal_yes,
    )
    preflight = check_formula(program.model_dump(mode="json"), public.model_dump())
    if preflight.issues:
        raise ValueError("Invalid reviewed source program: " + "; ".join(preflight.issues))
    return program


def _replace(expression: Expr, bindings: dict[str, Expr]) -> Expr:
    if expression.op == "ref":
        return bindings[expression.symbol_id]
    updates = {
        key: _replace(child, bindings)
        for key in ("arg", "left", "right", "antecedent", "consequent")
        if (child := getattr(expression, key)) is not None
    }
    if expression.args:
        updates["args"] = tuple(_replace(child, bindings) for child in expression.args)
    return expression.model_copy(update=updates)


def bind_saved_target(
    public: PublicInput,
    reading: SourceReading,
    saved: SavedTarget,
    proposal: Mapping,
) -> Expr | Unbound:
    """Translate the saved AST into the frozen vocabulary, without modifying theory."""
    program = reviewed_program(public, reading)
    if isinstance(proposal, Unbound):
        return proposal
    saved_sorts = {symbol.symbol_id: symbol.sort for symbol in saved.symbols}
    replacements = {
        binding.saved_symbol: binding.source_expression for binding in proposal.bindings
    }
    if (
        set(replacements) != refs(saved.query)
        or set(replacements) != saved_sorts.keys()
        or len(replacements) != len(proposal.bindings)
    ):
        raise ValueError("Each referenced saved symbol must be bound exactly once")
    environment = TypeEnvironment(
        symbols={
            symbol.symbol_id: SymbolDecl(
                symbol_id=symbol.symbol_id,
                name=symbol.symbol_id,
                description=symbol.description,
                sort=Sort.model_validate({"kind": symbol.sort}),
            )
            for symbol in program.declarations
        },
        enums={},
        aliases={},
        groups={},
    )
    for binding in proposal.bindings:
        _check_spans(public, binding.evidence)
        variables = refs(binding.source_expression)
        if (
            not variables
            or not variables <= environment.symbols.keys()
            or infer_sort(binding.source_expression, environment).kind
            != saved_sorts[binding.saved_symbol]
        ):
            raise ValueError("Binding must use reviewed symbols and preserve the saved symbol sort")
    translated = _replace(saved.query, replacements)
    preflight = check_formula(
        program.model_copy(update={"query": translated}).model_dump(mode="json"),
        public.model_dump(),
    )
    if preflight.issues:
        raise ValueError("Invalid translated target: " + "; ".join(preflight.issues))
    grounded_heads: set[str] = set()
    for rule in reading.contract.rules:
        grounded_heads.update(refs(rule.head))
    for observation in reading.contract.observations:
        grounded_heads.update(refs(observation.assertion))
    ungoverned = (refs(program.query) | refs(translated)) & (set(program.outputs) - grounded_heads)
    if ungoverned:
        return Unbound(
            status="unbound",
            reason="No independently grounded rule or fact for " + ", ".join(sorted(ungoverned)),
        )
    return translated
