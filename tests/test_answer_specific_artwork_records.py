"""Qualify the exact catalogue detail contract."""

from hashlib import sha256
from json import dumps

import pytest

from bench.answer_specific_artwork_records import artwork_facts

ID = 182760
SCOPE = "the captured catalogue detail for this artwork"


def facts(**values):
    detail = {"id": ID, "api_link": f"https://api.artic.edu/api/v1/artworks/{ID}", **values}
    raw = dumps({"data": detail}).encode()
    return artwork_facts(raw, snapshot_sha256=sha256(raw).hexdigest(), artwork_id=ID, scope=SCOPE)


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (
            {"is_public_domain": True, "image_id": "125715fe-229b-511e-0116-af9048b24a97"},
            ("yes", "yes"),
        ),
        ({"is_public_domain": False, "image_id": None}, ("no", "no")),
        ({"is_public_domain": None, "image_id": None}, ("unknown", "no")),
        ({}, ("unknown", "unknown")),
    ],
)
def test_artwork_fields_remain_independent(values, expected):
    domain, image = facts(**values)
    assert (domain.reply, image.reply) == expected
    assert (domain.field, image.field) == ("is_public_domain", "image_id")
    assert domain.scope == image.scope == SCOPE
    assert domain.subject == image.subject == f"artwork {ID}"


@pytest.mark.parametrize(
    "values",
    [
        {"id": 1234},
        {"api_link": "https://api.artic.edu/api/v1/artworks/1234"},
        {"is_public_domain": 1},
        {"image_id": "malformed"},
    ],
)
def test_invalid_artwork_fields_and_wrong_identity_are_rejected(values):
    with pytest.raises(ValueError):
        facts(**values)
