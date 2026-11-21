"""Literal public-domain and image-ID facts from pinned artwork detail."""

from __future__ import annotations

from uuid import UUID

from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply


def artwork_facts(
    raw: bytes, *, snapshot_sha256: str, artwork_id: int, scope: str
) -> tuple[CatalogueFact, CatalogueFact]:
    """Check the Art Institute's reported flag and its primary image identifier."""
    if (
        type(artwork_id) is not int
        or artwork_id < 1
        or not isinstance(scope, str)
        or not scope.strip()
    ):
        raise ValueError("artwork lookup requires an exact positive ID and scope")
    envelope = load_json(raw, snapshot_sha256)
    detail = envelope.get("data") if isinstance(envelope, dict) else None
    if (
        not isinstance(detail, dict)
        or type(detail.get("id")) is not int
        or detail["id"] != artwork_id
        or detail.get("api_link") != f"https://api.artic.edu/api/v1/artworks/{artwork_id}"
    ):
        raise ValueError("expected the exact Art Institute artwork detail")

    domain: FactReply = "unknown"
    if (flag := detail.get("is_public_domain")) is not None:
        if type(flag) is not bool:
            raise ValueError("artwork public-domain flag must be Boolean")
        domain = "yes" if flag else "no"

    image: FactReply = "unknown"
    if "image_id" in detail:
        image_id = detail["image_id"]
        if image_id is None:
            image = "no"
        else:
            if not isinstance(image_id, str) or str(UUID(image_id)) != image_id:
                raise ValueError("artwork primary image ID must be a canonical UUID or null")
            image = "yes"

    kind, subject = "Art Institute artwork detail", f"artwork {artwork_id}"
    return (
        CatalogueFact(
            kind,
            subject,
            "is_public_domain",
            scope,
            f"Does the artwork {artwork_id} detail mark it as public domain?",
            snapshot_sha256,
            domain,
        ),
        CatalogueFact(
            kind,
            subject,
            "image_id",
            scope,
            f"Does the artwork {artwork_id} detail have a nonempty primary image ID?",
            snapshot_sha256,
            image,
        ),
    )
