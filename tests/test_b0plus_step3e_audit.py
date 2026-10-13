"""Synthetic tests of frozen, read-only Step 3E diagnostics."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("step3e_audit", ROOT / "bench/b0plus_step3e_audit.py")
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def make_replay(root: Path):
    hashes = {}
    for item, score, finding, matched in [
        ("dev-1", "ABSTAIN", "INVALID", False),
        ("dev-2", "ABSTAIN", "VALID", True),
        ("dev-3", "TP", "VALID", True),
    ]:
        frozen = root / "frozen" / item
        frozen.mkdir(parents=True)
        q = frozen / "question.json"
        q.write_text(json.dumps({"matched": matched,
                                 "conclusion": {"op": "bool", "bool_value": False}
                                 if not matched else {"op": "ref", "symbol_id": "may_act"},
                                 "ambiguities": ["unstructured"] if not matched else []}))
        hashes[f"{item}/question.json"] = mod._sha256(q)
        for mode in mod.MODES:
            path = root / "runs" / mode
            (path / "logs").mkdir(parents=True, exist_ok=True)
            row = f"{item},yes,{score},{finding}\n"
            with (path / "summary.csv").open("a") as stream:
                if stream.tell() == 0:
                    stream.write("item,gold,score,finding\n")
                stream.write(row)
            (path / "logs" / f"{item}.txt").write_text(
                f"  Matched : {matched}\n  Finding : {finding}\n"
                f"  Gate reasons : {'question_matched' if not matched else 'policy_overlap' if score == 'ABSTAIN' else 'none'}\n")
    (root / "freeze_manifest.json").write_text(json.dumps({"files": hashes}))


def test_classes_distinguish_false_target_and_real_conclusive(tmp_path):
    make_replay(tmp_path)
    rows, stats = mod.analyze(tmp_path)
    assert stats["items"] == 3
    cl = {r["item"]: r for r in rows if r["mode"] == "classical"}
    assert cl["dev-1"]["classification"] == "unmatched_question_verifier_diagnostic"
    assert cl["dev-2"]["classification"] == "policy_overlap_abstention"
    assert cl["dev-3"]["classification"] == "committed_requires_source_review"
    assert all(r["source_fidelity_verified"] == "unreviewed" for r in rows)


def test_frozen_mutation_refused(tmp_path):
    make_replay(tmp_path)
    q = tmp_path / "frozen" / "dev-1" / "question.json"
    q.write_text('{}')
    with pytest.raises(ValueError, match="frozen hash mismatch"):
        mod.analyze(tmp_path)


def test_fixed_input_comparison_refuses_divergence(tmp_path):
    current, previous = tmp_path / "current", tmp_path / "previous"
    make_replay(current)
    make_replay(previous)
    rows, stats = mod.analyze(current, previous)
    assert stats["same_frozen_as_previous"]
    manifest = previous / "freeze_manifest.json"
    data = json.loads(manifest.read_text())
    data["files"]["dev-1/question.json"] = "a" * 64
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="hash mismatch"):
        mod.analyze(current, previous)


def test_failed_or_incomplete_replay_is_not_silently_counted(tmp_path):
    make_replay(tmp_path)
    path = tmp_path / "runs" / "classical" / "summary.csv"
    path.write_text(path.read_text().replace('dev-2,yes,ABSTAIN,VALID\n', ''))
    with pytest.raises(ValueError, match="incomplete classical replay"):
        mod.analyze(tmp_path)


def test_committed_unmatched_target_is_rejected(tmp_path):
    make_replay(tmp_path)
    log = tmp_path / "runs" / "classical" / "logs" / "dev-3.txt"
    log.write_text(log.read_text().replace("Matched : True", "Matched : False"))
    with pytest.raises(ValueError, match="committed item has no verified matched target"):
        mod.analyze(tmp_path)
