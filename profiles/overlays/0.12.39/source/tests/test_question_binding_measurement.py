import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import question_binding_measurement as w
import question_binding_score as scorer
import recorded_pack as transport

from tests.test_shared_program_measurement import completed_run, fill
from tests.test_shared_program_measurement import reply as source_reply

ROOT = Path(__file__).resolve().parents[1]


def binding_reply(group):
    source = source_reply(group)
    meaning = {
        "actor": "case subject",
        "action": "enter",
        "object": "premises",
        "modality": "permission",
        "stage": "entry",
        "time": "now",
        "scope": ["named source population"],
    }
    values = []
    for case, old in zip(group["cases"], source["cases"], strict=True):
        values.append(
            {
                "id": case["id"],
                "intent": {
                    "statement": "The subject may enter.",
                    "target": {"kind": "atom", "sign": "positive", "atom_id": "entry"},
                    "atoms": [{"atom_id": "entry", "meaning": meaning}],
                    "comparisons": [],
                    "question_evidence": old["question_evidence"],
                },
                "atoms": [
                    {
                        "atom_id": "entry",
                        "symbol_id": "may_enter",
                        "symbol_sign": "positive",
                        "meaning": meaning,
                        "evidence": [
                            {
                                "source": "policy_text",
                                "start": 0,
                                "end": len(group["policy_text"]),
                                "quote": group["policy_text"],
                            }
                        ],
                        "explanation": "The source grant concerns this same entry action.",
                    }
                ],
                "comparisons": [],
                "observations": old["observations"],
                "disposition": "bind",
                "explanation": "Bind the synthetic source permission.",
                "uncertainties": [],
            }
        )
    return {
        "added_declarations": [],
        "added_rules": [],
        "inherited_numeric_units": {},
        "cases": values,
        "interpretation": "New question bindings in an unchanged shared theory.",
        "uncertainties": [],
    }


def make_run(tmp_path):
    parent, _, public, _ = completed_run(tmp_path)
    before = (parent / "state.json").read_bytes()
    out = tmp_path / "signed-run"
    w.prepare(parent, ROOT, out)
    assert (parent / "state.json").read_bytes() == before
    pack = tmp_path / "signed-initial.zip"
    w.export_pack(out, pack)
    return out, pack, public, parent


def complete_initial(tmp_path, mutate=None):
    out, pack, public, parent = make_run(tmp_path)
    replies = {g["policy_id"]: binding_reply(g) for g in public["policies"]}
    if mutate:
        mutate(replies)
    returned = fill(pack, tmp_path / "signed-returned.zip", replies)
    w.import_pack(out, returned)
    w.advance(out)
    return out, pack, public, returned, parent


def test_new_method_keeps_closed_parent_and_discloses_all_previous_first_replies(tmp_path):
    out, pack, public, parent = make_run(tmp_path)
    s, inputs, groups, d = w.verify(out)
    assert s["completed_stage"] == -1 and s["max_refinements"] == 1
    assert d["prior_first_replies"] == 11
    assert d["parent_closed_round"] == d["parent_registered_maximum"] == 3
    assert w.read(parent / "state.json")["round"] == 3
    with zipfile.ZipFile(pack) as z:
        assert len(z.namelist()) == 7 and "msg.txt" in z.namelist()
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["method_id"] == w.METHOD_ID and manifest["stage"] == 0
        for tid in manifest["tasks"]:
            frame = json.loads(z.read(f"tasks/{tid}/request.json"))
            assert frame["schema"]["title"] == "QuestionBindingReply"
            assert set(frame["payload"]) == {"policy_id", "policy_text", "source_program", "cases"}
            assert "cases" not in frame["payload"]["source_program"]
            assert all(set(c) == {"id", "question", "scenario"} for c in frame["payload"]["cases"])
            assert (
                "inherited_formulas" not in frame["payload"] and "previous" not in frame["payload"]
            )
    with pytest.raises(ValueError, match="already issued"):
        w.export_pack(out, tmp_path / "duplicate.zip")


