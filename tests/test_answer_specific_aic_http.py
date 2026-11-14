"""First HTTP error is frozen as evidence; no network/retry in these tests."""

import hashlib
import io
import json
from email.message import Message
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

from bench import answer_specific_aic_http as H
from bench import answer_specific_asset_evidence as E

ASSET = "12345678-1234-1234-1234-123456789abc"
URL = "https://api.artic.edu/api/v1/images/" + ASSET
CATALOG = (
    "https://api.artic.edu/api/v1/artworks?limit=100&fields=id,title,is_public_domain,image_id"
)


class Response:
    def __init__(self, body, status=200, url=URL):
        self.status = status
        self.url = url
        self.headers = Message()
        self.headers.add_header("Content-Type", "application/json")
        self.headers.add_header("X-Example", "one")
        self.headers.add_header("X-Example", "two")
        self.stream = io.BytesIO(body)
        self.reads = []

    def geturl(self):
        return self.url

    def read(self, limit):
        self.reads.append(limit)
        return self.stream.read(limit)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stream.close()


def transport(response, callback=None):
    calls = []

    def open_request(request, timeout):
        calls.append((request.full_url, timeout))
        if callback:
            callback(request)
        if isinstance(response, Exception):
            raise response
        return response

    return SimpleNamespace(open=open_request), calls


def test_success_freezes_intent_before_get_headers_and_duplicate_response_headers(tmp_path):
    root = tmp_path / "capture"

    def check_request(request):
        intent = json.loads((root / "intent.json").read_bytes())
        headers = {k.lower(): v for k, v in request.header_items()}
        assert headers["user-agent"] == E.HTTP_REQUEST_HEADERS["User-Agent"]
        assert headers["aic-user-agent"] == E.HTTP_REQUEST_HEADERS["AIC-User-Agent"]
        assert intent["url"] == request.full_url == CATALOG
        assert request.get_method() == "GET"

    response = Response(b'{"data":[]}', url=CATALOG)
    opener, calls = transport(response, check_request)
    receipt = H.capture_get(root, CATALOG, opener=opener)
    assert receipt["outcome"] == "ok" and receipt["response_status"] == 200
    assert calls == [(CATALOG, 15)] and response.reads == [H.MAX_BODY_BYTES + 1]
    assert receipt["response_headers"][-2:] == [["X-Example", "one"], ["X-Example", "two"]]
    assert H.verify_capture(root) == receipt


def test_403_preserves_status_headers_and_literal_body_without_retry(tmp_path):
    headers = Message()
    headers.add_header("Content-Type", "text/plain")
    headers.add_header("X-Request-ID", "diagnostic")
    error = HTTPError(URL, 403, "Forbidden", headers, io.BytesIO(b"access denied"))
    opener, calls = transport(error)
    root = tmp_path / "capture"
    result = H.capture_get(root, URL, opener=opener)
    assert result["outcome"] == "http_error" and result["response_status"] == 403
    assert result["error_type"] == "HTTPError" and len(calls) == 1
    assert (root / "body.bin").read_bytes() == b"access denied"
    assert ["X-Request-ID", "diagnostic"] in result["response_headers"]
    assert H.verify_capture(root) == result
    with pytest.raises(FileExistsError):
        H.capture_get(root, URL, opener=opener)
    assert len(calls) == 1


@pytest.mark.parametrize("status", [200, 403])
def test_oversize_bodies_are_prefixes_not_claimed_as_complete(tmp_path, status):
    response = Response(b"abcdefghij", status=status)
    opener, calls = transport(response)
    root = tmp_path / "capture"
    result = H.capture_get(root, URL, opener=opener, max_response_bytes=5, max_error_bytes=3)
    limit = 5 if status == 200 else 3
    assert response.reads == [limit + 1] and len(calls) == 1
    assert (root / "body.bin").read_bytes() == b"abcdefghij"[:limit]
    assert result["body_truncated"] is True
    assert result["outcome"] == ("response_too_large" if status == 200 else "http_error")
    assert H.verify_capture(root) == result


def test_transport_failure_does_not_invent_http_status_or_empty_body(tmp_path):
    opener, calls = transport(URLError("network unavailable"))
    root = tmp_path / "capture"
    result = H.capture_get(root, URL, opener=opener)
    assert result["outcome"] == "transport_error" and len(calls) == 1
    assert result["response_status"] is None and result["body_sha256"] is None
    assert not (root / "body.bin").exists()
    H.verify_capture(root)


def test_read_failure_preserves_received_status_without_inventing_body(tmp_path):
    class Interrupted(Response):
        def read(self, _):
            raise TimeoutError("read interrupted")

    root = tmp_path / "capture"
    result = H.capture_get(root, URL, opener=transport(Interrupted(b""))[0])
    assert result["response_status"] == 200 and result["error_type"] == "TimeoutError"
    assert result["outcome"] == "transport_error" and result["body_sha256"] is None
    H.verify_capture(root)


def test_http_error_without_headers_still_captures_literal_body(tmp_path):
    error = HTTPError(URL, 403, "Forbidden", None, io.BytesIO(b"denied"))
    root = tmp_path / "capture"
    result = H.capture_get(root, URL, opener=transport(error)[0])
    assert result["response_headers"] == [] and result["response_status"] == 403
    assert (root / "body.bin").read_bytes() == b"denied"
    H.verify_capture(root)


def test_unexpected_response_url_cannot_be_accepted_as_success(tmp_path):
    root = tmp_path / "capture"
    result = H.capture_get(
        root, URL, opener=transport(Response(b"{}", url="https://example.org/"))[0]
    )
    assert result["outcome"] == "url_mismatch"
    H.verify_capture(root)


