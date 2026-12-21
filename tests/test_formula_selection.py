"""Selection preserves independent proofs and withholds conflicting reviewed evidence."""

from dataclasses import replace

import pytest
from app.dsl.ast import Expr, Rational
from app.translation.decision import Citation, Observation, PublicInput, fingerprint
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol
from pydantic_core import to_jsonable_python

from bench.formula_selection import ReviewedCandidate, select_reviewed_answer
from bench.formula_semantics import (
    QuantityThreshold,
    QuestionExpectation,
    RuleExpectation,
    SemanticContract,
)
from bench.formula_submission import operation
from bench.initial_comparison import _pin, _sha, _write
from bench.reviewed_formula_qualification import freeze_qualification, score_qualification
from bench.reviewed_formula_replay import (
    ArchivedArm,
    ArchivedPair,
    BoundReview,
    replay_reviewed_pairs,
)

PUBLIC = PublicInput(
    policy_text="Residents may apply. Residents are barred from applying. Residents receive a service award.",
    scenario="I live here.",
    question="May I apply?",
)
RESIDENT = Expr.ref("resident")


def cite(text, quote):
    start = text.index(quote)
    return Citation(start=start, end=start + len(quote), quote=quote)


def candidate(identifier, *, symbol="may_apply", denies=False, invert=False, reviewed=True):
    q = Expr.ref(symbol)
    text = "Residents are barred from applying." if denies else "Residents may apply."
    head = operation("not", q) if denies else q
    target = QuestionExpectation(
        symbol_id=symbol,
        actor="resident",
        action="apply",
        object="the service",
        level="permission",
        polarity="positive",
        evidence=(cite(PUBLIC.question, PUBLIC.question),),
    )
    facts = Observation(
        assertion=RESIDENT,
        evidence=(cite(PUBLIC.scenario, PUBLIC.scenario),),
        interpretation="Resident.",
    )
    expected = RuleExpectation(
        rule_id="route",
        relation="sufficient",
        condition=RESIDENT,
        head=head,
        evidence=(cite(PUBLIC.policy_text, text),),
        interpretation=text,
    )
    formula = FormulaReply(
        declarations=(
            FormulaSymbol(symbol_id="resident", description="Resident"),
            FormulaSymbol(symbol_id=symbol, description="May apply", role="decision"),
        ),
        rules=(FormulaRule(rule_id="route", assertion=operation("implies", RESIDENT, head)),),
        premise=RESIDENT,
        query=operation("not", q) if invert else q,
        interpretation=text,
    )
    return ReviewedCandidate(
        identifier,
        formula,
        (
            SemanticContract(
                question=target, rules=(expected,) if reviewed else (), observations=(facts,)
            ),
        ),
    )


def test_agreeing_proofs_can_use_different_local_symbol_names():
    result = select_reviewed_answer(
        PUBLIC, (candidate("second", symbol="application_allowed"), candidate("first"))
    )
    assert (result.answer, result.reason, result.supporting_candidates) == (
        "yes",
        "supported",
        ("first", "second"),
    )


def test_a_raw_conflict_from_inverted_polarity_does_not_override_the_reviewed_proof():
    result = select_reviewed_answer(
        PUBLIC, (candidate("first"), candidate("inverted", invert=True))
    )
    assert (result.answer, result.supporting_candidates) == ("yes", ("first",))


def test_reviewed_opposition_withholds_even_if_the_opposing_saved_query_was_inverted():
    result = select_reviewed_answer(
        PUBLIC, (candidate("first"), candidate("opposed", denies=True, invert=True))
    )
    assert (result.answer, result.reason, result.supporting_candidates) == (
        None,
        "reviewed_disagreement",
        (),
    )


def test_cited_but_unreviewed_answers_supply_no_candidate():
    result = select_reviewed_answer(
        PUBLIC, (candidate("first", reviewed=False), candidate("second", reviewed=False))
    )
    assert (result.answer, result.reason) == (None, "no_supported_answer")


def test_a_different_decision_level_cannot_be_used_as_the_same_reading():
    first, second = candidate("first"), candidate("second")
    q = second.contracts[0].question.model_copy(update={"level": "award"})
    wrong = ReviewedCandidate(
        second.candidate_id,
        second.formula,
        (second.contracts[0].model_copy(update={"question": q}),),
    )
    with pytest.raises(ValueError, match="same distinct reviewed readings"):
        select_reviewed_answer(PUBLIC, (first, wrong))