def test_blank_partial_and_pending_method_cannot_score(tmp_path):
    out, pack, public, parent = make_run(tmp_path)
    before = (out / "state.json").read_bytes()
    assert w.import_pack(out, pack)["recorded_first_replies"] == 0
    assert (out / "state.json").read_bytes() == before
    first = public["policies"][0]
    returned = fill(pack, tmp_path / "partial.zip", {first["policy_id"]: binding_reply(first)})
    assert w.import_pack(out, returned)["recorded_first_replies"] == 1
    with pytest.raises(ValueError, match="Every issued"):
        w.advance(out)
    with pytest.raises(ValueError, match="before evaluator"):
        scorer.score_run(out, tmp_path / "never-read-annotations.json")


def test_initial_and_exactly_one_refinement_freeze_separately_without_extending_old_budget(
    tmp_path,
):
    out, pack, public, returned, parent = complete_initial(tmp_path)
    s, _, _, d = w.verify(out)
    assert s["completed_stage"] == 0 and len(s["history"]) == 1
    assert w.import_pack(out, returned)["recorded_first_replies"] == 0
    parent_before = (parent / "state.json").read_bytes()
    second = tmp_path / "signed-refinement.zip"
    w.export_pack(out, second)
    with zipfile.ZipFile(second) as z:
        manifest = json.loads(z.read("manifest.json"))
        for tid in manifest["tasks"]:
            request = json.loads(z.read(f"tasks/{tid}/request.json"))
            assert request["phase"] == "refine_signed_targets"
            assert request["payload"]["previous"]["executed"]["items"]
            assert request["payload"]["inherited_queries"]
    returned2 = fill(
        second,
        tmp_path / "signed-refinement-returned.zip",
        {g["policy_id"]: binding_reply(g) for g in public["policies"]},
    )
    w.import_pack(out, returned2)
    w.advance(out)
    s = w.verify(out)[0]
    assert [h["method_stage"] for h in s["history"]] == [0, 1]
    assert len(s["tasks"]) == 4 and s["completed_stage"] == 1
    assert (parent / "state.json").read_bytes() == parent_before
    with pytest.raises(ValueError, match="closed"):
        w.export_pack(out, tmp_path / "forbidden-third.zip")


def test_scoring_preserves_parent_stages_conditional_partition_and_every_loss(tmp_path):
    out, pack, public, returned, parent = complete_initial(tmp_path)
    annotations = tmp_path / "annotations.json"
    w.parent_api.write(
        annotations,
        {
            "case-a": {"answers": [["yes", []]]},
            "case-b": {"answers": [["no", []]]},
            "case-c": {"answers": [["yes", ["one condition"]], ["no", ["another condition"]]]},
        },
    )
    first = scorer.score_run(out, annotations)
    assert len(first["parent_actual"]["stages"]) == 4 and len(first["stages"]) == 1
    assert first["stages"][0]["unconditional"]["counts"] == {"TP": 1, "ABSTAIN": 1}
    assert first["stages"][0]["conditional_items_separate"] == 1
    assert first["stages"][0]["cumulative_replies_including_parent"] == 13
    assert first["stages"][0]["execution_fallback"]["new_replies"] == 0
    second = tmp_path / "refinement.zip"
    w.export_pack(out, second)
    replies = {g["policy_id"]: binding_reply(g) for g in public["policies"]}
    replies["employees"]["cases"][0]["disposition"] = "abstain"
    r = fill(second, tmp_path / "refined.zip", replies)
    w.import_pack(out, r)
    w.advance(out)
    result = scorer.score_run(out, annotations)
    assert result["parent_closed_budget"] == {"completed": 3, "maximum": 3}
    assert result["stages"][1]["unconditional"]["counts"] == {"ABSTAIN": 2}
    assert result["stages"][1]["from_previous_actual_check"]["correct_to_abstain"] == 1
    assert result["stages"][1]["cumulative_replies_including_parent"] == 15
    assert result["stages"][1]["execution_fallback"]["unconditional"]["counts"] == {"ABSTAIN": 2}
    assert "first check" in scorer.render(result)


