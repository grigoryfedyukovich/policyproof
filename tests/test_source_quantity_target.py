"""Quantity choices change target meaning before source authoring, not afterward."""

from __future__ import annotations

from dataclasses import replace

import pytest
from app.dsl.ast import Expr, ExprOp
from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_necessity as primitive
from app.translation import source_quantity_target as quantity
from test_source_primitive_necessity import make_source, response_body


def context_for(source):
    request = primitive.make_authoring_request(source)
    response = response_body(
        source,
        request,
        measurement_id="requested_minutes",
        role="other_integer",
        unit="minutes",
        minimum=0,
        maximum=None,
        operator="ge",
        bound=30,
    )
    raw = native.canonical_bytes(response)
    return primitive.Context(
        source, request, raw, primitive.materialize_authoring_reply(source, request, raw)
    )


def make_pair():
    base = make_source(
        "A room slot is reserved for at least 30 and at most 120 minutes.",
        question="Can I obtain a room booking for my requested duration?",
    )
    exact, exact_binding = quantity.make_quantity_source(
        base,
        relationship="exact_request",
        quantity_description="requested duration of the room booking",
        unit="minutes",
    )
    coverage, coverage_binding = quantity.make_quantity_source(
        base,
        relationship="minimum_coverage",
        quantity_description="requested duration of the room booking",
        unit="minutes",
    )
    return base, exact, exact_binding, coverage, coverage_binding


def test_quantity_choices_bind_distinct_targets_before_authoring_without_source_changes():
    base, exact, eb, coverage, cb = make_pair()
    assert base.policy_text == exact.policy_text == coverage.policy_text
    assert base.citation_catalog == exact.citation_catalog == coverage.citation_catalog
    assert len({s.request_sha256 for s in (base, exact, coverage)}) == 3
    assert len({s.target.target_sha256 for s in (base, exact, coverage)}) == 3
    assert eb.binding_sha256 != cb.binding_sha256
    assert "must equal the requested amount exactly" in exact.target.output_description
    assert "equality is not required" in coverage.target.output_description
    assert primitive.make_authoring_request(exact).target == exact.target
    quantity.verify_binding(context_for(exact), eb)
    quantity.verify_binding(context_for(coverage), cb)


def test_quantity_choice_cannot_be_retrofitted_to_an_original_frozen_author_response():
    base, exact, eb, coverage, cb = make_pair()
    original = context_for(base)
    with pytest.raises(native.Error, match="quantity_target_binding"):
        quantity.verify_binding(original, eb)
    with pytest.raises(native.Error, match="quantity_target_binding"):
        quantity.verify_binding(original, cb)
    with pytest.raises(native.Error):
        primitive.verify_materialization(replace(original, source=exact))
    with pytest.raises(native.Error):
        primitive.verify_materialization(replace(context_for(exact), source=coverage))


def test_exact_binding_cannot_be_used_as_a_coverage_binding():
    _, exact, eb, coverage, cb = make_pair()
    with pytest.raises(native.Error, match="quantity_target_binding"):
        quantity.verify_binding(context_for(exact), cb)
    with pytest.raises(native.Error, match="quantity_target_binding"):
        quantity.verify_binding(context_for(coverage), eb)


@pytest.mark.parametrize("field", ["relationship", "unit", "contract", "source_request_sha256"])
def test_rehashed_quantity_binding_edits_cannot_replay(field):
    _, exact, binding, _, _ = make_pair()
    body = binding.model_dump(mode="json")
    body[field] = {
        "relationship": "minimum_coverage",
        "unit": "hours",
        "contract": "assume the requested amount is permitted",
        "source_request_sha256": "0" * 64,
    }[field]
    body["binding_sha256"] = native.digest({k: v for k, v in body.items() if k != "binding_sha256"})
    with pytest.raises((ValueError, native.Error)):
        altered = quantity.QuantityTarget.model_validate(body)
        quantity.verify_binding(context_for(exact), altered)


def test_policy_condition_target_is_not_recast_as_acquisition():
    base, *_ = make_pair()
    target = base.target.model_copy(update={"question_kind": "policy_condition"})
    source = native.make_source_request(
        target,
        policy_text=base.policy_text,
        citation_catalog=[q.model_dump(mode="json") for q in base.citation_catalog],
    )
    with pytest.raises(native.Error, match="quantity_target"):
        quantity.make_quantity_source(
            source,
            relationship="exact_request",
            quantity_description="requested duration",
            unit="minutes",
        )


@pytest.mark.parametrize("description,unit", [(" ", "minutes"), ("slot duration", " ")])
def test_blank_quantity_meaning_cannot_be_frozen(description, unit):
    base, *_ = make_pair()
    with pytest.raises(ValueError, match="cannot be blank"):
        quantity.make_quantity_source(
            base, relationship="exact_request", quantity_description=description, unit=unit
        )


@pytest.mark.parametrize(
    ("relationship", "value", "answer"),
    [
        ("exact_request", 29, "no"),
        ("minimum_coverage", 29, "unknown"),
        ("exact_request", 30, "unknown"),
        ("minimum_coverage", 30, "unknown"),
        ("exact_request", 121, "no"),
        ("minimum_coverage", 121, "no"),
    ],
)
def test_native_solver_distinguishes_exact_slot_from_demand_covered_by_a_choice(
    relationship, value, answer
):
    # Independent synthetic slot theory: a choice of duration may satisfy a
    # demand without being equal to it. No source review or live policy score.
    from app.translation.formula_models import FormulaReply

    slot, demand, feasible, output = map(Expr.ref, ("slot", "demand", "feasible", "answer"))
    constraints = Expr(
        op=ExprOp.AND,
        args=(
            Expr(op=ExprOp.GE, left=slot, right=Expr.integer(30)),
            Expr(op=ExprOp.LE, left=slot, right=Expr.integer(120)),
            Expr(
                op=ExprOp.EQ if relationship == "exact_request" else ExprOp.GE,
                left=slot,
                right=demand,
            ),
        ),
    )
    formula = FormulaReply.model_validate(
        dict(
            declarations=[
                dict(symbol_id="slot", sort="Int", role="derived", description="Chosen slot"),
                dict(symbol_id="demand", sort="Int", role="fact", description="Requested amount"),
                dict(
                    symbol_id="feasible", sort="Bool", role="derived", description="Feasible target"
                ),
                dict(symbol_id="answer", sort="Bool", role="decision", description="Answer"),
            ],
            rules=[
                dict(
                    rule_id="source_slot_limits_and_target_relationship",
                    assertion=Expr(op=ExprOp.IMPLIES, antecedent=feasible, consequent=constraints),
                ),
                dict(rule_id="target", assertion=Expr(op=ExprOp.EQ, left=output, right=feasible)),
            ],
            premise=Expr(op=ExprOp.EQ, left=demand, right=Expr.integer(value)),
            query=output,
            outputs=["answer"],
            interpretation="Synthetic quantity-choice control only",
        )
    )
    observed, checks = primitive._solve_formula(formula, 2000)
    assert observed == answer
    primitive._verify_witnesses({"solver_checks": checks}, formula)
