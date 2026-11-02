import hashlib
import json
import sys
import zipfile
from pathlib import Path

import pytest
from app.translation.decision import PublicInput, fingerprint
from app.translation.proof_refinement import apply_updates, grounding_diagnostics, result_for

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import proof_refinement_measurement as w
import solver_first_progress as progress


def ref(s):
    return {"op": "ref", "symbol_id": s}


def candidate():
    return {
        "candidate_id": "source",
        "formula": {
            "declarations": [
                {
                    "symbol_id": "employee",
                    "sort": "Bool",
                    "role": "fact",
                    "description": "Is employed",
                },
                {
                    "symbol_id": "right",
                    "sort": "Bool",
                    "role": "decision",
                    "description": "Has permission",
                },
                {
                    "symbol_id": "story",
                    "sort": "Bool",
                    "role": "fact",
                    "description": "A sentence was reported",
                },
            ],
            "rules": [
                {
                    "rule_id": "grant",
                    "assertion": {
                        "op": "implies",
                        "antecedent": ref("employee"),
                        "consequent": ref("right"),
                    },
                }
            ],
            "premise": ref("story"),
            "query": ref("right"),
            "outputs": ["right"],
        },
        "active": True,
    }


def public():
    return PublicInput(
        policy_text="Employees may act.", question="May I act?", scenario="I am employed."
    )


def update(c, **kwargs):
    return {
        "candidate_id": c["candidate_id"],
        "candidate_sha256": fingerprint(c["formula"]),
        "action": "retain",
        "reason": "Ground the actual policy predicate",
        **kwargs,
    }


def reply(pool, updates):
    return {
        "parent_pool_sha256": fingerprint(pool),
        "updates": updates,
        "explanation": "Bounded refinement",
    }


def observation(s="employee"):
    return {
        "assertion": ref(s),
        "evidence": [{"start": 0, "end": 14, "quote": "I am employed."}],
        "interpretation": "The scenario reports employment",
    }


def test_live_cards_expose_narrative_only_grounding():
    d = grounding_diagnostics(candidate()["formula"])
    assert [x["symbol_id"] for x in d["live_input_cards"]] == ["employee"]
    assert d["unused_observation_symbols"] == ["story"]
    assert d["missing_live_input_symbols"] == ["employee"]


def test_ground_same_predicate_reaches_solver_without_rewriting_policy():
    c = candidate()
    pool = [c]
    raw = reply(pool, [update(c, observations=[observation()])])
    new, changes = apply_updates(public(), pool, raw, fingerprint(pool), 2)
    assert changes[0]["applied"]
    assert new[0]["formula"] == pool[0]["formula"] and new[0]["active"] is False
    assert new[1]["formula"]["rules"] == c["formula"]["rules"]
    assert result_for("case", new)["answer"] == "yes"
    assert pool == [c] and c["active"] is True


@pytest.mark.parametrize("symbol", ["story", "right"])
def test_invalid_grounding_runs_sat_but_does_not_replace_old_hypothesis(symbol):
    c = candidate()
    pool = [c]
    raw = reply(pool, [update(c, observations=[observation(symbol)])])
    new, changes = apply_updates(public(), pool, raw, fingerprint(pool), 2)
    assert changes[0]["attempted"]["global"]["finding"] in {"OPEN", "ENTAILED"}
    assert not changes[0]["applied"] and "live input IDs" in changes[0]["error"]
    assert new == pool


def test_reject_requires_specific_source_semantics_not_missing_facts():
    c = candidate()
    pool = [c]
    bad = reply(pool, [update(c, action="reject", reason="Some facts are unknown")])
    new, changes = apply_updates(public(), pool, bad, fingerprint(pool), 2)
    assert new == pool and not changes[0]["applied"]
    good = reply(
        pool,
        [
            update(
                c,
                action="reject",
                defect_kind="query_meaning",
                evidence=[{"source": "question", "start": 0, "end": 10, "quote": "May I act?"}],
            )
        ],
    )
    new, changes = apply_updates(public(), pool, good, fingerprint(pool), 2)
    assert changes[0]["applied"] and new[0]["active"] is False
    assert changes[0]["before"]["global"]["finding"] == "OPEN"


