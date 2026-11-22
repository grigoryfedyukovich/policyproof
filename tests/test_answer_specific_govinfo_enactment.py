"""Control the source identities and exact day of U.S. public-law approval."""

from dataclasses import replace
from datetime import date, datetime
from hashlib import sha256

import pytest

from bench import answer_specific_govinfo_enactment as govinfo

DAY = "2024-03-22"
QUESTION = govinfo.GovInfoEnactmentQuestion(118, "s", 992, 45, date.fromisoformat(DAY))
STATUS = f"""<billStatus><bill><congress>118</congress><number>992</number><type>S</type>
<originChamber>Senate</originChamber><originChamberCode>S</originChamberCode>
<laws><item><type>Public Law</type><number>118-45</number></item></laws>
<actions><item><actionDate>{DAY}</actionDate><text>Became Public Law No: 118-45.</text>
<actionCode>E40000</actionCode></item><item><actionDate>{DAY}</actionDate>
<text>Became Public Law No: 118-45.</text><actionCode>36000</actionCode></item></actions>
</bill></billStatus>"""
METADATA = f"""<mods xmlns="http://www.loc.gov/mods/v3">
<extension><accessId>PLAW-118publ45</accessId><docClass>PUBLIC</docClass>
<congress>118</congress><number>45</number>
<bill congress="118" type="S" number="992" priority="primary"/>
<bill congress="118" type="HR" number="3209" priority="secondary"/>
</extension><originInfo><dateIssued>{DAY}</dateIssued></originInfo></mods>"""
PUBLICATION = f"""<pLaw xmlns="http://schemas.gpo.gov/xml/uslm"
xmlns:dc="http://purl.org/dc/elements/1.1/">
<meta><dc:type>Public Law</dc:type><docNumber>45</docNumber><congress>118</congress>
<publicPrivate>public</publicPrivate><approvedDate>{DAY}</approvedDate>
<dc:date>{DAY}</dc:date></meta>
<main><action><actionDescription>Approved</actionDescription><date date="{DAY}">March 22</date>
</action></main><legislativeHistory><heading>LEGISLATIVE HISTORY—
<ref href="/us/bill/118/s/992">S. 992</ref> (<ref href="/us/bill/118/hr/3209">H.R. 3209</ref>):
</heading></legislativeHistory></pLaw>"""


def capture(url, text):
    raw = text.encode()
    return govinfo.GovInfoCapture(url, raw, sha256(raw).hexdigest())


def inputs(status=STATUS, metadata=METADATA, publication=PUBLICATION):
    return {
        "status": capture(QUESTION.status_url, status),
        "metadata": capture(QUESTION.metadata_url, metadata),
        "publication": capture(QUESTION.publication_url, publication),
    }


@pytest.mark.parametrize(("cutoff", "answer"), [("2024-03-21", "no"), (DAY, "yes"), ("2024-03-23", "yes")])
def test_exact_public_law_approval_boundary(cutoff, answer):
    result = govinfo.verify_enactment(replace(QUESTION, cutoff=date.fromisoformat(cutoff)), **inputs())
    assert result == govinfo.GovInfoEnactment(answer, "corroborated", date.fromisoformat(DAY))


@pytest.mark.parametrize("missing", ["status", "metadata", "publication"])
def test_each_exact_record_is_required(missing):
    result = govinfo.verify_enactment(QUESTION, **(inputs() | {missing: None}))
    assert result == govinfo.GovInfoEnactment("abstain", "source_unavailable")


def test_exact_frozen_urls_and_digest_are_required():
    original = inputs()
    with pytest.raises(ValueError, match="publisher route"):
        govinfo.verify_enactment(QUESTION, **(original | {"metadata": original["publication"]}))
    with pytest.raises(ValueError, match="does not match its SHA-256 pin"):
        changed = replace(original["status"], raw=original["status"].raw + b"\n")
        govinfo.verify_enactment(QUESTION, **(original | {"status": changed}))


