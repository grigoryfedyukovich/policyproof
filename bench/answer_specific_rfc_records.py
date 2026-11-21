"""Read exact RFC metadata from a pinned RFC Editor index snapshot."""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from bench.answer_specific_catalogue_records import CatalogueFact, verify_snapshot
from bench.answer_specific_policy_qa_v1 import FactReply

_NS = "{https://www.rfc-editor.org/rfc-index}"
_ISSUED = _NS + "rfc-entry"
_NOT_ISSUED = _NS + "rfc-not-issued-entry"
_OTHER_STATUSES = {
    "BEST CURRENT PRACTICE",
    "DRAFT STANDARD",
    "EXPERIMENTAL",
    "HISTORIC",
    "INFORMATIONAL",
    "PROPOSED STANDARD",
}


class _IndexTree(ET.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ValueError("RFC index XML must not contain a document type declaration")


def _child(node: ET.Element, name: str) -> ET.Element | None:
    children = node.findall(_NS + name)
    if len(children) > 1:
        raise ValueError(f"duplicate RFC index {name}")
    return children[0] if children else None


def _text(node: ET.Element, name: str) -> str | None:
    field = _child(node, name)
    if field is None:
        return None
    if len(field):
        raise ValueError(f"RFC index {name} must contain only text")
    return (field.text or "").strip() or None


def _entry(raw: bytes, doc_id: str) -> ET.Element | None:
    try:
        root = ET.fromstring(raw, parser=ET.XMLParser(target=_IndexTree()))
    except ET.ParseError as exc:
        raise ValueError("invalid RFC index XML") from exc
    if root.tag != _NS + "rfc-index":
        raise ValueError("expected an RFC Editor index root")

    selected = None
    for entry in root:
        if entry.tag not in {_ISSUED, _NOT_ISSUED}:
            continue
        if not any(
            "".join(field.itertext()).strip() == doc_id for field in entry.findall(_NS + "doc-id")
        ):
            continue
        _text(entry, "doc-id")
        if selected is not None:
            raise ValueError(f"duplicate RFC index entry for {doc_id}")
        selected = entry
    if selected is not None and selected.tag == _ISSUED:
        return selected
    return None


def rfc_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    number: int,
    earliest_year: int,
    scope: str,
) -> tuple[CatalogueFact, CatalogueFact]:
    """Resolve the selected RFC's current status and original publication year."""
    verify_snapshot(raw, snapshot_sha256)
    if type(number) is not int or number < 1:
        raise ValueError("RFC number must be a positive integer")
    if type(earliest_year) is not int or not 1 <= earliest_year <= 9999:
        raise ValueError("RFC year threshold must be an integer between 1 and 9999")
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("RFC index scope must be nonempty")
    doc_id = f"RFC{number}"
    entry = _entry(raw, doc_id)

    standard: FactReply = "unknown"
    published: FactReply = "unknown"
    if entry is not None:
        status = _text(entry, "current-status")
        if status == "INTERNET STANDARD":
            standard = "yes"
        elif status in _OTHER_STATUSES:
            standard = "no"
        elif status not in {None, "UNKNOWN"}:
            raise ValueError(f"invalid RFC current status for {doc_id}")

        date = _child(entry, "date")
        year = None if date is None else _text(date, "year")
        if year is not None:
            if re.fullmatch(r"[0-9]{4}", year) is None or year == "0000":
                raise ValueError(f"invalid RFC publication year for {doc_id}")
            published = "yes" if int(year) >= earliest_year else "no"

    return (
        CatalogueFact(
            "RFC catalogue row",
            doc_id,
            "current status",
            scope,
            f"Is RFC {number}'s current status Internet Standard?",
            snapshot_sha256,
            standard,
        ),
        CatalogueFact(
            "RFC catalogue row",
            doc_id,
            "original publication year",
            scope,
            f"Was RFC {number} published in {earliest_year} or later?",
            snapshot_sha256,
            published,
        ),
    )
