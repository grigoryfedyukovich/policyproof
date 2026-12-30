from bench.policy_disagreement.r89_narrative_transfer import decide
from bench.policy_disagreement.witness import cedar_domain


def test_partial_request_falls_back_when_any_completion_is_withheld():
    domain = cedar_domain()
    complete = "0" * 32 + "1" * 32
    partial = "?" + complete[1:]
    result = decide(
        {"status": "accepted", "facts": {}},
        {"status": "accepted", "verdict": "no"},
        {"whole": complete, "local": partial},
        domain,
    )
    assert result["arms"]["whole"]["verdict"] == "open"
    assert result["arms"]["whole"]["provenance"] == "formal"
    assert result["arms"]["local"]["verdict"] == "no"
    assert result["arms"]["local"]["provenance"] == "direct"
    assert result["arms"]["local"]["withheld"] == [0]


def test_missing_mapping_preserves_the_frozen_direct_open_verdict():
    result = decide(
        {"status": "invalid"},
        {"status": "accepted", "verdict": "open"},
        {"local": "0" * 64},
        cedar_domain(),
    )
    assert result["arms"]["local"]["verdict"] == "open"
    assert result["arms"]["local"]["formal"] == "unanswered"
