"""Offline acquisition contracts; fixture HTTP responses are not new live evidence."""

import copy
import hashlib
import io
import json
from email.message import Message
from urllib.error import HTTPError, URLError

import pytest
from test_answer_specific_aic_http import Response, transport
from test_answer_specific_image_label_v356 import ASSET, MISSING, OTHER, inputs

from bench import answer_specific_asset_evidence as legacy
from bench import answer_specific_document_records as records
from bench import answer_specific_primary_asset_identity as P


def prepared(**changes):
    spec, work, image = inputs(credit="CC0 Public Domain Designation", **changes)
    reg = {
        "run_id": "offline-primary-identity",
        "object_id": spec["object_id"],
        "artwork_source_url": spec["artwork_source_url"],
        "artwork_snapshot_sha256": spec["artwork_sha256"],
    }
    return reg, work, image


def acquire(tmp_path, *, response=None, **changes):
    reg, work, image = prepared(**changes)
    opener, calls = transport(Response(image) if response is None else response)
    root = tmp_path / "acquisition"
    result = P.freeze_primary_asset(root, reg, work, opener=opener)
    assert P.verify_acquisition(root) == result
    return root, result, calls


@pytest.mark.parametrize(
    "status,state",
    [
        (MISSING, "missing"),
        (None, "null"),
        (True, "present"),
        (False, "present"),
        ("unknown", "invalid"),
    ],
)
def test_unrelated_work_status_never_blocks_exact_image_acquisition(tmp_path, status, state):
    root, result, calls = acquire(tmp_path, public=status)
    assert calls == [("https://api.artic.edu/api/v1/images/" + ASSET, 15)]
    assert result["route"]["disposition"] == "image_credit_ready"
    assert result["route"]["http_request_count"] == 1
    field = result["api_pair"]["fields"]["artwork.is_public_domain"]
    assert field["state"] == state
    if status is not MISSING:
        assert field["value"] == status
    assert result["api_pair"]["identity_status"] == "matched"
    assert result["parsed_image_record"]["status"] == "parsed"
    observations = result["parsed_image_record"]["observations"]
    assert [row["path"] for row in observations] == [
        ["data", "id"],
        ["data", "artwork_ids"],
        ["data", "credit_line"],
    ]
    for row in observations:
        citation = row["citation"]
        text = (root / "image-capture/body.bin").read_text()
        assert text[citation["start"] : citation["end"]] == citation["quote"]
    assert result["publication_authority"] == "none"
    assert result["semantic_truth_verified"] is result["source_authenticity_verified"] is False
    assert not {"answer", "eligible", "rights_clearance", "computed_label"} & result.keys()


@pytest.mark.parametrize(
    "credit,state",
    [
        (MISSING, "missing"),
        (None, "null"),
        ("", "present"),
        ("  ", "present"),
        (True, "invalid"),
        (42, "invalid"),
        ({"text": "CC0"}, "invalid"),
    ],
)
def test_unusable_image_credit_requests_separate_page_evidence_without_fallback(
    tmp_path, credit, state
):
    image = {"id": ASSET, "artwork_ids": [456]}
    if credit is not MISSING:
        image["credit_line"] = credit
    root, result, calls = acquire(
        tmp_path,
        response=Response(json.dumps({"data": image}).encode()),
        public=True,
        notice="CC0 Public Domain Designation",
    )
    assert len(calls) == 1
    assert result["route"]["disposition"] == "page_evidence_required"
    assert result["api_pair"]["fields"]["image.credit_line"]["state"] == state
    assert result["parsed_image_record"]["status"] == "unresolved"
    assert not (root / "page-capture").exists()


@pytest.mark.parametrize("credit", ["CC0 Public Domain Designation", "Copyrighted", "0"])
def test_literal_nonempty_credit_is_not_mapped_to_an_eligibility_verdict(tmp_path, credit):
    root, result, calls = acquire(tmp_path, image_changes={"credit_line": credit}, public=MISSING)
    assert len(calls) == 1
    assert result["route"]["disposition"] == "image_credit_ready"
    assert result["parsed_image_record"]["observations"][-1]["value"] == credit
    assert not {"answer", "eligible", "rights_clearance", "computed_label"} & result.keys()


@pytest.mark.parametrize(
    "changes",
    [
        {"id": True},
        {"id": "456"},
        {"id": 999},
        {"id": None},
        {"image_id": None},
        {"image_id": True},
        {"image_id": "not-a-uuid"},
        {"image_id": ASSET.upper()},
    ],
)
def test_invalid_frozen_identity_records_zero_get_and_cannot_retry(tmp_path, changes):
    reg, work, image = prepared(work_changes=changes)
    opener, calls = transport(Response(image))
    root = tmp_path / "acquisition"
    result = P.freeze_primary_asset(root, reg, work, opener=opener)
    assert result["route"]["disposition"] == "identity_failure"
    assert result["route"]["http_request_count"] == 0 and calls == []
    assert not (root / "image-capture").exists()
    assert P.verify_acquisition(root) == result
    with pytest.raises(FileExistsError):
        P.freeze_primary_asset(root, reg, work, opener=opener)
    assert calls == []


