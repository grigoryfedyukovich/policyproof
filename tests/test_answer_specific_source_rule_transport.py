"""Exercise source-rule transport through the native first attempt and recovery."""

import subprocess
from json import loads

import pytest

from bench import answer_specific_directional_rule_qualification as directional
from bench import answer_specific_experiment_io as io
from bench import answer_specific_prediction_recovery as recovery
from bench import answer_specific_rule_qualification as review
from tests.test_answer_specific_prediction_recovery import START, stream
from tests.test_answer_specific_rule_qualification import draft, request


def job(tmp_path, protocol, *, wrong_slot=False, extra_prompt=b"", corrupt_request=False):
    seed = request("b")
    coverage = [
        {key: value for key, value in field.items() if key != "field_index"}
        for field in seed["fields"]
    ]
    module = directional if protocol in (directional.PROTOCOL, directional.PROTOCOL_V4) else review
    slot = tmp_path / ("j-" + "a" * 24)
    slot.mkdir()
    exact = module.prepare_review(
        seed["public"],
        semantic_target=seed["semantic_target"],
        record_coverage=coverage,
        review_id=seed["review_id"] if wrong_slot else slot.name,
        protocol=protocol,
    )
    proposed = draft(exact)
    if module is directional:
        rule, excerpt = proposed.pop("rule"), proposed.pop("policy_excerpt")
        proposed.pop("direction")
        condition = {"rule": rule}
        if protocol == directional.PROTOCOL_V4:
            condition["policy_excerpts"] = [excerpt]
        else:
            condition["policy_excerpt"] = excerpt
        proposed["necessary"] = proposed["sufficient"] = condition
    if corrupt_request:
        exact["prompt"] += " Report the target answer."
    raw = io._canonical(exact)
    stdin = recovery.SOURCE_RULE_REVIEW_PREFIX + extra_prompt + raw
    (slot / "request.json").write_bytes(raw)
    (slot / "stdin.txt").write_bytes(stdin)
    return (
        recovery.SourceRuleReviewJob(slot, io._digest(raw), io._digest(stdin)),
        io._canonical(proposed),
        stdin,
        {"argv": ["unused-provider"], "cwd": tmp_path, "timeout_seconds": 1},
    )


def forbid(*args, **kwargs):
    raise AssertionError("unexpected provider call")


def first(job, launch, *, dispatch=True):
    return recovery.resume_first_attempt_batch([job], **launch, dispatch=dispatch)["slots"][
        job.original.name
    ]


@pytest.mark.parametrize(
    "protocol", [review.PROTOCOL, review.PROTOCOL_V2, directional.PROTOCOL, directional.PROTOCOL_V4]
)
def test_source_rule_first_attempt_checks_and_replays_first_capture(
    tmp_path, monkeypatch, protocol
):
    source, reply, expected_payload, launch = job(tmp_path, protocol)
    assert first(source, launch, dispatch=False) == {"status": "untouched"}

    def provider(argv, *, input, **kwargs):
        assert argv == launch["argv"] and input == expected_payload
        return subprocess.CompletedProcess(argv, 0, stream(reply), b"")

    monkeypatch.setattr(recovery.subprocess, "run", provider)
    completed = first(source, launch)
    terminal_bytes = (source.original / "terminal.json").read_bytes()
    assert completed["status"] == "completed" and completed["terminal_sha256"] == io._digest(
        terminal_bytes
    )
    terminal = loads(terminal_bytes)
    assert terminal["answer"] == "source_rule_review" and terminal["accepted_transport"] is True
    assert (source.original / "response.json").read_bytes() == reply
    io.verify_capture_receipt(
        terminal["receipt"],
        request_bytes=(source.original / "request.json").read_bytes(),
        reply_bytes=reply,
    )
    assert loads(source.original.with_suffix(".lock").read_bytes())["stage"] == "source-rule-review"
    monkeypatch.setattr(recovery.subprocess, "run", forbid)
    assert first(source, launch) == completed
    assert (source.original / "terminal.json").read_bytes() == terminal_bytes