def test_redirect_error_is_captured_without_following_location(tmp_path):
    headers = Message()
    headers.add_header("Location", "https://example.org/")
    error = HTTPError(URL, 302, "redirect refused", headers, io.BytesIO(b"redirect"))
    opener, calls = transport(error)
    result = H.capture_get(tmp_path / "capture", URL, opener=opener)
    assert result["outcome"] == "http_error" and result["response_status"] == 302
    assert calls == [(URL, 15)]


@pytest.mark.parametrize(
    "url",
    [
        "http://api.artic.edu/api/v1/artworks",
        "https://api.artic.edu.evil/api/v1/artworks",
        "https://user@api.artic.edu/api/v1/artworks",
        CATALOG + "&limit=1",
        URL + "?fields=id",
        "https://api.artic.edu/api/v1/artworks?limit=101",
        "https://api.artic.edu/api/v1/artworks?fields=id,unsupported",
        URL + "/extra",
        "https://api.artic.edu/api/v1/artworks?fields=id,id",
        CATALOG + "#fragment",
    ],
)
def test_invalid_endpoints_never_reserve_or_issue_requests(tmp_path, url):
    opener, calls = transport(Response(b"{}"))
    root = tmp_path / "capture"
    with pytest.raises(ValueError):
        H.capture_get(root, url, opener=opener)
    assert calls == [] and not root.exists()


def test_failed_intent_persistence_prevents_network(tmp_path, monkeypatch):
    opener, calls = transport(Response(b"{}"))
    monkeypatch.setattr(H, "_write", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        H.capture_get(tmp_path / "capture", URL, opener=opener)
    assert calls == []


def test_body_corruption_fails_offline_replay(tmp_path):
    root = tmp_path / "capture"
    H.capture_get(root, URL, opener=transport(Response(b"{}"))[0])
    (root / "body.bin").write_bytes(b"[]")
    with pytest.raises(ValueError, match="body changed"):
        H.verify_capture(root)


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_authenticity_verified", True),
        ("semantic_truth_verified", True),
        ("attempts", True),
        ("outcome", "ok"),
        ("extra", "ignored"),
    ],
)
def test_resealed_error_receipt_cannot_claim_authority_or_success(tmp_path, field, value):
    root = tmp_path / "capture"
    result = H.capture_get(root, URL, opener=transport(Response(b"denied", status=403))[0])
    result[field] = value
    result.pop("record_sha256")
    result["record_sha256"] = H._sha(H._bytes(result))
    (root / "receipt.json").write_bytes(H._bytes(result))
    with pytest.raises(ValueError):
        H.verify_capture(root)


@pytest.mark.parametrize("status", [200, 403])
def test_resolver_integration_keeps_capture_and_native_evidence_separate(tmp_path, status):
    work = json.dumps({"data": {"id": 456, "is_public_domain": True, "image_id": ASSET}}).encode()
    image = json.dumps(
        {
            "data": {
                "id": ASSET,
                "artwork_ids": [456],
                "credit_line": "CC0 Public Domain Designation",
            }
        }
    ).encode()
    opener, calls = transport(Response(image if status == 200 else b"forbidden", status=status))
    capture = tmp_path / "http"

    def fetch(url, timeout, limit):
        result = H.capture_get(
            capture, url, timeout_seconds=timeout, max_response_bytes=limit, opener=opener
        )
        if result["outcome"] != "ok":
            raise OSError("exact source capture failed")
        return (capture / "body.bin").read_bytes()

    registration = {
        "run_id": "http-native-integration",
        "object_id": 456,
        "artwork_source_url": "https://api.artic.edu/api/v1/artworks/456",
        "artwork_snapshot_sha256": hashlib.sha256(work).hexdigest(),
    }
    result = E.freeze_resolution(
        tmp_path / "native", registration, work, fetched_at="2026-11-14T19:00:00Z", fetcher=fetch
    )
    E.verify_resolution(result, work)
    H.verify_capture(capture)
    assert len(calls) == 1 and result["fetch_count"] == 1
    assert result["status"] == ("acquired" if status == 200 else "unresolved")
    assert "answer" not in result


def test_artwork_page_capture_binds_object_id_and_html_headers(tmp_path):
    url = "https://www.artic.edu/artworks/456/example-artwork"

    def check(request):
        assert request.get_header("Accept") == "text/html"

    opener, calls = transport(Response(b"<html>page</html>", url=url), check)
    root = tmp_path / "page"
    result = H.capture_artwork_page(root, url, object_id=456, opener=opener)
    assert result["outcome"] == "ok" and calls == [(url, 15)]
    assert json.loads((root / "intent.json").read_bytes())["artwork_object_id"] == 456
    assert H.verify_capture(root) == result
    # The API entry point remains restricted to API resources.
    with pytest.raises(ValueError):
        H.capture_get(tmp_path / "api", url, opener=opener)


@pytest.mark.parametrize(
    "url,object_id",
    [
        ("https://www.artic.edu/artworks/456/example-artwork", 123),
        ("https://www.artic.edu/artworks/456/example-artwork", True),
        ("https://www.artic.edu/artworks/456/example-artwork?x=1", 456),
        ("https://www.artic.edu.evil/artworks/456/example-artwork", 456),
        ("https://www.artic.edu/artworks/456/example-artwork/other", 456),
    ],
)
def test_artwork_page_mismatch_is_rejected_before_a_request(tmp_path, url, object_id):
    opener, calls = transport(Response(b""))
    with pytest.raises(ValueError):
        H.capture_artwork_page(tmp_path / "page", url, object_id=object_id, opener=opener)
    assert calls == []
