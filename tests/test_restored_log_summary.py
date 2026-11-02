"""Scoring and CLI controls for the restored benchmark log utility."""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from bench.summarize_bench_logs import parse_log, read_logs, render, summarize

SCRIPT = Path(__file__).resolve().parents[1] / "bench/summarize_bench_logs.py"


def approval(item: str) -> str:
    return (f"PASS verdict: yes — item {item}\n"
            "Ground truth: yes → TRUE POSITIVE\nScore: TP\n")


def test_cli_process_outcomes_mask_partial_commits_and_missing_receipts(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    for item in ("finished", "failed", "unrecorded"):
        (logs / f"{item}.txt").write_text(approval(item))
    (logs / "process_outcomes.json").write_text(json.dumps({
        "finished": {"returncode": 0, "complete": True},
        "failed": {"returncode": 1, "complete": False},
    }))
    result = subprocess.run([sys.executable, str(SCRIPT), str(logs), "--format", "json"],
                            check=True, capture_output=True, text=True)
    data = json.loads(result.stdout)
    assert data["summary"]["binary_scores"] == {"TP": 1}
    assert data["summary"]["binary_committed"] == 1
    assert data["summary"]["binary_total"] == 3
    assert {row["item"]: row["status"] for row in data["rows"]} == {
        "finished": "completed_log", "failed": "process_error",
        "unrecorded": "process_outcome_missing",
    }


def test_nonbinary_abstention_is_not_in_binary_denominator():
    row = parse_log("quantity.txt", "DEFERRED verdict: abstain — item quantity\n"
                    "Ground truth: two permits → non-binary gold\nScore: ABSTAIN\n", 100, 0)
    assert summarize([row])["scores"] == {"ABSTAIN": 1}
    assert summarize([row])["binary_scores"] == {}
    assert summarize([row])["binary_total"] == 0


def test_preview_and_multiple_ordinary_verdicts_never_receive_scores():
    preview = "Materiality + proof-trust dry-run: release_allowed=true; preview_verdict=yes\n"
    row = parse_log("preview.log", preview + "Score: TP\n", 100, 0)
    assert row.status == "incomplete" and row.score == ""
    assert row.proof_trust_release_allowed is True
    row = parse_log("combined.log", approval("first") + approval("second"), 100, 0)
    assert row.status == "ambiguous_log" and row.score == ""
    assert summarize([row])["binary_committed"] == 0


def test_inconsistent_score_cannot_turn_abstention_into_true_negative():
    row = parse_log("case.log", "DEFERRED verdict: abstain — item case\n"
                    "Ground truth: no → ABSTENTION\nScore: TN\n", 100, 0)
    assert row.status == "inconsistent_score" and row.score == ""
    assert summarize([row])["binary_committed"] == 0


def test_old_log_retains_unknown_exit_and_blank_target_in_csv():
    row = parse_log("case.log", approval("case"), 100)
    assert row.status == "completed_log" and row.returncode is None
    assert row.target_status == "" and not row.solver_reached
    assert summarize([row])["returncode_unknown"] == 1
    output = list(csv.DictReader(io.StringIO(render([row], "csv"))))
    assert output[0]["item"] == "case" and output[0]["score"] == "TP"
    assert output[0]["target_status"] == "" and output[0]["returncode"] == ""


def test_cli_does_not_overwrite_input_logs(tmp_path):
    log = tmp_path / "case.txt"
    original = approval("case")
    log.write_text(original)
    result = subprocess.run([sys.executable, str(SCRIPT), str(log), "-o", str(log)],
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert "overwrite an input log" in result.stderr
    assert log.read_text() == original


@pytest.mark.parametrize("outcome", [{"returncode": True}, {"returncode": 0, "complete": "false"}])
def test_malformed_process_outcome_is_rejected(tmp_path, outcome):
    (tmp_path / "case.txt").write_text(approval("case"))
    (tmp_path / "process_outcomes.json").write_text(json.dumps({"case": outcome}))
    with pytest.raises(ValueError, match="invalid"):
        read_logs([tmp_path])
