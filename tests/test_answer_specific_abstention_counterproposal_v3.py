"""Generator self-assessment is advisory; independent reviews retain release authority."""

import copy
import json
from pathlib import Path

import pytest
import test_answer_specific_original_target_v353 as helpers
from test_answer_specific_original_target_v343 import answer_payload, citations, raw
from test_answer_specific_source_gap_review_v1 import finding
from test_answer_specific_source_gap_review_v1 import reply as gap_reply

from bench import answer_specific_abstention_counterproposal_v2 as V2
from bench import answer_specific_abstention_counterproposal_v3 as E
from bench import answer_specific_reference_v3 as R


@pytest.fixture(autouse=True)
def opaque_fixture_identity(monkeypatch):
    original = helpers.frozen

    def frozen():
        req, bound = original()
        new = R.prepare_target_request(
            {**req["public"], "id": "c-" + "b" * 24}, protocol=R.TARGET_PROTOCOL_V3
        )
        value = R.validate_target_qualification(new, raw(bound["qualification"]))
        assert value["status"] == "valid"
        return new, value

    monkeypatch.setattr(helpers, "frozen", frozen)
    monkeypatch.setattr(E, "_runtime", lambda: {"test-runtime": "frozen"})
    monkeypatch.setattr(V2, "_runtime", lambda: {"test-runtime": "frozen"})


def trial(tmp_path, module=E, *, root_name="trial", initial_uncertainty=False):
    bundle, _, req = helpers._custom_bundle()
    initial = answer_payload(bundle["requests"]["original"], "abstain")
    if initial_uncertainty:
        initial["uncertainties"] = [
            {
                "kind": "missing_fact",
                "description": "A still unreported fact.",
                "evidence_ids": citations(req, "question") + citations(req, "scenario"),
                "affected_ground_indices": [],
            }
        ]
    root = tmp_path / root_name
    initial_raw = raw(initial)
    seal = module.create_trial(
        root,
        bundle,
        initial_raw,
        source_findings=[finding(req)],
        enabled=True,
        source_observations=[
            {"value": "no", "reason": "A source reviewer supports NO."},
            {"value": "unresolved", "reason": "Another reviewer disputes it."},
        ],
    )
    return root, seal, bundle, initial_raw


def counterproposal_reply(
    bundle,
    initial_raw,
    *,
    yes_assessment="supported_argument",
    no_assessment="supported_argument",
    endorsement="abstain",
    preserve_uncertainties=True,
):
    initial = json.loads(initial_raw)
    yes = answer_payload(bundle["requests"]["original"], "yes")
    no = answer_payload(bundle["requests"]["original"], "no")
    if preserve_uncertainties:
        yes["uncertainties"] = copy.deepcopy(initial["uncertainties"])
        no["uncertainties"] = copy.deepcopy(initial["uncertainties"])
    return {
        "yes_counterproposal": {
            "polarity": "yes",
            "assessment": yes_assessment,
            "assessment_reason": "This is the strongest source-cited affirmative hypothesis.",
            "proposal": yes,
        },
        "no_counterproposal": {
            "polarity": "no",
            "assessment": no_assessment,
            "assessment_reason": "This is the strongest source-cited negative hypothesis.",
            "proposal": no,
        },
        "model_endorsement": endorsement,
        "endorsement_reason": "The paired hypotheses remain provisional pending review.",
    }


def generate(module, root, seal, bundle, initial_raw, **kwargs):
    payload = counterproposal_reply(bundle, initial_raw, **kwargs)
    module.capture_reply(root, seal, "counterproposals", raw(payload))
    return payload, module.advance(root, seal)


def review_bytes(
    state, stage, *, reject_native=False, gap_kind="unsupported_alternative", relation="faithful"
):
    request = json.loads((Path(state["pending"][stage]) / "request.json").read_text())
    if stage.endswith("native_review"):
        candidate = request["frozen_candidate"]["answer"]
        truth = None
        if reject_native:
            truth = "no" if candidate == "yes" else "yes"
        reply = helpers._review_base(
            request, decision="reject" if reject_native else "retain", truth=truth
        )
        if candidate == "no":
            policy = citations(request, "policy_text")
            context = citations(request, "question") + citations(request, "scenario")
            reply["decisive_negative_branch"] = {
                "status": "supported",
                "route_kind": "direct_denial",
                "exception_id": None,
                "activation_fact_ids": [],
                "override_fact_ids": [],
                "reason": "The source directly decides the negative target for this fixture.",
                "evidence_ids": policy + context,
            }
        reply["source_caveat_assessments"] = {
            notice["notice_id"]: {
                "role": "explicit_prerequisite",
                "predicate_id": notice["code_owned_predicate_id"],
                "predicate_link_evidence_ids": list(notice["policy_evidence_ids"])
                + list(notice["context_evidence_ids"]),
                "role_evidence_ids": notice["policy_evidence_ids"],
                "reason": "Keep the exact source prerequisite visible.",
            }
            for notice in request["source_caveat_presentation"]["notices"]
        }
        return raw(reply)
    return raw(gap_reply(request, kind=gap_kind, relation=relation))


def capture_all_reviews(module, root, seal, state, overrides=None):
    overrides = overrides or {}
    for stage in list(state["pending"]):
        options = overrides.get(stage, {})
        current = module.advance(root, seal)
        module.capture_reply(root, seal, stage, review_bytes(current, stage, **options))
    return module.advance(root, seal)


