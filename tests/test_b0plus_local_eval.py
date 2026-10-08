"""Solver-independent tests of frozen paired evaluation and baseline reporting."""
from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("b0plus_local_eval", ROOT / "bench" / "b0plus_local_eval.py")
evalmod = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(evalmod)


def test_b0_commits_reconstruct_from_archived_driver_table():
    b0 = evalmod.b0_from_doc(ROOT / "docs" / "b0plus_sep15_decision_drivers.md")
    assert len(b0) == 37
    assert {i for i, v in b0.items() if v["score"] == "FP"} == {"dev-65", "dev-125", "dev-167", "dev-281"}
    assert sum(1 for v in b0.values() if v["score"] == "TP" and v["driver"].startswith("scenario")) == 9
    assert sum(1 for v in b0.values() if v["score"] == "TP" and v["driver"].startswith("policy")) == 21


def test_metrics_distinguish_coverage_selective_accuracy_and_abstention():
    c = evalmod.counts({"a": "TP", "b": "FP", "c": "ABSTAIN", "d": "TN"}, 4)
    assert (c["committed"], c["correct"], c["ABSTAIN"]) == (3, 2, 1)
    assert c["coverage"] == 0.75
    assert c["selective_accuracy"] == 0.666667
    assert c["strict_accuracy"] == 0.5


def test_freeze_refuses_placeholder_and_does_not_overwrite(tmp_path):
    item = "dev-0"
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "dev.json").write_text(json.dumps([{"id": item, "answers": [["yes"]]}]))
    root = tmp_path / "result"
    class Args:
        pass
    args = Args(); args.base = corpus; args.split = "dev"; args.root = root
    evalmod.init(args)
    bundle = root / "packs" / item
    bundle.mkdir(parents=True)
    for name in evalmod.BASE_JSON:
        (bundle / name).write_text('{"_fill_me":true}')
    with pytest.raises(ValueError, match="placeholder"):
        evalmod.freeze(args)
    for name in evalmod.BASE_JSON:
        (bundle / name).write_text('{"filled":true}')
    evalmod.freeze(args)
    evalmod.verify_frozen(root, evalmod.load_meta(root))
    with pytest.raises(ValueError, match="exists"):
        evalmod.freeze(args)
    (root / "frozen" / item / "formalize_car.json").write_text('{"mutated":true}')
    with pytest.raises(ValueError, match="modified"):
        evalmod.verify_frozen(root, evalmod.load_meta(root))


def test_load_results_refuses_missing_incomplete_and_gold_mismatch(tmp_path):
    path = tmp_path / "summary.csv"
    with path.open("w", newline="") as out:
        w = csv.DictWriter(out, fieldnames=["item", "score", "gold", "finding"])
        w.writeheader(); w.writerow({"item": "dev-0", "score": "TP", "gold": "yes", "finding": "VALID"})
    data = evalmod.load_results(path, {"dev-0": "yes"})
    assert data["dev-0"]["score"] == "TP"
    with pytest.raises(ValueError, match="missing binary"):
        evalmod.load_results(path, {"dev-0": "yes", "dev-1": "no"})
    with pytest.raises(ValueError, match="gold differs"):
        evalmod.load_results(path, {"dev-0": "no"})
