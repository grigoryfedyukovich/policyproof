"""Direct observations can settle a reported-fact question in V6."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_review import cite, raw


def request(*, answer="yes", protocol=qa.PREDICTION_PROTOCOL_V6, question=None):
    scenario = (
        "Staff issued my temporary pass."
        if answer == "yes"
        else "Staff confirmed that no temporary pass has been issued to me."
    )
    return qa.prepare_prediction(
        {
            "id": "issued-pass",
            "question": question or "Has staff issued my temporary pass on the reported facts?",
            "policy_text": "A visitor with an issued temporary pass may enter the store room.",
            "scenario": scenario,
        },
        protocol=protocol,
    )


def reply(req, *, answer="yes"):
    observed = req["public"]["scenario"]
    return {
        "answer": answer,
        "reported_fact_quote": observed,
        "interpretation": {
            "yes_means": "Staff issued my temporary pass.",
            "mode": "fact",
            "scope": "The reported issuance of this pass.",
        },
        "grounds": [
            {"kind": "observed_fact", "claim": observed, "evidence_ids": [cite(req, "scenario")]},
        ],
        "decisive_ground_indices": [0],
        "rationale": "The answer follows directly from the reported issuance status.",
    }


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_binary_fact_uses_only_the_decisive_scenario_citation(answer):
    req = request(answer=answer)
    body = reply(req, answer=answer)
    Draft202012Validator(req["response_schema"]).validate(body)
    encoded = raw(body)
    pred = qa.validate_prediction(req, encoded)
    assert pred["status"] == "valid", pred
    assert bytes.fromhex(pred["raw_hex"]) == encoded
    assert qa.reduce_answers(req, pred)["direct_prediction"] == answer


@pytest.mark.parametrize(
    "defect", ["fabricated_quote", "question_only", "nondecisive_quote", "no_quote"]
)
def test_fact_needs_verbatim_directly_cited_evidence(defect):
    req = request()
    body = reply(req)
    if defect == "fabricated_quote":
        body["reported_fact_quote"] = "Staff sent my pass to me yesterday."
    elif defect == "question_only":
        body["reported_fact_quote"] = req["public"]["question"]
        body["grounds"][0]["evidence_ids"] = [cite(req, "question")]
    elif defect == "nondecisive_quote":
        body["grounds"].append(
            {
                "kind": "inference",
                "claim": "The pass must have been issued.",
                "evidence_ids": [cite(req, "scenario")],
            }
        )
        body["decisive_ground_indices"] = [1]
    else:
        body.pop("reported_fact_quote")
    assert qa.validate_prediction(req, raw(body))["status"] == "invalid"


def test_policy_permission_still_requires_a_decisive_source_rule():
    req = request(question="May I now enter the store room?")
    body = reply(req)
    body["interpretation"].update(
        yes_means="I may enter the store room with my issued temporary pass.",
        mode="permission",
        scope="Current permission to enter the store room.",
    )
    assert qa.validate_prediction(req, raw(body))["status"] == "invalid"
    body.pop("reported_fact_quote")
    assert qa.validate_prediction(req, raw(body))["status"] == "invalid"
    body["grounds"].append(
        {
            "kind": "source_rule",
            "claim": req["public"]["policy_text"],
            "evidence_ids": [cite(req, "policy_text")],
        }
    )
    body["decisive_ground_indices"].append(1)
    assert qa.validate_prediction(req, raw(body))["status"] == "valid"


def test_legacy_fact_replay_still_requires_a_source_rule():
    req = request(protocol=qa.PREDICTION_PROTOCOL_V5)
    body = reply(req)
    body.pop("reported_fact_quote")
    pred = qa.validate_prediction(req, raw(body))
    assert pred["status"] == "invalid"
    assert "decisive cited source rule" in pred["error"]
