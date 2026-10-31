from __future__ import annotations

from _arc_source import arc_bench_source, arc_bench_tree
import ast
from pathlib import Path

_ARC = Path(__file__).resolve().parents[1] / "bench" / "arc_bench.py"


def _load(*names: str):
    tree = arc_bench_tree(_ARC)
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == set(names)
    mod = ast.Module(body=nodes, type_ignores=[])
    ast.fix_missing_locations(mod)
    ns: dict[str, object] = {}
    exec(compile(mod, str(_ARC), "exec"), ns)
    return ns


def test_confusion_matrix_codes_are_stable() -> None:
    ns = _load("_confusion_matrix_code")
    code = ns["_confusion_matrix_code"]
    assert code("PASS", "yes") == "TP"
    assert code("PASS", "no") == "FP"
    assert code("FAIL", "no") == "TN"
    assert code("FAIL", "yes") == "FN"
    assert code("PASS_HEURISTIC", "yes") == "TP"


def test_abstain_and_nonbinary_are_not_confusion_matrix_entries() -> None:
    ns = _load("_confusion_matrix_code", "_evaluation_code")
    cm = ns["_confusion_matrix_code"]
    ev = ns["_evaluation_code"]
    assert cm("DEFERRED", "yes") is None
    assert cm("DEFERRED", "no") is None
    assert ev("DEFERRED", "yes") == "ABSTAIN"
    assert ev("DEFERRED", "no") == "ABSTAIN"
    assert ev("DEFERRED", "within 10 days") == "ABSTAIN"
    assert ev("PASS", "within 10 days") == "MISMATCH"
    assert ev("FAIL", "within 10 days") == "MISMATCH"


def test_run_manifest_persists_short_score_codes() -> None:
    source = arc_bench_source(_ARC)
    assert '"score_code": _evaluation_code(verdict_str, ground_truth)' in source
    assert '"confusion_matrix": _confusion_matrix_code(verdict_str, ground_truth)' in source
    assert '"score_code": _evaluation_code("DEFERRED", ground_truth)' in source
