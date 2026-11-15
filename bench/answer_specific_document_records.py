"""Offline institutional-record observations. No retrieval or eligibility verdicts."""

from __future__ import annotations

import json
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import Field, StrictInt, StrictStr, model_validator

from bench import answer_specific_fact_completion as base
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-document-record-v1"
Issuer = Literal["cma", "aic", "met"]
HOSTS = {
    "cma": "openaccess-api.clevelandart.org",
    "aic": "api.artic.edu",
    "met": "collectionapi.metmuseum.org",
}


class RecordTarget(Record):
    issuer: Issuer
    object_id: StrictInt = Field(gt=0)


class RecordSpecification(RecordTarget):
    source_url: base.Text
    snapshot_sha256: base.SHA
    observation_profile: Literal["cma-primary-image-v1"] | None = None
    expected_primary_image_url: StrictStr | None = Field(default=None, min_length=1)
    asset_id: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$",
        strict=True,
    )

    @model_validator(mode="after")
    def asset_namespace(self) -> RecordSpecification:
        if self.asset_id is not None and self.issuer != "aic":
            raise ValueError("image-asset selector is supported only for AIC")
        if self.observation_profile is not None and self.issuer != "cma":
            raise ValueError("primary-image observation profile is supported only for CMA")
        if self.expected_primary_image_url is not None and self.observation_profile is None:
            raise ValueError("expected primary image requires the CMA observation profile")
        return self


def _record(**body: Any) -> dict[str, Any]:
    value = {"format": PROTOCOL, **body}
    return {**value, "record_sha256": base._sha(base._bytes(value))}


def _valid_url(spec: RecordSpecification) -> bool:
    url = urlsplit(spec.source_url)
    if spec.asset_id is not None:
        return (
            url.scheme == "https"
            and url.hostname == HOSTS["aic"]
            and url.username is None
            and url.password is None
            and url.port in {None, 443}
            and not url.fragment
            and not url.query
            and url.path == "/api/v1/images/" + spec.asset_id
        )
    paths = {
        "cma": "/api/artworks/",
        "aic": "/api/v1/artworks/",
        "met": "/public/collection/v1/objects/",
    }
    if (
        url.scheme != "https"
        or url.hostname != HOSTS[spec.issuer]
        or url.username is not None
        or url.password is not None
        or url.port not in {None, 443}
        or url.fragment
        or url.path != paths[spec.issuer] + str(spec.object_id)
    ):
        return False
    if not url.query:
        return True
    if spec.issuer != "aic":
        return False
    query = parse_qs(url.query, keep_blank_values=True)
    return (
        set(query) == {"fields"}
        and len(query["fields"]) == 1
        and bool(query["fields"][0])
        and set(query["fields"][0].split(","))
        <= {"id", "title", "is_public_domain", "image_id", "copyright_notice"}
    )


def _ws(text: str, pos: int) -> int:
    while pos < len(text) and text[pos] in " \r\n\t":
        pos += 1
    return pos


def _fields(text: str, start: int) -> dict[str, tuple[Any, int, int, int]]:
    """Locate exact JSON member spans in this object, not matching strings/nested IDs."""
    decoder = json.JSONDecoder()
    pos = _ws(text, start)
    if text[pos] != "{":
        raise ValueError("record object required")
    pos = _ws(text, pos + 1)
    fields = {}
    while text[pos] != "}":
        key_start = pos
        key, pos = decoder.raw_decode(text, pos)
        pos = _ws(text, pos)
        if not isinstance(key, str) or text[pos] != ":":
            raise ValueError("record member required")
        value_start = _ws(text, pos + 1)
        value, end = decoder.raw_decode(text, value_start)
        fields[key] = (value, key_start, value_start, end)
        pos = _ws(text, end)
        if text[pos] == ",":
            pos = _ws(text, pos + 1)
        elif text[pos] != "}":
            raise ValueError("record member delimiter required")
    return fields


