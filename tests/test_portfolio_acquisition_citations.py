import json

import pytest

from bench.portfolio_acquisition_citations import audit_acquisition_citations, write_acquisition_citations
from bench.roadmap_full_inputs import digest


@pytest.fixture
def saved_receipt(tmp_path):
    primary = "https://www.gov.uk/original"
    supplemental = "https://www.gov.uk/companion"
    document = "Context.\nReview deadline.\nRelated guidance."
    quote = "Review deadline."
    start = document.index(quote)
    sources = {primary: "Original policy.", supplemental: document}
    evidence = [{"candidate_id": "arc-span", "source_url": supplemental, "source_sha256": digest(document.encode()),
                 "text": quote, "start": start, "end": start + len(quote)},
                {"candidate_id": "archive-text", "source_url": supplemental,
                 "source_sha256": digest(document.encode()), "text": "Related guidance."}]
    views = {"B": {"case": {"question": "Can I request a review?", "scenario": "", "url": primary,
                           "evidence": evidence}}}
    path = tmp_path / "receipts.json"
    original = write_acquisition_citations(path, sources, views)
    return path, original, sources, views


def test_audit_reads_saved_receipt_and_confirms_recorded_rejection(saved_receipt):
    path, _, sources, views = saved_receipt
    original_bytes = path.read_bytes()
    result = audit_acquisition_citations(path, sources, views)
    assert result["receipts_sha256"] == digest(original_bytes)
    assert result["arms"] == {"B": {"packets": 1, "excerpts": 2, "verified_citations": 1,
                                    "recorded_rejections": 1, "rejected/source_offsets_unavailable": 1}}
    assert path.read_bytes() == original_bytes


def test_audit_rejects_duplicate_json_keys(saved_receipt):
    path, _, sources, views = saved_receipt
    raw = path.read_bytes()
    path.write_bytes(b'{"arms":{},' + raw[1:])
    with pytest.raises(ValueError, match="duplicate JSON key"):
        audit_acquisition_citations(path, sources, views)


@pytest.mark.parametrize(("change", "message"), [
    ("packet", "does not match its pinned packet"),
    ("primary_source", "does not match its pinned packet"),
    ("supplemental_source", "invalid source excerpt"),
    ("missing_packet", "packet enrollment differs"),
    ("swapped_receipts", "out of order"),
    ("wrong_occurrence", "saved occurrence does not bind"),
    ("missing_occurrence", "complete occurrence reference"),
    ("fabricated_rejection", "rejection does not reproduce"),
])
def test_audit_rejects_altered_packets_or_references(saved_receipt, change, message):
    path, receipt, sources, views = saved_receipt
    packet = views["B"]["case"]
    entries = receipt["arms"]["B"]["case"]["citations"]
    if change == "packet":
        packet["question"] = "Can I appeal?"
    elif change == "primary_source":
        sources[packet["url"]] += " Changed."
    elif change == "supplemental_source":
        sources[packet["evidence"][0]["source_url"]] += " Changed."
    elif change == "missing_packet":
        receipt["arms"]["B"].clear()
    elif change == "swapped_receipts":
        entries.reverse()
    elif change == "wrong_occurrence":
        entries[0]["reference"]["occurrence"] = "u0002"
    elif change == "missing_occurrence":
        del entries[0]["reference"]["occurrence"]
    else:
        entries[0] = {"candidate_id": "arc-span", "status": "rejected", "reason": "invalid_selection"}
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match=message):
        audit_acquisition_citations(path, sources, views)
