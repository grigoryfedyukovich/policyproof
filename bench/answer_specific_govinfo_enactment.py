"""Bind a dated U.S. Public Law to its originating measure and enacted text."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal
from xml.etree import ElementTree as xml

from bench.answer_specific_catalogue_records import load_xml

_SITE = "https://www.govinfo.gov"
_USLM = "{http://schemas.gpo.gov/xml/uslm}"
_MODS = "{http://www.loc.gov/mods/v3}"
_DC = "{http://purl.org/dc/elements/1.1/}"
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_BILL_REFERENCE = re.compile(r"/us/bill/[0-9]+/(?:hr|s|hjres|sjres)/[0-9]+")
_LAW_EVENT = re.compile(r"Became Public Law No: [0-9]+-[0-9]+\.")
_BILL_TYPES = frozenset({"hr", "s", "hjres", "sjres"})
_ENACTMENT_CODES = frozenset({"E40000", "36000"})
_EMPTY_DAY = "0001-01-01"
_OVERRIDE_CODES = {"32000": "House", "34000": "Senate"}
_VETO_RESULTS = {
    "32000": ("House", "Passed House over veto", True),
    "33000": ("House", "Failed of passage in House over veto", False),
    "34000": ("Senate", "Passed Senate over veto", True),
    "35000": ("Senate", "Failed of passage in Senate over veto", False),
}
_CHAMBER_HEADINGS = {
    "IN THE HOUSE OF REPRESENTATIVES, U.S": "House",
    "IN THE SENATE OF THE UNITED STATES": "Senate",
}
_MONTHS = {
    name: index
    for index, name in enumerate(
        ("January", "February", "March", "April", "May", "June", "July", "August",
         "September", "October", "November", "December"),
        start=1,
    )
}
_BILL_DISPLAY = {"hr": "H.R.", "s": "S.", "hjres": "H.J. Res.", "sjres": "S.J. Res."}
_HOUSE_BALLOT_BILLS = {"hr": "H R", "s": "S", "hjres": "H J RES", "sjres": "S J RES"}

EnactmentState = Literal[
    "source_unavailable", "publication_unconfirmed", "action_unconfirmed",
    "override_unconfirmed", "date_conflict", "corroborated",
]


@dataclass(frozen=True)
class GovInfoEnactmentQuestion:
    congress: int
    bill_type: str
    bill_number: int
    law_number: int
    cutoff: date

    def __post_init__(self) -> None:
        if (
            any(type(value) is not int or value < 1 for value in (
                self.congress, self.bill_number, self.law_number
            ))
            or not isinstance(self.bill_type, str)
            or self.bill_type not in _BILL_TYPES
            or type(self.cutoff) is not date
        ):
            raise ValueError("an exact congressional measure, Public Law and cutoff are required")

    @property
    def law_key(self) -> str:
        return f"{self.congress}-{self.law_number}"

    @property
    def package(self) -> str:
        return f"PLAW-{self.congress}publ{self.law_number}"

    @property
    def bill_reference(self) -> str:
        return f"/us/bill/{self.congress}/{self.bill_type}/{self.bill_number}"

    @property
    def status_url(self) -> str:
        return _status_url(self.congress, self.bill_type, self.bill_number)

    @property
    def metadata_url(self) -> str:
        return f"{_SITE}/metadata/pkg/{self.package}/mods.xml"

    @property
    def publication_url(self) -> str:
        return f"{_SITE}/bulkdata/PLAW/{self.congress}/public/{self.package}.xml"


@dataclass(frozen=True)
class GovInfoCapture:
    url: str
    raw: bytes
    sha256: str

    def read_at(self, expected_url: str) -> xml.Element:
        if self.url != expected_url:
            raise ValueError("GovInfo capture belongs to a different publisher route")
        return load_xml(self.raw, self.sha256)


@dataclass(frozen=True)
class GovInfoEnactment:
    answer: Literal["yes", "no", "abstain"]
    state: EnactmentState
    enacted: date | None = None


@dataclass(frozen=True)
class GovInfoVetoVoteQuestion:
    congress: int
    bill_type: str
    bill_number: int
    chamber: Literal["House", "Senate"]
    session: int
    day: date
    roll: int

    def __post_init__(self) -> None:
        if (
            any(type(value) is not int or value < 1 for value in (
                self.congress, self.bill_number, self.session, self.roll
            ))
            or not isinstance(self.bill_type, str)
            or self.bill_type not in _BILL_TYPES
            or self.chamber not in ("House", "Senate")
            or self.session not in (1, 2)
            or type(self.day) is not date
        ):
            raise ValueError("an exact congressional measure and override vote are required")

    @property
    def status_url(self) -> str:
        return _status_url(self.congress, self.bill_type, self.bill_number)

    @property
    def vote_url(self) -> str:
        if self.chamber == "House":
            return f"https://clerk.house.gov/evs/{self.day.year}/roll{self.roll:03d}.xml"
        return (
            "https://www.senate.gov/legislative/LIS/roll_call_votes/"
            f"vote{self.congress}{self.session}/vote_{self.congress}_{self.session}_{self.roll:05d}.xml"
        )


def _status_url(congress: int, bill_type: str, bill_number: int) -> str:
    identifier = f"BILLSTATUS-{congress}{bill_type}{bill_number}.xml"
    return f"{_SITE}/bulkdata/BILLSTATUS/{congress}/{bill_type}/{identifier}"


def _calendar_day(value: str) -> date:
    if _DAY.fullmatch(value) is None or value == _EMPTY_DAY:
        raise ValueError("GovInfo enactment requires a calendar date")
    return date.fromisoformat(value)


def _status_bill(
    root: xml.Element, question: GovInfoEnactmentQuestion | GovInfoVetoVoteQuestion
) -> xml.Element:
    bills = root.findall("bill")
    if root.tag != "billStatus" or len(bills) != 1:
        raise ValueError("invalid GovInfo Bill Status document")
    (bill,) = bills
    chamber = question.bill_type[0].upper()
    expected = {
        "congress": str(question.congress),
        "number": str(question.bill_number),
        "type": question.bill_type.upper(),
        "originChamber": "House" if chamber == "H" else "Senate",
    }
    codes = [node.text for node in bill.findall("originChamberCode")]
    if codes not in ([], [chamber]) or any(
        [node.text for node in bill.findall(field)] != [value]
        for field, value in expected.items()
    ):
        raise ValueError("Bill Status has a different originating measure")
    return bill


def _matches_fields(node: xml.Element, expected: dict[str, str]) -> bool:
    return all([element.text for element in node.findall(key)] == [value]
               for key, value in expected.items())


def _chamber_vote(
    root: xml.Element, query: GovInfoVetoVoteQuestion
) -> tuple[bool, int, int] | None:
    bill = _BILL_DISPLAY[query.bill_type]
    month = tuple(_MONTHS)[query.day.month - 1]
    common = {"congress": str(query.congress)}
    if query.chamber == "House":
        heads = root.findall("vote-metadata")
        if root.tag != "rollcall-vote" or len(heads) != 1:
            return None
        (head,) = heads
        expected = common | {
            "chamber": "U.S. House of Representatives",
            "session": {1: "1st", 2: "2nd"}[query.session],
            "rollcall-num": str(query.roll),
            "legis-num": f"{_HOUSE_BALLOT_BILLS[query.bill_type]} {query.bill_number}",
            "action-date": f"{query.day.day}-{month[:3]}-{query.day.year}",
            "vote-type": "2/3 YEA-AND-NAY",
        }
        question = head.findtext("vote-question", "").casefold()
        if len(head.findall("vote-question")) != 1 or not _matches_fields(
            head, expected
        ) or re.fullmatch(
            r"(?:on )?passage, (?:the )?objections of the president "
            r"(?:to the contrary notwithstanding|not withstanding)",
            question,
        ) is None:
            return None
        result = head.findall("vote-result")
        dispositions = {"Passed": True, "Failed": False}
        counts = head.findall("vote-totals/totals-by-vote")
        yea_key, nay_key = "yea-total", "nay-total"
    else:
        expected = common | {
            "session": str(query.session),
            "vote_number": str(query.roll),
            "document/document_congress": str(query.congress),
            "document/document_number": str(query.bill_number),
            "document/document_type": bill.replace(" ", ""),
            "majority_requirement": "2/3",
            "question": "On Overriding the Veto",
        }
        day = f"{month} {query.day.day}, {query.day.year},"
        dates = root.findall("vote_date")
        if (
            root.tag != "roll_call_vote" or len(root.findall("document")) != 1
            or not _matches_fields(root, expected)
            or len(dates) != 1 or not (dates[0].text or "").startswith(day)
        ):
            return None
        result = root.findall("vote_result")
        dispositions = {"Veto Overridden": True, "Veto Sustained": False}
        counts = root.findall("count")
        yea_key, nay_key = "yeas", "nays"
    if len(result) != 1 or len(counts) != 1:
        return None
    outcome = dispositions.get(result[0].text or "")
    (count,) = counts
    yea, nay = count.findall(yea_key), count.findall(nay_key)
    if len(yea) != 1 or len(nay) != 1:
        return None
    votes = (yea[0].text or "", nay[0].text or "")
    if outcome is None or not all(re.fullmatch(r"[0-9]{1,3}", value) for value in votes):
        return None
    yeas, nays = map(int, votes)
    if not yeas + nays or outcome != (3 * yeas >= 2 * (yeas + nays)):
        return None
    return outcome, yeas, nays


def _recorded_veto_votes(
    bill: xml.Element, query: GovInfoVetoVoteQuestion, yeas: int, nays: int
) -> set[bool]:
    actions = bill.findall("actions/item")
    vote_day = query.day.isoformat()
    vetoes = [action for action in actions if action.findtext("actionCode") == "31000"]
    if not any(action.findtext("type") == "President"
               and action.findtext("text", "").startswith("Vetoed by President.")
               and _calendar_day(action.findtext("actionDate", "")) <= query.day
               for action in vetoes):
        return set()
    exact = {
        "rollNumber": str(query.roll), "sessionNumber": str(query.session),
        "chamber": query.chamber, "congress": str(query.congress), "url": query.vote_url,
    }
    tally = re.compile(rf"(?<![0-9]){yeas}\s*-\s*{nays}(?![0-9])")
    outcomes: set[bool] = set()
    for action in actions:
        result = _VETO_RESULTS.get(action.findtext("actionCode", ""))
        if result is None or result[0] != query.chamber or not _matches_fields(
            action, {"actionDate": vote_day, "type": "Veto"}
        ):
            continue
        ballots = action.findall("recordedVotes/recordedVote")
        if len(ballots) != 1 or not _matches_fields(ballots[0], exact) or (
            ballots[0].findtext("date", "").partition("T")[0] != vote_day
        ):
            continue
        description = action.findtext("text", "")
        if not description.startswith((result[1] + ":", result[1] + " ")) or not tally.search(description):
            return set()
        outcomes.add(result[2])
    return outcomes


def verify_veto_vote(
    query: GovInfoVetoVoteQuestion,
    *,
    status: GovInfoCapture | None,
    roll_call: GovInfoCapture | None,
) -> Literal["yes", "no", "abstain"]:
    """Verify the outcome of one chamber's exact override vote."""
    if status is None or roll_call is None:
        return "abstain"
    bill = _status_bill(status.read_at(query.status_url), query)
    checked = _chamber_vote(roll_call.read_at(query.vote_url), query)
    if checked is None:
        return "abstain"
    passed, yeas, nays = checked
    if _recorded_veto_votes(bill, query, yeas, nays) != {passed}:
        return "abstain"
    return "yes" if passed else "no"


