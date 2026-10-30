import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import solver_first_measurement as w
import solver_first_score as scoring


def ref(s):
    return {"op": "ref", "symbol_id": s}


def formula():
    return {
        "declarations": [
            {
                "symbol_id": "fact",
                "sort": "Bool",
                "description": "A primitive factual condition",
                "role": "fact",
            },
            {
                "symbol_id": "right",
                "sort": "Bool",
                "description": "The actual asked permission",
                "role": "decision",
            },
        ],
        "rules": [
            {
                "rule_id": "grant",
                "assertion": {
                    "op": "implies",
                    "antecedent": ref("fact"),
                    "consequent": ref("right"),
                },
                "evidence": [{"start": 0, "end": 5, "quote": "Grant"}],
            }
        ],
        "premise": ref("fact"),
        "query": ref("right"),
        "outputs": ["right"],
        "premise_evidence": [{"start": 0, "end": 4, "quote": "Fact"}],
        "question_evidence": [{"start": 0, "end": 5, "quote": "Right"}],
        "interpretation": "Whether the permission holds",
        "uncertainties": [],
    }


def setup_run(tmp_path, candidate=True):
    source = tmp_path / "public-seeds.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "case-a",
                    "policy_text": "Grant",
                    "scenario": "Fact",
                    "question": "Right",
                    "candidates": [{"candidate_id": "recorded", "formula": formula()}]
                    if candidate
                    else [],
                }
            ]
        )
    )
    out = tmp_path / "run"
    w.prepare(source, out)
    return out


def fill(path, out, value, *, changed_guide=False, extra_envelope=False):
    with zipfile.ZipFile(path) as z:
        members = {n: z.read(n) for n in z.namelist()}
    manifest = json.loads(members["manifest.json"])
    for tid in manifest["tasks"]:
        env = json.loads(members[f"tasks/{tid}/response.json"])
        env.update(
            provider="test fixture", model="test fixture", settings="unavailable", response=value
        )
        if extra_envelope:
            env["extra"] = True
        members[f"tasks/{tid}/response.json"] = json.dumps(env).encode()
    if changed_guide:
        members["TASK_GUIDE.md"] += b"changed"
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as z:
        for n, b in members.items():
            z.writestr(n, b)
    return out


def test_executes_before_metadata_and_evidence_warnings(tmp_path):
    out = setup_run(tmp_path)
    d = w.read(out / "diagnostics/case-a.json")
    assert d["status"] == "PROVISIONAL" and d["answer"] == "yes"
    assert d["candidates"][0]["global"]["finding"] == "ENTAILED"
    assert not d["candidates"][0]["warnings"]


def test_disconnected_contradiction_is_explicit_not_hidden(tmp_path):
    source = tmp_path / "seeds.json"
    f = formula()
    f["declarations"].append({"symbol_id": "other", "sort": "Bool"})
    f["rules"] += [
        {"rule_id": "other_yes", "assertion": ref("other")},
        {"rule_id": "other_no", "assertion": {"op": "not", "arg": ref("other")}},
    ]
    source.write_text(
        json.dumps(
            [
                {
                    "id": "case-a",
                    "policy_text": "Grant",
                    "question": "Right",
                    "scenario": "Fact",
                    "candidates": [{"candidate_id": "seed", "formula": f}],
                }
            ]
        )
    )
    out = tmp_path / "run"
    w.prepare(source, out)
    d = w.read(out / "diagnostics/case-a.json")
    assert d["answer"] == "yes"
    assert d["candidates"][0]["global"]["finding"] == "INCONSISTENT"
    assert set(d["candidates"][0]["omitted_rule_ids"]) == {"other_yes", "other_no"}
    assert any("not a whole-policy proof" in x for x in d["candidates"][0]["warnings"])


