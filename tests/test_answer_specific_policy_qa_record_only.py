"""Record-only availability across factual clarification stages."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_policy_qa_fact_clarification import scope_reply
from tests.test_answer_specific_policy_qa_provisional_fact import (
    provisional as provisional,
)
from tests.test_answer_specific_policy_qa_provisional_fact import (
    reviewed,
    with_review,
)
from tests.test_answer_specific_policy_qa_second_fact import (
    FIRST,
    RULE,
    SECOND,
    action,
    branch,
    resumed,
)
from tests.test_answer_specific_policy_qa_unknown_fact import alternate_review
from tests.test_answer_specific_review import raw

EXCERPT = "I have a reservation record."


def request_for(provisional, available, *, record_only=True):
    original, _ = provisional
    public = {
        **original["public"],
        "id": "c-" + "a" * 24,
        "scenario": f"{original['public']['scenario']} {EXCERPT}",
    }
    records = [
        {
            "primitive_question": question,
            "policy_clause": RULE,
            "scenario_excerpt": EXCERPT,
            "record_identity": {
                "kind": "reservation record",
                "subject": "this reservation",
                "field": "authorization" if question == FIRST else "room status",
                "scope": "this room and reservation time",
            },
        }
        for question in available
    ]
    sealed = qa.prepare_prediction(
        public,
        protocol=qa.PREDICTION_PROTOCOL_V17,
        record_coverage=records,
        record_only=record_only,
    )
    qa.verify_prediction_request(sealed)
    io.check_model_request(sealed)
    return sealed


def initial(request, body, directory):
    encoded = raw(body)
    trusted = {"trusted_prediction_receipt": capture(directory, request, encoded)}
    return qa.validate_prediction(request, encoded, **trusted), trusted


@pytest.mark.parametrize(
    "protocol,coverage,flag",
    [
        (qa.PREDICTION_PROTOCOL_V16, [], True),
        (qa.PREDICTION_PROTOCOL_V17, None, True),
        (qa.PREDICTION_PROTOCOL_V17, [], "true"),
    ],
)
def test_record_only_requires_explicit_v17_attestation(provisional, protocol, coverage, flag):
    original, _ = provisional
    with pytest.raises(ValueError, match="explicit record coverage"):
        qa.prepare_prediction(
            original["public"], protocol=protocol, record_coverage=coverage, record_only=flag
        )


@pytest.mark.parametrize("two_facts", [False, True])
def test_empty_record_only_coverage_blocks_facts_and_preserves_direct_knowledge(
    provisional, tmp_path, two_facts
):
    _, body = provisional
    if not two_facts:
        body["uncertainties"].pop()
        simple = body.pop("provisional_fact_clarification")
        simple["completions"][1] = branch(True, "yes", "Authorization is the final requirement.")
        body["fact_clarification"] = simple
    for record_only in (False, True):
        request = request_for(provisional, [], record_only=record_only)
        assert ("record_only" in request) is record_only
        assert Draft202012Validator(request["response_schema"]).is_valid(body) is not record_only
        prediction, opts = initial(request, body, tmp_path)
        reduced = qa.reduce_answers(request, prediction, **opts)
        if record_only:
            assert prediction["status"] == "invalid"
            assert "covered question and clause" in prediction["error"]
            assert "fact_clarification" not in reduced
        else:
            assert prediction["status"] == "valid", prediction.get("error")
            assert reduced["fact_clarification"]["question"] == FIRST


@pytest.mark.parametrize("defect", ["question", "clause"])
def test_record_only_requires_the_exact_first_question_and_clause(provisional, tmp_path, defect):
    _, body = provisional
    first = body["provisional_fact_clarification"]
    if defect == "question":
        first["primitive_question"] = "Does the signer have authority to approve?"
    else:
        first["policy_clause"] = "written authorization"
    request = request_for(provisional, [FIRST])
    assert not Draft202012Validator(request["response_schema"]).is_valid(body)
    prediction, _ = initial(request, body, tmp_path)
    assert prediction["status"] == "invalid"
    assert "covered question and clause" in prediction["error"]


def test_only_the_decisive_branch_dispatches_with_one_covered_fact(provisional, tmp_path):
    _, body = provisional
    request = request_for(provisional, [FIRST])
    Draft202012Validator(request["response_schema"]).validate(body)
    prediction, opts = initial(request, body, tmp_path)
    assert prediction["status"] == "valid"
    assert qa.reduce_answers(request, prediction, **opts)["fact_clarification"]["question"] == FIRST
    for reply in ("yes", "unknown"):
        args = request, prediction, reply
        assert qa.prepare_fact_followup(*args, **opts) is None
        assert qa.prepare_fact_scope_review(*args, **opts) is None
        assert qa.reduce_fact_followup(*args, **opts) == {
            "answer": "abstain",
            "reason": "fact_unresolved",
        }

    args = request, prediction, "no"
    followup = qa.prepare_fact_followup(*args, **opts)
    response = resumed(followup, "no")
    opts.update(
        followup_raw=response, trusted_followup_receipt=capture(tmp_path, followup, response)
    )
    review_request = qa.prepare_fact_scope_review(*args, **opts)
    assert review_request["queried_record_coverage"] == request["record_coverage"][0]
    assert review_request["response_schema"]["properties"]["next_fact"] == {"type": "null"}
    assert qa.reduce_fact_followup(*args, **opts)["reason"] == "followup_scope_review_missing"
    assert qa.reduce_fact_followup(
        *args, **with_review(opts, review_request, reviewed(review_request), tmp_path)
    ) == {"answer": "no", "reason": "fact_clarified"}


@pytest.mark.parametrize("first_reply", ["yes", "unknown"])
@pytest.mark.parametrize("wrong_clause", [False, True])
def test_second_question_requires_coverage_and_review(
    provisional, tmp_path, first_reply, wrong_clause
):
    _, body = provisional
    request = request_for(provisional, [FIRST, SECOND])
    prediction, opts = initial(request, body, tmp_path)
    assert prediction["status"] == "valid"
    args = request, prediction, first_reply
    followup = qa.prepare_fact_followup(*args, **opts)
    response = None if followup is None else resumed(followup, "abstain")
    opts.update(
        followup_raw=response,
        trusted_followup_receipt=None
        if response is None
        else capture(tmp_path, followup, response),
    )
    review_request = qa.prepare_fact_scope_review(*args, **opts)
    if first_reply == "yes":
        review = reviewed(review_request)
        review["followup"]["support"] = "insufficient"
        extra = action(
            review_request,
            SECOND,
            [
                branch(True, "yes", "The room is open and authorization is established."),
                branch(False, "no", "The room is closed."),
            ],
        )
        extra["policy_clauses"] = [extra.pop("policy_clause")]
        review["next_fact"] = extra
        field = "next_fact"
    else:
        review = alternate_review(review_request)
        review["alternate"]["policy_clauses"] = [RULE]
        field = "alternate"
    if wrong_clause:
        review[field]["policy_clauses"] = ["the room is open"]
    assert (
        Draft202012Validator(review_request["response_schema"]).is_valid(review) is not wrong_clause
    )
    opts = with_review(opts, review_request, review, tmp_path)
    outcome = qa.reduce_fact_followup(*args, **opts)
    exchange = qa.FirstFactExchange(*args, **opts)
    if wrong_clause:
        assert outcome["answer"] == "abstain"
        assert "fact_clarification" not in outcome
        with pytest.raises(
            ValueError, match="requires a reviewed additional factual clarification"
        ):
            qa.prepare_second_fact_followup(exchange, "no")
        return

    assert outcome["fact_clarification"]["question"] == SECOND
    assert qa.prepare_second_fact_followup(exchange, "unknown") is None
    final = qa.prepare_second_fact_followup(exchange, "no")
    assert final["protocol"] == qa.FACT_FOLLOWUP_PREDICTION_PROTOCOL
    assert final["clarification_target"]["yes_means"] == body["interpretation"]["yes_means"]
    assert final["public"]["scenario"].endswith(f"Clarification: “{SECOND}” User’s answer: no.")
    final_response = resumed(final, "no")
    final_opts = {
        "followup_raw": final_response,
        "trusted_followup_receipt": capture(tmp_path, final, final_response),
    }
    review_request = qa.prepare_second_fact_scope_review(exchange, "no", **final_opts)
    assert review_request["queried_record_coverage"] == request["record_coverage"][1]
    review = scope_reply(review_request)
    if first_reply == "unknown":
        review.update(first_yes=review["followup"], first_no=review["followup"])
    assert qa.reduce_second_fact_followup(
        exchange, "no", **with_review(final_opts, review_request, review, tmp_path)
    ) == {"answer": "no", "reason": "fact_clarified"}
