from copy import deepcopy

import pytest

from bench.portfolio_corpus_checks import Capture
from bench.portfolio_outcome_check import admit, collect_reviews, review_request
from bench.portfolio_question_facts import question_facts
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


def test_passage_reviews_use_the_proposed_rationale_and_resolve_signed_facts(compensation):
    inputs, baseline, proposal, original_vote = compensation
    request = review_request(inputs, baseline, proposal, use_passage_ids=True)
    assert request["inputs"]["proposed_rationale"] == {"r1": proposal["rationale"]}
    assert request["inputs"]["original_guidance_for_preservation_only"]["rationale"] == baseline["rationale"]
    pin = digest(canonical(request))
    vote = {
        **{key: original_vote[key] for key in ("coherence", "scope", "coverage", "reason", "preserves_guidance")},
        "target_proposition": "I qualify for compensation",
        "rationale_id": "r1",
        "rationale_conclusion": "yes",
        "outcome_conclusion": "yes",
        "governing_rule": {"first": "p0001"},
        "prerequisites": [
            {"condition": "Registration was suspended", "policy_evidence": {"first": "p0001"},
             "state": "established", "scenario_quote": {"first": "s0002"}, "required_truth": True},
            {"condition": "Taken off the register", "policy_evidence": {"first": "p0001"},
             "state": "contradicted", "scenario_quote": {"first": "s0003"}, "required_truth": False},
        ],
    }
    first = Capture("reader1", pin, canonical(vote), "gpt-6-luna")
    second = Capture("reader2", pin, canonical(vote), "gpt-6-luna")
    result = admit(inputs, baseline, proposal, [first, second], use_passage_ids=True)
    assert result["selected"] == proposal
    assert result["outcome_check"]["reviews"][0]["assessment"]["question_polarity"]["rationale_quote"] == proposal["rationale"]
    bad = Capture("reader2", pin, canonical(vote | {"rationale_id": "original"}), "gpt-6-luna")
    result = admit(inputs, baseline, proposal, [first, bad], use_passage_ids=True)
    assert result["selected"] == baseline
    assert result["outcome_check"]["reviews"][1]["blockers"] == ["invalid_review"]


def test_collector_distinguishes_malformed_missing_and_absent_packets(compensation):
    inputs, baseline, proposal, _ = compensation
    pin = digest(canonical(review_request(inputs, baseline, proposal)))
    reply = b'CASE ' + pin.encode() + b' {"scope":"applicable","scope":"different"}\n'
    malformed = collect_reviews([pin], reply, session_id="r1", model="gpt-6-luna")
    missing = collect_reviews([pin], b"", session_id="r2", model="gpt-6-luna")
    absent = collect_reviews([pin], None, session_id="r3", model="gpt-6-luna")
    result = admit(inputs, baseline, proposal, [malformed[pin], missing[pin]])
    checks = result["outcome_check"]["reviews"]
    assert checks[0]["blockers"] == ["review_frame_invalid"]
    assert checks[1]["blockers"] == ["review_frame_missing"]
    assert checks[0]["packet_reply_sha256"] == digest(reply)
    assert absent[pin].record_status == "capture_failed"


def test_collector_reports_surplus_brace_repair_and_keeps_semantic_checks(compensation):
    inputs, baseline, proposal, _ = compensation
    pin = digest(canonical(review_request(inputs, baseline, proposal)))
    reply = b'CASE ' + pin.encode() + b' {"scope":"applicable"}}\n'
    repaired = collect_reviews([pin], reply, session_id="r1", model="gpt-6-luna",
                               allow_surplus_final_brace=True)[pin]
    assert repaired.response == b'{"scope":"applicable"}'
    assert repaired.packet_reply_sha256 == digest(reply)
    result = admit(inputs, baseline, proposal, [repaired, None])
    check = result["outcome_check"]["reviews"][0]
    assert check["framing_repair"] == "surplus_final_brace"
    assert check["blockers"] == ["invalid_review"]
    assert result["selected"] == baseline


@pytest.mark.parametrize("question", [
    "Were we dormant?",
    "If we were dormant, do we have to file tax returns?",
    "Do we have to file tax returns for the period when we may have been dormant?",
    "Do we have to file tax returns for the period we were not dormant?",
    "Do we have to file tax returns or request an exemption for the period we were dormant?",
])
def test_temporal_scope_leaves_queried_or_qualified_facts_out(question):
    assert question_facts(question, include_temporal_scope=True) == {}


@pytest.fixture
def dormant_period():
    question = "Do we have to file tax returns for the period we were dormant?"
    inputs = {
        "question": question, "scenario": "We registered after the accounting reference date.",
        "policy": "If you register after the accounting reference date, file a return for the dormant period.",
        "policy_id": "P", "evidence": [],
    }
    baseline = {"answer": "abstain", "rationale": "Check your registration date."}
    proposal = {"answer": "yes", "rationale": "You were registered after the reference date and must file."}
    vote = {
        "coherence": "coherent", "scope": "applicable", "coverage": "complete",
        "governing_rule": {"first": "p0001"},
        "target_proposition": "A return is required for the dormant period.",
        "rationale_conclusion": "yes", "outcome_conclusion": "yes", "rationale_id": "r1",
        "preserves_guidance": True, "reason": "The scenario establishes the filing branch for the period described.",
        "prerequisites": [
            {"condition": "we were dormant", "state": "established", "policy_evidence": {"first": "p0001"},
             "scenario_quote": None, "required_truth": True, "question_fact_id": "q0001"},
            {"condition": "Registered after the accounting reference date", "state": "established",
             "policy_evidence": {"first": "p0001"}, "scenario_quote": {"first": "s0001"}, "required_truth": True},
        ],
    }
    return inputs, baseline, proposal, vote


