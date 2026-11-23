"""A bounded supplement stays bound to its archive, date and public case."""

from datetime import date, timedelta

import pytest

from bench import answer_specific_cfr_selection as cfr
from bench import answer_specific_experiment_io as io
from bench import answer_specific_prediction_recovery as native
from bench.answer_specific_source_audit import PublicCase, SourceReviewCapture
from tests.test_answer_specific_cfr_table import TABLE
from tests.test_answer_specific_review import cite, proposal
from tests.test_answer_specific_v3_first_attempt import prepare_slot

EDITION = date(2025, 7, 1)
ARCHIVE = """<CFRGRANULE>
<FDSYS><CFRTITLE>36</CFRTITLE><VOL>3</VOL><DATE>2025-07-01</DATE></FDSYS>
<PART><HD>PART 100—Example</HD>
<SECTION><SECTNO>§ 100.1</SECTNO><SUBJECT>Purpose.</SUBJECT><P>These rules govern records.</P></SECTION>
<SECTION><SECTNO>§ 100.2</SECTNO><SUBJECT>Renewal deadline.</SUBJECT><P>Send renewal by Friday.</P></SECTION>
<SECTION><SECTNO>§ 100.3</SECTNO><SUBJECT>Renewal process.</SUBJECT><P>Renewal uses a <E>signed</E> form.</P></SECTION>
<SECTION><SECTNO>§ 100.4</SECTNO><SUBJECT>Renewal notice.</SUBJECT><P>A renewal receipt is sent by post.</P></SECTION>
<SECTION><SECTNO>§ 100.5</SECTNO><SUBJECT>Renewal copy.</SUBJECT><P>Copies are retained after renewal.</P></SECTION>
<SECTION><SECTNO>§ 100.6</SECTNO><SUBJECT>Renewal table.</SUBJECT><P>Renewal follows the table.</P>
<GPOTABLE><ROW><ENT>Exempt items</ENT></ROW></GPOTABLE></SECTION>
<SECTION><SECTNO>§ 100.7</SECTNO><SUBJECT>Records.</SUBJECT><P>Basic inventory record.</P></SECTION>
</PART></CFRGRANULE>""".encode()


def load(raw=ARCHIVE, **kwargs):
    return cfr.read_cfr_part(
        raw, **({"archive_sha256": io._digest(raw), "title": 36, "volume": 3,
                 "part": 100, "edition_on": EDITION} | kwargs)
    )


def public(edition, question="Is Friday the renewal deadline?"):
    return PublicCase(id="c-" + "a" * 24, policy_text=edition.baseline_policy(("100.1",)),
                      question=question, scenario="")


def test_rank_respects_bound_and_contains_only_admitted_rule_bodies():
    edition = load()
    original = public(edition)
    selection = cfr.select_cfr_supplement(
        original, edition, base_sections=("100.1",), operative_on=EDITION
    )
    assert selection.added_sections[0] == "100.2"
    assert len(selection.added_sections) == 3
    assert set(selection.added_sections) <= {"100.2", "100.3", "100.4", "100.5"}
    assert selection.public["question"] == original.question
    assert selection.public["scenario"] == original.scenario
    assert selection.public["policy_text"].startswith(original.policy_text + "\n\n")
    inventory = {section.locator: section.text for section in edition.sections}
    assert [selection.public["policy_text"][start:end] for start, end in selection.added_body_spans] == [
        inventory[locator] for locator in selection.added_sections
    ]
    with pytest.raises(ValueError, match="unavailable"):
        edition.baseline_policy(("100.6",))


def test_replay_binds_archive_even_when_section_text_matches():
    edition = load()
    original = public(edition)
    opts = {"base_sections": ("100.1",), "operative_on": EDITION}
    first = cfr.select_cfr_supplement(original, edition, **opts)
    assert first == cfr.select_cfr_supplement(original, load(), **opts)
    other = cfr.select_cfr_supplement(original, load(ARCHIVE + b"\n"), **opts)
    assert other.public == first.public
    assert other.source_snapshot_sha256 != first.source_snapshot_sha256


def test_no_lexical_candidate_preserves_exact_public_inputs():
    edition = load()
    original = public(edition, "Quokka?")
    result = cfr.select_cfr_supplement(
        original, edition, base_sections=("100.1",), operative_on=EDITION
    )
    assert result.added_sections == () and result.added_body_spans == ()
    assert result.public == original.model_dump()


