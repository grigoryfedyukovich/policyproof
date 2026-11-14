"""Typed observations must not become an image-permission oracle."""

import copy
import hashlib
import json

import pytest

from bench import answer_specific_document_records as R


def prepared(issuer="cma", value="Copyrighted", **changes):
    field = {"cma": "share_license_status", "aic": "is_public_domain", "met": "isPublicDomain"}[
        issuer
    ]
    row = {"objectID" if issuer == "met" else "id": 123, field: value}
    if issuer != "cma":
        row["image_id" if issuer == "aic" else "primaryImage"] = "image-123"
    row.update(changes)
    body = row if issuer == "met" else {"data": row, "license_text": "All catalogue metadata CC0"}
    raw = json.dumps(body, ensure_ascii=False, indent=2).encode()
    url = {
        "cma": "https://openaccess-api.clevelandart.org/api/artworks/123",
        "aic": "https://api.artic.edu/api/v1/artworks/123?fields=id,title,is_public_domain,image_id",
        "met": "https://collectionapi.metmuseum.org/public/collection/v1/objects/123",
    }[issuer]
    return {
        "issuer": issuer,
        "object_id": 123,
        "source_url": url,
        "snapshot_sha256": hashlib.sha256(raw).hexdigest(),
    }, raw


@pytest.mark.parametrize(
    "issuer,value",
    [
        ("cma", "CC0"),
        ("cma", "Copyrighted"),
        ("cma", "Other"),
        ("aic", True),
        ("aic", False),
        ("met", True),
        ("met", False),
    ],
)
def test_observes_exact_fields_without_returning_permission(issuer, value):
    spec, raw = prepared(issuer, value)
    result = R.parse_record(spec, raw)
    assert result["status"] == "parsed", result
    assert (
        result["observations"][1]["value"] is value
        if type(value) is bool
        else result["observations"][1]["value"] == value
    )
    assert not {"answer", "eligible", "permission", "value"} & result.keys()
    assert result["source_authenticity_verified"] is False
    assert result["semantic_truth_verified"] is False
    for item in result["observations"]:
        span = item["citation"]
        assert raw.decode()[span["start"] : span["end"]] == span["quote"]
    R.verify_record(result, raw)


def test_metadata_cc0_does_not_override_copyrighted_image_or_missing_field():
    spec, raw = prepared()
    assert R.parse_record(spec, raw)["observations"][1]["value"] == "Copyrighted"
    body = json.loads(raw)
    del body["data"]["share_license_status"]
    raw = json.dumps(body).encode()
    spec["snapshot_sha256"] = hashlib.sha256(raw).hexdigest()
    assert R.parse_record(spec, raw)["status"] == "unresolved"


@pytest.mark.parametrize(
    "issuer,value",
    [
        ("cma", "CC-BY"),
        ("cma", True),
        ("cma", None),
        ("aic", "true"),
        ("aic", 1),
        ("aic", None),
        ("met", 0),
    ],
)
def test_missing_unknown_or_coerced_status_is_unresolved(issuer, value):
    spec, raw = prepared(issuer, value)
    assert R.parse_record(spec, raw)["status"] == "unresolved"


@pytest.mark.parametrize(
    "mutation",
    ["id", "id-string", "hash", "url-id", "host", "scheme", "userinfo", "query", "version"],
)
def test_foreign_identity_and_source_cannot_be_selected(mutation):
    spec, raw = prepared()
    if mutation == "id":
        spec["object_id"] = 124
    elif mutation == "id-string":
        body = json.loads(raw)
        body["data"]["id"] = "123"
        raw = json.dumps(body).encode()
        spec["snapshot_sha256"] = hashlib.sha256(raw).hexdigest()
    elif mutation == "hash":
        spec["snapshot_sha256"] = "0" * 64
    elif mutation == "url-id":
        spec["source_url"] = spec["source_url"].replace("/123", "/124")
    elif mutation == "host":
        spec["source_url"] = spec["source_url"].replace("clevelandart.org", "example.org")
    elif mutation == "scheme":
        spec["source_url"] = spec["source_url"].replace("https:", "file:")
    elif mutation == "userinfo":
        spec["source_url"] = spec["source_url"].replace("https://", "https://museum@")
    elif mutation == "query":
        spec["source_url"] += "?id=124"
    else:
        spec["source_url"] = spec["source_url"].replace("/api/", "/api/v99/")
    result = R.parse_record(spec, raw)
    assert result["status"] == "unresolved", result
    assert result["observations"] == []