def _status_dates(bill: xml.Element, question: GovInfoEnactmentQuestion) -> set[date]:
    laws = {(entry.findtext("type"), entry.findtext("number")) for entry in bill.findall("laws/item")}
    if laws != {("Public Law", question.law_key)}:
        return set()
    text = f"Became Public Law No: {question.law_key}."
    dates = set()
    for action in bill.findall("actions/item"):
        description = action.findtext("text", "")
        if _LAW_EVENT.fullmatch(description) is None:
            continue
        if description != text:
            return set()
        if action.findtext("actionCode") in _ENACTMENT_CODES:
            dates.add(_calendar_day(action.findtext("actionDate", "")))
    return dates


def _metadata_dates(root: xml.Element, question: GovInfoEnactmentQuestion) -> set[date]:
    extensions = [
        node for node in root.findall(f"{_MODS}extension")
        if node.find(f"{_MODS}accessId") is not None
    ]
    expected = {
        "accessId": question.package,
        "docClass": "PUBLIC",
        "congress": str(question.congress),
        "number": str(question.law_number),
    }
    if root.tag != f"{_MODS}mods" or not extensions or any(
        [node.text for node in ext.findall(f"{_MODS}{field}")] != [value]
        for ext in extensions for field, value in expected.items()
    ):
        raise ValueError("GovInfo metadata has a different Public Law identity")
    bill = (str(question.congress), question.bill_type.upper(), str(question.bill_number))
    for ext in extensions:
        primary = {
            (node.get("congress"), node.get("type"), node.get("number"))
            for node in ext.findall(f"{_MODS}bill") if node.get("priority") == "primary"
        }
        if primary != {bill}:
            raise ValueError("GovInfo metadata has a different originating measure")
    return {
        _calendar_day(node.text)
        for node in root.findall(f"{_MODS}originInfo/{_MODS}dateIssued")
        if node.text
    }


