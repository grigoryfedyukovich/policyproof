"""Verify the V4 receipt and release contract through register and resume."""

import copy
import subprocess
from pathlib import Path

import pytest

from bench import answer_specific_complete_record as complete
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as runner
from bench import answer_specific_record_qa_v1 as record
from tests.test_answer_specific_complete_record import completed, initial, lookup_for, supported
from tests.test_answer_specific_policy_qa_v1 import challenge, finding
from tests.test_answer_specific_prediction_recovery import forbid_dispatch, stream
from tests.test_answer_specific_review import raw


def register(tmp_path, request, plan, capture=None, *, pins=None):
    cwd = tmp_path / "empty"
    cwd.mkdir()
    return record.register(
        tmp_path,
        request["public"],
        record_coverage=request["record_coverage"],
        semantic_target=request["semantic_target"],
        source_snapshot_identity=request["source_snapshot_identity"],
        argv=["test-provider"],
        cwd=cwd,
        timeout_seconds=10,
        conjunctive_record_lookup=plan,
        complete_record=capture,
        scoped_reply_sha256s=pins,
    )


def submit(state, observed):
    assert state["status"] == "waiting_for_reply"
    data = raw({"fields": [observed]})
    return io.capture_reply(Path(state["reply_directory"]), state["request_sha256"], data)


def responses(prepared, answer, *, hold=False):
    candidate = raw(supported(prepared, answer))
    receipt = io._capture_receipt(io._digest(io._canonical(prepared.request)), candidate)
    checked = qa.validate_prediction(
        prepared.request, candidate, trusted_prediction_receipt=receipt
    )
    assert checked["status"] == "valid", checked
    scope = runner.InitialChallengeInputs(prepared.request, checked, receipt).prepare()
    result = challenge(prepared.request, checked)
    if hold:
        result.update(
            decision="abstain",
            findings=[
                finding(
                    prepared.request,
                    kind="unsupported_basis",
                    basis="invented_case_fact",
                    unsupported_proposition="The room has a separate reservation waiver.",
                    affected_component_ids=["g000"],
                )
            ],
        )
    return {
        record.PREDICTION_PREFIX
        + prepared.instructions()
        + io._canonical(prepared.request): candidate,
        record.CHALLENGE_PREFIX + io._canonical(scope): raw(result),
    }


@pytest.mark.parametrize(
    ("replies", "expected"),
    [
        (("no",), "no"),
        (("unknown", "no"), "no"),
        (("yes", "yes"), "yes"),
        (("yes", "unknown"), "abstain"),
    ],
)
def test_scoped_fallback_collects_only_needed_receipts(tmp_path, monkeypatch, replies, expected):
    request = initial()
    plan = lookup_for(request)
    digest = register(tmp_path, request, plan)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    receipts, facts = [], []
    state = record.resume(tmp_path, registration_sha256=digest)
    for index, value in enumerate(replies):
        assert state["stage"] == f"required-reply-{index + 1}"
        field = plan["fields"][index]
        assert state["request"]["fields"] == [field]
        assert state["request"]["lookup_sha256"] == io._digest(io._canonical(plan))
        observation = {**field, "reply": value}
        receipts.append(submit(state, observation))
        facts.append(observation)
        state = record.resume(tmp_path, registration_sha256=digest, dispatch=False)
    if expected == "abstain":
        assert state["outcome"] == {"answer": "abstain", "reason": "scoped_record_unresolved"}
        assert not state["stages"]
    else:
        retained = [facts[-1]] if expected == "no" else facts
        prepared = complete.prepare_answer(request, retained, reviewed=True)
        assert prepared is not None
        payloads = responses(prepared, expected)
        starts = []

        def model(command, *, input, **_):
            starts.append(input)
            return subprocess.CompletedProcess(command, 0, stream(payloads[input]), b"")

        monkeypatch.setattr(runner.subprocess, "run", model)
        state = record.resume(tmp_path, registration_sha256=digest)
        assert state["outcome"]["answer"] == expected
        assert state["outcome"]["reason"] == "retained_prediction"
        assert starts == list(payloads)
    assert state["required_record_receipts"] == receipts
    assert state["route"] == "reviewed_dialogue"
    if len(replies) == 1:
        assert not (tmp_path / "required-reply-2").exists()
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record.resume(tmp_path, registration_sha256=digest) == state