@pytest.mark.parametrize("corruption", ["msg", "request", "late_envelope", "duplicate_key"])
def test_whole_archive_preflight_prevents_partial_first_receipts(tmp_path, corruption):
    out, pack, public, parent = make_run(tmp_path)
    before = (out / "state.json").read_bytes()

    def corrupt(members, manifest):
        last = sorted(manifest["tasks"])[-1]
        path = f"tasks/{last}/response.json"
        if corruption == "msg":
            members["msg.txt"] += b"changed"
        elif corruption == "request":
            members[f"tasks/{last}/request.json"] += b" "
        elif corruption == "duplicate_key":
            members[path] = b'{"model":"first","model":"second"}'
        else:
            env = json.loads(members[path])
            env["request_sha256"] = "wrong"
            members[path] = json.dumps(env).encode()

    returned = fill(
        pack,
        tmp_path / "bad.zip",
        {g["policy_id"]: binding_reply(g) for g in public["policies"]},
        corrupt,
    )
    with pytest.raises((ValueError, KeyError)):
        w.import_pack(out, returned)
    assert (out / "state.json").read_bytes() == before
    assert not (out / "receipts").exists() and not (out / "returned").exists()


def test_malformed_first_body_is_frozen_not_refilled_and_fallback_is_a_separate_view(tmp_path):
    def mutate(replies):
        replies["employees"] = "malformed FIRST body"

    out, pack, public, returned, parent = complete_initial(tmp_path, mutate)
    s = w.verify(out)[0]
    primary = w.read(out / s["history"][0]["path"])["items"]
    fallback = w.read(out / s["history"][0]["fallback_path"])["items"]
    assert [r["status"] for r in primary] == ["ERROR", "ERROR", "PROVISIONAL"]
    assert (
        fallback[0]["answer"] == "yes"
        and fallback[0]["basis"] == "inherited_after_unexecutable_binding"
    )
    annotations = tmp_path / "annotations.json"
    w.parent_api.write(
        annotations,
        {
            "case-a": {"answers": [["yes", []]]},
            "case-b": {"answers": [["no", []]]},
            "case-c": {"answers": [["yes", ["condition"]], ["no", ["another condition"]]]},
        },
    )
    measured = scorer.score_run(out, annotations)
    stage = measured["stages"][0]
    assert stage["unconditional"]["counts"] == {"ERROR": 2}
    assert stage["execution_fallback"]["unconditional"]["counts"] == {"TP": 1, "ABSTAIN": 1}
    assert stage["from_previous_actual_check"]["matrix"]["TP"]["ERROR"] == 1
    assert "transitions to/from execution errors" in scorer.render(measured)
    new = fill(
        pack,
        tmp_path / "replacement.zip",
        {g["policy_id"]: binding_reply(g) for g in public["policies"]},
    )
    with pytest.raises(ValueError, match="first reply"):
        w.import_pack(out, new)


def test_crash_before_state_commit_recovers_original_first_receipts_without_retry(
    tmp_path, monkeypatch
):
    out, pack, public, parent = make_run(tmp_path)
    returned = fill(
        pack, tmp_path / "first.zip", {g["policy_id"]: binding_reply(g) for g in public["policies"]}
    )
    original = transport.atomic_state

    def crash(*args):
        raise RuntimeError("interrupted state commit")

    monkeypatch.setattr(transport, "atomic_state", crash)
    with pytest.raises(RuntimeError, match="interrupted"):
        w.import_pack(out, returned)
    monkeypatch.setattr(transport, "atomic_state", original)
    assert len(list((out / "receipts").glob("*.json"))) == 2
    changed = {g["policy_id"]: binding_reply(g) for g in public["policies"]}
    changed["employees"]["cases"][0]["intent"]["target"]["sign"] = "negative"
    replacement = fill(pack, tmp_path / "not-a-retry.zip", changed)
    with pytest.raises(ValueError, match="first reply"):
        w.import_pack(out, replacement)
    result = w.import_pack(out, returned)
    assert result["recorded_first_replies"] == 0 and result["recovered_first_receipts"] == 2
    assert sum("receipt" in t for t in w.verify(out)[0]["tasks"].values()) == 2