def _publication_dates(
    root: xml.Element, question: GovInfoEnactmentQuestion
) -> tuple[set[date], set[date]] | None:
    identity = {
        f"{_USLM}docNumber": str(question.law_number),
        f"{_USLM}congress": str(question.congress),
        f"{_USLM}publicPrivate": "public",
        f"{_DC}type": "Public Law",
    }
    meta = root.findall(f"{_USLM}meta")
    if root.tag != f"{_USLM}pLaw" or len(meta) != 1 or any(
        [node.text for node in meta[0].findall(field)] != [value]
        for field, value in identity.items()
    ):
        raise ValueError("enacted publication has a different Public Law identity")
    headings = root.findall(f"{_USLM}legislativeHistory/{_USLM}heading")
    primary = set()
    for heading in headings:
        references = (
            ref.get("href", "") for ref in heading.findall(f"{_USLM}ref")
        )
        primary.add(next((ref for ref in references if _BILL_REFERENCE.fullmatch(ref)), None))
    if not primary or primary == {None}:
        return None
    if primary != {question.bill_reference}:
        raise ValueError("enacted publication has a different originating measure")
    approvals: set[date] = set()
    for action in root.findall(f"{_USLM}main/{_USLM}action"):
        if action.findtext(f"{_USLM}actionDescription") == "Approved":
            approvals.update(
                _calendar_day(node.get("date", "")) for node in action.findall(f"{_USLM}date")
            )
    # Some GovInfo records put the minimum calendar date in descriptive metadata.
    # The operative approval must still agree with MODS and Bill Status.
    descriptive = {
        _calendar_day(node.text)
        for field in (f"{_USLM}approvedDate", f"{_DC}date")
        for node in meta[0].findall(field)
        if node.text and node.text != _EMPTY_DAY
    }
    return approvals, descriptive