def test_open_alternative_withholds_a_binary_answer_for_the_whole_question():
    one = candidate("only")
    award = one.contracts[0].question.model_copy(
        update={"symbol_id": "award", "action": "receive a place", "level": "award"}
    )
    alternative = SemanticContract(
        question=award, symbols=(FormulaSymbol(symbol_id="award", description="Receives a place"),)
    )
    result = select_reviewed_answer(
        PUBLIC, (ReviewedCandidate(one.candidate_id, one.formula, (*one.contracts, alternative)),)
    )
    assert result.answer is None
    assert [r.semantics.reviewed_query_finding for r in result.candidates[0].result.readings] == [
        "ENTAILED",
        "OPEN",
    ]


def test_a_partial_review_with_an_opposite_proof_still_vetoes_selection():
    first, other = candidate("first"), candidate("opposed", denies=True)
    award = first.contracts[0].question.model_copy(
        update={"symbol_id": "award", "action": "receive a service award", "level": "award"}
    )
    symbol = FormulaSymbol(
        symbol_id="award", description="Receives a service award", role="decision"
    )
    quote = "Residents receive a service award."
    entitlement = RuleExpectation(
        rule_id="award_route",
        relation="sufficient",
        condition=RESIDENT,
        head=Expr.ref("award"),
        evidence=(cite(PUBLIC.policy_text, quote),),
        interpretation=quote,
    )
    proof = FormulaRule(
        rule_id=entitlement.rule_id, assertion=operation("implies", RESIDENT, entitlement.head)
    )
    supported = ReviewedCandidate(
        first.candidate_id,
        first.formula.model_copy(
            update={
                "rules": (*first.formula.rules, proof),
                "declarations": (*first.formula.declarations, symbol),
            }
        ),
        (
            *first.contracts,
            SemanticContract(
                question=award, rules=(entitlement,), observations=first.contracts[0].observations
            ),
        ),
    )
    opposed = ReviewedCandidate(
        other.candidate_id,
        other.formula,
        (*other.contracts, SemanticContract(question=award, symbols=(symbol,))),
    )
    result = select_reviewed_answer(PUBLIC, (supported, opposed))
    assert result.candidates[0].result.reviewed_supports_saved_answer
    assert result.candidates[1].result.reviewed_decision is None
    assert (result.answer, result.reason) == (None, "reviewed_disagreement")


@pytest.mark.parametrize("alternate_reading", [False, True])
@pytest.mark.parametrize("matched_definition", [False, True])
def test_selection_carries_explicit_definitions_in_each_reviewed_contract(
    alternate_reading, matched_definition
):
    quote = "All and only residents may apply."
    public = PUBLIC.model_copy(update={"policy_text": PUBLIC.policy_text + " " + quote})
    direct = candidate("direct")
    base = candidate("defined", symbol="application_allowed")
    contract = base.contracts[0]
    original = contract.rules[0]
    definition = original.model_copy(
        update={"relation": "equivalent", "evidence": (cite(public.policy_text, quote),)}
    )
    contract = contract.model_copy(
        update={"rules": (definition,), "query_definition_rule_ids": (definition.rule_id,)}
    )
    contract = SemanticContract.model_validate_json(contract.model_dump_json())
    definition_rule = FormulaRule(
        rule_id=definition.rule_id, assertion=operation("eq", RESIDENT, definition.head)
    )
    base = replace(
        base,
        contracts=(contract,),
        formula=base.formula.model_copy(
            update={
                "rules": (definition_rule,) if matched_definition else base.formula.rules,
                "query": RESIDENT,
            }
        ),
    )
    if alternate_reading:
        quote = "Residents receive a service award."
        award = contract.question.model_copy(
            update={"symbol_id": "award", "action": "receive a service award", "level": "award"}
        )
        award_rule = RuleExpectation(
            rule_id="award_route",
            relation="sufficient",
            condition=RESIDENT,
            head=Expr.ref("award"),
            evidence=(cite(public.policy_text, quote),),
            interpretation=quote,
        )
        alternative = SemanticContract(
            question=award, rules=(award_rule,), observations=contract.observations
        )
        award_symbol = FormulaSymbol(symbol_id="award", description="Receives a service award")
        saved_rule = FormulaRule(
            rule_id=award_rule.rule_id,
            assertion=operation("implies", award_rule.condition, award_rule.head),
        )
        direct, base = (
            replace(
                item,
                contracts=(*item.contracts, alternative),
                formula=item.formula.model_copy(
                    update={
                        "rules": (*item.formula.rules, saved_rule),
                        "declarations": (*item.formula.declarations, award_symbol),
                    }
                ),
            )
            for item in (direct, base)
        )
    result = select_reviewed_answer(public, (direct, base))
    assert result.answer == "yes"
    assert result.supporting_candidates == (
        ("defined", "direct") if matched_definition else ("direct",)
    )


