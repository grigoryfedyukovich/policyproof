"""Bounded two-scope V3.5.4 development registration and V3.5.3 review handoff."""

import copy
import sys

import pytest
from test_answer_specific_entailment_check_v354 import (
    abstain_reply,
    binary_reply,
    setup,
)
from test_answer_specific_original_target_v343 import citations, raw
from test_answer_specific_original_target_v353 import _review_base

from bench import answer_specific_entailment_development_v354 as D
from bench import answer_specific_experiment_io as IO
from bench import answer_specific_original_target_v353 as P


def frozen_jobs():
    bundle1, frozen1, request1 = setup()
    bundle2, frozen2, request2 = setup(two=True)
    return {
        "aic_image_designation_only": {
            "bundle": bundle1,
            "frozen_abstention_result": frozen1,
            "request": request1,
        },
        "aic_image_designation_and_clearance": {
            "bundle": bundle2,
            "frozen_abstention_result": frozen2,
            "request": request2,
        },
    }


def registration(jobs):
    return {
        "protocol": D.REGISTRATION_PROTOCOL,
        "run_id": "v354-aic-two-scope-development",
        "requested_model": "gpt-6-sol",
        "source_snapshot_identity": jobs["aic_image_designation_only"]["request"][
            "source_snapshot_identity"
        ],
        "source_exposure": "exposed_development",
        "proposal_jobs": 2,
        "conditional_binary_reviews": 2,
        "maximum_new_model_calls": 4,
        "attempts_per_stage": 1,
        "qualification_reuse": "exact_native_replay_only",
        "current_run_unused_slots_reassigned": False,
    }


def prepare(tmp_path):
    jobs = frozen_jobs()
    root = tmp_path / "development"
    manifest = D.prepare_development(
        root,
        jobs,
        registration(jobs),
        python=copy.copy(__import__("pathlib").Path(sys.executable).absolute()),
        repo_root=__import__("pathlib").Path(__file__).parents[1].absolute(),
    )
    return jobs, root, manifest


def proposal_dir(root, manifest, key):
    row = next(item for item in manifest["jobs"] if item["job_key"] == key)
    return root / "jobs" / row["job_id"], row


def test_registration_freezes_exact_two_jobs_and_four_call_ceiling(tmp_path):
    jobs, root, manifest = prepare(tmp_path)
    D.verify_frozen(root)
    assert manifest["proposal_jobs"] == 2
    assert manifest["conditional_binary_reviews"] == 2
    assert manifest["maximum_new_model_calls"] == 4
    assert manifest["current_run_unused_slots_reassigned"] is False
    assert [row["scope"] for row in manifest["jobs"]] == [
        "image_designation_only",
        "image_designation_and_clearance",
    ]
    assert all(
        (root / "jobs" / row["job_id"] / "response.json").exists() is False
        for row in manifest["jobs"]
    )
    assert jobs["aic_image_designation_only"]["request"]["reference_labels_supplied"] is False


def test_only_binary_proposal_creates_unchanged_v353_review(tmp_path):
    jobs, root, manifest = prepare(tmp_path)
    first_dir, first_row = proposal_dir(root, manifest, "aic_image_designation_only")
    second_dir, second_row = proposal_dir(root, manifest, "aic_image_designation_and_clearance")

    IO.capture_reply(
        first_dir,
        first_row["request_byte_sha256"],
        raw(binary_reply(jobs["aic_image_designation_only"]["request"])),
    )
    request2 = jobs["aic_image_designation_and_clearance"]["request"]
    policy = citations(request2, "policy_text")
    scenario = citations(request2, "scenario")
    two_scope_a = abstain_reply(
        request2,
        assessments=[
            {
                "uncertainty_id": "u000",
                "status": "unsettled_source_record_correspondence",
                "reason": "The image designation correspondence remains unsettled.",
                "evidence_ids": policy + scenario,
                "record_observation_ids": ["r001", "r002"],
                "derivation_ground_indices": [],
                "evidence_request": "Provide image-specific source evidence establishing the designation correspondence.",
            },
            {
                "uncertainty_id": "u001",
                "status": "absent_and_necessary",
                "reason": "Third-party clearance is a separate target conjunct and is unreported.",
                "evidence_ids": policy + scenario,
                "record_observation_ids": [],
                "derivation_ground_indices": [],
                "evidence_request": "Provide the required third-party permissions or evidence that none are required.",
            },
        ],
    )
    IO.capture_reply(second_dir, second_row["request_byte_sha256"], raw(two_scope_a))

    state = D.prepare_pending_reviews(
        root,
        python=__import__("pathlib").Path(sys.executable).absolute(),
        repo_root=__import__("pathlib").Path(__file__).parents[1].absolute(),
    )
    by_key = {row["job_key"]: row for row in state["jobs"]}
    assert by_key["aic_image_designation_only"]["review_prepared"] is True
    assert by_key["aic_image_designation_and_clearance"]["review_prepared"] is False

    link = __import__("json").loads((first_dir / "review-link.json").read_text())
    review_request = __import__("json").loads(
        (root / "reviews" / link["review_job_id"] / "request.json").read_text()
    )
    assert review_request["protocol"] == P.REVIEW_PROTOCOL
    proposal_result = __import__("json").loads((first_dir / "proposal-result.json").read_text())
    expected = P.prepare_review_request(
        jobs["aic_image_designation_only"]["bundle"], proposal_result["proposal_result"]
    )
    assert review_request == expected


