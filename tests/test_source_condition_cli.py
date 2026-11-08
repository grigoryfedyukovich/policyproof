"""The documented source-condition commands work without an ambient PYTHONPATH."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "script",
    [
        "commitment_repair_v40.py",
        "commitment_repair_v41.py",
        "source_condition_contract.py",
        "source_condition_contract_v2.py",
        "source_condition_regression.py",
        "source_condition_regression_v2.py",
        "source_observation_profile.py",
    ],
)
def test_documented_script_can_start_outside_repository(script, tmp_path):
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, "-B", str(ROOT / "bench" / script), "--help"],
        cwd=tmp_path,
        env=environment,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
