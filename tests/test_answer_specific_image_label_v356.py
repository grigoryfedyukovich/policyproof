"""Nullable exact-asset observations and pinned conditional label semantics."""

import copy
import hashlib
import json

import pytest

from bench import answer_specific_document_records as OLD
from bench import answer_specific_image_label_v356 as B

ASSET = "12345678-1234-1234-1234-123456789abc"
OTHER = "87654321-1234-1234-1234-123456789abc"
MISSING = object()


def inputs(credit=None, notice=None, public=True, work_changes=None, image_changes=None):
    work = {"id": 456, "image_id": ASSET}
    image = {"id": ASSET, "artwork_ids": [456]}
    for row, key, value in [
        (work, "copyright_notice", notice),
        (work, "is_public_domain", public),
        (image, "credit_line", credit),
    ]:
        if value is not MISSING:
            row[key] = value
    work.update(work_changes or {})
    image.update(image_changes or {})
    wr = json.dumps({"data": work}, ensure_ascii=False, indent=2).encode()
    ir = json.dumps(
        {"data": image, "info": {"license_text": "Metadata CC0"}}, ensure_ascii=False
    ).encode()
    spec = {
        "object_id": 456,
        "asset_id": ASSET,
        "artwork_source_url": "https://api.artic.edu/api/v1/artworks/456?fields=id,image_id,is_public_domain,copyright_notice",
        "artwork_sha256": hashlib.sha256(wr).hexdigest(),
        "image_source_url": "https://api.artic.edu/api/v1/images/" + ASSET,
        "image_sha256": hashlib.sha256(ir).hexdigest(),
    }
    return spec, wr, ir


def observations(**kwargs):
    return B.observe_pair(*inputs(**kwargs))


def test_null_credit_preserves_identity_and_literal_observations_without_legacy_change():
    spec, work, image = inputs()
    record = B.observe_pair(spec, work, image)
    assert record["identity_status"] == "matched"
    assert record["fields"]["image.credit_line"]["state"] == "null"
    for item in record["fields"].values():
        cite = item["citation"]
        raw = work if cite["document"] == "artwork" else image
        assert raw.decode()[cite["start"] : cite["end"]] == cite["quote"]
    legacy_spec = {
        "issuer": "aic",
        "object_id": 456,
        "asset_id": ASSET,
        "source_url": spec["image_source_url"],
        "snapshot_sha256": spec["image_sha256"],
    }
    assert OLD.parse_record(legacy_spec, image)["status"] == "unresolved"
    B.verify_observations(record)


@pytest.mark.parametrize(
    "credit,notice,public,label,branch",
    [
        (B.CC0_LABEL, "© museum", False, B.CC0_LABEL, "image_credit"),
        (
            "Image-specific restriction",
            B.CC0_LABEL,
            True,
            "Image-specific restriction",
            "image_credit",
        ),
        (None, "© museum", True, "© museum", "work_copyright"),
        (None, None, True, B.CC0_LABEL, "work_public_domain"),
        (None, None, False, "", "empty_label"),
        ("", "", True, B.CC0_LABEL, "work_public_domain"),
        ("0", "0", True, B.CC0_LABEL, "work_public_domain"),
        (" ", "© museum", True, " ", "image_credit"),
        (None, " ", True, " ", "work_copyright"),
        ("00", None, False, "00", "image_credit"),
    ],
)
def test_pinned_function_priority_and_php_string_semantics(credit, notice, public, label, branch):
    obs = observations(credit=credit, notice=notice, public=public)
    result = B.compute_label(obs)
    assert result["computed_label"] == label and result["branch"] == branch
    assert result["status"] == "conditional_computation"
    assert (
        result["deployment_correspondence"]
        == result["displayed_asset_correspondence"]
        == "unverified"
    )
    assert result["mapping"]["source_bytes_verified"] is False
    assert result["publication_authority"] == "none" and result["residual_evidence_needs"]
    assert not {"answer", "eligible", "permission", "rights_clearance"} & result.keys()
    B.verify_result(result, obs)


@pytest.mark.parametrize(
    "kwargs,needed",
    [
        ({"credit": MISSING}, "image.credit_line"),
        ({"notice": MISSING}, "artwork.copyright_notice"),
        ({"public": MISSING}, "artwork.is_public_domain"),
        ({"public": None}, "artwork.is_public_domain"),
        ({"public": "true"}, "artwork.is_public_domain"),
        ({"credit": True}, "image.credit_line"),
        ({"credit": {}}, "image.credit_line"),
        ({"notice": 1}, "artwork.copyright_notice"),
    ],
)
def test_missing_or_invalid_material_fields_never_become_false(kwargs, needed):
    result = B.compute_label(observations(**kwargs))
    assert result["computed_label"] is None and result["status"] == "unresolved"
    assert result["missing_inputs"] == [needed]


