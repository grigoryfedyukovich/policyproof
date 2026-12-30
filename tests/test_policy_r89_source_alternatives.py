import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as alternatives

SOURCE = (
    "Members may edit restricted documents. "
    "Owners may edit restricted documents through a separate grant. "
    "Suspension disables the restricted editing grant. "
    "Approval lifts the suspension denial."
)


def fixture():
    member, owner, suspension, approval = reader.sentence_inventory(SOURCE)
    return {
        "grants": [
            {
                "key": key,
                "when": {
                    "action": "edit",
                    "terms": {key: True, "restricted": True},
                    "sentence_ids": [sentence],
                },
            }
            for key, sentence in (("member", member), ("owner", owner))
        ],
        "barriers": [
            {
                "key": "suspension",
                "when": {
                    "action": "edit",
                    "terms": {"suspended": True},
                    "sentence_ids": [suspension],
                },
                "scope": {"kind": "reference", "reference": "grant"},
            }
        ],
        "waivers": [
            {
                "when": {"action": "edit", "terms": {"approved": True}, "sentence_ids": [approval]},
                "reference": "denial",
            }
        ],
        "references": {
            "grant": {"kind": "grant", "sentence_ids": [suspension]},
            "denial": {"kind": "barrier", "sentence_ids": [approval]},
        },
    }


def enumerate_fixture(frame, limit=alternatives.MAX_ASSIGNMENTS):
    return alternatives.enumerate_readings(
        SOURCE, alternatives.SourceFrame.model_validate(frame), limit=limit
    )


def test_keeps_global_and_local_interpretations_and_deduplicates_by_decision():
    result = enumerate_fixture(fixture())
    assert result["status"] == "complete"
    assert result["searched"] == 4
    assert len(result["alternatives"]) == 3
    equivalent = next(row for row in result["alternatives"].values() if len(row["readings"]) > 1)
    assert [row["bindings"]["grant"] for row in equivalent["readings"]] == [
        None,
        ("member", "owner"),
    ]
    assert all(row["bindings"]["denial"] == ("suspension",) for row in equivalent["readings"])


def test_disjoint_waiver_is_excluded_without_treating_it_as_a_grant():
    frame = fixture()
    frame["waivers"][0]["when"]["action"] = "read"
    result = enumerate_fixture(frame)
    assert result["status"] == "empty" and not result["alternatives"]
    assert len(result["incompatible_assignments"]) == 4
    assert all(
        row["reasons"][0]["target"] == "suspension" for row in result["incompatible_assignments"]
    )


def test_missing_source_and_search_limit_are_explicit():
    full = fixture()
    limited = enumerate_fixture(full, limit=3)
    assert limited["status"] == "truncated"
    assert limited["searched"] == 3
    assert enumerate_fixture(full, limit=4)["status"] == "complete"
    full["waivers"] = []
    del full["references"]["denial"]
    incomplete = enumerate_fixture(full)
    assert incomplete["status"] == "incomplete"
    assert incomplete["missing_sentences"] == [list(reader.sentence_inventory(SOURCE))[-1]]


def test_honors_cited_exclusions_and_validates_reference_kind():
    frame = fixture()
    scope = frame["references"]["grant"]
    proof = {"sentence_ids": scope["sentence_ids"], "reason": "The phrase names one grant."}
    scope["single_target"] = proof
    scope["excludes"] = {alternatives.GLOBAL: proof}
    result = enumerate_fixture(frame)
    assert result["searched"] == 2
    assert result["exclusions"]["grant"][alternatives.GLOBAL]["kind"] == "source"
    frame["waivers"][0]["reference"] = "grant"
    with pytest.raises(ValueError, match="unused or used for different target types"):
        enumerate_fixture(frame)
