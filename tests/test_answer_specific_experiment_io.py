"""Uncued identities and exclusive capture of potentially troublesome raw bytes."""

import copy
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from bench import answer_specific_experiment_io as io

SEED = "ab" * 32
PUBLIC = {
    "id": "pension-sufficient-yes",
    "policy_text": "A reference to an exemption is public text.",
    "question": "Is it allowed?",
    "scenario": "Unknown facts stay unknown.",
}


def job(tmp_path):
    d = tmp_path / ("j-" + "a" * 24)
    d.mkdir()
    data = b'{"public":{"id":"c-aaaaaaaaaaaaaaaaaaaaaaaa"}}'
    (d / "request.json").write_bytes(data)
    return d, hashlib.sha256(data).hexdigest()


def test_blinding_preserves_exact_public_content_and_private_identity():
    original = copy.deepcopy(PUBLIC)
    blinded, mapping = io.blind_public_cases([PUBLIC], private_seed=SEED)
    assert PUBLIC == original
    assert re.fullmatch(io.CASE_PATTERN, blinded[0]["id"])
    assert {k: v for k, v in blinded[0].items() if k != "id"} == {
        k: v for k, v in PUBLIC.items() if k != "id"
    }
    assert mapping[0]["original_id"] == PUBLIC["id"]
    assert mapping[0]["model_id"] == blinded[0]["id"]
    assert io.blind_public_cases([PUBLIC], private_seed=SEED) == (blinded, mapping)
    assert io.blind_public_cases([PUBLIC], private_seed="cd" * 32)[0] != blinded
    blinded[0]["question"] = "changed"
    assert PUBLIC == original


def test_blinding_rejects_accidental_evaluator_fields_and_duplicates():
    with pytest.raises(ValueError, match="exactly"):
        io.blind_public_cases([{**PUBLIC, "reference": "yes"}], private_seed=SEED)
    with pytest.raises(ValueError, match="duplicate"):
        io.blind_public_cases([PUBLIC, PUBLIC], private_seed=SEED)


def test_model_preflight_distinguishes_schema_and_public_text_from_private_data():
    public = io.blind_public_cases([PUBLIC], private_seed=SEED)[0][0]
    request = {
        "public": public,
        "response_schema": {"properties": {"literal_reference": {"type": "string"}}},
    }
    io.check_model_request(request)
    for key in ["reference", "mechanism", "arm", "private_mapping", "answer_bundle"]:
        with pytest.raises(ValueError, match="evaluator-only"):
            io.check_model_request({**request, "payload": {key: "private"}})
    with pytest.raises(ValueError, match="opaque"):
        io.check_model_request({**request, "public": PUBLIC})


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"not JSON",
        b"{\"text\":\"apostrophe' and triple quotes '''\"}\n",
        b'{"text":"$(touch SHOULD_NOT_EXIST) `command` $HOME \\n"}',
        b'\xef\xbb\xbf{"answer":"yes"}\\n',
    ],
)
def test_capture_preserves_exact_bytes_and_refuses_second_response(tmp_path, raw):
    d, h = job(tmp_path)
    receipt = io.capture_reply(d, h, raw)
    assert (d / "response.json").read_bytes() == raw
    assert receipt["raw_sha256"] == hashlib.sha256(raw).hexdigest()
    assert receipt["raw_bytes"] == len(raw)
    io.verify_capture_receipt(
        receipt, request_bytes=(d / "request.json").read_bytes(), reply_bytes=raw
    )
    with pytest.raises(FileExistsError) as error:
        io.capture_reply(d, h, b"replacement")
    assert error.value.filename == str(d / "response.json")
    assert error.value.filename2 is None
    assert (d / "response.json").read_bytes() == raw


