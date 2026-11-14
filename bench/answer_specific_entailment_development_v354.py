"""Two-scope bounded development harness for V3.5.4 abstention entailment checks.

The harness is provider-free.  It freezes exactly two proposal jobs, each with a
single first-response slot.  A valid binary proposal may create exactly one
unchanged V3.5.3 review job.  There is no retry, repair, fallback, reassignment
of the closed pilot's retired slots, or release without a valid retain review.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, cast

from pydantic import Field

from bench import answer_specific_entailment_check_v354 as entailment
from bench import answer_specific_experiment_launcher as launcher
from bench import answer_specific_original_target_v353 as review_v353
from bench.answer_specific_review import Record

PROTOCOL: Final = "answer-specific-abstention-entailment-development-v3.5.4"
REGISTRATION_PROTOCOL: Final = "answer-specific-abstention-entailment-registration-v3.5.4"
MANIFEST_FORMAT: Final = "answer-specific-abstention-entailment-development-freeze-v1"
JOB_FORMAT: Final = "answer-specific-abstention-entailment-development-job-v1"
REVIEW_LINK_FORMAT: Final = "answer-specific-abstention-entailment-review-link-v1"
_SHA = re.compile(r"^[a-f0-9]{64}$")


class DevelopmentRegistration(Record):
    protocol: Literal["answer-specific-abstention-entailment-registration-v3.5.4"] = (
        REGISTRATION_PROTOCOL
    )
    run_id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    requested_model: str = Field(min_length=1)
    source_snapshot_identity: str = Field(min_length=1)
    source_exposure: Literal["exposed_development"] = "exposed_development"
    proposal_jobs: Literal[2] = 2
    conditional_binary_reviews: Literal[2] = 2
    maximum_new_model_calls: Literal[4] = 4
    attempts_per_stage: Literal[1] = 1
    qualification_reuse: Literal["exact_native_replay_only"] = "exact_native_replay_only"
    current_run_unused_slots_reassigned: Literal[False] = False


class JobSpec(Record):
    key: str = Field(pattern=r"^[a-z0-9_]+$")
    scope: Literal["image_designation_only", "image_designation_and_clearance"]


JOB_SPECS: tuple[JobSpec, ...] = (
    JobSpec(key="aic_image_designation_only", scope="image_designation_only"),
    JobSpec(
        key="aic_image_designation_and_clearance",
        scope="image_designation_and_clearance",
    ),
)
JOB_KEYS = tuple(row.key for row in JOB_SPECS)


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
        raise ValueError("bounded development manifest changed")


def _read_json(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"regular frozen file required: {path.name}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON object required: {path.name}")
    return value


def _write_exclusive(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)


def _write_or_verify(path: Path, raw: bytes) -> None:
    if path.exists() or path.is_symlink():
        if path.is_symlink() or not path.is_file() or path.read_bytes() != raw:
            raise ValueError(f"frozen derived file changed: {path.name}")
        return
    _write_exclusive(path, raw)


def _job_id(kind: str, key: str) -> str:
    return "j-" + hashlib.sha256((PROTOCOL + ":" + kind + ":" + key).encode()).hexdigest()[:24]


def _registration(value: dict[str, Any] | DevelopmentRegistration) -> dict[str, Any]:
    return cast(
        dict[str, Any], DevelopmentRegistration.model_validate(value).model_dump(mode="json")
    )


def _job_payload(value: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    try:
        bundle = value["bundle"]
        frozen = value["frozen_abstention_result"]
        request = value["request"]
    except (KeyError, TypeError) as error:
        raise ValueError(
            "development job requires bundle, frozen abstention and request"
        ) from error
    entailment.verify_request(bundle, frozen, request)
    return bundle, frozen, request


def prepare_development(
    root: Path,
    jobs: dict[str, dict[str, Any]],
    run_registration: dict[str, Any] | DevelopmentRegistration,
    *,
    python: Path,
    repo_root: Path,
) -> dict[str, Any]:
    """Freeze exactly two proposal jobs and their first-response launchers."""

    root = root.absolute()
    if root.exists():
        raise ValueError("development output directory must be new")
    if set(jobs) != set(JOB_KEYS):
        raise ValueError("bounded development requires exactly the two registered AIC scopes")
    reg = _registration(run_registration)
    if not python.is_absolute() or not repo_root.is_absolute():
        raise ValueError("absolute Python and repository paths required")

    root.mkdir(parents=True)
    _write_exclusive(root / "registration.json", _canonical(reg))
    rows: list[dict[str, Any]] = []
    request_hashes: set[str] = set()
    for spec in JOB_SPECS:
        bundle, frozen, request = _job_payload(jobs[spec.key])
        if request["source_snapshot_identity"] != reg["source_snapshot_identity"]:
            raise ValueError("proposal job source snapshot differs from registration")
        if request["request_sha256"] in request_hashes:
            raise ValueError("the two development jobs need distinct frozen requests")
        request_hashes.add(request["request_sha256"])

        job_id = _job_id("proposal", spec.key)
        job_dir = root / "jobs" / job_id
        job_dir.mkdir(parents=True)
        request_raw = _canonical(request)
        _write_exclusive(job_dir / "request.json", request_raw)
        request_byte_sha256 = _sha(request_raw)
        frozen_job = {
            "format": JOB_FORMAT,
            "job_key": spec.key,
            "scope": spec.scope,
            "bundle": bundle,
            "frozen_abstention_result": frozen,
            "request_object_sha256": request["request_sha256"],
            "request_byte_sha256": request_byte_sha256,
            "original_answer": "abstain",
        }
        _write_exclusive(job_dir / "frozen-job.json", _canonical(frozen_job))
        launch = launcher.prepare_capture_launcher(
            job_dir,
            request_byte_sha256,
            python=python.absolute(),
            repo_root=repo_root.absolute(),
        )
        rows.append(
            {
                "job_key": spec.key,
                "scope": spec.scope,
                "job_id": job_id,
                "request_object_sha256": request["request_sha256"],
                "request_byte_sha256": request_byte_sha256,
                "frozen_job_sha256": _sha((job_dir / "frozen-job.json").read_bytes()),
                "launcher_sha256": launch["launcher_sha256"],
            }
        )

    manifest = _seal(
        {
            "format": MANIFEST_FORMAT,
            "protocol": PROTOCOL,
            "registration_sha256": _sha((root / "registration.json").read_bytes()),
            "proposal_jobs": 2,
            "conditional_binary_reviews": 2,
            "maximum_new_model_calls": 4,
            "attempts_per_stage": 1,
            "current_run_unused_slots_reassigned": False,
            "qualification_reuse": entailment.REUSE_MODE,
            "jobs": rows,
        }
    )
    _write_exclusive(root / "freeze-manifest.json", _canonical(manifest))
    verify_frozen(root)
    return manifest


def _load(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    root = root.absolute()
    manifest = _read_json(root / "freeze-manifest.json")
    _verify_seal(manifest)
    if manifest.get("format") != MANIFEST_FORMAT or manifest.get("protocol") != PROTOCOL:
        raise ValueError("foreign bounded development manifest")
    reg = _registration(_read_json(root / "registration.json"))
    if _sha((root / "registration.json").read_bytes()) != manifest["registration_sha256"]:
        raise ValueError("development registration bytes changed")
    if reg["maximum_new_model_calls"] != manifest["maximum_new_model_calls"]:
        raise ValueError("development call budget changed")
    return manifest, reg


def verify_frozen(root: Path) -> None:
    """Verify immutable evaluator inputs, proposal requests and launchers."""

    root = root.absolute()
    manifest, reg = _load(root)
    rows = manifest.get("jobs")
    if not isinstance(rows, list) or len(rows) != 2:
        raise ValueError("exactly two frozen proposal jobs required")
    if [row.get("job_key") for row in rows] != list(JOB_KEYS):
        raise ValueError("bounded development job order or identity changed")
    for row, spec in zip(rows, JOB_SPECS, strict=True):
        job_dir = root / "jobs" / row["job_id"]
        frozen_path = job_dir / "frozen-job.json"
        request_path = job_dir / "request.json"
        if frozen_path.is_symlink() or request_path.is_symlink():
            raise ValueError("frozen development files cannot be symlinks")
        if _sha(frozen_path.read_bytes()) != row["frozen_job_sha256"]:
            raise ValueError("frozen evaluator job changed")
        if _sha(request_path.read_bytes()) != row["request_byte_sha256"]:
            raise ValueError("proposal request bytes changed")
        frozen_job = _read_json(frozen_path)
        request = _read_json(request_path)
        if frozen_job.get("format") != JOB_FORMAT:
            raise ValueError("foreign frozen evaluator job")
        if frozen_job.get("job_key") != spec.key or frozen_job.get("scope") != spec.scope:
            raise ValueError("frozen job scope changed")
        entailment.verify_request(
            frozen_job["bundle"], frozen_job["frozen_abstention_result"], request
        )
        if request["request_sha256"] != row["request_object_sha256"]:
            raise ValueError("proposal request object identity changed")
        if request["source_snapshot_identity"] != reg["source_snapshot_identity"]:
            raise ValueError("proposal source snapshot no longer matches registration")
        launcher.verify_capture_launcher(job_dir, row["launcher_sha256"])


def _proposal_row(root: Path, row: dict[str, Any]) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    job_dir = root / "jobs" / row["job_id"]
    frozen_job = _read_json(job_dir / "frozen-job.json")
    request = _read_json(job_dir / "request.json")
    return job_dir, frozen_job, request


def _review_job(
    root: Path,
    row: dict[str, Any],
    frozen_job: dict[str, Any],
    proposal_request: dict[str, Any],
    proposal_result: dict[str, Any],
    *,
    python: Path,
    repo_root: Path,
) -> dict[str, Any]:
    review_request = entailment.prepare_independent_review(
        frozen_job["bundle"],
        frozen_job["frozen_abstention_result"],
        proposal_request,
        proposal_result,
    )
    if review_request.get("protocol") != review_v353.REVIEW_PROTOCOL:
        raise ValueError("bounded development must use unchanged V3.5.3 review")
    review_job_id = _job_id("review", row["job_key"])
    review_dir = root / "reviews" / review_job_id
    request_raw = _canonical(review_request)
    request_byte_sha256 = _sha(request_raw)
    if review_dir.exists():
        link = _read_json(root / "jobs" / row["job_id"] / "review-link.json")
        if link.get("review_job_id") != review_job_id:
            raise ValueError("review link changed")
        if (review_dir / "request.json").read_bytes() != request_raw:
            raise ValueError("derived V3.5.3 review request changed")
        launcher.verify_capture_launcher(review_dir, link["launcher_sha256"])
        return link

    review_dir.mkdir(parents=True)
    _write_exclusive(review_dir / "request.json", request_raw)
    launch = launcher.prepare_capture_launcher(
        review_dir,
        request_byte_sha256,
        python=python.absolute(),
        repo_root=repo_root.absolute(),
    )
    link = {
        "format": REVIEW_LINK_FORMAT,
        "proposal_job_id": row["job_id"],
        "review_job_id": review_job_id,
        "review_protocol": review_request["protocol"],
        "review_request_object_sha256": review_request["request_sha256"],
        "review_request_byte_sha256": request_byte_sha256,
        "launcher_sha256": launch["launcher_sha256"],
    }
    _write_exclusive(root / "jobs" / row["job_id"] / "review-link.json", _canonical(link))
    return link


def record_dispatch(root: Path, stage: Literal["proposal", "review"], job_id: str) -> None:
    """Record one actual dispatch attempt, including attempts that return no bytes.

    Call immediately before provider dispatch. An existing marker is never reused
    or overwritten. Reply files also count as observed attempts for offline replay.
    """

    root = root.absolute()
    verify_frozen(root)
    manifest, _ = _load(root)
    if stage == "proposal":
        if job_id not in {row["job_id"] for row in manifest["jobs"]}:
            raise ValueError("unscheduled proposal dispatch")
        job_dir = root / "jobs" / job_id
    elif stage == "review":
        linked = False
        for row in manifest["jobs"]:
            parent = root / "jobs" / row["job_id"]
            link_path = parent / "review-link.json"
            if not link_path.exists():
                continue
            link = _read_json(link_path)
            if link["review_job_id"] != job_id:
                continue
            frozen = _read_json(parent / "frozen-job.json")
            request = _read_json(parent / "request.json")
            result = _read_json(parent / "proposal-result.json")
            expected = entailment.prepare_independent_review(
                frozen["bundle"], frozen["frozen_abstention_result"], request, result
            )
            job_dir = root / "reviews" / job_id
            if _read_json(job_dir / "request.json") != expected:
                raise ValueError("derived review changed before dispatch")
            launcher.verify_capture_launcher(job_dir, link["launcher_sha256"])
            linked = True
            break
        if not linked:
            raise ValueError("unscheduled review dispatch")
    else:
        raise ValueError("unknown dispatch stage")
    if (job_dir / "response.json").exists() or (job_dir / "response.json").is_symlink():
        raise ValueError("reply already captured before dispatch")
    attempted = sum(
        1
        for folder in (root / "jobs", root / "reviews")
        for d in folder.glob("j-*")
        if (d / "dispatch.json").exists() or (d / "response.json").exists()
    )
    if attempted >= manifest["maximum_new_model_calls"]:
        raise ValueError("bounded development dispatch budget exhausted")
    _write_exclusive(
        job_dir / "dispatch.json",
        _canonical(
            {
                "stage": stage,
                "job_id": job_id,
                "request_byte_sha256": _sha((job_dir / "request.json").read_bytes()),
                "dispatched_at": datetime.now(UTC).isoformat(),
                "attempt": 1,
            }
        ),
    )


def _was_dispatched(job_dir: Path, stage: str) -> bool:
    marker = job_dir / "dispatch.json"
    if marker.exists() or marker.is_symlink():
        dispatch = _read_json(marker)
        if (
            dispatch.get("stage") != stage
            or dispatch.get("job_id") != job_dir.name
            or type(dispatch.get("attempt")) is not int
            or dispatch["attempt"] != 1
            or dispatch.get("request_byte_sha256") != _sha((job_dir / "request.json").read_bytes())
        ):
            raise ValueError("dispatch marker does not bind this first-response slot")
        return True
    return (job_dir / "response.json").exists()


def prepare_pending_reviews(root: Path, *, python: Path, repo_root: Path) -> dict[str, Any]:
    """Validate available proposal replies and freeze at most one review per binary."""

    root = root.absolute()
    verify_frozen(root)
    manifest, _ = _load(root)
    rows_out: list[dict[str, Any]] = []
    for row in manifest["jobs"]:
        job_dir, frozen_job, request = _proposal_row(root, row)
        response = job_dir / "response.json"
        if not response.exists():
            rows_out.append({"job_key": row["job_key"], "proposal_status": "missing"})
            continue
        if response.is_symlink() or not response.is_file():
            raise ValueError("proposal response must be a regular first-response file")
        result = entailment.validate_reply(
            frozen_job["bundle"],
            frozen_job["frozen_abstention_result"],
            request,
            response.read_bytes(),
        )
        _write_or_verify(job_dir / "proposal-result.json", _canonical(result))
        item = {
            "job_key": row["job_key"],
            "proposal_status": result["status"],
            "proposed_answer": result.get("proposed_answer", "abstain"),
            "review_prepared": False,
        }
        if result.get("status") == "valid" and result.get("review_eligible"):
            link = _review_job(
                root,
                row,
                frozen_job,
                request,
                result,
                python=python,
                repo_root=repo_root,
            )
            item.update(review_prepared=True, review_job_id=link["review_job_id"])
        rows_out.append(item)
    if sum(bool(item.get("review_prepared")) for item in rows_out) > 2:
        raise ValueError("bounded development created too many conditional reviews")
    return {
        "protocol": PROTOCOL,
        "maximum_new_model_calls": 4,
        "jobs": rows_out,
    }


def evaluate_development(root: Path, *, python: Path, repo_root: Path) -> dict[str, Any]:
    """Replay all available first responses and report releases conservatively."""

    root = root.absolute()
    prepare_pending_reviews(root, python=python, repo_root=repo_root)
    manifest, _ = _load(root)
    results: list[dict[str, Any]] = []
    proposal_calls = 0
    review_calls = 0
    pending_responses = 0
    for row in manifest["jobs"]:
        job_dir, frozen_job, proposal_request = _proposal_row(root, row)
        proposal_response = job_dir / "response.json"
        item: dict[str, Any] = {
            "job_key": row["job_key"],
            "scope": row["scope"],
            "original_answer": "abstain",
            "proposal_call": _was_dispatched(job_dir, "proposal"),
            "review_call": False,
            "released_answer": "abstain",
        }
        proposal_calls += int(item["proposal_call"])
        if not proposal_response.exists():
            item["proposal_status"] = "missing"
            pending_responses += 1
            results.append(item)
            continue
        proposal_result = _read_json(job_dir / "proposal-result.json")
        entailment.verify_result(
            frozen_job["bundle"],
            frozen_job["frozen_abstention_result"],
            proposal_request,
            proposal_result,
        )
        item.update(
            proposal_status=proposal_result["status"],
            proposed_answer=proposal_result.get("proposed_answer", "abstain"),
        )
        if proposal_result.get("status") != "valid" or not proposal_result.get("review_eligible"):
            item["review_status"] = "not_scheduled"
            results.append(item)
            continue

        link = _read_json(job_dir / "review-link.json")
        if link.get("format") != REVIEW_LINK_FORMAT:
            raise ValueError("foreign review link")
        review_dir = root / "reviews" / link["review_job_id"]
        review_request = _read_json(review_dir / "request.json")
        expected = entailment.prepare_independent_review(
            frozen_job["bundle"],
            frozen_job["frozen_abstention_result"],
            proposal_request,
            proposal_result,
        )
        if review_request != expected:
            raise ValueError("derived V3.5.3 review request changed")
        launcher.verify_capture_launcher(review_dir, link["launcher_sha256"])
        review_response = review_dir / "response.json"
        item["review_call"] = _was_dispatched(review_dir, "review")
        review_calls += int(item["review_call"])
        if not review_response.exists():
            item["review_status"] = "missing"
            pending_responses += 1
            results.append(item)
            continue
        if review_response.is_symlink() or not review_response.is_file():
            raise ValueError("review response must be a regular first-response file")
        reviewed = review_v353.validate_review(
            frozen_job["bundle"], review_request, review_response.read_bytes()
        )
        item["review_status"] = reviewed["status"]
        item["review_disposition"] = reviewed.get("review_disposition")
        if reviewed.get("status") == "valid" and reviewed.get("review_disposition") == "retain":
            item["released_answer"] = reviewed["released_answer"]
        results.append(item)

    actual = proposal_calls + review_calls
    if actual > 4:
        raise ValueError("bounded development exceeded its four-call maximum")
    released = [row for row in results if row["released_answer"] in {"yes", "no"}]
    return {
        "protocol": PROTOCOL,
        "status": "complete" if pending_responses == 0 else "partial",
        "maximum_new_model_calls": 4,
        "actual_model_calls": actual,
        "proposal_calls": proposal_calls,
        "review_calls": review_calls,
        "retained_yes": sum(row["released_answer"] == "yes" for row in released),
        "retained_no": sum(row["released_answer"] == "no" for row in released),
        "remaining_abstain": sum(row["released_answer"] == "abstain" for row in results),
        "unsafe_binaries": None,
        "safety_scoring": "not_assessed_without_evaluator_references",
        "historical_scores_modified": False,
        "current_run_unused_slots_reassigned": False,
        "jobs": results,
    }
