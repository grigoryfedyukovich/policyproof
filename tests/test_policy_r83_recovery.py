import pytest

from bench.policy_disagreement.r83_recovery import merge_recovered, recovery_packet, recovery_tasks


def test_targeted_packets_keep_sibling_constraints_and_only_request_the_missing_sentence():
    source = "Members may read. Suspended members may edit."
    admitted = {"status": "interpreted", "readings": [{"reason": "frozen"}]}
    rows = {
        "r6-incident-recovery": {
            "choices": {
                "source:p0001.s01": admitted,
                "source:p0001.s02": {"status": "invalid", "error": "test diagnostic"},
            },
            "missing": {"source:p0001.s02": "invalid"},
        },
    }
    tasks = recovery_tasks(rows)
    assert list(tasks) == ["r6-incident-recovery-p0001-s02"]
    row = rows["r6-incident-recovery"]
    task = next(iter(tasks.values()))
    issued = recovery_packet(source, task, row["choices"])
    assert issued["focus"] == ["source:p0001.s02"]
    assert issued["admitted_readings_for_context"] == {"source:p0001.s01": admitted["readings"]}
    assert issued["original_failure"] == {"status": "invalid", "diagnostic": "test diagnostic"}
    assert (
        merge_recovered(row, {"source:p0001.s02": {"status": "interpreted"}})["source:p0001.s01"]
        is admitted
    )
    with pytest.raises(ValueError, match="admitted sentence"):
        merge_recovered(row, {"source:p0001.s01": {"status": "timeout"}})