def test_import_solve_freeze_and_no_first_reply_overwrite(tmp_path):
    out = setup_run(tmp_path)
    pack = tmp_path / "pack.zip"
    w.export_pack(out, pack)
    value = formula()
    value["query"] = {"op": "not", "arg": ref("right")}
    returned = fill(pack, tmp_path / "returned.zip", value)
    assert w.import_pack(out, returned)["recorded_first_replies"] == 1
    assert w.advance(out)["answers"] == {"no": 1}
    assert w.read(out / "receipts/i_case-a-sat-calibration-0.json")["response"] == value
    different = fill(pack, tmp_path / "different.zip", formula())
    with pytest.raises(ValueError, match="no overwrite"):
        w.import_pack(out, different)
    w.freeze(out)
    w.verify_receipts(out, w.load(out)[0])


def test_blank_pack_is_compatible_and_does_not_record_a_reply(tmp_path):
    out = setup_run(tmp_path)
    p = tmp_path / "pack.zip"
    w.export_pack(out, p)
    before = (out / "state.json").read_bytes()
    assert w.import_pack(out, p)["recorded_first_replies"] == 0
    assert (out / "state.json").read_bytes() == before


@pytest.mark.parametrize("changed_guide,extra_envelope", [(True, False), (False, True)])
def test_entire_intake_preflight_before_mutation(tmp_path, changed_guide, extra_envelope):
    out = setup_run(tmp_path)
    p = tmp_path / "pack.zip"
    w.export_pack(out, p)
    before = (out / "state.json").read_bytes()
    bad = fill(
        p,
        tmp_path / "bad.zip",
        formula(),
        changed_guide=changed_guide,
        extra_envelope=extra_envelope,
    )
    with pytest.raises(ValueError):
        w.import_pack(out, bad)
    assert (out / "state.json").read_bytes() == before
    assert not (out / "receipts").exists()


def test_invalid_calibration_preserves_seed_and_the_rejected_first_attempt(tmp_path):
    out = setup_run(tmp_path)
    p = tmp_path / "pack.zip"
    w.export_pack(out, p)
    raw = {"wrong_schema": True}
    returned = fill(p, tmp_path / "returned.zip", raw)
    w.import_pack(out, returned)
    assert w.advance(out)["answers"] == {"yes": 1}
    d = w.read(out / "diagnostics/case-a.json")
    assert d["error"] and not d["calibrated"]
    assert w.read(out / "receipts/i_case-a-sat-calibration-0.json")["response"] == raw
    assert w.load(out)[0]["tasks"]["i_case-a-sat-calibration-0"]["status"] == "REJECTED"


def test_bad_citations_and_outcome_observations_are_warnings_after_sat(tmp_path):
    f = formula()
    f["premise"] = ref("right")
    f["premise_evidence"][0]["quote"] = "Wrong"
    d = w.analyze(
        w.PublicInput(policy_text="Grant", question="Right", scenario="Fact"),
        {"candidate_id": "candidate", "formula": f},
    )
    assert d["global"]["finding"] == "ENTAILED"
    assert any("decision or source-derived" in x for x in d["warnings"])
    assert any("invalid citation" in x for x in d["warnings"])


def test_pending_freeze_and_cache_tampering_refused_before_annotations(tmp_path):
    out = setup_run(tmp_path)
    p = tmp_path / "pack.zip"
    w.export_pack(out, p)
    with pytest.raises(ValueError, match="must return"):
        w.freeze(out)
    returned = fill(p, tmp_path / "returned.zip", formula())
    w.import_pack(out, returned)
    w.advance(out)
    w.freeze(out)
    canonical = out / "validated/i_case-a-sat-calibration-0.json"
    d = w.read(canonical)
    d["interpretation"] = "tampered"
    w.write(canonical, d)
    with pytest.raises(ValueError, match="Canonical formula"):
        scoring.score(out, tmp_path / "annotations-must-never-be-opened.json")


def test_no_seed_can_be_calibrated_without_a_target_inventory(tmp_path):
    out = setup_run(tmp_path, candidate=False)
    assert w.read(out / "status.json")["states"] == {"UNFORMULATED": 1}
    p = tmp_path / "pack.zip"
    assert w.export_pack(out, p, "all")["tasks"] == 1
    returned = fill(p, tmp_path / "returned.zip", formula())
    w.import_pack(out, returned)
    assert w.advance(out)["answers"] == {"yes": 1}
