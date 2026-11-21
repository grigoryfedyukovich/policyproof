"""Exercise the versioned record QA route and its native recovery budget."""

import subprocess
from pathlib import Path

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as runner
from bench import answer_specific_record_qa_v1 as record_qa
from tests.test_answer_specific_policy_qa_fact_batch import (
    exchange_for,
    followup_for,
    initial_batch,
    review_body,
)
from tests.test_answer_specific_policy_qa_v1 import challenge, finding
from tests.test_answer_specific_prediction_recovery import START, forbid_dispatch, stream
from tests.test_answer_specific_review import PUBLIC, proposal, raw


@pytest.mark.parametrize("count", [0, 1, 2, 3, 4])
def test_route_uses_batch_only_with_exactly_three_verified_fields(count):
    original, _ = initial_batch()
    fields = list(original["record_coverage"])
    fields.append(
        {
            **fields[0],
            "primitive_question": "Was the reservation entered in the calendar?",
            "record_identity": {**fields[0]["record_identity"], "field": "calendar_entry"},
        }
    )
    request = record_qa.prepare_initial(original["public"], record_coverage=fields[:count])
    assert request == qa.prepare_prediction(
        original["public"],
        protocol=qa.PREDICTION_PROTOCOL_V17,
        record_coverage=fields[:count],
        record_only=True,
        three_fact_reply=count == 3,
    )


def test_two_questions_about_one_field_do_not_enable_batch():
    original, _ = initial_batch()
    fields = original["record_coverage"]
    fields[2]["record_identity"] = fields[0]["record_identity"]
    request = record_qa.prepare_initial(original["public"], record_coverage=fields)
    assert "three_fact_reply" not in request
    assert "fact_batch" not in request["response_schema"]["properties"]


def registered(tmp_path, request, *, protocol=None):
    folder, cwd = tmp_path / "run", tmp_path / "empty"
    folder.mkdir()
    cwd.mkdir()
    launch = ["record-test-provider"]
    digest = record_qa.register(
        folder,
        request["public"],
        record_coverage=request["record_coverage"],
        argv=launch,
        cwd=cwd,
        timeout_seconds=10,
        protocol=protocol,
    )
    return folder, digest, launch


def submit(waiting, reply):
    assert waiting["status"] == "waiting_for_reply"
    io.capture_reply(Path(waiting["reply_directory"]), waiting["request_sha256"], reply)


@pytest.mark.parametrize("timeout", [10, 10.0])
def test_registration_preserves_native_timeout_bytes(tmp_path, timeout):
    request, _ = initial_batch()
    cwd = tmp_path / "empty"
    cwd.mkdir()
    digest = record_qa.register(
        tmp_path,
        request["public"],
        record_coverage=request["record_coverage"],
        argv=["provider"],
        cwd=cwd,
        timeout_seconds=timeout,
    )
    frozen = (tmp_path / "registration.json").read_bytes()
    assert io._digest(frozen) == digest
    assert type(qa._strict(frozen)["timeout_seconds"]) is type(timeout)