def _question_review(inputs, baseline, proposal, vote):
    pin = digest(canonical(review_request(inputs, baseline, proposal, use_question_facts=True)))
    captures = [Capture(reader, pin, canonical(vote), "gpt-6-luna") for reader in ("reader1", "reader2")]
    return admit(inputs, baseline, proposal, captures, use_question_facts=True)


def test_an_explicit_temporal_scope_binds_separately_from_the_filing_duty(dormant_period):
    inputs, baseline, proposal, _ = dormant_period
    assert question_facts(inputs["question"]) == {}
    request = review_request(inputs, baseline, proposal, use_question_facts=True)
    assert request["inputs"]["question_premises"] == {
        "q0001": {"condition": "we were dormant", "quote": "we were dormant", "scope": "period_as_described"}
    }
    result = _question_review(*dormant_period)
    assert result["selected"] == proposal
    assessment = result["outcome_check"]["reviews"][0]["assessment"]
    assert assessment["prerequisites"][0]["question_evidence"]["source"] == "Q"
    assert assessment["prerequisites"][1]["question_evidence"] is None
    assert assessment["question_polarity"]["route_conclusion"] == "required"


@pytest.mark.parametrize("change", [
    {"condition": "A return is required for the dormant period."},
    {"question_fact_id": "q0002"},
    {"scenario_quote": {"first": "s0001"}},
    {"state": "unreported"},
])
def test_question_premise_cannot_establish_a_different_fact(dormant_period, change):
    inputs, baseline, proposal, vote = dormant_period
    vote["prerequisites"][0].update(change)
    result = _question_review(inputs, baseline, proposal, vote)
    assert result["selected"] == baseline
    assert result["outcome_check"]["reviews"][0]["blockers"] == ["invalid_review"]


def test_negative_requirement_is_not_satisfied_by_an_affirmed_question_fact(dormant_period):
    inputs, baseline, proposal, vote = dormant_period
    vote["prerequisites"][0]["required_truth"] = False
    result = _question_review(inputs, baseline, proposal, vote)
    assert result["selected"] == baseline
    assert "unestablished_prerequisite" in result["outcome_check"]["reviews"][0]["blockers"]


def _guidance_review(inputs, baseline, proposal, vote):
    request = review_request(inputs, baseline, proposal, require_guidance_evidence=True)
    pin = digest(canonical(request))
    captures = [Capture(reader, pin, canonical(vote), "gpt-6-luna") for reader in ("reader1", "reader2")]
    return request, admit(inputs, baseline, proposal, captures, require_guidance_evidence=True)


def test_bare_uncertainty_has_no_guidance_to_lose(dormant_period):
    inputs, _, proposal, vote = dormant_period
    baseline = {"answer": "abstain", "rationale": "The filing requirement is uncertain."}
    del vote["preserves_guidance"]
    vote["lost_guidance"] = None
    request, result = _guidance_review(inputs, baseline, proposal, vote)
    assert request["inputs"]["original_guidance_for_preservation_only"] == {}
    assert result["selected"] == proposal
    assert result["outcome_check"]["reviews"][0]["assessment"]["lost_guidance"] is None


@pytest.mark.parametrize(("baseline_id", "policy_id", "blocker"), [
    ("b1", "p0002", "relevant_guidance_lost"),
    ("b2", "p0002", "invalid_review"),
    ("b1", "s0001", "invalid_review"),
])
def test_loss_veto_must_bind_actual_guidance_and_a_policy_passage(
    dormant_period, baseline_id, policy_id, blocker
):
    inputs, _, proposal, vote = dormant_period
    deadline = "Submit the dormant return within 30 days of the notice."
    inputs["policy"] += " " + deadline
    baseline = {"answer": "abstain", "rationale": "The filing requirement is uncertain.", "conditions": [deadline]}
    del vote["preserves_guidance"]
    vote["lost_guidance"] = {
        "baseline_id": baseline_id, "policy_evidence": {"first": policy_id},
        "reason": "The deadline remains applicable to the dormant return and the proposal omits it.",
    }
    request, result = _guidance_review(inputs, baseline, proposal, vote)
    assert request["inputs"]["original_guidance_for_preservation_only"] == {"b1": deadline}
    assert result["selected"] == baseline
    review = result["outcome_check"]["reviews"][0]
    assert review["blockers"] == [blocker]
    if blocker == "relevant_guidance_lost":
        assert review["assessment"]["lost_guidance"]["baseline_quote"] == deadline
        assert review["assessment"]["lost_guidance"]["policy_evidence"] == {"source": "P", "quote": deadline}
