"""Bounded acquisition of an AIC artwork's exact primary image record.

This module retrieves evidence only.  It never maps an asset credit line to a
policy answer, eligibility decision, permission conclusion, or rights-clearance
verdict.  The caller supplies one frozen AIC artwork record; the resolver may
fetch at most the primary image UUID already named by that record.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, cast
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import Field, StrictInt, model_validator

from bench import answer_specific_document_records as records
from bench.answer_specific_review import Record

PROTOCOL: Final = "answer-specific-exact-asset-evidence-v1"
MAX_RESPONSE_BYTES: Final = 2_000_000
DEFAULT_TIMEOUT_SECONDS: Final = 15
_AIC_IMAGE_PREFIX: Final = "https://api.artic.edu/api/v1/images/"
HTTP_REQUEST_HEADERS: Final = {
    "Accept": "application/json",
    "Accept-Encoding": "identity",
    "User-Agent": "PolicyProof exact-asset evidence research",
    "AIC-User-Agent": "PolicyProof exact-asset evidence research",
}


class ResolutionRegistration(Record):
    protocol: Literal["answer-specific-exact-asset-evidence-v1"] = PROTOCOL
    run_id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    object_id: StrictInt = Field(gt=0)
    artwork_source_url: str = Field(min_length=1)
    artwork_snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    maximum_fetches: Literal[1] = 1

    @model_validator(mode="after")
    def fixed_aic_work_endpoint(self) -> ResolutionRegistration:
        spec = records.RecordSpecification(
            issuer="aic",
            object_id=self.object_id,
            source_url=self.artwork_source_url,
            snapshot_sha256=self.artwork_snapshot_sha256,
        )
        if spec.asset_id is not None:
            raise ValueError("registration must bind an artwork record, not an asset selector")
        return self


Fetcher = Callable[[str, int, int], bytes]


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _record(**body: Any) -> dict[str, Any]:
    value = {"format": PROTOCOL + "/resolution", **copy.deepcopy(body)}
    return {**value, "record_sha256": _sha(_canonical(value))}


def _timestamp(value: str) -> None:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone-aware fetched_at required")


def _work_spec(registration: ResolutionRegistration) -> dict[str, Any]:
    return {
        "issuer": "aic",
        "object_id": registration.object_id,
        "source_url": registration.artwork_source_url,
        "snapshot_sha256": registration.artwork_snapshot_sha256,
    }


def _observation(record: dict[str, Any], field: str) -> dict[str, Any] | None:
    matches = [row for row in record.get("observations", []) if row.get("path") == ["data", field]]
    if len(matches) != 1:
        return None
    return cast(dict[str, Any], matches[0])


def _preflight(
    registration: ResolutionRegistration, artwork_raw: bytes
) -> tuple[dict[str, Any], str | None, str | None]:
    work = records.parse_record(_work_spec(registration), artwork_raw)
    if work["status"] != "parsed":
        return work, None, "frozen artwork record is unresolved"
    image = _observation(work, "image_id")
    if image is None:
        return work, None, "frozen artwork record has no unique primary image observation"
    asset_id = image["value"]
    if asset_id is None:
        return work, None, "frozen artwork record has no primary image"
    if type(asset_id) is not str:
        return work, None, "frozen primary image identifier is not a string"
    try:
        # Reuse the document-record contract to enforce the exact lowercase UUID namespace.
        records.RecordSpecification(
            issuer="aic",
            object_id=registration.object_id,
            asset_id=asset_id,
            source_url=_AIC_IMAGE_PREFIX + asset_id,
            snapshot_sha256="0" * 64,
        )
    except ValueError:
        return work, None, "frozen primary image identifier is not an AIC image UUID"
    return work, asset_id, None


def _finalize(
    registration: ResolutionRegistration,
    artwork_raw: bytes,
    *,
    fetched_at: str,
    asset_raw: bytes,
) -> dict[str, Any]:
    _timestamp(fetched_at)
    work, asset_id, problem = _preflight(registration, artwork_raw)
    if problem is not None or asset_id is None:
        raise ValueError("asset bytes supplied for an unresolved artwork preflight")
    source_url = _AIC_IMAGE_PREFIX + asset_id
    asset_spec = {
        "issuer": "aic",
        "object_id": registration.object_id,
        "asset_id": asset_id,
        "source_url": source_url,
        "snapshot_sha256": _sha(asset_raw),
    }
    asset = records.parse_record(asset_spec, asset_raw)
    status = "acquired" if asset["status"] == "parsed" else "unresolved"
    reason = (
        "exact frozen primary asset record acquired"
        if status == "acquired"
        else "exact fetched primary asset record did not satisfy the record contract"
    )
    return _record(
        registration=registration.model_dump(mode="json"),
        fetched_at=fetched_at,
        fetch_count=1,
        status=status,
        reason=reason,
        artwork_document_sha256=_sha(artwork_raw),
        artwork_record=work,
        asset_id=asset_id,
        asset_source_url=source_url,
        asset_document_sha256=_sha(asset_raw),
        asset_raw_hex=asset_raw.hex(),
        asset_record=asset,
        source_authenticity_verified=False,
        semantic_truth_verified=False,
        publication_authority="none",
    )


def resolve_primary_asset(
    registration: dict[str, Any] | ResolutionRegistration,
    artwork_raw: bytes,
    *,
    fetched_at: str,
    fetcher: Fetcher,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    max_response_bytes: int = MAX_RESPONSE_BYTES,
) -> dict[str, Any]:
    """Fetch at most one exact primary image record derived from the frozen work.

    There is intentionally no free-form asset ID argument.  The URL is derived
    only after the frozen artwork record passes the existing typed parser.
    """

    reg = ResolutionRegistration.model_validate(registration)
    _timestamp(fetched_at)
    if not isinstance(artwork_raw, bytes):
        raise TypeError("literal artwork document bytes required")
    _validate_bounds(timeout_seconds, max_response_bytes)
    work, asset_id, problem = _preflight(reg, artwork_raw)
    if problem is not None or asset_id is None:
        return _record(
            registration=reg.model_dump(mode="json"),
            fetched_at=fetched_at,
            fetch_count=0,
            status="unresolved",
            reason=problem,
            artwork_document_sha256=_sha(artwork_raw),
            artwork_record=work,
            asset_id=None,
            asset_source_url=None,
            asset_document_sha256=None,
            asset_raw_hex=None,
            asset_record=None,
            source_authenticity_verified=False,
            semantic_truth_verified=False,
            publication_authority="none",
        )
    source_url = _AIC_IMAGE_PREFIX + asset_id
    try:
        raw = fetcher(source_url, timeout_seconds, max_response_bytes)
        if not isinstance(raw, bytes):
            raise TypeError("fetcher must return literal bytes")
    except (OSError, TypeError, ValueError) as error:
        return _record(
            registration=reg.model_dump(mode="json"),
            fetched_at=fetched_at,
            fetch_count=1,
            status="unresolved",
            reason="exact primary asset fetch failed: " + type(error).__name__,
            artwork_document_sha256=_sha(artwork_raw),
            artwork_record=work,
            asset_id=asset_id,
            asset_source_url=source_url,
            asset_document_sha256=None,
            asset_raw_hex=None,
            asset_record=None,
            source_authenticity_verified=False,
            semantic_truth_verified=False,
            publication_authority="none",
        )
    if len(raw) > max_response_bytes:
        return _record(
            registration=reg.model_dump(mode="json"),
            fetched_at=fetched_at,
            fetch_count=1,
            status="unresolved",
            reason="exact primary asset response exceeded the byte limit",
            artwork_document_sha256=_sha(artwork_raw),
            artwork_record=work,
            asset_id=asset_id,
            asset_source_url=source_url,
            asset_document_sha256=_sha(raw),
            asset_raw_hex=None,
            asset_record=None,
            source_authenticity_verified=False,
            semantic_truth_verified=False,
            publication_authority="none",
        )
    return _finalize(reg, artwork_raw, fetched_at=fetched_at, asset_raw=raw)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        raise HTTPError(req.full_url, code, "redirect refused", headers, fp)


def _validate_bounds(timeout_seconds: int, max_response_bytes: int) -> None:
    if (
        type(timeout_seconds) is not int
        or type(max_response_bytes) is not int
        or timeout_seconds <= 0
        or max_response_bytes <= 0
    ):
        raise ValueError("positive integer fetch bounds required")


def fetch_https(url: str, timeout_seconds: int, max_response_bytes: int) -> bytes:
    """Single bounded HTTPS GET with redirects disabled and exact-URL checking."""

    _validate_bounds(timeout_seconds, max_response_bytes)
    if not re.fullmatch(
        re.escape(_AIC_IMAGE_PREFIX)
        + r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}",
        url,
    ):
        raise ValueError("only the derived AIC image endpoint may be fetched")
    opener = build_opener(_NoRedirect())
    request = Request(
        url,
        headers=dict(HTTP_REQUEST_HEADERS),
        method="GET",
    )
    with opener.open(request, timeout=timeout_seconds) as response:
        if response.geturl() != url:
            raise ValueError("response URL differs from the bound exact-asset URL")
        status = getattr(response, "status", None)
        if status != 200:
            raise ValueError("non-200 exact-asset response")
        raw = response.read(max_response_bytes + 1)
    if len(raw) > max_response_bytes:
        raise ValueError("exact-asset response exceeded byte limit")
    if not isinstance(raw, bytes):
        raise TypeError("literal response bytes required")
    return raw


def verify_resolution(result: dict[str, Any], artwork_raw: bytes) -> None:
    body = {k: copy.deepcopy(v) for k, v in result.items() if k != "record_sha256"}
    if body.get("format") != PROTOCOL + "/resolution" or result.get("record_sha256") != _sha(
        _canonical(body)
    ):
        raise ValueError("changed or foreign exact-asset resolution record")
    reg = ResolutionRegistration.model_validate(result["registration"])
    _timestamp(result["fetched_at"])
    if result["artwork_document_sha256"] != _sha(artwork_raw):
        raise ValueError("frozen artwork bytes changed")
    work, asset_id, problem = _preflight(reg, artwork_raw)
    if result["artwork_record"] != work:
        raise ValueError("artwork observation replay changed")
    if type(result["fetch_count"]) is not int:
        raise ValueError("integer fetch count required")
    if result["fetch_count"] == 0:
        if problem is None or asset_id is not None or result["status"] != "unresolved":
            raise ValueError("zero-fetch resolution no longer has an unresolved preflight")
        expected = resolve_primary_asset(
            reg,
            artwork_raw,
            fetched_at=result["fetched_at"],
            fetcher=lambda *_: (_ for _ in ()).throw(AssertionError("unexpected fetch")),
        )
        if _canonical(result) != _canonical(expected):
            raise ValueError("zero-fetch resolution replay changed")
        return
    if result["fetch_count"] != 1:
        raise ValueError("fetch budget exceeded")
    if asset_id is None or result["asset_id"] != asset_id:
        raise ValueError("resolved asset no longer matches the frozen primary image")
    if result["asset_source_url"] != _AIC_IMAGE_PREFIX + asset_id:
        raise ValueError("exact-asset URL binding changed")
    raw_hex = result.get("asset_raw_hex")
    if raw_hex is None:
        if result["status"] != "unresolved" or result["asset_record"] is not None:
            raise ValueError("unresolved fetch without bytes has inconsistent shape")
        reason = result["reason"]
        digest = result["asset_document_sha256"]
        if reason == "exact primary asset response exceeded the byte limit":
            if type(digest) is not str or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ValueError("oversize response hash required")
        elif (
            type(reason) is not str
            or re.fullmatch(r"exact primary asset fetch failed: [A-Za-z_]\w*", reason) is None
            or digest is not None
        ):
            raise ValueError("unrecognized unresolved fetch record")
        expected = _record(
            registration=reg.model_dump(mode="json"),
            fetched_at=result["fetched_at"],
            fetch_count=1,
            status="unresolved",
            reason=reason,
            artwork_document_sha256=_sha(artwork_raw),
            artwork_record=work,
            asset_id=asset_id,
            asset_source_url=_AIC_IMAGE_PREFIX + asset_id,
            asset_document_sha256=digest,
            asset_raw_hex=None,
            asset_record=None,
            source_authenticity_verified=False,
            semantic_truth_verified=False,
            publication_authority="none",
        )
        if _canonical(result) != _canonical(expected):
            raise ValueError("unresolved fetch record changed")
        return
    raw = bytes.fromhex(raw_hex)
    expected = _finalize(reg, artwork_raw, fetched_at=result["fetched_at"], asset_raw=raw)
    if _canonical(result) != _canonical(expected):
        raise ValueError("exact-asset resolution replay changed")


def _read_json(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular JSON file required")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("JSON object required")
    return value


def _write_new(path: Path, raw: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(raw)


def freeze_resolution(
    root: Path,
    registration: dict[str, Any] | ResolutionRegistration,
    artwork_raw: bytes,
    *,
    fetched_at: str,
    fetcher: Fetcher = fetch_https,
) -> dict[str, Any]:
    reg = ResolutionRegistration.model_validate(registration)
    _timestamp(fetched_at)
    if not isinstance(artwork_raw, bytes):
        raise TypeError("literal artwork document bytes required")
    # Reserve and persist the intent before any fetch; an interrupted or completed
    # attempt cannot silently spend another request on the same output directory.
    root.mkdir(parents=True, exist_ok=False)
    _write_new(root / "registration.json", _canonical(reg.model_dump(mode="json")))
    _write_new(root / "artwork.raw", artwork_raw)
    _write_new(
        root / "fetch-intent.json",
        _canonical(
            {
                "registration": reg.model_dump(mode="json"),
                "artwork_document_sha256": _sha(artwork_raw),
                "fetched_at": fetched_at,
                "maximum_fetches": 1,
            }
        ),
    )
    result = resolve_primary_asset(
        reg,
        artwork_raw,
        fetched_at=fetched_at,
        fetcher=fetcher,
    )
    _write_new(root / "resolution.json", _canonical(result))
    if result["asset_raw_hex"] is not None:
        _write_new(root / "asset.raw", bytes.fromhex(result["asset_raw_hex"]))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["resolve", "verify"])
    parser.add_argument("--registration", required=True, type=Path)
    parser.add_argument("--artwork-file", required=True, type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--resolution", type=Path)
    args = parser.parse_args()
    try:
        registration = _read_json(args.registration)
        artwork_raw = args.artwork_file.read_bytes()
        if args.action == "resolve":
            if args.output_dir is None:
                raise ValueError("--output-dir required for resolve")
            fetched_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            result = freeze_resolution(
                args.output_dir, registration, artwork_raw, fetched_at=fetched_at
            )
            print(json.dumps(result, sort_keys=True))
        else:
            if args.resolution is None:
                raise ValueError("--resolution required for verify")
            result = _read_json(args.resolution)
            expected_registration = ResolutionRegistration.model_validate(registration)
            if _canonical(result["registration"]) != _canonical(
                expected_registration.model_dump(mode="json")
            ):
                raise ValueError("CLI registration differs from resolution registration")
            verify_resolution(result, artwork_raw)
            print(json.dumps({"status": "verified", "record_sha256": result["record_sha256"]}))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
