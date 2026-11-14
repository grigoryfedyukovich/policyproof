"""Offline exact-image observations and conditional museum label computation.

This additive profile preserves null/missing fields and a complete identity
join. The pinned website algorithm computes a label; it does not establish its
deployment, the displayed asset, program eligibility, or third-party clearance.
"""

from __future__ import annotations

from typing import Any, Final, cast

from pydantic import Field, StrictInt

from bench import answer_specific_document_records as records
from bench import answer_specific_fact_completion as base
from bench.answer_specific_review import Record

PROTOCOL: Final = "answer-specific-image-label-v3.5.6"
PROFILE: Final = "aic-image-copyright-ee2c11a64f56f124be34e56402380be83af8f3de"
COMMIT: Final = "ee2c11a64f56f124be34e56402380be83af8f3de"
ARTWORK_SHA256: Final = "840ea1ae1417bcd37a0367e986c89439f7a8c7641323fad79f9f3a66edb00b27"
IMAGE_SHA256: Final = "bb0fb3de689cc334c6c4824394a6d3ec48ce11edb535ed00b33b34899fb39e06"
CC0_LABEL: Final = "CC0 Public Domain Designation"
MAX_DOCUMENT_BYTES: Final = 2_000_000
_IDENTITY = ["artwork.id", "artwork.image_id", "image.id", "image.artwork_ids"]
_FIELDS = {
    "artwork": {
        "id": "id",
        "image_id": "text",
        "copyright_notice": "text",
        "is_public_domain": "bool",
    },
    "image": {"id": "text", "artwork_ids": "ids", "credit_line": "text"},
}


