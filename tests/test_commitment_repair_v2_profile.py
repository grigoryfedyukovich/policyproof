"""The repair component is an executable, separately selected source profile."""

import json
import os
import subprocess
import sys
from pathlib import Path

from bench import policyproof_profiles as profiles

ROOT = Path(__file__).resolve().parents[1]


def test_new_profile_has_explicit_new_identity_and_preserves_old_profile(tmp_path):
    original = profiles.profile_info("grounded-034", repo_root=ROOT)
    info = profiles.profile_info("commitment-repair-034-v2", repo_root=ROOT)
    assert info["profile"]["lineage"] == "new-development-repair-method"
    assert info["inventory_sha256"] != original["inventory_sha256"]
    new_files = {r["path"] for r in info["files"]} - {r["path"] for r in original["files"]}
    assert new_files == {"bench/commitment_repair.py", "bench/commitment_repair_v2.py"}
    runtime = tmp_path / "runtime"
    profiles.materialize("commitment-repair-034-v2", runtime, repo_root=ROOT)
    assert profiles.verify_runtime("commitment-repair-034-v2", runtime, repo_root=ROOT)["verified"]
    response = subprocess.run(
        [sys.executable, "-B", str(runtime / "bench/commitment_repair_v2.py"), "--help"],
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        check=True,
    )
    assert "prepare" in response.stdout and "collect" in response.stdout


def test_selected_profile_prepares_and_collects_a_first_reply(tmp_path):
    # Exercise the real subprocess/manifest path, not the live source imports.
    runtime, job = tmp_path / "runtime", tmp_path / "job"
    profiles.materialize("commitment-repair-034-v2", runtime, repo_root=ROOT)
    public = {
        "id": "synthetic",
        "policy_text": "Members may enter.",
        "question": "May I enter?",
        "scenario": "I am a member.",
    }
    citation = {"start": 0, "end": len(public["policy_text"]), "quote": public["policy_text"]}
    formula = {
        "declarations": [
            {"symbol_id": "member", "description": "The person is a member.", "role": "fact"},
            {"symbol_id": "enter", "description": "The person may enter.", "role": "decision"},
        ],
        "rules": [
            {
                "rule_id": "entry",
                "assertion": {
                    "op": "implies",
                    "antecedent": {"op": "ref", "symbol_id": "member"},
                    "consequent": {"op": "ref", "symbol_id": "enter"},
                },
                "evidence": [citation],
            }
        ],
        "premise": {"op": "ref", "symbol_id": "member"},
        "query": {"op": "ref", "symbol_id": "enter"},
        "outputs": ["enter"],
        "interpretation": "Entry permission for the member.",
    }
    for name, value in [("public", public), ("parent", formula)]:
        (tmp_path / f"{name}.json").write_text(json.dumps(value))
    command = [sys.executable, "-B", str(runtime / "bench/commitment_repair_v2.py")]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    subprocess.run(
        [
            *command,
            "prepare",
            "--public",
            str(tmp_path / "public.json"),
            "--parent",
            str(tmp_path / "parent.json"),
            "--out",
            str(job),
        ],
        check=True,
        capture_output=True,
        env=env,
    )
    request = json.loads((job / "request.json").read_bytes())

    def cite(source):
        text = public[source]
        return {"source": source, "start": 0, "end": len(text), "quote": text}

    raw = {
        "parent_sha256": request["payload"]["parent_sha256"],
        "action": "retain",
        "prior_disposition": "retained",
        "defect_kind": "none",
        "reason": "Retain the cited meaning.",
        "evidence": [],
        "formula": formula,
        "observations": [
            {
                "assertion": formula["premise"],
                "evidence": [cite("scenario")],
                "interpretation": "The stated membership.",
            }
        ],
        "target": {
            "meaning": "Entry permission.",
            "mode": "permission",
            "actor": "questioner",
            "scope": "Entry under the policy.",
            "alignment": "exact",
            "question_evidence": [cite("question")],
            "alternatives": [],
        },
        "rationales": [],
        "withdrawals": [],
        "factual_readings": [],
    }
    envelope = {
        "request_sha256": request["request_sha256"],
        "provider": "synthetic",
        "model": "synthetic",
        "settings": "no model dispatch",
        "response": raw,
    }
    blob = json.dumps(envelope).encode()
    (job / "response.json").write_bytes(blob)
    subprocess.run(
        [*command, "collect", "--out", str(job)], check=True, capture_output=True, env=env
    )
    result = json.loads((job / "result.json").read_bytes())
    assert result["applied"] and result["answer"] == "yes"
    assert (job / "captured-response.json").read_bytes() == blob
    assert profiles.verify_runtime("commitment-repair-034-v2", runtime, repo_root=ROOT)["verified"]
