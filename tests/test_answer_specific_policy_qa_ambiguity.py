"""Provider-free controls for the opt-in policy-QA challenge V2."""

import copy

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_v1 import challenge, finding, gap, prediction
from tests.test_answer_specific_review import PUBLIC, cite, raw


@pytest.fixture
def permit():
    req = qa.prepare_prediction(
        {
            "id": "permit",
            "question": "Is there any way to get the permit within five days?",
            "scenario": "I need a permit in five days. My location is unreported.",
            "policy_text": (
                "The express route can issue permits in two days. "
                "Express applicants must be in the UK."
            ),
        },
        protocol=qa.PREDICTION_PROTOCOL,
    )
    body = {
        "answer": "yes",
        "interpretation": {
            "yes_means": "There is an express route for a qualifying applicant.",
            "mode": "available_route",
            "scope": "The existence of an express route.",
            "evidence_ids": [cite(req, "question")],
        },
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "Express permits can be issued in two days.",
                "evidence_ids": [cite(req, "policy_text")],
            }
        ],
        "decisive_ground_indices": [0],
        "rationale": "Two days is within the five-day period.",
    }
    parent = qa.validate_prediction(req, raw(body))
    assert parent["status"] == "valid", parent
    return req, parent


def ambiguity(req, parent):
    body = challenge(req, parent)
    context = [cite(req, "question"), cite(req, "scenario")]
    body["findings"] = [
        finding(
            req,
            kind="target_ambiguity",
            affected_component_ids=["target"],
            question_excerpt="any way to get the permit within five days",
            interpretations=[
                {
                    "answer": "yes",
                    "proposition": "A qualifying applicant has a route within five days.",
                    "derivation": "The express route can issue permits within two days.",
                    "reason": "'Any way' can ask whether such a route exists.",
                    "policy_evidence_ids": [cite(req, "policy_text")],
                    "context_evidence_ids": context.copy(),
                },
                {
                    "answer": "unresolved",
                    "proposition": "This applicant can obtain a permit within five days.",
                    "derivation": "The applicant's location is unreported.",
                    "reason": "The reported deadline can make the question applicant-specific.",
                    "missing_prerequisite": "The applicant is in the UK.",
                    "prerequisite_effect": "The express route is available only in the UK.",
                    "policy_evidence_ids": [
                        row["citation_id"]
                        for row in req["citation_catalog"]
                        if row["source"] == "policy_text" and "must be in the UK" in row["quote"]
                    ],
                    "context_evidence_ids": context.copy(),
                },
            ],
        )
    ]
    body["target_scope"].update(status="unresolved", finding_ids=["f000"])
    body["decision"] = "abstain"
    return body


def v2_request(req, parent):
    return qa.prepare_challenge(req, parent, protocol=qa.CHALLENGE_PROTOCOL_V2)


def resolve_binary(reading, answer):
    reading.pop("missing_prerequisite")
    reading.pop("prerequisite_effect")
    reading["answer"] = answer


@pytest.mark.parametrize("answers", [("yes", "unresolved"), ("unresolved", "no"), ("no", "yes")])
def test_distinct_outcomes_abstain_without_replacing_parent(permit, answers):
    req, parent = permit
    cr = v2_request(req, parent)
    body = ambiguity(req, parent)
    readings = body["findings"][0]["interpretations"]
    if answers == ("unresolved", "no"):
        readings[0]["answer"] = "no"
        readings.reverse()
    elif answers == ("no", "yes"):
        resolve_binary(readings[1], "no")
        readings.reverse()
    assert tuple(reading["answer"] for reading in readings) == answers
    Draft202012Validator.check_schema(cr["response_schema"])
    Draft202012Validator(cr["response_schema"]).validate(body)
    result = qa.validate_challenge(req, parent, cr, raw(body))
    assert result["status"] == "valid", result
    assert result["protocol"] == qa.CHALLENGE_PROTOCOL_V2
    assert result["blockers"] == ["f000"]
    outcome = qa.reduce_answers(req, parent, result)
    assert outcome["direct_prediction"] == "yes"
    assert outcome["challenged_prediction"] == "abstain"
    assert outcome["reason"] == "answer_defect" and not outcome["operational_failure"]


