"""Exact primary-asset acquisition is bounded and verdict-free."""

import hashlib
import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from bench import answer_specific_asset_evidence as E

ASSET = "12345678-1234-1234-1234-123456789abc"
FETCHED_AT = "2026-11-14T18:00:00Z"


def work_record(*, image_id=ASSET, public_domain=True):
    raw = json.dumps(
        {"data": {"id": 456, "is_public_domain": public_domain, "image_id": image_id}}
    ).encode()
    registration = {
        "protocol": E.PROTOCOL,
        "run_id": "unit-primary-asset",
        "object_id": 456,
        "artwork_source_url": (
            "https://api.artic.edu/api/v1/artworks/456?fields=id,is_public_domain,image_id"
        ),
        "artwork_snapshot_sha256": hashlib.sha256(raw).hexdigest(),
        "maximum_fetches": 1,
    }
    return registration, raw


def asset_record(**changes):
    data = {"id": ASSET, "artwork_ids": [456], "credit_line": "CC0 Public Domain Designation"}
    data.update(changes)
    return json.dumps({"data": data}).encode()


def test_fetches_only_primary_uuid_and_freezes_exact_bytes_without_a_verdict():
    registration, artwork_raw = work_record()
    asset_raw = asset_record()
    calls = []

    def fetch(url, timeout, limit):
        calls.append((url, timeout, limit))
        return asset_raw

    result = E.resolve_primary_asset(
        registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=fetch
    )
    assert result["status"] == "acquired", result
    assert result["fetch_count"] == 1
    assert calls == [(E._AIC_IMAGE_PREFIX + ASSET, E.DEFAULT_TIMEOUT_SECONDS, E.MAX_RESPONSE_BYTES)]
    assert result["asset_document_sha256"] == hashlib.sha256(asset_raw).hexdigest()
    assert bytes.fromhex(result["asset_raw_hex"]) == asset_raw
    assert result["asset_record"]["observations"][2]["value"] == "CC0 Public Domain Designation"
    assert not {"answer", "eligible", "permission", "rights_clearance"} & result.keys()
    E.verify_resolution(result, artwork_raw)


def test_no_primary_image_is_unknown_without_a_network_call():
    registration, artwork_raw = work_record(image_id=None)
    calls = []
    result = E.resolve_primary_asset(
        registration,
        artwork_raw,
        fetched_at=FETCHED_AT,
        fetcher=lambda *args: calls.append(args) or asset_record(),
    )
    assert result["status"] == "unresolved"
    assert result["fetch_count"] == 0
    assert result["asset_id"] is None
    assert calls == []
    E.verify_resolution(result, artwork_raw)


def test_freeze_writes_literal_work_and_asset_bytes(tmp_path):
    registration, artwork_raw = work_record()
    asset_raw = asset_record()
    root = tmp_path / "evidence"
    result = E.freeze_resolution(
        root,
        registration,
        artwork_raw,
        fetched_at=FETCHED_AT,
        fetcher=lambda *_: asset_raw,
    )
    assert (root / "artwork.raw").read_bytes() == artwork_raw
    assert (root / "asset.raw").read_bytes() == asset_raw
    assert json.loads((root / "resolution.json").read_text()) == result


def test_malformed_primary_uuid_stays_unresolved_and_is_never_fetched():
    registration, artwork_raw = work_record(image_id="not-an-aic-uuid")
    calls = []
    result = E.resolve_primary_asset(
        registration,
        artwork_raw,
        fetched_at=FETCHED_AT,
        fetcher=lambda *args: calls.append(args) or asset_record(),
    )
    assert result["status"] == "unresolved"
    assert result["fetch_count"] == 0
    assert calls == []


def test_fetched_asset_id_must_equal_the_frozen_primary_uuid():
    registration, artwork_raw = work_record()
    raw = asset_record(id="87654321-1234-1234-1234-123456789abc")
    result = E.resolve_primary_asset(
        registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=lambda *_: raw
    )
    assert result["status"] == "unresolved"
    assert result["asset_record"]["status"] == "unresolved"
    assert result["asset_document_sha256"] == hashlib.sha256(raw).hexdigest()
    E.verify_resolution(result, artwork_raw)


def test_fetched_asset_must_join_back_to_the_expected_artwork():
    registration, artwork_raw = work_record()
    result = E.resolve_primary_asset(
        registration,
        artwork_raw,
        fetched_at=FETCHED_AT,
        fetcher=lambda *_: asset_record(artwork_ids=[999]),
    )
    assert result["status"] == "unresolved"
    assert result["asset_record"]["status"] == "unresolved"


def test_missing_or_blank_asset_credit_stays_unresolved():
    registration, artwork_raw = work_record()
    missing = json.dumps({"data": {"id": ASSET, "artwork_ids": [456]}}).encode()
    for raw in (missing, asset_record(credit_line=" "), asset_record(credit_line=None)):
        result = E.resolve_primary_asset(
            registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=lambda *_args, raw=raw: raw
        )
        assert result["status"] == "unresolved"
        assert result["asset_record"]["status"] == "unresolved"
        assert "answer" not in result