@pytest.mark.parametrize(
    ("source", "foreign"),
    [
        ("metadata", METADATA.replace('number="992" priority="primary"', 'number="993" priority="primary"')),
        ("publication", PUBLICATION.replace("/us/bill/118/s/992", "/us/bill/117/s/992")),
        ("status", STATUS.replace("<number>992</number>", "<number>3209</number>")),
        ("publication", PUBLICATION.replace("<docNumber>45</docNumber>", "<docNumber>46</docNumber>")),
    ],
)
def test_rehashed_wrong_measure_or_law_is_rejected(source, foreign):
    with pytest.raises(ValueError, match="different"):
        govinfo.verify_enactment(QUESTION, **inputs(**{source: foreign}))


def test_only_the_enactment_action_for_this_law_qualifies():
    passage = STATUS.replace("Became Public Law No: 118-45.", "Passed Congress.")
    conflict = STATUS.replace("Became Public Law No: 118-45.", "Became Public Law No: 118-46.", 1)
    for status in (passage, conflict):
        assert govinfo.verify_enactment(QUESTION, **inputs(status=status)).state == "action_unconfirmed"


def test_two_dated_actions_must_agree_with_the_publication_date():
    status = STATUS.replace(DAY, "2024-03-23", 1)
    result = govinfo.verify_enactment(QUESTION, **inputs(status=status))
    assert result == govinfo.GovInfoEnactment("abstain", "date_conflict")


def test_older_bill_status_can_use_the_explicit_chamber_name_alone():
    older = STATUS.replace("<originChamberCode>S</originChamberCode>", "")
    assert govinfo.verify_enactment(QUESTION, **inputs(status=older)).answer == "yes"
    for mismatch in (
        older.replace(">Senate<", ">House<"),
        STATUS.replace("<originChamberCode>S", "<originChamberCode>H"),
    ):
        with pytest.raises(ValueError, match="different originating measure"):
            govinfo.verify_enactment(QUESTION, **inputs(status=mismatch))


def test_the_minimum_date_placeholder_needs_the_exact_operative_approval():
    placeholder = PUBLICATION.replace(f"<approvedDate>{DAY}", "<approvedDate>0001-01-01")
    placeholder = placeholder.replace(f"<dc:date>{DAY}", "<dc:date>0001-01-01")
    assert govinfo.verify_enactment(QUESTION, **inputs(publication=placeholder)).answer == "yes"
    no_approval = placeholder.replace(">Approved<", ">Passed<")
    assert govinfo.verify_enactment(
        QUESTION, **inputs(publication=no_approval)
    ).state == "publication_unconfirmed"
    wrong_metadata = METADATA.replace(DAY, "2024-03-23")
    assert govinfo.verify_enactment(
        QUESTION, **inputs(metadata=wrong_metadata, publication=placeholder)
    ).state == "date_conflict"


def test_conflicting_nonplaceholder_metadata_is_unresolved():
    wrong_date = PUBLICATION.replace(f"<dc:date>{DAY}", "<dc:date>2024-03-23")
    assert govinfo.verify_enactment(QUESTION, **inputs(publication=wrong_date)).state == "date_conflict"


def test_bad_calendar_cutoff_and_nonbill_measure_are_rejected():
    with pytest.raises(ValueError, match="exact congressional"):
        replace(QUESTION, cutoff=datetime(2024, 3, 22))
    with pytest.raises(ValueError, match="exact congressional"):
        replace(QUESTION, bill_type="hconres")


