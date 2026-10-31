"""Negative controls for the JUnit refactor-regression evidence comparator."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "arcbench_split" / "compare_suites.py"
_spec = importlib.util.spec_from_file_location("arcbench_compare_suites", _SCRIPT)
compare = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compare)


def _report(tmp_path, name, cases):
    path = tmp_path / name
    path.write_text('<testsuite name="pytest">' + cases + "</testsuite>", encoding="utf-8")
    return compare.read_report(path)


def _case(name, result=""):
    return f'<testcase classname="tests.example" name="{name}">{result}</testcase>'


def test_retains_each_original_status_and_allows_passing_additions(tmp_path):
    cases = (_case("pass") + _case("fail", '<failure message="same"/>')
             + _case("error", '<error message="collection failure"/>')
             + _case("skip", '<skipped message="unavailable"/>'))
    before = _report(tmp_path, "before.xml", cases)
    after = _report(tmp_path, "after.xml", cases + _case("new"))
    report = compare.compare_reports(before, after)
    assert report["equivalent"]
    assert report["matched_original_cases"] == 4
    assert report["original"]["statuses"] == {"passed": 1, "failed": 1, "error": 1, "skipped": 1}
    assert [case["name"] for case in report["added_cases"]] == ["new"]


@pytest.mark.parametrize("old,new", [
    ("", '<skipped message="disabled"/>'),
    ('<failure message="broken"/>', '<skipped message="disabled"/>'),
    ('<error message="collection failure"/>', '<failure message="broken"/>'),
    ('<skipped message="disabled"/>', ""),
])
def test_any_original_status_change_fails_including_failure_to_skip(tmp_path, old, new):
    before = _report(tmp_path, "before.xml", _case("retained", old))
    after = _report(tmp_path, "after.xml", _case("retained", new))
    report = compare.compare_reports(before, after)
    assert not report["equivalent"]
    assert not report["original_statuses_preserved"]
    assert len(report["status_changes"]) == 1


def test_equal_aggregate_counts_cannot_hide_a_missing_original_case(tmp_path):
    before = _report(tmp_path, "before.xml", _case("old"))
    after = _report(tmp_path, "after.xml", _case("replacement"))
    report = compare.compare_reports(before, after)
    assert before["statuses"] == after["statuses"]
    assert not report["equivalent"]
    assert report["missing_original_cases"] == [{"classname": "tests.example", "name": "old"}]


@pytest.mark.parametrize("cases,issue", [
    ("", "empty_report"),
    (_case("duplicate") + _case("duplicate", '<failure message="hidden"/>'), "duplicate_identity"),
    (_case("contradiction", '<failure message="x"/><skipped message="y"/>'), "multiple_results"),
])
def test_invalid_evidence_never_matches_itself(tmp_path, cases, issue):
    evidence = _report(tmp_path, "invalid.xml", cases)
    assert issue in {row["kind"] for row in evidence["issues"]}
    assert not compare.compare_reports(evidence, evidence)["equivalent"]


def test_new_skips_require_explicit_allowance_and_new_failures_never_pass(tmp_path):
    before = _report(tmp_path, "before.xml", _case("old"))
    skipped = _report(tmp_path, "skipped.xml", _case("old") + _case("new", '<skipped message="optional"/>'))
    failed = _report(tmp_path, "failed.xml", _case("old") + _case("new", '<failure message="new regression"/>'))
    assert not compare.compare_reports(before, skipped)["equivalent"]
    assert compare.compare_reports(before, skipped, allow_new_skips=True)["equivalent"]
    assert not compare.compare_reports(before, failed, allow_new_skips=True)["equivalent"]


def test_same_status_with_different_failure_cause_is_detected(tmp_path):
    before = _report(tmp_path, "before.xml", _case("old", '<error message="collection failure">E   ModuleNotFoundError: original</error>'))
    after = _report(tmp_path, "after.xml", _case("old", '<error message="collection failure">E   SyntaxError: introduced</error>'))
    result = compare.compare_reports(before, after)
    assert result["original_statuses_preserved"]
    assert not result["equivalent"]
    assert result["cause_changes"][0]["new"]["type"] == "SyntaxError"


def test_terminal_causes_normalize_only_known_checkout_and_pytest_prefixes(tmp_path):
    paths = []
    for name, checkout, number in (("before", "/old/repo", 0), ("after", "/new/repo", 4)):
        path = tmp_path / f"{name}.xml"
        path.write_text('<testsuite>' + _case("old", f'<failure message="truncated">'
                        f'traceback in {checkout}/bench/a.py:99\n'
                        f'E   FileNotFoundError: {checkout}/bench/missing.py /tmp/pytest-of-user/pytest-{number}/test_a0/file\n'
                        '</failure>') + '</testsuite>', encoding="utf-8")
        paths.append(compare.read_report(path, checkout))
    assert compare.compare_reports(*paths)["equivalent"]
    paths[1]["cases"][("tests.example", "old")]["cause"]["message"] += " changed"
    assert not compare.compare_reports(*paths)["equivalent"]


def test_cli_writes_failure_report_and_rejects_declared_count_mismatch(tmp_path):
    before = tmp_path / "before.xml"
    after = tmp_path / "after.xml"
    output = tmp_path / "result.json"
    before.write_text('<testsuite tests="1">' + _case("old") + '</testsuite>', encoding="utf-8")
    after.write_text('<testsuite tests="1">' + _case("old", '<skipped message="disabled"/>') + '</testsuite>', encoding="utf-8")
    assert compare.main([str(before), str(after), "--output", str(output)]) == 1
    assert not json.loads(output.read_text())["equivalent"]
    after.write_text('<testsuite tests="2">' + _case("old") + '</testsuite>', encoding="utf-8")
    assert compare.main([str(before), str(after), "--output", str(output)]) == 2
    assert json.loads(output.read_text())["new"]["issues"][0]["kind"] == "declared_count_mismatch"
    after.write_text('<not-finished', encoding="utf-8")
    assert compare.main([str(before), str(after), "--output", str(output)]) == 2
    assert "input_error" in json.loads(output.read_text())