@pytest.mark.parametrize("key", ["subject", "scope", "snapshot"])
def test_wrong_observed_record_cannot_supply_a_no(tmp_path, monkeypatch, key):
    request = initial()
    plan = lookup_for(request)
    digest = register(tmp_path, request, plan)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    state = record.resume(tmp_path, registration_sha256=digest)
    original = plan["fields"][0]
    wrong = {**copy.deepcopy(original), "reply": "no"}
    if key == "snapshot":
        wrong["snapshot_sha256"] = "f" * 64
    else:
        wrong["record_identity"][key] = "a different record"
    submit(state, wrong)
    terminal = record.resume(tmp_path, registration_sha256=digest)
    assert terminal["outcome"] == {"answer": "abstain", "reason": "scoped_record_reply_invalid"}
    assert not terminal["stages"] and not terminal["required_record_receipts"]


def test_capture_from_another_snapshot_does_not_select_fast_path(tmp_path, monkeypatch):
    request = initial()
    plan = lookup_for(request)
    stale = complete.prepare_lookup(request, snapshot_sha256s=["f" * 64] * 2)
    digest = register(tmp_path, request, plan, completed(stale))
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    state = record.resume(tmp_path, registration_sha256=digest)
    assert state["status"] == "waiting_for_reply"
    assert state["request"]["fields"] == plan["fields"][:1]
    assert state["route"] == "reviewed_dialogue"


def test_capture_with_opposite_value_does_not_override_scoped_pins(tmp_path, monkeypatch):
    request = initial()
    plan = lookup_for(request)
    pins = tuple(
        io._digest(complete.scoped_reply_bytes({**field, "reply": "yes"}))
        for field in plan["fields"]
    )
    capture = completed(plan, ("no", "yes"))
    digest = register(tmp_path, request, plan, capture, pins=pins)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    state = record.resume(tmp_path, registration_sha256=digest)
    assert state["status"] == "waiting_for_reply"
    assert state["route"] == "reviewed_dialogue"
    assert state["request"]["fields"] == plan["fields"][:1]


@pytest.mark.parametrize("route", ["reviewed", "fast"])
def test_binary_cannot_reverse_the_proved_polarity(tmp_path, monkeypatch, route):
    request = initial()
    plan = lookup_for(request)
    first = {**plan["fields"][0], "reply": "no"}
    if route == "fast":
        capture = completed(plan, ("no", "yes"))
        prepared = complete.admit(request, capture)
        digest = register(tmp_path, request, plan, capture)
    else:
        prepared = complete.prepare_answer(request, [first], reviewed=True)
        digest = register(tmp_path, request, plan)
        submit(record.resume(tmp_path, registration_sha256=digest), first)
    assert prepared is not None
    body = supported(prepared, "yes")

    def model(command, *, input, **_):
        assert input == record.PREDICTION_PREFIX + prepared.instructions() + io._canonical(
            prepared.request
        )
        return subprocess.CompletedProcess(command, 0, stream(raw(body)), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    terminal = record.resume(tmp_path, registration_sha256=digest)
    assert terminal["outcome"] == {"answer": "abstain", "reason": "scoped_record_polarity_conflict"}
    assert len(terminal["stages"]) == 1


def test_scoped_binary_still_requires_independent_review(tmp_path, monkeypatch):
    request = initial()
    plan = lookup_for(request)
    digest = register(tmp_path, request, plan)
    first = {**plan["fields"][0], "reply": "no"}
    submit(record.resume(tmp_path, registration_sha256=digest), first)
    prepared = complete.prepare_answer(request, [first], reviewed=True)
    assert prepared is not None
    payloads = responses(prepared, "no", hold=True)

    def model(command, *, input, **_):
        return subprocess.CompletedProcess(command, 0, stream(payloads[input]), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    terminal = record.resume(tmp_path, registration_sha256=digest)
    assert terminal["outcome"]["answer"] == "abstain"
    assert terminal["outcome"]["reason"] == "answer_defect"
    assert set(terminal["stages"]) == {"scoped-prediction", "challenge"}