def override_fixtures():
    house_day = "2024-03-21"
    votes = f"""<item><actionDate>2024-03-19</actionDate><actionCode>31000</actionCode>
<text>Vetoed by President.</text></item>
<item><actionDate>{house_day}</actionDate><actionCode>32000</actionCode>
<type>Veto</type><text>Passed House over veto: Record vote.</text>
<recordedVotes><recordedVote><chamber>House</chamber><congress>118</congress>
<rollNumber>100</rollNumber><date>{house_day}T17:00:00Z</date></recordedVote></recordedVotes></item>
<item><actionDate>{DAY}</actionDate><actionCode>34000</actionCode>
<type>Veto</type><text>Passed Senate over veto: Record vote.</text>
<recordedVotes><recordedVote><chamber>Senate</chamber><congress>118</congress>
<rollNumber>102</rollNumber><date>{DAY}T17:00:00Z</date></recordedVote></recordedVotes></item>"""
    status = STATUS.replace("</actions>", votes + "</actions>")
    printed = """<notes topic="vetoOverride"><note>
<heading>IN THE HOUSE OF REPRESENTATIVES, U.S.</heading><date>March 21, 2024.</date>
<p>The House proceeded to reconsider the bill (S. 992).</p><resolvingClause>Resolved,</resolvingClause>
<p>That the said bill do pass, two-thirds of the House agreeing.</p>
<heading>IN THE SENATE OF THE UNITED STATES</heading><date>March 22, 2024.</date>
<p>The Senate proceeded to reconsider the bill (S. 992).</p><resolvingClause>Resolved,</resolvingClause>
<p>That the said bill pass, two-thirds of the Senators present voting in the affirmative.</p>
</note></notes>"""
    publication = PUBLICATION.replace(
        PUBLICATION[PUBLICATION.index("<action>"):PUBLICATION.index("</main>")], printed
    )
    return status, publication


def test_final_qualified_veto_override_sets_enactment_without_approval_action():
    status, publication = override_fixtures()
    refs = inputs(status=status, publication=publication)
    first_only = replace(QUESTION, cutoff=date(2024, 3, 21))
    assert govinfo.verify_enactment(first_only, **refs).answer == "no"
    assert govinfo.verify_enactment(QUESTION, **refs).answer == "yes"


def test_incomplete_or_substituted_override_proof_cannot_release_an_answer():
    status, publication = override_fixtures()
    alterations = (
        (status.replace("<actionCode>34000</actionCode>", "<actionCode>35000</actionCode>"), publication),
        (status.replace("<congress>118</congress>\n<rollNumber>102",
                        "<congress>117</congress>\n<rollNumber>102"), publication),
        (status, publication.replace("(S. 992).", "(S. 993).", 1)),
        (status, publication.replace("March 21, 2024.", "March 20, 2024.")),
        (status, PUBLICATION),
    )
    for first, printed in alterations:
        assert govinfo.verify_enactment(
            QUESTION, **inputs(status=first, publication=printed)
        ) == govinfo.GovInfoEnactment("abstain", "override_unconfirmed")


VETO_DATE = date(2024, 5, 7)
HOUSE_VOTE = govinfo.GovInfoVetoVoteQuestion(118, "hjres", 98, "House", 2, VETO_DATE, 185)
SENATE_VOTE = govinfo.GovInfoVetoVoteQuestion(118, "hjres", 98, "Senate", 2, VETO_DATE, 185)


