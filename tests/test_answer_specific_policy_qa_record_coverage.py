"""Caller-attested record coverage guides questions without providing answers."""

from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_policy_qa_fact_clarification import scope_reply
from tests.test_answer_specific_policy_qa_one_sided_fact import one_sided_prediction
from tests.test_answer_specific_policy_qa_provisional_fact import with_review
from tests.test_answer_specific_policy_qa_second_fact import FIRST
from tests.test_answer_specific_policy_qa_unknown_fact import resume
from tests.test_answer_specific_review import raw

LEDGER = "My reservation ledger tracks authorization."
RECEIPT = "I can check my deposit receipt."
DEPOSIT = "Did you pay the required deposit?"


@pytest.fixture
def covered():
    base, body = one_sided_prediction("no")
    public = {
        **base["public"],
        "id": "c-" + "a" * 24,
        "scenario": f"{base['public']['scenario']} {LEDGER} {RECEIPT}",
    }
    records = [
        {
            "primitive_question": FIRST,
            "policy_clause": public["policy_text"],
            "scenario_excerpt": LEDGER,
        },
        {
            "primitive_question": DEPOSIT,
            "policy_clause": "a deposit",
            "scenario_excerpt": RECEIPT,
        },
    ]
    return public, body, records


def prepare(public, records, protocol=qa.PREDICTION_PROTOCOL_V15):
    request = qa.prepare_prediction(public, protocol=protocol, record_coverage=records)
    qa.verify_prediction_request(request)
    io.check_model_request(request)
    return request


def test_omitting_record_coverage_preserves_the_v14_prompt_and_schema(covered):
    public, _, _ = covered
    baseline = qa.prepare_prediction(public, protocol=qa.PREDICTION_PROTOCOL_V14)
    candidate = prepare(public, [])
    assert "record_coverage" not in candidate
    assert candidate["prompt"] == baseline["prompt"]
    assert candidate["response_schema"] == baseline["response_schema"]


@pytest.mark.parametrize(
    "defect",
    [
        "answer_value",
        "foreign_policy",
        "foreign_scenario",
        "duplicate",
        "original_question",
        "wrong_version",
    ],
)
def test_coverage_input_is_value_free_case_bound_and_opt_in(covered, defect):
    public, _, records = covered
    protocol = qa.PREDICTION_PROTOCOL_V15
    if defect == "answer_value":
        records[0]["value"] = "no"
    elif defect == "foreign_policy":
        records[0]["policy_clause"] = "A different policy applies."
    elif defect == "foreign_scenario":
        records[0]["scenario_excerpt"] = "An unavailable file."
    elif defect == "duplicate":
        records.append({**records[1], "primitive_question": DEPOSIT.upper()})
    elif defect == "original_question":
        records[0]["primitive_question"] = public["question"]
    else:
        protocol = qa.PREDICTION_PROTOCOL_V14
    with pytest.raises(ValueError):
        qa.prepare_prediction(public, protocol=protocol, record_coverage=records)


@pytest.mark.parametrize("defect", ["foreign_question", "mixed_pair"])
@pytest.mark.parametrize("protocol", [qa.PREDICTION_PROTOCOL_V15, qa.PREDICTION_PROTOCOL_V16])
def test_schema_and_native_validation_reject_unbound_questions(covered, tmp_path, defect, protocol):
    public, body, records = covered
    request = prepare(public, records, protocol)
    action = body["one_sided_fact_clarification"]
    if defect == "foreign_question":
        action["primitive_question"] = "Do you hold a valid room badge?"
    else:
        action["policy_clause"] = records[1]["policy_clause"]
    assert not Draft202012Validator(request["response_schema"]).is_valid(body)
    encoded = raw(body)
    result = qa.validate_prediction(
        request, encoded, trusted_prediction_receipt=capture(tmp_path, request, encoded)
    )
    assert result["status"] == "invalid"
    assert "bound record question and clause" in result["error"]


def test_coverage_cannot_be_swapped_after_capture(covered, tmp_path):
    public, body, records = covered
    request = prepare(public, records)
    encoded = raw(body)
    receipt = capture(tmp_path, request, encoded)
    another = prepare(public, [{**records[0], "scenario_excerpt": RECEIPT}, records[1]])
    with pytest.raises(ValueError, match="capture receipt does not bind"):
        qa.validate_prediction(another, encoded, trusted_prediction_receipt=receipt)


