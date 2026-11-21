"""Literal work observations from a pinned Crossref response."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply

_DOI = re.compile(r"10\.[0-9]{4,9}(?:\.[0-9]+)*/\S+")
_INVALID_URL_TEXT = re.compile(r'[\s\x00-\x1f\x7f<>"\\^`{}|]|%(?![0-9a-fA-F]{2})')
_HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def _doi(value: object) -> str:
    if not isinstance(value, str) or _DOI.fullmatch(value) is None or not value.isprintable():
        raise ValueError("Crossref lookup requires an exact DOI")
    return value.casefold()


def _work(payload: object, doi: str) -> dict[str, object]:
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise ValueError("expected a successful Crossref response")
    message = payload.get("message")
    if not isinstance(message, dict):
        raise ValueError("invalid Crossref message envelope")
    kind = payload.get("message-type")
    if kind == "work":
        rows = [message]
    elif kind == "work-list" and isinstance(message.get("items"), list):
        rows = message["items"]
    else:
        raise ValueError("expected a Crossref work or work-list response")

    works: dict[str, dict[str, object]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid Crossref work record")
        key = _doi(row.get("DOI"))
        if key in works:
            raise ValueError(f"ambiguous Crossref DOI {key!r}")
        works[key] = row
    return works.get(doi, {})


def _http_url(value: str) -> bool:
    if _INVALID_URL_TEXT.search(value):
        return False
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        # Accessing port validates the authority's numeric port and range.
        _ = parsed.port
        if (
            parsed.scheme not in {"http", "https"}
            or not host
            or parsed.netloc.endswith(":")
            or parsed.netloc.count("@") > 1
        ):
            return False
        authority = parsed.netloc.rsplit("@", 1)[-1]
        if authority.startswith("["):
            return re.fullmatch(r"\[[^]]+\](?::[0-9]+)?", authority) is not None
        ascii_host = host.encode("idna").decode("ascii")
    except ValueError:
        return False
    return all(_HOST_LABEL.fullmatch(label) for label in ascii_host.removesuffix(".").split("."))


def _license_presence(value: object) -> FactReply:
    if value is None:
        return "unknown"
    if not isinstance(value, list):
        raise ValueError("Crossref license must be an array or null")
    recorded = False
    for entry in value:
        if not isinstance(entry, dict):
            raise ValueError("Crossref license entries must be objects")
        url = entry.get("URL")
        if url is not None and not isinstance(url, str):
            raise ValueError("Crossref license URL must be text or null")
        if isinstance(url, str) and _http_url(url):
            recorded = True
    return "yes" if recorded else "no"


def _article_type(value: object) -> FactReply:
    if value is None:
        return "unknown"
    if not isinstance(value, str):
        raise ValueError("Crossref work type must be text or null")
    type_name = value.strip().casefold()
    if type_name in {"", "null", "n/a"}:
        return "unknown"
    return "yes" if type_name == "journal-article" else "no"


def _references(value: object, minimum: int) -> FactReply:
    if value is None:
        return "unknown"
    if type(value) is not int or value < 0:
        raise ValueError("Crossref cited-by count must be a nonnegative integer or null")
    return "yes" if value >= minimum else "no"


def work_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    doi: str,
    scope: str,
    minimum_references: int = 5,
) -> tuple[CatalogueFact, CatalogueFact, CatalogueFact]:
    """Check work type, recorded license URL presence and cited-by count for one DOI."""
    canonical_doi = _doi(doi)
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("Crossref lookup requires a nonempty scope")
    if type(minimum_references) is not int or minimum_references < 0:
        raise ValueError("Crossref cited-by threshold must be a nonnegative integer")
    row = _work(load_json(raw, snapshot_sha256), canonical_doi)

    def fact(field: str, question: str, reply: FactReply) -> CatalogueFact:
        return CatalogueFact(
            "Crossref work record", canonical_doi, field, scope, question, snapshot_sha256, reply
        )

    return (
        fact(
            "type",
            f"Is Crossref work {canonical_doi} recorded with type journal-article?",
            _article_type(row.get("type")),
        ),
        fact(
            "license",
            f"Does the record for {canonical_doi} list an HTTP or HTTPS license URL?",
            _license_presence(row.get("license")),
        ),
        fact(
            "is-referenced-by-count",
            f"Is the recorded cited-by count for {canonical_doi} at least {minimum_references}?",
            _references(row.get("is-referenced-by-count"), minimum_references),
        ),
    )
