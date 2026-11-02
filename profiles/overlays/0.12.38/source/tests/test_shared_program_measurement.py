import hashlib
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import proof_refinement_measurement as parent_workflow
import shared_program_measurement as w
import shared_program_score as score

ROOT = Path(__file__).resolve().parents[1]


def cite(text, source=None):
    out = {"start": 0, "end": len(text), "quote": text}
    if source is not None:
        out["source"] = source
    return out


def ref(symbol):
    return {"op": "ref", "symbol_id": symbol}


def groups():
    data = [
        (
            "employees",
            "Employees may enter.",
            "employee",
            [
                {"id": "case-a", "question": "May I enter?", "scenario": "I am an employee."},
                {"id": "case-b", "question": "May I enter?", "scenario": "I am not an employee."},
            ],
        ),
        (
            "members",
            "Members may enter.",
            "member",
            [
                {"id": "case-c", "question": "May I enter?", "scenario": "I am a member."},
            ],
        ),
    ]
    return {
        "qualification": "Synthetic public input fixture",
        "policies": [
            {
                "policy_id": pid,
                "policy_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "policy_text": text,
                "cases": cases,
            }
            for pid, text, sid, cases in data
        ],
    }


def reply(group):
    sid = "employee" if group["policy_id"] == "employees" else "member"
    return {
        "declarations": [
            {
                "symbol_id": sid,
                "sort": "Bool",
                "role": "fact",
                "description": "Subject belongs to the named population",
            },
            {
                "symbol_id": "may_enter",
                "sort": "Bool",
                "role": "decision",
                "description": "This subject may enter",
            },
        ],
        "rules": [
            {
                "rule_id": "grant",
                "assertion": {
                    "op": "implies",
                    "antecedent": ref(sid),
                    "consequent": ref("may_enter"),
                },
                "evidence": [cite(group["policy_text"])],
            }
        ],
        "outputs": ["may_enter"],
        "cases": [
            {
                "id": c["id"],
                "query": ref("may_enter"),
                "observations": [
                    {
                        "assertion": {"op": "not", "arg": ref(sid)}
                        if c["id"] == "case-b"
                        else ref(sid),
                        "evidence": [cite(c["scenario"], "scenario")],
                        "interpretation": "Fixture's explicit population fact",
                    }
                ],
                "question_evidence": [cite(c["question"])],
                "interpretation": "Permission for the case subject",
                "uncertainties": [],
            }
            for c in group["cases"]
        ],
        "completions": [
            {
                "symbol_id": "may_enter",
                "route_rule_ids": ["grant"],
                "reason": "Explicit finite-source route-exhaustiveness hypothesis",
                "evidence": [cite(group["policy_text"])],
            }
        ],
        "interpretation": "One shared policy",
        "uncertainties": [],
    }


def fill(pack, target, replies, corrupt=None):
    with zipfile.ZipFile(pack) as z:
        members = {n: z.read(n) for n in z.namelist()}
    manifest = json.loads(members["manifest.json"])
    for tid, task in manifest["tasks"].items():
        value = replies.get(task.get("policy_id", task.get("item")))
        if value is None:
            continue
        env = json.loads(members[f"tasks/{tid}/response.json"])
        env.update(
            provider="synthetic fixture", model="fixture", settings="unavailable", response=value
        )
        members[f"tasks/{tid}/response.json"] = json.dumps(env).encode()
    if corrupt:
        corrupt(members, manifest)
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as z:
        for name, blob in members.items():
            z.writestr(name, blob)
    return target