@pytest.mark.parametrize(
    "kind", ["hash", "duplicate", "list", "missing-id", "missing-primary", "nan"]
)
def test_bad_snapshot_hash_or_json_never_dispatches_an_image_get(tmp_path, kind):
    reg, work, image = prepared()
    if kind == "hash":
        reg["artwork_snapshot_sha256"] = "0" * 64
    else:
        if kind == "duplicate":
            work = b'{"data":{"id":456,"id":456,"image_id":"' + ASSET.encode() + b'"}}'
        elif kind == "list":
            work = b'{"data":[]}'
        elif kind == "missing-id":
            work = json.dumps({"data": {"image_id": ASSET}}).encode()
        elif kind == "missing-primary":
            work = b'{"data":{"id":456}}'
        else:
            work = b'{"data":{"id":456,"image_id":"' + ASSET.encode() + b'","unused":NaN}}'
        reg["artwork_snapshot_sha256"] = hashlib.sha256(work).hexdigest()
    opener, calls = transport(Response(image))
    root = tmp_path / "acquisition"
    result = P.freeze_primary_asset(root, reg, work, opener=opener)
    assert result["route"]["disposition"] == "identity_failure" and calls == []
    assert P.verify_acquisition(root) == result


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/api/v1/artworks/456",
        "http://api.artic.edu/api/v1/artworks/456",
        "https://api.artic.edu/api/v1/artworks/999",
        "https://api.artic.edu/api/v1/artworks",
        "https://api.artic.edu/api/v1/artworks/456?fields=id&fields=image_id",
        "https://api.artic.edu/api/v1/artworks/456?fields=id,id,image_id",
        "https://api.artic.edu/api/v1/artworks/456#fragment",
        "https://api.artic.edu/api/v1/artworks/456?extra=1",
        "https://api.artic.edu:443/api/v1/artworks/456",
        "https://user@api.artic.edu/api/v1/artworks/456",
    ],
)
def test_registration_cannot_select_a_different_host_object_or_query(tmp_path, url):
    reg, work, image = prepared()
    reg["artwork_source_url"] = url
    opener, calls = transport(Response(image))
    root = tmp_path / "acquisition"
    with pytest.raises(ValueError):
        P.freeze_primary_asset(root, reg, work, opener=opener)
    assert calls == [] and not root.exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"id": OTHER},
        {"id": True},
        {"id": None},
        {"artwork_ids": [999]},
        {"artwork_ids": [456, 456]},
        {"artwork_ids": [True, 456]},
        {"artwork_ids": ["456"]},
    ],
)
def test_wrong_returned_image_or_reverse_artwork_join_cannot_supply_credit(tmp_path, changes):
    root, result, calls = acquire(tmp_path, image_changes=changes)
    assert len(calls) == 1 and result["route"]["disposition"] == "identity_failure"
    assert result["parsed_image_record"] is None
    assert result["api_pair"]["identity_status"] == "unresolved"


@pytest.mark.parametrize(
    "body",
    [
        b"not JSON",
        b'{"data":[]}',
        b'{"data":{"id":"' + ASSET.encode() + b'","id":"' + ASSET.encode() + b'"}}',
    ],
)
def test_bad_image_json_is_an_identity_failure_not_page_evidence(tmp_path, body):
    _, result, calls = acquire(tmp_path, response=Response(body))
    assert len(calls) == 1 and result["route"]["disposition"] == "identity_failure"


@pytest.mark.parametrize(
    "kind", ["403", "redirect", "self-redirect", "timeout", "url-mismatch", "oversize"]
)
def test_http_failure_preserves_first_diagnostics_and_cannot_fallback_or_retry(tmp_path, kind):
    reg, work, image = prepared()
    url = "https://api.artic.edu/api/v1/images/" + ASSET
    if kind == "403":
        response = Response(b"denied", status=403)
    elif kind in ["redirect", "self-redirect"]:
        headers = Message()
        headers.add_header("Location", url if kind == "self-redirect" else "https://example.org/")
        response = HTTPError(url, 302, "redirect", headers, io.BytesIO(b"redirect"))
    elif kind == "timeout":
        response = URLError("offline fixture: timeout")
    elif kind == "url-mismatch":
        response = Response(image, url="https://example.org/")
    else:
        response = Response(image)
    opener, calls = transport(response)
    root = tmp_path / "acquisition"
    kw = {"max_response_bytes": 10} if kind == "oversize" else {}
    result = P.freeze_primary_asset(root, reg, work, opener=opener, **kw)
    assert len(calls) == 1 and result["route"]["disposition"] == "transport_failure"
    assert result["route"]["http_request_count"] == 1 and result["api_pair"] is None
    assert P.verify_acquisition(root) == result
    with pytest.raises(FileExistsError):
        P.freeze_primary_asset(root, reg, work, opener=opener)
    assert len(calls) == 1


