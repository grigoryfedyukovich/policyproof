import pytest
from app.dsl.ast import Expr
from app.translation.source_frontend import (
    FrontendPreflightError,
    SourceInventoryDraft,
    SourceInventoryReview,
    TargetOutputBinding,
    admit_source,
    compile_guard,
    digest,
    make_initial_request,
    make_source_request,
    make_source_review_request,
)


def target(tag="a"):
    return TargetOutputBinding(
        target_sha256=tag * 64,
        output_symbol_id="answer",
        output_description="Whether the frozen question is affirmatively satisfied.",
        query=Expr.ref("answer"),
    )


def catalog(policy):
    return [{"citation_id": "source_rule", "start": 0, "end": len(policy), "quote": policy}]


def admit(t, policy, predicates, requirements, *, gaps=()):
    source = make_source_request(t, policy_text=policy, citation_catalog=catalog(policy))
    inv = SourceInventoryDraft(
        source_request_sha256=source.request_sha256,
        target_sha256=t.target_sha256,
        citation_catalog_sha256=source.citation_catalog_sha256,
        predicates=predicates,
        requirements=requirements,
        gaps=gaps,
        source_interpretation="Synthetic source-frontend qualification control.",
    )
    review_request = make_source_review_request(source, inv)
    review = SourceInventoryReview(
        source_request_sha256=source.request_sha256,
        review_request_sha256=review_request.request_sha256,
        target_sha256=t.target_sha256,
        inventory_sha256=digest(inv),
        reviewed_predicate_ids=[p.predicate_id for p in inv.predicates],
        reviewed_requirement_ids=[r.requirement_id for r in inv.requirements],
        complete=True,
        interpretation="Independent control review covers the complete synthetic inventory.",
    )
    return source, inv, review_request, review, admit_source(t, source, inv, review_request, review)


def predicate(pid, description, role="fact"):
    return {
        "predicate_id": pid,
        "symbol_id": pid,
        "sort": "Bool",
        "role": role,
        "description": description,
        "source_quote_ids": ["source_rule"],
    }


def requirement(rid, kind, assertion, predicate_ids, guard=None):
    return {
        "requirement_id": rid,
        "kind": kind,
        "assertion": assertion,
        "predicate_ids": predicate_ids,
        "applies_when": guard or {"kind": "unconditional"},
        "source_quote_ids": ["source_rule"],
        "interpretation": "Synthetic qualification requirement with exact executable references.",
    }


def test_whole_party_guest_limit_is_representable_without_narrowing_target():
    t = target("1")
    source, inv, rr, review, admission = admit(
        t,
        "The whole party may enter only when the guest limit is satisfied.",
        [
            predicate(
                "party_within_guest_limit", "Whether the whole party satisfies the guest limit."
            )
        ],
        [
            requirement(
                "whole_party_guest_limit",
                "prerequisite",
                {"op": "ref", "symbol_id": "party_within_guest_limit"},
                ["party_within_guest_limit"],
            )
        ],
    )
    assert [s.symbol_id for s in admission.vocabulary.symbols] == ["party_within_guest_limit"]


def test_seasonal_id_alternatives_remain_one_explicit_source_alternative():
    t = target("2")
    _, inv, _, _, admission = admit(
        t,
        "Entry requires either a member ID or a seasonal pass.",
        [
            predicate("has_member_id", "Whether the guest has a member ID."),
            predicate("has_season_pass", "Whether the guest has a seasonal pass."),
        ],
        [
            requirement(
                "seasonal_id_alternative",
                "alternative",
                {
                    "op": "or",
                    "args": [
                        {"op": "ref", "symbol_id": "has_member_id"},
                        {"op": "ref", "symbol_id": "has_season_pass"},
                    ],
                },
                ["has_member_id", "has_season_pass"],
            )
        ],
    )
    assert set(
        admission.vocabulary.model_dump(mode="json")["symbols"][i]["symbol_id"] for i in range(2)
    ) == {
        "has_member_id",
        "has_season_pass",
    }


def test_guardian_exception_uses_factual_condition_and_unconditional_variant_is_true():
    t = target("3")
    _, inv, _, _, _ = admit(
        t,
        "A minor may enter with a guardian.",
        [
            predicate("is_minor", "Whether the guest is a minor."),
            predicate("guardian_present", "Whether a guardian is present."),
        ],
        [
            requirement(
                "guardian_exception",
                "exception",
                {"op": "ref", "symbol_id": "guardian_present"},
                ["guardian_present"],
                guard={
                    "kind": "conditional",
                    "expression": {"op": "ref", "symbol_id": "is_minor"},
                    "predicate_ids": ["is_minor"],
                },
            )
        ],
    )
    guard = inv.requirements[0].applies_when
    assert compile_guard(guard, inv) == Expr.ref("is_minor")


