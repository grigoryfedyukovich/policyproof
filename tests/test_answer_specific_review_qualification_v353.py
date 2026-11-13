"""The V3.5.3 six-review harness freezes requests before replies and replies before score."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_answer_specific_original_target_v353 import _custom_bundle

from bench import answer_specific_experiment_registration_v353 as R
from bench import answer_specific_review_qualification_v353 as Q

ROOT = Path(__file__).resolve().parents[1]


def _registration():
    return {
        "protocol": R.PROTOCOL,
        "run_id": "v353-six-review-development",
        "requested_model": "gpt-6-sol",
        "source_snapshot_identity": "frozen-v352-pilot-snapshots",
        "source_exposure": "exposed_development",
        "attempt_budget_per_job": 1,
        "maximum_review_calls": 6,
    }


def _requests():
    shapes = [
        dict(activations=2, answer="yes", uncertainty="Unknown atomic restriction fact 1."),
        dict(ordinary=3, answer="no", uncertainty="Unknown ordinary prerequisites 2."),
        dict(activations=1, overrides=1, answer="yes"),
        dict(ordinary=1, answer="no", uncertainty="Unknown ordinary purpose 4."),
        dict(activations=2, answer="yes", uncertainty="Material restriction fact 5."),
        dict(activations=1, overrides=1, answer="no", uncertainty="Unreported grant 6."),
    ]
    requests = {}
    for key, shape in zip(Q.JOB_KEYS, shapes, strict=True):
        _, _, request = _custom_bundle(**shape)
        requests[key] = request
    assert len({item["request_sha256"] for item in requests.values()}) == 6
    return requests


def test_prepare_freezes_exactly_six_requests_launchers_and_registration_owned_exposure(tmp_path):
    root = tmp_path / "qualification"
    manifest = Q.prepare_qualification(
        root,
        _requests(),
        _registration(),
        python=Path(sys.executable),
        repo_root=ROOT,
    )
    assert len(manifest["jobs"]) == 6
    assert manifest["source_exposure_metadata"] == {
        "source_exposure": "exposed_development",
        "locally_unused_issuer_policy_families": False,
    }
    assert [row["origin"] for row in manifest["jobs"]].count("real_parent") == 4
    assert [row["origin"] for row in manifest["jobs"]].count("authored_challenge") == 2
    Q.verify_pre_dispatch(root)


def test_first_response_capture_is_exclusive_and_all_six_must_freeze_before_score(tmp_path):
    root = tmp_path / "qualification"
    manifest = Q.prepare_qualification(
        root,
        _requests(),
        _registration(),
        python=Path(sys.executable),
        repo_root=ROOT,
    )
    first = manifest["jobs"][0]
    first_dir = root / "jobs" / first["job_id"]
    subprocess.run(
        ["sh", str(first_dir / "capture-reply.sh")], input=b'{"first":true}', check=True
    )
    with pytest.raises(ValueError, match="all six"):
        Q.freeze_all_replies(root)

    for index, job in enumerate(manifest["jobs"][1:], start=1):
        job_dir = root / "jobs" / job["job_id"]
        payload = json.dumps({"reply": index}, sort_keys=True).encode()
        subprocess.run(["sh", str(job_dir / "capture-reply.sh")], input=payload, check=True)
    frozen = Q.freeze_all_replies(root)
    assert len(frozen["responses"]) == 6
    Q.verify_reply_freeze(root)

    response = first_dir / "response.json"
    before = response.read_bytes()
    second = subprocess.run(
        ["sh", str(first_dir / "capture-reply.sh")], input=b"replacement", capture_output=True
    )
    assert second.returncode == 2 and response.read_bytes() == before


def test_request_or_reply_tampering_is_detected(tmp_path):
    root = tmp_path / "qualification"
    manifest = Q.prepare_qualification(
        root,
        _requests(),
        _registration(),
        python=Path(sys.executable),
        repo_root=ROOT,
    )
    job = manifest["jobs"][0]
    request = root / "jobs" / job["job_id"] / "request.json"
    request.write_bytes(request.read_bytes() + b" ")
    with pytest.raises(ValueError, match="request bytes changed"):
        Q.verify_pre_dispatch(root)


def test_wrong_model_or_wrong_source_exposure_cannot_be_registered(tmp_path):
    requests = _requests()
    bad_model = _registration()
    bad_model["requested_model"] = "other-model"
    with pytest.raises(ValueError, match="gpt-6-sol"):
        Q.prepare_qualification(
            tmp_path / "bad-model",
            requests,
            bad_model,
            python=Path(sys.executable),
            repo_root=ROOT,
        )
    bad_exposure = _registration()
    bad_exposure["source_exposure"] = "locally_unused_source"
    with pytest.raises(ValueError, match="exposed development"):
        Q.prepare_qualification(
            tmp_path / "bad-exposure",
            requests,
            bad_exposure,
            python=Path(sys.executable),
            repo_root=ROOT,
        )
