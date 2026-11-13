"""File-based capture avoids hash transcription and preserves literal first bytes."""

import hashlib
import json
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from bench import answer_specific_experiment_launcher as L

ROOT = Path(__file__).resolve().parents[1]


def prepared(tmp_path):
    d = tmp_path / "parent with 'quotes' $(not-a-command)" / ("j-" + "b" * 24)
    d.mkdir(parents=True)
    data = b'{"public":{"id":"c-bbbbbbbbbbbbbbbbbbbbbbbb"}}'
    (d / "request.json").write_bytes(data)
    meta = L.prepare_capture_launcher(
        d, hashlib.sha256(data).hexdigest(), python=Path(sys.executable), repo_root=ROOT
    )
    return d, meta


@pytest.mark.parametrize(
    "payload",
    [
        b"not JSON",
        b"",
        b'{"answer":"yes","answer":"no"}',
        b'{"literal":"$(touch SHOULD_NOT_EXIST) `echo bad` $HOME"}\n',
    ],
)
def test_launcher_preserves_literal_payload_and_refuses_replacement(tmp_path, payload):
    d, meta = prepared(tmp_path)
    python = Path(sys.executable)
    before = (hashlib.sha256(python.read_bytes()).hexdigest(), stat.S_IMODE(python.stat().st_mode))
    L.verify_capture_launcher(d, meta["launcher_sha256"])
    result = subprocess.run(
        ["sh", meta["launcher_path"]], input=payload, cwd=tmp_path, capture_output=True
    )
    assert result.returncode == 0, result.stderr
    receipt = json.loads(result.stdout)
    assert receipt["raw_sha256"] == hashlib.sha256(payload).hexdigest()
    assert (d / "response.json").read_bytes() == payload
    again = subprocess.run(
        ["sh", meta["launcher_path"]], input=b"replacement", cwd=tmp_path, capture_output=True
    )
    assert again.returncode == 2 and (d / "response.json").read_bytes() == payload
    assert (
        hashlib.sha256(python.read_bytes()).hexdigest(),
        stat.S_IMODE(python.stat().st_mode),
    ) == before
    assert not (ROOT / "SHOULD_NOT_EXIST").exists()


def test_changed_request_fails_without_reply(tmp_path):
    d, meta = prepared(tmp_path)
    (d / "request.json").write_bytes(b"changed")
    result = subprocess.run(["sh", meta["launcher_path"]], input=b"first", capture_output=True)
    assert result.returncode == 2 and b"request bytes changed" in result.stderr
    assert not (d / "response.json").exists()


def test_launcher_is_exclusive_and_tamper_detected(tmp_path):
    d, meta = prepared(tmp_path)
    original = (d / L.LAUNCHER_NAME).read_bytes()
    with pytest.raises(FileExistsError):
        L.prepare_capture_launcher(
            d, meta["request_byte_sha256"], python=Path(sys.executable), repo_root=ROOT
        )
    assert (d / L.LAUNCHER_NAME).read_bytes() == original
    (d / L.LAUNCHER_NAME).write_bytes(original + b"#changed\n")
    with pytest.raises(ValueError, match="launcher bytes changed"):
        L.verify_capture_launcher(d, meta["launcher_sha256"])


@pytest.mark.parametrize("bad", ["abc", "z" * 64, "a" * 63])
def test_malformed_hash_rejected_before_creating_launcher(tmp_path, bad):
    d = tmp_path / ("j-" + "a" * 24)
    d.mkdir()
    (d / "request.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        L.prepare_capture_launcher(d, bad, python=Path(sys.executable), repo_root=ROOT)
    assert not (d / L.LAUNCHER_NAME).exists()


def test_request_and_launcher_symlinks_rejected(tmp_path):
    d, meta = prepared(tmp_path)
    req = d / "request.json"
    req.rename(d / "source.json")
    req.symlink_to(d / "source.json")
    result = subprocess.run(["sh", meta["launcher_path"]], input=b"first", capture_output=True)
    assert result.returncode == 2 and not (d / "response.json").exists()
    launcher = d / L.LAUNCHER_NAME
    launcher.rename(d / "source.sh")
    launcher.symlink_to(d / "source.sh")
    with pytest.raises(ValueError):
        L.verify_capture_launcher(d, meta["launcher_sha256"])


def test_response_symlink_not_overwritten(tmp_path):
    d, meta = prepared(tmp_path)
    target = tmp_path / "preserve"
    target.write_bytes(b"original")
    (d / "response.json").symlink_to(target)
    result = subprocess.run(["sh", meta["launcher_path"]], input=b"new", capture_output=True)
    assert result.returncode == 2 and target.read_bytes() == b"original"