def archived_pair(first, second, *, first_answer="yes", second_answer=None):
    arms = {
        entry.candidate_id: ArchivedArm(
            capture_state="completed" if entry.formula else "failure",
            native_state="PROVISIONAL" if answer else "OPEN",
            response_sha256=None,
            answer=answer,
            formula=entry.formula,
        )
        for entry, answer in ((first, first_answer), (second, second_answer))
    }
    return ArchivedPair(public=PUBLIC, request_sha256="saved-request", arms=arms)


def test_archive_replay_retains_missing_reviews_and_cases_without_binary_answers():
    first, second = candidate("first"), candidate("second")
    pair = archived_pair(first, second)
    no_binary = archived_pair(first, second, first_answer=None)
    partial = BoundReview(pair_sha256=fingerprint(pair), contracts={"first": first.contracts})
    results = replay_reviewed_pairs({"missing": pair, "open": no_binary}, {"missing": partial})
    assert results["open"].reason == "no_saved_binary"
    assert results["missing"].reason == "missing_review"
    assert results["missing"].missing_review_arms == ("second",)
    assert all(result.answer is None for result in results.values())


def test_archive_replay_checks_review_binding_and_keeps_unrelated_case_results():
    first, second = candidate("first"), candidate("second")
    pair = archived_pair(first, second)
    contracts = {"first": first.contracts, "second": second.contracts}
    bound = BoundReview(pair_sha256=fingerprint(pair), contracts=contracts)
    changed = pair.model_copy(update={"request_sha256": "different-request"})
    results = replay_reviewed_pairs(
        {"bound": pair, "changed": changed}, {"bound": bound, "changed": bound}
    )
    assert results["changed"].reason == "invalid_review"
    assert results["changed"].answer is None
    assert results["bound"].reason == "supported"
    assert results["bound"].answer == "yes"
    assert results["bound"].supporting_arms == ("first",)


def test_archive_replay_withholds_when_only_an_unrecorded_answer_has_reviewed_support():
    first, second = candidate("first", reviewed=False), candidate("second")
    pair = archived_pair(first, second)
    bound = BoundReview(
        pair_sha256=fingerprint(pair),
        contracts={"first": first.contracts, "second": second.contracts},
    )
    result = replay_reviewed_pairs({"case": pair}, {"case": bound})["case"]
    assert result.diagnostic.supporting_candidates == ("second",)
    assert result.reason == "no_supported_saved_answer"
    assert result.answer is None


def test_archive_replay_retains_opposing_review_on_an_arm_without_a_saved_binary():
    first, second = candidate("first"), candidate("second", denies=True)
    pair = archived_pair(first, second)
    bound = BoundReview(
        pair_sha256=fingerprint(pair),
        contracts={"first": first.contracts, "second": second.contracts},
    )
    result = replay_reviewed_pairs({"case": pair}, {"case": bound})["case"]
    assert result.reason == "reviewed_disagreement"
    assert result.answer is None


@pytest.mark.parametrize("matching", [True, False])
def test_selection_compares_thresholds_without_using_local_symbol_ids(matching):
    question = "May I apply for at least five years?"
    public = PUBLIC.model_copy(update={"question": question})
    arms = []
    second_bound = Rational(numerator=5 if matching else 4)
    for name, bound in (("first", 5), ("second", second_bound)):
        arm = candidate(name)
        contract = arm.contracts[0]
        symbol = f"{name}_years"
        threshold = QuantityThreshold(
            symbol_id=symbol,
            quantity="years of service",
            operator="ge",
            bound=bound,
            evidence=(cite(question, "at least five years"),),
        )
        qualified = contract.question.model_copy(
            update={"evidence": (cite(question, "May I apply"),), "threshold": threshold}
        )
        saved = arm.formula.model_copy(
            update={
                "declarations": (
                    *arm.formula.declarations,
                    FormulaSymbol(symbol_id=symbol, sort="Int", description="Years of service"),
                ),
                "query": operation(
                    "and", arm.formula.query, operation("ge", Expr.ref(symbol), Expr.integer(5))
                ),
            }
        )
        arms.append(
            replace(
                arm, formula=saved, contracts=(contract.model_copy(update={"question": qualified}),)
            )
        )
    if matching:
        result = select_reviewed_answer(public, arms)
        assert result.reason == "no_supported_answer"
        assert all(not row.result.readings[0].semantics.issues for row in result.candidates)
    else:
        with pytest.raises(ValueError, match="same distinct reviewed readings"):
            select_reviewed_answer(public, arms)