def test_wrong_edition_or_base_text_cannot_be_selected():
    edition = load()
    original = public(edition)
    with pytest.raises(ValueError, match="edition date"):
        cfr.select_cfr_supplement(original, edition, base_sections=("100.1",),
                                  operative_on=EDITION + timedelta(days=1))
    with pytest.raises(ValueError, match="baseline policy"):
        cfr.select_cfr_supplement(original.model_copy(update={"policy_text": "edited rules"}),
                                  edition, base_sections=("100.1",), operative_on=EDITION)
    with pytest.raises(ValueError, match="unique"):
        edition.baseline_policy(("100.1", "100.1"))


@pytest.mark.parametrize("metadata", [{"title": 28}, {"volume": 2}, {"part": 10},
                                      {"edition_on": date(2024, 7, 1)}])
def test_registered_archive_identity_is_checked(metadata):
    with pytest.raises(ValueError, match="registered part edition"):
        load(**metadata)


def test_archive_hash_and_section_identity_are_checked():
    with pytest.raises(ValueError, match="SHA-256"):
        load(archive_sha256="0" * 64)
    with pytest.raises(ValueError, match="invalid CFR section"):
        load(ARCHIVE.replace(b"100.3", b"101.3"))
    duplicated = load(ARCHIVE.replace(b"100.3", b"100.2"))
    with pytest.raises(ValueError, match="unavailable"):
        duplicated.baseline_policy(("100.2",))


def test_statutory_authority_annotations_do_not_replace_or_exclude_the_rule():
    annotated = ARCHIVE.replace(
        b"<P>Send renewal by Friday.</P>",
        b"<SECAUTH>(Authority: 1 U.S.C. 1)</SECAUTH><P>Send renewal by Friday.</P>"
        b"<PARAUTH>(Authority: 1 U.S.C. 1)</PARAUTH>",
    )
    assert load(annotated).baseline_policy(("100.2",)) == load().baseline_policy(("100.2",))


def test_complete_tables_enter_only_the_opt_in_inventory():
    raw = ARCHIVE.replace(b"<GPOTABLE><ROW><ENT>Exempt items</ENT></ROW></GPOTABLE>", TABLE.encode())
    with pytest.raises(ValueError, match="unavailable"):
        load(raw).baseline_policy(("100.6",))
    edition = load(raw, include_simple_tables=True)
    public_case = public(edition, "Is the renewal table's Alpha format uncompressed?")
    request = cfr.prepare_cfr_clause_review(
        public_case, edition, base_sections=("100.1",), operative_on=EDITION
    )
    assert "complete labelled table row" in request["prompt"]
    title = {"locator": "100.6", "paragraph": "Table title: Required formats"}
    with pytest.raises(ValueError, match="exact operative paragraph"):
        cfr.validate_clause_reply(request, io._canonical({"selections": [title]}))
    entry = {**title, "paragraph": "Table row: Format: Alpha | Compression: None"}
    assert cfr.validate_clause_reply(request, io._canonical({"selections": [entry]})) == ("100.6",)
    broken = raw.replace(b"Lossless only", b"")
    with pytest.raises(ValueError, match="unavailable"):
        load(broken, include_simple_tables=True).baseline_policy(("100.6",))


def test_flush_paragraph_requires_opt_in_and_preserves_order():
    raw = ARCHIVE.replace(
        b"<P>Send renewal by Friday.</P>",
        b"<P>Send renewal by Friday.</P><FP>Allow extensions on <E>Monday</E>.</FP>"
        b"<P>Use the prescribed form.</P>",
    )
    with pytest.raises(ValueError, match="unavailable"):
        load(raw).baseline_policy(("100.2",))
    policy = load(raw, include_flush_paragraphs=True).baseline_policy(("100.2",))
    assert policy.endswith("Send renewal by Friday.\nAllow extensions on Monday.\nUse the prescribed form.")


def test_table_evidence_allows_full_row_in_context_but_excludes_titles():
    title = "Table title: Required formats"
    row = "Table row: Format: Alpha | Compression: None"
    policy = f"§ 100.6\nFormats.\n{title}\n{row}\nSeparate section"
    body = policy.index(title)
    end = policy.index("\nSeparate section")
    span = (0, end)
    assert not cfr._cites_section_rule(policy, span, (body, body + len(title)))
    assert cfr._cites_section_rule(policy, span, (body, end))
    assert not cfr._cites_section_rule(policy, span, (body, len(policy)))


def test_unexpected_section_heading_order_stays_out_of_the_inventory():
    reordered = ARCHIVE.replace(
        b"<SUBJECT>Renewal deadline.</SUBJECT><P>Send renewal by Friday.</P>",
        b"<P>Send renewal by Friday.</P><SUBJECT>Renewal deadline.</SUBJECT>",
    )
    with pytest.raises(ValueError, match="unavailable"):
        load(reordered).baseline_policy(("100.2",))