def parent_run(tmp_path):
    public = groups()
    source = tmp_path / "parent-inputs.json"
    values = []
    for group in public["policies"]:
        r = reply(group)
        for case in group["cases"]:
            formula = {
                k: r[k]
                for k in ("declarations", "rules", "outputs", "interpretation", "uncertainties")
            }
            formula.update(
                premise={"op": "bool", "bool_value": True},
                query=ref("may_enter"),
                premise_evidence=[],
                question_evidence=[],
            )
            values.append(
                {
                    "id": case["id"],
                    "policy_text": group["policy_text"],
                    "question": case["question"],
                    "scenario": case["scenario"],
                    "candidates": [{"candidate_id": "source", "formula": formula}],
                }
            )
    w.write(source, values)
    entries = []
    for stage in (0, 1):
        freeze = tmp_path / f"prior-{stage}.json"
        w.write(
            freeze,
            {"items": [{"id": c["id"], "status": "ABSTAIN", "answer": "abstain"} for c in values]},
        )
        entries.append(
            {
                "stage": stage,
                "label": f"Actual prior {stage}",
                "kind": "fresh_initial_generation" if stage == 0 else "semantic_refinement",
                "new_replies": len(values),
                "source_path": str(freeze),
                "sha256": w.sha(freeze),
            }
        )
    history = tmp_path / "parent-history.json"
    w.write(history, entries)
    parent = tmp_path / "parent-run"
    parent_workflow.prepare(source, history, parent)
    pack = tmp_path / "parent-pack.zip"
    parent_workflow.export_pack(parent, pack)
    state, inputs, pool = parent_workflow.load(parent)
    replies = {
        iid: {
            "parent_pool_sha256": state["pool_sha256"],
            "updates": [
                {
                    "candidate_id": "source",
                    "candidate_sha256": w.fingerprint(cs[0]["formula"]),
                    "action": "retain",
                    "reason": "Keep this synthetic previous interpretation",
                    "observations": None,
                }
            ],
            "explanation": "Synthetic recorded stage2",
        }
        for iid, cs in pool.items()
    }
    returned = fill(pack, tmp_path / "parent-returned.zip", replies)
    parent_workflow.import_pack(parent, returned)
    parent_workflow.advance(parent)
    assert parent_workflow.verify(parent)[0]["round"] == 2
    return parent, public


def make_run(tmp_path):
    parent, public = parent_run(tmp_path)
    source = tmp_path / "groups.json"
    w.write(source, public)
    run = tmp_path / "shared-run"
    w.prepare(source, parent, ROOT, run)
    pack = tmp_path / "shared-pack.zip"
    w.export_pack(run, pack)
    return run, pack, public


def completed_run(tmp_path, mutate=None):
    run, pack, public = make_run(tmp_path)
    replies = {g["policy_id"]: reply(g) for g in public["policies"]}
    if mutate:
        mutate(replies)
    returned = fill(pack, tmp_path / "returned.zip", replies)
    w.import_pack(run, returned)
    w.advance(run)
    return run, pack, public, returned


def test_export_is_one_public_only_task_per_policy_and_preserves_prior_budget(tmp_path):
    run, pack, public = make_run(tmp_path)
    state, grouped = w.load(run)
    assert state["round"] == 2 and state["issued_stage"] == state["max_rounds"] == 3
    assert len(state["history"]) == 3
    assert len(state["tasks"]) == 2 and len(w.flatten(grouped)) == 3
    with zipfile.ZipFile(pack) as z:
        assert len(z.namelist()) == 7
        manifest = json.loads(z.read("manifest.json"))
        for tid, task in manifest["tasks"].items():
            frame = json.loads(z.read(f"tasks/{tid}/request.json"))
            assert set(frame["payload"]) == {"policy_id", "policy_text", "cases"}
            assert "SharedProgramReply" == frame["schema"]["title"]
            assert "hypotheses" not in frame["payload"]
            assert "diagnostics" not in frame["payload"]
            assert all(set(c) == {"id", "question", "scenario"} for c in frame["payload"]["cases"])
            assert len(frame["payload"]["cases"]) == len(task["case_ids"])
        registry = w.read(run / "exports" / (manifest["export_id"] + ".json"))
        assert "msg.txt" in registry["nonresponse_sha256"]
    with pytest.raises(ValueError, match="already issued"):
        w.export_pack(run, tmp_path / "again.zip")


def test_blank_import_is_a_noop_and_pending_score_never_reads_annotations(tmp_path):
    run, pack, public = make_run(tmp_path)
    before = (run / "state.json").read_bytes()
    assert w.import_pack(run, pack)["recorded_first_replies"] == 0
    assert (run / "state.json").read_bytes() == before
    with pytest.raises(ValueError, match="Every issued"):
        w.advance(run)
    with pytest.raises(ValueError, match="before evaluator"):
        score.score_run(run, tmp_path / "must-not-be-read.json")


def test_complete_round_freezes_both_encodings_without_double_counting_replies(tmp_path):
    run, pack, public, returned = completed_run(tmp_path)
    state, _ = w.verify(run)
    assert state["sealed"] and state["round"] == state["max_rounds"] == 3
    assert [h["stage"] for h in state["history"]] == [0, 1, 2, 3]
    literal = w.read(run / state["history"][-1]["path"])
    alternative = w.read(run / state["completion_freeze"])
    assert len(literal["items"]) == len(alternative["items"]) == 3
    assert literal["new_replies"] == 2 and alternative["new_replies"] == 0
    assert literal["items"][1]["answer"] == "abstain"
    assert alternative["items"][1]["answer"] == "no"
    assert w.import_pack(run, returned)["recorded_first_replies"] == 0
    assert w.advance(run)["sealed"]
    with pytest.raises(ValueError, match="closed"):
        w.export_pack(run, tmp_path / "another-round.zip")


