"""Ground question premises and distinguish a supported conditional from a definite finding."""

import pytest

from bench.portfolio_corpus_checks import Capture
from bench.portfolio_direct_contract import request
from bench.portfolio_question_facts import question_facts
from bench.portfolio_route_admission import admit_route_finding, review_request
from bench.roadmap_full_inputs import canonical, digest

QUESTION = "Do my employee’s travel expenses count as income?"
SCENARIO = "I received a deduction notice."
POLICY = "Expenses do not count as income when calculating deductions."
ITEM = "The item being classified is described as my employee’s travel expenses."
MODE = "question_grounded"


def candidate(question=QUESTION, policy=POLICY, *, answer="no", status="excluded"):
    inputs = request({"question": question, "scenario": SCENARIO}, policy)["inputs"]
    bound = {"source": inputs["policy_id"], "quote": policy}
    primary = {"status": "valid", "surface": {"answer": answer, "rationale": policy,
                                             "evidence": bound, "gap": None}}
    finding = {"route": "Named deduction rule", "subject": "rule", "status": status,
               "condition": policy, "policy_evidence": bound,
               "scenario_quote": None if status == "conditional" else SCENARIO}
    proposal = {"status": "valid", "route_finding_status": "bound", "surface": {"route_finding": finding}}
    return inputs, primary, inputs, proposal


def vote(args, *, indexed, state="established", condition=ITEM, fact="q0001", scenario_quote=None, **extras):
    policy = {"first": "p0001"} if indexed else args[1]["surface"]["evidence"]
    return {"coherence": "coherent", "scope": "applicable", "coverage": "complete", "governing_rule": policy,
            "prerequisites": [{"condition": condition, "state": state, "policy_evidence": policy,
                               "scenario_quote": scenario_quote, "required_truth": True, "question_fact_id": fact}],
            "rule_effect": "excluded", "reason": "The cited rule excludes the described expenses.", **extras}


def review(args, votes, *, indexed=True, polarity=False, mode=MODE):
    opts = {"use_passage_ids": indexed, "use_signed_prerequisites": mode, "check_question_polarity": polarity}
    offered = review_request(*args, **opts)
    pin = digest(canonical(offered))
    captures = [Capture(str(i), pin, canonical(row), "gpt-6-luna") for i, row in enumerate(votes)]
    return admit_route_finding(*args, captures, **opts)


@pytest.mark.parametrize("indexed", [True, False])
def test_question_grounded_excludes_the_described_expenses_with_exact_provenance(indexed):
    args = candidate()
    offered = review_request(*args, use_passage_ids=indexed, use_signed_prerequisites=MODE)
    assert offered["inputs"]["question"] == QUESTION
    assert offered["inputs"]["question_facts"]["q0001"]["condition"] == ITEM
    group = "ReferencedPrerequisite" if indexed else "Prerequisite"
    assert offered["schema"]["$defs"][group]["properties"]["question_fact_id"] == {"enum": ["q0001", None]}
    first = vote(args, indexed=indexed)
    result = review(args, [first, first], indexed=indexed)
    assert result["route_admission"]["status"] == "admitted"
    assert result["surface"] == args[1]["surface"] | args[3]["surface"]
    premise = result["route_admission"]["reviews"][0]["assessment"]["prerequisites"][0]
    assert premise["question_evidence"] == {"id": "q0001", "source": "Q", "condition": ITEM,
                                            "quote": "my employee’s travel expenses", "scope": "item_as_described"}


def test_question_fact_offers_explicit_leading_reports_and_leaves_queried_facts_out():
    question = "I filed my claim on Tuesday. Does my late payment qualify as an expense?"
    assert question_facts(question) == {
        "q0001": {"quote": "I filed my claim on Tuesday.", "condition": "I filed my claim on Tuesday.",
                  "scope": "reported"},
    }
    for question in ("Do I have travel expenses?", "If I paid on Tuesday, can I claim expenses?",
                     "I might be covered. Can I claim expenses?", "I am not sure I am covered. Can I claim?"):
        assert question_facts(question) == {}


@pytest.mark.parametrize("edits", [
    {"fact": "q0002"}, {"state": "unreported"}, {"state": "contradicted"},
    {"scenario_quote": {"first": "s0001"}}, {"condition": "The employee was paid £200 yesterday."},
])
def test_a_question_quote_cannot_be_repurposed_as_another_fact(edits):
    args = candidate()
    bad = vote(args, indexed=True, **edits)
    result = review(args, [bad, bad])
    assert result["surface"] == args[1]["surface"]
    assert result["route_admission"]["reviews"][0]["blockers"] == ["unbound_question_fact"]


def test_interrogative_target_cannot_be_cited_as_an_established_fact():
    args = candidate("Does my employee have travel expenses?")
    offered = review_request(*args, use_passage_ids=True, use_signed_prerequisites=MODE)
    assert offered["inputs"]["question_facts"] == {}
    invented = vote(args, indexed=True, condition="My employee has travel expenses.")
    assert review(args, [invented, invented])["route_admission"]["status"] == "withheld"


CONDITIONAL = "If the receipt is submitted, the deduction rule excludes the expense."
CLAIM = "Will the exclusion apply?"


def pending(args, **edits):
    return vote(args, indexed=True, state="unreported", condition="The receipt has been submitted.", fact=None,
                **({"rule_effect": "unresolved", "conditional_effect": "excluded"} | edits))


