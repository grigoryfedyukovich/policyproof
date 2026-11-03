import json
import subprocess
import sys
from pathlib import Path

import test_commitment_repair_v3 as fixture

from bench import policyproof_profiles as profiles


def test_pinned_source_owned_profile_executes_without_modifying_v3(tmp_path):
    root = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    profiles.materialize("commitment-repair-034-v31", runtime, repo_root=root)
    public, parent = fixture.paths(tmp_path)
    job = tmp_path / "job"
    cmd = [sys.executable, "-B", str(runtime / "bench/commitment_repair_v31.py")]
    subprocess.run(
        [
            *cmd,
            "prepare",
            "--public",
            str(public),
            "--parent",
            str(parent),
            "--development",
            "--out",
            str(job),
        ],
        check=True,
        capture_output=True,
    )
    (job / "response.json").write_text(json.dumps(fixture.proposal()))
    subprocess.run([*cmd, "collect", "--out", str(job)], check=True, capture_output=True)
    result = json.loads((job / "result.json").read_bytes())
    assert result["applied"] and result["answer"] == "yes"
    assert result["protocol"] == "quote-authored-commitment-repair-v3.1"
    assert (
        "bench/commitment_repair_v31.py"
        in json.loads((job / "registration.json").read_bytes())["source_identity"]["files"]
    )
    assert profiles.verify_runtime("commitment-repair-034-v31", runtime, repo_root=root)["verified"]