def test_both_unsupported_hypotheses_and_abstain_endorsement_schedule_all_four_reviews(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(
        E,
        root,
        seal,
        bundle,
        initial_raw,
        yes_assessment="unsupported",
        no_assessment="unsupported",
        endorsement="abstain",
    )
    assert state["status"] == "pending"
    assert set(state["pending"]) == {
        "yes_native_review",
        "yes_gap_review",
        "no_native_review",
        "no_gap_review",
    }
    assert state["candidate_availability"] == {"yes": True, "no": True}
    assert state["retired_review_slots"] == 0
    generated = state["counterproposal_generation"]
    assert generated["generator_supported_polarities"] == []
    assert generated["review_eligible_polarities"] == ["yes", "no"]
    assert generated["model_endorsement"] == "abstain"
    assert generated["counterproposals"]["yes"]["assessment"] == "unsupported"
    assert generated["counterproposals"]["no"]["assessment"] == "unsupported"
    assert len(list((root / "jobs").glob("*/request.json"))) == E.MAXIMUM_RESPONSES


def test_advisory_generator_metadata_cannot_prevent_one_independent_release(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(
        E,
        root,
        seal,
        bundle,
        initial_raw,
        yes_assessment="unsupported",
        no_assessment="unsupported",
        endorsement="no",
    )
    final = capture_all_reviews(
        E,
        root,
        seal,
        state,
        overrides={"no_gap_review": {"relation": "strengthened"}},
    )
    assert final["status"] == "complete"
    assert final["reason"] == "one_counterproposal_independently_retained"
    assert final["candidate_retention"] == {"yes": True, "no": False}
    assert final["empirical_answer"] == "yes"
    assert final["empirical_release_authorized"] is True
    generated = final["counterproposal_generation"]
    assert generated["model_endorsement"] == "no"
    assert generated["generator_supported_polarities"] == []
    assert all(
        generated["counterproposals"][polarity]["assessment"] == "unsupported"
        for polarity in E.POLARITIES
    )


def test_both_independently_retained_hypotheses_still_force_abstention(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(
        E,
        root,
        seal,
        bundle,
        initial_raw,
        yes_assessment="unsupported",
        no_assessment="unsupported",
    )
    final = capture_all_reviews(E, root, seal, state)
    assert final["candidate_retention"] == {"yes": True, "no": True}
    assert final["reason"] == "contradictory_retentions"
    assert final["empirical_answer"] == "abstain"
    assert final["empirical_release_authorized"] is False


def test_no_independently_retained_hypothesis_still_abstains(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(E, root, seal, bundle, initial_raw)
    final = capture_all_reviews(
        E,
        root,
        seal,
        state,
        overrides={
            "yes_gap_review": {"relation": "strengthened"},
            "no_gap_review": {"relation": "strengthened"},
        },
    )
    assert final["candidate_retention"] == {"yes": False, "no": False}
    assert final["reason"] == "no_counterproposal_independently_retained"
    assert final["empirical_answer"] == "abstain"
    assert final["empirical_release_authorized"] is False


@pytest.mark.parametrize("gap_kind", ["unresolved", "material_case_fact", "missing_necessary_rule"])
def test_material_unresolved_judgment_still_blocks_an_otherwise_single_survivor(tmp_path, gap_kind):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(E, root, seal, bundle, initial_raw)
    final = capture_all_reviews(
        E,
        root,
        seal,
        state,
        overrides={"no_gap_review": {"gap_kind": gap_kind}},
    )
    assert final["candidate_retention"] == {"yes": True, "no": False}
    assert final["unresolved_required_judgment"] is True
    assert final["reason"] == "required_judgment_unresolved"
    assert final["empirical_answer"] == "abstain"
    assert final["empirical_release_authorized"] is False
    if gap_kind == "material_case_fact":
        gaps = final["candidate_reviews"]["no"]["gap_review"]["review"]["gaps"]
        assert all(
            {c["answer"] for c in gap["completions"]} == {"yes", "no"} for gap in gaps.values()
        )


def test_review_stage_failure_still_blocks_release_and_cannot_retry(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(E, root, seal, bundle, initial_raw)
    E.record_failure(root, seal, "no_native_review", "provider failed before a reply")
    while True:
        current = E.advance(root, seal)
        if current["status"] != "pending":
            final = current
            break
        stage = next(iter(current["pending"]))
        E.capture_reply(root, seal, stage, review_bytes(current, stage))
    assert final["reason"] == "review_stage_failure"
    assert final["empirical_answer"] == "abstain"
    assert final["empirical_release_authorized"] is False
    assert final["review_failures"]["no_native_review"] == "provider failed before a reply"
    with pytest.raises(ValueError, match="no retry"):
        E.capture_reply(root, seal, "no_native_review", b"{}")


def test_invalid_paired_generation_still_fails_closed_before_reviews(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path, initial_uncertainty=True)
    _, final = generate(
        E,
        root,
        seal,
        bundle,
        initial_raw,
        preserve_uncertainties=False,
    )
    assert final["status"] == "complete"
    assert final["reason"] == "counterproposal_response_invalid"
    assert "initial uncertainty" in final["counterproposal_generation"]["error"]
    assert final["empirical_answer"] == "abstain"
    assert len(list((root / "jobs").glob("*/request.json"))) == 1


def test_v3_keeps_v2_final_release_gate_for_two_reviewed_candidates(tmp_path):
    outcomes = {}
    for module, name in [(V2, "v2"), (E, "v3")]:
        root, seal, bundle, initial_raw = trial(tmp_path, module, root_name=name)
        _, state = generate(module, root, seal, bundle, initial_raw)
        final = capture_all_reviews(
            module,
            root,
            seal,
            state,
            overrides={"no_gap_review": {"relation": "strengthened"}},
        )
        outcomes[name] = {
            key: final[key]
            for key in [
                "reason",
                "candidate_retention",
                "review_failures",
                "unresolved_required_judgment",
                "contradictory_retentions",
                "empirical_answer",
                "empirical_release_authorized",
            ]
        }
    assert outcomes["v3"] == outcomes["v2"]