def test_score_keeps_conditional_separate_and_completion_is_not_a_fourth_refinement(tmp_path):
    run, pack, public, returned = completed_run(tmp_path)
    annotations = tmp_path / "annotations.json"
    w.write(
        annotations,
        {
            "case-a": {"answers": [["yes", []]]},
            "case-b": {"answers": [["no", []]]},
            "case-c": {"answers": [["yes", ["a condition"]], ["no", ["another condition"]]]},
        },
    )
    result = score.score_run(run, annotations)
    assert len(result["stages"]) == 4
    actual = result["stages"][-1]
    assert actual["new_replies"] == 2 and actual["cumulative_replies"] == 11
    assert actual["unconditional"]["counts"] == {"TP": 1, "ABSTAIN": 1}
    assert actual["conditional_items_separate"] == 1
    alternative = result["route_completion_hypothesis"]
    assert alternative["new_replies"] == 0
    assert alternative["unconditional"]["counts"] == {"TP": 1, "TN": 1}
    assert alternative["from_literal"]["abstain_to_correct"] == 1


def test_partial_policy_return_cannot_seal_or_access_evaluator(tmp_path):
    run, pack, public = make_run(tmp_path)
    first = public["policies"][0]
    returned = fill(pack, tmp_path / "partial.zip", {first["policy_id"]: reply(first)})
    assert w.import_pack(run, returned)["recorded_first_replies"] == 1
    with pytest.raises(ValueError, match="Every issued"):
        w.advance(run)
    assert not (run / "stages").exists()


def test_malformed_case_is_frozen_as_error_while_other_cases_reach_sat(tmp_path):
    def mutate(replies):
        replies["employees"]["cases"][1]["query"] = {"op": "ref"}

    run, pack, public, returned = completed_run(tmp_path, mutate)
    state, _ = w.verify(run)
    rows = w.read(run / state["history"][-1]["path"])["items"]
    assert [r["status"] for r in rows] == ["PROVISIONAL", "ERROR", "PROVISIONAL"]
    assert all(t["status"] == "PROCESSED" for t in state["tasks"].values())


def test_invalid_shared_syntax_affects_only_that_policy(tmp_path):
    def mutate(replies):
        replies["employees"]["rules"][0]["assertion"] = {"op": "not"}

    run, pack, public, returned = completed_run(tmp_path, mutate)
    state, _ = w.verify(run)
    rows = w.read(run / state["history"][-1]["path"])["items"]
    assert [r["status"] for r in rows] == ["ERROR", "ERROR", "PROVISIONAL"]


def test_first_response_cannot_be_refilled_after_freeze(tmp_path):
    run, pack, public, returned = completed_run(tmp_path)
    replies = {g["policy_id"]: reply(g) for g in public["policies"]}
    replies["employees"]["interpretation"] = "Second attempted response"
    second = fill(pack, tmp_path / "refilled.zip", replies)
    with pytest.raises(ValueError, match="first reply"):
        w.import_pack(run, second)
    w.verify(run)


@pytest.mark.parametrize("corruption", ["guide", "metadata"])
def test_entire_archive_preflight_precedes_any_receipt_mutation(tmp_path, corruption):
    run, pack, public = make_run(tmp_path)
    replies = {g["policy_id"]: reply(g) for g in public["policies"]}

    def corrupt(members, manifest):
        if corruption == "guide":
            members["TASK_GUIDE.md"] += b"changed"
        else:
            tid = list(manifest["tasks"])[-1]
            env = json.loads(members[f"tasks/{tid}/response.json"])
            env["provider"] = ""
            members[f"tasks/{tid}/response.json"] = json.dumps(env).encode()

    returned = fill(pack, tmp_path / "bad.zip", replies, corrupt)
    before = (run / "state.json").read_bytes()
    with pytest.raises(ValueError):
        w.import_pack(run, returned)
    assert (run / "state.json").read_bytes() == before
    assert not (run / "receipts").exists()


@pytest.mark.parametrize("target", ["parent", "history", "request", "budget"])
def test_predecessor_and_budget_corruption_are_refused(tmp_path, target):
    run, pack, public = make_run(tmp_path)
    state, _ = w.load(run)
    if target == "parent":
        p = run / "parent/state.json"
        p.write_bytes(p.read_bytes() + b" ")
    elif target == "history":
        p = run / state["history"][0]["path"]
        p.write_bytes(p.read_bytes() + b" ")
    elif target == "request":
        tid = next(iter(state["tasks"]))
        p = run / "requests" / (tid + ".json")
        value = w.read(p)
        value["payload"]["policy_text"] += " changed"
        w.write(p, value)
    else:
        state["max_rounds"] += 1
        w.write(run / "state.json", state)
    with pytest.raises(ValueError):
        w.verify(run)


