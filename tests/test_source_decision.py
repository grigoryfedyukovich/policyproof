"""Semantic boundaries of the question-first path, independent of corpus ids."""
import json

import pytest
from app.dsl.ast import Expr
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation.decision import (
    Citation,
    DecisionSymbol,
    Goal,
    Observation,
    PublicInput,
    Situation,
    SourceRule,
    Theory,
    decide,
)
from app.translation.decision_service import request_for, run_live, validate_response


def citation(text):
    return Citation(start=0, end=len(text), quote=text)


def symbol(sid, kind="fact", **kw):
    return DecisionSymbol(symbol_id=sid, kind=kind, description=sid, actor="applicant",
                          object="application", **kw)


def case(relation="sufficient", kind="permission", condition=None, head=None):
    public = PublicInput(policy_text="Only qualified applicants may submit.",
                         question="May I submit?", scenario="I am qualified.")
    goal = Goal(symbols=(symbol("submit", kind),), query=Expr.ref("submit"),
                question_evidence=(citation(public.question),), interpretation="Permission to submit.")
    theory = Theory(symbols=(symbol("qualified"),), rules=(SourceRule(
        rule_id="r1", relation=relation, condition=condition or Expr.ref("qualified"),
        head=head or Expr.ref("submit"), evidence=(citation(public.policy_text),),
        interpretation="Source relation."),))
    situation = Situation(observations=(Observation(assertion=Expr.ref("qualified"),
        evidence=(citation(public.scenario),), interpretation="Explicit qualification."),))
    return public, goal, theory, situation


def test_sufficient_and_necessary_are_not_interchangeable():
    sufficient = case()
    result = decide(*sufficient)
    assert result["answer"] == "yes"
    assert result["decision_text"] == sufficient[1].interpretation
    assert result["proof_source"][0]["evidence"][0]["quote"] == sufficient[0].policy_text
    necessary = case("necessary")
    assert decide(*necessary)["answer"] == "abstain"
    public, goal, theory, situation = necessary
    negative = situation.model_copy(update={"observations": (situation.observations[0].model_copy(
        update={"assertion": Expr(op="not", arg=Expr.ref("qualified"))}),)})
    assert decide(public, goal, theory, negative)["answer"] == "no"


def test_new_factual_head_and_explicit_negative_status():
    public, goal, theory, situation = case(kind="fact", head=Expr(op="not", arg=Expr.ref("submit")))
    assert decide(public, goal, theory, situation)["answer"] == "no"


def test_absence_is_unknown_and_contradiction_is_not_a_decision():
    public, goal, theory, situation = case()
    assert decide(public, goal, theory, Situation())["answer"] == "abstain"
    contrary = situation.observations[0].model_copy(update={"assertion": Expr(op="not", arg=Expr.ref("qualified"))})
    result = decide(public, goal, theory, Situation(observations=(*situation.observations, contrary)))
    assert result["answer"] == "abstain"
    assert result["verification"]["finding"] == "IMPOSSIBLE_PREMISES"


def test_no_implicit_duty_permission_or_eligibility_bridge():
    public, goal, theory, situation = case()
    for kind in ("obligation", "eligibility"):
        other = symbol("other", kind)
        changed = theory.model_copy(update={"symbols": (*theory.symbols, other),
            "rules": (theory.rules[0].model_copy(update={"head": Expr.ref("other")}),)})
        assert decide(public, goal, changed, situation)["answer"] == "abstain"


def test_exception_is_not_assumed_false():
    public, goal, theory, situation = case()
    theory = theory.model_copy(update={"symbols": (*theory.symbols, symbol("exception")),
        "rules": (theory.rules[0].model_copy(update={"condition": Expr(op="and", args=(
            Expr.ref("qualified"), Expr(op="not", arg=Expr.ref("exception"))))}),)})
    assert decide(public, goal, theory, situation)["answer"] == "abstain"


def test_numeric_necessary_limit_can_refute_eligibility():
    public, goal, theory, situation = case("necessary", "eligibility")
    theory = Theory(symbols=(symbol("mass", sort="Int", unit="kg"),), rules=(
        theory.rules[0].model_copy(update={"condition": Expr(op="le", left=Expr.ref("mass"), right=Expr.integer(80))}),))
    situation = Situation(observations=(situation.observations[0].model_copy(update={
        "assertion": Expr(op="eq", left=Expr.ref("mass"), right=Expr.integer(90))}),))
    assert decide(public, goal, theory, situation)["answer"] == "no"


