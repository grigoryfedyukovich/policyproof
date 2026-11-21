"""Exercise pinned publisher intake through the ordinary V4 runner."""

import copy
import subprocess
from dataclasses import replace
from hashlib import sha256
from json import loads
from pathlib import Path

import pytest

from bench import answer_specific_catalogue_records as catalogue
from bench import answer_specific_complete_record as complete
from bench import answer_specific_experiment_io as io
from bench import answer_specific_node_records as node
from bench import answer_specific_prediction_recovery as runner
from bench import answer_specific_record_qa_v1 as record
from bench import repair_evaluation_v2 as evaluation
from tests.test_answer_specific_complete_record import supported
from tests.test_answer_specific_prediction_recovery import forbid_dispatch, stream
from tests.test_answer_specific_review import raw

SCOPE = "the archived Node.js release index"


@pytest.mark.parametrize("body", [b'{"v":1,"v":2}', b'{"v":NaN}', b'{"v":Infinity}', b"\xff"])
def test_ambiguous_or_invalid_json_is_rejected_after_pin_check(body):
    with pytest.raises(ValueError):
        catalogue.load_json(body, sha256(body).hexdigest())


def test_different_bytes_cannot_be_interpreted_under_original_pin():
    with pytest.raises(ValueError, match="does not match"):
        catalogue.load_json(b"[]", sha256(b"[1]").hexdigest())


def register(tmp_path, body, *, upfront=True):
    snapshot_sha256 = sha256(body).hexdigest()
    facts = node.release_facts(
        body, snapshot_sha256=snapshot_sha256, version="v20.9.0", artifact="linux-x64", scope=SCOPE
    )
    public = {
        "id": "c-" + "8" * 24,
        "question": "May I select v20.9.0 for deployment?",
        "scenario": f"Use {SCOPE} to check release v20.9.0.",
        "policy_text": (
            "Select a release for deployment exactly when its index row has a named LTS "
            "designation and lists linux-x64."
        ),
    }
    target = evaluation.seal_target(
        public,
        {
            "meaning": "The questioner may select v20.9.0 for deployment.",
            "actor_description": "The person selecting the release.",
            "scope_description": f"Release v20.9.0 under {SCOPE}.",
            "identity": {
                "actor": "questioner",
                "composition": "single",
                "parts": [
                    {
                        "part_id": "deployment",
                        "action": {"source": "question", "quote": "select v20.9.0 for deployment"},
                        "polarity": "positive",
                        "mode": "permission",
                        "quantifier": "individual",
                        "scope": [{"source": "scenario", "quote": SCOPE}],
                    }
                ],
            },
        },
    )
    cwd = tmp_path / "empty"
    cwd.mkdir()
    digest, lookup = catalogue.register_catalogue(
        tmp_path,
        public,
        required=tuple((fact, public["policy_text"]) for fact in facts),
        semantic_target=target,
        argv=["test-provider"],
        cwd=cwd,
        timeout_seconds=10,
        upfront=upfront,
    )
    return digest, lookup


