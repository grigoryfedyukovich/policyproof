"""Unsafe source fragments must not become direct structured-case releases."""

import pytest
from app.dsl.ast import Expr
from app.translation import source_case_proof as cases
from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v34 as authoring
from test_source_frontend_acquisition import acquisition_fixture
from test_source_frontend_scoped import review_for
from test_source_frontend_scoped_v34 import authoring_dict


def fragment_context(shape):
    _, source, inventory, _, _ = acquisition_fixture()
    raw = inventory.model_dump(mode="json")
    available = next(r for r in raw["requirements"] if r["requirement_id"] == "availability")
    if shape == "criterion_eq":
        assertion = Expr(op="eq", left=Expr.ref("available"), right=Expr.boolean(True))
    elif shape == "criterion_implies":
        assertion = Expr(
            op="implies", antecedent=Expr.boolean(True), consequent=Expr.ref("available")
        )
    else:
        assertion = Expr(
            op="implies", antecedent=Expr.ref("ticket_issued"), consequent=Expr.ref("available")
        )
    available.update(
        assertion=assertion.model_dump(mode="json"), predicate_ids=sorted(native.v2.refs(assertion))
    )
    if shape == "action_constraint":
        raw["predicates"].append(
            dict(
                predicate_id="desk_open",
                symbol_id="desk_open",
                sort="Bool",
                role="fact",
                semantic_kind="observation",
                value_domain="boolean",
                description="Whether the onsite request desk is open.",
                source_quote_ids=["policy"],
            )
        )
        assertion = Expr(
            op="implies", antecedent=Expr.ref("request_onsite"), consequent=Expr.ref("desk_open")
        )
        raw["requirements"].append(
            dict(
                requirement_id="desk_constraint",
                kind="constraint",
                scope=dict(program_id="offer", stage="acquisition"),
                assertion=assertion.model_dump(mode="json"),
                predicate_ids=sorted(native.v2.refs(assertion)),
                source_quote_ids=["policy"],
                interpretation="Onsite requests are possible only when the desk is open; this condition must be inside the complete plan before projection.",
            )
        )
    inventory = native.Inventory.model_validate(raw)
    request = authoring.make_authoring_request(source)
    raw_author = native.canonical_bytes(authoring_dict(inventory))
    freeze = authoring.materialize_authoring_reply(source, request, raw_author)
    review_request = authoring.make_review_request(
        source, freeze, authoring_request=request, raw_response=raw_author
    )
    review = review_for(source, inventory, review_request)
    return cases.ReviewedSourceContext(
        source, request, raw_author, freeze, review_request, native.canonical_bytes(review)
    )


@pytest.mark.parametrize("shape", ["criterion_eq", "criterion_implies", "action_constraint"])
def test_unsupported_criteria_and_unprojected_action_constraints_block_direct_proofs(shape):
    context = fragment_context(shape)
    envelope = cases.make_reviewed_envelope(context)
    facts = dict(active=True, guests=1)
    if shape == "action_constraint":
        facts.update(available=True, desk_open=False)
    with pytest.raises(native.Error, match="case_fragment"):
        cases.prove_reviewed_case(context, envelope, facts)


@pytest.mark.parametrize("available,expected", [(True, "yes"), (False, "no"), (None, "unknown")])
def test_complete_ordinary_source_plan_proves_cases_without_corrections(available, expected):
    context = fragment_context("complete")
    envelope = cases.make_reviewed_envelope(context)
    facts = dict(active=True, guests=1)
    if available is not None:
        facts["available"] = available
    proof = cases.prove_reviewed_case(context, envelope, facts)
    assert proof["mathematical_answer"] == expected
    assert proof["source_hypothesis_qualified"]
    assert proof["unresolved_gap_ids"] == []
    cases.verify_reviewed_case(context, envelope, proof)
