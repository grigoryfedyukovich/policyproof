"""Opt-in blinding preflight and literal-byte first-response persistence.

This boundary never dispatches, parses model replies, changes legacy contracts,
or infers a reference. Capture uses only the standard library.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import json
import os
import re
import shlex
import sys
import tempfile
from pathlib import Path
from typing import Any

CASE_PATTERN = r"c-[a-f0-9]{24}"
JOB_PATTERN = r"j-[a-f0-9]{24}"
_SHA_PATTERN = r"[a-f0-9]{64}"
_CAPTURE_PROTOCOL = "answer-specific-first-reply-bytes-v1"
_PRIVATE_KEYS = {
    "gold",
    "expected_answer",
    "reference",
    "reference_answer",
    "literal_reference",
    "qualified_reference",
    "original_reference",
    "mapping_reason",
    "prior_score",
    "correctness",
    "operator_correctness",
    "evaluator",
    "private_mapping",
    "mechanism",
    "family",
    "case_provenance",
    "answer_bundle",
    "estimate_bundle",
    "revision_bundle",
    "bound_target",
    "target_request",
    "base_proposal_request",
    "arm",
}


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def blind_public_cases(
    cases: list[dict[str, Any]], *, private_seed: str
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Replace only public IDs, before any source/target request is sealed.

    Keep the seed and returned mapping evaluator-side. Source text, questions and
    scenarios are not rewritten, and original identities remain in the mapping.
    """

    if not re.fullmatch(_SHA_PATTERN, private_seed):
        raise ValueError("private_seed needs 32 bytes encoded as lowercase hex")
    if not cases:
        raise ValueError("nonempty public cases required")
    public, mapping = [], []
    original_ids, model_ids = set(), set()
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"id", "policy_text", "question", "scenario"}:
            raise ValueError("public cases require exactly id/policy_text/question/scenario")
        if any(not isinstance(v, str) for v in case.values()):
            raise ValueError("public case fields must be strings")
        if not all(case[k].strip() for k in ("id", "policy_text", "question")):
            raise ValueError("id, policy and question must be nonempty")
        if case["id"] in original_ids:
            raise ValueError("duplicate original case id")
        original_ids.add(case["id"])
        alias = (
            "c-"
            + hmac.new(
                bytes.fromhex(private_seed), case["id"].encode("utf-8"), hashlib.sha256
            ).hexdigest()[:24]
        )
        if alias in model_ids:
            raise ValueError("opaque case identity collision")
        model_ids.add(alias)
        blinded = copy.deepcopy(case)
        blinded["id"] = alias
        public.append(blinded)
        mapping.append(
            {
                "original_id": case["id"],
                "model_id": alias,
                "original_public_sha256": _digest(_canonical(case)),
                "blinded_public_sha256": _digest(_canonical(blinded)),
            }
        )
    return public, mapping


def check_model_request(request: dict[str, Any]) -> None:
    """Reject descriptive public IDs and structural evaluator-data leakage.

    Response schemas legitimately describe reference output fields for source
    authors; schema definitions are not instance data. This structural check is
    not a semantic detector of hints hidden in prompts, source text or schemas.
    """

    public = request.get("public")
    if not isinstance(public, dict) or not isinstance(public.get("id"), str):
        raise ValueError("model request needs its public case")
    if not re.fullmatch(CASE_PATTERN, public["id"]):
        raise ValueError("model-visible case id must be opaque")

    def check(value: Any) -> None:
        if isinstance(value, dict):
            if _PRIVATE_KEYS & value.keys():
                raise ValueError("evaluator-only field in model-visible instance data")
            for item in value.values():
                check(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                check(item)

    for key, value in request.items():
        if key not in {"response_schema", "schema"}:
            check({key: value})


def _capture_receipt(request_sha256: str, raw: bytes) -> dict[str, Any]:
    return {
        "protocol": _CAPTURE_PROTOCOL,
        "request_sha256": request_sha256,
        "raw_sha256": _digest(raw),
        "raw_bytes": len(raw),
    }


def verify_capture_receipt(
    receipt: dict[str, Any], *, request_bytes: bytes, reply_bytes: bytes
) -> None:
    """Verify an evaluator-trusted capture receipt against the literal bytes."""
    expected = _capture_receipt(_digest(request_bytes), reply_bytes)
    if (
        not isinstance(receipt, dict)
        or type(receipt.get("raw_bytes")) is not int
        or receipt != expected
    ):
        raise ValueError("capture receipt does not bind the request and reply bytes")


def capture_reply(job_dir: Path, expected_request_sha256: str, raw: bytes) -> dict[str, Any]:
    """Persist exact first bytes to a fixed response path, without JSON decoding.

    Publish only after the full reply is written and closed. Preserve existing
    responses, including symlinks, and retain empty or malformed reply bytes for
    downstream validation.
    """

    if not re.fullmatch(_SHA_PATTERN, expected_request_sha256):
        raise ValueError("trusted request byte SHA-256 required")
    if not re.fullmatch(JOB_PATTERN, job_dir.name):
        raise ValueError("model-visible job directory must be opaque")
    if job_dir.is_symlink() or not job_dir.is_dir():
        raise ValueError("pre-created regular job directory required")
    request_path = job_dir / "request.json"
    if request_path.is_symlink() or not request_path.is_file():
        raise ValueError("regular frozen request file required")
    if _digest(request_path.read_bytes()) != expected_request_sha256:
        raise ValueError("request bytes changed before capture")
    if not isinstance(raw, bytes):
        raise TypeError("capture needs literal bytes")
    response_path = job_dir / "response.json"
    with tempfile.NamedTemporaryFile(dir=job_dir, prefix=".response.json-", delete=False) as stream:
        staged = Path(stream.name)
        try:
            stream.write(raw)
            stream.close()
            os.link(staged, response_path)
        except FileExistsError as error:
            raise FileExistsError(error.errno, error.strerror, str(response_path)) from None
        finally:
            staged.unlink(missing_ok=True)
    return _capture_receipt(expected_request_sha256, raw)


def capture_command(job_dir: Path, expected_request_sha256: str, *, python: Path) -> str:
    """Fixed shell command; callers supply reply bytes via a quoted stdin heredoc.

    Never splice the reply into Python source or an unquoted shell interpolation.
    Run from the repository root so the module is available. No permissions or
    executable contents are changed.
    """

    if not re.fullmatch(JOB_PATTERN, job_dir.name) or not re.fullmatch(
        _SHA_PATTERN, expected_request_sha256
    ):
        raise ValueError("opaque job path and trusted request hash required")
    return shlex.join(
        [
            str(python),
            "-B",
            "-m",
            "bench.answer_specific_experiment_io",
            "capture",
            "--job-dir",
            str(job_dir),
            "--request-sha256",
            expected_request_sha256,
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["capture"])
    parser.add_argument("--job-dir", required=True, type=Path)
    parser.add_argument("--request-sha256", required=True)
    args = parser.parse_args()
    try:
        receipt = capture_reply(args.job_dir, args.request_sha256, sys.stdin.buffer.read())
    except (OSError, ValueError, TypeError) as error:
        parser.exit(2, str(error) + "\n")
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
