"""Check identity and scope against the Canadian sessional-paper stream contract."""

from dataclasses import replace
from datetime import date
from hashlib import sha256
from json import dumps

import pytest

from bench import answer_specific_canada_written_records as ca

QUESTION = ca.CanadianWrittenQuestion(45, 1, 557, date(2025, 11, 13), "Are coastal areas eligible?")
PATH = "/written-questions/45-1/q-557/13856617"
URL = "https://www.ourcommons.ca" + PATH + "/ajax/file-content?section=all"

ORIGINAL = f"""
<div class="question-text"><div class="text">With regard to the designation:
(a) are coastal areas eligible; (b) who approves them?</div></div>
<a id="full-text-sessional-paper-preview" href="{PATH}">Paper</a>
""".encode()
MAIN = """
<div class="section-content" data-section-code="cov">
<div>Sessional Paper</div><div>8555-451-557</div><div>Q-557</div>
<div>Tabled on</div><div>January 26, 2026</div>
<div>Date asked</div><div>November 13, 2025</div></div>
<div class="section-content" data-section-code="GAC">
<h4>(a) Are coastal areas eligible?</h4><p>Not at present.</p>
<h4>(b) Who approves them?</h4>
<div data-id="spinner-table-gac-1">Loading...</div></div>
<div class="section-content" data-section-code="DFO">
<h4>(a) Are coastal areas eligible to be evaluated?</h4><p>They can be evaluated.</p></div>
<p>Outside the paper.</p>
"""


def capture(url, data):
    return ca.CanadianCapture(url, data, sha256(data).hexdigest())


def response(main=MAIN, extra=()):
    rows = ({"key": "main", "content": main}, *extra)
    return capture(URL, "\n".join(dumps(r) for r in rows).encode())


def inspect(ans, question=QUESTION):
    return ca.read_written_reply(question, original=capture(QUESTION.url, ORIGINAL), response=ans)


def test_exact_letter_and_proposition_keep_the_department_and_attachment_boundary():
    fragment = {
        "key": "gac-1.1",
        "content": "<tr>\n<td><p>Review authority</p></td>\n<td><p>Second cell</p></td>\n</tr>",
    }
    reply = inspect(response(extra=(fragment,)))
    assert reply.tabled_on == date(2026, 1, 26)
    assert reply.missing_tables == ()
    assert reply.table_fragments == (
        ca.CanadianTableFragment("gac-1", 1, ("| Review authority | Second cell",)),
    )
    assert ca.exact_unit_sections(reply, "a") == (
        ca.CanadianReplySection("GAC", ("(a) Are coastal areas eligible?", "Not at present.")),
    )
    assert reply.sections[-1].lines[-1] == "They can be evaluated."


def test_missing_table_or_gap_is_visible_with_verbatim_text():
    assert inspect(response()).missing_tables == ("gac-1",)
    late = {"key": "gac-1.2", "content": "<p>Continuation only.</p>"}
    assert inspect(response(extra=(late,))).missing_tables == ("gac-1",)


@pytest.mark.parametrize(
    "old,new",
    [
        ("8555-451-557", "8555-452-557"),
        ("Q-557", "Q-558"),
        ("November 13, 2025", "November 12, 2025"),
        ("January 26, 2026", "January 26, 2025"),
    ],
)
def test_rehashed_other_paper_or_date_fails_even_on_expected_route(old, new):
    with pytest.raises(ValueError):
        inspect(response(MAIN.replace(old, new)))


def test_other_route_duplicate_fragment_and_unrelated_question_unit_fail():
    ans = response()
    with pytest.raises(ValueError, match="published link"):
        inspect(replace(ans, url=ans.url.replace("13856617", "13856618")))
    repeated = {"key": "gac-1.1", "content": "<p>Table.</p>"}
    with pytest.raises(ValueError, match="duplicate"):
        inspect(response(extra=(repeated, repeated)))
    with pytest.raises(ValueError, match="absent"):
        inspect(ans, replace(QUESTION, question_unit="Are other areas eligible?"))
    unrelated = {"key": "dfo-1.1", "content": "<p>Other response.</p>"}
    with pytest.raises(ValueError, match="undeclared"):
        inspect(response(extra=(unrelated,)))