class PairSpecification(Record):
    object_id: StrictInt = Field(gt=0)
    asset_id: str = Field(strict=True, pattern=r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
    artwork_source_url: base.Text
    artwork_sha256: base.SHA
    image_source_url: base.Text
    image_sha256: base.SHA


def _seal(kind: str, **body: Any) -> dict[str, Any]:
    value = {"format": PROTOCOL + "/" + kind, **body}
    return {**value, "record_sha256": base._sha(base._bytes(value))}


def _same(actual: dict[str, Any], expected: dict[str, Any]) -> None:
    # Canonical bytes distinguish e.g. false from 0 even in a resealed record.
    if base._bytes(actual) != base._bytes(expected):
        raise ValueError("image-label record or binding changed")


def _fields(raw: bytes, document: str) -> dict[str, Any]:
    root = base._json(raw)
    if not isinstance(root.get("data"), dict):
        raise ValueError("one API data object required")
    text = raw.decode("utf8")
    members = records._fields(text, records._fields(text, 0)["data"][2])
    observed: dict[str, Any] = {}
    for key, kind in _FIELDS[document].items():
        if key not in members:
            observed[document + "." + key] = {"state": "missing", "value": None, "citation": None}
            continue
        value, start, _, end = members[key]
        if kind == "text":
            valid = type(value) is str
        elif kind == "bool":
            valid = type(value) is bool
        elif kind == "id":
            valid = type(value) is int and value > 0
        else:
            valid = (
                isinstance(value, list)
                and all(type(x) is int and x > 0 for x in value)
                and len(value) == len(set(value))
            )
        observed[document + "." + key] = {
            "state": "null" if value is None else "present" if valid else "invalid",
            "value": value,
            "citation": {
                "document": document,
                "start": start,
                "end": end,
                "quote": text[start:end],
            },
        }
    return observed


def observe_pair(
    specification: dict[str, Any] | PairSpecification, artwork_raw: bytes, image_raw: bytes
) -> dict[str, Any]:
    spec = PairSpecification.model_validate(specification)
    for raw in [artwork_raw, image_raw]:
        if type(raw) is not bytes:
            raise TypeError("literal source document bytes required")
        if len(raw) > MAX_DOCUMENT_BYTES:
            raise ValueError("source document exceeds byte cap")
    fields: dict[str, Any] = {}
    errors = []
    for document, raw in [("artwork", artwork_raw), ("image", image_raw)]:
        url = spec.artwork_source_url if document == "artwork" else spec.image_source_url
        digest = spec.artwork_sha256 if document == "artwork" else spec.image_sha256
        record_spec = records.RecordSpecification(
            issuer="aic",
            object_id=spec.object_id,
            asset_id=spec.asset_id if document == "image" else None,
            source_url=url,
            snapshot_sha256=digest,
        )
        try:
            if not records._valid_url(record_spec) or base._sha(raw) != digest:
                raise ValueError("source URL or byte hash mismatch")
            fields.update(_fields(raw, document))
        except (KeyError, IndexError, ValueError, UnicodeError) as error:
            errors.append({"document": document, "reason": str(error)})
    identity = not errors and all(fields[k]["state"] == "present" for k in _IDENTITY)
    if identity:
        identity = (
            fields["artwork.id"]["value"] == spec.object_id
            and fields["artwork.image_id"]["value"] == spec.asset_id
            and fields["image.id"]["value"] == spec.asset_id
            and spec.object_id in fields["image.artwork_ids"]["value"]
        )
    return _seal(
        "observations",
        specification=spec.model_dump(mode="json"),
        raw_documents={"artwork": artwork_raw.hex(), "image": image_raw.hex()},
        identity_status="matched" if identity else "unresolved",
        fields=fields,
        errors=errors,
        source_authenticity_verified=False,
        semantic_truth_verified=False,
        publication_authority="none",
    )


def verify_observations(value: dict[str, Any]) -> None:
    _same(
        value,
        observe_pair(
            value["specification"],
            bytes.fromhex(value["raw_documents"]["artwork"]),
            bytes.fromhex(value["raw_documents"]["image"]),
        ),
    )


def verify_mapping_sources(artwork_php: bytes, image_php: bytes) -> None:
    if type(artwork_php) is not bytes or type(image_php) is not bytes:
        raise TypeError("literal published implementation bytes required")
    if base._sha(artwork_php) != ARTWORK_SHA256 or base._sha(image_php) != IMAGE_SHA256:
        raise ValueError("unrecognized published mapping snapshot")


def _evaluate(fields: dict[str, Any]) -> tuple[str | None, str, list[str], list[str]]:
    used = []
    for key, branch in [
        ("image.credit_line", "image_credit"),
        ("artwork.copyright_notice", "work_copyright"),
    ]:
        observation = fields[key]
        used.append(key)
        if observation["state"] not in {"present", "null"}:
            return None, "unresolved", used, [key]
        value = observation["value"]
        # PHP string truthiness/empty(): whitespace is truthy; the string "0" is false.
        if value is not None and value not in {"", "0"}:
            return cast(str, value), branch, used, []
    key = "artwork.is_public_domain"
    used.append(key)
    if fields[key]["state"] != "present":
        return None, "unresolved", used, [key]
    return (
        (CC0_LABEL, "work_public_domain", used, [])
        if fields[key]["value"]
        else ("", "empty_label", used, [])
    )


def compute_label(
    observations: dict[str, Any],
    *,
    profile: str = PROFILE,
    mapping_sources: tuple[bytes, bytes] | None = None,
) -> dict[str, Any]:
    """Compute only the pinned function's output under the exact observed inputs.

    Supplying source bytes verifies their hashes, never their live deployment.
    No caller flag can turn this computation into a releaseable policy answer.
    """
    verify_observations(observations)
    if profile != PROFILE:
        raise ValueError("unrecognized image-label mapping profile")
    if mapping_sources is not None:
        verify_mapping_sources(*mapping_sources)
    label: str | None = None
    branch = "unresolved"
    used: list[str] = []
    missing: list[str] = []
    if observations["identity_status"] == "matched":
        label, branch, used, missing = _evaluate(observations["fields"])
    else:
        missing = ["exact_work_primary_image_join"]
    return _seal(
        "conditional-label",
        observations_sha256=observations["record_sha256"],
        mapping={
            "profile": profile,
            "commit": COMMIT,
            "artwork_sha256": ARTWORK_SHA256,
            "image_sha256": IMAGE_SHA256,
            "source_bytes_verified": mapping_sources is not None,
        },
        status="conditional_computation" if label is not None else "unresolved",
        computed_label=label,
        branch=branch,
        used_field_ids=_IDENTITY + used,
        missing_inputs=missing,
        assessment_basis="output_of_the_pinned_supplied_implementation_on_the_supplied_API_records",
        deployment_correspondence="unverified",
        displayed_asset_correspondence="unverified",
        residual_evidence_needs=[
            "Bind the supplied mapping to the intended website snapshot before treating this output as an observed site label.",
            "Verify the displayed image is the same primary UUID; the published imageFront method allows augmented-media replacement.",
        ],
        source_authenticity_verified=False,
        semantic_truth_verified=False,
        publication_authority="none",
    )


def verify_result(
    result: dict[str, Any],
    observations: dict[str, Any],
    *,
    mapping_sources: tuple[bytes, bytes] | None = None,
) -> None:
    _same(
        result,
        compute_label(
            observations, profile=result["mapping"]["profile"], mapping_sources=mapping_sources
        ),
    )
