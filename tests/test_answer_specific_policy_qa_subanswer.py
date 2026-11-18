"""Controls for attaching a settled subanswer to an unresolved full question."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_review import cite, raw

FIRST_OFFER = "You may sell if your landlord does not agree to buy within eight weeks."
RESTRICTION = "For a rural home the landlord may impose a buyer restriction on resale."
PUBLIC = {
    "id": "resale",
    "policy_text": f"{FIRST_OFFER}\n\n{RESTRICTION}",
    "scenario": "I offered the home to the landlord three months ago. They declined. I have not reported whether a rural buyer restriction applies.",
    "question": "May I now sell the home to anyone I choose?",
}


@pytest.fixture
def request_v4():
    return qa.prepare_prediction(PUBLIC, protocol=qa.PREDICTION_PROTOCOL_V4)


def policy_id(request, quote):
    return next(c["citation_id"] for c in request["citation_catalog"] if quote in c["quote"])


def response(request, *, answer="abstain", subanswer="yes"):
    offer = policy_id(request, FIRST_OFFER)
    restriction = policy_id(request, RESTRICTION)
    case = cite(request, "scenario")
    return {
        "answer": answer,
        "interpretation": {
            "yes_means": "I may now sell the home to anyone I choose.",
            "mode": "permission",
            "scope": "My current resale and ability to choose any buyer.",
        },
        "grounds": [
            {"kind": "source_rule", "claim": FIRST_OFFER, "evidence_ids": [offer]},
            {
                "kind": "observed_fact",
                "claim": "The landlord refused the offer made three months ago.",
                "evidence_ids": [case],
            },
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "The first-offer period has passed, and the rural buyer restriction is unresolved.",
        "uncertainties": [
            {
                "kind": "missing_fact",
                "description": "The landlord may restrict buyers for a rural home. The case leaves applicability unresolved.",
                "evidence_ids": [restriction, case],
                "unresolved_exception_clause": RESTRICTION,
            }
        ],
        "settled_subanswer": {
            "yes_means": (
                "I have fulfilled the landlord first-offer waiting requirement."
                if subanswer == "yes"
                else "I still have to wait for the eight-week first-offer period to end."
            ),
            "answer": subanswer,
            "reason": "Three months have passed since the reported offer and the landlord declined.",
            "policy_evidence_ids": [offer],
            "context_evidence_ids": [case],
        },
    }


@pytest.mark.parametrize(
    ("answer", "subanswer"), [("abstain", "yes"), ("abstain", "no"), ("yes", "yes")]
)
def test_subanswer_survives_full_question_abstention(request_v4, answer, subanswer):
    body = response(request_v4, answer=answer, subanswer=subanswer)
    Draft202012Validator(request_v4["response_schema"]).validate(body)
    encoded = raw(body)
    pred = qa.validate_prediction(request_v4, encoded)
    assert pred["status"] == "valid", pred
    assert pred["proposal"]["answer"] == "abstain"
    assert pred["proposal"]["settled_subanswer"] == body["settled_subanswer"]
    assert bytes.fromhex(pred["raw_hex"]) == encoded
    outcome = qa.reduce_answers(request_v4, pred)
    assert outcome["settled_subanswer"] == body["settled_subanswer"]
    assert outcome["direct_prediction"] == outcome["challenged_prediction"] == "abstain"
    assert not outcome["operational_failure"] and not outcome["direct_operational_failure"]
    assert outcome["publication_authority"] == "none"
    with pytest.raises(ValueError, match="valid frozen binary"):
        qa.prepare_challenge(request_v4, pred)


def test_subanswer_stays_out_of_whole_question_scoring(request_v4):
    body = response(request_v4)
    body["uncertainties"][0].pop("unresolved_exception_clause")
    pred = qa.validate_prediction(request_v4, raw(body))
    assert pred["status"] == "valid"
    outcome = qa.reduce_answers(request_v4, pred)
    assert (
        outcome["reason"] == "initial_abstain" and outcome["settled_subanswer"]["answer"] == "yes"
    )
    rows = [{"case_id": "resale", "label": "yes", "outcome": outcome}]
    scores = qa.score_comparison(rows, expected_case_ids=("resale",), collection_closed=True)
    assert scores["counts"] == {"direct": {"abstain": 1}, "challenged": {"abstain": 1}}
    rows[0].update(label="abstain", must_abstain_control=True)
    scores = qa.score_comparison(rows, expected_case_ids=("resale",), collection_closed=True)
    assert scores["must_abstain_control_releases"] == 0


def test_subanswer_is_optional(request_v4):
    body = response(request_v4)
    body.pop("settled_subanswer")
    Draft202012Validator(request_v4["response_schema"]).validate(body)
    pred = qa.validate_prediction(request_v4, raw(body))
    assert pred["status"] == "valid"
    assert "settled_subanswer" not in qa.reduce_answers(request_v4, pred)


@pytest.mark.parametrize("defect", ["binary_main", "unknown_subanswer", "question_domain", "blank"])
def test_schema_and_runtime_reject_invalid_subanswer(request_v4, defect):
    body = response(request_v4)
    if defect == "binary_main":
        body.update(answer="yes", uncertainties=[])
    elif defect == "unknown_subanswer":
        body["settled_subanswer"]["answer"] = "abstain"
    elif defect == "question_domain":
        body["settled_subanswer"]["policy_evidence_ids"] = [cite(request_v4, "question")]
    else:
        body["settled_subanswer"]["yes_means"] = " "
    assert not Draft202012Validator(request_v4["response_schema"]).is_valid(body)
    assert qa.validate_prediction(request_v4, raw(body))["status"] == "invalid"


@pytest.mark.parametrize("same_target", ["literal_question", "main_proposition"])
def test_subanswer_cannot_repeat_full_question(request_v4, same_target):
    body = response(request_v4)
    target = (
        request_v4["public"]["question"]
        if same_target == "literal_question"
        else body["interpretation"]["yes_means"]
    )
    body["settled_subanswer"]["yes_means"] = target.upper().rstrip("?.")
    pred = qa.validate_prediction(request_v4, raw(body))
    assert pred["status"] == "invalid"
    assert "distinct narrower proposition" in pred["error"]


def test_subanswer_is_replayed_and_withheld_on_integrity_failure(request_v4):
    pred = qa.validate_prediction(request_v4, raw(response(request_v4)))
    forged = {**pred, "proposal": {**pred["proposal"], "settled_subanswer": None}}
    with pytest.raises(ValueError, match="result changed"):
        qa.reduce_answers(request_v4, forged)
    bad_native = {"type": qa.legacy.NATIVE_REVIEWED_SOURCE_CASE}
    outcome = qa.reduce_answers(request_v4, pred, native_attachment=bad_native)
    assert outcome["reason"] == "strict_shadow_integrity_failure"
    assert "settled_subanswer" not in outcome