def test_derived_source_predicate_is_not_allowed_as_applicability_fact():
    policy = "A derived category may affect a rule."
    source = make_source_request(target("4"), policy_text=policy, citation_catalog=catalog(policy))
    raw = {
        "source_request_sha256": source.request_sha256,
        "target_sha256": source.target_sha256,
        "citation_catalog_sha256": source.citation_catalog_sha256,
        "predicates": [
            predicate("derived_category", "A source-derived classification.", role="derived")
        ],
        "requirements": [
            requirement(
                "derived_guard",
                "constraint",
                {"op": "ref", "symbol_id": "derived_category"},
                ["derived_category"],
                guard={
                    "kind": "conditional",
                    "expression": {"op": "ref", "symbol_id": "derived_category"},
                    "predicate_ids": ["derived_category"],
                },
            )
        ],
        "source_interpretation": "Synthetic nonfactual guard control.",
    }
    with pytest.raises(ValueError, match="factual predicates only"):
        SourceInventoryDraft.model_validate(raw)


def test_meaningful_missing_fact_is_kept_in_generation_vocabulary_not_assumed_absent():
    t = target("5")
    source, inv, rr, review, admission = admit(
        t,
        "A visitor must satisfy the age requirement.",
        [predicate("age_requirement_met", "Whether the visitor satisfies the age requirement.")],
        [
            requirement(
                "age_requirement",
                "prerequisite",
                {"op": "ref", "symbol_id": "age_requirement_met"},
                ["age_requirement_met"],
            )
        ],
    )
    initial = make_initial_request(
        t,
        admission,
        source,
        policy_text=source.policy_text,
        question="May the visitor enter?",
        scenario="The visitor's age is not supplied.",
    )
    assert "age_requirement_met" in {d.symbol_id for d in initial.declarations}
    assert initial.public.scenario.endswith("not supplied.")


def test_known_alternative_does_not_delete_other_unknown_alternative_from_inventory():
    t = target("6")
    source, inv, rr, review, admission = admit(
        t,
        "Entry is allowed with either a pass or an authorization letter.",
        [
            predicate("has_pass", "Whether the visitor has a pass."),
            predicate(
                "has_authorization_letter", "Whether the visitor has an authorization letter."
            ),
        ],
        [
            requirement(
                "entry_alternatives",
                "alternative",
                {
                    "op": "or",
                    "args": [
                        {"op": "ref", "symbol_id": "has_pass"},
                        {"op": "ref", "symbol_id": "has_authorization_letter"},
                    ],
                },
                ["has_pass", "has_authorization_letter"],
            )
        ],
    )
    initial = make_initial_request(
        t,
        admission,
        source,
        policy_text=source.policy_text,
        question="May I enter?",
        scenario="I have a pass; no authorization-letter fact is supplied.",
    )
    assert {d.symbol_id for d in initial.declarations[:-1]} == {
        "has_pass",
        "has_authorization_letter",
    }


def test_explicit_source_gap_blocks_admission_instead_of_becoming_missing_fact():
    t = target("7")
    policy = "Entry depends on an exception described elsewhere."
    source = make_source_request(t, policy_text=policy, citation_catalog=catalog(policy))
    inv = SourceInventoryDraft(
        source_request_sha256=source.request_sha256,
        target_sha256=t.target_sha256,
        citation_catalog_sha256=source.citation_catalog_sha256,
        predicates=[predicate("base_condition", "Whether the base condition holds.")],
        requirements=[
            requirement(
                "base_condition",
                "prerequisite",
                {"op": "ref", "symbol_id": "base_condition"},
                ["base_condition"],
            )
        ],
        gaps=[
            {
                "gap_id": "external_exception",
                "kind": "missing_exception",
                "source_quote_ids": ["source_rule"],
                "reason": "The cited source says an exception exists but does not provide its rule.",
            }
        ],
        source_interpretation="The source itself exposes a missing exception.",
    )
    review_request = make_source_review_request(source, inv)
    review = SourceInventoryReview(
        source_request_sha256=source.request_sha256,
        review_request_sha256=review_request.request_sha256,
        target_sha256=t.target_sha256,
        inventory_sha256=digest(inv),
        reviewed_predicate_ids=["base_condition"],
        reviewed_requirement_ids=["base_condition"],
        complete=True,
        interpretation="The known fragment is reviewed, but the source gap remains explicit.",
    )
    with pytest.raises(FrontendPreflightError, match="source_gap"):
        admit_source(t, source, inv, review_request, review)