def test_widened_review_admits_only_captured_exact_source():
    edition = load()
    baseline = public(edition)
    opts = {"base_sections": ("100.1",), "operative_on": EDITION}
    request = cfr.prepare_cfr_clause_review(baseline, edition, **opts)
    assert request is not None
    assert len(request["candidates"]) == 4
    # The fourth section is beyond the original lexical admission limit.
    candidate = request["candidates"][-1]
    paragraph = candidate["text"].splitlines()[-1]
    selection = {"locator": candidate["locator"], "paragraph": paragraph}
    packet = io._canonical(request)
    reply = io._canonical({"selections": [selection]})
    receipt = io._capture_receipt(io._digest(packet), reply)
    supplement = cfr.apply_cfr_clause_review(
        baseline, edition, **opts, request_bytes=packet, reply_bytes=reply, receipt=receipt
    )
    assert supplement.added_sections == (candidate["locator"],)
    assert supplement.public["policy_text"].endswith(candidate["text"])
    compact = cfr.prepare_compact_supplement_prediction(supplement)
    assert compact["compact_citations"] and compact["public"] == supplement.public
    with pytest.raises(ValueError, match="different case or archive"):
        cfr.apply_cfr_clause_review(
            public(edition, "Did records exist?"), edition, **opts,
            request_bytes=packet, reply_bytes=reply, receipt=receipt,
        )
    with pytest.raises(ValueError, match="exact operative paragraph"):
        cfr.validate_clause_reply(request, io._canonical({"selections": [selection, selection]}))
    with pytest.raises(ValueError, match="exact operative paragraph"):
        cfr.validate_clause_reply(request, io._canonical({"selections": [selection | {"paragraph": paragraph[:-1]}]}))
    with pytest.raises(ValueError, match="exact operative paragraph"):
        cfr.validate_clause_reply(request, io._canonical({"selections": [selection | {"locator": "100.6"}]}))
    assert cfr.validate_clause_reply(request, b'{"selections":[]}') == ()


def test_native_clause_review_captures_and_replays_first_reply(tmp_path):
    edition = load()
    request = cfr.prepare_cfr_clause_review(
        public(edition), edition, base_sections=("100.1",), operative_on=EDITION
    )
    reply = b'{"selections":[{"locator":"100.2","paragraph":"Send renewal by Friday."}]}'
    args, argv = prepare_slot(tmp_path, "1", request, reply)
    job = native.PredictionJob(*args)
    options = dict(argv=argv, cwd=tmp_path, timeout_seconds=10, stage="cfr-clause-review")
    first = native.resume_first_attempt_batch([job], **options)
    assert first["slots"][job.original.name]["status"] == "completed"
    assert native.resume_first_attempt_batch([job], **options) == first
    assert (job.original / "response.json").read_bytes() == reply


def capture(request, reply):
    packet, raw = io._canonical(request), io._canonical(reply)
    return SourceReviewCapture(packet, raw, io._capture_receipt(io._digest(packet), raw))


@pytest.fixture
def routed_case():
    edition = load()
    baseline = public(edition).model_copy(update={"scenario": "The renewal date is Friday."})
    options = {"base_sections": ("100.1",), "operative_on": EDITION}
    lexical = cfr.select_cfr_supplement(baseline, edition, **options)
    return baseline, edition, options, cfr.prepare_compact_supplement_prediction(lexical)


def first_reply(request, gaps, *, mode="obligation", answer="abstain"):
    body = proposal(request, answer=answer)
    body["interpretation"]["mode"] = mode
    body["uncertainties"] = [{"kind": kind, "description": "An operative premise is missing.",
                              "evidence_ids": [cite(request, "question")]} for kind in gaps]
    return capture(request, body)


@pytest.mark.parametrize(("gaps", "mode", "answer", "reason"), [
    (["missing_source"], "obligation", "abstain", "missing_rule_with_candidates"),
    (["missing_source", "missing_fact"], "obligation", "abstain", "missing_case_fact"),
    (["missing_source"], "fact", "abstain", "outside_rule_lookup"),
    (["missing_source", "target_meaning"], "obligation", "abstain", "rule_gap_unqualified"),
    ([], "obligation", "yes", "first_binary"),
])
def test_fallback_routes_only_novel_rule_gaps(routed_case, gaps, mode, answer, reason):
    baseline, edition, options, request = routed_case
    first = first_reply(request, gaps, mode=mode, answer=answer)
    route = cfr.route_cfr_fallback(baseline, edition, first, **options)
    assert (route.answer, route.reason) == (answer, reason)
    assert (route.request is not None) == (reason == "missing_rule_with_candidates")
    failed = cfr.route_cfr_fallback(baseline, edition, None, **options)
    assert (failed.answer, failed.reason, failed.request) == ("failure", "first_prediction_failed", None)


