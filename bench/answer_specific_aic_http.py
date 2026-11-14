"""First-attempt AIC source capture, including bounded HTTP error responses.

Receipt integrity records what was captured; it is not issuer authentication,
policy truth, or a permission decision. Redirects and automatic retries are off.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, build_opener

from bench import answer_specific_asset_evidence as asset

PROTOCOL = "answer-specific-aic-http-capture-v1"
MAX_BODY_BYTES = 2_000_000
MAX_ERROR_BYTES = 65_536
_FIELDS = {"id", "title", "is_public_domain", "image_id", "copyright_notice"}


def _bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf8")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _write(path: Path, raw: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(raw)


def _validate_url(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "api.artic.edu" or parsed.fragment:
        raise ValueError("exact public HTTPS AIC host required")
    query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
    if any(len(values) != 1 for values in query.values()):
        raise ValueError("duplicate source query parameters")
    if re.fullmatch(r"/api/v1/images/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", parsed.path):
        if query:
            raise ValueError("image endpoint accepts no query")
        return
    listing = parsed.path == "/api/v1/artworks"
    if not listing and not re.fullmatch(r"/api/v1/artworks/[1-9][0-9]*", parsed.path):
        raise ValueError("unsupported AIC evidence endpoint")
    if set(query) - ({"limit", "fields"} if listing else {"fields"}):
        raise ValueError("unsupported source query parameter")
    if "limit" in query:
        value = query["limit"][0]
        if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 100:
            raise ValueError("listing limit must be between 1 and 100")
    if "fields" in query:
        fields = query["fields"][0].split(",")
        if len(set(fields)) != len(fields) or not set(fields) <= _FIELDS:
            raise ValueError("unsupported or duplicate source field")


def capture_get(
    root: Path,
    url: str,
    *,
    timeout_seconds: int = 15,
    max_response_bytes: int = MAX_BODY_BYTES,
    max_error_bytes: int = MAX_ERROR_BYTES,
    opener: Any = None,
) -> dict[str, Any]:
    """Reserve a new capture before issuing one GET, with no alternate request."""
    return _capture_get(
        root,
        url,
        timeout_seconds=timeout_seconds,
        max_response_bytes=max_response_bytes,
        max_error_bytes=max_error_bytes,
        opener=opener,
        artwork_object_id=None,
    )


def _validate_page_url(url: str, object_id: int) -> None:
    parsed = urlsplit(url)
    if (
        type(object_id) is not int
        or object_id <= 0
        or parsed.scheme != "https"
        or parsed.netloc != "www.artic.edu"
        or parsed.query
        or parsed.fragment
        or re.fullmatch(r"/artworks/" + str(object_id) + r"/[a-z0-9]+(?:-[a-z0-9]+)*", parsed.path)
        is None
    ):
        raise ValueError("exact museum artwork page and object ID required")


def _request_headers(page: bool) -> dict[str, str]:
    headers = dict(asset.HTTP_REQUEST_HEADERS)
    if page:
        headers["Accept"] = "text/html"
    return headers


def capture_artwork_page(
    root: Path,
    url: str,
    *,
    object_id: int,
    timeout_seconds: int = 15,
    max_response_bytes: int = MAX_BODY_BYTES,
    max_error_bytes: int = MAX_ERROR_BYTES,
    opener: Any = None,
) -> dict[str, Any]:
    """Capture one exact object page; a redirect is recorded, never followed."""
    return _capture_get(
        root,
        url,
        artwork_object_id=object_id,
        timeout_seconds=timeout_seconds,
        max_response_bytes=max_response_bytes,
        max_error_bytes=max_error_bytes,
        opener=opener,
    )


def _capture_get(
    root: Path,
    url: str,
    *,
    artwork_object_id: int | None,
    timeout_seconds: int,
    max_response_bytes: int,
    max_error_bytes: int,
    opener: Any,
) -> dict[str, Any]:
    if artwork_object_id is None:
        _validate_url(url)
    else:
        _validate_page_url(url, artwork_object_id)
    asset._validate_bounds(timeout_seconds, max_response_bytes)
    asset._validate_bounds(timeout_seconds, max_error_bytes)
    if max_response_bytes > MAX_BODY_BYTES or max_error_bytes > MAX_ERROR_BYTES:
        raise ValueError("capture byte cap exceeded")
    intent = {
        "protocol": PROTOCOL,
        "url": url,
        "method": "GET",
        "request_headers": _request_headers(artwork_object_id is not None),
        "started_at": datetime.now(UTC).isoformat(),
        "maximum_attempts": 1,
        "timeout_seconds": timeout_seconds,
        "max_response_bytes": max_response_bytes,
        "max_error_bytes": max_error_bytes,
    }
    if artwork_object_id is not None:
        intent["artwork_object_id"] = artwork_object_id
    root.mkdir(parents=True, exist_ok=False)
    _write(root / "intent.json", _bytes(intent))
    status: int | None = None
    response_url: str | None = None
    headers: list[list[str]] = []
    body: bytes | None = None
    error_type: str | None = None
    limit = max_response_bytes
    try:
        transport = opener if opener is not None else build_opener(asset._NoRedirect())
        request = Request(
            url, headers=_request_headers(artwork_object_id is not None), method="GET"
        )
        try:
            response = transport.open(request, timeout=timeout_seconds)
        except HTTPError as error:
            response = error
            error_type = type(error).__name__
        with response:
            status = response.status
            if type(status) is not int:
                raise TypeError("integer HTTP status required")
            response_url = response.geturl()
            headers = [[key, value] for key, value in (response.headers or {}).items()]
            limit = max_response_bytes if status == 200 else max_error_bytes
            body = response.read(limit + 1)
            if not isinstance(body, bytes):
                body = None
                raise TypeError("literal HTTP response bytes required")
    except (OSError, TypeError, ValueError) as error:
        error_type = type(error).__name__
    truncated = body is not None and len(body) > limit
    retained = body[:limit] if body is not None else None
    if retained is not None:
        _write(root / "body.bin", retained)
    outcome = (
        "transport_error"
        if retained is None
        else "url_mismatch"
        if response_url != url
        else "http_error"
        if status != 200
        else "response_too_large"
        if truncated
        else "ok"
    )
    receipt = {
        "protocol": PROTOCOL,
        "request_sha256": _sha(_bytes(intent)),
        "finished_at": datetime.now(UTC).isoformat(),
        "attempts": 1,
        "outcome": outcome,
        "response_status": status,
        "response_url": response_url,
        "response_headers": headers,
        "error_type": error_type,
        "body_sha256": _sha(retained) if retained is not None else None,
        "retained_bytes": len(retained) if retained is not None else None,
        "body_truncated": truncated,
        "source_authenticity_verified": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
    receipt["record_sha256"] = _sha(_bytes(receipt))
    _write(root / "receipt.json", _bytes(receipt))
    return receipt


def verify_capture(root: Path) -> dict[str, Any]:
    """Verify captured bytes/metadata offline; never opens the network."""
    for name in ["intent.json", "receipt.json"]:
        if (root / name).is_symlink() or not (root / name).is_file():
            raise ValueError("regular capture metadata required")
    intent = json.loads((root / "intent.json").read_bytes())
    receipt = json.loads((root / "receipt.json").read_bytes())
    if not isinstance(intent, dict) or not isinstance(receipt, dict):
        raise ValueError("capture metadata objects required")
    page = "artwork_object_id" in intent
    if page:
        _validate_page_url(intent["url"], intent["artwork_object_id"])
    else:
        _validate_url(intent["url"])
    expected_intent_keys = {
        "protocol",
        "url",
        "method",
        "request_headers",
        "started_at",
        "maximum_attempts",
        "timeout_seconds",
        "max_response_bytes",
        "max_error_bytes",
    }
    if page:
        expected_intent_keys.add("artwork_object_id")
    expected_receipt_keys = {
        "protocol",
        "request_sha256",
        "finished_at",
        "attempts",
        "outcome",
        "response_status",
        "response_url",
        "response_headers",
        "error_type",
        "body_sha256",
        "retained_bytes",
        "body_truncated",
        "source_authenticity_verified",
        "semantic_truth_verified",
        "publication_authority",
        "record_sha256",
    }
    if set(intent) != expected_intent_keys or set(receipt) != expected_receipt_keys:
        raise ValueError("unexpected capture fields")
    asset._validate_bounds(intent["timeout_seconds"], intent["max_response_bytes"])
    asset._validate_bounds(intent["timeout_seconds"], intent["max_error_bytes"])
    if intent["max_response_bytes"] > MAX_BODY_BYTES or intent["max_error_bytes"] > MAX_ERROR_BYTES:
        raise ValueError("capture byte cap exceeded")
    fixed_intent = {
        "protocol": PROTOCOL,
        "method": "GET",
        "request_headers": _request_headers(page),
        "maximum_attempts": 1,
    }
    fixed_receipt = {
        "protocol": PROTOCOL,
        "attempts": 1,
        "source_authenticity_verified": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
    if _bytes({k: intent[k] for k in fixed_intent}) != _bytes(fixed_intent) or _bytes(
        {k: receipt[k] for k in fixed_receipt}
    ) != _bytes(fixed_receipt):
        raise ValueError("capture fixed fields changed")
    body = {k: v for k, v in receipt.items() if k != "record_sha256"}
    if receipt["request_sha256"] != _sha(_bytes(intent)) or receipt["record_sha256"] != _sha(
        _bytes(body)
    ):
        raise ValueError("capture metadata hash changed")
    for stamp in [intent["started_at"], receipt["finished_at"]]:
        asset._timestamp(stamp)
    status = receipt["response_status"]
    if not isinstance(receipt["response_headers"], list) or any(
        not isinstance(pair, list) or len(pair) != 2 or any(type(x) is not str for x in pair)
        for pair in receipt["response_headers"]
    ):
        raise ValueError("captured response header pairs required")
    if receipt["response_url"] is not None and type(receipt["response_url"]) is not str:
        raise ValueError("captured response URL must be a string")
    if receipt["error_type"] is not None and (
        type(receipt["error_type"]) is not str
        or re.fullmatch(r"[A-Za-z_]\w*", receipt["error_type"]) is None
    ):
        raise ValueError("captured error type required")
    if status is not None and (type(status) is not int or not 100 <= status <= 599):
        raise ValueError("invalid captured HTTP status")
    if type(receipt["body_truncated"]) is not bool:
        raise ValueError("Boolean truncation marker required")
    path = root / "body.bin"
    if receipt["body_sha256"] is None:
        if (
            path.exists()
            or receipt["retained_bytes"] is not None
            or receipt["body_truncated"]
            or receipt["outcome"] != "transport_error"
            or receipt["error_type"] is None
        ):
            raise ValueError("inconsistent missing HTTP body")
    else:
        if path.is_symlink() or not path.is_file():
            raise ValueError("regular captured body required")
        raw = path.read_bytes()
        limit = intent["max_response_bytes"] if status == 200 else intent["max_error_bytes"]
        if (
            status is None
            or _sha(raw) != receipt["body_sha256"]
            or type(receipt["retained_bytes"]) is not int
            or len(raw) != receipt["retained_bytes"]
            or len(raw) > limit
            or receipt["body_truncated"]
            and len(raw) != limit
        ):
            raise ValueError("captured HTTP body changed")
        outcome = (
            "url_mismatch"
            if receipt["response_url"] != intent["url"]
            else "http_error"
            if status != 200
            else "response_too_large"
            if receipt["body_truncated"]
            else "ok"
        )
        if receipt["outcome"] != outcome:
            raise ValueError("captured HTTP outcome changed")
    return cast(dict[str, Any], receipt)
