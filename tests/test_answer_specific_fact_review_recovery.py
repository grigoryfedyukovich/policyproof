"""Exercise sealed fact reviews through the public subprocess runner."""

import subprocess
import sys
from dataclasses import replace

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as runner
from tests.test_answer_specific_policy_qa_fact_clarification import scope_reply
from tests.test_answer_specific_policy_qa_one_sided_fact import one_sided_review
from tests.test_answer_specific_policy_qa_provisional_fact import with_review
from tests.test_answer_specific_policy_qa_unknown_fact import alternate_review, initial, resume
from tests.test_answer_specific_prediction_recovery import START, forbid_dispatch, stream
from tests.test_answer_specific_review import raw


def review_inputs(tmp_path, phase):
    if phase == "one-sided":
        args, captured, request, review = one_sided_review(tmp_path)
        return runner.FirstFactReviewInputs(*args, **captured), request, review
    args, captured = initial(tmp_path)
    if phase == "scope":
        args = (*args[:2], "no")
        followup = qa.prepare_fact_followup(*args, **captured)
        captured.update(resume(followup, tmp_path, "no"))
        inputs = runner.FirstFactReviewInputs(*args, **captured)
        request = inputs.prepare()
        review = scope_reply(request)
        review["yes_branch"]["support"] = "insufficient"
        return inputs, request, review
    inputs = runner.FirstFactReviewInputs(*args, **captured)
    request = inputs.prepare()
    review = alternate_review(request)
    if phase == "alternate":
        return inputs, request, review
    trusted = with_review(captured, request, review, tmp_path)
    exchange = qa.FirstFactExchange(
        *args, **trusted, followup_raw=None, trusted_followup_receipt=None
    )
    followup = qa.prepare_second_fact_followup(exchange, "no")
    parents = runner.SecondFactReviewInputs(exchange, "no", **resume(followup, tmp_path, "no"))
    request = parents.prepare()
    review = scope_reply(request)
    review.update(first_yes=dict(review["followup"]), first_no=dict(review["followup"]))
    return parents, request, review


def seal_job(tmp_path, parents, request, review):
    encoded = io._canonical(request)
    digest = io._digest(encoded)
    slot = tmp_path / ("j-" + digest[:24])
    slot.mkdir()
    payload = b"exact review prompt\n" + encoded
    (slot / "request.json").write_bytes(encoded)
    (slot / "stdin.txt").write_bytes(payload)
    argv = [
        sys.executable,
        "-c",
        f"import sys; assert sys.stdin.buffer.read()=={payload!r}; sys.stdout.buffer.write({stream(raw(review))!r})",
    ]
    job = runner.FactReviewJob(slot, digest, io._digest(payload), parents)
    return job, {"argv": argv, "cwd": tmp_path, "timeout_seconds": 10}


@pytest.mark.parametrize("phase", ["scope", "alternate", "final", "one-sided"])
def test_native_first_review_capture_rebuilds_request_and_replays(tmp_path, monkeypatch, phase):
    parents, request, review = review_inputs(tmp_path, phase)
    job, launch = seal_job(tmp_path, parents, request, review)
    result = runner.resume_first_attempt_batch([job], **launch)
    slot = result["slots"][job.original.name]
    assert slot["status"] == "completed"
    terminal = qa._strict((job.original / "terminal.json").read_bytes())
    assert terminal["answer"] == "scope_review"
    assert (job.original / "response.json").read_bytes() == raw(review)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert runner.resume_first_attempt_batch([job], **launch, dispatch=False) == result

    # A new reply and matching receipt still cannot replace the recorded message.
    changed = raw({**review, "question_excerpt": "Changed question"})
    (job.original / "response.json").write_bytes(changed)
    terminal["receipt"] = io._capture_receipt(job.request_sha256, changed)
    (job.original / "terminal.json").write_bytes(io._canonical(terminal))
    with pytest.raises(ValueError, match="no longer matches"):
        runner.resume_first_attempt_batch([job], **launch, dispatch=False)


def test_native_review_rejects_even_a_resealed_changed_request(tmp_path, monkeypatch):
    parents, request, review = review_inputs(tmp_path, "alternate")
    tampered = qa.legacy._seal(
        {
            **{key: val for key, val in request.items() if key != "request_sha256"},
            "prompt": "Changed",
        }
    )
    job, launch = seal_job(tmp_path, parents, tampered, review)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    with pytest.raises(ValueError, match="frozen dialogue inputs"):
        runner.resume_first_attempt_batch([job], **launch)
    assert not job.original.with_suffix(".lock").exists()


@pytest.mark.parametrize("phase", ["scope", "alternate", "one-sided"])
def test_native_review_recovers_only_once_after_pre_response_timeout(tmp_path, monkeypatch, phase):
    parents, request, review = review_inputs(tmp_path, phase)
    job, launch = seal_job(tmp_path, parents, request, review)
    root = tmp_path / "recoveries"
    root.mkdir()

    def time_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(launch["argv"], 10, output=START)

    with monkeypatch.context() as patch:
        patch.setattr(runner.subprocess, "run", time_out)
        original = runner.resume_first_attempt_batch([job], **launch)["slots"][job.original.name]
    assert original["status"] == "failure"
    frozen = {p.name: p.read_bytes() for p in job.original.iterdir()}
    opts = {"terminal_sha256": original["terminal_sha256"], **launch}
    with pytest.raises(ValueError, match="frozen first attempt"):
        runner.recover_fact_review(job, root, **{**opts, "timeout_seconds": 20})
    assert runner.recover_fact_review(job, root, **opts, dispatch=False) == {"status": "untouched"}
    recovered = runner.recover_fact_review(job, root, **opts)
    assert recovered["status"] == "recovered"
    assert recovered["answer"] == "scope_review"
    slot = root / job.original.name
    assert (slot / "stdin.txt").read_bytes() == frozen["stdin.txt"]
    assert frozen == {p.name: p.read_bytes() for p in job.original.iterdir()}

    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert runner.recover_fact_review(job, root, **opts) == recovered
    assert runner.recover_fact_review(job, root, **opts, dispatch=False) == recovered
    wrong_parents = replace(parents, reply="yes")
    expected = (
        "follow-up bytes and receipt require a definite reply"
        if phase == "one-sided"
        else "frozen dialogue inputs|does not bind"
    )
    with pytest.raises(ValueError, match=expected):
        runner.recover_fact_review(
            replace(job, parents=wrong_parents), root, **opts, dispatch=False
        )
    (slot / "response.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="no longer matches"):
        runner.recover_fact_review(job, root, **opts, dispatch=False)


def test_native_review_timeout_with_an_existing_model_reply_cannot_recover(tmp_path, monkeypatch):
    parents, request, review = review_inputs(tmp_path, "alternate")
    job, launch = seal_job(tmp_path, parents, request, review)

    def timeout_after_reply(*args, **kwargs):
        raise subprocess.TimeoutExpired(launch["argv"], 10, output=stream(raw(review)))

    monkeypatch.setattr(runner.subprocess, "run", timeout_after_reply)
    result = runner.resume_first_attempt_batch([job], **launch)["slots"][job.original.name]
    assert result["status"] == "failure"
    assert (job.original / "response.json").read_bytes() == raw(review)
    root = tmp_path / "recoveries"
    root.mkdir()
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert runner.recover_fact_review(
        job, root, terminal_sha256=result["terminal_sha256"], **launch
    ) == {"status": "ineligible"}
    assert not list(root.iterdir())
