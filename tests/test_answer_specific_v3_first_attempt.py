"""Exercise the sealed first-attempt entry point for V3 proposals and challenges."""

import subprocess
import sys

import pytest

from bench import answer_specific_challenge_v31 as atomic
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as recovery
from bench import answer_specific_review_v3 as review
from tests.test_answer_specific_prediction_recovery import START, forbid_dispatch, stream
from tests.test_answer_specific_review_v3 import PUBLIC, proposal_value


def prepare_slot(root, digit, request, response):
    directory = root / ("j-" + digit * 24)
    directory.mkdir()
    request_bytes = io._canonical(request)
    prompt = b"Review the supplied text only.\n" + request_bytes
    (directory / "request.json").write_bytes(request_bytes)
    (directory / "stdin.txt").write_bytes(prompt)
    args = (directory, io._digest(request_bytes), io._digest(prompt))
    argv = [
        sys.executable,
        "-c",
        f"import sys; assert sys.stdin.buffer.read() == {prompt!r}; "
        f"sys.stdout.buffer.write({stream(response)!r})",
    ]
    return args, argv


@pytest.mark.parametrize(
    "protocol", [review.CHALLENGE_PROTOCOL, atomic.PROTOCOL, atomic.CONDITIONAL_PROTOCOL]
)
def test_run_and_replay_a_v3_proposal_and_its_bound_challenge(tmp_path, protocol):
    request = review.prepare_proposal({**PUBLIC, "id": "c-" + "1" * 24})
    response = io._canonical(proposal_value(request))
    args, argv = prepare_slot(tmp_path, "1", request, response)
    proposal = recovery.PredictionJob(*args)

    def resume(job, argv, *, dispatch=True):
        return recovery.resume_first_attempt_batch(
            [job],
            argv=argv,
            cwd=tmp_path,
            timeout_seconds=10,
            dispatch=dispatch,
            stage="proposal-v3",
        )

    initial = resume(proposal, argv)
    assert initial["complete"] and initial["slots"][proposal.original.name]["status"] == "completed"
    assert resume(proposal, argv) == initial
    terminal = qa._strict((proposal.original / "terminal.json").read_bytes())
    captured = (proposal.original / "response.json").read_bytes()
    assert captured == response and terminal["answer"] == "yes"
    parents = recovery.V3ChallengeInputs(
        io._canonical(request), captured, terminal["receipt"], protocol=protocol
    )
    challenge = parents.prepare()
    challenge_response = (
        b'{"issues":[],"blocker_assessments":[]}'
        if protocol == review.CHALLENGE_PROTOCOL
        else b'{"issues":[],"uncertainty_assessments":{}}'
    )
    challenge_args, challenge_argv = prepare_slot(tmp_path, "2", challenge, challenge_response)
    followup = recovery.V3ChallengeJob(*challenge_args, parents)
    with pytest.raises(ValueError):
        resume(recovery.PredictionJob(*challenge_args), challenge_argv, dispatch=False)
    assert not (followup.original / "attempt.json").exists()
    reviewed = resume(followup, challenge_argv)
    assert (
        reviewed["complete"] and reviewed["slots"][followup.original.name]["status"] == "completed"
    )
    assert (followup.original / "response.json").read_bytes() == challenge_response
    assert resume(followup, challenge_argv) == reviewed

    equivalent_new_bytes = response + b"\n"
    different = recovery.V3ChallengeInputs(
        io._canonical(request),
        equivalent_new_bytes,
        io._capture_receipt(proposal.request_sha256, equivalent_new_bytes),
        protocol=protocol,
    )
    with pytest.raises(ValueError, match="frozen dialogue"):
        resume(recovery.V3ChallengeJob(*challenge_args, different), challenge_argv, dispatch=False)