def test_complete_publisher_record_reaches_ordinary_fast_path(tmp_path, monkeypatch):
    body = b'[{"version":"v20.9.0","date":"2023-10-24","lts":"Iron","files":["linux-x64"]}]'
    digest, lookup = register(tmp_path, body)
    registration = loads((tmp_path / "registration.json").read_bytes())
    capture = complete.CompleteRecordCapture.model_validate(registration["complete_record"])
    prepared = complete.admit(registration["initial_request"], capture)
    assert prepared is not None and prepared.replies == ("yes", "yes")
    assert capture.receipt["request_sha256"] == lookup.lookup_sha256
    starts = []

    def model(command, *, input, **_):
        starts.append(input)
        assert input == (
            record.PREDICTION_PREFIX + prepared.instructions() + io._canonical(prepared.request)
        )
        candidate = supported(prepared, "yes")
        candidate["grounds"][0]["claim"] = "Selection requires a named LTS and linux-x64."
        candidate["grounds"][1]["claim"] = "The questioner specified this archived index."
        candidate["rationale"] = "Both release index tests are satisfied."
        return subprocess.CompletedProcess(command, 0, stream(raw(candidate)), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    result = record.resume(tmp_path, registration_sha256=digest)
    assert result["route"] == "complete_record"
    assert result["outcome"]["answer"] == "yes"
    assert len(starts) == 1
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record.resume(tmp_path, registration_sha256=digest) == result


def test_missing_publisher_fields_stay_unknown_in_scoped_fallback(tmp_path, monkeypatch):
    body = b'[{"version":"v20.9.0","date":"2023-10-24","files":["linux-x64"]}]'
    digest, lookup = register(tmp_path, body)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    received = []
    for expected in ("unknown", "yes"):
        pending = record.resume(tmp_path, registration_sha256=digest)
        assert pending["status"] == "waiting_for_reply"
        request = pending["request"]
        wrong_lookup = {**request, "lookup_sha256": "e" * 64}
        with pytest.raises(ValueError, match="different catalogue lookup"):
            lookup.scoped_reply(wrong_lookup)
        wrong_field = copy.deepcopy(request)
        wrong_field["fields"][0]["record_identity"]["subject"] = "Different release"
        with pytest.raises(ValueError, match="exact catalogue field"):
            lookup.scoped_reply(wrong_field)
        reply = lookup.scoped_reply(request)
        assert loads(reply)["fields"][0]["reply"] == expected
        received.append(
            io.capture_reply(Path(pending["reply_directory"]), pending["request_sha256"], reply)
        )
    result = record.resume(tmp_path, registration_sha256=digest)
    assert result["route"] == "reviewed_dialogue"
    assert result["required_record_receipts"] == received
    assert result["outcome"] == {"answer": "abstain", "reason": "scoped_record_unresolved"}
    assert not result["stages"]


def test_replacing_a_value_at_the_same_pinned_field_is_held(tmp_path, monkeypatch):
    body = b'[{"version":"v20.9.0","date":"2023-10-24","lts":"Iron","files":["linux-x64"]}]'
    digest, lookup = register(tmp_path, body, upfront=False)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    pending = record.resume(tmp_path, registration_sha256=digest)
    assert pending["status"] == "waiting_for_reply"
    payload = loads(lookup.scoped_reply(pending["request"]))
    assert payload["fields"][0]["reply"] == "yes"
    payload["fields"][0]["reply"] = "no"
    io.capture_reply(Path(pending["reply_directory"]), pending["request_sha256"], raw(payload))
    result = record.resume(tmp_path, registration_sha256=digest)
    assert result["outcome"] == {"answer": "abstain", "reason": "scoped_record_reply_invalid"}
    assert not result["stages"] and not result["required_record_receipts"]
    assert record.resume(tmp_path, registration_sha256=digest) == result


def test_automatic_resume_is_pinned_and_stops_after_a_decisive_reply(tmp_path, monkeypatch):
    body = b'[{"version":"v20.9.0","date":"2023-10-24","lts":false}]'
    digest, lookup = register(tmp_path, body)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    altered = replace(lookup, facts=(replace(lookup.facts[0], reply="yes"), lookup.facts[1]))
    with pytest.raises(ValueError, match="does not match the sealed registration"):
        catalogue.resume_catalogue(tmp_path, registration_sha256=digest, lookup=altered)
    assert set(tmp_path.iterdir()) == {tmp_path / "empty", tmp_path / "registration.json"}

    capture = io.capture_reply

    def first_publisher_wins(path, pin, payload):
        capture(path, pin, payload)
        return capture(path, pin, payload)

    monkeypatch.setattr(io, "capture_reply", first_publisher_wins)
    state = catalogue.resume_catalogue(
        tmp_path, registration_sha256=digest, lookup=lookup, dispatch=False
    )
    assert (state["status"], state["stage"]) == ("pending", "scoped-prediction")
    assert len(state["required_record_receipts"]) == 1
    assert not (tmp_path / "required-reply-2").exists()
    assert (
        catalogue.resume_catalogue(
            tmp_path, registration_sha256=digest, lookup=lookup, dispatch=False
        )
        == state
    )