def test_conditional_rule_has_a_supported_implication_and_a_distinct_unsettled_current_effect():
    args = candidate(CLAIM, CONDITIONAL, answer="abstain", status="conditional")
    first = pending(args)
    result = review(args, [first, first])
    assert result["route_admission"]["status"] == "admitted"
    assert result["surface"]["answer"] == "abstain"
    assert result["surface"]["route_finding"]["status"] == "conditional"
    assert result["route_admission"]["reviews"][0]["conditional_effect"] == "excluded"


@pytest.mark.parametrize("edits", [
    {"conditional_effect": None}, {"rule_effect": "excluded"}, {"prerequisites": []},
    {"scope": "different"}, {"coverage": "incomplete"},
])
def test_naming_a_conditional_effect_does_not_waive_coverage_scope_or_missing_fact(edits):
    args = candidate(CLAIM, CONDITIONAL, answer="abstain", status="conditional")
    bad = pending(args, **edits)
    result = review(args, [bad, bad])
    assert result["route_admission"]["status"] == "withheld"
    assert result["surface"] == args[1]["surface"]


def test_conditional_reviewers_must_agree_on_the_policy_implication():
    args = candidate(CLAIM, CONDITIONAL, answer="abstain", status="conditional")
    result = review(args, [pending(args), pending(args, conditional_effect="applies")])
    assert result["route_admission"]["reviews"][0]["blockers"] == ["conditional_effect_disagreement"]
    assert result["route_admission"]["status"] == "withheld"


@pytest.mark.parametrize("state", ["contradicted", "unclear"])
def test_a_failed_or_ambiguous_prerequisite_cannot_pass_the_conditional_check(state):
    args = candidate(CLAIM, CONDITIONAL, answer="abstain", status="conditional")
    first = pending(args)
    unresolved = first["prerequisites"][0]
    second = unresolved | {"condition": "The deduction notice never arrived.", "state": state,
                           "scenario_quote": {"first": "s0001"}}
    raw = first | {"prerequisites": [unresolved, second]}
    result = review(args, [raw, raw])
    assert "conditional_rule_unsupported" in result["route_admission"]["reviews"][0]["blockers"]
    assert result["surface"] == args[1]["surface"]


def test_unresolved_case_does_not_validate_a_definite_finding():
    args = candidate(CLAIM, CONDITIONAL)
    unknown = vote(args, indexed=True, condition="The receipt has been submitted.", fact=None, state="unreported",
                   rule_effect="unresolved")
    result = review(args, [unknown, unknown])
    assert result["route_admission"]["reviews"][0]["blockers"] == ["rule_effect_unproven"]


def test_conditional_finding_cannot_resolve_the_whole_question():
    args = candidate(CLAIM, CONDITIONAL, answer="abstain", status="conditional")
    raw = pending(args, question_polarity={"question": CLAIM, "target_action": None, "yes_commitment": "It applies.",
                                          "rationale_conclusion": "unresolved", "rationale_quote": None,
                                          "route_conclusion": "yes"})
    result = review(args, [raw, raw], polarity=True)
    assert result["route_admission"]["reviews"][0]["blockers"] == ["conditional_finding_resolves_question"]
    assert result["surface"] == args[1]["surface"]


def test_narrow_conditional_guidance_passes_when_both_scope_checks_support_it():
    args = candidate(CLAIM, CONDITIONAL, answer="abstain", status="conditional")
    first = pending(args, question_scope="conditional_guidance")
    result = review(args, [first, first], mode="conditional_scope")
    assert result["surface"] == args[1]["surface"] | args[3]["surface"]
    assert result["route_admission"]["status"] == "admitted"
    assert result["route_admission"]["reviews"][0]["question_scope"] == "conditional_guidance"


@pytest.mark.parametrize(("fields", "blocker"), [
    ({"question_scope": "unrelated"}, "conditional_question_scope_unsupported"),
    ({"question_scope": "settles_question"}, "conditional_question_scope_unsupported"),
    ({"question_scope": "unclear"}, "conditional_question_scope_unsupported"),
    ({"question_scope": None}, "missing_or_invalid_question_scope"),
    ({"scope": "different"}, "route_scope_unresolved"),
    ({"coverage": "incomplete"}, "incomplete_prerequisites"),
])
def test_one_reviewer_can_block_unsupported_conditional_scope_or_coverage(fields, blocker):
    args = candidate(CLAIM, CONDITIONAL, answer="abstain", status="conditional")
    first = pending(args, question_scope="conditional_guidance")
    result = review(args, [first, first | fields], mode="conditional_scope")
    assert result["surface"] == args[1]["surface"]
    assert result["route_admission"]["status"] == "withheld"
    assert result["route_admission"]["reviews"][1]["blockers"] == [blocker]


def test_conditional_scope_request_changes_only_the_conditional_contract():
    args = candidate(CLAIM, CONDITIONAL, answer="abstain", status="conditional")
    legacy = review_request(*args, use_signed_prerequisites=MODE)
    scoped = review_request(*args, use_signed_prerequisites="conditional_scope")
    assert scoped["inputs"] == legacy["inputs"]
    assert "question_scope" not in legacy["schema"]["required"]
    assert "question_scope" in scoped["schema"]["required"]
    assert "Assess coverage separately from fact availability" in scoped["instruction"]
    assert "governs the proposed finding in this case" in scoped["instruction"]
    args = candidate()
    assert review_request(*args, use_signed_prerequisites=MODE) == review_request(
        *args, use_signed_prerequisites="conditional_scope"
    )
