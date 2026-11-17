"""Paired YES/NO counterproposals are hypotheses; release remains independently gated."""

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import test_answer_specific_original_target_v353 as helpers
from test_answer_specific_original_target_v343 import answer_payload, citations, raw
from test_answer_specific_review import proposal as legacy_payload
from test_answer_specific_source_gap_review_v1 import finding
from test_answer_specific_source_gap_review_v1 import reply as gap_reply

from bench import answer_specific_abstention_counterproposal_v2 as E
from bench import answer_specific_caveat_review_v1 as C
from bench import answer_specific_reference_v3 as R
from bench import answer_specific_review as L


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


def trial(tmp_path, *, ordinary=0, initial_uncertainty=False):
    bundle, _, req = helpers._custom_bundle(ordinary=ordinary)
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
    root = tmp_path / "trial"
    initial_raw = raw(initial)
    seal = E.create_trial(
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


def generate(root, seal, bundle, initial_raw, **kwargs):
    payload = counterproposal_reply(bundle, initial_raw, **kwargs)
    E.capture_reply(root, seal, "counterproposals", raw(payload))
    return payload, E.advance(root, seal)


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


def capture_all_reviews(root, seal, state, overrides=None):
    overrides = overrides or {}
    for stage in list(state["pending"]):
        options = overrides.get(stage, {})
        E.capture_reply(root, seal, stage, review_bytes(E.advance(root, seal), stage, **options))
    return E.advance(root, seal)


def test_first_response_is_paired_and_endorsement_is_separate_from_polarity(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    first = E.advance(root, seal)
    assert first["maximum_responses"] == 5
    assert set(first["pending"]) == {"counterproposals"}
    request = json.loads((Path(first["pending"]["counterproposals"]) / "request.json").read_text())
    assert "source_observations" not in request
    schema = request["response_schema"]
    assert set(schema["properties"]) == {
        "yes_counterproposal",
        "no_counterproposal",
        "model_endorsement",
        "endorsement_reason",
    }
    assert (
        schema["properties"]["yes_counterproposal"]["properties"]["proposal"]["properties"][
            "answer"
        ]["const"]
        == "yes"
    )
    assert (
        schema["properties"]["no_counterproposal"]["properties"]["proposal"]["properties"][
            "answer"
        ]["const"]
        == "no"
    )
    _, state = generate(root, seal, bundle, initial_raw, endorsement="abstain")
    assert state["counterproposal_generation"]["model_endorsement"] == "abstain"
    assert set(state["pending"]) == {
        "yes_native_review",
        "yes_gap_review",
        "no_native_review",
        "no_gap_review",
    }
    assert all((Path(path) / "request.json").exists() for path in state["pending"].values())
    assert state["empirical_answer"] == "abstain"


def test_one_supported_candidate_can_release_after_both_independent_reviews(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(
        root,
        seal,
        bundle,
        initial_raw,
        yes_assessment="supported_argument",
        no_assessment="unsupported",
        endorsement="abstain",
    )
    assert set(state["pending"]) == {"yes_native_review", "yes_gap_review"}
    assert state["retired_review_slots"] == 2
    final = capture_all_reviews(root, seal, state)
    assert final["status"] == "complete"
    assert final["reason"] == "one_counterproposal_independently_retained"
    assert final["empirical_answer"] == "yes"
    assert final["empirical_release_authorized"] is True
    assert final["candidate_retention"] == {"yes": True, "no": False}
    assert final["counterproposal_generation"]["model_endorsement"] == "abstain"
    assert len(list((root / "jobs").glob("*/response.json"))) == 3


def test_both_retained_counterproposals_force_abstention(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(root, seal, bundle, initial_raw)
    final = capture_all_reviews(root, seal, state)
    assert final["status"] == "complete"
    assert final["reason"] == "contradictory_retentions"
    assert final["candidate_retention"] == {"yes": True, "no": True}
    assert final["contradictory_retentions"] == 1
    assert final["empirical_answer"] == "abstain"
    assert final["empirical_release_authorized"] is False


def test_exactly_one_of_two_resolved_candidates_may_release(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(root, seal, bundle, initial_raw)
    final = capture_all_reviews(
        root,
        seal,
        state,
        overrides={"no_gap_review": {"relation": "strengthened"}},
    )
    assert final["status"] == "complete"
    assert final["reason"] == "one_counterproposal_independently_retained"
    assert final["candidate_retention"] == {"yes": True, "no": False}
    assert final["empirical_answer"] == "yes"


def test_no_retained_candidate_keeps_abstention(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(root, seal, bundle, initial_raw)
    final = capture_all_reviews(
        root,
        seal,
        state,
        overrides={
            "yes_gap_review": {"relation": "strengthened"},
            "no_gap_review": {"relation": "strengthened"},
        },
    )
    assert final["status"] == "complete"
    assert final["reason"] == "no_counterproposal_independently_retained"
    assert final["candidate_retention"] == {"yes": False, "no": False}
    assert final["empirical_answer"] == "abstain"


def test_required_unresolved_judgment_blocks_otherwise_asymmetric_retention(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(root, seal, bundle, initial_raw)
    final = capture_all_reviews(
        root,
        seal,
        state,
        overrides={"no_gap_review": {"gap_kind": "unresolved"}},
    )
    assert final["candidate_retention"]["yes"] is True
    assert final["candidate_retention"]["no"] is False
    assert final["unresolved_required_judgment"] is True
    assert final["reason"] == "required_judgment_unresolved"
    assert final["empirical_answer"] == "abstain"
    assert final["empirical_release_authorized"] is False


def test_inactive_exception_unknown_and_unmapped_atomic_uncertainty_do_not_add_a_new_veto(tmp_path):
    bundle, prop, req = helpers._custom_bundle(
        activations=2, uncertainty="Whether the first restriction activator holds."
    )
    initial = answer_payload(bundle["requests"]["original"], "abstain")
    initial["uncertainties"] = copy.deepcopy(prop["wire_answer"]["uncertainties"])
    initial["uncertainties"][0]["affected_ground_indices"] = []
    root = tmp_path / "inactive"
    seal = E.create_trial(root, bundle, raw(initial), source_findings=[finding(req)], enabled=True)
    _, state = generate(root, seal, bundle, raw(initial), no_assessment="unsupported")
    nr = json.loads((Path(state["pending"]["yes_native_review"]) / "request.json").read_text())
    value = helpers._inactive_exception_reply(nr)
    value["source_caveat_assessments"] = {
        n["notice_id"]: {
            "role": "explicit_exception",
            "predicate_id": n["code_owned_predicate_id"],
            "predicate_link_evidence_ids": list(n["policy_evidence_ids"])
            + list(n["context_evidence_ids"]),
            "role_evidence_ids": n["policy_evidence_ids"],
            "reason": "Retain the atomic unknown while the separate required conjunct is false.",
        }
        for n in nr["source_caveat_presentation"]["notices"]
    }
    assert value["fact_assessments"]["a000"]["status"] == "unknown"
    assert value["candidate_uncertainty_mappings"]["u000"]["status"] == "unsupported"
    native_req = C.prepare_review_request(
        bundle,
        E.advance(root, seal)["counterproposal_generation"]["counterproposals"]["yes"]["proposal"],
    )
    result = C.validate_review(bundle, native_req, raw(value))
    assert result["status"] == "valid" and result["released_answer"] == "yes", result
    assert result["blockers"] == []
    E.capture_reply(root, seal, "yes_native_review", raw(value))
    current = E.advance(root, seal)
    E.capture_reply(root, seal, "yes_gap_review", review_bytes(current, "yes_gap_review"))
    final = E.advance(root, seal)
    assert not final["unresolved_required_judgment"]
    assert final["empirical_answer"] == "yes"


@pytest.mark.parametrize(
    "blocker,field",
    [
        ({"blocker_id": "e000.rule_support", "exception_id": "e000"}, "exception_rule"),
        ({"blocker_id": "alternative_bases.unresolved"}, "alternative_bases"),
        ({"blocker_id": "negative_branch.unestablished"}, "decisive_negative_branch"),
    ],
)
def test_other_native_required_unresolved_blockers_still_block(blocker, field):
    review = {"exception_assessments": {"e000": {"exception_rule": {"status": "supported"}}}}
    if field == "exception_rule":
        review["exception_assessments"]["e000"][field]["status"] = "unresolved"
    else:
        review[field] = {"status": "unresolved"}
    assert E._review_has_unresolved_judgment(
        {"status": "valid", "review": review, "blockers": [blocker]}, {}
    )


def test_two_unsupported_slots_retire_all_reviews_without_forcing_binary(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, final = generate(
        root,
        seal,
        bundle,
        initial_raw,
        yes_assessment="unsupported",
        no_assessment="unsupported",
    )
    assert final["status"] == "complete"
    assert final["reason"] == "no_supported_counterproposal"
    assert final["candidate_availability"] == {"yes": False, "no": False}
    assert final["retired_review_slots"] == 4
    assert final["empirical_answer"] == "abstain"
    assert len(list((root / "jobs").glob("*/request.json"))) == 1


def test_both_slots_must_preserve_every_initial_uncertainty(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path, initial_uncertainty=True)
    _, final = generate(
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


def test_review_stage_failure_is_terminal_abstention_even_if_other_reviews_pass(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(root, seal, bundle, initial_raw)
    E.record_failure(root, seal, "no_native_review", "provider failed before a reply")
    while True:
        current = E.advance(root, seal)
        if current["status"] != "pending":
            final = current
            break
        stage = next(iter(current["pending"]))
        E.capture_reply(root, seal, stage, review_bytes(current, stage))
    assert final["status"] == "complete"
    assert final["reason"] == "review_stage_failure"
    assert final["empirical_answer"] == "abstain"
    assert final["empirical_release_authorized"] is False
    assert final["review_failures"]["no_native_review"] == "provider failed before a reply"
    with pytest.raises(ValueError, match="no retry"):
        E.capture_reply(root, seal, "no_native_review", b"{}")


def test_invalid_review_reply_is_fail_closed_and_preserved(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(root, seal, bundle, initial_raw)
    bad_stage = "no_gap_review"
    E.capture_reply(root, seal, bad_stage, b'{"bad":true}')
    while True:
        current = E.advance(root, seal)
        if current["status"] != "pending":
            final = current
            break
        stage = next(iter(current["pending"]))
        E.capture_reply(root, seal, stage, review_bytes(current, stage))
    assert final["status"] == "complete"
    assert final["reason"] == "review_stage_failure"
    assert final["empirical_answer"] == "abstain"
    assert "no_gap_review" in final["review_failures"]
    result = final["candidate_reviews"]["no"]["gap_review"]
    assert result["status"] == "invalid"
    assert bytes.fromhex(result["raw_hex"]) == b'{"bad":true}'


def test_generation_failure_or_malformed_reply_never_retries(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    E.record_failure(root, seal, "counterproposals", "generation provider failed")
    final = E.advance(root, seal)
    assert final["status"] == "complete" and final["empirical_answer"] == "abstain"
    assert final["reason"] == "counterproposal_stage_failure"
    with pytest.raises(ValueError, match="no retry"):
        E.capture_reply(
            root,
            seal,
            "counterproposals",
            raw(counterproposal_reply(bundle, initial_raw)),
        )

    root2, seal2, _, _ = trial(tmp_path / "other")
    E.capture_reply(root2, seal2, "counterproposals", b'{"bad":true}')
    malformed = E.advance(root2, seal2)
    assert malformed["status"] == "complete"
    assert malformed["reason"] == "counterproposal_response_invalid"
    assert malformed["empirical_answer"] == "abstain"


def test_concurrent_review_captures_preserve_all_four_first_replies(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    _, state = generate(root, seal, bundle, initial_raw)
    payloads = {stage: review_bytes(state, stage) for stage in state["pending"]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(E.capture_reply, root, seal, stage, value)
            for stage, value in payloads.items()
        ]
        assert all(future.result()["raw_bytes"] for future in futures)
    final = E.advance(root, seal)
    assert final["reason"] == "contradictory_retentions"
    assert len(list((root / "jobs").glob("*/response.json"))) == 5


def test_opt_in_label_blinding_legacy_initial_and_runtime_integrity(tmp_path, monkeypatch):
    bundle, _, req = helpers._custom_bundle()
    initial = raw(answer_payload(bundle["requests"]["original"], "abstain"))
    with pytest.raises(ValueError, match="opt-in"):
        E.create_trial(tmp_path / "off", bundle, initial, source_findings=[])
    bad = {**finding(req), "reference_answer": "yes"}
    with pytest.raises(ValueError):
        E.create_trial(tmp_path / "leak", bundle, initial, source_findings=[bad], enabled=True)

    public = bundle["requests"]["original"]["public"]
    legacy_request = L.prepare_proposal(public, protocol=L.PROPOSAL_PROTOCOL_V2)
    legacy_initial = raw(legacy_payload(legacy_request, answer="abstain"))
    legacy_root = tmp_path / "legacy"
    legacy_seal = E.create_trial(
        legacy_root,
        bundle,
        legacy_initial,
        source_findings=[],
        enabled=True,
        initial_request=legacy_request,
    )
    assert E.advance(legacy_root, legacy_seal)["initial_raw_hex"] == legacy_initial.hex()

    root, seal, _, _ = trial(tmp_path / "runtime")
    current = E._runtime()
    monkeypatch.setattr(E, "_runtime", lambda: {**current, "changed_module": "different"})
    with pytest.raises(ValueError, match="runtime changed"):
        E.advance(root, seal)
    assert len(list((root / "jobs").glob("*/request.json"))) == 1
