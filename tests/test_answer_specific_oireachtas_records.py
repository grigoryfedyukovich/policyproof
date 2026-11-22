"""Bind a Dáil reply to the exact indexed question, even in a grouped answer."""

from dataclasses import replace
from datetime import date
from hashlib import sha256
from json import dumps

import pytest

from bench import answer_specific_oireachtas_records as dail

QUESTION = dail.DailWrittenQuestion(
    date(2026, 6, 10), 47, "47. The Deputy asked the Minister whether the centre is planned."
)
SECTION = "https://data.oireachtas.ie/akn/ie/debateRecord/dail/2026-06-10/writtens/dbsect_12"


def row(question=QUESTION):
    return {
        "uri": question.uri,
        "date": question.sitting_date.isoformat(),
        "questionNumber": question.number,
        "questionType": "written",
        "showAs": f" {question.text} ",
        "house": {"houseCode": "dail"},
        "debateSection": {"uri": SECTION, "debateSectionId": "dbsect_12"},
    }


def capture(url, rows):
    raw = dumps({"results": [{"question": value} for value in rows]}).encode()
    return dail.DailCapture(url, raw, sha256(raw).hexdigest())


def test_exact_separate_replies_can_share_one_debate_section():
    other = replace(QUESTION, number=48, text="48. The Deputy asked whether the other centre exists.")
    public = capture(QUESTION.index_url(), [row(), row(other)])
    for question in (QUESTION, other):
        answer = capture(question.answer_url, [row(question) | {"answerText": " A group  reply. "}])
        result = dail.read_written_reply(question, index=public, answer=answer)
        assert result == dail.DailWrittenReply(
            question, SECTION, "A group reply.", public.sha256, answer.sha256
        )


def test_a_group_reply_cannot_substitute_a_different_question():
    other = replace(QUESTION, number=48)
    public = capture(QUESTION.index_url(), [row()])
    answer = capture(QUESTION.answer_url, [row(other) | {"answerText": "Yes."}])
    with pytest.raises(ValueError, match="changed the enrolled question"):
        dail.read_written_reply(QUESTION, index=public, answer=answer)
    same_identity = capture(QUESTION.answer_url, [row() | {
        "showAs": "An edited original question.", "answerText": "Yes.",
    }])
    with pytest.raises(ValueError, match="changed the enrolled question"):
        dail.read_written_reply(QUESTION, index=public, answer=same_identity)


@pytest.mark.parametrize("value", [None, "", " "])
def test_no_answer_body_stays_unresolved(value):
    idx = capture(QUESTION.index_url(skip=1000), [row()])
    ans = capture(QUESTION.answer_url, [row() | {"answerText": value}])
    assert dail.read_written_reply(QUESTION, index=idx, answer=ans, skip=1000) is None
    with pytest.raises(ValueError, match="publisher route"):
        dail.read_written_reply(QUESTION, index=idx, answer=ans)


def test_metadata_section_must_belong_to_the_exact_sitting():
    wrong = row() | {"debateSection": {
        "uri": SECTION.replace("2026-06-10", "2026-06-11"), "debateSectionId": "dbsect_12",
    }}
    with pytest.raises(ValueError, match="different sitting or section"):
        dail.read_written_reply(
            QUESTION, index=capture(QUESTION.index_url(), [wrong]),
            answer=capture(QUESTION.answer_url, [wrong | {"answerText": "Yes."}]),
        )


def test_duplicate_or_answer_bearing_index_rows_cannot_supply_a_preselected_question():
    for rows in ([row(), row()], [row() | {"answerText": "Already answers."}]):
        index = capture(QUESTION.index_url(), rows)
        with pytest.raises(ValueError, match="one exact question and no reply"):
            dail.read_written_reply(
                QUESTION, index=index, answer=capture(QUESTION.answer_url, [])
            )