def test_explicit_image_credit_does_not_require_unused_work_fallback_fields():
    result = B.compute_label(observations(credit=B.CC0_LABEL, notice=MISSING, public="invalid"))
    assert result["computed_label"] == B.CC0_LABEL and result["missing_inputs"] == []
    assert "artwork.copyright_notice" not in result["used_field_ids"]
    assert "artwork.is_public_domain" not in result["used_field_ids"]


def test_work_notice_short_circuits_unknown_public_domain_flag():
    result = B.compute_label(observations(notice="© museum", public=MISSING))
    assert result["computed_label"] == "© museum" and result["missing_inputs"] == []


@pytest.mark.parametrize(
    "work_changes,image_changes",
    [
        ({"id": True}, {}),
        ({"id": "456"}, {}),
        ({"id": 999}, {}),
        ({"image_id": OTHER}, {}),
        ({"image_id": None}, {}),
        ({}, {"id": OTHER}),
        ({}, {"id": None}),
        ({}, {"artwork_ids": [999]}),
        ({}, {"artwork_ids": [456, 456]}),
        ({}, {"artwork_ids": [True, 456]}),
        ({}, {"artwork_ids": [[456]]}),
    ],
)
def test_identity_failures_block_even_an_explicit_cc0_label(work_changes, image_changes):
    obs = observations(credit=B.CC0_LABEL, work_changes=work_changes, image_changes=image_changes)
    assert obs["identity_status"] == "unresolved"
    assert B.compute_label(obs)["computed_label"] is None


@pytest.mark.parametrize(
    "mutation", ["hash", "work-url", "image-url", "query", "duplicate-json", "data-list"]
)
def test_foreign_or_malformed_documents_cannot_supply_a_label(mutation):
    spec, work, image = inputs(credit=B.CC0_LABEL)
    if mutation == "hash":
        spec["image_sha256"] = "0" * 64
    elif mutation == "work-url":
        spec["artwork_source_url"] = "https://example.org/api/v1/artworks/456"
    elif mutation == "image-url":
        spec["image_source_url"] = "https://api.artic.edu/api/v1/images/" + OTHER
    elif mutation == "query":
        spec["image_source_url"] += "?fields=id"
    elif mutation == "duplicate-json":
        image = b'{"data":{"id":"' + ASSET.encode() + b'","id":"' + ASSET.encode() + b'"}}'
        spec["image_sha256"] = hashlib.sha256(image).hexdigest()
    else:
        image = b'{"data":[]}'
        spec["image_sha256"] = hashlib.sha256(image).hexdigest()
    obs = B.observe_pair(spec, work, image)
    assert obs["identity_status"] == "unresolved" and obs["errors"]
    assert B.compute_label(obs)["computed_label"] is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("deployment_correspondence", "verified"),
        ("displayed_asset_correspondence", "verified"),
        ("semantic_truth_verified", True),
        ("publication_authority", "binary"),
        ("computed_label", "unreported"),
    ],
)
def test_resealed_computation_cannot_claim_deployment_or_policy_truth(field, value):
    obs = observations()
    result = B.compute_label(obs)
    body = {k: v for k, v in result.items() if k not in {"format", "record_sha256"}}
    body[field] = value
    with pytest.raises(ValueError):
        B.verify_result(B._seal("conditional-label", **body), obs)


def test_source_bytes_cannot_be_claimed_as_verified_without_actual_pinned_files():
    obs = observations()
    with pytest.raises(ValueError, match="mapping snapshot"):
        B.compute_label(obs, mapping_sources=(b"unreviewed php", b"another version"))
    with pytest.raises(ValueError, match="mapping profile"):
        B.compute_label(obs, profile="new-unreviewed-profile")
    result = B.compute_label(obs)
    result["mapping"]["source_bytes_verified"] = True
    with pytest.raises(ValueError):
        B.verify_result(result, obs)


def test_changed_typed_observation_is_rejected_even_when_resealed():
    obs = observations(public=False)
    changed = copy.deepcopy(obs)
    changed["fields"]["artwork.is_public_domain"]["value"] = 0
    body = {k: v for k, v in changed.items() if k not in {"format", "record_sha256"}}
    with pytest.raises(ValueError):
        B.compute_label(B._seal("observations", **body))


def test_missing_credit_is_distinct_from_explicit_null_and_metadata_license():
    null = observations()
    missing = observations(credit=MISSING)
    assert null["fields"]["image.credit_line"]["state"] == "null"
    assert missing["fields"]["image.credit_line"] == {
        "state": "missing",
        "value": None,
        "citation": None,
    }
    assert B.compute_label(null)["computed_label"] == B.CC0_LABEL
    assert B.compute_label(missing)["computed_label"] is None
