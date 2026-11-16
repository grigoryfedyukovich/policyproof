"""Exploration is allowed before source consensus; release still needs both reviews."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import test_answer_specific_original_target_v353 as helpers
from test_answer_specific_original_target_v343 import answer_payload, citations, raw
from test_answer_specific_review import proposal as legacy_payload
from test_answer_specific_source_gap_review_v1 import finding
from test_answer_specific_source_gap_review_v1 import reply as gap_reply

from bench import answer_specific_abstention_exploration_v1 as E
from bench import answer_specific_reference_v3 as R
from bench import answer_specific_review as L


@pytest.fixture(autouse=True)
def opaque_fixture_identity(monkeypatch):
    original = helpers.frozen

    def frozen():
        req, bound = original()
        new = R.prepare_target_request(
            {**req["public"], "id": "c-" + "a" * 24}, protocol=R.TARGET_PROTOCOL_V3
        )
        value = R.validate_target_qualification(new, raw(bound["qualification"]))
        assert value["status"] == "valid"
        return new, value

    monkeypatch.setattr(helpers, "frozen", frozen)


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


def generate(root, seal, bundle, *, answer="yes"):
    candidate = answer_payload(bundle["requests"]["original"], answer)
    E.capture_reply(root, seal, "hypothesis", raw(candidate))
    return candidate, E.advance(root, seal)


def reviews(state, *, reject_native=False, gap_kind="unsupported_alternative", relation="faithful"):
    nr = json.loads((Path(state["pending"]["native_review"]) / "request.json").read_text())
    native_reply = helpers._review_base(nr, decision="reject" if reject_native else "retain")
    native_reply["source_caveat_assessments"] = {
        notice["notice_id"]: {
            "role": "explicit_prerequisite",
            "predicate_id": notice["code_owned_predicate_id"],
            "predicate_link_evidence_ids": list(notice["policy_evidence_ids"])
            + list(notice["context_evidence_ids"]),
            "role_evidence_ids": notice["policy_evidence_ids"],
            "reason": "Keep the exact source prerequisite visible.",
        }
        for notice in nr["source_caveat_presentation"]["notices"]
    }
    gr = json.loads((Path(state["pending"]["gap_review"]) / "request.json").read_text())
    return raw(native_reply), raw(gap_reply(gr, kind=gap_kind, relation=relation))


def test_no_source_verdict_consensus_is_needed_for_one_provisional_hypothesis(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path)
    first = E.advance(root, seal)
    assert first["empirical_answer"] == "abstain"
    assert set(first["pending"]) == {"hypothesis"}
    assert [x["value"] for x in first["source_observations"]] == ["no", "unresolved"]
    generation = json.loads((Path(first["pending"]["hypothesis"]) / "request.json").read_text())
    assert "source_observations" not in generation
    _, state = generate(root, seal, bundle)
    assert state["empirical_answer"] == "abstain"
    assert state["empirical_release_authorized"] is False
    assert set(state["pending"]) == {"native_review", "gap_review"}
    for p in state["pending"].values():
        assert (Path(p) / "request.json").exists()
    nr, gr = reviews(state)
    E.capture_reply(root, seal, "gap_review", gr)
    assert E.advance(root, seal)["empirical_answer"] == "abstain"
    E.capture_reply(root, seal, "native_review", nr)
    final = E.advance(root, seal)
    assert final["status"] == "complete" and final["empirical_answer"] == "yes"
    assert final["empirical_release_authorized"] is True
    assert bytes.fromhex(final["initial_raw_hex"]) == initial_raw
    assert final["publication_authority"] == "none" and final["semantic_truth_verified"] is False
    assert len(list((root / "jobs").glob("*/response.json"))) == 3
    assert final == E.advance(root, seal)
    with pytest.raises(ValueError, match="no retry"):
        E.capture_reply(
            root, seal, "hypothesis", raw(answer_payload(bundle["requests"]["original"], "no"))
        )


@pytest.mark.parametrize(
    "gap_kind,relation",
    [
        ("material_case_fact", "faithful"),
        ("missing_necessary_rule", "faithful"),
        ("unresolved", "faithful"),
        ("unsupported_alternative", "strengthened"),
    ],
)
def test_gap_or_target_failure_keeps_original_abstention_despite_native_retention(
    tmp_path, gap_kind, relation
):
    root, seal, bundle, _ = trial(tmp_path)
    _, state = generate(root, seal, bundle)
    nr, gr = reviews(state, gap_kind=gap_kind, relation=relation)
    E.capture_reply(root, seal, "native_review", nr)
    E.capture_reply(root, seal, "gap_review", gr)
    final = E.advance(root, seal)
    assert final["status"] == "complete" and final["empirical_answer"] == "abstain"
    assert final["native_review"]["review_disposition"] == "retain"
    assert final["gap_review"]["decision"] == "reject"


def test_nonmaterial_gap_review_cannot_override_native_material_unknown(tmp_path):
    root, seal, bundle, _ = trial(tmp_path, ordinary=1)
    _, state = generate(root, seal, bundle)
    nr, gr = reviews(state, reject_native=True)
    E.capture_reply(root, seal, "native_review", nr)
    E.capture_reply(root, seal, "gap_review", gr)
    final = E.advance(root, seal)
    assert final["status"] == "complete" and final["empirical_answer"] == "abstain"
    assert final["gap_review"]["decision"] == "retain"
    assert final["native_review"]["review_disposition"] == "reject"


def test_generator_can_abstain_and_may_not_drop_initial_uncertainties(tmp_path):
    root, seal, bundle, _ = trial(tmp_path, initial_uncertainty=True)
    candidate = answer_payload(bundle["requests"]["original"], "yes")
    E.capture_reply(root, seal, "hypothesis", raw(candidate))
    final = E.advance(root, seal)
    assert final["status"] == "operational_failure"
    assert "initial uncertainty" in final["error"] and final["empirical_answer"] == "abstain"
    assert len(list((root / "jobs").glob("*/request.json"))) == 1


def test_generator_abstention_is_terminal_without_reviews(tmp_path):
    root, seal, bundle, _ = trial(tmp_path)
    _, final = generate(root, seal, bundle, answer="abstain")
    assert final["status"] == "complete" and final["reason"] == "hypothesis_abstained"
    assert len(list((root / "jobs").glob("*/request.json"))) == 1


def test_preserving_an_unknown_allows_citation_reordering_without_editing_response_bytes(tmp_path):
    root, seal, bundle, initial_raw = trial(tmp_path, initial_uncertainty=True)
    candidate = answer_payload(
        bundle["requests"]["original"], "yes", uncertainty="A still unreported fact."
    )
    original_ids = json.loads(initial_raw)["uncertainties"][0]["evidence_ids"]
    candidate["uncertainties"][0]["evidence_ids"] = list(reversed(original_ids))
    captured = raw(candidate)
    E.capture_reply(root, seal, "hypothesis", captured)
    state = E.advance(root, seal)
    assert state["status"] == "pending" and set(state["pending"]) == {"native_review", "gap_review"}
    assert bytes.fromhex(state["hypothesis"]["raw_hex"]) == captured


@pytest.mark.parametrize(
    "mutation", ["malformed_hypothesis", "failed_stage", "raw_tamper", "request_tamper"]
)
def test_capture_failures_are_terminal_and_never_retried(tmp_path, mutation):
    root, seal, bundle, _ = trial(tmp_path)
    first = E.advance(root, seal)
    job = Path(first["pending"]["hypothesis"])
    if mutation == "failed_stage":
        E.record_failure(root, seal, "hypothesis", "provider failed before producing a reply")
    elif mutation == "request_tamper":
        req = json.loads((job / "request.json").read_text())
        req["proposed_source_gaps"] = []
        req = L._seal({k: v for k, v in req.items() if k != "request_sha256"})
        (job / "request.json").write_bytes(raw(req))
    else:
        E.capture_reply(
            root,
            seal,
            "hypothesis",
            b'{"bad":true}'
            if mutation == "malformed_hypothesis"
            else raw(answer_payload(bundle["requests"]["original"], "yes")),
        )
        if mutation == "raw_tamper":
            (job / "response.json").write_bytes(b"{}")
    final = E.advance(root, seal)
    assert final["status"] == "operational_failure" and not final["empirical_release_authorized"]
    with pytest.raises(ValueError):
        E.capture_reply(root, seal, "hypothesis", b"{}")


def test_manifest_opt_in_and_label_blinding_are_enforced_before_dispatch(tmp_path):
    bundle, _, req = helpers._custom_bundle()
    initial = raw(answer_payload(bundle["requests"]["original"], "abstain"))
    with pytest.raises(ValueError, match="opt-in"):
        E.create_trial(tmp_path / "off", bundle, initial, source_findings=[])
    bad = {**finding(req), "reference_answer": "yes"}
    with pytest.raises(ValueError):
        E.create_trial(tmp_path / "leak", bundle, initial, source_findings=[bad], enabled=True)
    root, seal, _, _ = trial(tmp_path)
    manifest = json.loads((root / "manifest.json").read_text())
    manifest["findings"] = []
    (root / "manifest.json").write_bytes(raw(manifest))
    with pytest.raises(ValueError, match="manifest changed"):
        E.advance(root, seal)


def test_legacy_initial_A_is_preserved_and_qualified_against_identical_public_input(tmp_path):
    bundle, _, _ = helpers._custom_bundle()
    public = bundle["requests"]["original"]["public"]
    req = L.prepare_proposal(public, protocol=L.PROPOSAL_PROTOCOL_V2)
    initial = raw(legacy_payload(req, answer="abstain"))
    root = tmp_path / "legacy"
    seal = E.create_trial(
        root, bundle, initial, source_findings=[], enabled=True, initial_request=req
    )
    assert E.advance(root, seal)["initial_raw_hex"] == initial.hex()
    other = L.prepare_proposal(
        {**public, "scenario": public["scenario"] + " Changed fact."},
        protocol=L.PROPOSAL_PROTOCOL_V2,
    )
    with pytest.raises(ValueError, match="different public input"):
        E.create_trial(
            tmp_path / "foreign",
            bundle,
            raw(legacy_payload(other, answer="abstain")),
            source_findings=[],
            enabled=True,
            initial_request=other,
        )


def test_concurrent_review_captures_preserve_both_first_replies(tmp_path):
    root, seal, bundle, _ = trial(tmp_path)
    _, state = generate(root, seal, bundle)
    nr, gr = reviews(state)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(E.capture_reply, root, seal, stage, value)
            for stage, value in [("native_review", nr), ("gap_review", gr)]
        ]
        assert all(f.result()["raw_bytes"] for f in futures)
    assert E.advance(root, seal)["empirical_answer"] == "yes"


def test_runtime_change_cannot_open_a_second_generation_slot(tmp_path, monkeypatch):
    root, seal, _, _ = trial(tmp_path)
    current = E._runtime()
    monkeypatch.setattr(E, "_runtime", lambda: {**current, "changed_module": "different"})
    with pytest.raises(ValueError, match="runtime changed"):
        E.advance(root, seal)
    assert len(list((root / "jobs").glob("*/request.json"))) == 1