def test_acquisition_and_http_intents_precede_the_only_get(tmp_path):
    reg, work, image = prepared(public=None)
    root = tmp_path / "acquisition"

    def check(request):
        intent = json.loads((root / "acquisition-intent.json").read_bytes())
        http_intent = json.loads((root / "image-capture/intent.json").read_bytes())
        assert intent["image_source_url"] == http_intent["url"] == request.full_url
        assert (root / "work-identity.json").is_file()
        assert (root / "artwork.raw").read_bytes() == work
        assert not (root / "resolution.json").exists()

    opener, calls = transport(Response(image), check)
    result = P.freeze_primary_asset(root, reg, work, opener=opener)
    assert len(calls) == 1 and P.verify_acquisition(root) == result


def test_interrupted_capture_is_preserved_and_cannot_issue_a_second_get(tmp_path):
    reg, work, _ = prepared()
    opener, calls = transport(RuntimeError("fixture: interrupted outside HTTP handler"))
    root = tmp_path / "acquisition"
    with pytest.raises(RuntimeError):
        P.freeze_primary_asset(root, reg, work, opener=opener)
    assert len(calls) == 1
    assert (root / "acquisition-intent.json").is_file()
    assert (root / "image-capture/intent.json").is_file()
    assert not (root / "resolution.json").exists()
    with pytest.raises(FileExistsError):
        P.freeze_primary_asset(root, reg, work, opener=opener)
    assert len(calls) == 1


def test_duplicate_receipt_keys_are_not_accepted_as_verified_metadata(tmp_path):
    root, _, _ = acquire(tmp_path)
    path = root / "image-capture/receipt.json"
    raw = path.read_bytes()
    path.write_bytes(raw[:-1] + b',"attempts":1}')
    with pytest.raises(ValueError, match="duplicate"):
        P.verify_acquisition(root)


@pytest.mark.parametrize(
    "mutation",
    ["route", "authority", "work-flag-coercion", "body", "limits", "unexpected-capture", "symlink"],
)
def test_replay_rejects_tampering_even_when_resolution_is_resealed(tmp_path, mutation):
    reg, work, image = prepared(public=None)
    root = tmp_path / "acquisition"
    if mutation == "unexpected-capture":
        reg["artwork_snapshot_sha256"] = "0" * 64
    result = P.freeze_primary_asset(root, reg, work, opener=transport(Response(image))[0])
    if mutation == "route":
        result["route"]["http_request_count"] = True
    elif mutation == "authority":
        result["publication_authority"] = "binary"
    elif mutation == "work-flag-coercion":
        result["api_pair"]["fields"]["artwork.is_public_domain"].update(
            state="present", value=False
        )
    elif mutation == "body":
        (root / "image-capture/body.bin").write_bytes(b"changed source")
    elif mutation == "limits":
        intent = json.loads((root / "acquisition-intent.json").read_bytes())
        intent["timeout_seconds"] = 14
        (root / "acquisition-intent.json").write_text(json.dumps(intent))
    elif mutation == "unexpected-capture":
        (root / "image-capture").mkdir()
    else:
        path = root / "artwork.raw"
        path.rename(root / "original")
        path.symlink_to(root / "original")
    body = {k: v for k, v in result.items() if k not in ["record_sha256", "format"]}
    (root / "resolution.json").write_bytes(P.base._bytes(P._seal("resolution", **body)))
    with pytest.raises(ValueError):
        P.verify_acquisition(root)


def test_legacy_parser_and_acquisition_contracts_remain_strict():
    reg, work, image = prepared(public=None)
    legacy_reg = {k: v for k, v in reg.items() if k != "protocol"}
    called = []
    result = legacy.resolve_primary_asset(
        legacy_reg,
        work,
        fetched_at="2026-11-14T00:00:00Z",
        fetcher=lambda *args: called.append(args) or image,
    )
    legacy.verify_resolution(result, work)
    assert result["status"] == "unresolved" and result["fetch_count"] == 0 and called == []
    parsed = records.parse_record(
        {
            "issuer": "aic",
            "object_id": 456,
            "source_url": reg["artwork_source_url"],
            "snapshot_sha256": reg["artwork_snapshot_sha256"],
        },
        work,
    )
    assert parsed["status"] == "unresolved"


@pytest.mark.parametrize(
    "changes",
    [
        {"object_id": True},
        {"maximum_fetches": True},
        {"maximum_fetches": 2},
        {"timeout_seconds": True},
        {"max_response_bytes": 0},
        {"max_error_bytes": 65537},
    ],
)
def test_invalid_typed_bounds_do_not_reserve_or_send(tmp_path, changes):
    reg, work, image = prepared()
    reg = copy.deepcopy(reg)
    kw = {}
    for k, v in changes.items():
        (reg if k in ["object_id", "maximum_fetches"] else kw)[k] = v
    opener, calls = transport(Response(image))
    root = tmp_path / "acquisition"
    with pytest.raises(ValueError):
        P.freeze_primary_asset(root, reg, work, opener=opener, **kw)
    assert calls == [] and not root.exists()
