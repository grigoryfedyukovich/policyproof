import hashlib

import pytest

from bench.roadmap_acquisition import (
    DEFAULT_CANDIDATE_LIMIT,
    MAX_SPAN_CHARS,
    SOURCE_LIMIT,
    ArchiveIndex,
    select_candidates,
)

ORIGINAL = "https://www.gov.uk/original"
FIRST = "https://www.gov.uk/first"
SECOND = "https://www.gov.uk/second"


def test_lookup_excludes_original_policy_and_verifies_verbatim_provenance():
    original_text = "£35 childcare allowances for apprentices in England."
    sources = {
        ORIGINAL: original_text,
        "https://www.gov.uk/reprinted": original_text,
        FIRST: "   " + ("general guidance " * 140) + "\n\nApprentices receive childcare support.",
        SECOND: "Their employer might offer childcare vouchers.",
        "https://www.gov.uk/unrelated": "Road closures and parking access.",
    }
    ranked = ArchiveIndex(sources).rank(
        "Can I receive childcare support?",
        "I am an apprentice.",
        "http://gov.uk/original/?print=1#details",
    )

    assert [candidate.source_url for candidate in ranked] == [FIRST, SECOND]
    assert ranked[0].start > 0
    assert "Apprentices receive childcare support." in ranked[0].text
    for candidate in ranked:
        text = sources[candidate.source_url]
        assert candidate.text == text[candidate.start : candidate.end]
        assert candidate.source_sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()
        assert 0 < len(candidate.text) <= MAX_SPAN_CHARS


def test_archive_rank_is_stable_and_capped():
    sources = {
        f"https://www.gov.uk/source-{number}": f"Childcare support is available under scheme {number}."
        for number in range(10)
    }
    forward = ArchiveIndex(sources)
    reversed_index = ArchiveIndex(dict(reversed(list(sources.items()))))
    ranked = forward.rank("Is there childcare support?", "", ORIGINAL)

    assert len(ranked) == DEFAULT_CANDIDATE_LIMIT
    assert [candidate.source_url for candidate in ranked] == sorted(sources)[: len(ranked)]
    assert ranked == reversed_index.rank("Is there childcare support?", "", ORIGINAL)
    assert forward.manifest_sha256 == reversed_index.manifest_sha256
    assert (
        forward.manifest_sha256 != ArchiveIndex({**sources, FIRST: "New policy."}).manifest_sha256
    )
    assert forward.rank("Is there childcare support?", "", ORIGINAL, limit=0) == ()
    assert forward.rank("Can I obtain a passport?", "", ORIGINAL) == ()


def test_question_terms_outweigh_scenario_terms_and_chunking_handles_gaps():
    sources = {
        FIRST: "permanent " + " " * MAX_SPAN_CHARS + "immigration",
        SECOND: "Permanent gardens in our neighborhood.",
    }
    ranked = ArchiveIndex(sources).rank("Immigration?", "Permanent gardens.", ORIGINAL)

    assert [candidate.source_url for candidate in ranked] == [FIRST, SECOND]
    assert ranked[0].text == "immigration"


def test_acquisition_selection_checks_exact_ids_and_allows_zero_sources():
    ranked = ArchiveIndex({FIRST: "Childcare benefits", SECOND: "Childcare regulations"}).rank(
        "Childcare", "", ORIGINAL
    )
    ids = [candidate.candidate_id for candidate in ranked]

    assert select_candidates(ranked, []) == ()
    assert select_candidates(ranked, [ids[1]]) == (ranked[1],)
    assert select_candidates(ranked, ids[::-1]) == ranked[:SOURCE_LIMIT]
    with pytest.raises(ValueError, match="at most"):
        select_candidates(ranked, [*ids, "unknown"])
    with pytest.raises(ValueError, match="distinct"):
        select_candidates(ranked, [ids[0], ids[0]])
    with pytest.raises(ValueError, match="exactly"):
        select_candidates(ranked, [ids[0].upper()])
    with pytest.raises(ValueError, match="sequence"):
        select_candidates(ranked, ids[0])
    with pytest.raises(ValueError, match="strings"):
        select_candidates(ranked, [None])
