"""Read an exact legislation.gov.uk provision and its published scope offline."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal
from xml.etree import ElementTree as xml

from bench import answer_specific_experiment_io as io
from bench import answer_specific_record_answer as records
from bench.answer_specific_catalogue_records import load_xml as _read_xml

Territory = Literal["E", "W", "S", "N.I."]
_TERRITORIES = frozenset({"E", "W", "S", "N.I."})
_SITE = "www.legislation.gov.uk"
_NS = "{http://www.legislation.gov.uk/namespaces/legislation}"
_UKM = "{http://www.legislation.gov.uk/namespaces/metadata}"
_METADATA = f"{_UKM}Metadata"
_DC = "{http://purl.org/dc/elements/1.1/}"
_IDENTIFIER = f"{_DC}identifier"
_PATH = re.compile(
    r"/(?P<series>ukpga|nisi|nisr|uksi|asp|anaw|asc|nia)/[0-9]{4}/[1-9][0-9]*"
    r"/(?P<kind>section|article|regulation)/(?P<number>[1-9][0-9]*[A-Z]*)"
)
_SUBPART = re.compile(r"[A-Za-z0-9]+")


@dataclass(frozen=True)
class Provision:
    path: str
    edition: date | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.path, str) or not _PATH.fullmatch(self.path):
            raise ValueError("an exact modern legislation provision path is required")
        if self.edition is not None and type(self.edition) is not date:
            raise ValueError("a legislation edition requires an exact calendar date")

    @property
    def version_path(self) -> str:
        return self.path if self.edition is None else f"{self.path}/{self.edition.isoformat()}"

    @property
    def url(self) -> str:
        return f"https://{_SITE}{self.version_path}/data.xml"


@dataclass(frozen=True)
class ProvisionText:
    text: str
    extent: frozenset[str]


@dataclass(frozen=True)
class ProvisionCommencement:
    answer: Literal["yes", "no", "abstain"]
    editorial_note: str = ""
    instrument_url: str | None = None
    instrument_day: date | None = None


@dataclass(frozen=True)
class LegislationCapture:
    """Pinned XML retrieved from the exact legislation publisher route."""

    url: str
    raw: bytes
    snapshot_sha256: str


@dataclass(frozen=True)
class _Appointment:
    day: date
    asset: str
    regulation: str
    part: str | None


def _uri(value: str | None, path: str) -> bool:
    return value in (f"https://{_SITE}{path}", f"http://{_SITE}{path}")


def _document_identity(root: xml.Element, instrument: str, version: str, identifier: str) -> bool:
    identifiers = root.findall(f"{_METADATA}/{_IDENTIFIER}")
    return (
        root.tag == _NS + "Legislation"
        and len(identifiers) == 1
        and _uri(identifiers[0].text, identifier)
        and _uri(root.get("DocumentURI"), version)
        and _uri(root.get("IdURI"), "/id" + instrument)
    )


def _territories(attribute: str) -> frozenset[str]:
    if attribute == "UK":
        return _TERRITORIES
    values = frozenset(attribute.split("+"))
    if not values <= _TERRITORIES:
        raise ValueError("unrecognized legislation extent")
    return values


def _date_covers(node: xml.Element, edition: date | None) -> bool:
    start, end = node.get("RestrictStartDate"), node.get("RestrictEndDate")
    return edition is None or (
        (start is None or date.fromisoformat(start) <= edition)
        and (end is None or edition < date.fromisoformat(end))
    )


def _eligible(node: xml.Element, edition: date | None) -> bool:
    return (
        node.get("Match", "true") == "true"
        and node.get("Status", "") in ("", "InForce")
        and not node.get("AltVersionRefs")
        and _date_covers(node, edition)
    )


def _locate(
    root: xml.Element,
    provision: Provision,
    subparts: tuple[str, ...],
) -> tuple[tuple[xml.Element, ...], tuple[xml.Element, ...]] | None:
    act_path, kind, number = provision.path.rsplit("/", 2)
    act_version = act_path if provision.edition is None else f"{act_path}/{provision.edition}"
    if not _document_identity(root, act_path, act_version, provision.version_path):
        raise ValueError("legislation snapshot identifies another provision or edition")

    item_id = f"{kind}-{number}"
    parents = {child: parent for parent in root.iter() for child in parent}
    matches = tuple(node for node in root.iter(_NS + "P1") if node.get("id") == item_id)
    if len(matches) != 1:
        raise ValueError("legislation snapshot requires exactly one matching provision")
    (item,) = matches
    if not _uri(item.get("DocumentURI"), provision.version_path) or not _uri(
        item.get("IdURI"), "/id" + provision.path
    ):
        raise ValueError("published provision identity does not match the snapshot")
    if subparts:
        sub_id = "-".join((item_id, *subparts))
        matches = tuple(node for node in item.iter() if node.get("id") == sub_id)
        if not matches:
            return None
        if len(matches) != 1:
            raise ValueError("legislation subpart is ambiguous")
        (item,) = matches
        path = "/".join((provision.path, *subparts))
        version = path if provision.edition is None else f"{path}/{provision.edition}"
        if not _uri(item.get("IdURI"), "/id" + path) or not _uri(item.get("DocumentURI"), version):
            raise ValueError("published legislation subpart identity does not match")

    lineage = [item]
    while lineage[-1] is not root:
        lineage.append(parents[lineage[-1]])
    return tuple(lineage), tuple(item.iter())


def _extent(nodes: tuple[xml.Element, ...]) -> frozenset[str]:
    declared = tuple(
        _territories(value) for node in nodes if (value := node.get("RestrictExtent")) is not None
    )
    return frozenset.intersection(*declared) if declared else frozenset()


def read_provision(
    raw: bytes,
    provision: Provision,
    *,
    snapshot_sha256: str,
    territory: Territory,
    subparts: tuple[str, ...] = (),
) -> ProvisionText | None:
    """Read published text where this exact version covers the selected scope.

    Availability follows the selected clause and its ancestors. Concurrent
    versions, a different extent or a provision flagged unavailable require
    a separately identified source. Published text alone does not establish
    an individual legal outcome or resolve unapplied effects.
    """
    if not isinstance(territory, str) or territory not in _TERRITORIES:
        raise ValueError("a known UK territory is required")
    if not isinstance(subparts, tuple) or any(
        not isinstance(part, str) or not _SUBPART.fullmatch(part) for part in subparts
    ):
        raise ValueError("legislation subparts must be exact path segments")
    located = _locate(_read_xml(raw, snapshot_sha256), provision, subparts)
    if located is None:
        return None
    lineage, subtree = located
    nodes = (*lineage[1:], *subtree)
    extent = _extent(nodes)
    if territory not in extent or any(not _eligible(node, provision.edition) for node in nodes):
        return None

    paragraphs = tuple(
        " ".join("".join(node.itertext()).split()) for node in lineage[0].iter(_NS + "Text")
    )
    text = "\n".join(paragraph for paragraph in paragraphs if paragraph)
    return ProvisionText(text, extent) if text else None


def read_dated_policy_rule(
    capture: LegislationCapture, provision: Provision, *, territory: Territory
) -> records.DatedPolicyText | None:
    """Project the full verified provision into evidence for its edition day.

    The caller selects the provision and territory for the original question.
    The rule identity binds the requested publisher route, raw capture, and
    checked jurisdiction. Keep the full body so dependent clauses and their
    governing scope remain together.
    """
    edition = provision.edition
    if edition is None or edition == date.max:
        raise ValueError("dated policy rule requires an exact edition with an exclusive end date")
    if capture.url != provision.url:
        raise ValueError("legislation capture belongs to another publisher route")
    projection = read_provision(
        capture.raw, provision, snapshot_sha256=capture.snapshot_sha256, territory=territory
    )
    if projection is None:
        return None
    text = projection.text.encode()
    source = records.DatedSourceText(
        f"{capture.url} [{territory}, SHA-256 {capture.snapshot_sha256}]",
        edition,
        text,
        io._digest(text),
        ((0, len(projection.text)),),
    )
    return records.DatedPolicyText(source, edition, edition + timedelta(days=1))


def _normalized_text(node: xml.Element) -> str:
    return " ".join("".join(node.itertext()).split())


_INITIAL_SCOPE = r"(not )?in force at Royal Assent(?:, see s\. [0-9]+[A-Z]*(?:\([0-9A-Za-z]+\))*)?"
_APPOINTED = re.compile(
    r"(?P<day>[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4}) by S\.I\. "
    r"(?P<year>[0-9]{4})/(?P<serial>[1-9][0-9]*), reg\. (?P<reg>[1-9][0-9]*)"
    r"(?:\((?P<part>[a-z]+)\))?"
)


def _cited_appointment(
    note: xml.Element, provision: Provision, number: str
) -> _Appointment | None:
    text = _normalized_text(note)
    prefix = f"S. {number} in force at "
    if not text.startswith(prefix):
        return None
    match = _APPOINTED.fullmatch(text.removeprefix(prefix))
    if match is None:
        return None
    day, year, serial, regulation, part = match.groups()
    asset = f"/uksi/{year}/{serial}"
    target = f"{asset}/regulation/{regulation}"
    clause = f"{target}/{part}" if part else target
    citations = [node for node in note.iter(_NS + "Citation") if _uri(node.get("URI"), "/id" + asset)]
    links = tuple(note.iter(_NS + "CitationSubRef"))
    if (
        len(citations) != 1
        or not citations[0].get("id")
        or not any(_uri(link.get("URI"), "/id" + provision.path) for link in links)
        or not any(
            _uri(link.get("URI"), "/id" + clause)
            and link.get("CitationRef") == citations[0].get("id")
            and link.get("Operative") == "true"
            for link in links
        )
    ):
        return None
    return _Appointment(datetime.strptime(day, "%d.%m.%Y").date(), asset, regulation, part)


def _instrument_matches(
    capture: LegislationCapture,
    appointment: _Appointment,
    title: str,
    section: str,
    section_title: str,
) -> bool:
    day, asset = appointment.day, appointment.asset
    regulation, part = appointment.regulation, appointment.part
    target = f"{asset}/regulation/{regulation}"
    version = f"{target}/made"
    if capture.url != f"https://{_SITE}{version}/data.xml":
        raise ValueError("commencement instrument belongs to another publisher route")
    root = _read_xml(capture.raw, capture.snapshot_sha256)
    if not _document_identity(root, asset, asset + "/made", version):
        raise ValueError("commencement instrument identifies another regulation or edition")
    made = root.findall(f"{_METADATA}/{_UKM}SecondaryMetadata/{_UKM}Made")
    dates = [entry.get("Date") for entry in made]
    if len(dates) != 1 or dates[0] is None or day < date.fromisoformat(dates[0]):
        return False
    regulations = [node for node in root.iter(_NS + "P1") if node.get("id") == f"regulation-{regulation}"]
    if len(regulations) != 1 or not _uri(regulations[0].get("DocumentURI"), version):
        raise ValueError("commencement instrument has no exact operative regulation")
    (rule,) = regulations
    if not _uri(rule.get("IdURI"), "/id" + target):
        raise ValueError("commencement regulation identity disagrees with the cited route")

    paragraphs = rule.findall(_NS + "P1para")
    if len(paragraphs) != 1:
        return False
    (body,) = paragraphs
    elements = tuple(body)
    if not elements or elements[0].tag != _NS + "Text":
        return False
    date_phrase = rf"{day.day}(?:st|nd|rd|th) {day:%B %Y}"
    act_name = re.escape(title)
    lead = _normalized_text(elements[0])
    if not part:
        return len(elements) == 1 and re.fullmatch(rf"The {act_name} comes into force on {date_phrase}\.", lead) is not None
    provisions = elements[1:]
    if (
        not section_title
        or any(node.tag != _NS + "P3" for node in provisions)
        or re.fullmatch(rf"The following provisions of the {act_name} come into force on {date_phrase}—", lead) is None
    ):
        return False
    children = [node for node in provisions if node.get("id") == f"regulation-{regulation}-{part}"]
    if len(children) != 1 or not _uri(children[0].get("DocumentURI"), f"{target}/{part}/made"):
        return False
    child = children[0]
    line = " ".join(_normalized_text(node) for node in child.iter(_NS + "Text"))
    return _uri(child.get("IdURI"), f"/id{target}/{part}") and line.rstrip(".;").casefold() == (
        f"section {section} ({section_title})".casefold()
    )


def _partly_commenced_at_assent(note: str, number: str, subtree: tuple[xml.Element, ...]) -> bool:
    subparts = r"(?:\([1-9][0-9]*\))+"
    section = re.escape(number)
    match = re.fullmatch(
        rf"S\. {section}({subparts}) in force at Royal Assent and s\. {section}({subparts}) not in force"
        r", see s\. [0-9]+[A-Z]*(?:\([0-9A-Za-z]+\))*",
        note,
    )
    if match is None:
        return False
    in_force, deferred = (set(re.findall(r"[0-9]+", value)) for value in match.groups())
    declared = {node.get("id") for node in subtree if node.tag == _NS + "P2"}
    return in_force.isdisjoint(deferred) and {f"section-{number}-{part}" for part in in_force | deferred} <= declared


def _future_section_start(lineage: tuple[xml.Element, ...], cutoff: date) -> date | None:
    group = lineage[1] if len(lineage) > 1 and lineage[1].tag == _NS + "P1group" else None
    targets = (lineage[0],) if group is None else (lineage[0], group)
    future = {
        date.fromisoformat(value) for node in targets
        if node.get("Match") == "false" and (value := node.get("RestrictStartDate")) is not None
    }
    return next(iter(future)) if len(future) == 1 and min(future) > cutoff else None


def read_section_commencement(
    raw: bytes,
    provision: Provision,
    *,
    snapshot_sha256: str,
    territory: Territory,
    appointed_by: LegislationCapture | None = None,
    commencement_edition: LegislationCapture | None = None,
) -> ProvisionCommencement:
    """Read explicit whole-section force evidence from a dated UK Act edition.

    This is the publisher's version status for the whole section in the
    named territory. Full commencement can be recorded at assent or verified
    against the cited original appointment regulation. A prospective section
    requires an express noncommencement note and a matching status flag.
    A future version boundary can be confirmed with the exact edition on
    that boundary and its original appointment regulation.
    """
    edition = provision.edition
    act_path, kind, number = provision.path.rsplit("/", 2)
    if edition is None or kind != "section" or not act_path.startswith("/ukpga/"):
        raise ValueError("commencement evidence requires a dated UK public general Act section")
    if not isinstance(territory, str) or territory not in _TERRITORIES:
        raise ValueError("a known UK territory is required")
    root = _read_xml(raw, snapshot_sha256)
    located = _locate(root, provision, ())
    held = ProvisionCommencement("abstain")
    if located is None:
        return held
    lineage, subtree = located
    nodes = (*lineage[1:], *subtree)
    if territory not in _extent(nodes) or any(node.get("AltVersionRefs") for node in nodes):
        return held

    refs = {node.get("Ref") for node in subtree if node.tag == _NS + "CommentaryRef"}
    notes = [
        node
        for node in root.iter(_NS + "Commentary")
        if node.get("Type") == "I" and node.get("id") is not None and node.get("id") in refs
    ]
    enactment = root.findall(f"{_METADATA}/{_UKM}PrimaryMetadata/{_UKM}EnactmentDate")
    day = enactment[0].get("Date") if len(enactment) == 1 else None
    if day is None or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        return held
    assent = date.fromisoformat(day)
    if edition < assent:
        return held

    active = all(_eligible(node, edition) for node in nodes)
    prefix = rf"S\. {re.escape(number)} "
    if len(notes) == 2 and appointed_by is not None and active:
        later = [(note, found) for note in notes if (found := _cited_appointment(note, provision, number)) is not None]
        initial = [
            match for note in notes if (match := re.fullmatch(prefix + _INITIAL_SCOPE, _normalized_text(note)))
            and match.group(1)
        ]
        titles = root.findall(f"{_METADATA}/{_DC}title")
        section_heading = next((item.find(_NS + "Title") for item in lineage[1:] if item.tag == _NS + "P1group"), None)
        section_title = _normalized_text(section_heading) if section_heading is not None else ""
        if len(later) == 1 and len(initial) == 1 and len(titles) == 1:
            note_node, appointment = later[0]
            if assent < appointment.day <= edition and _instrument_matches(
                appointed_by, appointment, _normalized_text(titles[0]), number, section_title
            ):
                return ProvisionCommencement("yes", _normalized_text(note_node), appointed_by.url, appointment.day)
        return held
    if len(notes) != 1:
        return held
    note = _normalized_text(notes[0])
    if active and edition == assent and _partly_commenced_at_assent(note, number, subtree):
        return ProvisionCommencement("no", note)
    scope = re.fullmatch(prefix + _INITIAL_SCOPE, note)
    if scope is None:
        return held
    if scope.group(1) is None:
        return ProvisionCommencement("yes", note) if active else held
    if any(node.get("Status") == "Prospective" and node.get("Match") == "false" for node in lineage) and all(
        node.get("Status", "") in ("", "Prospective")
        and _date_covers(node, edition)
        and (node.get("Match", "true") == "true" or node.get("Status") == "Prospective")
        for node in nodes
    ):
        return ProvisionCommencement("no", note)
    if appointed_by is not None and commencement_edition is not None:
        boundary = _future_section_start(lineage, edition)
        if boundary is None:
            return held
        first_version = Provision(provision.path, boundary)
        if commencement_edition.url != first_version.url:
            raise ValueError("commencement edition belongs to another section or boundary")
        confirmed = read_section_commencement(
            commencement_edition.raw, first_version, snapshot_sha256=commencement_edition.snapshot_sha256,
            territory=territory, appointed_by=appointed_by,
        )
        if confirmed.answer == "yes" and confirmed.instrument_url == appointed_by.url and confirmed.instrument_day == boundary:
            return ProvisionCommencement("no", note, confirmed.instrument_url, boundary)
    return held
