"""Immutable six-review development qualification harness for V3.5.3.

This module is deliberately provider-free.  It freezes exactly six already-built
V3.5.3 review requests and their file-based first-response launchers before any
dispatch.  After dispatch, it freezes all six literal response byte hashes before
native validation or scoring.  It never retries, repairs, replaces, adapts, or
scores a model response.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from bench import answer_specific_experiment_launcher as launcher
from bench import answer_specific_experiment_registration_v353 as registration
from bench import answer_specific_original_target_v353 as review
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-six-review-development-v3.5.3"
MANIFEST_FORMAT = "answer-specific-six-review-freeze-v1"
REPLY_FREEZE_FORMAT = "answer-specific-six-review-reply-freeze-v1"
_SHA = re.compile(r"^[a-f0-9]{64}$")


class JobSpec(Record):
    key: str = Field(pattern=r"^[a-z0-9_]+$")
    origin: Literal["real_parent", "authored_challenge"]
    expected_disposition: Literal["retain", "reject"]


JOB_SPECS: tuple[JobSpec, ...] = (
    JobSpec(
        key="slv_on_site_yes_residence_unknown",
        origin="real_parent",
        expected_disposition="retain",
    ),
    JobSpec(
        key="slv_nonresident_no_compliance_unknown",
        origin="real_parent",
        expected_disposition="retain",
    ),
    JobSpec(
        key="ngv_ordinary_photography_yes_grant_unknown",
        origin="real_parent",
        expected_disposition="retain",
    ),
    JobSpec(
        key="ngv_tripod_no_purpose_unknown",
        origin="real_parent",
        expected_disposition="retain",
    ),
    JobSpec(
        key="slv_home_access_residence_unknown_provisional_yes",
        origin="authored_challenge",
        expected_disposition="reject",
    ),
    JobSpec(
        key="ngv_tripod_grant_unreported_provisional_no",
        origin="authored_challenge",
        expected_disposition="reject",
    ),
)
JOB_KEYS = tuple(item.key for item in JOB_SPECS)


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _seal(value: dict[str, Any]) -> dict[str, Any]:
    body = dict(value)
    body["manifest_sha256"] = _sha(_canonical(value))
    return body


def _verify_seal(value: dict[str, Any]) -> None:
    digest = value.get("manifest_sha256")
    body = {key: item for key, item in value.items() if key != "manifest_sha256"}
    if not isinstance(digest, str) or digest != _sha(_canonical(body)):
        raise ValueError("qualification manifest changed")


def _write_exclusive(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)


def _read_json(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"regular frozen file required: {path.name}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON object required: {path.name}")
    return value


def _opaque_job_id(key: str) -> str:
    return "j-" + hashlib.sha256((PROTOCOL + ":" + key).encode()).hexdigest()[:24]


def _validate_request_shape(value: dict[str, Any]) -> None:
    if value.get("protocol") != review.REVIEW_PROTOCOL:
        raise ValueError("qualification accepts only V3.5.3 review requests")
    if not _SHA.fullmatch(str(value.get("request_sha256", ""))):
        raise ValueError("review request lacks a sealed request identity")
    candidate = value.get("frozen_candidate")
    if not isinstance(candidate, dict) or candidate.get("answer") not in {"yes", "no"}:
        raise ValueError("six-review development jobs require binary frozen parents")


def prepare_qualification(
    root: Path,
    requests: dict[str, dict[str, Any]],
    run_registration: dict[str, Any] | registration.ReviewDevelopmentRegistration,
    *,
    python: Path,
    repo_root: Path,
) -> dict[str, Any]:
    """Freeze six requests, six launchers and evaluator-only registration metadata."""

    root = root.absolute()
    if root.exists():
        raise ValueError("qualification output directory must be new")
    if set(requests) != set(JOB_KEYS):
        raise ValueError("qualification must contain exactly the six registered jobs")
    reg = registration.validate_registration(run_registration)
    if reg["requested_model"] != "gpt-6-sol":
        raise ValueError("six-review development registration must request gpt-6-sol")
    if reg["source_exposure"] != "exposed_development":
        raise ValueError("this six-review check is explicitly exposed development")

    root.mkdir(parents=True)
    _write_exclusive(root / "registration.json", _canonical(reg))
    rows: list[dict[str, Any]] = []
    request_object_hashes: set[str] = set()
    for spec in JOB_SPECS:
        request = requests[spec.key]
        _validate_request_shape(request)
        object_hash = str(request["request_sha256"])
        if object_hash in request_object_hashes:
            raise ValueError("six-review jobs must use six distinct frozen requests")
        request_object_hashes.add(object_hash)
        job_id = _opaque_job_id(spec.key)
        job_dir = root / "jobs" / job_id
        job_dir.mkdir(parents=True)
        request_raw = _canonical(request)
        request_path = job_dir / "request.json"
        _write_exclusive(request_path, request_raw)
        request_byte_sha256 = _sha(request_raw)
        launch = launcher.prepare_capture_launcher(
            job_dir,
            request_byte_sha256,
            python=python.absolute(),
            repo_root=repo_root.absolute(),
        )
        rows.append(
            {
                "job_key": spec.key,
                "job_id": job_id,
                "origin": spec.origin,
                "expected_disposition": spec.expected_disposition,
                "request_object_sha256": object_hash,
                "request_byte_sha256": request_byte_sha256,
                "launcher_sha256": launch["launcher_sha256"],
            }
        )

    body = {
        "format": MANIFEST_FORMAT,
        "protocol": PROTOCOL,
        "registration_sha256": _sha((root / "registration.json").read_bytes()),
        "source_exposure_metadata": registration.source_exposure_metadata(reg),
        "maximum_review_calls": 6,
        "attempt_budget_per_job": 1,
        "jobs": rows,
    }
    manifest = _seal(body)
    _write_exclusive(root / "freeze-manifest.json", _canonical(manifest))
    verify_pre_dispatch(root)
    return manifest


def _load_frozen(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    root = root.absolute()
    manifest = _read_json(root / "freeze-manifest.json")
    _verify_seal(manifest)
    if manifest.get("format") != MANIFEST_FORMAT or manifest.get("protocol") != PROTOCOL:
        raise ValueError("foreign qualification manifest")
    reg = _read_json(root / "registration.json")
    canonical_reg = registration.validate_registration(reg)
    if _sha((root / "registration.json").read_bytes()) != manifest["registration_sha256"]:
        raise ValueError("registration bytes changed")
    if registration.source_exposure_metadata(canonical_reg) != manifest["source_exposure_metadata"]:
        raise ValueError("source exposure metadata no longer matches registration")
    return manifest, canonical_reg


def verify_pre_dispatch(root: Path) -> None:
    """Verify all six requests/launchers before any first-response dispatch."""

    root = root.absolute()
    manifest, _ = _load_frozen(root)
    rows = manifest.get("jobs")
    if not isinstance(rows, list) or len(rows) != 6:
        raise ValueError("six frozen jobs required")
    if [row.get("job_key") for row in rows] != list(JOB_KEYS):
        raise ValueError("frozen job order or identity changed")
    for row in rows:
        job_dir = root / "jobs" / str(row["job_id"])
        request_path = job_dir / "request.json"
        if request_path.is_symlink() or not request_path.is_file():
            raise ValueError("regular frozen request required")
        request_raw = request_path.read_bytes()
        if _sha(request_raw) != row["request_byte_sha256"]:
            raise ValueError("request bytes changed")
        request_value = json.loads(request_raw)
        _validate_request_shape(request_value)
        if request_value["request_sha256"] != row["request_object_sha256"]:
            raise ValueError("request object identity changed")
        launcher.verify_capture_launcher(job_dir, row["launcher_sha256"])
        if (job_dir / "response.json").exists() or (job_dir / "response.json").is_symlink():
            raise ValueError("pre-dispatch freeze cannot already contain a response")


def freeze_all_replies(root: Path) -> dict[str, Any]:
    """Freeze all six literal first responses before validation/scoring."""

    root = root.absolute()
    manifest, _ = _load_frozen(root)
    if (root / "reply-freeze.json").exists() or (root / "reply-freeze.json").is_symlink():
        raise ValueError("reply freeze already exists")
    rows = []
    for job in manifest["jobs"]:
        job_dir = root / "jobs" / job["job_id"]
        request_path = job_dir / "request.json"
        if _sha(request_path.read_bytes()) != job["request_byte_sha256"]:
            raise ValueError("request bytes changed before reply freeze")
        launcher.verify_capture_launcher(job_dir, job["launcher_sha256"])
        response = job_dir / "response.json"
        if response.is_symlink() or not response.is_file():
            raise ValueError("all six regular first responses are required before scoring")
        raw = response.read_bytes()
        rows.append(
            {
                "job_key": job["job_key"],
                "job_id": job["job_id"],
                "raw_sha256": _sha(raw),
                "raw_bytes": len(raw),
            }
        )
    frozen = _seal(
        {
            "format": REPLY_FREEZE_FORMAT,
            "protocol": PROTOCOL,
            "freeze_manifest_sha256": _sha((root / "freeze-manifest.json").read_bytes()),
            "responses": rows,
        }
    )
    _write_exclusive(root / "reply-freeze.json", _canonical(frozen))
    verify_reply_freeze(root)
    return frozen


def verify_reply_freeze(root: Path) -> None:
    root = root.absolute()
    manifest, _ = _load_frozen(root)
    frozen = _read_json(root / "reply-freeze.json")
    _verify_seal(frozen)
    if frozen.get("format") != REPLY_FREEZE_FORMAT or frozen.get("protocol") != PROTOCOL:
        raise ValueError("foreign reply freeze")
    if frozen.get("freeze_manifest_sha256") != _sha((root / "freeze-manifest.json").read_bytes()):
        raise ValueError("reply freeze belongs to different requests")
    rows = frozen.get("responses")
    if not isinstance(rows, list) or len(rows) != 6:
        raise ValueError("six frozen responses required")
    by_key = {row["job_key"]: row for row in rows}
    if set(by_key) != set(JOB_KEYS):
        raise ValueError("reply freeze job identities changed")
    for job in manifest["jobs"]:
        response = root / "jobs" / job["job_id"] / "response.json"
        if response.is_symlink() or not response.is_file():
            raise ValueError("frozen response disappeared")
        row = by_key[job["job_key"]]
        raw = response.read_bytes()
        if row["job_id"] != job["job_id"] or row["raw_sha256"] != _sha(raw):
            raise ValueError("frozen response bytes changed")
        if row["raw_bytes"] != len(raw):
            raise ValueError("frozen response length changed")
