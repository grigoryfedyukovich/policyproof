from bench.policy_disagreement import r89_request_replay as replay

DENY = "0" * replay.PROFILE_COUNT


def test_distinguishes_candidate_conflict_from_reader_disagreement():
    first = "01" + DENY[2:]
    second = "11" + DENY[2:]
    readings = {
        "r1": {"vector": first, "unresolved": {}},
        "r2": {"vector": second, "unresolved": {}},
    }
    result = replay.local_decisions(DENY, readings)
    ambiguous, conflict, supported = result["profiles"][:3]
    assert ambiguous["local"] == "reader_disagreement"
    assert ambiguous["permit_readings"] == ["r2"]
    assert ambiguous["deny_readings"] == ["r1"]
    assert conflict["local"] == "candidate_conflict"
    assert conflict["contradicting_readings"] == ["r1", "r2"]
    assert supported["local"] == "agrees_with_retained_readings"
    assert replay.observed_disputes(DENY, readings) == [0, 1]


def test_missing_reader_holds_even_unanimous_profiles():
    readings = {"present": {"vector": DENY, "unresolved": {}}}
    result = replay.local_decisions(DENY, readings, incomplete=("reviewer-2",))
    assert replay.observed_disputes(DENY, readings) == []
    assert {row["local"] for row in result["profiles"]} == {"incomplete_evidence"}


def test_incomplete_reading_preserves_disputes_without_supporting_release():
    readings = {"unresolved": {"vector": "?1" + DENY[2:], "unresolved": {"s1": "unclear"}}}
    result = replay.local_decisions(DENY, readings)
    assert result["incomplete"] == ["unresolved_reading"]
    assert replay.observed_disputes(DENY, readings) == [1]
    assert result["profiles"][0]["deny_readings"] == []
    assert result["profiles"][1]["permit_readings"] == ["unresolved"]
    assert {row["local"] for row in result["profiles"]} == {"incomplete_evidence"}
