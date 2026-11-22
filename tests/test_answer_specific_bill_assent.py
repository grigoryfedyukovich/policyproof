"""Qualification for dated Bill assent and exact attached Act identity."""

from dataclasses import replace
from datetime import date
from hashlib import sha256
from json import dumps

import pytest

from bench import answer_specific_bill_assent as bills

BILL = "https://bills-api.parliament.uk/api/v1/Bills/7302"
ACT = "https://www.legislation.gov.uk/ukpga/2026/19"
XML_URL = f"{ACT}/enacted/data.xml"
DAY = date(2026, 4, 15)
TITLE = "Materials Research Act 2026"
STAGE = {
    "id": 8342,
    "stageId": 11,
    "description": "Royal Assent",
    "stageSittings": [
        {"billId": 7302, "stageId": 11, "billStageId": 8342, "date": "2026-04-15T00:00:00"}
    ],
}
DETAIL = {"billId": 7302, "shortTitle": TITLE, "isAct": True, "currentStage": STAGE}
PUBLICATION = {
    "title": f"{TITLE} (c. 19)",
    "publicationType": {"id": 6, "name": "Act of Parliament"},
    "links": [{"url": f"{ACT}/contents/enacted"}],
}
PUBLICATIONS = {"billId": 7302, "publications": [PUBLICATION]}


def pin(url, content):
    raw = content if isinstance(content, bytes) else dumps(content).encode()
    return bills.AssentCapture(url, raw, sha256(raw).hexdigest())


def act(*, day=DAY, version="enacted", title=TITLE, chapter=19):
    base = f"https://www.legislation.gov.uk/ukpga/2026/{chapter}"
    identity = f"https://www.legislation.gov.uk/id/ukpga/2026/{chapter}"
    return pin(
        XML_URL,
        f"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
            xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata"
            xmlns:dc="http://purl.org/dc/elements/1.1/"
            DocumentURI="{base}/{version}" IdURI="{identity}">
          <ukm:Metadata>
            <dc:identifier>{base}/{version}</dc:identifier><dc:title>{title}</dc:title>
            <ukm:PrimaryMetadata><ukm:EnactmentDate Date="{day}"/></ukm:PrimaryMetadata>
          </ukm:Metadata>
        </Legislation>""".encode(),
    )


def resolve(cutoff=DAY, detail=None, **changes):
    captures = {
        "stage": pin(f"{BILL}/Stages/8342", STAGE),
        "publications": pin(f"{BILL}/Publications", PUBLICATIONS),
        "enacted_act": act(),
    }
    return bills.check_bill_assent(
        bills.BillAssentQuestion(7302, cutoff), detail or pin(BILL, DETAIL), **(captures | changes)
    )


@pytest.mark.parametrize(
    ("cutoff", "answer"), [(date(2026, 4, 14), "no"), (DAY, "yes"), (date(2026, 4, 16), "yes")]
)
def test_two_source_event_sets_the_cutoff_boundary(cutoff, answer):
    assert resolve(cutoff) == bills.BillAssent(answer, "corroborated", DAY, XML_URL)
    assert str(cutoff) in bills.BillAssentQuestion(7302, cutoff).text


def test_short_title_may_omit_the_linked_act_year():
    assert resolve(detail=pin(BILL, DETAIL | {"shortTitle": "Materials Research Act"})).answer == "yes"


@pytest.mark.parametrize(
    ("change", "state"),
    [
        ({"stage": None}, "stage_unavailable"),
        ({"publications": None}, "act_link_unavailable"),
        ({"enacted_act": None}, "act_version_unavailable"),
        ({"enacted_act": act(day=date(2026, 4, 16))}, "date_conflict"),
    ],
)
def test_incomplete_or_conflicting_evidence_holds(change, state):
    result = resolve(**change)
    assert (result.answer, result.state) == ("abstain", state)


@pytest.mark.parametrize(
    "detail",
    [
        DETAIL | {"isAct": False},
        DETAIL | {"currentStage": STAGE | {"stageSittings": []}},
        DETAIL | {"currentStage": STAGE | {"stageSittings": [
            *STAGE["stageSittings"], STAGE["stageSittings"][0] | {"date": "2026-04-16T00:00:00"}
        ]}},
        DETAIL | {"currentStage": STAGE | {"stageId": 4, "description": "Report stage"}},
    ],
)
def test_status_flag_or_undated_stage_cannot_prove_the_event(detail):
    assert resolve(detail=pin(BILL, detail)) == bills.BillAssent("abstain", "no_dated_assent")


def test_an_independently_read_stage_disagreement_holds():
    other_day = STAGE["stageSittings"][0] | {"date": "2026-04-16T00:00:00"}
    capture = pin(f"{BILL}/Stages/8342", STAGE | {"stageSittings": [other_day]})
    assert resolve(stage=capture).state == "stage_conflict"


def test_ambiguous_or_unlinked_acts_hold():
    other = PUBLICATION | {
        "title": f"{TITLE} (c. 20)",
        "links": [{"url": "https://www.legislation.gov.uk/ukpga/2026/20/enacted"}],
    }
    unlinked = PUBLICATION | {"links": [{"url": f"{ACT}/enacted?untrusted=true"}]}
    for entries in ([PUBLICATION, other], [unlinked], []):
        result = resolve(publications=pin(f"{BILL}/Publications", PUBLICATIONS | {"publications": entries}))
        assert result.state == "act_link_unavailable"


def test_exact_equivalent_enacted_link_paths_are_deduplicated():
    urls = [{"url": f"{ACT}/enacted"}, {"url": f"{ACT}/contents/enacted"}]
    resolved = resolve(publications=pin(f"{BILL}/Publications", {
        "billId": 7302, "publications": [PUBLICATION | {"links": urls}]
    }))
    assert resolved.state == "corroborated"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"detail": pin(BILL, DETAIL | {"billId": 999})}, "exact Bill"),
        ({"detail": replace(pin(BILL, DETAIL), sha256="a" * 64)}, "SHA-256 pin"),
        ({"stage": pin(f"{BILL}/Stages/999", STAGE)}, "publisher route"),
        ({"publications": pin(f"{BILL}/Publications", PUBLICATIONS | {"billId": 999})}, "another Bill"),
        ({"enacted_act": act(chapter=22)}, "instrument or edition"),
        ({"enacted_act": act(version="2026-04-15")}, "instrument or edition"),
        ({"enacted_act": act(title="Another Act 2026")}, "exact enacted Act"),
        ({"enacted_act": replace(act(), url="https://example.com/data.xml")}, "publisher route"),
    ],
)
def test_cross_record_or_wrong_edition_bytes_are_rejected(change, message):
    with pytest.raises(ValueError, match=message):
        resolve(**change)