def test_no_new_candidate_and_foreign_first_reply_are_rejected(routed_case):
    _, edition, options, request = routed_case
    baseline = public(edition, "What records govern inventory?").model_copy(update={"scenario": "Inventory."})
    narrow = cfr.prepare_compact_supplement_prediction(
        cfr.select_cfr_supplement(baseline, edition, **options)
    )
    first = first_reply(narrow, ["missing_source"])
    assert cfr.route_cfr_fallback(baseline, edition, first, **options).reason == "no_additional_candidates"
    with pytest.raises(ValueError, match="different CFR packet"):
        cfr.route_cfr_fallback(baseline, edition, first_reply(request, ["missing_source"]), **options)


def test_routed_prediction_requires_newly_admitted_decisive_rule(routed_case):
    baseline, edition, options, request = routed_case
    first = first_reply(request, ["missing_source"])
    route = cfr.route_cfr_fallback(baseline, edition, first, **options)
    old = cfr.select_cfr_supplement(baseline, edition, **options).added_sections

    def select(candidate):
        return capture(route.request, {"selections": [
            {"locator": candidate["locator"], "paragraph": candidate["text"].splitlines()[-1]}
        ]})

    already_seen = select(next(item for item in route.request["candidates"] if item["locator"] in old))
    assert cfr.prepare_routed_cfr_prediction(baseline, edition, first, already_seen, **options) is None
    new = select(next(item for item in route.request["candidates"] if item["locator"] not in old))
    selected = cfr.prepare_routed_cfr_prediction(baseline, edition, first, new, **options)
    req = cfr.prepare_compact_supplement_prediction(selected)
    body = proposal(req)
    start, end = selected.added_body_spans[0]
    unsupported = cfr.resolve_routed_cfr_prediction(
        baseline, edition, first, new, capture(req, body), **options
    )
    assert (unsupported.answer, unsupported.reason) == ("abstain", "new_rule_support_unverified")
    body["grounds"][0]["evidence_ids"] = [
        row["citation_id"] for row in req["citation_catalog"]
        if row["source"] == "policy_text" and start <= row["start"] < row["end"] <= end
    ]
    supported = cfr.resolve_routed_cfr_prediction(
        baseline, edition, first, new, capture(req, body), **options
    )
    assert (supported.answer, supported.reason) == ("yes", "new_rule_cited")
    # The section subject is in the archived text, but establishes no rule.
    subject = selected.public["policy_text"][start:end].splitlines()[1]
    body["grounds"][0]["evidence_ids"] = [
        row["citation_id"] for row in req["citation_catalog"]
        if row["source"] == "policy_text" and row["quote"] == subject
    ]
    heading_only = cfr.resolve_routed_cfr_prediction(
        baseline, edition, first, new, capture(req, body), **options
    )
    assert (heading_only.answer, heading_only.reason) == ("abstain", "new_rule_support_unverified")


def test_captured_gap_adds_candidate_without_changing_review_input_case(routed_case):
    baseline, edition, options, request = routed_case
    first = first_reply(request, ["missing_source"])
    reply = cfr.qa._strict(first.raw_reply)
    reply["uncertainties"][0]["description"] = "Inventory."
    first = capture(request, reply)
    old = cfr.route_cfr_fallback(baseline, edition, first, retrieval="question", **options)
    new = cfr.route_cfr_fallback(baseline, edition, first, **options)
    old_ids = [item["locator"] for item in old.request["candidates"]]
    new_ids = [item["locator"] for item in new.request["candidates"]]
    assert new_ids[:2] == [old_ids[0], "100.7"]
    assert "100.7" not in old_ids
    assert len(new_ids) <= cfr.MAX_REVIEW_SECTIONS
    assert new.request["public"] == old.request["public"] == baseline.model_dump()
    assert "Inventory." not in io._canonical(new.request).decode()


def test_heading_candidate_requires_two_contiguous_novel_phrase_matches():
    raw = ARCHIVE.replace(b"Renewal copy.", b"Using sick leave during annual leave.")
    edition = load(raw)
    question = "Can I use sick leave during annual leave?"
    candidate = cfr._heading_candidate(question, "", edition, {"100.1"})
    assert tuple(section.locator for section in candidate) == ("100.5",)
    assert cfr._heading_candidate(question, "", edition, {"100.1", "100.5"}) == ()
    assert cfr._heading_candidate("Can I use sick days?", "", edition, {"100.1"}) == ()
