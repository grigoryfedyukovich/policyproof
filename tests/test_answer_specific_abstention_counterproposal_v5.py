"""V5 reuses paired collection/reduction and freezes optional primitive proof input."""

import copy
import json
from pathlib import Path

import pytest
import test_answer_specific_original_target_v353 as helpers
from test_answer_specific_abstention_counterproposal_v3 import counterproposal_reply, review_bytes
from test_answer_specific_abstention_counterproposal_v4 import (
    opaque_fixture_identity as opaque_fixture_identity,
)
from test_answer_specific_materiality_witness_v1 import graph
from test_answer_specific_original_target_v343 import answer_payload, raw
from test_answer_specific_source_gap_review_v1 import finding
from test_answer_specific_source_gap_review_v2 import _with_v2_fields
from test_answer_specific_source_gap_review_v3 import material_reply

from bench import answer_specific_abstention_counterproposal_v4 as V4
from bench import answer_specific_abstention_counterproposal_v5 as E
from bench import answer_specific_materiality_witness_v1 as W
from bench import answer_specific_source_gap_review_v3 as G


def trial(tmp_path, *, registered=False):
    bundle, _, req = helpers._custom_bundle(ordinary=2 if registered else 0)
    model = W.freeze_model(bundle, graph(req)) if registered else None
    binding = (model, model["model_sha256"]) if model is not None else None
    initial = raw(answer_payload(bundle["requests"]["original"], "abstain"))
    root = tmp_path / "v5"
    seal = E.create_trial(
        root,
        bundle,
        initial,
        source_findings=[finding(req)],
        enabled=True,
        materiality_binding=binding,
    )
    value = counterproposal_reply(
        bundle, initial, yes_assessment="unsupported", no_assessment="unsupported"
    )
    E.capture_reply(root, seal, "counterproposals", raw(value))
    return root, seal, E.advance(root, seal), binding


def request(state, stage):
    return json.loads((Path(state["pending"][stage]) / "request.json").read_text())


def test_v5_freezes_graph_and_digest_without_suppressing_either_hypothesis(tmp_path):
    root, seal, state, binding = trial(tmp_path, registered=True)
    assert state["protocol"] == E.PROTOCOL
    assert len(state["pending"]) == 4
    req = request(state, "yes_gap_review")
    assert req["protocol"] == G.PROTOCOL
    assert req["primitive_materiality"]["model_sha256"] == binding[1]
    assert req["primitive_materiality"]["registered_model"] == binding[0]
    original = copy.deepcopy(req)
    binding[0]["graph"]["scope_reason"] = "Changed outside the trusted manifest."
    assert request(E.advance(root, seal), "yes_gap_review") == original


@pytest.mark.parametrize("material", [False, True])
def test_complete_v5_path_keeps_a_valid_material_proof_or_unresolved_finding_abstaining(
    tmp_path, material
):
    root, seal, state, binding = trial(tmp_path, registered=material)
    for stage in list(state["pending"]):
        current = E.advance(root, seal)
        req = request(current, stage)
        if stage.endswith("native_review"):
            wire = json.loads(review_bytes(current, stage))
            if material:
                wire["decision"] = "reject"
                wire["literal_target_truth"]["value"] = "undetermined"
                if stage.startswith("no_"):
                    wire["decisive_negative_branch"]["status"] = "unresolved"
                    wire["branch_materiality"] = {
                        r["fact_id"]: {
                            "if_true": "unresolved",
                            "if_false": "unresolved",
                            "reason": "The missing prerequisite can change applicability.",
                            "evidence_ids": r["evidence_ids"],
                        }
                        for r in req["fact_catalog"]
                        if r.get("source_role") == "ordinary_prerequisite"
                    }
        elif material:
            wire = material_reply(req, binding)
        else:
            wire = _with_v2_fields(
                req, json.loads(review_bytes(current, stage, gap_kind="unresolved"))
            )
        E.capture_reply(root, seal, stage, raw(wire))
    final = E.advance(root, seal)
    assert final["empirical_answer"] == "abstain"
    assert final["reason"] == "required_judgment_unresolved", final
    assert not final["review_failures"]
    assert not final["empirical_release_authorized"]
    if material:
        assert all(
            v["gap_review"]["materiality_witnesses"]["g000"]["status"] == "valid"
            for v in final["candidate_reviews"].values()
        )


def test_v5_without_graph_can_still_retain_an_independently_supported_nonmaterial_answer(tmp_path):
    root, seal, state, _ = trial(tmp_path)
    for stage in list(state["pending"]):
        current = E.advance(root, seal)
        req = request(current, stage)
        options = {"relation": "strengthened"} if stage == "no_gap_review" else {}
        wire = json.loads(review_bytes(current, stage, **options))
        if stage.endswith("gap_review"):
            wire = _with_v2_fields(req, wire)
        E.capture_reply(root, seal, stage, raw(wire))
    final = E.advance(root, seal)
    assert final["reason"] == "one_counterproposal_independently_retained", final
    assert final["empirical_answer"] == "yes" and final["empirical_release_authorized"]


def test_primitive_model_cannot_be_silently_injected_into_a_v4_trial(tmp_path):
    bundle, _, req = helpers._custom_bundle(ordinary=2)
    model = W.freeze_model(bundle, graph(req))
    initial = raw(answer_payload(bundle["requests"]["original"], "abstain"))
    with pytest.raises(ValueError, match="separately versioned V5"):
        V4.create_trial(
            tmp_path / "v4",
            bundle,
            initial,
            source_findings=[],
            enabled=True,
            materiality_binding=(model, model["model_sha256"]),
        )
