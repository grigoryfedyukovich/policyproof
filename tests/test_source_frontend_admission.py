import pytest

from app.dsl.ast import Expr, ExprOp
from app.translation.source_frontend import (
    ConditionalFactualGuard,
    FrontendPreflightError,
    SourceInventoryDraft,
    SourceInventoryReview,
    TargetOutputBinding,
    admit_source,
    canonical_bytes,
    compile_guard,
    digest,
    make_initial_request,
    make_source_request,
    make_source_review_request,
)


def span(text, quote, citation_id):
    start = text.index(quote)
    return {
        "citation_id": citation_id,
        "start": start,
        "end": start + len(quote),
        "quote": quote,
    }


def denver_target():
    return TargetOutputBinding(
        target_sha256="d" * 64,
        output_symbol_id="answer",
        output_description="Whether the frozen account question has an affirmative answer.",
        query=Expr.ref("answer"),
    )


def denver_source():
    policy = (
        "Only one primary account may be held. "
        "Educators may open an additional educator account."
    )
    return make_source_request(
        denver_target(),
        policy_text=policy,
        citation_catalog=[
            span(policy, "Only one primary account may be held.", "primary_rule"),
            span(
                policy,
                "Educators may open an additional educator account.",
                "educator_exception",
            ),
        ],
    )


def denver_inventory(source):
    return SourceInventoryDraft(
        source_request_sha256=source.request_sha256,
        target_sha256=source.target_sha256,
        citation_catalog_sha256=source.citation_catalog_sha256,
        predicates=[
            {
                "predicate_id": "has_primary_account",
                "symbol_id": "has_primary_account",
                "sort": "Bool",
                "role": "fact",
                "description": "Whether the applicant already holds a primary account.",
                "source_quote_ids": ["primary_rule"],
            },
            {
                "predicate_id": "is_educator",
                "symbol_id": "is_educator",
                "sort": "Bool",
                "role": "fact",
                "description": "Whether the applicant is an educator for the stated exception.",
                "source_quote_ids": ["educator_exception"],
            },
        ],
        requirements=[
            {
                "requirement_id": "primary_account_limit",
                "kind": "prerequisite",
                "assertion": {
                    "op": "not",
                    "arg": {"op": "ref", "symbol_id": "has_primary_account"},
                },
                "predicate_ids": ["has_primary_account"],
                "applies_when": {"kind": "unconditional"},
                "source_quote_ids": ["primary_rule"],
                "interpretation": "An existing primary account triggers the ordinary account limit.",
            },
            {
                "requirement_id": "educator_account_exception",
                "kind": "exception",
                "assertion": {"op": "ref", "symbol_id": "is_educator"},
                "predicate_ids": ["is_educator"],
                "applies_when": {"kind": "unconditional"},
                "source_quote_ids": ["educator_exception"],
                "interpretation": "Educator status is the cited exception to the ordinary limit.",
            },
        ],
        source_interpretation="The target is governed by both the ordinary account limit and the educator exception.",
    )


def denver_review(source, inventory, review_request, *, complete=True, findings=()):
    return SourceInventoryReview(
        source_request_sha256=source.request_sha256,
        review_request_sha256=review_request.request_sha256,
        target_sha256=source.target_sha256,
        inventory_sha256=digest(inventory),
        reviewed_predicate_ids=[p.predicate_id for p in inventory.predicates],
        reviewed_requirement_ids=[r.requirement_id for r in inventory.requirements],
        complete=complete,
        findings=findings,
        interpretation="Independent source review checks every declared predicate and requirement.",
    )


def test_source_driven_vocabulary_includes_primary_limit_and_educator_exception():
    target, source = denver_target(), denver_source()
    inventory = denver_inventory(source)
    review_request = make_source_review_request(source, inventory)
    admission = admit_source(
        target, source, inventory, review_request, denver_review(source, inventory, review_request)
    )
    symbols = {s.symbol_id for s in admission.vocabulary.symbols}
    assert symbols == {"has_primary_account", "is_educator"}
    assert set(admission.requirement_ids) == {
        "primary_account_limit",
        "educator_account_exception",
    }


