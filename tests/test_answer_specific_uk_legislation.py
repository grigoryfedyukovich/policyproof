"""Verify exact provision, edition and territorial evidence binding."""

from dataclasses import replace
from datetime import date
from xml.etree import ElementTree as xml

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_record_answer as records
from bench import answer_specific_uk_legislation as statute

ACT = "/ukpga/2020/22"
SECTION = ACT + "/section/18"
DAY = date(2025, 2, 3)
PROVISION = statute.Provision(SECTION, DAY)
HOST = "http://www.legislation.gov.uk"
LEG = "{http://www.legislation.gov.uk/namespaces/legislation}"
META = "{http://www.legislation.gov.uk/namespaces/metadata}"
DC = "{http://purl.org/dc/elements/1.1/}"


def publisher(*, group=None, clause=None, inner=None, edition=DAY):
    version = f"/{edition}" if edition is not None else ""
    node = xml.Element(
        LEG + "Legislation",
        DocumentURI=HOST + ACT + version,
        IdURI=HOST + "/id" + ACT,
        RestrictExtent="E+W+S+N.I.",
    )
    meta = xml.SubElement(node, META + "Metadata")
    xml.SubElement(meta, DC + "identifier").text = HOST + SECTION + version
    part = xml.SubElement(node, LEG + "Part")
    group = xml.SubElement(part, LEG + "P1group", group or {"RestrictExtent": "E+W+S"})
    section = xml.SubElement(
        group,
        LEG + "P1",
        id="section-18",
        IdURI=HOST + "/id" + SECTION,
        DocumentURI=HOST + SECTION + version,
    )
    para = xml.SubElement(section, LEG + "P1para")
    xml.SubElement(para, LEG + "Text").text = "The general provision applies to the reserve."
    children = {
        "id": "section-18-1",
        "IdURI": HOST + "/id" + SECTION + "/1",
        "DocumentURI": HOST + SECTION + "/1" + version,
    }
    children.update(clause or {})
    subsection = xml.SubElement(para, LEG + "P2", children)
    text = xml.SubElement(subsection, LEG + "Text", inner or {})
    text.text = "The authority may remove the entry."
    return node


def read(node, *, provision=PROVISION, territory="E", subparts=()):
    raw = xml.tostring(node, encoding="utf-8")
    return statute.read_provision(
        raw, provision, snapshot_sha256=io._digest(raw), territory=territory, subparts=subparts
    )


def test_scope_is_the_intersection_for_the_exact_provision_and_clause():
    document = publisher(clause={"RestrictExtent": "E+W"}, inner={"RestrictExtent": "E"})
    found = read(document, subparts=("1",))
    assert found.text == "The authority may remove the entry."
    assert found.extent == {"E"}
    assert statute.Provision(SECTION, DAY).url == f"https://{statute._SITE}{SECTION}/{DAY}/data.xml"
    assert read(document, territory="N.I.", subparts=("1",)) is None
    assert read(document, territory="W", subparts=("1",)) is None
    assert read(document, territory="S") is None
    assert read(publisher(), territory="S", subparts=("1",)).extent == {"E", "W", "S"}
    assert read(publisher(), subparts=("2",)) is None


@pytest.mark.parametrize(
    "attributes",
    [
        {"Match": "false"},
        {"Status": "Prospective"},
        {"Status": "Repealed"},
        {"Status": "Discarded"},
        {"AltVersionRefs": "alt-1"},
        {"RestrictStartDate": "2025-02-04"},
        {"RestrictEndDate": "2025-02-03"},
    ],
)
def test_unavailable_ancestry_or_descendant_is_not_quoted(attributes):
    assert read(publisher(group=attributes), subparts=("1",)) is None
    assert read(publisher(inner=attributes), subparts=("1",)) is None


def test_dated_and_current_payloads_cannot_substitute_for_each_other():
    assert read(publisher(group={"RestrictStartDate": DAY.isoformat()})).text
    assert read(publisher(edition=None), provision=statute.Provision(SECTION)).text
    with pytest.raises(ValueError, match="another provision or edition"):
        read(publisher(edition=None))
    with pytest.raises(ValueError, match="another provision or edition"):
        read(publisher(), provision=statute.Provision(SECTION, date(2025, 2, 4)))
    with pytest.raises(ValueError, match="subpart identity"):
        read(publisher(clause={"DocumentURI": HOST + SECTION + "/1"}), subparts=("1",))