def test_valid_retain_review_releases_binary_and_control_remains_abstain(tmp_path):
    jobs, root, manifest = prepare(tmp_path)
    first_dir, first_row = proposal_dir(root, manifest, "aic_image_designation_only")
    second_dir, second_row = proposal_dir(root, manifest, "aic_image_designation_and_clearance")
    IO.capture_reply(
        first_dir,
        first_row["request_byte_sha256"],
        raw(binary_reply(jobs["aic_image_designation_only"]["request"])),
    )
    request2 = jobs["aic_image_designation_and_clearance"]["request"]
    policy = citations(request2, "policy_text")
    scenario = citations(request2, "scenario")
    IO.capture_reply(
        second_dir,
        second_row["request_byte_sha256"],
        raw(
            abstain_reply(
                request2,
                assessments=[
                    {
                        "uncertainty_id": "u000",
                        "status": "unsettled_source_record_correspondence",
                        "reason": "Image designation correspondence remains unsettled.",
                        "evidence_ids": policy + scenario,
                        "record_observation_ids": [],
                        "derivation_ground_indices": [],
                        "evidence_request": "Provide image-specific source evidence.",
                    },
                    {
                        "uncertainty_id": "u001",
                        "status": "absent_and_necessary",
                        "reason": "Third-party clearance remains unreported.",
                        "evidence_ids": policy + scenario,
                        "record_observation_ids": [],
                        "derivation_ground_indices": [],
                        "evidence_request": "Provide the third-party clearance facts.",
                    },
                ],
            )
        ),
    )
    D.prepare_pending_reviews(
        root,
        python=__import__("pathlib").Path(sys.executable).absolute(),
        repo_root=__import__("pathlib").Path(__file__).parents[1].absolute(),
    )
    link = __import__("json").loads((first_dir / "review-link.json").read_text())
    review_dir = root / "reviews" / link["review_job_id"]
    review_request = __import__("json").loads((review_dir / "request.json").read_text())
    review_reply = _review_base(review_request)
    checked = P.validate_review(
        jobs["aic_image_designation_only"]["bundle"], review_request, raw(review_reply)
    )
    assert checked["status"] == "valid", checked
    assert checked["review_disposition"] == "retain"
    IO.capture_reply(review_dir, link["review_request_byte_sha256"], raw(review_reply))

    report = D.evaluate_development(
        root,
        python=__import__("pathlib").Path(sys.executable).absolute(),
        repo_root=__import__("pathlib").Path(__file__).parents[1].absolute(),
    )
    assert report["actual_model_calls"] == 3
    assert report["retained_yes"] == 1
    assert report["retained_no"] == 0
    assert report["remaining_abstain"] == 1
    assert report["unsafe_binaries"] is None
    assert report["safety_scoring"] == "not_assessed_without_evaluator_references"
    assert report["historical_scores_modified"] is False
    assert report["current_run_unused_slots_reassigned"] is False


