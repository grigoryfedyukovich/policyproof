"""Independent theories, substitute mappings, and provenance checks for M2."""

import pytest
from app.dsl.ast import Expr
from app.translation.decision import Citation, Observation, PublicInput
from app.translation.formula_models import FormulaSymbol
from app.translation.route_models import Guard

from bench.formula_semantics import QuestionExpectation, RuleExpectation, SemanticContract
from bench.question_binding_study import _vocabularies
from bench.question_bindings import (
    Bound,
    SavedTarget,
    SourceReading,
    SourceReview,
    SymbolBinding,
    Unbound,
    bind_saved_target,
    reviewed_program,
    span,
)

PUBLIC = PublicInput(
    policy_text="Active members may file, except suspended members.",
    scenario="The applicant is active.",
    question="May the applicant file?",
)


def _citation(source, quote):
    return Citation(**span(PUBLIC, source, quote).model_dump(exclude={"source"}))


def _reading():
    return SourceReading(
        reading_id="filing",
        literal_yes="The applicant may file.",
        symbol_evidence={
            "active": (span(PUBLIC, "policy_text", "Active members"),),
            "suspended": (span(PUBLIC, "policy_text", "except suspended members"),),
            "may_file": (span(PUBLIC, "question", PUBLIC.question),),
            "will_be_paid": (span(PUBLIC, "question", PUBLIC.question),),
        },
        contract=SemanticContract(
            symbols=(
                FormulaSymbol(symbol_id="active", description="The applicant is active."),
                FormulaSymbol(symbol_id="suspended", description="The applicant is suspended."),
                FormulaSymbol(symbol_id="may_file", description="May file.", role="decision"),
                FormulaSymbol(
                    symbol_id="will_be_paid", description="Will be paid.", role="decision"
                ),
            ),
            question=QuestionExpectation(
                symbol_id="may_file",
                actor="applicant",
                action="file",
                object="submission",
                level="permission",
                polarity="positive",
                evidence=(_citation("question", PUBLIC.question),),
            ),
            rules=(
                RuleExpectation(
                    rule_id="member_permission",
                    relation="sufficient",
                    condition=Expr.ref("active"),
                    head=Expr.ref("may_file"),
                    evidence=(_citation("policy_text", PUBLIC.policy_text),),
                    interpretation="An applicable permission when active.",
                    exceptions=(
                        Guard(
                            condition_id="suspended",
                            assertion=Expr.ref("suspended"),
                            evidence=(_citation("policy_text", "except suspended members"),),
                            interpretation="The grant is inapplicable when suspended.",
                        ),
                    ),
                ),
            ),
            observations=(
                Observation(
                    assertion=Expr.ref("active"),
                    interpretation="Activity is stated.",
                    evidence=(_citation("scenario", PUBLIC.scenario),),
                ),
            ),
        ),
    )


def _saved():
    return SavedTarget(
        query=Expr(op="not", arg=Expr.ref("submitted")),
        symbols=(FormulaSymbol(symbol_id="submitted", description="The filing is allowed."),),
    )


def _bind(symbol):
    return Bound(
        status="bound",
        bindings=(
            SymbolBinding(
                saved_symbol="submitted",
                source_expression=Expr.ref(symbol),
                evidence=(span(PUBLIC, "question", PUBLIC.question),),
                explanation="Compare the archived symbol against the reviewed meaning.",
            ),
        ),
    )


def test_compiles_reviewed_rules_without_importing_any_saved_rule():
    reading = _reading()
    program = reviewed_program(PUBLIC, reading)
    assert program.premise == Expr(op="and", args=(Expr.ref("active"),))
    assert program.query == Expr.ref("may_file")
    (rule,) = program.rules
    assert rule.evidence[0].quote == PUBLIC.policy_text
    assert rule.assertion.antecedent == Expr(
        op="and", args=(Expr(op="not", arg=Expr.ref("suspended")),)
    )
    assert rule.assertion.consequent.antecedent == Expr.ref("active")
    assert rule.assertion.consequent.consequent == Expr.ref("may_file")
    row = _vocabularies(SourceReview(readings=(reading,)))[0].model_dump()
    assert set(row) == {"reading_id", "symbols", "symbol_evidence"}


def test_saved_rewrite_preserves_negative_polarity_and_leaves_theory_unchanged():
    reading = _reading()
    before = reviewed_program(PUBLIC, reading)
    result = bind_saved_target(PUBLIC, reading, _saved(), _bind("may_file"))
    assert result == Expr(op="not", arg=Expr.ref("may_file"))
    assert reviewed_program(PUBLIC, reading) == before


def test_unbound_decision_and_explicit_missing_correspondence():
    reading = _reading()
    result = bind_saved_target(PUBLIC, reading, _saved(), _bind("will_be_paid"))
    assert isinstance(result, Unbound)
    assert "will_be_paid" in result.reason
    reason = Unbound(status="unbound", reason="No same-scope permission atom is available.")
    assert bind_saved_target(PUBLIC, reading, _saved(), reason) == reason


def test_rejects_undeclared_substitutions_and_changed_spans():
    reading = _reading()
    with pytest.raises(ValueError, match="reviewed symbols"):
        bind_saved_target(PUBLIC, reading, _saved(), _bind("invented_target"))
    with pytest.raises(ValueError, match="citation"):
        reviewed_program(PUBLIC.model_copy(update={"scenario": "No facts."}), reading)


def test_required_rule_is_never_treated_as_an_unguarded_definition():
    reading = _reading()
    bad_contract = reading.contract.model_copy(
        update={"query_definition_rule_ids": ("member_permission",)}
    )
    with pytest.raises(ValueError, match="unguarded equivalences"):
        reviewed_program(PUBLIC, reading.model_copy(update={"contract": bad_contract}))