def test_batch_uses_independent_native_review_and_replays_recoveries(tmp_path, monkeypatch):
    request, prediction = initial_batch()
    root, registration, argv = registered(tmp_path, request)
    reply = raw({"f1": "no", "f2": "unknown", "f3": "yes"})
    exchange = exchange_for(tmp_path, reply)
    followup, opts = followup_for(tmp_path, exchange, "no", ["f1"])
    review = runner.BatchFactReviewInputs(exchange, **opts).prepare()
    responses = {
        record_qa.PREDICTION_PREFIX + io._canonical(request): raw(prediction),
        record_qa.PREDICTION_PREFIX + io._canonical(followup): opts["followup_raw"],
        record_qa.REVIEW_PREFIX + io._canonical(review): raw(review_body(review, ["f1"])),
    }
    starts = []

    def model(command, *, input, timeout, **kwargs):
        assert command == argv and input in responses
        first = input not in starts
        starts.append(input)
        if first and input != record_qa.PREDICTION_PREFIX + io._canonical(followup):
            raise subprocess.TimeoutExpired(command, timeout, output=START)
        return subprocess.CompletedProcess(command, 0, stream(responses[input]), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    waiting = record_qa.resume(root, registration_sha256=registration)
    assert waiting["stages"]["initial"]["first_attempt"]["status"] == "failure"
    assert waiting["stages"]["initial"]["recovery"]["status"] == "recovered"
    submit(waiting, reply)
    pending = record_qa.resume(root, registration_sha256=registration, dispatch=False)
    assert pending["status"] == "pending" and pending["stage"] == "followup"
    result = record_qa.resume(root, registration_sha256=registration)
    assert result["outcome"] == {"answer": "no", "reason": "fact_batch_clarified"}
    assert result["stages"]["scope"]["first_attempt"]["status"] == "failure"
    assert result["stages"]["scope"]["recovery"]["status"] == "recovered"
    assert [starts.count(payload) for payload in responses] == [2, 1, 2]
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record_qa.resume(root, registration_sha256=registration) == result


@pytest.mark.parametrize("model_replied", [False, True])
def test_timeout_budget_and_first_response_preservation(tmp_path, monkeypatch, model_replied):
    request, prediction = initial_batch()
    root, registration, argv = registered(tmp_path, request)
    launches = []

    def timeout(command, *, input, timeout, **kwargs):
        launches.append(input)
        output = stream(raw(prediction)) if model_replied else START
        raise subprocess.TimeoutExpired(command, timeout, output=output)

    monkeypatch.setattr(runner.subprocess, "run", timeout)
    result = record_qa.resume(root, registration_sha256=registration)
    assert result["outcome"]["answer"] == "abstain"
    assert result["outcome"]["operational_failure"]
    assert launches == [record_qa.PREDICTION_PREFIX + io._canonical(request)] * (
        1 if model_replied else 2
    )
    status = "ineligible" if model_replied else "failure"
    assert result["stages"]["initial"]["recovery"]["status"] == status
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record_qa.resume(root, registration_sha256=registration) == result


def initial_binary(kind):
    public = {**PUBLIC, "id": "c-" + "a" * 24}
    if kind == "unsupported":
        public["scenario"] = "I am a member."
    request = record_qa.prepare_initial(public, record_coverage=[])
    body = proposal(request)
    if kind == "shifted":
        body["interpretation"]["yes_means"] = "The questioner can look at the reservation calendar."
    encoded = raw(body)
    receipt = io._capture_receipt(io._digest(io._canonical(request)), encoded)
    prediction = qa.validate_prediction(request, encoded, trusted_prediction_receipt=receipt)
    assert prediction["status"] == "valid"
    parents = runner.InitialChallengeInputs(request, prediction, receipt)
    return request, encoded, parents


@pytest.mark.parametrize(
    ("kind", "answer", "reason"),
    [
        ("supported", "yes", "retained_prediction"),
        ("shifted", "abstain", "answer_defect"),
        ("unsupported", "abstain", "answer_defect"),
    ],
)
def test_initial_challenge_uses_bound_review_and_keeps_polarity(
    tmp_path, monkeypatch, kind, answer, reason
):
    request, initial, parents = initial_binary(kind)
    root, registration, argv = registered(tmp_path, request)
    review_request = parents.prepare()
    assessment = challenge(request, parents.prediction)
    if kind == "shifted":
        assessment["target_scope"].update(status="changed", finding_ids=["f000"])
        assessment.update(
            decision="abstain",
            findings=[
                finding(
                    request,
                    kind="target_change",
                    change="wrong_procedure",
                    assessed_proposition=parents.prediction["proposal"]["interpretation"][
                        "yes_means"
                    ],
                    affected_component_ids=["target"],
                )
            ],
        )
    if kind == "unsupported":
        assessment.update(
            decision="abstain",
            findings=[
                finding(
                    request,
                    kind="unsupported_basis",
                    basis="invented_case_fact",
                    unsupported_proposition="The questioner is not suspended.",
                    affected_component_ids=["g001"],
                )
            ],
        )
    payloads = {
        record_qa.PREDICTION_PREFIX + io._canonical(request): initial,
        record_qa.CHALLENGE_PREFIX + io._canonical(review_request): raw(assessment),
    }
    launches = []

    def model(command, *, input, timeout, **kwargs):
        assert command == argv and input in payloads
        first = input not in launches
        launches.append(input)
        if first and kind == "supported" and input.startswith(record_qa.CHALLENGE_PREFIX):
            raise subprocess.TimeoutExpired(command, timeout, output=START)
        return subprocess.CompletedProcess(command, 0, stream(payloads[input]), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    result = record_qa.resume(root, registration_sha256=registration)
    assert result["outcome"]["answer"] == answer
    assert result["outcome"]["reason"] == reason
    assert result["outcome"]["direct_prediction"] == "yes"
    assert set(result["stages"]) == {"initial", "challenge"}
    assert len(launches) == (3 if kind == "supported" else 2)
    if kind == "supported":
        assert result["stages"]["challenge"]["recovery"]["status"] == "recovered"
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record_qa.resume(root, registration_sha256=registration) == result


def test_v1_registration_retains_original_hold_and_bytes(tmp_path, monkeypatch):
    request, initial, _ = initial_binary("supported")
    root, registration, argv = registered(tmp_path, request, protocol=record_qa.PROTOCOL)
    assert (
        record_qa.register(
            root,
            request["public"],
            record_coverage=[],
            argv=argv,
            cwd=tmp_path / "empty",
            timeout_seconds=10,
        )
        == registration
    )

    def model(command, *, input, **kwargs):
        assert input == record_qa.PREDICTION_PREFIX + io._canonical(request)
        return subprocess.CompletedProcess(command, 0, stream(initial), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    result = record_qa.resume(root, registration_sha256=registration)
    assert result["outcome"]["answer"] == "abstain"
    assert result["outcome"]["reason"] == "challenge_missing"
    assert set(result["stages"]) == {"initial"}


def test_native_challenge_rejects_request_for_another_prediction(tmp_path, monkeypatch):
    _, _, good = initial_binary("supported")
    _, _, wrong = initial_binary("shifted")
    encoded = io._canonical(good.prepare())
    digest = io._digest(encoded)
    slot = tmp_path / f"j-{digest[:24]}"
    slot.mkdir()
    stdin = record_qa.CHALLENGE_PREFIX + encoded
    (slot / "request.json").write_bytes(encoded)
    (slot / "stdin.txt").write_bytes(stdin)
    job = runner.InitialChallengeJob(slot, digest, io._digest(stdin), wrong)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    with pytest.raises(ValueError, match="frozen dialogue inputs"):
        runner.resume_first_attempt_batch([job], argv=["provider"], cwd=tmp_path, timeout_seconds=1)
