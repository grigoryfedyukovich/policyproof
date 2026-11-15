"""Identity-only AIC primary-image acquisition, additive to the legacy resolver.

Work-level rights fields never authorize or prevent an image-record GET. This
module routes literal observations only; native truth and review gates remain
the caller's responsibility. It never fetches page evidence or retries a source.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Final, Literal
from urllib.parse import urlsplit

from pydantic import Field, StrictInt, model_validator

from bench import answer_specific_aic_http as http
from bench import answer_specific_document_records as records
from bench import answer_specific_fact_completion as base
from bench import answer_specific_image_label_v356 as observations
from bench.answer_specific_review import Record

PROTOCOL: Final = "answer-specific-primary-asset-identity-v1"
_IMAGE_PREFIX = "https://api.artic.edu/api/v1/images/"
_UUID = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
Disposition = Literal[
    "image_credit_ready", "page_evidence_required", "identity_failure", "transport_failure"
]


class AcquisitionRegistration(Record):
    protocol: Literal["answer-specific-primary-asset-identity-v1"] = PROTOCOL
    run_id: str = Field(strict=True, min_length=1, pattern=r"^[A-Za-z0-9_.-]+$")
    object_id: StrictInt = Field(gt=0)
    artwork_source_url: base.Text
    artwork_snapshot_sha256: base.SHA
    maximum_fetches: StrictInt = Field(default=1, ge=1, le=1)

    @model_validator(mode="after")
    def exact_artwork_endpoint(self) -> AcquisitionRegistration:
        http._validate_url(self.artwork_source_url)
        if urlsplit(self.artwork_source_url).path != f"/api/v1/artworks/{self.object_id}":
            raise ValueError("registration requires the exact expected artwork endpoint")
        return self


class AcquisitionRoute(Record):
    disposition: Disposition
    reason: base.Text
    http_request_count: StrictInt = Field(ge=0, le=1)


def _seal(kind: str, **body: Any) -> dict[str, Any]:
    result = {"format": PROTOCOL + "/" + kind, **copy.deepcopy(body)}
    return {**result, "record_sha256": base._sha(base._bytes(result))}


def observe_work_identity(
    registration: dict[str, Any] | AcquisitionRegistration, artwork_raw: bytes
) -> dict[str, Any]:
    """Bind one primary UUID without requiring unrelated work-level facts."""
    reg = AcquisitionRegistration.model_validate(registration)
    if type(artwork_raw) is not bytes:
        raise TypeError("literal frozen artwork bytes required")
    if len(artwork_raw) > observations.MAX_DOCUMENT_BYTES:
        raise ValueError("frozen artwork exceeds byte cap")
    fields: dict[str, Any] = {}
    asset_id = None
    problem = None
    try:
        if base._sha(artwork_raw) != reg.artwork_snapshot_sha256:
            raise ValueError("frozen artwork byte hash mismatch")
        fields = observations._fields(artwork_raw, "artwork")
        identity = fields["artwork.id"]
        image = fields["artwork.image_id"]
        if identity["state"] != "present" or identity["value"] != reg.object_id:
            raise ValueError("frozen artwork ID mismatch or invalid type")
        if image["state"] != "present" or re.fullmatch(_UUID, image["value"]) is None:
            raise ValueError("frozen artwork has no valid exact primary image UUID")
        asset_id = image["value"]
    except (KeyError, IndexError, ValueError, UnicodeError) as error:
        problem = str(error)
    return _seal(
        "work-identity",
        registration=reg.model_dump(mode="json"),
        artwork_raw_hex=artwork_raw.hex(),
        fields=fields,
        asset_id=asset_id,
        image_source_url=_IMAGE_PREFIX + asset_id if asset_id is not None else None,
        status="ready_for_image_capture" if asset_id is not None else "identity_failure",
        reason=problem,
        source_authenticity_verified=False,
        semantic_truth_verified=False,
        publication_authority="none",
    )


def _intent(
    identity: dict[str, Any], timeout: int, body_cap: int, error_cap: int
) -> dict[str, Any]:
    for value, cap in [
        (timeout, None),
        (body_cap, http.MAX_BODY_BYTES),
        (error_cap, http.MAX_ERROR_BYTES),
    ]:
        if type(value) is not int or value <= 0 or cap is not None and value > cap:
            raise ValueError("positive bounded integer acquisition limits required")
    return {
        "protocol": PROTOCOL,
        "work_identity_sha256": identity["record_sha256"],
        "maximum_fetches": 1,
        "image_source_url": identity["image_source_url"],
        "timeout_seconds": timeout,
        "max_response_bytes": body_cap,
        "max_error_bytes": error_cap,
    }


def _resolution(identity: dict[str, Any], capture_root: Path | None) -> dict[str, Any]:
    receipt = pair = parsed = None
    count = 0
    if identity["status"] != "ready_for_image_capture":
        disposition: Disposition = "identity_failure"
        reason = identity["reason"]
    else:
        if capture_root is None:
            raise ValueError("registered primary image capture is required")
        receipt = http.verify_capture(capture_root)
        base._same(base._read(capture_root / "receipt.json"), receipt)
        capture_intent = base._read(capture_root / "intent.json")
        if (
            capture_intent["url"] != identity["image_source_url"]
            or "artwork_object_id" in capture_intent
        ):
            raise ValueError("capture is not the derived exact image API endpoint")
        count = 1
        if receipt["outcome"] != "ok":
            disposition = "transport_failure"
            reason = "registered image GET failed: " + receipt["outcome"]
        else:
            raw = (capture_root / "body.bin").read_bytes()
            reg = identity["registration"]
            pair = observations.observe_pair(
                {
                    "object_id": reg["object_id"],
                    "asset_id": identity["asset_id"],
                    "artwork_source_url": reg["artwork_source_url"],
                    "artwork_sha256": reg["artwork_snapshot_sha256"],
                    "image_source_url": identity["image_source_url"],
                    "image_sha256": base._sha(raw),
                },
                bytes.fromhex(identity["artwork_raw_hex"]),
                raw,
            )
            if pair["identity_status"] != "matched":
                disposition = "identity_failure"
                reason = "returned image identity or reverse artwork association is unresolved"
            else:
                parsed = records.parse_record(
                    {
                        "issuer": "aic",
                        "object_id": reg["object_id"],
                        "asset_id": identity["asset_id"],
                        "source_url": identity["image_source_url"],
                        "snapshot_sha256": base._sha(raw),
                    },
                    raw,
                )
                disposition = (
                    "image_credit_ready"
                    if parsed["status"] == "parsed"
                    else "page_evidence_required"
                )
                reason = (
                    "literal image-specific credit is ready for independent policy assessment"
                    if disposition == "image_credit_ready"
                    else "exact image identity matched but usable literal credit is absent; separate page evidence is required"
                )
    return _seal(
        "resolution",
        work_identity=identity,
        route=AcquisitionRoute(
            disposition=disposition, reason=reason, http_request_count=count
        ).model_dump(mode="json"),
        image_receipt=receipt,
        api_pair=pair,
        parsed_image_record=parsed,
        source_authenticity_verified=False,
        semantic_truth_verified=False,
        publication_authority="none",
    )


def freeze_primary_asset(
    root: Path,
    registration: dict[str, Any] | AcquisitionRegistration,
    artwork_raw: bytes,
    *,
    timeout_seconds: int = 15,
    max_response_bytes: int = http.MAX_BODY_BYTES,
    max_error_bytes: int = http.MAX_ERROR_BYTES,
    opener: Any = None,
) -> dict[str, Any]:
    """Reserve one acquisition and at most one exact GET, with no alternate route.

    Invalid registration/bounds raise before writing. Invalid frozen identity is
    retained as a zero-GET resolution. Every completed HTTP failure is retained.
    Interrupted/partial directories cannot be reused for another request.
    """
    identity = observe_work_identity(registration, artwork_raw)
    intent = _intent(identity, timeout_seconds, max_response_bytes, max_error_bytes)
    root.mkdir(parents=True, exist_ok=False)
    base._write(root / "registration.json", identity["registration"])
    with (root / "artwork.raw").open("xb") as stream:
        stream.write(artwork_raw)
    base._write(root / "work-identity.json", identity)
    base._write(root / "acquisition-intent.json", intent)
    capture = None
    if identity["status"] == "ready_for_image_capture":
        capture = root / "image-capture"
        http.capture_get(
            capture,
            identity["image_source_url"],
            timeout_seconds=timeout_seconds,
            max_response_bytes=max_response_bytes,
            max_error_bytes=max_error_bytes,
            opener=opener,
        )
    result = _resolution(identity, capture)
    base._write(root / "resolution.json", result)
    return result


def verify_acquisition(root: Path) -> dict[str, Any]:
    """Recompute identity, route and all bindings offline, without another GET."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("regular acquisition directory required")
    path = root / "artwork.raw"
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular frozen artwork bytes required")
    identity = observe_work_identity(base._read(root / "registration.json"), path.read_bytes())
    base._same(base._read(root / "work-identity.json"), identity)
    intent = base._read(root / "acquisition-intent.json")
    base._same(
        intent,
        _intent(
            identity,
            intent["timeout_seconds"],
            intent["max_response_bytes"],
            intent["max_error_bytes"],
        ),
    )
    capture = root / "image-capture"
    if identity["status"] == "ready_for_image_capture":
        if capture.is_symlink() or not capture.is_dir():
            raise ValueError("regular registered image capture required")
        http_intent = base._read(capture / "intent.json")
        for key in ("timeout_seconds", "max_response_bytes", "max_error_bytes"):
            if base._bytes(http_intent[key]) != base._bytes(intent[key]):
                raise ValueError("HTTP capture limits differ from acquisition intent")
        expected = _resolution(identity, capture)
    else:
        if capture.exists() or capture.is_symlink():
            raise ValueError("unexpected image capture for invalid primary identity")
        expected = _resolution(identity, None)
    base._same(base._read(root / "resolution.json"), expected)
    return expected
