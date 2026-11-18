"""Controls for unresolved, source-stated exceptions in direct QA."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_v1 import challenge
from tests.test_answer_specific_review import cite, raw

LAB_RULE = "Students may use the lab by default. Access is prohibited if a suspension is active."
SUSPENSION_CLAUSE = "Access is prohibited if a suspension is active."
APPROVAL_CLAUSE = "Exception: an approved staff sponsor can authorize student access."


def request(*, policy=LAB_RULE, scenario=None, question=None, protocol=qa.PREDICTION_PROTOCOL_V3):
    return qa.prepare_prediction(
        {
            "id": "lab-access",
            "policy_text": policy,
            "scenario": scenario or "I am a student. My suspension status is unreported.",
            "question": question or "Do I have permission to use the lab on the reported facts?",
        },
        protocol=protocol,
    )


def response(req, *, answer="yes", clause=None):
    policy = cite(req, "policy_text")
    scenario = cite(req, "scenario")
    uncertainty = {
        "kind": "missing_fact",
        "description": (
            "An active suspension would prohibit use, but its status is not reported."
            if clause != APPROVAL_CLAUSE
            else "An approved sponsor could authorize use, but approval is not reported."
        ),
        "affected_ground_indices": [0],
        "evidence_ids": [policy, scenario],
    }
    if clause is not None:
        uncertainty["unresolved_exception_clause"] = clause
    return {
        "answer": answer,
        "interpretation": {
            "yes_means": "I have permission to use the lab on the reported facts.",
            "mode": "permission",
            "scope": "Actual permission for the student on the reported facts.",
        },
        "grounds": [
            {
                "kind": "source_rule",
                "claim": req["public"]["policy_text"],
                "evidence_ids": [policy],
            },
        ],
        "decisive_ground_indices": [0],
        "rationale": uncertainty["description"],
        "uncertainties": [uncertainty],
    }


@pytest.mark.parametrize(
    ("answer", "policy", "clause"),
    [
        ("yes", LAB_RULE, SUSPENSION_CLAUSE),
        ("no", "Students are barred from the lab. " + APPROVAL_CLAUSE, APPROVAL_CLAUSE),
        ("abstain", LAB_RULE, SUSPENSION_CLAUSE),
    ],
)
def test_unresolved_exception_yields_semantic_abstention(answer, policy, clause):
    req = request(
        policy=policy,
        scenario=(
            "I am a student. I haven't said whether a staff sponsor authorized my use."
            if answer == "no"
            else None
        ),
    )
    body = response(req, answer=answer, clause=clause)
    Draft202012Validator(req["response_schema"]).validate(body)
    encoded = raw(body)
    result = qa.validate_prediction(req, encoded)
    assert result["status"] == "valid", result
    assert result["submitted_answer"] == answer
    assert result["exception_blockers"] == ["u000"]
    assert result["proposal"]["answer"] == "abstain"
    assert bytes.fromhex(result["raw_hex"]) == encoded
    outcome = qa.reduce_answers(req, result)
    assert outcome["direct_prediction"] == "abstain"
    assert outcome["reason"] == "unresolved_material_exception"
    assert not outcome["direct_operational_failure"]
    assert not outcome["operational_failure"]
    with pytest.raises(ValueError, match="valid frozen binary"):
        qa.prepare_challenge(req, result)
    forged = {**result, "exception_blockers": []}
    with pytest.raises(ValueError, match="result changed"):
        qa.reduce_answers(req, forged)


def test_route_question_retains_yes_with_unresolved_applicant_eligibility():
    req = request(question="Does the policy provide a route to lab use for a qualifying student?")
    body = response(req)
    body["interpretation"].update(
        yes_means="The policy provides a route to lab use for a qualifying student.",
        mode="available_route",
        scope="Existence of a route for a qualifying student.",
    )
    body["rationale"] = "The source provides a route for students with no active suspension."
    Draft202012Validator(req["response_schema"]).validate(body)
    result = qa.validate_prediction(req, raw(body))
    assert result["status"] == "valid"
    assert "exception_blockers" not in result
    assert qa.reduce_answers(req, result)["direct_prediction"] == "yes"
    review = qa.prepare_challenge(req, result, protocol=qa.CHALLENGE_PROTOCOL_V2)
    checked = qa.validate_challenge(req, result, review, raw(challenge(req, result)))
    assert qa.reduce_answers(req, result, checked)["challenged_prediction"] == "yes"


@pytest.mark.parametrize(
    ("scenario", "answer"),
    [
        ("I am a student and I have no active suspension.", "yes"),
        ("I am a student and I am currently suspended.", "no"),
    ],
)
def test_resolved_trigger_preserves_supported_answer(scenario, answer):
    req = request(scenario=scenario)
    body = response(req, answer=answer)
    body["uncertainties"] = []
    body["grounds"].append(
        {"kind": "observed_fact", "claim": scenario, "evidence_ids": [cite(req, "scenario")]}
    )
    body["decisive_ground_indices"] = [0, 1]
    body["rationale"] = "The stated suspension status determines whether the prohibition applies."
    result = qa.validate_prediction(req, raw(body))
    assert result["status"] == "valid"
    assert qa.reduce_answers(req, result)["direct_prediction"] == answer


@pytest.mark.parametrize(
    ("defect", "message"),
    [
        ("unquoted", "must quote a cited policy clause"),
        ("policy_missing", "must quote a cited policy clause"),
        ("context_missing", "needs a question or scenario citation"),
        ("other_uncertainty", "must identify a missing trigger fact"),
    ],
)
def test_malformed_exception_remains_a_contract_failure(defect, message):
    req = request()
    body = response(req, clause=SUSPENSION_CLAUSE)
    item = body["uncertainties"][0]
    if defect == "unquoted":
        item["unresolved_exception_clause"] = "Access is prohibited after 5pm."
    elif defect == "policy_missing":
        item["evidence_ids"] = [cite(req, "scenario")]
    elif defect == "context_missing":
        item["evidence_ids"] = [cite(req, "policy_text")]
    else:
        item["kind"] = "rule_meaning"
        assert not Draft202012Validator(req["response_schema"]).is_valid(body)
    result = qa.validate_prediction(req, raw(body))
    assert result["status"] == "invalid"
    assert message in result["error"]
    assert qa.reduce_answers(req, result)["direct_operational_failure"]


def test_unmarked_abstention_requires_no_exception_metadata():
    req = request()
    body = response(req, answer="abstain")
    Draft202012Validator(req["response_schema"]).validate(body)
    result = qa.validate_prediction(req, raw(body))
    assert result["status"] == "valid"
    assert qa.reduce_answers(req, result)["reason"] == "initial_abstain"


def test_older_prediction_contract_rejects_new_exception_marker():
    req = request(protocol=qa.PREDICTION_PROTOCOL)
    ordinary = response(req)
    assert qa.validate_prediction(req, raw(ordinary))["status"] == "valid"
    marked = response(req, clause=SUSPENSION_CLAUSE)
    assert qa.validate_prediction(req, raw(marked))["status"] == "invalid"


QUOTE_BLOCKS = (
    "Access is prohibited during either of these periods:",
    "an active suspension",
    "a pending safety investigation",
)
MULTILINE_EXCEPTION = "\n".join(QUOTE_BLOCKS)


@pytest.mark.parametrize(
    ("protocol", "variation", "expected"),
    [
        (qa.PREDICTION_PROTOCOL_V5, "exact", "valid"),
        (qa.PREDICTION_PROTOCOL_V6, "exact", "valid"),
        (qa.PREDICTION_PROTOCOL_V5, "single_block", "valid"),
        (qa.PREDICTION_PROTOCOL_V5, "missing_citation", "invalid"),
        (qa.PREDICTION_PROTOCOL_V5, "skipped_text", "invalid"),
        (qa.PREDICTION_PROTOCOL_V5, "reordered_text", "invalid"),
        (qa.PREDICTION_PROTOCOL_V5, "altered_whitespace", "invalid"),
        (qa.PREDICTION_PROTOCOL_V4, "exact", "invalid"),
    ],
)
def test_exception_quote_spanning_citations(protocol, variation, expected):
    req = request(
        protocol=protocol,
        policy="Students may use the lab by default.\n" + MULTILINE_EXCEPTION,
    )
    by_quote = {c["quote"]: c["citation_id"] for c in req["citation_catalog"]}
    body = response(req, answer="abstain", clause=MULTILINE_EXCEPTION)
    item = body["uncertainties"][0]
    item["evidence_ids"] = [cite(req, "scenario"), *(by_quote[q] for q in QUOTE_BLOCKS)]
    if variation == "single_block":
        item["unresolved_exception_clause"] = QUOTE_BLOCKS[1]
    elif variation == "missing_citation":
        item["evidence_ids"].remove(by_quote[QUOTE_BLOCKS[1]])
    elif variation == "skipped_text":
        item["unresolved_exception_clause"] = "\n".join(QUOTE_BLOCKS[::2])
    elif variation == "reordered_text":
        item["unresolved_exception_clause"] = "\n".join(reversed(QUOTE_BLOCKS))
    elif variation == "altered_whitespace":
        item["unresolved_exception_clause"] = " ".join(QUOTE_BLOCKS)
    result = qa.validate_prediction(req, raw(body))
    assert result["status"] == expected, result
    if expected == "valid":
        assert qa.reduce_answers(req, result)["reason"] == "unresolved_material_exception"
    else:
        assert "must quote a cited policy clause" in result["error"]