def test_unrelated_metadata_cc0_cannot_substitute_for_missing_asset_credit():
    registration, artwork_raw = work_record()
    raw = json.dumps(
        {
            "data": {"id": ASSET, "artwork_ids": [456]},
            "info": {"license_text": "CC0"},
        }
    ).encode()
    result = E.resolve_primary_asset(
        registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=lambda *_: raw
    )
    assert result["status"] == "unresolved"
    assert result["asset_record"]["status"] == "unresolved"


def test_explicit_negative_credit_is_evidence_not_an_automatic_no():
    registration, artwork_raw = work_record(public_domain=False)
    raw = asset_record(credit_line="Copyrighted; permission required")
    result = E.resolve_primary_asset(
        registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=lambda *_: raw
    )
    assert result["status"] == "acquired"
    assert result["asset_record"]["observations"][2]["value"] == (
        "Copyrighted; permission required"
    )
    assert not {"answer", "eligible", "permission", "rights_clearance"} & result.keys()


def test_conflicting_work_and_image_signals_are_preserved_without_a_binary_inference():
    registration, artwork_raw = work_record(public_domain=False)
    raw = asset_record(credit_line="CC0 Public Domain Designation")
    result = E.resolve_primary_asset(
        registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=lambda *_: raw
    )
    assert result["status"] == "acquired"
    assert result["artwork_record"]["observations"][1]["value"] is False
    assert result["asset_record"]["observations"][2]["value"] == ("CC0 Public Domain Designation")
    assert "answer" not in result


def test_fetch_failure_and_oversize_response_preserve_unresolved():
    registration, artwork_raw = work_record()

    def failed(*_):
        raise OSError("offline")

    failed_result = E.resolve_primary_asset(
        registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=failed
    )
    assert failed_result["status"] == "unresolved"
    assert failed_result["fetch_count"] == 1
    assert failed_result["asset_raw_hex"] is None

    large_result = E.resolve_primary_asset(
        registration,
        artwork_raw,
        fetched_at=FETCHED_AT,
        fetcher=lambda *_: b"x" * 33,
        max_response_bytes=32,
    )
    assert large_result["status"] == "unresolved"
    assert large_result["fetch_count"] == 1
    assert large_result["asset_raw_hex"] is None


def test_registration_has_no_arbitrary_asset_selector():
    registration, artwork_raw = work_record()
    registration["asset_id"] = ASSET
    try:
        E.resolve_primary_asset(
            registration,
            artwork_raw,
            fetched_at=FETCHED_AT,
            fetcher=lambda *_: asset_record(),
        )
    except ValueError:
        pass
    else:
        raise AssertionError("free-form asset selectors must be rejected")


def test_existing_output_directory_never_spends_another_fetch(tmp_path):
    registration, artwork_raw = work_record()
    root = tmp_path / "already-reserved"
    root.mkdir()
    calls = []
    with pytest.raises(FileExistsError):
        E.freeze_resolution(
            root,
            registration,
            artwork_raw,
            fetched_at=FETCHED_AT,
            fetcher=lambda *args: calls.append(args) or asset_record(),
        )
    assert calls == []


def test_capture_intent_and_work_are_persisted_before_network(tmp_path):
    registration, artwork_raw = work_record()
    root = tmp_path / "reserved"

    def fetch(*_):
        assert (root / "artwork.raw").read_bytes() == artwork_raw
        assert json.loads((root / "registration.json").read_text()) == registration
        intent = json.loads((root / "fetch-intent.json").read_text())
        assert intent["maximum_fetches"] == 1
        assert intent["artwork_document_sha256"] == hashlib.sha256(artwork_raw).hexdigest()
        raise OSError("offline")

    result = E.freeze_resolution(
        root, registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=fetch
    )
    E.verify_resolution(result, artwork_raw)
    with pytest.raises(FileExistsError):
        E.freeze_resolution(
            root,
            registration,
            artwork_raw,
            fetched_at=FETCHED_AT,
            fetcher=lambda *_: pytest.fail("second fetch"),
        )


@pytest.mark.parametrize("mode", ["zero", "failed", "acquired"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("semantic_truth_verified", True),
        ("source_authenticity_verified", True),
        ("publication_authority", "release_binary"),
        ("extra_field", "ignored"),
    ],
)
def test_resealed_records_cannot_claim_truth_authority_or_extra_fields(mode, field, value):
    registration, artwork_raw = work_record(image_id=None if mode == "zero" else ASSET)

    def fetch(*_):
        if mode == "failed":
            raise OSError("offline")
        return asset_record()

    result = E.resolve_primary_asset(
        registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=fetch
    )
    body = {k: v for k, v in result.items() if k not in {"format", "record_sha256"}}
    body[field] = value
    with pytest.raises(ValueError):
        E.verify_resolution(E._record(**body), artwork_raw)


