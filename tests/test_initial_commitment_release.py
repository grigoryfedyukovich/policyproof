"""Real initial bundle controls, without invoking model workers."""

import copy

import pytest
import test_source_observation_profile as fixture

from bench import initial_commitment_release as release


def finalize(tmp_path, **kwargs):
    out, public, target, _ = fixture.prepared(tmp_path, **kwargs)
    payload = release.profile._read(out / "request.json")["payload"]
    result = release.finalize(
        public,
        target,
        payload["source_condition_contract"],
        payload["observation_profile"],
        tmp_path / "initial",
    )
    return result, public, target


def test_qualified_initial_releases_without_repair(tmp_path):
    result, public, target = finalize(tmp_path)
    assert result["answer"] == "no"
    assert result["finalization"]["status"] == "released"
    assert result["finalization"]["model_calls"] == 0
    assert result["protocol"] == release.FORMAT
    assert not (tmp_path / "repair/response.json").exists()
    release.profile.verify_certificate(public, result["candidate"], target, result["certificate"])
    assert (
        release.finalize(
            public,
            target,
            release.profile._read(tmp_path / "contract.json"),
            release.profile._read(tmp_path / "profile.json"),
            tmp_path / "initial",
        )
        == result
    )


@pytest.mark.parametrize("kwargs", [dict(omit_game=True), dict(contradict_books=True)])
def test_defective_initials_require_repair_and_never_release(tmp_path, kwargs):
    result, *_ = finalize(tmp_path, **kwargs)
    assert result["answer"] == "abstain" and "certificate" not in result
    assert result["finalization"]["repair_required"]
    assert result["source_repair_feedback"]["source_repair_agenda"]


def test_changed_initial_capture_is_rejected(tmp_path):
    fixture.prepared(tmp_path)
    path = tmp_path / "initial/captured-response.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="artifact changed"):
        release.finalize(
            release.profile._read(tmp_path / "public.json"),
            release.profile._read(tmp_path / "target.json"),
            release.profile._read(tmp_path / "contract.json"),
            release.profile._read(tmp_path / "profile.json"),
            tmp_path / "initial",
        )


def test_two_point_proof_requires_decisive_worlds_not_output_nondeterminism():
    parent = fixture.case()[3]
    unknown = [dict(kind="primitive_fact", affected_symbol_ids=["video_game"])]
    # Remove all implications: a free decision must not become a meaningful abstention.
    ambiguous = copy.deepcopy(parent)
    ambiguous["rules"] = []
    assert release.uncertainty_witnesses(ambiguous, unknown, 2000)["status"] == "unproved"
    assert release.uncertainty_witnesses(parent, [], 2000)["status"] == "unproved"


def test_relevant_unknown_has_decisive_counterworlds_with_other_facts_fixed():
    parent = copy.deepcopy(fixture.case()[3])
    parent["premise"] = dict(op="bool", bool_value=True)
    parent["rules"] = [
        dict(
            rule_id="synthetic_equivalence",
            evidence=[],
            assertion=dict(
                op="eq",
                left=dict(op="ref", symbol_id="eligible"),
                right=dict(op="ref", symbol_id="advertising"),
            ),
        )
    ]
    unknown = [dict(kind="primitive_fact", affected_symbol_ids=["advertising"])]
    proof = release.uncertainty_witnesses(parent, unknown, 2000)
    assert proof["status"] == "proved" and proof["changed_symbols"] == ["advertising"]
    yes, no = [x["primitive_facts"] for x in proof["worlds"]]
    assert yes["video_game"] == no["video_game"]
    assert yes["only_books"] == no["only_books"]


def test_changed_profile_or_source_binding_is_rejected(tmp_path):
    fixture.prepared(tmp_path)
    public, target, rule, scoped = [
        release.profile._read(tmp_path / (n + ".json"))
        for n in ("public", "target", "contract", "profile")
    ]
    scoped["scope_reviews"] = []
    with pytest.raises(ValueError):
        release.finalize(public, target, rule, scoped, tmp_path / "initial")


def test_possible_source_override_blocks_a_mathematical_negative(tmp_path):
    _, public, target, parent = fixture.prepared(tmp_path)
    rule = release.profile._read(tmp_path / "contract.json")["contract"]
    rule["source_issues"][0].update(effect_class="possible_override", restriction=None)
    source = release.native._source_request(public, target)
    sealed = release.native.contracts.seal_contract(public, target, parent, source, rule)
    prior = release.profile._read(tmp_path / "profile.json")
    scoped = release.profile.seal_profile(
        public,
        target,
        parent,
        sealed,
        prior["original_observation_contract"],
        prior["scope_reviews"],
    )
    result = release.finalize(public, target, sealed, scoped, tmp_path / "initial")
    assert result["mathematical_answer"] == "no"
    assert result["answer"] == "abstain" and "certificate" not in result
    assert result["finalization"]["repair_required"]