@pytest.mark.parametrize("protocol", [qa.PREDICTION_PROTOCOL_V15, qa.PREDICTION_PROTOCOL_V16])
def test_release_still_depends_on_the_literal_reply_and_independent_review(
    covered, tmp_path, protocol
):
    public, body, records = covered
    request = prepare(public, records, protocol)
    validator = Draft202012Validator(request["response_schema"])
    validator.validate(body)
    validator.validate({**body, "one_sided_fact_clarification": None})
    encoded = raw(body)
    opts = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    prediction = qa.validate_prediction(request, encoded, **opts)
    assert prediction["status"] == "valid"
    for reply in ("yes", "unknown"):
        assert qa.prepare_fact_followup(request, prediction, reply, **opts) is None
        assert qa.prepare_fact_scope_review(request, prediction, reply, **opts) is None
    args = request, prediction, "no"
    resumed = qa.prepare_fact_followup(*args, **opts)
    assert "record_coverage" not in resumed
    assert resumed["public"]["scenario"].endswith(f"Clarification: “{FIRST}” User’s answer: no.")
    opts.update(resume(resumed, tmp_path, "no"))
    review_request = qa.prepare_fact_scope_review(*args, **opts)
    assert review_request["queried_record_coverage"] == records[0]
    assert qa.COVERED_FACT_REVIEW_INSTRUCTIONS in review_request["prompt"]
    assert qa.reduce_fact_followup(*args, **opts)["reason"] == "followup_scope_review_missing"
    review = scope_reply(review_request)
    review["yes_branch"]["support"] = "insufficient"
    review["independence"] = dict(review["followup"])
    assert qa.reduce_fact_followup(
        *args, **with_review(opts, review_request, review, tmp_path)
    ) == {"answer": "no", "reason": "fact_clarified"}


def test_verified_empty_is_a_distinct_sealed_state(covered, tmp_path):
    public, body, _ = covered
    omitted = prepare(public, None, qa.PREDICTION_PROTOCOL_V16)
    empty = prepare(public, [], qa.PREDICTION_PROTOCOL_V16)
    prior = prepare(public, [], qa.PREDICTION_PROTOCOL_V15)
    assert "record_coverage" not in omitted and "record_coverage" not in prior
    assert omitted["response_schema"] == prior["response_schema"]
    assert omitted["prompt"] == prior["prompt"]
    assert empty["record_coverage"] == []
    assert empty["request_sha256"] != omitted["request_sha256"]
    assert qa.EMPTY_RECORD_COVERAGE_INSTRUCTIONS in empty["prompt"]
    assert Draft202012Validator(omitted["response_schema"]).is_valid(body)
    encoded = raw({**body, "one_sided_fact_clarification": None})
    receipt = capture(tmp_path, empty, encoded)
    with pytest.raises(ValueError, match="capture receipt does not bind"):
        qa.validate_prediction(omitted, encoded, trusted_prediction_receipt=receipt)


@pytest.mark.parametrize("attempted_action", [False, True])
@pytest.mark.parametrize("protocol", [qa.PREDICTION_PROTOCOL_V16, qa.PREDICTION_PROTOCOL_V17])
def test_verified_empty_excludes_one_sided_action_in_schema_and_decoder(
    covered, tmp_path, attempted_action, protocol
):
    public, body, _ = covered
    request = prepare(public, [], protocol)
    if not attempted_action:
        body.pop("one_sided_fact_clarification")
    assert Draft202012Validator(request["response_schema"]).is_valid(body) is not attempted_action
    encoded = raw(body)
    opts = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    prediction = qa.validate_prediction(request, encoded, **opts)
    assert prediction["status"] == ("invalid" if attempted_action else "valid")
    if attempted_action:
        assert "verified-empty record coverage" in prediction["error"]
    outcome = qa.reduce_answers(request, prediction, **opts)
    assert outcome["challenged_prediction"] == "abstain"
    assert "fact_clarification" not in outcome


@pytest.mark.parametrize("two_facts", [False, True])
def test_verified_empty_preserves_questions_answerable_from_other_knowledge(
    covered, tmp_path, two_facts
):
    public, body, _ = covered
    public["scenario"] = "I hold a valid badge. I can report my authorization and deposit status."
    if not two_facts:
        public["scenario"] += " I have already paid the deposit."
    request = prepare(public, [], qa.PREDICTION_PROTOCOL_V16)
    action = body.pop("one_sided_fact_clarification")
    body["uncertainties"] = body["uncertainties"][: 2 if two_facts else 1]
    if two_facts:
        action["completions"][1].update(remaining_question=DEPOSIT, remaining_uncertainty_index=1)
        body["provisional_fact_clarification"] = action
    else:
        action["completions"][1].update(answer="yes", derivation="All prerequisites are met.")
        body["fact_clarification"] = action
    Draft202012Validator(request["response_schema"]).validate(body)
    encoded = raw(body)
    opts = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    prediction = qa.validate_prediction(request, encoded, **opts)
    assert prediction["status"] == "valid", prediction.get("error")
    assert qa.reduce_answers(request, prediction, **opts)["fact_clarification"]["question"] == FIRST
    followup = qa.prepare_fact_followup(request, prediction, "no", **opts)
    assert followup["public"]["scenario"].endswith("User’s answer: no.")