def test_processed_cache_corruption_is_refused_before_scoring(tmp_path):
    run, pack, public, returned = completed_run(tmp_path)
    state, _ = w.verify(run)
    task = next(iter(state["tasks"].values()))
    p = run / task["processed"]
    value = w.read(p)
    value["result"]["items"][0]["answer"] = "no"
    w.write(p, value)
    with pytest.raises(ValueError, match="cache changed"):
        score.score_run(run, tmp_path / "must-not-be-read.json")


def test_changed_public_case_cannot_be_presented_as_the_same_historical_cohort(tmp_path):
    parent, public = parent_run(tmp_path)
    public["policies"][0]["cases"][0]["scenario"] += " Changed."
    path = tmp_path / "changed.json"
    w.write(path, public)
    with pytest.raises(ValueError, match="cohort differs"):
        w.prepare(path, parent, ROOT, tmp_path / "must-not-be-created")
    assert not (tmp_path / "must-not-be-created").exists()


def test_public_evaluator_fields_are_rejected_before_request_creation(tmp_path):
    value = groups()
    value["policies"][0]["cases"][0]["gold"] = "yes"
    with pytest.raises(ValueError, match="only public"):
        w.public_groups(value)


def test_interrupted_processing_reuses_the_original_sat_record(monkeypatch, tmp_path):
    run, pack, public = make_run(tmp_path)
    returned = fill(
        pack, tmp_path / "returned.zip", {g["policy_id"]: reply(g) for g in public["policies"]}
    )
    w.import_pack(run, returned)
    real = w.execute_program
    calls = []

    def interrupted(*args):
        calls.append(args[0])
        if len(calls) == 2:
            raise RuntimeError("Synthetic process interruption")
        return real(*args)

    monkeypatch.setattr(w, "execute_program", interrupted)
    with pytest.raises(RuntimeError, match="interruption"):
        w.advance(run)
    processed = list((run / "processed").glob("*.json"))
    assert len(processed) == 1
    original = processed[0].read_bytes()
    monkeypatch.setattr(w, "execute_program", real)
    w.advance(run)
    w.verify(run)
    assert processed[0].read_bytes() == original


def test_baseline_is_bound_before_construction_and_cannot_be_swapped(tmp_path):
    parent, public = parent_run(tmp_path)
    source = tmp_path / "groups.json"
    w.write(source, public)
    baseline = parent / "history/check-0.json"
    run = tmp_path / "shared-run"
    w.prepare(source, parent, ROOT, run, baseline)
    pack = tmp_path / "shared.zip"
    w.export_pack(run, pack)
    returned = fill(
        pack, tmp_path / "returned.zip", {g["policy_id"]: reply(g) for g in public["policies"]}
    )
    w.import_pack(run, returned)
    w.advance(run)
    changed = w.read(baseline)
    changed["items"][0]["answer"] = "no"
    wrong = tmp_path / "wrong-baseline.json"
    w.write(wrong, changed)
    with pytest.raises(ValueError, match="not registered"):
        score.score_run(run, tmp_path / "must-not-be-read.json", wrong)


@pytest.mark.parametrize("malformed", [None, "not an object"])
def test_malformed_first_reply_is_recorded_without_blocking_other_policy(tmp_path, malformed):
    run, pack, public = make_run(tmp_path)

    def corrupt(members, manifest):
        tid = next(tid for tid, t in manifest["tasks"].items() if t["policy_id"] == "employees")
        env = json.loads(members[f"tasks/{tid}/response.json"])
        env["response"] = malformed
        members[f"tasks/{tid}/response.json"] = json.dumps(env).encode()

    returned = fill(
        pack,
        tmp_path / "returned.zip",
        {g["policy_id"]: reply(g) for g in public["policies"]},
        corrupt,
    )
    assert w.import_pack(run, returned)["recorded_first_replies"] == 2
    w.advance(run)
    state, _ = w.verify(run)
    rows = w.read(run / state["history"][-1]["path"])["items"]
    assert [r["status"] for r in rows] == ["ERROR", "ERROR", "PROVISIONAL"]
    task = next(t for t in state["tasks"].values() if t["policy_id"] == "employees")
    assert w.read(run / task["receipt"])["response"] == malformed
