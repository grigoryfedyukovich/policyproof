"""Exercise the opt-in structured reply through the capture-bound entry points."""

from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_experiment_io as io
from bench import answer_specific_fact_batch as batch
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as runner
from tests.test_answer_specific_fact_review_recovery import seal_job
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_policy_qa_fact_clarification import scope_reply
from tests.test_answer_specific_policy_qa_one_sided_fact import one_sided_prediction
from tests.test_answer_specific_prediction_recovery import forbid_dispatch
from tests.test_answer_specific_review import cite, proposal, raw

QUESTIONS = (
    "Do you have written authorization to reserve the room?",
    "Did you pay the required deposit?",
    "Do you have a valid badge for the room?",
)
EXCERPT = "I have the reservation records."


def initial_batch(*, enabled=True, covered=3):
    original, body = one_sided_prediction("no")
    public = {
        **original["public"],
        "id": "c-" + 24 * "b",
        "scenario": original["public"]["scenario"] + " " + EXCERPT,
    }
    record_coverage = [
        {
            "primitive_question": question,
            "policy_clause": public["policy_text"],
            "scenario_excerpt": EXCERPT,
            "record_identity": {
                "kind": "reservation record",
                "subject": "this reservation",
                "scope": "this room and reservation date",
                "field": field,
            },
        }
        for question, field in zip(QUESTIONS, ("authorization", "deposit", "badge"), strict=True)
    ][:covered]
    request = qa.prepare_prediction(
        public,
        protocol=qa.PREDICTION_PROTOCOL_V17,
        record_only=True,
        record_coverage=record_coverage,
        three_fact_reply=enabled,
    )
    body.pop("one_sided_fact_clarification")
    body["fact_batch"] = {
        "uncertainty_indices": [0, 1, 2],
        "reason": "The three records supply the unreported reservation conditions.",
        "policy_evidence_ids": [cite(request, "policy_text")],
        "context_evidence_ids": [cite(request, "question")],
    }
    return request, body


def exchange_for(tmp_path, reply):
    request, body = initial_batch()
    prediction_raw = raw(body)
    receipt = capture(tmp_path, request, prediction_raw)
    Draft202012Validator(request["response_schema"]).validate(body)
    prediction = qa.validate_prediction(request, prediction_raw, trusted_prediction_receipt=receipt)
    assert prediction["status"] == "valid"
    outcome = qa.reduce_answers(request, prediction, trusted_prediction_receipt=receipt)
    assert outcome["reason"] == "fact_batch_required"
    assert outcome["challenged_prediction"] == "abstain"
    question = outcome["fact_batch"]
    assert [entry["question"] for entry in question["questions"]] == list(QUESTIONS)
    return batch.FactBatchExchange(
        request, prediction, reply, receipt, capture(tmp_path, question, reply)
    )


def followup_for(tmp_path, exchange, answer, cited):
    request = batch.prepare_followup(exchange)
    assert request["protocol"] == qa.BATCH_FACT_FOLLOWUP_PROTOCOL
    assert request["public"]["question"] == exchange.request["public"]["question"]
    assert request["public"]["policy_text"] == exchange.request["public"]["policy_text"]
    io.check_model_request(request)
    body = proposal(request, answer=answer)
    body["grounds"][0]["claim"] = request["public"]["policy_text"]
    body["grounds"][1].update(
        claim="The recorded replies provide the stated reservation facts.",
        evidence_ids=[
            item["citation_id"]
            for item in request["citation_catalog"]
            if any(item["quote"].startswith(f"Clarification {fact_id}: ") for fact_id in cited)
        ],
    )
    encoded = raw(body)
    opts = {
        "followup_raw": encoded,
        "trusted_followup_receipt": capture(tmp_path, request, encoded),
    }
    return request, opts


@pytest.mark.parametrize(
    "defect", ["disabled", "two-records", "source-gap", "duplicate-link", "other-action"]
)
def test_initial_batch_requires_opt_in_and_exact_record_dependencies(tmp_path, defect):
    request, body = initial_batch(
        enabled=defect != "disabled", covered=2 if defect == "two-records" else 3
    )
    if defect == "source-gap":
        body["uncertainties"][2]["kind"] = "missing_source"
    elif defect == "duplicate-link":
        body["fact_batch"]["uncertainty_indices"] = [0, 0, 2]
    elif defect == "other-action":
        body["one_sided_fact_clarification"] = one_sided_prediction("no")[1][
            "one_sided_fact_clarification"
        ]
    encoded = raw(body)
    receipt = capture(tmp_path, request, encoded)
    invalid = qa.validate_prediction(request, encoded, trusted_prediction_receipt=receipt)
    assert invalid["status"] == "invalid"
    assert "fact_batch" not in qa.reduce_answers(
        request, invalid, trusted_prediction_receipt=receipt
    )


