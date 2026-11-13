"""Frozen file-based launcher for the unchanged exclusive raw-reply writer.

Workers invoke a fixed file, never transcribe a digest. Registration must freeze
and verify the launcher bytes before dispatch and again before accepting capture.
No executable permissions or Python bytes are changed.
"""

from __future__ import annotations

import hashlib
import re
import shlex
from pathlib import Path
from typing import Any

from bench import answer_specific_experiment_io as legacy

LAUNCHER_NAME = "capture-reply.sh"
PROTOCOL = "answer-specific-file-capture-launcher-v2"


def verify_capture_launcher(job_dir: Path, expected_launcher_sha256: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{64}", expected_launcher_sha256):
        raise ValueError("trusted launcher byte SHA-256 required")
    path = job_dir / LAUNCHER_NAME
    if job_dir.is_symlink() or not job_dir.is_dir() or path.is_symlink() or not path.is_file():
        raise ValueError("regular frozen launcher required")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected_launcher_sha256:
        raise ValueError("launcher bytes changed")


def prepare_capture_launcher(
    job_dir: Path, expected_request_sha256: str, *, python: Path, repo_root: Path
) -> dict[str, Any]:
    job_dir = job_dir.absolute()
    if job_dir.is_symlink() or not job_dir.is_dir():
        raise ValueError("pre-created regular job directory required")
    request = job_dir / "request.json"
    if request.is_symlink() or not request.is_file():
        raise ValueError("regular frozen request file required")
    if not python.is_absolute() or not repo_root.is_absolute():
        raise ValueError("absolute Python and repository paths required")
    command = legacy.capture_command(job_dir, expected_request_sha256, python=python)
    if hashlib.sha256(request.read_bytes()).hexdigest() != expected_request_sha256:
        raise ValueError("request bytes changed before launcher creation")
    data = (
        "#!/bin/sh\nset -eu\ncd " + shlex.quote(str(repo_root)) + "\nexec " + command + "\n"
    ).encode()
    path = job_dir / LAUNCHER_NAME
    with path.open("xb") as stream:
        stream.write(data)
    digest = hashlib.sha256(data).hexdigest()
    verify_capture_launcher(job_dir, digest)
    return {
        "protocol": PROTOCOL,
        "launcher_path": str(path),
        "launcher_sha256": digest,
        "request_byte_sha256": expected_request_sha256,
        "invocation": shlex.join(["sh", str(path)]),
    }
