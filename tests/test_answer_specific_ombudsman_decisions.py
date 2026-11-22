"""Test precise case, disposition and signed-date binding for Ombudsman records."""

from dataclasses import replace
from datetime import date
from hashlib import sha256

import pytest

from bench import answer_specific_ombudsman_decisions as eo

TARGET = eo.OmbudsmanDecision(123456, "34/2026/ABC", date(2026, 4, 21))
TITLE = "Decision concerning an access request (case 34/2026/ABC)"
YES = "**The reported delay constituted maladministration.**"
NO = "**There was no maladministration.**"


def capture(url, content):
    raw = content.encode()
    return eo.OmbudsmanCapture(url, raw, sha256(raw).hexdigest())


def markdown(finding=YES, *, signature="19/04/2026", title=TITLE):
    return capture(
        TARGET.url + ".md",
        f"# {title}\n- Author: European Ombudsman\n"
        f"- Date: 2026-04-21T10:00+01:00[Europe/Paris]\n- [URL]({TARGET.url})\n---\n"
        "> The inquiry concerned an application and a delay.\n\nConclusion(s)\n-------------\n\n"
        "Based on the inquiry, the Ombudsman closes this case with the following finding:\n\n"
        f"{finding}\n\nEuropean Ombudsman\n\nStrasbourg, {signature}\n",
    )


def pdf():
    return capture(TARGET.pdf_url, "publisher PDF bytes")


def set_manifest(
    monkeypatch, *, code=TARGET.case_reference, title=TITLE, tag="maladministration found"
):
    monkeypatch.setattr(
        eo,
        "_pdf_record",
        lambda _: (
            code,
            date(2026, 4, 8),
            date(2026, 4, 19),
            f"department {tag}",
            title,
        ),
    )


def test_exact_positive_and_negative_agree_on_both_surfaces(monkeypatch):
    set_manifest(monkeypatch)
    yes = eo.read_finding(TARGET, markdown=markdown(), pdf=pdf())
    assert yes.answer == "yes"
    assert yes.decided_on == date(2026, 4, 19)
    set_manifest(monkeypatch, tag="no maladministration found")
    assert eo.read_finding(TARGET, markdown=markdown(NO), pdf=pdf()).answer == "no"


def test_procedural_end_and_disagreement_keep_the_answer_unresolved(monkeypatch):
    set_manifest(monkeypatch, tag="no further inquiries justified")
    assert (
        eo.read_finding(TARGET, markdown=markdown(), pdf=pdf()).state == "no_explicit_finding_tag"
    )
    set_manifest(monkeypatch, tag="no maladministration found")
    assert eo.read_finding(TARGET, markdown=markdown(), pdf=pdf()).state == "conclusion_unresolved"
    set_manifest(monkeypatch)
    alleged = "**The applicant argued that the delay constituted maladministration.**"
    assert eo.read_finding(TARGET, markdown=markdown(alleged), pdf=pdf()).answer == "abstain"


def test_letter_format_and_multiple_explicit_findings(monkeypatch):
    set_manifest(monkeypatch, tag="no maladministration found")
    standard = markdown(
        "**Based on the information provided in the complaint, there was no maladministration.**"
    ).raw.decode()
    letter = standard.replace(
        "Conclusion(s)\n-------------\n\nBased on the inquiry, the Ombudsman closes this case with the following finding:",
        "After careful analysis of all the information you provided with your complaint, "
        "we have decided to close the inquiry with the following conclusion:",
    )
    assert (
        eo.read_finding(TARGET, markdown=capture(TARGET.url + ".md", letter), pdf=pdf()).answer
        == "no"
    )
    set_manifest(monkeypatch)
    second = "**The initial delay also amounted to an instance of maladministration.**"
    plural = (
        markdown(f"{YES}\n\n{second}")
        .raw.decode()
        .replace("following finding:", "following conclusions:")
    )
    result = eo.read_finding(TARGET, markdown=capture(TARGET.url + ".md", plural), pdf=pdf())
    assert result.answer == "yes"
    assert (
        eo.read_finding(TARGET, markdown=markdown(f"{YES}\n\n{NO}"), pdf=pdf()).answer == "abstain"
    )


def test_missing_mismatched_or_wrong_date_sources_never_release(monkeypatch):
    set_manifest(monkeypatch)
    assert eo.read_finding(TARGET, markdown=None, pdf=pdf()).state == "source_missing"
    assert eo.read_finding(TARGET, markdown=markdown(), pdf=None).state == "source_missing"
    assert (
        eo.read_finding(TARGET, markdown=markdown(signature="20/04/2026"), pdf=pdf()).state
        == "source_identity_conflict"
    )
    wrong_day = replace(TARGET, published_on=date(2026, 4, 22))
    assert eo.read_finding(wrong_day, markdown=markdown(), pdf=pdf()).answer == "abstain"
    set_manifest(monkeypatch, title=TITLE.replace("access", "curation"))
    assert (
        eo.read_finding(TARGET, markdown=markdown(), pdf=pdf()).state == "source_identity_conflict"
    )
    set_manifest(monkeypatch, code="35/2026/ABC")
    assert (
        eo.read_finding(TARGET, markdown=markdown(), pdf=pdf()).state == "source_identity_conflict"
    )
    with pytest.raises(ValueError, match="SHA-256"):
        eo.read_finding(TARGET, markdown=markdown(), pdf=replace(pdf(), sha256="0" * 64))