def test_cross_unit_comparison_rejected():
    public, goal, theory, situation = case()
    theory = Theory(symbols=(symbol("mass", sort="Int", unit="kg"),
                            symbol("height", sort="Int", unit="cm")), rules=(
        theory.rules[0].model_copy(update={"condition": Expr(op="lt", left=Expr.ref("mass"), right=Expr.ref("height"))}),))
    with pytest.raises(ValueError, match="mixed numeric units"):
        decide(public, goal, theory, Situation())


def test_exact_offsets_bounds_and_no_asserted_normative_answer():
    public, goal, theory, situation = case()
    with pytest.raises(ValueError, match="citation"):
        Citation(start=0, end=len(public.question)+1, quote=public.question).check(public.question)
    with pytest.raises(ValueError, match="not policy conclusions"):
        decide(public, goal, theory, Situation(observations=(situation.observations[0].model_copy(
            update={"assertion": Expr.ref("submit")}),)))


def test_stage_payload_isolation_and_dependency_binding():
    public, goal, theory, _ = case()
    a = request_for("policy", public, goal)
    assert set(a["payload"]) == {"policy_text", "goal"}
    assert request_for("goal", public)["payload"]["scenario"] == public.scenario
    assert "bindings" not in a["payload"]["goal"]
    assert set(request_for("scenario", public, goal, theory)["payload"]) == {"scenario", "symbols"}
    changed = goal.model_copy(update={"interpretation": "different scope"})
    assert request_for("policy", public, changed)["request_sha256"] != a["request_sha256"]


def test_live_calls_same_path_with_bounded_validation_repair():
    public, goal, theory, situation = case()
    wrong = theory.model_copy(update={"rules": (theory.rules[0].model_copy(update={
        "evidence": (Citation(start=0, end=3, quote="bad"),)}),)})
    provider = FixtureStructuredOutputProvider([goal, wrong, theory, situation])
    result = run_live(public, provider)
    assert result["answer"] == "yes"
    assert [r["accepted"] for r in result["receipts"]] == [True, False, True, True]
    provider = FixtureStructuredOutputProvider([goal, wrong, wrong])
    result = run_live(public, provider)
    assert result["answer"] == "abstain"
    assert len(result["receipts"]) == 3
    assert result["status"] == "translation_invalid"


def test_cli_receipt_replay_and_stale_response_rejection(tmp_path):
    from bench.source_decision import consume_phases
    public, goal, theory, situation = case()
    accepted = {}
    for phase, response in (("goal", goal), ("policy", theory), ("scenario", situation)):
        request = request_for(phase, public, accepted.get("goal"), accepted.get("policy"))
        (tmp_path / f"{phase}.request.json").write_text(json.dumps(request))
        (tmp_path / f"{phase}.response.json").write_text(json.dumps({
            "request_sha256": request["request_sha256"], "provider": "fixture", "model": "fixture-v1",
            "response": response.model_dump(mode="json")}))
        accepted[phase] = response
    assert consume_phases(public, tmp_path, prepare=False)["answer"] == "yes"
    stale = json.loads((tmp_path / "policy.response.json").read_text())
    stale["request_sha256"] = "stale"
    (tmp_path / "policy.response.json").write_text(json.dumps(stale))
    with pytest.raises(ValueError, match="stale policy response"):
        consume_phases(public, tmp_path, prepare=False)


def test_corpus_projection_excludes_answers_and_extraneous_fields(tmp_path):
    from bench.source_decision import load_public_corpus
    (tmp_path / "dev.json").write_text(json.dumps([{"id": "example", "url": "source",
        "question": "May I submit?", "scenario": "I am qualified.", "answers": [["yes"]],
        "answer_evidence": "label-only material"}]))
    (tmp_path / "documents.json").write_text(json.dumps([{"url": "source", "title": "title",
                                                         "contents": ["first", "second"]}]))
    rows = load_public_corpus(tmp_path, "dev")
    assert rows == [{"id": "example", "policy_text": "first\nsecond",
                     "question": "May I submit?", "scenario": "I am qualified."}]


def test_unique_exact_quote_offsets_are_computed_without_a_model_retry():
    public, goal, theory, _ = case()
    raw = theory.model_dump(mode="json")
    raw["rules"][0]["evidence"][0].update(start=2, end=5)
    accepted = validate_response("policy", public, raw, goal)
    assert accepted == theory
    ambiguous = public.model_copy(update={"policy_text": public.policy_text * 2})
    with pytest.raises(ValueError, match="absent or ambiguous"):
        validate_response("policy", ambiguous, raw, goal)