def test_batch_requires_record_only_and_default_stays_legacy():
    request, _ = initial_batch(enabled=False)
    assert (
        "three_fact_reply" not in request
        and "fact_batch" not in request["response_schema"]["properties"]
    )
    with pytest.raises(ValueError, match="explicit record-only"):
        qa.prepare_prediction(
            request["public"], protocol=qa.PREDICTION_PROTOCOL_V17, three_fact_reply=True
        )


@pytest.mark.parametrize(
    "reply",
    [
        b'{"f1":"yes","f2":"yes"}',
        b'{"f1":"yes","f2":"no","f3":true}',
        b'{"f1":"yes","f2":"no","f3":"yes","f4":"yes"}',
        b'{"f1":"yes","f1":"no","f2":"no","f3":"yes"}',
    ],
)
def test_reply_parser_requires_exact_three_literal_fields(tmp_path, reply):
    exchange = exchange_for(tmp_path, reply)
    with pytest.raises(ValueError, match="fact batch reply requires|duplicate JSON"):
        batch.prepare_followup(exchange)


def test_reply_bytes_bound_and_all_unknown_stops(tmp_path):
    exchange = exchange_for(tmp_path, raw({fact_id: "unknown" for fact_id in ("f1", "f2", "f3")}))
    assert batch.prepare_followup(exchange) is None
    assert batch.reduce_followup(exchange) == {
        "answer": "abstain",
        "reason": "fact_batch_unresolved",
    }
    with pytest.raises(ValueError, match="receipt does not bind"):
        batch.prepare_followup(replace(exchange, reply_raw=exchange.reply_raw + b" "))


def review_body(request, used):
    return {
        "question_excerpt": request["public"]["question"],
        "assessment": scope_reply(request)["followup"],
        "used_fact_ids": used,
    }


@pytest.mark.parametrize(
    "answer,values,cited",
    [
        ("yes", ("yes", "yes", "yes"), ["f1", "f2", "f3"]),
        ("no", ("no", "unknown", "unknown"), ["f1"]),
    ],
)
def test_joint_or_independent_answer_needs_a_bound_review(
    tmp_path, monkeypatch, answer, values, cited
):
    exchange = exchange_for(tmp_path, raw(dict(zip(("f1", "f2", "f3"), values, strict=True))))
    followup, opts = followup_for(tmp_path, exchange, answer, cited)
    checked = qa.validate_prediction(
        followup, opts["followup_raw"], trusted_prediction_receipt=opts["trusted_followup_receipt"]
    )
    with pytest.raises(ValueError, match="bound independent scope review"):
        qa.prepare_challenge(
            followup, checked, trusted_prediction_receipt=opts["trusted_followup_receipt"]
        )
    assert batch.reduce_followup(exchange, **opts)["reason"] == "fact_batch_review_missing"
    parents = runner.BatchFactReviewInputs(exchange, **opts)
    request = parents.prepare()
    assert request["referenced_fact_ids"] == cited
    assert [f["reply"] for f in request["reported_facts"]] == list(values)
    review = review_body(request, cited)
    job, launch = seal_job(tmp_path, parents, request, review)
    ledger = runner.resume_first_attempt_batch([job], **launch)
    assert ledger["slots"][job.original.name]["status"] == "completed"
    terminal = qa._strict((job.original / "terminal.json").read_bytes())
    assert batch.reduce_followup(
        exchange,
        **opts,
        scope_review_raw=raw(review),
        trusted_scope_review_receipt=terminal["receipt"],
    ) == {"answer": answer, "reason": "fact_batch_clarified"}
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert runner.resume_first_attempt_batch([job], **launch, dispatch=False) == ledger


def test_decisive_unknown_citation_never_reaches_review(tmp_path):
    exchange = exchange_for(tmp_path, raw({"f1": "yes", "f2": "unknown", "f3": "yes"}))
    _, opts = followup_for(tmp_path, exchange, "yes", ["f1", "f2", "f3"])
    assert batch.prepare_scope_review(exchange, **opts) is None
    assert batch.reduce_followup(exchange, **opts)["reason"] == "fact_batch_followup_used_unknown"


@pytest.mark.parametrize("defect", ["uncited-fact", "shifted-target", "insufficient", "empty-used"])
def test_review_holds_if_support_or_alignment_is_incomplete(tmp_path, defect):
    exchange = exchange_for(tmp_path, raw({"f1": "no", "f2": "unknown", "f3": "yes"}))
    _, opts = followup_for(tmp_path, exchange, "no", ["f1"])
    request = batch.prepare_scope_review(exchange, **opts)
    review = review_body(request, ["f1"])
    if defect == "uncited-fact":
        review["used_fact_ids"] = ["f3"]
    elif defect == "shifted-target":
        review["assessment"]["target_alignment"] = "changed"
    elif defect == "empty-used":
        review["used_fact_ids"] = []
    else:
        review["assessment"]["support"] = "insufficient"
    encoded = raw(review)
    outcome = batch.reduce_followup(
        exchange,
        **opts,
        scope_review_raw=encoded,
        trusted_scope_review_receipt=capture(tmp_path, request, encoded),
    )
    assert outcome["answer"] == "abstain"