def test_invalid_or_missing_review_never_releases_binary(tmp_path):
    jobs, root, manifest = prepare(tmp_path)
    first_dir, first_row = proposal_dir(root, manifest, "aic_image_designation_only")
    IO.capture_reply(
        first_dir,
        first_row["request_byte_sha256"],
        raw(binary_reply(jobs["aic_image_designation_only"]["request"])),
    )
    D.prepare_pending_reviews(
        root,
        python=__import__("pathlib").Path(sys.executable).absolute(),
        repo_root=__import__("pathlib").Path(__file__).parents[1].absolute(),
    )
    report = D.evaluate_development(
        root,
        python=__import__("pathlib").Path(sys.executable).absolute(),
        repo_root=__import__("pathlib").Path(__file__).parents[1].absolute(),
    )
    first = next(row for row in report["jobs"] if row["job_key"] == "aic_image_designation_only")
    assert first["review_status"] == "missing"
    assert first["released_answer"] == "abstain"


def test_frozen_evaluator_input_tamper_breaks_replay(tmp_path):
    _, root, manifest = prepare(tmp_path)
    job_dir, _ = proposal_dir(root, manifest, "aic_image_designation_only")
    frozen = __import__("json").loads((job_dir / "frozen-job.json").read_text())
    frozen["scope"] = "image_designation_and_clearance"
    (job_dir / "frozen-job.json").write_text(__import__("json").dumps(frozen, sort_keys=True))
    with pytest.raises(ValueError):
        D.verify_frozen(root)


def test_registration_rejects_extra_or_missing_scope(tmp_path):
    jobs = frozen_jobs()
    reg = registration(jobs)
    jobs["extra"] = copy.deepcopy(jobs["aic_image_designation_only"])
    with pytest.raises(ValueError):
        D.prepare_development(
            tmp_path / "extra",
            jobs,
            reg,
            python=__import__("pathlib").Path(sys.executable).absolute(),
            repo_root=__import__("pathlib").Path(__file__).parents[1].absolute(),
        )


def test_missing_dispatched_proposal_counts_and_cannot_be_dispatched_again(tmp_path):
    _, root, manifest = prepare(tmp_path)
    row = manifest["jobs"][0]
    D.record_dispatch(root, "proposal", row["job_id"])
    report = D.evaluate_development(
        root,
        python=__import__("pathlib").Path(sys.executable).absolute(),
        repo_root=__import__("pathlib").Path(__file__).parents[1].absolute(),
    )
    assert report["actual_model_calls"] == report["proposal_calls"] == 1
    assert report["status"] == "partial"
    assert report["jobs"][0]["proposal_status"] == "missing"
    with pytest.raises(FileExistsError):
        D.record_dispatch(root, "proposal", row["job_id"])
    with pytest.raises(ValueError, match="unscheduled"):
        D.record_dispatch(root, "proposal", "j-" + "0" * 24)


def test_pending_binary_review_stays_partial_and_missing_review_attempt_counts(tmp_path):
    jobs, root, manifest = prepare(tmp_path)
    first_dir, first = proposal_dir(root, manifest, "aic_image_designation_only")
    second_dir, second = proposal_dir(root, manifest, "aic_image_designation_and_clearance")
    IO.capture_reply(
        first_dir,
        first["request_byte_sha256"],
        raw(binary_reply(jobs[first["job_key"]]["request"])),
    )
    reply = abstain_reply(jobs[second["job_key"]]["request"])
    other = copy.deepcopy(reply["missing_fact_assessments"][0])
    other.update(uncertainty_id="u001", record_observation_ids=[])
    reply["missing_fact_assessments"].append(other)
    IO.capture_reply(second_dir, second["request_byte_sha256"], raw(reply))
    options = {
        "python": __import__("pathlib").Path(sys.executable).absolute(),
        "repo_root": __import__("pathlib").Path(__file__).parents[1].absolute(),
    }
    report = D.evaluate_development(root, **options)
    assert report["status"] == "partial"
    assert report["actual_model_calls"] == 2
    assert report["jobs"][0]["review_status"] == "missing"
    link = __import__("json").loads((first_dir / "review-link.json").read_text())
    D.record_dispatch(root, "review", link["review_job_id"])
    report = D.evaluate_development(root, **options)
    assert report["status"] == "partial"
    assert report["actual_model_calls"] == 3
    assert report["jobs"][0]["review_call"] is True
    assert report["jobs"][0]["released_answer"] == "abstain"
    with pytest.raises(FileExistsError):
        D.record_dispatch(root, "review", link["review_job_id"])