def test_independent_reference_finding_blocks_omitted_exception():
    target, source = denver_target(), denver_source()
    raw = denver_inventory(source).model_dump(mode="json")
    raw["predicates"] = raw["predicates"][:1]
    raw["requirements"] = raw["requirements"][:1]
    inventory = SourceInventoryDraft.model_validate(raw)
    review_request = make_source_review_request(source, inventory)
    review = denver_review(
        source,
        inventory,
        review_request,
        findings=[
            {
                "finding_id": "missing_educator_exception",
                "kind": "missing_exception",
                "source_quote_ids": ["educator_exception"],
                "reason": "The inventory omits the cited educator exception.",
            }
        ],
    )
    with pytest.raises(FrontendPreflightError, match="source_review_finding"):
        admit_source(target, source, inventory, review_request, review)


def test_source_authored_query_is_not_part_of_the_inventory_schema():
    source = denver_source()
    raw = denver_inventory(source).model_dump(mode="json")
    raw["query"] = {
        "op": "eq",
        "left": {"op": "ref", "symbol_id": "answer"},
        "right": {"op": "ref", "symbol_id": "is_educator"},
    }
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        SourceInventoryDraft.model_validate(raw)


def test_decision_variable_cannot_appear_in_conditional_source_guard():
    source = denver_source()
    raw = denver_inventory(source).model_dump(mode="json")
    raw["requirements"][0]["applies_when"] = {
        "kind": "conditional",
        "expression": {"op": "ref", "symbol_id": "answer"},
        "predicate_ids": ["has_primary_account"],
    }
    with pytest.raises(ValueError, match="conditional guard uses unbound executable symbols"):
        SourceInventoryDraft.model_validate(raw)


def test_source_predicate_cannot_smuggle_decision_role_into_factual_guard():
    source = denver_source()
    raw = denver_inventory(source).model_dump(mode="json")
    raw["predicates"][0]["role"] = "decision"
    with pytest.raises(ValueError):
        SourceInventoryDraft.model_validate(raw)


def test_unconditional_guard_compiles_to_true_without_authored_decision_symbol():
    source = denver_source()
    inventory = denver_inventory(source)
    guard = inventory.requirements[0].applies_when
    compiled = compile_guard(guard, inventory)
    assert compiled.op == ExprOp.BOOL and compiled.bool_value is True


def test_initial_generation_sees_sanitized_vocabulary_and_code_derived_query_only():
    target, source = denver_target(), denver_source()
    inventory = denver_inventory(source)
    review_request = make_source_review_request(source, inventory)
    admission = admit_source(
        target, source, inventory, review_request, denver_review(source, inventory, review_request)
    )
    initial = make_initial_request(
        target,
        admission,
        source,
        policy_text=source.policy_text,
        question="May I open this account?",
        scenario="I am an educator and already hold a primary account.",
    )
    blob = canonical_bytes(initial).decode()
    assert initial.fixed_query == target.query
    assert [d.symbol_id for d in initial.declarations] == [
        "has_primary_account",
        "is_educator",
        "answer",
    ]
    for hidden in (
        "primary_rule",
        "educator_exception",
        "primary_account_limit",
        "educator_account_exception",
        "source_review_finding",
        "source_interpretation",
    ):
        assert hidden not in blob


def test_review_must_cover_every_source_requirement_before_vocabulary_freeze():
    target, source = denver_target(), denver_source()
    inventory = denver_inventory(source)
    review_request = make_source_review_request(source, inventory)
    review = denver_review(source, inventory, review_request).model_copy(
        update={"reviewed_requirement_ids": ("primary_account_limit",)}
    )
    with pytest.raises(FrontendPreflightError, match="source_review_coverage"):
        admit_source(target, source, inventory, review_request, review)
