import pytest

from bench.policy_disagreement import r83e_trial as reader
from bench.policy_disagreement.r83e_design import replay
from bench.policy_disagreement.study import stable


def test_blind_packet_contains_all_facts_and_no_case_or_receipt_metadata():
    facts = {
        "edit": False,
        "member": True,
        "owner": False,
        "restricted": True,
        "suspended": False,
        "approved": True,
    }
    body = reader.packet("Members may read.", facts)
    assert set(body) == {"policy", "request", "instructions", "question"}
    assert len(body["request"]) == 6
    assert body["request"]["action"] == "read"
    assert (
        reader.decode(stable({"verdict": "allow", "support": "Members may read."}))["status"]
        == "accepted"
    )
    assert (
        reader.decode(stable({"verdict": "abstain", "support": "The permission is unclear."}))[
            "status"
        ]
        == "abstain"
    )
    with pytest.raises(ValueError):
        reader.decode(stable({"verdict": "allow", "support": "Members may read.", "id": "example"}))


@pytest.mark.parametrize("status", ("timeout", "invalid", "abstain"))
def test_missing_or_unusable_second_reply_discards_partial_progress(status):
    tree = {"profile_index": 0, "deny": {}, "allow": {"profile_index": 1, "deny": {}, "allow": {}}}
    incumbent, alternative = "0" * 64, "1" * 64
    rows = {"first": {"status": "accepted", "verdict": "allow"}, "second": {"status": status}}
    chosen = replay(
        tree,
        [incumbent, alternative],
        incumbent,
        reader.reader_reply({"0": "first", "1": "second"}, rows),
    )
    assert [event["row"] for event in chosen["observations"]] == [0, 1]
    assert chosen["status"] == status
    assert chosen["vector"] == incumbent
