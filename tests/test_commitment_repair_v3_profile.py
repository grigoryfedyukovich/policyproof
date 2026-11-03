"""Execute the declared quote-authoring profile, not live source imports."""

import json
import subprocess
import sys
from pathlib import Path

import test_commitment_repair as fixture
import test_commitment_repair_v3 as author

from bench import policyproof_profiles as profiles

ROOT = Path(__file__).resolve().parents[1]


def test_materialized_profile_collects_semantic_body_without_envelope(tmp_path):
    runtime = tmp_path / "runtime"
    profiles.materialize("commitment-repair-034-v3", runtime, repo_root=ROOT)
    public, parent = author.paths(tmp_path)
    job = tmp_path / "job"
    command = [sys.executable, "-B", str(runtime / "bench/commitment_repair_v3.py")]
    subprocess.run(
        [
            *command,
            "prepare",
            "--public",
            str(public),
            "--parent",
            str(parent),
            "--out",
            str(job),
            "--development",
        ],
        check=True,
        capture_output=True,
    )
    (job / "response.json").write_text(json.dumps(author.proposal()))
    subprocess.run([*command, "collect", "--out", str(job)], check=True, capture_output=True)
    result = json.loads((job / "result.json").read_bytes())
    assert result["applied"] and result["answer"] == "yes"
    assert result["transition_receipt"]["prior_disposition"] == "retained"
    assert profiles.verify_runtime("commitment-repair-034-v3", runtime, repo_root=ROOT)["verified"]


def test_profile_freezes_source_only_consensus_before_generation(tmp_path):
    runtime = tmp_path / "runtime"
    profiles.materialize("commitment-repair-034-v3", runtime, repo_root=ROOT)
    public = tmp_path / "public.json"
    public.write_text(json.dumps(fixture.PUBLIC))
    command = [sys.executable, "-B", str(runtime / "bench/commitment_repair_v3.py")]
    jobs = []
    for reviewer in ("a", "b"):
        job = tmp_path / reviewer
        subprocess.run(
            [
                *command,
                "prepare-review",
                "--public",
                str(public),
                "--reviewer-id",
                reviewer,
                "--independent",
                "--out",
                str(job),
            ],
            check=True,
            capture_output=True,
        )
        (job / "response.json").write_text(json.dumps(author.review()))
        subprocess.run([*command, "collect", "--out", str(job)], check=True, capture_output=True)
        jobs.append(str(job))
    paths = tmp_path / "jobs.json"
    paths.write_text(json.dumps(jobs))
    cohort, initial = tmp_path / "cohort", tmp_path / "initial"
    subprocess.run(
        [*command, "freeze-cohort", "--jobs", str(paths), "--out", str(cohort)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            *command,
            "prepare-generation",
            "--cohort",
            str(cohort),
            "--case",
            fixture.PUBLIC["id"],
            "--out",
            str(initial),
        ],
        check=True,
        capture_output=True,
    )
    request = json.loads((initial / "request.json").read_bytes())
    assert set(request["payload"]) == {"public", "cohort_sha256"}
    assert "reference" not in request["payload"]