def qualification_fixture(
    directory, wrong, *, correct=38, origin="provided_reviews", full_coverage=True
):
    november, v5 = candidate("november"), candidate("v5")
    pair = archived_pair(november, v5)
    open_pair = archived_pair(november, v5, first_answer=None)
    cases = {f"case-{i:02d}": pair for i in range(correct + wrong)}
    cases["open"] = open_pair
    contracts = {"november": november.contracts}
    if full_coverage:
        contracts["v5"] = v5.contracts
    review = BoundReview(pair_sha256=fingerprint(pair), contracts=contracts)
    reviews = {key: review for key in cases if key != "open"}
    labels = (
        "case_id,benchmark_label\n"
        + "".join(f"{key},{'yes' if i < correct else 'no'}\n" for i, key in enumerate(cases))
    ).encode()
    reference = {
        "labels_sha256": _sha(labels),
        "gate": {"correct_at_least": 38, "wrong_at_most": 2},
    }
    reference_path = directory / "reference.json"
    _write(reference_path, reference)
    ref_hash = _pin(reference_path)
    _write(
        directory / "pairs.json",
        {"sources": {"prior_registration": ref_hash}, "cases": to_jsonable_python(cases)},
    )
    _write(directory / "reviews.json", {"origin": origin, "cases": to_jsonable_python(reviews)})
    pair_hash = _pin(directory / "pairs.json")
    review_hash = _pin(directory / "reviews.json")
    _write(
        directory / "registration.json",
        {
            "cases": len(cases),
            "pairs_sha256": pair_hash,
            "reviews_sha256": review_hash,
            "timeout_ms": 500,
        },
    )
    decisions = replay_reviewed_pairs(cases, reviews)
    _write(
        directory / "replay.json",
        {
            "registration_sha256": _pin(directory / "registration.json"),
            "review_origin": origin,
            "benchmark_labels_read": False,
            "cases": to_jsonable_python(decisions),
        },
    )
    provenance = {
        "prepared_without_outcomes": True,
        "reviews_sha256": review_hash,
        "source": "synthetic test fixture",
    }
    return labels, {
        "pairs_sha256": pair_hash,
        "reference_path": reference_path,
        "provenance": provenance,
    }


@pytest.mark.parametrize(
    ("correct", "wrong", "passed"), [(38, 2, True), (38, 3, False), (37, 2, False)]
)
def test_qualification_uses_the_registered_correct_and_wrong_limits(
    tmp_path, correct, wrong, passed
):
    labels_path = tmp_path / "labels.csv"
    labels, design = qualification_fixture(tmp_path, wrong, correct=correct)
    eligibility = freeze_qualification(tmp_path, **design)
    assert eligibility["status"] == "ready" and not labels_path.exists()
    labels_path.write_bytes(labels)
    result = score_qualification(tmp_path, eligibility["qualification_sha256"], labels_path)
    assert result["adoption_passed"] is passed
    assert result["counts"]["reviewed"] == {"correct": correct, "wrong": wrong, "withheld": 1}


@pytest.mark.parametrize(
    ("origin", "full_coverage", "missing"),
    [("outcome_exposed_controls", True, 0), ("provided_reviews", False, 1)],
)
def test_qualification_blocks_exposed_or_incomplete_reviews(
    tmp_path, origin, full_coverage, missing
):
    _, design = qualification_fixture(
        tmp_path, 0, correct=1, origin=origin, full_coverage=full_coverage
    )
    eligibility = freeze_qualification(tmp_path, **design)
    assert eligibility["status"] == "blocked"
    assert eligibility["missing_review_arms"] == missing
    assert eligibility["benchmark_labels_read"] is False
    assert not (tmp_path / "qualification.json").exists()


def test_qualification_checks_sealed_decisions_before_loading_labels(tmp_path):
    _, design = qualification_fixture(tmp_path, 0, correct=1)
    eligibility = freeze_qualification(tmp_path, **design)
    path = tmp_path / "replay.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="Frozen qualification input changed"):
        score_qualification(tmp_path, eligibility["qualification_sha256"], tmp_path / "missing.csv")


def test_qualification_rejects_a_changed_reference_registration(tmp_path):
    _, design = qualification_fixture(tmp_path, 0, correct=1)
    path = design["reference_path"]
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="frozen cohort or registration"):
        freeze_qualification(tmp_path, **design)
