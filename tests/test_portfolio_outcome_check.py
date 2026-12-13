from copy import deepcopy

import pytest

from bench.portfolio_corpus_checks import Capture
from bench.portfolio_outcome_check import admit, review_request
from bench.roadmap_full_inputs import canonical, digest


@pytest.fixture
def compensation():
    rule = "You can get compensation if your registration was suspended and you were not taken off the register."
    inputs = {
        "question": "Can I get compensation?",
        "scenario": "I won the appeal. My registration was suspended. I stayed on the register.",
        "policy": rule,
        "policy_id": "P",
        "evidence": [],
    }
    baseline = {"answer": "abstain", "rationale": "Check your registration status."}
    proposal = {"answer": "yes", "rationale": "You qualify for compensation after the suspension."}
    vote = {
        "coherence": "coherent",
        "scope": "applicable",
        "coverage": "complete",
        "governing_rule": {"source": "P", "quote": rule},
        "prerequisites": [
            {"condition": "Registration was suspended", "policy_evidence": {"source": "P", "quote": "registration was suspended"},
             "state": "established", "scenario_quote": "My registration was suspended.", "required_truth": True},
            {"condition": "Taken off the register", "policy_evidence": {"source": "P", "quote": "not taken off the register"},
             "state": "contradicted", "scenario_quote": "I stayed on the register.", "required_truth": False},
        ],
        "reason": "Both conditions for the claimed entitlement hold.",
        "question_polarity": {
            "question": inputs["question"], "target_action": None, "yes_commitment": "I qualify for compensation",
            "rationale_conclusion": "yes", "rationale_quote": "You qualify for compensation", "route_conclusion": "yes",
        },
        "preserves_guidance": True,
    }
    return inputs, baseline, proposal, vote


def receipts(inputs, baseline, proposal, vote, other=None):
    pin = digest(canonical(review_request(inputs, baseline, proposal)))
    return (
        Capture("reader1", pin, canonical(vote), "gpt-6-luna"),
        Capture("reader2", pin, canonical(vote if other is None else other), "gpt-6-luna"),
    )


def test_admits_established_exact_outcome_with_signed_conditions(compensation):
    inputs, baseline, proposal, vote = compensation
    result = admit(inputs, baseline, proposal, receipts(*compensation))
    assert result["selected"] == proposal
    assert result["outcome_check"]["status"] == "admitted"


@pytest.mark.parametrize("required_truth", [True, False])
def test_missing_suspension_fact_cannot_be_implied_by_successful_appeal(compensation, required_truth):
    inputs, baseline, proposal, vote = compensation
    inputs["scenario"] = "I won the appeal. I stayed on the register."
    reported = deepcopy(vote)
    vote["prerequisites"][0].update(state="unreported", scenario_quote=None, required_truth=required_truth)
    reviews = receipts(inputs, baseline, proposal, vote, reported)
    result = admit(inputs, baseline, proposal, reviews)
    assert result["selected"] == baseline
    assert result["proposed"] == proposal
    first, second = result["outcome_check"]["reviews"]
    assert "unestablished_prerequisite" in first["blockers"]
    assert "unbound_prerequisite_fact" in second["blockers"]


@pytest.mark.parametrize(("change", "blocker"), [
    ({"route_conclusion": "unresolved"}, "requested_outcome_unproven"),
    ({"rationale_conclusion": "no"}, "question_polarity_conflict"),
    ({"question": "Can I file an appeal?"}, "unbound_original_question"),
    ({"rationale_quote": "I can file an appeal."}, "unbound_primary_rationale"),
])
def test_retains_baseline_when_one_review_fails_whole_answer_check(compensation, change, blocker):
    inputs, baseline, proposal, vote = compensation
    other = deepcopy(vote)
    other["question_polarity"].update(change)
    result = admit(inputs, baseline, proposal, receipts(inputs, baseline, proposal, vote, other))
    assert result["selected"] == baseline
    assert blocker in result["outcome_check"]["reviews"][1]["blockers"]


def test_requires_distinct_reviews_of_exact_request_and_leaves_current_binaries_alone(compensation):
    inputs, baseline, proposal, _ = compensation
    first, second = receipts(*compensation)
    assert admit(inputs, baseline, proposal, [first, first])["selected"] == baseline
    assert admit(inputs, baseline, proposal, [first])["selected"] == baseline
    rewritten = proposal | {"rationale": proposal["rationale"] + " Later decisions still matter."}
    assert admit(inputs, baseline, rewritten, [first, second])["selected"] == baseline
    definite = baseline | {"answer": "no"}
    assert admit(inputs, definite, proposal, [])["selected"] == definite


def test_rejects_conflicting_duplicates_in_review(compensation):
    inputs, baseline, proposal, _ = compensation
    first, second = receipts(*compensation)
    raw = second.response.replace(
        b'"preserves_guidance":true', b'"preserves_guidance":false,"preserves_guidance":true'
    )
    malformed = Capture(second.session_id, second.request_sha256, raw, second.model)
    result = admit(inputs, baseline, proposal, [first, malformed])
    assert result["selected"] == baseline
    assert result["outcome_check"]["reviews"][1]["blockers"] == ["invalid_review"]
