"""Real native OPEN recovery and comparison integrity, without model calls."""

import hashlib

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as targets
import test_commitment_repair_v35 as authoring

from bench import commitment_repair_v38 as historical
from bench import commitment_repair_v39 as native
from bench import recovery_comparison as comparison


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    comparison.write(path, value)
    return path


def snapshot(directory):
    return {
        str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in directory.rglob("*")
        if path.is_file()
    }


def initial_bundle(tmp_path, *, engine=native, malformed=False):
    public = write(tmp_path / "public.json", booking.PUBLIC)
    target = write(tmp_path / "target.json", targets.sealed())
    directory = tmp_path / "initial"
    engine.prepare(
        public,
        None,
        target,
        directory,
        requested_model="synthetic-no-model-call",
        development=True,
    )
    write(directory / "response.json", {} if malformed else authoring.initial(open_parent=True))
    engine.collect(directory)
    return public, target, directory


def prepared(tmp_path, **kwargs):
    public, target, initial = initial_bundle(tmp_path, **kwargs)
    directory = tmp_path / "comparison"
    manifest = comparison.prepare_case(
        public,
        target,
        directory,
        case_id="synthetic-booking",
        requested_model="synthetic-no-model-call",
        initial_job=initial,
    )
    return directory, manifest, initial


def correction():
    return dict(
        action="edit",
        intent="correct",
        defect_kind="observation_support",
        reason="Ground the card status supplied in the question.",
        evidence=[dict(source="question", quote="my current card")],
        observation_operations=[
            dict(
                operation="add",
                observation=authoring.initial()["observations"][1],
                reason="The question explicitly supplies the current-card fact.",
            )
        ],
        uncertainties=[],
        uncertainty_reason=dict(
            reason="Resolve the declared unknown using the question.",
            evidence=[dict(source="question", quote="my current card")],
        ),
    )


def fill(directory, *, direct=None):
    write(directory / "targeted" / "response.json", correction())
    write(directory / "reconstruction" / "response.json", authoring.initial())
    write(
        directory / "direct" / "response.json",
        direct
        or dict(
            answer="yes",
            rationale="The described member has a current card.",
            evidence=[dict(source="question", quote="my current card")],
        ),
    )


def test_open_parent_recovers_with_new_certificate_and_direct_stays_uncertified(tmp_path):
    directory, manifest, initial = prepared(tmp_path)
    before = snapshot(initial)
    assert comparison.read(initial / "result.json")["answer"] == "abstain"
    assert not (initial / "certificate.json").exists()
    assert manifest["arms"]["targeted"]["kind"] == "repair"
    request = comparison.read(directory / "targeted" / "request.json")
    assert request["payload"]["certificate"] is None
    fill(directory)
    results = comparison.collect_case(directory)
    assert results["arms"]["targeted"]["answer"] == "yes"
    assert results["arms"]["targeted"]["certified"]
    assert results["arms"]["reconstruction"]["certified"]
    assert results["arms"]["direct"]["answer"] == "yes"
    assert not results["arms"]["direct"]["certified"]
    scored = comparison.score_case(directory, reference="yes", baseline_answer="abstain")
    assert all(a["transition"] == "abstain_to_correct" for a in scored["arms"].values())
    assert snapshot(initial) == before
    completed = snapshot(directory)
    assert comparison.collect_case(directory) == results
    assert snapshot(directory) == completed


@pytest.mark.parametrize("kwargs", [{"engine": historical}, {"malformed": True}])
def test_foreign_or_invalid_initial_routes_fresh_without_inherited_authority(tmp_path, kwargs):
    directory, manifest, initial = prepared(tmp_path, **kwargs)
    assert manifest["arms"]["targeted"]["kind"] == "initial"
    request = comparison.read(directory / "targeted" / "request.json")
    assert request["payload"]["parent"] is None
    assert request["payload"]["certificate"] is None
    assert "authoring_view" not in request["payload"]
    assert "ineligible" in manifest["routing"]
    assert initial.exists()


