"""A page caption must bind the canonical object and one exact primary asset."""

import hashlib
import json

import pytest

from bench import answer_specific_image_label_v356 as L
from bench import answer_specific_image_page_v356 as P

ASSET = "12345678-1234-1234-1234-123456789abc"
OTHER = "87654321-1234-1234-1234-123456789abc"
URL = "https://www.artic.edu/artworks/456/example-artwork"
PREFIX = "https://www.artic.edu/iiif/2/" + ASSET


def observations():
    work = json.dumps(
        {"data": {"id": 456, "image_id": ASSET, "is_public_domain": True, "copyright_notice": None}}
    ).encode()
    image = json.dumps({"data": {"id": ASSET, "artwork_ids": [456], "credit_line": None}}).encode()
    return L.observe_pair(
        {
            "object_id": 456,
            "asset_id": ASSET,
            "artwork_source_url": "https://api.artic.edu/api/v1/artworks/456",
            "artwork_sha256": hashlib.sha256(work).hexdigest(),
            "image_source_url": "https://api.artic.edu/api/v1/images/" + ASSET,
            "image_sha256": hashlib.sha256(image).hexdigest(),
        },
        work,
        image,
    )


def page(label="CC0 Public Domain Designation"):
    return (
        f'<html><head><link rel="canonical" href="{URL}"></head><body>'
        '<header data-behavior="headerGallery"><div data-gallery-hero>'
        f'<img src="data:image/gif;base64,x" data-iiifid="{PREFIX}" '
        f'data-srcset="{PREFIX}/full/200,/0/default.jpg 200w, {PREFIX}/full/400,/0/default.jpg 400w">'
        f"</div><span data-gallery-credit>{label}</span></header></body></html>"
    )


def observe(text):
    raw = text.encode()
    return P.observe_page_label(
        observations(), {"source_url": URL, "snapshot_sha256": hashlib.sha256(raw).hexdigest()}, raw
    )


@pytest.mark.parametrize(
    "label,expected",
    [("CC0 Public Domain Designation", L.CC0_LABEL), ("&copy; Museum", "© Museum"), ("", "")],
)
def test_observes_primary_gallery_label_and_exact_raw_quotes_without_a_verdict(label, expected):
    text = page(label)
    result = observe(text)
    assert result["status"] == "observed" and result["observed_label"] == expected
    assert result["publication_authority"] == "none" and result["semantic_truth_verified"] is False
    assert not {"answer", "eligible", "permission", "rights_clearance"} & result.keys()
    for c in result["citations"]:
        assert text[c["start"] : c["end"]] == c["quote"]
    P.verify_page_label(result, observations())


@pytest.mark.parametrize(
    "mutation",
    [
        "canonical",
        "duplicate-canonical",
        "duplicate-gallery",
        "duplicate-caption",
        "missing-caption",
        "unclosed",
        "iiif",
        "srcset",
        "srcset-extra",
        "srcset-dot",
        "src",
        "source-element",
        "duplicate-attribute",
    ],
)
def test_ambiguous_or_foreign_gallery_never_supplies_an_observed_label(mutation):
    text = page()
    if mutation == "canonical":
        text = text.replace('href="' + URL + '"', 'href="https://www.artic.edu/artworks/999/other"')
    elif mutation == "duplicate-canonical":
        text = text.replace("</head>", f'<link rel="canonical" href="{URL}"></head>')
    elif mutation == "duplicate-gallery":
        text = text.replace("</body>", '<header data-behavior="headerGallery"></header></body>')
    elif mutation == "duplicate-caption":
        text = text.replace("</header>", "<span data-gallery-credit>other</span></header>")
    elif mutation == "missing-caption":
        text = text.replace("data-gallery-credit", "unrelated-caption")
    elif mutation == "unclosed":
        text = text.replace("</header>", "")
    elif mutation == "iiif":
        text = text.replace(
            'data-iiifid="' + PREFIX, 'data-iiifid="' + PREFIX.replace(ASSET, OTHER)
        )
    elif mutation == "srcset":
        text = text.replace("/full/400,", "/../" + OTHER + "/full/400,")
    elif mutation == "srcset-extra":
        text = text.replace('400w"', '400w, data:image/jpeg;base64,x 900w"')
    elif mutation == "srcset-dot":
        text = text.replace("/full/200,", "/%2e%2e/full/200,")
    elif mutation == "src":
        text = text.replace("data:image/gif;base64,x", "https://example.org/other.jpg")
    elif mutation == "source-element":
        text = text.replace("<img ", '<source srcset="https://example.org/other.jpg"><img ')
    elif mutation == "duplicate-attribute":
        text = text.replace("<img ", '<img data-iiifid="' + PREFIX + '" ')
    result = observe(text)
    assert result["status"] == "unresolved" and result["observed_label"] is None


def test_unrelated_global_label_or_template_gallery_is_not_primary_evidence():
    text = page().replace("data-gallery-credit", "unrelated-caption")
    text = text.replace(
        "</body>", "<span data-gallery-credit>CC0 Public Domain Designation</span></body>"
    )
    assert observe(text)["status"] == "unresolved"
    assert observe("<template>" + page() + "</template>")["status"] == "unresolved"


def test_script_content_inside_caption_is_not_visible_label_text():
    text = page('&copy; Museum<script>"CC0 Public Domain Designation"</script>')
    assert observe(text)["observed_label"] == "© Museum"


def test_self_closed_html_caption_is_not_treated_as_a_closed_gallery_caption():
    text = page().replace(
        "<span data-gallery-credit>CC0 Public Domain Designation</span>",
        "<span data-gallery-credit/>",
    )
    assert observe(text)["status"] == "unresolved"


def test_resealed_page_result_cannot_claim_different_label():
    obs = observations()
    result = observe(page())
    result["observed_label"] = "invented"
    result.pop("record_sha256")
    result["record_sha256"] = hashlib.sha256(L.base._bytes(result)).hexdigest()
    with pytest.raises(ValueError):
        P.verify_page_label(result, obs)