def test_resealed_zero_fetch_record_cannot_add_an_asset_or_boolean_count():
    registration, artwork_raw = work_record(image_id=None)
    result = E.resolve_primary_asset(
        registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=lambda *_: pytest.fail("fetch")
    )
    for field, value in [("asset_id", ASSET), ("fetch_count", False)]:
        body = {k: v for k, v in result.items() if k not in {"format", "record_sha256"}}
        body[field] = value
        with pytest.raises(ValueError):
            E.verify_resolution(E._record(**body), artwork_raw)


@pytest.mark.parametrize(
    "suffix", ["", "../artworks/1", ASSET + "?fields=id", ASSET + "/", ASSET + "#x"]
)
def test_fetcher_rejects_nonexact_image_urls_before_network(monkeypatch, suffix):
    monkeypatch.setattr(E, "build_opener", lambda *_: pytest.fail("network opener"))
    with pytest.raises(ValueError, match="derived AIC image endpoint"):
        E.fetch_https(E._AIC_IMAGE_PREFIX + suffix, 1, 64)


@pytest.mark.parametrize("timeout,limit", [(True, 64), (1.5, 64), (1, False), (1, 1.5), (0, 64)])
def test_invalid_fetch_bounds_do_not_issue_a_request(timeout, limit):
    registration, artwork_raw = work_record()
    with pytest.raises(ValueError, match="integer fetch bounds"):
        E.resolve_primary_asset(
            registration,
            artwork_raw,
            fetched_at=FETCHED_AT,
            timeout_seconds=timeout,
            max_response_bytes=limit,
            fetcher=lambda *_: pytest.fail("network"),
        )


def test_cli_verify_checks_the_supplied_registration(tmp_path, monkeypatch):
    registration, artwork_raw = work_record()
    result = E.resolve_primary_asset(
        registration, artwork_raw, fetched_at=FETCHED_AT, fetcher=lambda *_: asset_record()
    )
    registration["run_id"] = "different-run"
    paths = {name: tmp_path / name for name in ["registration.json", "resolution.json", "work.raw"]}
    paths["registration.json"].write_text(json.dumps(registration))
    paths["resolution.json"].write_text(json.dumps(result))
    paths["work.raw"].write_bytes(artwork_raw)
    monkeypatch.setattr(
        "sys.argv",
        [
            "asset-resolver",
            "verify",
            "--registration",
            str(paths["registration.json"]),
            "--resolution",
            str(paths["resolution.json"]),
            "--artwork-file",
            str(paths["work.raw"]),
        ],
    )
    with pytest.raises(SystemExit) as error:
        E.main()
    assert error.value.code == 2


def test_intent_write_failure_prevents_fetch_and_keeps_the_slot_reserved(tmp_path, monkeypatch):
    registration, artwork_raw = work_record()
    root = tmp_path / "interrupted"
    write = E._write_new

    def interrupted(path, raw):
        if path.name == "fetch-intent.json":
            raise OSError("write failed")
        write(path, raw)

    monkeypatch.setattr(E, "_write_new", interrupted)
    with pytest.raises(OSError, match="write failed"):
        E.freeze_resolution(
            root,
            registration,
            artwork_raw,
            fetched_at=FETCHED_AT,
            fetcher=lambda *_: pytest.fail("unrecorded fetch"),
        )
    with pytest.raises(FileExistsError):
        E.freeze_resolution(
            root,
            registration,
            artwork_raw,
            fetched_at=FETCHED_AT,
            fetcher=lambda *_: pytest.fail("retry after interrupted capture"),
        )


@pytest.mark.parametrize(
    "response_url,status,payload,error",
    [
        (E._AIC_IMAGE_PREFIX + ASSET, 200, b"{}", None),
        ("https://example.org/redirected", 200, b"{}", "response URL differs"),
        (E._AIC_IMAGE_PREFIX + ASSET, 503, b"{}", "non-200"),
        (E._AIC_IMAGE_PREFIX + ASSET, 200, b"x" * 65, "exceeded byte limit"),
    ],
)
def test_transport_checks_url_status_and_bounded_read(
    monkeypatch, response_url, status, payload, error
):
    reads = []

    def read(limit):
        reads.append(limit)
        return payload[:limit]

    @contextmanager
    def open_response(request, timeout):
        assert request.full_url == E._AIC_IMAGE_PREFIX + ASSET
        assert request.get_method() == "GET" and timeout == 12
        assert request.get_header("User-agent") == E.HTTP_REQUEST_HEADERS["User-Agent"]
        assert request.get_header("Aic-user-agent") == E.HTTP_REQUEST_HEADERS["AIC-User-Agent"]
        yield SimpleNamespace(geturl=lambda: response_url, status=status, read=read)

    def opener(handler):
        assert isinstance(handler, E._NoRedirect)
        return SimpleNamespace(open=open_response)

    monkeypatch.setattr(E, "build_opener", opener)
    if error:
        with pytest.raises(ValueError, match=error):
            E.fetch_https(E._AIC_IMAGE_PREFIX + ASSET, 12, 64)
    else:
        assert E.fetch_https(E._AIC_IMAGE_PREFIX + ASSET, 12, 64) == payload
    assert reads == ([65] if status == 200 and response_url == E._AIC_IMAGE_PREFIX + ASSET else [])
