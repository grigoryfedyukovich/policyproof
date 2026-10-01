from __future__ import annotations

import importlib.util
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_summary():
    spec = importlib.util.spec_from_file_location(
        "summarize_bench_logs", _REPO_ROOT / "bench" / "summarize_bench_logs.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    import sys
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_frontier_diagnostics_are_parsed() -> None:
    mod = _load_summary()
    text = """
ID              : dev-x
PHASE 1 — Formalize
PHASE 2a — Scenario
PHASE 2b — Question
PHASE 3 — Verify
Finding         : SATISFIABLE_BUT_NOT_ENTAILED
Diagnostic SAT blockers: target_rules=3; satisfied=2; contradicted=1; open_input=4; scenario_near_miss=1; policy_derived=2; complex=1
Diagnostic premise core: load_bearing=2; weak_grounding=1; terms_checked=4
Diagnostic action neighbors: 3
DEFERRED verdict: abstain — item dev-x
Ground truth: yes → ABSTENTION
Score: ABSTAIN
"""
    row = mod.parse_log("dev-x.txt", text, len(text.encode()))
    assert row.diagnostic_sat_target_rules == 3
    assert row.diagnostic_sat_open_input == 4
    assert row.diagnostic_sat_scenario_near_miss == 1
    assert row.diagnostic_sat_policy_derived == 2
    assert row.diagnostic_premise_load_bearing == 2
    assert row.diagnostic_premise_weak_grounding == 1
    assert row.diagnostic_action_neighbors == 3
