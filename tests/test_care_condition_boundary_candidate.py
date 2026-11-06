"""Structural checks for the unregistered care-condition boundary candidate."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "research" / "care_condition_boundary_candidate.json"


def load():
    return json.loads(CANDIDATE.read_text(encoding="utf-8"))


def derived_status(rows):
    if any(row["policy_scope"] == "unresolved" for row in rows):
        return "source_unresolved"
    answers = {row["factor_only_answer"] for row in rows}
    if len(answers) == 1:
        return "determined_" + next(iter(answers))
    return "fact_undetermined"


def test_candidate_is_explicitly_unregistered_and_source_not_yet_frozen():
    data = load()
    assert data["status"] == "candidate_not_registered"
    assert data["source"]["freeze_status"] == "not_frozen"
    assert data["source"]["source_snapshot_sha256"] is None
    assert data["source"]["historical_only"] is True
    assert data["source"]["current_law_claim"] is False


def test_balanced_roles_are_present_before_any_comparison_stage():
    roles = {case["control_role"] for case in load()["pilot"]}
    assert roles == {
        "preservation_positive",
        "guard_error_negative",
        "measurement_hardening_negative",
        "branch_aware_preservation",
    }


def test_exact_and_approximate_cases_register_expected_branch_sets():
    cases = {case["case_id"]: case for case in load()["pilot"]}
    assert cases["p01_temp_exact30"]["admitted_branches"] == ["below35"]
    assert cases["p02_perm_exact30"]["admitted_branches"] == ["below35"]
    assert cases["p03_perm_approx35"]["admitted_branches"] == ["below35", "atleast35"]
    assert cases["p04_temp_approx35"]["admitted_branches"] == ["below35", "atleast35"]


def test_authored_branch_expectations_match_declared_reference_statuses():
    for case in load()["pilot"]:
        rows = case["authored_expected_branch_judgments"]
        assert {row["branch"] for row in rows} == set(case["admitted_branches"])
        assert derived_status(rows) == case["expected_reference_status"]
