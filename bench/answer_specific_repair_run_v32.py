"""Append-only two-slot local-repair collection, without model dispatch.

Reserve a slot BEFORE dispatch. A transport failure consumes it. Freeze the first
raw bytes before semantic validation. No retry, alternate response or unreviewed
candidate can be released. One directory represents one registered parent repair.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal, cast

from bench import answer_specific_repair_v32 as repair
from bench import answer_specific_review as legacy

Stage = Literal["repair", "validation"]
FORMAT = "answer-specific-local-repair-run-v3.2"


def _bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _read(path: Path) -> dict[str, Any]:
    return legacy._strict_json_object(path.read_bytes(), str(path.name))


def _write(path: Path, value: Any, *, identical_ok: bool = False) -> None:
    data = _bytes(value)
    if identical_ok and path.is_file():
        if path.read_bytes() != data:
            raise ValueError("immutable artifact differs: " + path.name)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(data)


def initialize(
    directory: str | Path, bundle: dict[str, Any], *, requested_model: str
) -> dict[str, Any]:
    repair.verify_repair_bundle(bundle)
    if not requested_model.strip():
        raise ValueError("record an explicit requested model selector")
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=False)
    manifest = repair._sealed(
        {
            "format": FORMAT,
            "repair_bundle_sha256": bundle["sha256"],
            "repair_request_sha256": bundle["request"]["request_sha256"],
            "case_id": bundle["request"]["public"]["id"],
            "requested_model": requested_model,
            "maximum_calls": 2,
            "maximum_attempts_per_stage": 1,
            "stages": ["repair", "validation"],
            "retries": 0,
        }
    )
    _write(root / "bundle.json", bundle)
    _write(root / "repair" / "request.json", bundle["request"])
    _write(root / "manifest.json", manifest)
    return manifest


def _load(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = _read(root / "manifest.json")
    body = {key: value for key, value in manifest.items() if key != "sha256"}
    if manifest.get("format") != FORMAT or repair._sealed(body) != manifest:
        raise ValueError("repair run manifest binding changed")
    if manifest["maximum_calls"] != 2 or manifest["maximum_attempts_per_stage"] != 1:
        raise ValueError("local repair budgets changed")
    bundle = _read(root / "bundle.json")
    repair.verify_repair_bundle(bundle)
    if (
        manifest["repair_bundle_sha256"] != bundle["sha256"]
        or manifest["repair_request_sha256"] != bundle["request"]["request_sha256"]
        or manifest["case_id"] != bundle["request"]["public"]["id"]
        or _read(root / "repair" / "request.json") != bundle["request"]
    ):
        raise ValueError("repair run belongs to a different parent")
    return manifest, bundle


def _open_stage(root: Path, stage: Stage) -> None:
    if stage not in {"repair", "validation"}:
        raise ValueError("no third repair stage is allowed")
    if (root / "result.json").exists():
        raise ValueError("repair run is already closed")


def _captured(root: Path, stage: Stage) -> bytes | None:
    path = root / stage
    if not (path / "receipt.json").exists():
        return None
    receipt = _read(path / "receipt.json")
    reservation = _read(path / "reservation.json")
    request = _read(path / "request.json")
    if reservation.get("attempt") != 1 or reservation.get("stage") != stage:
        raise ValueError("reservation attempt or stage changed")
    if (
        receipt["job_id"] != reservation["job_id"]
        or receipt["request_sha256"] != reservation["request_sha256"]
        or receipt["request_sha256"] != request["request_sha256"]
    ):
        raise ValueError("captured response lineage changed")
    if receipt["status"] == "transport_failed":
        if (path / "raw.bin").exists() or receipt["raw_sha256"] is not None:
            raise ValueError("transport failure unexpectedly carries a response")
        return None
    if receipt["status"] != "returned":
        raise ValueError("unknown response receipt status")
    data = (path / "raw.bin").read_bytes()
    if legacy._bytes_digest(data) != receipt["raw_sha256"]:
        raise ValueError("frozen first-response bytes changed")
    return data


def prepare_validation(directory: str | Path) -> dict[str, Any] | None:
    root = Path(directory)
    _open_stage(root, "validation")
    _, bundle = _load(root)
    data = _captured(root, "repair")
    if data is None:
        return None
    candidate = repair.validate_repair_candidate(bundle, data)
    if candidate["status"] != "valid" or candidate["candidate"] is None:
        return None
    validation = repair.prepare_validation_bundle(bundle, candidate)
    _write(root / "validation-bundle.json", validation, identical_ok=True)
    _write(root / "validation" / "request.json", validation["request"], identical_ok=True)
    return cast(dict[str, Any], validation["request"])


def reserve_call(directory: str | Path, stage: Stage, *, job_id: str) -> dict[str, Any]:
    """Consume exactly one slot before the caller dispatches its returned request."""

    root = Path(directory)
    _open_stage(root, stage)
    manifest, _ = _load(root)
    if not job_id.strip():
        raise ValueError("dispatch job identity must be nonempty")
    if stage == "validation" and prepare_validation(root) is None:
        raise ValueError("no valid corrected claim is ready for validation")
    for other in ("repair", "validation"):
        file = root / other / "reservation.json"
        if file.exists() and _read(file)["job_id"] == job_id:
            raise ValueError("job identity has already been used")
    request = _read(root / stage / "request.json")
    _write(
        root / stage / "reservation.json",
        {
            "job_id": job_id,
            "stage": stage,
            "attempt": 1,
            "request_sha256": request["request_sha256"],
            "requested_model": manifest["requested_model"],
        },
    )
    return request


def capture_first_response(
    directory: str | Path,
    stage: Stage,
    *,
    job_id: str,
    raw_bytes: bytes | None,
    failure_reason: str | None = None,
) -> None:
    root = Path(directory)
    _open_stage(root, stage)
    _load(root)
    path = root / stage
    reservation = _read(path / "reservation.json")
    if reservation["job_id"] != job_id:
        raise ValueError("response belongs to another dispatch job")
    if (path / "receipt.json").exists() or (path / "raw.bin").exists():
        raise ValueError("first response or terminal failure is already frozen")
    if raw_bytes is None:
        if not failure_reason or not failure_reason.strip():
            raise ValueError("missing response requires an explicit transport failure")
    elif not isinstance(raw_bytes, bytes) or failure_reason is not None:
        raise ValueError("returned response needs exact bytes and no failure status")
    if raw_bytes is not None:
        with (path / "raw.bin").open("xb") as handle:
            handle.write(raw_bytes)
    _write(
        path / "receipt.json",
        {
            "job_id": job_id,
            "request_sha256": reservation["request_sha256"],
            "status": "transport_failed" if raw_bytes is None else "returned",
            "failure_reason": failure_reason,
            "raw_sha256": None if raw_bytes is None else legacy._bytes_digest(raw_bytes),
        },
    )


def finalize(directory: str | Path) -> dict[str, Any]:
    """Close/replay the same terminal result; no slot is recycled after failure."""

    root = Path(directory)
    manifest, bundle = _load(root)
    data = _captured(root, "repair")
    candidate = None if data is None else repair.validate_repair_candidate(bundle, data)
    validation = None
    result = None
    validation_data = _captured(root, "validation")
    if (
        candidate is not None
        and candidate["status"] == "valid"
        and candidate["candidate"] is not None
    ):
        validation = repair.prepare_validation_bundle(bundle, candidate)
        if (root / "validation-bundle.json").exists():
            if _read(root / "validation-bundle.json") != validation:
                raise ValueError("validation bundle changed after dispatch")
            if _read(root / "validation" / "request.json") != validation["request"]:
                raise ValueError("validation request changed after dispatch")
        elif validation_data is not None:
            raise ValueError("validation response has no prepared request")
        if validation_data is not None:
            result = repair.validate_repair_review(bundle, candidate, validation, validation_data)
    elif validation_data is not None:
        raise ValueError("validation response has no valid repaired parent")
    decision = repair.reduce_repair(bundle, candidate, validation, result)
    reservations = [
        _read(root / stage / "reservation.json")
        for stage in ("repair", "validation")
        if (root / stage / "reservation.json").exists()
    ]
    receipts = [
        _read(root / stage / "receipt.json")
        for stage in ("repair", "validation")
        if (root / stage / "receipt.json").exists()
    ]
    if len({row["job_id"] for row in reservations}) != len(reservations):
        raise ValueError("one dispatch job cannot occupy both local-repair slots")
    if any(row["requested_model"] != manifest["requested_model"] for row in reservations):
        raise ValueError("reserved model selector differs from the frozen registration")
    decision.update(
        case_id=manifest["case_id"],
        reserved_calls=len(reservations),
        returned_calls=sum(row["status"] == "returned" for row in receipts),
        transport_failures=sum(row["status"] == "transport_failed" for row in receipts),
        missing_responses=len(reservations) - len(receipts),
        requested_model=manifest["requested_model"],
    )
    final = repair._sealed(decision)
    _write(root / "result.json", final, identical_ok=True)
    return final