@pytest.mark.parametrize(
    "defect",
    [
        "same_yes",
        "same_no",
        "same_unresolved",
        "missing_prerequisite",
        "blank_effect",
        "prerequisite_on_binary",
        "foreign_policy",
        "duplicate_context",
    ],
)
def test_schema_and_runtime_reject_malformed_readings(permit, defect):
    req, parent = permit
    cr = v2_request(req, parent)
    body = ambiguity(req, parent)
    readings = body["findings"][0]["interpretations"]
    definite, unresolved = readings
    if defect in {"same_yes", "same_no"}:
        answer = defect.removeprefix("same_")
        definite["answer"] = answer
        resolve_binary(unresolved, answer)
    elif defect == "same_unresolved":
        readings[0] = {**unresolved, "proposition": definite["proposition"]}
    elif defect == "missing_prerequisite":
        unresolved.pop("missing_prerequisite")
    elif defect == "blank_effect":
        unresolved["prerequisite_effect"] = " \t"
    elif defect == "prerequisite_on_binary":
        unresolved["answer"] = "no"
    elif defect == "foreign_policy":
        unresolved["policy_evidence_ids"] = [cite(req, "scenario")]
    else:
        unresolved["context_evidence_ids"].append(cite(req, "question"))
    assert not Draft202012Validator(cr["response_schema"]).is_valid(body)
    assert qa.validate_challenge(req, parent, cr, raw(body))["status"] == "invalid"


@pytest.mark.parametrize("defect", ["excerpt", "no_question_cite", "circular", "same_reading"])
def test_runtime_checks_question_grounding_and_distinct_readings(permit, defect):
    req, parent = permit
    body = ambiguity(req, parent)
    issue = body["findings"][0]
    definite, unresolved = issue["interpretations"]
    if defect == "excerpt":
        issue["question_excerpt"] = "Am I eligible to apply?"
    elif defect == "no_question_cite":
        unresolved["context_evidence_ids"] = [cite(req, "scenario")]
    elif defect == "circular":
        unresolved["missing_prerequisite"] = unresolved["proposition"]
    else:
        unresolved["proposition"] = definite["proposition"].upper().rstrip(".")
    result = qa.validate_challenge(req, parent, v2_request(req, parent), raw(body))
    assert result["status"] == "invalid"
    assert qa.reduce_answers(req, parent, result)["operational_failure"]


def test_v2_contract_remains_bound_to_its_request_and_frozen_prediction(permit):
    req, parent = permit
    body = ambiguity(req, parent)
    v1 = qa.prepare_challenge(req, parent)
    v2 = v2_request(req, parent)
    assert v1["protocol"] == qa.CHALLENGE_PROTOCOL
    assert v1["request_sha256"] != v2["request_sha256"]
    assert qa.validate_challenge(req, parent, v1, raw(body))["status"] == "invalid"
    result = qa.validate_challenge(req, parent, v2, raw(body))
    with pytest.raises(ValueError, match="result changed"):
        qa.reduce_answers(req, parent, {**result, "protocol": qa.CHALLENGE_PROTOCOL})
    forged = {**v2, "response_schema": copy.deepcopy(v1["response_schema"])}
    with pytest.raises(ValueError, match="binding changed"):
        qa.validate_challenge(req, parent, forged, raw(body))


def test_v2_preserves_explicit_targets_and_same_target_fact_gate():
    req = qa.prepare_prediction(PUBLIC, protocol=qa.PREDICTION_PROTOCOL)
    parent = prediction(req)
    body = challenge(req, parent)
    result = qa.validate_challenge(req, parent, v2_request(req, parent), raw(body))
    assert qa.reduce_answers(req, parent, result)["challenged_prediction"] == "yes"

    req = qa.prepare_prediction(
        {**PUBLIC, "scenario": "I am a member."}, protocol=qa.PREDICTION_PROTOCOL
    )
    parent = prediction(req)
    body = challenge(req, parent)
    case_gap = gap(req)
    body.update(findings=[case_gap], decision="abstain")
    cr = v2_request(req, parent)
    result = qa.validate_challenge(req, parent, cr, raw(body))
    assert result["status"] == "valid"
    assert qa.reduce_answers(req, parent, result)["challenged_prediction"] == "abstain"

    case_gap["completions"][1]["answer"] = "no"
    assert qa.validate_challenge(req, parent, cr, raw(body))["status"] == "invalid"