def _cma_primary_image(
    text: str,
    fields: dict[str, tuple[Any, int, int, int]],
    prefix: list[str | int],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Quote present fields; missing diagnostics never fabricate source observations."""
    observations: list[dict[str, Any]] = []

    def observe(path: list[str | int], field: tuple[Any, int, int, int], state: str) -> None:
        value, start, _, end = field
        observations.append(
            {
                "path": path,
                "value": value,
                "citation": {"start": start, "end": end, "quote": text[start:end]},
                "structural_status": state,
            }
        )

    def diagnostic(state: str, reason: str) -> dict[str, Any]:
        return {
            "state": state,
            "reason": reason,
            "association": "reported_same_record_only",
            "source_authenticity_verified": False,
            "permission_inferred": False,
            "missing_diagnostics_are_evaluator_only": True,
        }

    accession = fields.get("accession_number")
    if accession is not None:
        observe(
            prefix + ["accession_number"],
            accession,
            "string"
            if type(accession[0]) is str
            else "null"
            if accession[0] is None
            else "invalid",
        )
    current = fields
    path = prefix.copy()
    for key in ("images", "web"):
        field = current.get(key)
        if field is None:
            return observations, diagnostic("missing", ".".join(map(str, path + [key])) + " absent")
        value, _, start, _ = field
        path = path + [key]
        if not isinstance(value, dict):
            state = "null" if value is None else "invalid"
            observe(path, field, state)
            return observations, diagnostic(state, "image container is not an object")
        current = _fields(text, start)
    filename = current.get("filename")
    if filename is not None:
        observe(
            path + ["filename"],
            filename,
            "string" if type(filename[0]) is str else "null" if filename[0] is None else "invalid",
        )
    field = current.get("url")
    if field is None:
        return observations, diagnostic("missing", "primary web image URL absent")
    value = field[0]
    state = "null" if value is None else "invalid"
    reason = "primary web image URL is not a nonempty institutional HTTPS URL"
    if (
        type(value) is str
        and value
        and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)
        and not any(c in value for c in ("?", "#", "\\", "%"))
    ):
        try:
            url = urlsplit(value)
            if (
                url.scheme == "https"
                and url.hostname == "openaccess-cdn.clevelandart.org"
                and url.username is None
                and url.password is None
                and url.port in {None, 443}
                and not url.query
                and not url.fragment
                and url.path.startswith("/")
                and len(url.path.split("/")) == 3
                and all(url.path.split("/")[1:])
                and not any(part in {".", ".."} for part in url.path.split("/")[1:])
            ):
                state, reason = "observed", "literal institutional primary web image URL"
                if (
                    filename is not None
                    and filename[0] is not None
                    and (type(filename[0]) is not str or filename[0] != url.path.rsplit("/", 1)[-1])
                ):
                    state, reason = "invalid", "reported image filename and URL disagree"
                if (
                    accession is not None
                    and accession[0] is not None
                    and (type(accession[0]) is not str or accession[0] != url.path.split("/")[1])
                ):
                    state, reason = "invalid", "reported accession and image URL disagree"
        except ValueError:
            pass
    observe(path + ["url"], field, state)
    return observations, diagnostic(state, reason)


def parse_record(specification: dict[str, Any], raw: bytes) -> dict[str, Any]:
    """Observe typed fields only; even a parsed record does not authenticate an issuer."""
    spec = RecordSpecification.model_validate(specification)
    if not isinstance(raw, bytes):
        raise TypeError("literal document bytes required")
    common = {
        # Omit the new selector when absent so closed work-records replay exactly.
        "specification": spec.model_dump(mode="json", exclude_none=True),
        "document_sha256": base._sha(raw),
        "source_authenticity_verified": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }

    def unresolved(reason: str) -> dict[str, Any]:
        return _record(**common, status="unresolved", reason=reason, observations=[])

    try:
        if not _valid_url(spec):
            return unresolved("unsupported source URL or object identity")
        if base._sha(raw) != spec.snapshot_sha256:
            return unresolved("document byte hash mismatch")
        root = base._json(raw)
        text = raw.decode("utf-8")
        fields = _fields(text, 0)
        prefix: list[str | int] = []
        if spec.issuer in {"aic", "cma"}:
            data, _, start, _ = fields["data"]
            prefix = ["data"]
            if isinstance(data, list):
                if spec.issuer != "cma" or len(data) != 1:
                    return unresolved("exactly one identified record required")
                start = _ws(text, start + 1)
                prefix.append(0)
            fields = _fields(text, start)
        elif root.get("data") is not None:
            return unresolved("unexpected Met record wrapper")
        if spec.asset_id is not None:
            if fields["id"][0] != spec.asset_id or type(fields["id"][0]) is not str:
                return unresolved("record asset ID mismatch")
            works = fields["artwork_ids"][0]
            if (
                not isinstance(works, list)
                or any(type(x) is not int or x <= 0 for x in works)
                or len(works) != len(set(works))
                or spec.object_id not in works
            ):
                return unresolved("asset does not identify the expected artwork")
            if type(fields["credit_line"][0]) is not str or not fields["credit_line"][0].strip():
                return unresolved("asset credit statement absent")
            keys = ["id", "artwork_ids", "credit_line"]
        else:
            id_key = "objectID" if spec.issuer == "met" else "id"
            identity = fields[id_key][0]
            if type(identity) is not int or identity != spec.object_id:
                return unresolved("record object ID mismatch")
            flag = {
                "cma": "share_license_status",
                "aic": "is_public_domain",
                "met": "isPublicDomain",
            }[spec.issuer]
            value = fields[flag][0]
            if spec.issuer == "cma":
                if type(value) is not str or value not in {"CC0", "Copyrighted", "Other"}:
                    return unresolved("unknown image-status value")
            elif type(value) is not bool:
                return unresolved("public-domain status must be a JSON Boolean")
            keys = [id_key, flag]
            if spec.issuer in {"aic", "met"}:
                image_key = "image_id" if spec.issuer == "aic" else "primaryImage"
                image = fields[image_key][0]
                if image is not None and type(image) is not str:
                    return unresolved("invalid image identifier type")
                keys.append(image_key)
        observations = []
        for key in keys:
            value, start, _, end = fields[key]
            observations.append(
                {
                    "path": prefix + [key],
                    "value": value,
                    "citation": {"start": start, "end": end, "quote": text[start:end]},
                }
            )
        extra: dict[str, Any] = {}
        if spec.observation_profile is not None:
            image_observations, image_state = _cma_primary_image(text, fields, prefix)
            observations.extend(image_observations)
            if spec.expected_primary_image_url is not None:
                urls = [
                    x for x in image_observations if x["path"] == prefix + ["images", "web", "url"]
                ]
                if (
                    image_state["state"] != "observed"
                    or len(urls) != 1
                    or urls[0]["value"] != spec.expected_primary_image_url
                ):
                    return unresolved(
                        "expected primary image URL is not established by this record"
                    )
            extra["primary_image"] = image_state
        return _record(
            **common,
            status="parsed",
            reason="Typed field observations only; metadata licensing is not image licensing.",
            observations=observations,
            **extra,
        )
    except (KeyError, IndexError, ValueError, UnicodeError) as error:
        return unresolved("invalid record: " + str(error))


def verify_record(record: dict[str, Any], raw: bytes) -> None:
    base._same(record, parse_record(record["specification"], raw))
