from copy import deepcopy

import pytest

from bench.portfolio_occurrence_audit import _rebind
from bench.portfolio_occurrence_binding import (
    BindingError, QuoteRef, SourceCatalogue, assessment_request, proposal_request, select_proposal, validate_grade,
)
from bench.portfolio_question_interpreter import SourceSpan, build_packet


def packet_for(policy):
    inputs = {
        "question": "Can I use this route?",
        "scenario": "I am 20 years old.",
        "policy": policy,
        "supplemental_evidence": [{
            "candidate_id": "supplement",
            "source_url": "https://example.test/policy",
            "source_sha256": "0" * 64,
            "text": "Intro.\nYou can apply.",
            "start": 300,
            "end": 321,
        }],
    }
    baseline = {"aggregate_decision": {"answer": "abstain"}, "selected_response": None,
                "qualified_or_criteria": [{"conditions": ["Existing guidance."]}]}
    packet = build_packet(inputs, baseline)
    return inputs, baseline, packet


def test_unique_exact_quote_preserves_source_offsets_and_multiline_location():
    _, _, packet = packet_for("# Application\n- Verify age.\nThe age requirement is under 25 years old.")
    catalogue = SourceCatalogue(packet)
    primary = packet["primary_source_id"]
    quote = "Verify age.\nThe age requirement"
    span, location = catalogue.bind(QuoteRef(source=primary, quote=quote))
    assert (span.first, span.last) == (2, 3)
    assert location["occurrences"] == [2, 3]
    assert location["headings"] == [1] and location["list_start"] == 2
    assert packet["policy"][location["start"]:location["end"]] == quote
    _, supplement = catalogue.bind(QuoteRef(source="supplement", quote="You can apply."))
    assert supplement["source_start"] == 307
    assert supplement["source_end"] == 321


def test_repeated_or_wrong_occurrences_are_not_silently_rebound():
    _, _, packet = packet_for("You can apply.\nAnother route.\nYou can apply.")
    catalogue = SourceCatalogue(packet)
    primary = packet["primary_source_id"]
    with pytest.raises(BindingError, match="ambiguous quote in source"):
        catalogue.bind(QuoteRef(source=primary, quote="You can apply."))
    _, desired = catalogue.bind(QuoteRef(source=primary, quote="You can apply.", occurrence="u0003"))
    assert desired["occurrences"] == [3]
    with pytest.raises(BindingError, match="quote absent from occurrence"):
        catalogue.bind(QuoteRef(source=primary, quote="You can apply.", occurrence="u0002"))
    with pytest.raises(BindingError, match="quote absent from source"):
        catalogue.bind(QuoteRef(source="supplement", quote="Another route."))
    with pytest.raises(BindingError, match="unknown source"):
        catalogue.bind(QuoteRef(source="invented", quote="You can apply."))


def test_multiple_matches_within_one_unit_require_a_longer_unique_quote():
    _, _, packet = packet_for("You can apply; if you can apply, see the form.")
    catalogue = SourceCatalogue(packet)
    primary = packet["primary_source_id"]
    with pytest.raises(BindingError, match="ambiguous quote in occurrence"):
        catalogue.bind(QuoteRef(source=primary, quote="can apply", occurrence="u0001"))
    _, bound = catalogue.bind(QuoteRef(source=primary, quote="if you can apply", occurrence="u0001"))
    assert bound["start"] == 15


def test_proposal_round_trip_reuses_logic_and_preserves_baseline_on_binding_failure():
    inputs, baseline, packet = packet_for("Route rules.\nPeople under 25 years old can use this route.")
    primary = packet["primary_source_id"]
    wire = proposal_request(inputs, baseline)
    assert "source_catalogue" not in wire["inputs"]
    assert wire["inputs"]["policy"] == inputs["policy"]
    assert wire["inputs"]["supplemental_evidence"] == inputs["supplemental_evidence"]
    assert wire["inputs"]["source_occurrences"][primary][1][0] == "u0002"
    assert wire["schema"]["$defs"]["QuoteRef"]["required"] == ["source", "quote"]
    raw = {
        "target": {"wording": {"quote": inputs["question"]}, "actor": "I", "action": "use", "object": "this route",
                   "applicability": "age requirement", "kind": "eligibility", "negated": False, "ambiguous": False},
        "facts": {"under_age": {"kind": "comparison", "description": "Under 25",
                                "scenario": {"quote": "20 years old"},
                                "threshold": {"source": primary, "quote": "25 years old"},
                                "measure": "number", "operation": "lt", "unit": "years old"}},
        "rules": [{"id": "age", "source": [{"source": primary, "quote": "People under 25 years old can use this route."}],
                   "scope": "target", "binding": "This rule governs use of the asked-about route.",
                   "route": None, "direction": "sufficient", "result": "yes", "applicability": [[]],
                   "requirements": [["under_age"]], "exceptions": []}],
        "exhaustive": None, "unresolved_scope": False,
        "proposed": {"answer": "yes", "support": ["age"], "conditions": [], "replace_quote": None},
    }
    selected = select_proposal(inputs, baseline, raw)
    assert selected["admission"] == "admitted"
    assert selected["arms"]["integrated"]["aggregate_decision"]["answer"] == "yes"
    assert selected["facts"]["under_age"]["threshold"]["occurrences"] == [2]
    assert selected["arms"]["integrated"]["qualified_or_criteria"] == baseline["qualified_or_criteria"]
    invalid = deepcopy(raw)
    invalid["rules"][0]["source"][0]["occurrence"] = "u0001"
    fallback = select_proposal(inputs, baseline, invalid)
    assert fallback["binding_failure"] == "quote_absent_from_occurrence"
    assert all(response == baseline for response in fallback["arms"].values())


def test_assessment_schema_and_grade_share_the_quote_resolver():
    _, _, packet = packet_for("Intro.\nAnyone can apply.")
    primary = packet["primary_source_id"]
    req = assessment_request(packet, {}, {"A": {}})
    assert req["schema"]["properties"]["A"]["properties"]["evidence"]["items"]["$ref"] == "#/$defs/QuoteRef"
    raw = {"adequate": "yes", "supported": "yes", "definitive": "yes", "useful_guidance": "yes",
           "introduced_unsupported": "no", "lost_supported": "no", "reason": "The source expressly allows applying.",
           "evidence": [{"source": primary, "quote": "Anyone can apply."}]}
    assert validate_grade(packet, raw)["evidence"][0]["first"] == 2
    invalid = raw | {"evidence": [{"source": primary, "quote": "Anyone can apply.", "occurrence": "u0001"}]}
    assert validate_grade(packet, invalid) is None


def test_archive_diagnostic_counts_rebindable_citations_without_disambiguating_repeats():
    from collections import Counter

    _, _, packet = packet_for("Same.\nSame.\nUnique.")
    primary = packet["primary_source_id"]
    states = Counter()
    refs = [SourceSpan(source=primary, quote="Same.", first=2), SourceSpan(source=primary, quote="Unique.", first=1)]
    assert _rebind(SourceCatalogue(packet), refs, states) == "all_source_citations_bound_after_repair"
    assert states == {"already_bound": 1, "recovered_by_unique_exact_quote": 1}
    absent_locator = [SourceSpan(source=primary, quote="Same.", first=3)]
    assert _rebind(SourceCatalogue(packet), absent_locator, states) == "source_citations_still_unbound"
    assert states["ambiguous_quote_in_source"] == 1