def test_capture_publishes_only_after_full_reply_is_written(tmp_path, monkeypatch):
    d, h = job(tmp_path)
    response = d / "response.json"
    raw = b'{"fields":[{"reply":"no"}]}'
    link = io.os.link
    staged_replies = []

    def observe_before_publish(staged, path):
        assert path == response
        with pytest.raises(FileNotFoundError):
            response.read_bytes()
        staged_replies.append(staged.read_bytes())
        link(staged, path)

    monkeypatch.setattr(io.os, "link", observe_before_publish)
    receipt = io.capture_reply(d, h, raw)
    assert staged_replies == [raw]
    assert response.read_bytes() == raw
    assert receipt["raw_bytes"] == len(raw)
    assert set(d.iterdir()) == {d / "request.json", response}


def test_verify_capture_receipt_rejects_different_bytes_and_malformed_receipts(tmp_path):
    d, h = job(tmp_path)
    request = (d / "request.json").read_bytes()
    receipt = io.capture_reply(d, h, b"x")
    for entry, request_bytes, reply in [
        (receipt, request + b"\n", b"x"),
        (receipt, request, b"y"),
        ({**receipt, "raw_bytes": True}, request, b"x"),
        ({**receipt, "raw_bytes": 2}, request, b"x"),
        ({**receipt, "other": None}, request, b"x"),
    ]:
        with pytest.raises(ValueError, match="capture receipt does not bind"):
            io.verify_capture_receipt(entry, request_bytes=request_bytes, reply_bytes=reply)


def test_capture_binds_frozen_request_and_rejects_response_symlink(tmp_path):
    d, h = job(tmp_path)
    (d / "request.json").write_bytes(b"changed request")
    with pytest.raises(ValueError, match="request bytes changed"):
        io.capture_reply(d, h, b"first")
    assert not (d / "response.json").exists()
    h = hashlib.sha256((d / "request.json").read_bytes()).hexdigest()
    target = tmp_path / "preserve-me"
    target.write_bytes(b"original")
    (d / "response.json").symlink_to(target)
    with pytest.raises(FileExistsError):
        io.capture_reply(d, h, b"replacement")
    assert target.read_bytes() == b"original"


def test_capture_rejects_request_symlink_without_creating_reply(tmp_path):
    d, h = job(tmp_path)
    target = tmp_path / "request-copy.json"
    (d / "request.json").rename(target)
    (d / "request.json").symlink_to(target)
    with pytest.raises(ValueError, match="regular frozen request"):
        io.capture_reply(d, h, b"first")
    assert not (d / "response.json").exists()


def test_cli_quoted_stdin_handles_payload_without_executing_it(tmp_path):
    parent = tmp_path / "space and 'quote"
    parent.mkdir()
    d, h = job(parent)
    marker = tmp_path / "should-not-exist"
    raw = (
        json.dumps(
            {
                "text": "can't break Python with '''; $(touch "
                + str(marker)
                + "); `pwd`; $HOME; 雪; \\n",
            },
            ensure_ascii=False,
        ).encode()
        + b"\n"
    )
    command = io.capture_command(d, h, python=Path(sys.executable))
    # The raw reply is literal stdin, never an executable expression.
    result = subprocess.run(
        command + " <<'PP_RAW_END'\n" + raw.decode() + "PP_RAW_END\n",
        shell=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert (d / "response.json").read_bytes() == raw
    assert json.loads(result.stdout)["raw_sha256"] == hashlib.sha256(raw).hexdigest()
    assert not marker.exists()
    again = subprocess.run(command, input=b"replacement", shell=True, capture_output=True)
    assert again.returncode == 2
    assert (d / "response.json").read_bytes() == raw


def test_capture_rejects_descriptive_job_path_before_writing(tmp_path):
    d = tmp_path / "sufficient-positive"
    d.mkdir()
    data = b"{}"
    (d / "request.json").write_bytes(data)
    with pytest.raises(ValueError, match="opaque"):
        io.capture_reply(d, hashlib.sha256(data).hexdigest(), b"first")
    assert not (d / "response.json").exists()