def test_v3_transport_preserves_first_invalid_json_without_relaunching(tmp_path):
    request = review.prepare_proposal({**PUBLIC, "id": "c-" + "2" * 24})
    response = b'{"answer":"no",' + io._canonical(proposal_value(request))[1:]
    args, argv = prepare_slot(tmp_path, "1", request, response)
    job = recovery.PredictionJob(*args)
    opts = dict(argv=argv, cwd=tmp_path, timeout_seconds=10, stage="proposal-v3")
    initial = recovery.resume_first_attempt_batch([job], **opts)
    assert initial["complete"] and initial["slots"][job.original.name]["status"] == "failure"
    assert (job.original / "response.json").read_bytes() == response
    before = (job.original / "attempt.json").read_bytes()
    assert recovery.resume_first_attempt_batch([job], **opts) == initial
    assert (job.original / "attempt.json").read_bytes() == before
    root = tmp_path / "recoveries"
    root.mkdir()
    launch = {key: opts[key] for key in ("argv", "cwd", "timeout_seconds")}
    terminal_sha256 = initial["slots"][job.original.name]["terminal_sha256"]
    assert recovery.recover_v3_timeout(job, root, terminal_sha256=terminal_sha256, **launch) == {
        "status": "ineligible"
    }
    assert not list(root.iterdir())


@pytest.mark.parametrize("protocol", [None, review.CHALLENGE_PROTOCOL, atomic.SHAPE_PROTOCOL])
def test_v3_timeout_replays_same_request_once_after_response_free_failure(tmp_path, monkeypatch, protocol):
    proposal = review.prepare_proposal({**PUBLIC, "id": "c-" + "3" * 24})
    proposal_bytes = io._canonical(proposal)
    proposal_reply = io._canonical(proposal_value(proposal))
    if protocol is None:
        request = proposal
        expected_reply = proposal_reply
        expected_answer = "yes"
        args, argv = prepare_slot(tmp_path, "3", request, expected_reply)
        job = recovery.PredictionJob(*args)
    else:
        receipt = io._capture_receipt(io._digest(proposal_bytes), proposal_reply)
        parents = recovery.V3ChallengeInputs(proposal_bytes, proposal_reply, receipt, protocol=protocol)
        request = parents.prepare()
        expected_reply = (
            b'{"issues":[],"blocker_assessments":[]}'
            if protocol == review.CHALLENGE_PROTOCOL
            else b'{"issues":[],"uncertainty_assessments":{}}'
        )
        expected_answer = "challenge-v3"
        args, argv = prepare_slot(tmp_path, "3", request, expected_reply)
        job = recovery.V3ChallengeJob(*args, parents)

    launch = {"argv": argv, "cwd": tmp_path, "timeout_seconds": 10}

    def timed_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(argv, 10, output=START)

    with monkeypatch.context() as patch:
        patch.setattr(recovery.subprocess, "run", timed_out)
        first = recovery.resume_first_attempt_batch([job], stage="proposal-v3", **launch)
    original = first["slots"][job.original.name]
    assert original["status"] == "failure"
    saved = {p.name: p.read_bytes() for p in job.original.iterdir()}
    root = tmp_path / "recoveries"
    root.mkdir()
    options = {**launch, "terminal_sha256": original["terminal_sha256"]}

    with pytest.raises(ValueError, match="frozen first-stage binding"):
        recovery.recover_v3_timeout(job, root, **(options | {"timeout_seconds": 20}))
    if protocol is not None:
        alternate = proposal_reply + b"\n"
        alternate_parents = recovery.V3ChallengeInputs(
            proposal_bytes, alternate, io._capture_receipt(io._digest(proposal_bytes), alternate),
            protocol=protocol,
        )
        with pytest.raises(ValueError, match="frozen dialogue inputs"):
            recovery.recover_v3_timeout(recovery.V3ChallengeJob(*args, alternate_parents), root, **options)
    assert recovery.recover_v3_timeout(job, root, **options, dispatch=False) == {"status": "untouched"}
    assert not list(root.iterdir())

    recovered = recovery.recover_v3_timeout(job, root, **options)
    assert recovered["status"] == "recovered" and recovered["answer"] == expected_answer
    assert (root / job.original.name / "response.json").read_bytes() == expected_reply
    assert {p.name: p.read_bytes() for p in job.original.iterdir()} == saved
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    assert recovery.recover_v3_timeout(job, root, **options) == recovered
