import pytest

from bench.policy_disagreement import r84_core, r84_panel, r84_run
from bench.policy_disagreement.r84_score import paired_interval
from bench.policy_disagreement.study import read, write
from bench.policy_disagreement.witness import cedar_domain


def test_six_narratives_include_definite_and_open_partial_requests_outside_questions():
    domain = cedar_domain()
    vector = "".join("1" if r["member"] and not r["restricted"] else "0" for r in domain.rows)
    source = "Only members reading unrestricted files have permission."
    permitted, reserved, cases = r84_panel.sample_panel(source, vector, domain)
    assert len(permitted) == 16 and len(reserved) == 48
    assert len(set(permitted) & set(reserved)) == 0
    completions = [row["completions"] for row in cases.values()]
    assert sorted(map(len, completions)) == [1, 1, 1, 1, 2, 2]
    assert all(not set(permitted) & set(group) for group in completions)
    assert sorted(len({vector[i] for i in group}) for group in completions if len(group) == 2) == [
        1,
        2,
    ]


def test_independent_family_interval_and_retry_boundary():
    report = paired_interval([0, 0, 0, 48], 48, "fixture")
    assert report["mean"] == 0.25
    assert (report["wins"], report["ties"], report["losses"]) == (1, 3, 0)
    retry = {"status": "accepted", "facts": {"member": False}}
    assert r84_core.retry_result({"status": "timeout"}, retry) is retry
    with pytest.raises(ValueError, match="overwrite"):
        r84_core.retry_result({"status": "accepted", "facts": {"member": True}}, retry)


def test_failed_clause_recovers_then_selection_seals_before_narrative_access(monkeypatch, tmp_path):
    source = "A member may read. Deny by default."
    key = "fixture"
    sources = {
        key: {"source": source, "seed": r84_core.source_seed(source), "permitted": list(range(16))}
    }
    requests = {key: {"request-01": "Rae is a member. The action is unspecified."}}
    stages = []
    monkeypatch.setattr(r84_run, "registered", lambda _: {"panel": str(tmp_path)})

    def panel(_, *, narratives=False):
        if narratives:
            assert (tmp_path / "policy-lock.json").is_file()
            return sources, requests
        return (sources,)

    monkeypatch.setattr(r84_panel, "read_panel", panel)

    def dispatch(root, stage, packets, workers, parents=()):
        stages.append(stage)
        receipts = {}
        for item in packets:
            if stage == "clauses":
                receipts[item] = {"status": "timeout"}
            elif stage == "sentence-recovery":
                receipts[item] = {
                    "status": "accepted",
                    "choices": {
                        "source:p0001.s01": {
                            "status": "interpreted",
                            "readings": [
                                {
                                    "reason": "Fixture.",
                                    "rules": [
                                        {
                                            "effect": "permit",
                                            "when": {
                                                "action": "read",
                                                "groups": [{"member": True}],
                                            },
                                        }
                                    ],
                                }
                            ],
                        }
                    },
                }
            elif stage in ("mapping", "direct"):
                receipts[item] = {"status": "abstain"}
            else:
                receipts[item] = {"status": "accepted"}
        phase = r84_run.phase_receipt(root, stage)
        phase.parent.mkdir(parents=True)
        write(phase, {"slots": receipts})
        return receipts

    monkeypatch.setattr(r84_run, "dispatch", dispatch)
    r84_run.author(tmp_path, 1)
    r84_run.select(tmp_path, 1)
    r84_run.narratives(tmp_path, 1)
    assert stages.index("questions") < stages.index("mapping")
    policies = read(tmp_path / "policies.json")[key]
    assert policies["special"]["vector"] == policies["no_questions"]["vector"]
    assert policies["special"]["observations"] == []