def veto_vote_inputs(query, *, passed=False):
    chamber = query.chamber
    yeas, nays = (201, 99) if passed else (199, 101)
    codes = {("House", True): 32000, ("House", False): 33000,
             ("Senate", True): 34000, ("Senate", False): 35000}
    disposition = f"Passed {chamber}" if passed else f"Failed of passage in {chamber}"
    status = f"""<billStatus><bill><congress>118</congress><number>98</number><type>HJRES</type>
<originChamber>House</originChamber><actions>
<item><actionDate>2024-05-03</actionDate><actionCode>31000</actionCode><type>President</type>
<text>Vetoed by President.</text></item>
<item><actionDate>2024-05-07</actionDate><actionCode>{codes[chamber, passed]}</actionCode>
<type>Veto</type><text>{disposition} over veto: {yeas} - {nays}.</text><recordedVotes>
<recordedVote><chamber>{chamber}</chamber><congress>118</congress><sessionNumber>2</sessionNumber>
<rollNumber>185</rollNumber><url>{query.vote_url}</url><date>2024-05-07T12:00:00Z</date>
</recordedVote></recordedVotes></item></actions></bill></billStatus>"""
    if chamber == "House":
        result = "Passed" if passed else "Failed"
        vote = f"""<rollcall-vote><vote-metadata><congress>118</congress><session>2nd</session>
<chamber>U.S. House of Representatives</chamber><legis-num>H J RES 98</legis-num>
<rollcall-num>185</rollcall-num><action-date>7-May-2024</action-date>
<vote-question>Passage, Objections of the President Not Withstanding</vote-question>
<vote-type>2/3 YEA-AND-NAY</vote-type><vote-result>{result}</vote-result>
<vote-totals><totals-by-vote><yea-total>{yeas}</yea-total><nay-total>{nays}</nay-total>
</totals-by-vote></vote-totals></vote-metadata></rollcall-vote>"""
    else:
        result = "Veto Overridden" if passed else "Veto Sustained"
        vote = f"""<roll_call_vote><congress>118</congress><session>2</session>
<vote_number>185</vote_number><vote_date>May 7, 2024, 12:00 PM</vote_date>
<document><document_congress>118</document_congress><document_type>H.J.Res.</document_type>
<document_number>98</document_number></document>
<question>On Overriding the Veto</question><majority_requirement>2/3</majority_requirement>
<vote_result>{result}</vote_result><count><yeas>{yeas}</yeas><nays>{nays}</nays></count>
</roll_call_vote>"""
    return {"status": capture(query.status_url, status), "roll_call": capture(query.vote_url, vote)}


@pytest.mark.parametrize("query", [HOUSE_VOTE, SENATE_VOTE])
def test_a_simple_majority_can_fail_an_exact_override(query):
    assert govinfo.verify_veto_vote(query, **veto_vote_inputs(query)) == "no"
    assert govinfo.verify_veto_vote(query, **veto_vote_inputs(query, passed=True)) == "yes"


@pytest.mark.parametrize(
    ("key", "old", "new"),
    [
        ("roll_call", ">H J RES 98<", ">H J RES 99<"),
        ("roll_call", ">7-May-2024<", ">8-May-2024<"),
        ("roll_call", ">2nd<", ">1st<"),
        ("roll_call", ">2/3 YEA-AND-NAY<", ">YEA-AND-NAY<"),
        ("roll_call", ">Failed<", ">Passed<"),
        ("roll_call", "<nay-total>101</nay-total>", "<yea-total>101</yea-total>"),
        ("roll_call", "<yea-total>199</yea-total>", "<yea-total>198</yea-total>"),
        ("status", ">Vetoed by President.<", ">Action pending.<"),
        ("status", "<actionCode>33000", "<actionCode>32000"),
        ("status", "<rollNumber>185", "<rollNumber>184"),
        ("status", "<sessionNumber>2", "<sessionNumber>1"),
        ("status", "2024-05-07T12", "2024-05-08T12"),
    ],
)
def test_exact_override_records_must_agree(key, old, new):
    inputs = veto_vote_inputs(HOUSE_VOTE)
    source = inputs[key]
    raw = source.raw.decode()
    assert old in raw
    inputs[key] = capture(source.url, raw.replace(old, new, 1))
    assert govinfo.verify_veto_vote(HOUSE_VOTE, **inputs) == "abstain"


def test_exact_override_requires_both_first_party_records():
    inputs = veto_vote_inputs(HOUSE_VOTE)
    for key in inputs:
        assert govinfo.verify_veto_vote(HOUSE_VOTE, **(inputs | {key: None})) == "abstain"
    altered = replace(inputs["roll_call"], raw=inputs["roll_call"].raw + b" ")
    with pytest.raises(ValueError, match="does not match its SHA-256 pin"):
        govinfo.verify_veto_vote(HOUSE_VOTE, **(inputs | {"roll_call": altered}))
    foreign = replace(inputs["roll_call"], url=SENATE_VOTE.vote_url)
    with pytest.raises(ValueError, match="publisher route"):
        govinfo.verify_veto_vote(HOUSE_VOTE, **(inputs | {"roll_call": foreign}))