def make_run(tmp_path):
    source = tmp_path / "inputs.json"
    c = candidate()
    source.write_text(
        json.dumps(
            [
                {
                    "id": "case",
                    "policy_text": public().policy_text,
                    "question": public().question,
                    "scenario": public().scenario,
                    "candidates": [c],
                }
            ]
        )
    )
    hist = []
    for n in (0, 1):
        p = tmp_path / ("history" + str(n) + ".json")
        p.write_text(json.dumps({"items": [{"id": "case", "status": "OPEN", "answer": "abstain"}]}))
        hist.append(
            {
                "stage": n,
                "label": "Check " + str(n),
                "new_replies": n,
                "source_path": str(p),
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            }
        )
    hp = tmp_path / "history.json"
    hp.write_text(json.dumps(hist))
    run = tmp_path / "run"
    w.prepare(source, hp, run)
    return run


def filled(pack, path, value, change_guide=False):
    with zipfile.ZipFile(pack) as z:
        m = {n: z.read(n) for n in z.namelist()}
    manifest = json.loads(m["manifest.json"])
    for tid in manifest["tasks"]:
        e = json.loads(m[f"tasks/{tid}/response.json"])
        e.update(
            provider="test fixture", model="test fixture", settings="unavailable", response=value
        )
        m[f"tasks/{tid}/response.json"] = json.dumps(e).encode()
    if change_guide:
        m["TASK_GUIDE.md"] += b"change"
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:
        for n, b in m.items():
            z.writestr(n, b)
    return path


def test_round_freeze_and_first_reply_integrity(tmp_path):
    run = make_run(tmp_path)
    pack = tmp_path / "pack.zip"
    w.export_pack(run, pack)
    s, inputs, pool = w.load(run)
    c = pool["case"][0]
    raw = reply(pool, [update(c, observations=[observation()])])
    returned = filled(pack, tmp_path / "filled.zip", raw)
    assert w.import_pack(run, returned)["recorded_first_replies"] == 1
    r = w.advance(run)
    assert r["answers"] == {"yes": 1} and r["round"] == 2
    before = (run / "stages/stage-2.json").read_bytes()
    assert w.advance(run)["round_completed"] == 2
    assert (run / "stages/stage-2.json").read_bytes() == before
    w.verify(run)
    changed = filled(pack, tmp_path / "changed.zip", reply(pool, [update(c, observations=[])]))
    with pytest.raises(ValueError, match="overwritten"):
        w.import_pack(run, changed)
    # A next round is new requests over the preserved pool, never a refill.
    next_pack = tmp_path / "round3.zip"
    assert w.export_pack(run, next_pack)["round"] == 3


def test_blank_pack_and_whole_intake_preflight(tmp_path):
    run = make_run(tmp_path)
    pack = tmp_path / "pack.zip"
    w.export_pack(run, pack)
    before = (run / "state.json").read_bytes()
    assert w.import_pack(run, pack)["recorded_first_replies"] == 0
    assert (run / "state.json").read_bytes() == before
    bad = filled(pack, tmp_path / "bad.zip", {}, change_guide=True)
    with pytest.raises(ValueError, match="nonresponse"):
        w.import_pack(run, bad)
    assert (run / "state.json").read_bytes() == before
    with pytest.raises(ValueError, match="Every issued"):
        w.advance(run)


def test_corrupt_history_refused_before_annotations(tmp_path):
    run = make_run(tmp_path)
    (run / "history/check-0.json").write_text("{}")
    with pytest.raises(ValueError, match="Historical stage"):
        progress.score_run(run, tmp_path / "must-not-open-annotations.json")


def test_progress_counts_improvements_and_regressions_without_hiding_them():
    def freeze(values):
        return {
            "items": [
                {"id": i, "status": "PROVISIONAL" if a in {"yes", "no"} else "OPEN", "answer": a}
                for i, a in values.items()
            ]
        }

    stages = [
        {
            "stage": 0,
            "label": "First check",
            "sha256": "first",
            "freeze": freeze({"a": "yes", "b": "yes", "c": "abstain", "d": "abstain", "e": "yes"}),
        },
        {
            "stage": 1,
            "label": "Refinement 1",
            "sha256": "second",
            "new_replies": 5,
            "freeze": freeze({"a": "abstain", "b": "abstain", "c": "yes", "d": "yes", "e": "no"}),
        },
    ]
    ann = {
        i: {"answers": [[g, []]]}
        for i, g in {"a": "no", "b": "yes", "c": "yes", "d": "no", "e": "yes"}.items()
    }
    report = progress.measure(stages, ann)
    t = report["stages"][1]["from_previous"]
    assert t["errors_to_abstain"] == 1 and t["abstain_to_correct"] == 1
    assert (
        t["correct_to_abstain"] == 1 and t["correct_to_wrong"] == 1 and t["abstain_to_wrong"] == 1
    )
    assert sum(sum(row.values()) for row in t["matrix"].values()) == 5
    assert "correct → wrong: 1" in progress.render(report)
