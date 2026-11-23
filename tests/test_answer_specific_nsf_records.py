"""The exact award record can supply facts only for its validated edition."""

from datetime import date

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_nsf_records as nsf

AWARD = {
    "agency": "NSF",
    "awardAgencyCode": "4900",
    "id": "2007775",
    "date": "05/20/2020",
    "startDate": "07/01/2020",
    "expDate": "07/31/2020",
    "latestAmendmentDate": "05/20/2020",
}
CUTOFF = date(2025, 7, 23)


def packet(rows, *, total=None):
    return io._canonical(
        {
            "response": {
                "award": rows,
                "metadata": {
                    "offset": 0,
                    "rpp": 25,
                    "totalCount": len(rows) if total is None else total,
                },
            }
        }
    )


def dates(rows, **kwargs):
    raw = packet(rows, total=kwargs.pop("total", None))
    return nsf.read_award_dates(
        raw,
        snapshot_sha256=io._digest(raw),
        award_id=AWARD["id"],
        as_of=kwargs.pop("as_of", CUTOFF),
        **kwargs,
    )


def test_award_dates_use_pinned_exact_identity_and_dates():
    observed = dates([AWARD])
    assert observed is not None
    assert observed.award_id == AWARD["id"]
    assert observed.issued_on == date(2020, 5, 20)
    assert observed.starts_on == date(2020, 7, 1)
    assert observed.expires_on == date(2020, 7, 31)
    assert observed.last_amended_on == date(2020, 5, 20)
    assert observed.snapshot_sha256 == io._digest(packet([AWARD]))
    assert dates([AWARD], as_of=observed.last_amended_on) == observed
    with pytest.raises(ValueError, match="pin"):
        nsf.read_award_dates(
            packet([AWARD]), snapshot_sha256="0" * 64, award_id=AWARD["id"], as_of=CUTOFF
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"latestAmendmentDate": "07/24/2025"},
        {"latestAmendmentDate": ""},
        {"expDate": None},
    ],
)
def test_later_or_incomplete_award_version_has_no_qualified_dates(changes):
    assert dates([AWARD | changes]) is None
    assert dates([]) is None


@pytest.mark.parametrize(
    "rows,total,error",
    [
        ([AWARD | {"id": "2007776"}], None, "identity"),
        ([AWARD | {"awardAgencyCode": "0000"}], None, "identity"),
        ([AWARD, AWARD], None, "one exact award"),
        ([AWARD], 8, "one exact award"),
        ([AWARD | {"expDate": "7/31/2020"}], None, "calendar date"),
        ([AWARD | {"expDate": "06/30/2020"}], None, "order"),
    ],
)
def test_foreign_incomplete_page_and_bad_dates_are_rejected(rows, total, error):
    with pytest.raises(ValueError, match=error):
        dates(rows, total=total)
