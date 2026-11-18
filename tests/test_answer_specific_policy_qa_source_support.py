"""Offline controls for affirmative source support in a single prediction."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_v1 import challenge
from tests.test_answer_specific_review import PUBLIC, cite, proposal, raw


@pytest.fixture
def request_v2():
    return qa.prepare_prediction(PUBLIC, protocol=qa.PREDICTION_PROTOCOL_V2)


@pytest.mark.parametrize(
    ("answer", "kind", "policy", "scenario", "question", "yes_means", "reason"),
    [
        (
            "yes",
            "explicit_positive_rule",
            "Any applicant may submit a permit application online.",
            "",
            "Does the policy offer an online application route?",
            "The policy offers an online application route.",
            "The policy expressly offers an online submission route.",
        ),
        (
            "yes",
            "reported_satisfied_conditions",
            "Members can reserve the room if they are not suspended.",
            "I am a member and am not suspended.",
            "May I reserve the room?",
            "I may reserve the room on the reported facts.",
            "The reported facts satisfy both conditions for reservation.",
        ),
        (
            "no",
            "explicit_negative_rule",
            "Suspended members may not reserve the room.",
            "I am a suspended member.",
            "May I reserve the room?",
            "I may reserve the room despite my reported suspension.",
            "The reservation prohibition applies to the reported suspension.",
        ),
        (
            "no",
            "reported_failed_prerequisite",
            "Customers may reroute a parcel in the app only before dispatch.",
            "My parcel has already been dispatched.",
            "May I reroute this parcel in the app now?",
            "I may reroute this dispatched parcel in the app now.",
            "The reported dispatch makes the prerequisite for this route fail.",
        ),
        (
            "no",
            "explicit_exhaustive_exclusion",
            "Only classes A and B qualify for express shipping.",
            "My shipment is class D.",
            "Does my shipment qualify for express shipping?",
            "My class D shipment qualifies for express shipping.",
            "The exhaustive eligibility rule excludes class D.",
        ),
    ],
)
def test_binary_supported_on_exact_question(
    answer, kind, policy, scenario, question, yes_means, reason
):
    req = qa.prepare_prediction(
        {**PUBLIC, "policy_text": policy, "scenario": scenario, "question": question},
        protocol=qa.PREDICTION_PROTOCOL_V2,
    )
    grounds = [{"kind": "source_rule", "claim": policy, "evidence_ids": [cite(req, "policy_text")]}]
    if scenario:
        grounds.append(
            {"kind": "observed_fact", "claim": scenario, "evidence_ids": [cite(req, "scenario")]}
        )
    body = {
        "answer": answer,
        "support_kind": kind,
        "interpretation": {
            "yes_means": yes_means,
            "mode": "permission",
            "scope": "The procedure and facts identified in the original question.",
            "evidence_ids": [cite(req, "question")],
        },
        "grounds": grounds,
        "decisive_ground_indices": list(range(len(grounds))),
        "rationale": reason,
    }
    Draft202012Validator(req["response_schema"]).validate(body)
    result = qa.validate_prediction(req, raw(body))
    assert result["status"] == "valid", result
    assert result["proposal"]["support_kind"] == kind
    outcome = qa.reduce_answers(req, result)
    assert outcome["direct_prediction"] == answer
    assert not outcome["direct_operational_failure"]


@pytest.mark.parametrize(
    ("policy", "question", "scenario", "yes_means", "rationale"),
    [
        (
            "Some examples of eligible shipments are classes A and B.",
            "Is my shipment eligible?",
            "My shipment is class D.",
            "My class D shipment is eligible.",
            "The examples do not establish whether class D qualifies.",
        ),
        (
            "Members receive a discount on new bookings.",
            "Does the supplied policy require a refund for my cancellation?",
            "I cancelled a booking I paid for yesterday.",
            "The supplied policy requires a refund for my cancellation.",
            "The source contains no cancellation refund rule.",
        ),
        (
            "Class D shipments are excluded unless the carrier grants special approval.",
            "Is my shipment eligible?",
            "My shipment is class D. I haven't said whether the carrier granted approval.",
            "My class D shipment is eligible on the reported facts.",
            "The exception depends on whether approval was granted.",
        ),
    ],
)
def test_abstention_encodes_missing_support(policy, question, scenario, yes_means, rationale):
    req = qa.prepare_prediction(
        {**PUBLIC, "policy_text": policy, "question": question, "scenario": scenario},
        protocol=qa.PREDICTION_PROTOCOL_V2,
    )
    body = {
        "answer": "abstain",
        "support_kind": None,
        "interpretation": {
            "yes_means": yes_means,
            "scope": "The original question under the supplied source.",
            "mode": "eligibility",
        },
        "grounds": [
            {"kind": "source_rule", "claim": policy, "evidence_ids": [cite(req, "policy_text")]}
        ],
        "decisive_ground_indices": [],
        "rationale": rationale,
    }
    Draft202012Validator(req["response_schema"]).validate(body)
    result = qa.validate_prediction(req, raw(body))
    assert result["status"] == "valid", result
    outcome = qa.reduce_answers(req, result)
    assert outcome["direct_prediction"] == "abstain"
    assert not outcome["direct_operational_failure"]


@pytest.mark.parametrize(
    ("answer", "kind"),
    [
        ("yes", "explicit_negative_rule"),
        ("no", "explicit_positive_rule"),
        ("no", None),
        ("abstain", "explicit_negative_rule"),
    ],
)
def test_schema_and_runtime_enforce_answer_support_pair(request_v2, answer, kind):
    body = {**proposal(request_v2, answer=answer), "support_kind": kind}
    assert not Draft202012Validator(request_v2["response_schema"]).is_valid(body)
    assert qa.validate_prediction(request_v2, raw(body))["status"] == "invalid"


@pytest.mark.parametrize(
    "defect",
    ["missing_kind", "blank_rationale", "wrong_fact_domain", "nondecisive_fact", "no_rule"],
)
def test_incomplete_support_is_an_operational_failure(request_v2, defect):
    body = {**proposal(request_v2), "support_kind": "reported_satisfied_conditions"}
    if defect == "missing_kind":
        body.pop("support_kind")
    elif defect == "blank_rationale":
        body["rationale"] = " "
    elif defect == "wrong_fact_domain":
        body["grounds"][1]["evidence_ids"] = [cite(request_v2, "policy_text")]
    elif defect == "nondecisive_fact":
        body["decisive_ground_indices"] = [0]
    elif defect == "no_rule":
        body["decisive_ground_indices"] = [1]
    result = qa.validate_prediction(request_v2, raw(body))
    assert result["status"] == "invalid", result
    assert qa.reduce_answers(request_v2, result)["direct_operational_failure"]


def test_new_prediction_replays_and_can_be_challenged(request_v2):
    old_request = qa.prepare_prediction(PUBLIC, protocol=qa.PREDICTION_PROTOCOL)
    body = proposal(request_v2)
    new_body = {**body, "support_kind": "reported_satisfied_conditions"}
    old_raw, new_raw = raw(body), raw(new_body)
    assert old_request["request_sha256"] != request_v2["request_sha256"]
    assert qa.validate_prediction(old_request, old_raw)["status"] == "valid"
    assert qa.validate_prediction(old_request, new_raw)["status"] == "invalid"
    assert qa.validate_prediction(request_v2, old_raw)["status"] == "invalid"
    result = qa.validate_prediction(request_v2, new_raw)
    assert result["status"] == "valid"
    assert result["protocol"] == qa.PREDICTION_PROTOCOL_V2
    with pytest.raises(ValueError, match="result changed"):
        qa.verify_prediction_result(old_request, result)

    review = qa.prepare_challenge(request_v2, result, protocol=qa.CHALLENGE_PROTOCOL_V2)
    decision = qa.validate_challenge(request_v2, result, review, raw(challenge(request_v2, result)))
    assert decision["status"] == "valid"
    outcome = qa.reduce_answers(request_v2, result, decision)
    assert outcome["challenged_prediction"] == "yes"
    assert not outcome["prediction_is_formal_proof"]