@pytest.mark.parametrize(
    "defect", ["wrong_slot", "extra_prompt", "corrupt_request", "ordinary_job"]
)
def test_source_rule_pre_dispatch_reconstructs_the_exact_value_free_request(
    tmp_path, monkeypatch, defect
):
    override = {"extra_prompt": b"Hidden value. "} if defect == "extra_prompt" else {defect: True}
    source, _, _, launch = job(
        tmp_path, review.PROTOCOL_V2, **({} if defect == "ordinary_job" else override)
    )
    if defect == "ordinary_job":
        source = recovery.PredictionJob(source.original, source.request_sha256, source.stdin_sha256)
    monkeypatch.setattr(recovery.subprocess, "run", forbid)
    with pytest.raises(ValueError):
        first(source, launch)
    assert not (source.original / "attempt.json").exists()


def test_native_source_rule_checks_semantics_beyond_schema(tmp_path, monkeypatch):
    source, raw, _, launch = job(tmp_path, directional.PROTOCOL)
    reply = loads(raw)
    reply["sufficient"]["rule"]["any_of"][0][1]["equals"] = "yes"
    incompatible = io._canonical(reply)
    monkeypatch.setattr(
        recovery.subprocess,
        "run",
        lambda argv, **kw: subprocess.CompletedProcess(
            argv,
            0,
            stream(incompatible),
            b"",
        ),
    )
    result = first(source, launch)
    terminal = loads((source.original / "terminal.json").read_bytes())
    assert result["status"] == "failure"
    assert terminal["error"] == "sufficient condition must imply the necessary condition"
    assert (source.original / "response.json").read_bytes() == incompatible
    assert "receipt" in terminal and terminal["accepted_transport"] is False


@pytest.mark.parametrize("outcome", ["recovered", "recovery_timeout", "timeout_with_reply"])
def test_native_source_rule_recovers_only_response_free_timeout_once(
    tmp_path, monkeypatch, outcome
):
    source, reply, payload, launch = job(tmp_path, directional.PROTOCOL)
    root = tmp_path / "recoveries"
    root.mkdir()
    calls = []

    def provider(argv, *, input, timeout, **kwargs):
        assert input == payload and type(timeout) is int and timeout == 1
        calls.append(input)
        if len(calls) == 1:
            events = stream(reply) if outcome == "timeout_with_reply" else START
            raise subprocess.TimeoutExpired(argv, timeout, output=events, stderr=b"")
        if outcome == "recovery_timeout":
            raise subprocess.TimeoutExpired(argv, timeout, output=START, stderr=b"")
        return subprocess.CompletedProcess(argv, 0, stream(reply), b"")

    monkeypatch.setattr(recovery.subprocess, "run", provider)
    initial = first(source, launch)
    assert initial["status"] == "failure"
    terminal = initial["terminal_sha256"]
    original = {p.name: p.read_bytes() for p in source.original.iterdir()}
    opts = {"terminal_sha256": terminal, **launch}
    pending = recovery.recover_source_rule_review(source, root, **opts, dispatch=False)
    if outcome == "timeout_with_reply":
        assert pending == {"status": "ineligible"}
        assert recovery.recover_source_rule_review(source, root, **opts) == pending
        assert len(calls) == 1 and not list(root.iterdir())
        return
    assert pending == {"status": "untouched"} and len(calls) == 1
    with pytest.raises(ValueError, match="frozen first attempt"):
        recovery.recover_source_rule_review(source, root, **{**opts, "timeout_seconds": 2})
    final = recovery.recover_source_rule_review(source, root, **opts)
    if outcome == "recovered":
        assert final["status"] == "recovered" and final["answer"] == "source_rule_review"
        assert (root / source.original.name / "response.json").read_bytes() == reply
    else:
        assert final["status"] == "failure" and final["error"] == "recovery_timeout"
    monkeypatch.setattr(recovery.subprocess, "run", forbid)
    assert recovery.recover_source_rule_review(source, root, **opts) == final
    assert recovery.recover_source_rule_review(source, root, **opts, dispatch=False) == final
    assert len(calls) == 2
    assert {p.name: p.read_bytes() for p in source.original.iterdir()} == original