def test_nested_decoy_fields_and_escaped_keys_have_exact_unambiguous_spans():
    spec, _ = prepared()
    # Construct a legal escaped-string decoy while retaining an escaped real key.
    raw = (
        json.dumps(
            {
                "data": {
                    "description": 'decoy: "share_license_status":"CC0"',
                    "nested": {"id": 999},
                    "id": 123,
                    "share_license_status": "Copyrighted",
                }
            },
            ensure_ascii=False,
        )
        .replace('"id": 123', '"\\u0069d": 123')
        .encode()
    )
    spec["snapshot_sha256"] = hashlib.sha256(raw).hexdigest()
    result = R.parse_record(spec, raw)
    assert result["status"] == "parsed"
    assert result["observations"][0]["value"] == 123
    assert result["observations"][1]["value"] == "Copyrighted"
    assert "\\u0069d" in result["observations"][0]["citation"]["quote"]


@pytest.mark.parametrize(
    "raw",
    [
        b'{"data":{"id":123,"id":123}}',
        b'{"data":{"id":123,"share_license_status":NaN}}',
        b"{",
        b"[]",
        b"\xff",
    ],
)
def test_non_strict_documents_are_unresolved(raw):
    spec, _ = prepared()
    spec["snapshot_sha256"] = hashlib.sha256(raw).hexdigest()
    assert R.parse_record(spec, raw)["status"] == "unresolved"


def test_multiple_cma_records_do_not_allow_choosing_a_convenient_one():
    spec, raw = prepared()
    body = json.loads(raw)
    body["data"] = [body["data"], {**body["data"], "id": 124}]
    raw = json.dumps(body).encode()
    spec["snapshot_sha256"] = hashlib.sha256(raw).hexdigest()
    assert R.parse_record(spec, raw)["status"] == "unresolved"
    body["data"] = body["data"][:1]
    raw = json.dumps(body).encode()
    spec["snapshot_sha256"] = hashlib.sha256(raw).hexdigest()
    result = R.parse_record(spec, raw)
    assert result["status"] == "parsed"
    assert result["observations"][0]["path"] == ["data", 0, "id"]
    changed = copy.deepcopy(result)
    changed["observations"][1]["value"] = "CC0"
    with pytest.raises(ValueError):
        R.verify_record(changed, raw)


@pytest.mark.parametrize(
    "changes", [{"object_id": True}, {"object_id": "123"}, {"issuer": "other"}, {"extra": 1}]
)
def test_specification_is_strict(changes):
    spec, raw = prepared()
    spec.update(changes)
    with pytest.raises(ValueError):
        R.parse_record(spec, raw)


ASSET = "12345678-1234-1234-1234-123456789abc"


def asset_record(changes=None):
    body = {
        "data": {"id": ASSET, "artwork_ids": [456], "credit_line": "CC0 Public Domain Designation"}
    }
    body["data"].update(changes or {})
    raw = json.dumps(body).encode()
    return {
        "issuer": "aic",
        "object_id": 456,
        "asset_id": ASSET,
        "source_url": "https://api.artic.edu/api/v1/images/" + ASSET,
        "snapshot_sha256": hashlib.sha256(raw).hexdigest(),
    }, raw


def test_aic_asset_credit_is_observed_only_with_exact_image_and_work_join():
    spec, raw = asset_record()
    result = R.parse_record(spec, raw)
    assert result["status"] == "parsed", result
    assert [o["value"] for o in result["observations"]] == [
        ASSET,
        [456],
        "CC0 Public Domain Designation",
    ]
    for observation in result["observations"]:
        citation = observation["citation"]
        assert raw.decode()[citation["start"] : citation["end"]] == citation["quote"]
    assert "answer" not in result
    assert result["source_authenticity_verified"] is result["semantic_truth_verified"] is False
    R.verify_record(result, raw)


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "87654321-1234-1234-1234-123456789abc"},
        {"artwork_ids": [999]},
        {"artwork_ids": [456, 456]},
        {"artwork_ids": [456, True]},
        {"artwork_ids": ["456"]},
        {"credit_line": None},
        {"credit_line": " "},
    ],
)
def test_wrong_asset_work_relation_and_missing_credit_stay_unresolved(changes):
    spec, raw = asset_record(changes)
    assert R.parse_record(spec, raw)["status"] == "unresolved"


def test_metadata_license_does_not_substitute_for_asset_credit():
    spec, _ = asset_record()
    raw = json.dumps(
        {"data": {"id": ASSET, "artwork_ids": [456]}, "info": {"license_text": "CC0"}}
    ).encode()
    spec["snapshot_sha256"] = hashlib.sha256(raw).hexdigest()
    assert R.parse_record(spec, raw)["status"] == "unresolved"


def test_asset_namespace_and_url_cannot_be_silently_downgraded():
    spec, raw = asset_record()
    spec["source_url"] = "https://api.artic.edu/api/v1/artworks/456"
    assert R.parse_record(spec, raw)["status"] == "unresolved"
    spec["issuer"] = "cma"
    with pytest.raises(ValueError):
        R.parse_record(spec, raw)


def test_old_work_record_serialization_has_no_added_null_selector():
    spec, raw = prepared()
    result = R.parse_record(spec, raw)
    assert result["specification"] == spec
    assert "asset_id" not in result["specification"]