@pytest.fixture
def verified(covered):
    public, body, records = covered
    record = {
        **records[0],
        "record_identity": {
            "kind": "reservation ledger",
            "subject": "this member's reservation",
            "field": "written authorization",
            "scope": "the reservation under review today",
        },
    }
    return public, body, record


@pytest.mark.parametrize("defect", ["missing_identity", "field_value", "empty_scope"])
def test_v17_requires_a_scoped_identity_without_a_field_value(verified, defect):
    public, _, record = verified
    if defect == "missing_identity":
        record.pop("record_identity")
    elif defect == "field_value":
        record["record_identity"]["value"] = "no"
    else:
        record["record_identity"]["scope"] = " "
    with pytest.raises(ValueError, match="record_identity"):
        prepare(public, [record], qa.PREDICTION_PROTOCOL_V17)


@pytest.mark.parametrize("initial_mode", ["eligibility", "unresolved"])
def test_verified_record_and_followup_target_are_bound_through_review(
    verified, tmp_path, initial_mode
):
    public, body, record = verified
    request = prepare(public, [record], qa.PREDICTION_PROTOCOL_V17)
    assert request["record_coverage"] == [record]
    assert qa.VERIFIED_RECORD_IDENTITY_INSTRUCTIONS in request["prompt"]
    body["interpretation"]["mode"] = initial_mode
    encoded = raw(body)
    opts = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    prediction = qa.validate_prediction(request, encoded, **opts)
    assert prediction["status"] == "valid"
    assert qa.reduce_answers(request, prediction, **opts)["fact_clarification"]["question"] == FIRST
    assert qa.prepare_fact_followup(request, prediction, "unknown", **opts) is None
    assert qa.prepare_fact_followup(request, prediction, "yes", **opts) is None

    args = request, prediction, "no"
    followup = qa.prepare_fact_followup(*args, **opts)
    qa.verify_prediction_request(followup)
    io.check_model_request(followup)
    assert followup["protocol"] == qa.FACT_FOLLOWUP_PREDICTION_PROTOCOL
    assert followup["clarification_target"] == {
        field: body["interpretation"][field] for field in ("mode", "scope", "yes_means")
    }
    assert followup["public"]["question"] == request["public"]["question"]
    assert "record_coverage" not in followup
    assert followup["public"]["scenario"].endswith("User’s answer: no.")

    draft_dir = tmp_path / "draft"
    draft_dir.mkdir()
    resumed = resume(followup, draft_dir, "no")
    followup_body = qa._strict(resumed["followup_raw"])
    followup_body["interpretation"]["mode"] = "eligibility"
    validator = Draft202012Validator(followup["response_schema"])
    validator.validate(followup_body)
    for field, changed in (
        ("scope", "A different room"),
        ("yes_means", "The application is approved."),
        ("mode", "approved_outcome"),
    ):
        if field == "mode" and initial_mode == "unresolved":
            continue
        altered = deepcopy(followup_body)
        altered["interpretation"][field] = changed
        assert not validator.is_valid(altered)
        alternate_raw = raw(altered)
        changed_dir = tmp_path / field
        changed_dir.mkdir()
        alternate = {
            **opts,
            "followup_raw": alternate_raw,
            "trusted_followup_receipt": capture(changed_dir, followup, alternate_raw),
        }
        assert qa.prepare_fact_scope_review(*args, **alternate) is None
        assert qa.reduce_fact_followup(*args, **alternate) == {
            "answer": "abstain",
            "reason": "followup_invalid",
        }

    response = raw(followup_body)
    opts.update(
        followup_raw=response,
        trusted_followup_receipt=capture(tmp_path, followup, response),
    )
    review_request = qa.prepare_fact_scope_review(*args, **opts)
    assert review_request["queried_record_coverage"] == record
    assert qa.VERIFIED_RECORD_IDENTITY_INSTRUCTIONS in review_request["prompt"]
    assert qa.reduce_fact_followup(*args, **opts)["reason"] == "followup_scope_review_missing"
    review = scope_reply(review_request)
    review["yes_branch"]["support"] = "insufficient"
    review["independence"] = dict(review["followup"])
    assert qa.reduce_fact_followup(
        *args, **with_review(opts, review_request, review, tmp_path)
    ) == {"answer": "no", "reason": "fact_clarified"}


def test_v17_rejects_blank_scope_before_exposing_a_question(verified, tmp_path):
    public, body, record = verified
    request = prepare(public, [record], qa.PREDICTION_PROTOCOL_V17)
    body["interpretation"]["scope"] = " "
    assert not Draft202012Validator(request["response_schema"]).is_valid(body)
    encoded = raw(body)
    opts = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    prediction = qa.validate_prediction(request, encoded, **opts)
    assert prediction["status"] == "invalid"
    assert "fact_clarification" not in qa.reduce_answers(request, prediction, **opts)