def _status_override(
    actions: list[xml.Element], congress: int
) -> dict[str, date] | None:
    veto_dates: set[date] = set()
    votes: dict[str, set[date]] = {}
    for action in actions:
        code = action.findtext("actionCode", "")
        text = action.findtext("text", "")
        if code == "31000" and text.startswith("Vetoed by President."):
            veto_dates.add(_calendar_day(action.findtext("actionDate", "")))
        if code not in _OVERRIDE_CODES:
            continue
        chamber = _OVERRIDE_CODES[code]
        if action.findtext("type") != "Veto" or not text.startswith(f"Passed {chamber} over veto:"):
            return None
        day = _calendar_day(action.findtext("actionDate", ""))
        ballots = action.findall("recordedVotes/recordedVote")
        if len(ballots) != 1:
            return None
        (ballot,) = ballots
        if (
            ballot.findtext("chamber") != chamber
            or ballot.findtext("congress") != str(congress)
            or ballot.findtext("date", "").partition("T")[0] != day.isoformat()
            or re.fullmatch(r"[1-9][0-9]*", ballot.findtext("rollNumber", "")) is None
        ):
            return None
        votes.setdefault(chamber, set()).add(day)
    if len(veto_dates) != 1 or votes.keys() != {"House", "Senate"} or any(
        len(days) != 1 for days in votes.values()
    ):
        return None
    passed = {chamber: next(iter(days)) for chamber, days in votes.items()}
    return passed if next(iter(veto_dates)) <= min(passed.values()) else None