def test_processing_resumes_from_first_sat_cache_without_reexecuting_it(tmp_path, monkeypatch):
    out, pack, public, parent = make_run(tmp_path)
    returned = fill(
        pack, tmp_path / "first.zip", {g["policy_id"]: binding_reply(g) for g in public["policies"]}
    )
    w.import_pack(out, returned)
    original = w.execute_bindings
    calls = []

    def interrupted(*args):
        calls.append(args[1][0]["id"])
        if len(calls) == 2:
            raise RuntimeError("interrupted after first policy")
        return original(*args)

    monkeypatch.setattr(w, "execute_bindings", interrupted)
    with pytest.raises(RuntimeError):
        w.advance(out)
    first = next((out / "processed").glob("*.json"))
    before = w.sha(first)
    resumed = []

    def tracked(*args):
        resumed.append(args[1][0]["id"])
        return original(*args)

    monkeypatch.setattr(w, "execute_bindings", tracked)
    w.advance(out)
    assert len(resumed) == 1 and w.sha(first) == before
    assert w.verify(out)[0]["completed_stage"] == 0


@pytest.mark.parametrize(
    "field", ["max_refinements", "completed_stage", "prior_count", "parent", "cache", "freeze"]
)
def test_budget_lineage_and_cache_changes_are_refused_before_scoring(tmp_path, field):
    out, pack, public, returned, parent = complete_initial(tmp_path)
    state = w.read(out / "state.json")
    if field in {"max_refinements", "completed_stage"}:
        state[field] = 8 if field == "max_refinements" else -1
        w.parent_api.write(out / "state.json", state)
    elif field == "prior_count":
        definition = w.read(out / "definition.json")
        definition["prior_first_replies"] = 0
        w.parent_api.write(out / "definition.json", definition)
    elif field == "parent":
        ps = w.read(out / "parent/state.json")
        ps["max_rounds"] = 9
        w.parent_api.write(out / "parent/state.json", ps)
    elif field == "cache":
        path = out / next(iter(state["tasks"].values()))["processed"]
        record = w.read(path)
        record["result"]["items"][0]["answer"] = "no"
        w.parent_api.write(path, record)
    else:
        path = out / state["history"][0]["path"]
        frozen = w.read(path)
        frozen["items"].pop()
        w.parent_api.write(path, frozen)
    with pytest.raises(ValueError):
        scorer.score_run(out, tmp_path / "must-never-read-gold.json")


def test_changing_raw_first_archive_is_detected(tmp_path):
    out, pack, public, returned, parent = complete_initial(tmp_path)
    raw = next((out / "returned").glob("*.zip"))
    raw.write_bytes(raw.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="archive changed"):
        w.verify(out)


def test_export_registry_tampering_is_refused_before_evaluator_access(tmp_path):
    out, pack, public, returned, parent = complete_initial(tmp_path)
    state = w.read(out / "state.json")
    path = out / "exports" / (state["batches"][0]["export_id"] + ".json")
    registry = w.read(path)
    registry["nonresponse_sha256"]["msg.txt"] = "changed"
    w.parent_api.write(path, registry)
    with pytest.raises(ValueError, match="registry changed"):
        scorer.score_run(out, tmp_path / "must-not-read-annotations.json")
