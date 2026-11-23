"""Exercise registration-owned source collection through local subprocesses."""

import shutil
import sys

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as runner
from bench import answer_specific_source_audit as audit
from bench import answer_specific_source_collection as collection

CHILD = """
import json
import sys

request = json.loads(sys.stdin.buffer.read().split(b'\\n', 1)[1])
replies = json.loads(sys.argv[1])
with open(sys.argv[2], 'a') as log:
    log.write(request['public']['id'] + '\\n')
reply = replies[request['public']['id']]
for event in (
    {'type': 'thread.started'},
    {'type': 'turn.started'},
    {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': json.dumps(reply)}},
    {'type': 'turn.completed'},
):
    print(json.dumps(event))
"""


def freeze(root, registration):
    raw = io._canonical(registration)
    (root / "registration.json").write_bytes(raw)
    return io._digest(raw)


def prepare_wave(tmp_path, *answers):
    root = tmp_path / "wave"
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    jobs = []
    replies = {}
    log = tmp_path / "launches.txt"
    for i, answer in enumerate(answers):
        public_id = f"c-{i:024x}"
        request = audit.prepare_source_review(
            {
                "id": public_id,
                "question": "Can I request a shift by email?",
                "scenario": "I am a registered volunteer.",
                "policy_text": "Registered volunteers may request a shift by email.",
            }
        )
        job = f"j-{i:024x}"
        directory = root / "jobs" / job
        directory.mkdir(parents=True)
        raw = io._canonical(request)
        payload = b"Source review\n" + raw
        (directory / "request.json").write_bytes(raw)
        (directory / "stdin.txt").write_bytes(payload)
        jobs.append(
            {"job": job, "request_sha256": io._digest(raw), "stdin_sha256": io._digest(payload)}
        )
        replies[public_id] = {
            "answer": "yes",
            "basis": "decisive",
            "yes_means": "I can request a shift by email.",
            "reason": "The policy permits registered volunteers to use email for a request.",
            "evidence_ids": [row["citation_id"] for row in request["citation_catalog"]],
            **answer,
        }
    registration = {
        "protocol": collection.PROTOCOL,
        "run_directory": str(root.resolve()),
        "cwd": str(cwd),
        "argv": [sys.executable, "-c", CHILD, io._canonical(replies).decode(), str(log)],
        "timeout_seconds": 10,
        "call_limit": len(jobs),
        "jobs": jobs,
    }
    return root, registration, log


def test_collect_and_replay_source_wave_with_failed_native_review(tmp_path):
    root, registration, log = prepare_wave(tmp_path, {}, {"basis": "missing_fact"})
    digest = freeze(root, registration)
    ledger = collection.resume_source_collection(root, registration_sha256=digest)
    ids = [j["job"] for j in registration["jobs"]]
    assert ledger["complete"]
    assert [ledger["slots"][job]["status"] for job in ids] == ["completed", "failure"]
    good, bad = (root / "jobs" / job for job in ids)
    reply = qa._strict((good / "response.json").read_bytes())
    assert reply["answer"] == "yes"
    end = qa._strict((bad / "terminal.json").read_bytes())
    assert "answer and basis disagree" in end["error"]
    assert (bad / "response.json").exists()
    assert collection.resume_source_collection(root, registration_sha256=digest) == ledger
    assert (root / "source-ledger.json").read_bytes() == io._canonical(ledger)
    assert len(log.read_text().splitlines()) == 2


@pytest.mark.parametrize("boundary", ["completion.json", "response.json", "terminal.json"])
def test_resume_source_wave_after_publication_interruption(tmp_path, monkeypatch, boundary):
    root, registration, log = prepare_wave(tmp_path, {}, {})
    digest = freeze(root, registration)
    publish = runner._publish
    with monkeypatch.context() as patch:

        def interrupt(path, content):
            if path.name == boundary:
                raise KeyboardInterrupt
            publish(path, content)

        patch.setattr(runner, "_publish", interrupt)
        with pytest.raises(KeyboardInterrupt):
            collection.resume_source_collection(root, registration_sha256=digest)

    slot = root / "jobs" / registration["jobs"][0]["job"]
    snapshot = {p.name: p.read_bytes() for p in slot.iterdir()}
    ledger = collection.resume_source_collection(root, registration_sha256=digest)
    assert ledger["complete"]
    assert ledger["slots"][slot.name]["status"] == (
        "interrupted" if boundary == "completion.json" else "completed"
    )
    assert all((slot / name).read_bytes() == raw for name, raw in snapshot.items())
    assert collection.resume_source_collection(root, registration_sha256=digest) == ledger
    assert len(set(log.read_text().splitlines())) == len(log.read_text().splitlines()) == 2


def test_registration_enforces_directory_budget_and_source_stage(tmp_path):
    root, registration, log = prepare_wave(tmp_path, {})
    digest = freeze(root, registration)
    clone = tmp_path / "other-run"
    shutil.copytree(root, clone)
    with pytest.raises(ValueError, match="another run directory"):
        collection.resume_source_collection(clone, registration_sha256=digest)
    digest = freeze(root, {**registration, "call_limit": 2})
    with pytest.raises(ValueError, match="call limit"):
        collection.resume_source_collection(root, registration_sha256=digest)
    job = registration["jobs"][0]
    path = root / "jobs" / job["job"]
    source = qa._strict((path / "request.json").read_bytes())
    raw = io._canonical(qa.prepare_prediction(source["public"]))
    (path / "request.json").write_bytes(raw)
    (path / "stdin.txt").write_bytes(raw)
    job.update(request_sha256=io._digest(raw), stdin_sha256=io._digest(raw))
    digest = freeze(root, registration)
    with pytest.raises(ValueError, match="source review request"):
        collection.resume_source_collection(root, registration_sha256=digest)
    assert not log.exists()


def test_sealed_source_ledger_cannot_reopen_missing_job(tmp_path):
    root, registration, log = prepare_wave(tmp_path, {})
    digest = freeze(root, registration)
    ledger = collection.resume_source_collection(root, registration_sha256=digest)
    assert ledger["complete"]
    slot = root / "jobs" / registration["jobs"][0]["job"]
    for path in slot.iterdir():
        if path.name not in {"request.json", "stdin.txt"}:
            path.unlink()
    with pytest.raises(ValueError, match="missing terminal evidence"):
        collection.resume_source_collection(root, registration_sha256=digest)
    assert len(log.read_text().splitlines()) == 1


def test_legacy_claim_keeps_source_wave_incomplete_without_reuse(tmp_path):
    root, registration, log = prepare_wave(tmp_path, {}, {})
    digest = freeze(root, registration)
    claimed = root / "jobs" / registration["jobs"][0]["job"]
    claim = claimed / "attempt.json"
    claim.write_bytes(b"legacy")
    ledger = collection.resume_source_collection(root, registration_sha256=digest)
    assert not ledger["complete"]
    assert ledger["slots"][claimed.name] == {"status": "ownership_unverified"}
    assert not (root / "source-ledger.json").exists()
    assert claim.read_bytes() == b"legacy"
    assert len(log.read_text().splitlines()) == 1