def test_rejects_wrong_snapshot_and_conflicting_provision_identity():
    document = publisher()
    raw = xml.tostring(document, encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 pin"):
        statute.read_provision(raw, PROVISION, territory="E", snapshot_sha256="0" * 64)
    section = next(document.iter(LEG + "P1"))
    section.set("IdURI", HOST + "/id" + ACT + "/section/19")
    with pytest.raises(ValueError, match="provision identity does not match"):
        read(document)
    group = next(document.iter(LEG + "P1group"))
    group.append(xml.fromstring(xml.tostring(section)))
    with pytest.raises(ValueError, match="exactly one matching provision"):
        read(document)


COMMENCED = "S. 18 in force at Royal Assent, see s. 27(2)"
PROSPECTIVE = "S. 18 not in force at Royal Assent, see s. 27(3)"


def add_commencement(node, note, *, ref=True, enacted=DAY):
    meta = node.find(META + "Metadata")
    primary = xml.SubElement(meta, META + "PrimaryMetadata")
    xml.SubElement(primary, META + "EnactmentDate", Date=enacted.isoformat())
    notes = xml.SubElement(node, LEG + "Commentaries")
    commentary = xml.SubElement(notes, LEG + "Commentary", Type="I", id="i1")
    xml.SubElement(commentary, LEG + "Para").text = note
    if ref:
        section = next(node.iter(LEG + "P1"))
        xml.SubElement(section, LEG + "CommentaryRef", Ref="i1")
    return node


def commencement(node, *, target=PROVISION, territory="E", **evidence):
    raw = xml.tostring(node, encoding="utf-8")
    return statute.read_section_commencement(
        raw, target, snapshot_sha256=io._digest(raw), territory=territory, **evidence
    )


def test_full_commencement_is_bound_to_an_exact_dated_in_scope_section():
    doc = add_commencement(publisher(), COMMENCED)
    assert commencement(doc) == statute.ProvisionCommencement("yes", COMMENCED)
    assert commencement(doc, territory="N.I.").answer == "abstain"
    with pytest.raises(ValueError, match="another provision or edition"):
        commencement(doc, target=statute.Provision(SECTION, date(2025, 2, 4)))
    with pytest.raises(ValueError, match="dated UK public general Act section"):
        commencement(doc, target=statute.Provision(SECTION))


def test_prospective_scope_can_prove_no_even_with_published_text():
    doc = add_commencement(
        publisher(group={"Status": "Prospective", "Match": "false"}), PROSPECTIVE
    )
    assert read(doc) is None
    assert commencement(doc) == statute.ProvisionCommencement("no", PROSPECTIVE)
    assert commencement(add_commencement(publisher(), PROSPECTIVE)).answer == "abstain"
    descendant_only = add_commencement(publisher(clause={"Status": "Prospective", "Match": "false"}), PROSPECTIVE)
    assert commencement(descendant_only).answer == "abstain"


@pytest.mark.parametrize(
    "note",
    [
        "S. 18(1) in force at Royal Assent, see s. 27(2)",
        "S. 18 in force at Royal Assent for specified purposes, see s. 27(2)",
        "S. 18(2) in force at Royal Assent and s. 18(1) not in force, see s. 27",
        "S. 19 in force at Royal Assent, see s. 27(2)",
    ],
)
def test_partial_or_other_section_notes_cannot_establish_full_commencement(note):
    doc = add_commencement(publisher(), note)
    assert read(doc) is not None
    assert commencement(doc).answer == "abstain"


def test_reference_ambiguity_and_invalid_scope_hold():
    assert commencement(add_commencement(publisher(), COMMENCED, ref=False)).answer == "abstain"
    repeated = add_commencement(publisher(), COMMENCED)
    table = repeated.find(LEG + "Commentaries")
    xml.SubElement(table, LEG + "Commentary", Type="I", id="i1").text = PROSPECTIVE
    assert commencement(repeated).answer == "abstain"
    future = add_commencement(publisher(), COMMENCED, enacted=date(2025, 2, 4))
    assert commencement(future).answer == "abstain"
    concurrent = add_commencement(publisher(group={"AltVersionRefs": "s18-alt"}), COMMENCED)
    assert commencement(concurrent).answer == "abstain"


SI = "/uksi/2025/27"
REG = SI + "/regulation/2"
FULL_TITLE = "Reserve Use Act 2020"
ASSENT = date(2020, 8, 17)


def captured(node, path):
    raw = xml.tostring(node, encoding="utf-8")
    return statute.LegislationCapture("https://www.legislation.gov.uk" + path + "/data.xml", raw, io._digest(raw))


def test_verified_provision_preserves_parent_scope_and_only_qualifies_on_edition_day():
    document = captured(publisher(), PROVISION.version_path)
    rule = statute.read_dated_policy_rule(document, PROVISION, territory="E")
    assert rule.source.text.decode() == (
        "The general provision applies to the reserve.\nThe authority may remove the entry."
    )
    assert document.snapshot_sha256 in rule.source.document_id
    public = {
        "id": "c-" + "1" * 24,
        "question": "Can the authority remove this entry?",
        "scenario": "It is an entry in the reserve.",
        "policy_text": "Reserve rules",
    }
    view, snapshot = records.prepare_dated_policy_case(public, operative_on=DAY, rules=(rule,))
    assert view["policy_text"].endswith(rule.source.text.decode())
    other_territory = statute.read_dated_policy_rule(document, PROVISION, territory="W")
    assert (
        records.prepare_dated_policy_case(public, operative_on=DAY, rules=(other_territory,))[1]
        != snapshot
    )
    assert statute.read_dated_policy_rule(document, PROVISION, territory="N.I.") is None
    with pytest.raises(ValueError, match="outside its effective period"):
        records.prepare_dated_policy_case(public, operative_on=date(2025, 2, 4), rules=(rule,))


def test_dated_policy_rule_requires_exact_publisher_route_and_capture_digest():
    document = captured(publisher(), PROVISION.version_path)
    with pytest.raises(ValueError, match="exact edition"):
        statute.read_dated_policy_rule(document, statute.Provision(SECTION), territory="E")
    with pytest.raises(ValueError, match="another publisher route"):
        statute.read_dated_policy_rule(
            replace(document, url=HOST + SECTION), PROVISION, territory="E"
        )
    with pytest.raises(ValueError, match="SHA-256 pin"):
        statute.read_dated_policy_rule(
            replace(document, snapshot_sha256="0" * 64), PROVISION, territory="E"
        )


def appointed_edition():
    doc = add_commencement(publisher(), PROSPECTIVE, enacted=ASSENT)
    xml.SubElement(doc.find(META + "Metadata"), DC + "title").text = FULL_TITLE
    table = doc.find(LEG + "Commentaries")
    comment = xml.SubElement(table, LEG + "Commentary", Type="I", id="i2")
    para = xml.SubElement(comment, LEG + "Para")
    link = xml.SubElement(para, LEG + "CitationSubRef", URI=HOST + "/id" + SECTION)
    link.text, link.tail = "S. 18", " in force at 3.2.2025 by "
    publication = xml.SubElement(para, LEG + "Citation", id="cite-27", URI=HOST + "/id" + SI)
    publication.text, publication.tail = "S.I. 2025/27", ", "
    operative = xml.SubElement(para, LEG + "CitationSubRef", URI=HOST + "/id" + REG,
                               Operative="true", CitationRef="cite-27")
    operative.text = "reg. 2"
    xml.SubElement(next(doc.iter(LEG + "P1")), LEG + "CommentaryRef", Ref="i2")
    return doc


def regulation(text="The Reserve Use Act 2020 comes into force on 3rd February 2025."):
    root = xml.Element(LEG + "Legislation", DocumentURI=HOST + SI + "/made", IdURI=HOST + "/id" + SI)
    meta = xml.SubElement(root, META + "Metadata")
    xml.SubElement(meta, DC + "identifier").text = HOST + REG + "/made"
    secondary = xml.SubElement(meta, META + "SecondaryMetadata")
    xml.SubElement(secondary, META + "Made", Date="2025-01-31")
    rule = xml.SubElement(root, LEG + "P1", id="regulation-2",
                          DocumentURI=HOST + REG + "/made", IdURI=HOST + "/id" + REG)
    para = xml.SubElement(rule, LEG + "P1para")
    xml.SubElement(para, LEG + "Text").text = text
    return captured(root, REG + "/made")


def test_dated_appointment_reconstructs_and_checks_the_cited_regulation():
    doc = appointed_edition()
    assert commencement(doc).answer == "abstain"
    order = regulation()
    result = commencement(doc, appointed_by=order)
    assert (result.answer, result.instrument_url, result.instrument_day) == ("yes", order.url, DAY)
    wrong_day = regulation("The Reserve Use Act 2020 comes into force on 4th February 2025.")
    assert commencement(doc, appointed_by=wrong_day).answer == "abstain"
    limited = regulation("The Reserve Use Act 2020 comes into force on 3rd February 2025 for specified purposes.")
    assert commencement(doc, appointed_by=limited).answer == "abstain"
    with pytest.raises(ValueError, match="another publisher route"):
        commencement(doc, appointed_by=replace(order, url=order.url.replace("/2/made/", "/3/made/")))


def test_exact_future_edition_and_appointment_settle_earlier_status():
    earlier = date(2025, 2, 2)
    doc = add_commencement(
        publisher(edition=earlier, group={"Match": "false", "RestrictStartDate": DAY.isoformat()}),
        PROSPECTIVE,
        enacted=ASSENT,
    )
    target = statute.Provision(SECTION, earlier)
    order = regulation()
    effective = captured(appointed_edition(), PROVISION.version_path)
    assert commencement(doc, target=target, appointed_by=order).answer == "abstain"
    evidence = {"appointed_by": order, "commencement_edition": effective}
    resolved = commencement(doc, target=target, **evidence)
    assert (resolved.answer, resolved.instrument_day) == ("no", DAY)
    with pytest.raises(ValueError, match="another section or boundary"):
        commencement(doc, target=target, appointed_by=order,
                     commencement_edition=replace(effective, url=effective.url.replace("/18/", "/19/")))


def test_known_partial_commencement_proves_full_section_no_on_assent_day():
    note = "S. 18(1) in force at Royal Assent and s. 18(2) not in force, see s. 27"
    doc = add_commencement(publisher(), note)
    assert commencement(doc).answer == "abstain"
    xml.SubElement(next(doc.iter(LEG + "P1para")), LEG + "P2", id="section-18-2")
    assert commencement(doc) == statute.ProvisionCommencement("no", note)
