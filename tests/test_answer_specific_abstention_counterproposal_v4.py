"""V4 publishes native consistency and uses the V2 exact-target gap contract."""

import json
from pathlib import Path

import pytest
import test_answer_specific_original_target_v353 as helpers
from test_answer_specific_abstention_counterproposal_v3 import counterproposal_reply, review_bytes
from test_answer_specific_original_target_v343 import answer_payload, raw
from test_answer_specific_source_gap_review_v1 import finding
from test_answer_specific_source_gap_review_v2 import _with_v2_fields

from bench import answer_specific_abstention_counterproposal_v4 as E
from bench import answer_specific_native_consistency_schema_v1 as native_schema
from bench import answer_specific_reference_v3 as R
from bench import answer_specific_schema_presentation as presentation
from bench import answer_specific_source_gap_review_v2 as gap_v2


@pytest.fixture(autouse=True)
def opaque_fixture_identity(monkeypatch):
    original = helpers.frozen

    def frozen():
        req, bound = original()
        new = R.prepare_target_request(
            {**req["public"], "id": "c-" + "d" * 24}, protocol=R.TARGET_PROTOCOL_V3
        )
        value = R.validate_target_qualification(new, raw(bound["qualification"]))
        assert value["status"] == "valid"
        return new, value

    monkeypatch.setattr(helpers, "frozen", frozen)
    monkeypatch.setattr(E, "_runtime", lambda: {"test-runtime": "frozen"})


def _trial(tmp_path):
    bundle, _, req = helpers._custom_bundle()
    initial = answer_payload(bundle["requests"]["original"], "abstain")
    initial_raw = raw(initial)
    root = tmp_path / "v4"
    seal = E.create_trial(
        root,
        bundle,
        initial_raw,
        source_findings=[finding(req)],
        enabled=True,
        source_observations=[{"value": "unresolved", "reason": "Diagnostic source dispute."}],
    )
    payload = counterproposal_reply(bundle, initial_raw)
    E.capture_reply(root, seal, "counterproposals", raw(payload))
    return root, seal, E.advance(root, seal)


def _request(state, stage):
    return json.loads((Path(state["pending"][stage]) / "request.json").read_text())


def test_native_jobs_publish_the_new_schema_profile_and_guidance(tmp_path):
    _, _, state = _trial(tmp_path)
    request = _request(state, "yes_native_review")
    assert request["schema_presentation_profile"] == native_schema.PROFILE
    assert "contextual_procedural_note" in request["prompt"]
    assert "MUST NOT be paired" in request["prompt"]
    assert request["unpresented_request_sha256"]


def test_gap_jobs_use_v2_necessity_contract_without_changing_native_profile(tmp_path):
    _, _, state = _trial(tmp_path)
    request = _request(state, "yes_gap_review")
    assert request["schema_presentation_profile"] == presentation.PROFILE
    assert request["protocol"] == gap_v2.PROTOCOL
    assert "necessity derivation" in request["prompt"]
    missing = request["response_schema"]["$defs"]["MissingRule"]
    assert "necessity_derivation" in missing["required"]
    assert request["gap_relationship_pairs"] == {}


@pytest.mark.parametrize(
    "gap_options,expected_answer,expected_reason",
    [
        ({"relation": "strengthened"}, "yes", "one_counterproposal_independently_retained"),
        ({}, "abstain", "contradictory_retentions"),
        ({"gap_kind": "material_case_fact"}, "abstain", "required_judgment_unresolved"),
        ({"gap_kind": "missing_necessary_rule"}, "abstain", "required_judgment_unresolved"),
    ],
)
def test_v4_complete_review_reduction_keeps_the_release_and_uncertainty_gates(
    tmp_path, gap_options, expected_answer, expected_reason
):
    root, seal, state = _trial(tmp_path)
    for stage in list(state["pending"]):
        current = E.advance(root, seal)
        options = gap_options if stage == "no_gap_review" else {}
        value = json.loads(review_bytes(current, stage, **options))
        request = _request(current, stage)
        if stage.endswith("gap_review"):
            value = _with_v2_fields(request, value)
        E.capture_reply(root, seal, stage, raw(value))
    final = E.advance(root, seal)
    assert final["status"] == "complete"
    assert final["reason"] == expected_reason, final
    assert final["empirical_answer"] == expected_answer
    assert final["empirical_release_authorized"] == (expected_answer != "abstain")
    assert not final["review_failures"]