def _text(node: xml.Element) -> str:
    return " ".join("".join(node.itertext()).split())


def _printed_date(node: xml.Element) -> date | None:
    value = re.fullmatch(r"([A-Z][a-z]+) ([1-9][0-9]?), ([0-9]{4})\.?", _text(node))
    if value is None:
        return None
    month, day, year = value.groups()
    month_number = _MONTHS.get(month)
    if month_number is None:
        return None
    return date(int(year), month_number, int(day))


def _published_override(
    notes: list[xml.Element], question: GovInfoEnactmentQuestion
) -> dict[str, date] | None:
    if len(notes) != 1:
        return None
    (note,) = notes
    children = list(note)
    headings = [
        (index, _CHAMBER_HEADINGS.get(_text(child).rstrip(".,")))
        for index, child in enumerate(children) if child.tag == f"{_USLM}heading"
    ]
    if len(headings) != 2 or {chamber for _, chamber in headings} != {"House", "Senate"}:
        return None
    bill = f"({_BILL_DISPLAY[question.bill_type]} {question.bill_number})"
    dates: dict[str, date] = {}
    limits = [index for index, _ in headings[1:]] + [len(children)]
    for (start, chamber), end in zip(headings, limits, strict=True):
        assert chamber is not None
        block = children[start + 1:end]
        dates_in_block = [node for node in block if node.tag == f"{_USLM}date"]
        paragraphs = [_text(node) for node in block if node.tag == f"{_USLM}p"]
        if (
            len(dates_in_block) != 1
            or not any(bill in p and "proceeded to reconsider the bill" in p for p in paragraphs)
            or not any(p.startswith(("That the said bill pass", "That the said bill do pass"))
                       and "two-thirds" in p for p in paragraphs)
            or not any(node.tag == f"{_USLM}resolvingClause" for node in block)
        ):
            return None
        day = _printed_date(dates_in_block[0])
        if day is None:
            return None
        dates[chamber] = day
    return dates


def verify_enactment(
    question: GovInfoEnactmentQuestion,
    *,
    status: GovInfoCapture | None,
    metadata: GovInfoCapture | None,
    publication: GovInfoCapture | None,
) -> GovInfoEnactment:
    """Use the dated enactment of this Public Law, corroborated by Bill Status."""
    if status is None or metadata is None or publication is None:
        return GovInfoEnactment("abstain", "source_unavailable")
    bill = _status_bill(status.read_at(question.status_url), question)
    actions = _status_dates(bill, question)
    issued = _metadata_dates(metadata.read_at(question.metadata_url), question)
    rendered = publication.read_at(question.publication_url)
    publication_days = _publication_dates(rendered, question)
    if not issued or publication_days is None:
        return GovInfoEnactment("abstain", "publication_unconfirmed")
    if not actions:
        return GovInfoEnactment("abstain", "action_unconfirmed")
    approvals, descriptive = publication_days
    status_actions = bill.findall("actions/item")
    notes = rendered.findall(f"{_USLM}main/{_USLM}notes[@topic='vetoOverride']/{_USLM}note")
    if notes or any(
        action.findtext("actionCode") in {"31000", *_OVERRIDE_CODES}
        for action in status_actions
    ):
        votes = _status_override(status_actions, question.congress)
        printed = _published_override(notes, question)
        if votes is None or votes != printed:
            return GovInfoEnactment("abstain", "override_unconfirmed")
        enacted_dates = {max(votes.values())}
    elif approvals:
        enacted_dates = approvals
    else:
        return GovInfoEnactment("abstain", "publication_unconfirmed")
    if (
        len(enacted_dates) != 1 or issued != enacted_dates or actions != enacted_dates
        or (descriptive | approvals) - enacted_dates
    ):
        return GovInfoEnactment("abstain", "date_conflict")
    (enacted,) = enacted_dates
    return GovInfoEnactment("yes" if enacted <= question.cutoff else "no", "corroborated", enacted)