def test_missing_arm_prevents_collection_of_any_arm(tmp_path):
    directory, _, _ = prepared(tmp_path)
    write(directory / "targeted" / "response.json", correction())
    with pytest.raises(FileNotFoundError):
        comparison.collect_case(directory)
    assert not (directory / "response-freeze.json").exists()
    assert not (directory / "targeted" / "result.json").exists()
    with pytest.raises(FileNotFoundError):
        comparison.score_case(directory, reference="yes", baseline_answer="abstain")


@pytest.mark.parametrize(
    "bad_quote", ["not in source", "Members with a current card may book a room."]
)
def test_direct_citation_must_belong_to_named_source(tmp_path, bad_quote):
    directory, _, _ = prepared(tmp_path)
    fill(
        directory,
        direct=dict(
            answer="yes",
            rationale="Invalid citation must not count as a valid direct answer.",
            evidence=[dict(source="question", quote=bad_quote)],
        ),
    )
    result = comparison.collect_case(directory)
    assert result["arms"]["direct"]["answer"] == "abstain"
    assert result["arms"]["direct"]["disposition"] == "DIRECT_REJECTED"


@pytest.mark.parametrize("target", ["request", "raw", "result", "completion"])
def test_frozen_inputs_raws_and_derived_answers_cannot_change(tmp_path, target):
    directory, _, _ = prepared(tmp_path)
    fill(directory)
    comparison.collect_case(directory)
    if target == "request":
        path = directory / "targeted" / "request.json"
        path.write_bytes(path.read_bytes() + b"\n")
    elif target == "raw":
        path = directory / "direct" / "response.json"
        path.write_bytes(path.read_bytes() + b"\n")
    elif target == "result":
        path = directory / "direct" / "result.json"
        result = comparison.read(path)
        result["answer"] = "no"
        path.write_bytes(native.canonical(result))
    else:
        path = directory / "comparison-result.json"
        result = comparison.read(path)
        result["arms"]["targeted"]["answer"] = "no"
        path.write_bytes(native.canonical(result))
    with pytest.raises(ValueError):
        comparison.score_case(directory, reference="yes", baseline_answer="abstain")


def test_undetermined_binary_release_is_wrong_and_references_never_enter_requests(tmp_path):
    directory, _, _ = prepared(tmp_path)
    requests = {arm: (directory / arm / "request.json").read_bytes() for arm in comparison.ARMS}
    fill(directory)
    comparison.collect_case(directory)
    scores = comparison.score_case(directory, reference="undetermined", baseline_answer="abstain")
    assert all(a["outcome"] == "wrong" for a in scores["arms"].values())
    assert all(not a["appropriate_abstention"] for a in scores["arms"].values())
    assert {
        arm: (directory / arm / "request.json").read_bytes() for arm in comparison.ARMS
    } == requests
    with pytest.raises(ValueError, match="invalid reference"):
        comparison.score_case(directory, reference="maybe", baseline_answer="abstain")


def test_hardened_collection_does_not_count_errorful_parent_fallback_as_clean_release(tmp_path):
    public = write(tmp_path / "public.json", booking.PUBLIC)
    target = write(tmp_path / "target.json", targets.sealed())
    initial = tmp_path / "initial"
    native.prepare(public, None, target, initial, requested_model="synthetic", development=True)
    write(initial / "response.json", authoring.initial())
    native.collect(initial)
    directory = tmp_path / "comparison"
    comparison.prepare_case(
        public,
        target,
        directory,
        case_id="synthetic",
        requested_model="synthetic",
        initial_job=initial,
    )
    fill(directory)
    # This is malformed as a retain request. Native preserves the mathematically
    # valid parent, but the comparison must expose the failed clean-release gate.
    path = directory / "targeted" / "response.json"
    path.write_bytes(native.canonical(dict(action="retain", certificate_sha256="0" * 64)))
    result = comparison.collect_case(directory)["arms"]["targeted"]
    assert result["native_answer"] == "yes"
    assert result["certificate_replayed"]
    assert not result["certified"]
    assert result["answer"] == "abstain"
