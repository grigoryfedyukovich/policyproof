"""Controls for defeasible predictions: retain or abstain, never proof authority."""

import copy
import json

import pytest

from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_review as legacy
from tests.test_answer_specific_review import PUBLIC, cite, native_request, proposal, raw


def request():
    return qa.prepare_prediction({**PUBLIC, "id": "p-001"}, protocol=qa.PREDICTION_PROTOCOL)


def prediction(req, *, answer="yes", uncertain=False, default=False, unused=False):
    body = proposal(req, answer=answer)
    if uncertain:
        body["uncertainties"] = [
            {
                "kind": "other",
                "description": "An unreported alternative might exist.",
                "affected_ground_indices": [0],
                "evidence_ids": [cite(req, "policy_text")],
            }
        ]
    if default:
        body["assumptions"] = [
            {
                **cited(req),
                "kind": "unreported_alternative_not_assumed",
                "description": "Do not posit an unreported helper as an actual case fact.",
                "affected_ground_indices": [0],
            }
        ]
    if unused:
        body["grounds"].append(
            {
                "kind": "inference",
                "claim": "An unused extra commitment.",
                "evidence_ids": [cite(req, "policy_text")],
            }
        )
    p = qa.validate_prediction(req, raw(body))
    assert p["status"] == "valid", p
    return p


def cited(req):
    return {
        "reason": "The cited source and reported context support this assessment.",
        "policy_evidence_ids": [cite(req, "policy_text")],
        "context_evidence_ids": [cite(req, "scenario")],
    }


def challenge(req, p):
    return {
        "target_scope": {**cited(req), "status": "faithful", "finding_ids": []},
        "findings": [],
        "diagnostics": [],
        "decision": "retain",
        "uncertainty_assessments": {
            u["uncertainty_id"]: {**cited(req), "status": "unresolved", "finding_ids": []}
            for u in p["proposal"]["uncertainties"]
        },
        "assumption_assessments": {
            d["default_id"]: {**cited(req), "status": "not_defeated", "finding_ids": []}
            for d in p["proposal"]["assumptions"]
        },
    }


def checked(req, p, body=None):
    result = qa.validate_challenge(
        req, p, qa.prepare_challenge(req, p), raw(body or challenge(req, p))
    )
    assert result["status"] == "valid", result
    return result


def finding(req, **kwargs):
    return {**cited(req), "finding_id": "f000", "affected_component_ids": ["g000"], **kwargs}


@pytest.mark.parametrize("protocol", [qa.PREDICTION_PROTOCOL, qa.PREDICTION_PROTOCOL_V2])
def test_compact_prediction_preserves_source_spans_and_verification(protocol):
    full = qa.prepare_prediction({**PUBLIC, "id": "p-001"}, protocol=protocol)
    compact = qa.prepare_prediction(
        full["public"], protocol=full["protocol"], compact_citations=True
    )
    assert compact["public"] == full["public"]
    assert compact["response_schema"] == full["response_schema"]
    assert compact["target_input_binding"] == full["target_input_binding"]
    assert compact["source_snapshot_identity"] == full["source_snapshot_identity"]
    assert compact["citation_catalog_sha256"] != full["citation_catalog_sha256"]
    assert compact["request_sha256"] != full["request_sha256"]
    assert len(raw(compact)) < len(raw(full))
    for projected, original in zip(
        compact["citation_catalog"], full["citation_catalog"], strict=True
    ):
        assert set(projected) == {"citation_id", "source", "start", "end", "quote"}
        assert projected == {key: original[key] for key in projected}
    body = proposal(compact)
    if protocol == qa.PREDICTION_PROTOCOL_V2:
        body["support_kind"] = "explicit_positive_rule"
    replay = qa.validate_prediction(compact, raw(body))
    replay_full = qa.validate_prediction(full, raw(body))
    assert replay["status"] == replay_full["status"] == "valid"
    assert replay["proposal"] == replay_full["proposal"]
    outcome = qa.reduce_answers(compact, replay, checked(compact, replay))
    assert outcome["challenged_prediction"] == "yes"
    tampered = copy.deepcopy(compact)
    tampered["citation_catalog"][0]["quote"] += " extra text"
    with pytest.raises(ValueError, match="request changed"):
        qa.verify_prediction_request(tampered)
    with pytest.raises(ValueError, match="compact citations"):
        qa.prepare_prediction(
            full["public"], protocol=qa.PREDICTION_PROTOCOL_V17, compact_citations=True
        )


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_binary_survives_without_graph_or_native_proof(answer):
    req = request()
    body = proposal(req, answer=answer)
    if answer == "no":
        req = qa.prepare_prediction(
            {**PUBLIC, "id": "p-001", "scenario": "I am a suspended member."},
            protocol=qa.PREDICTION_PROTOCOL,
        )
        body = proposal(req, answer=answer)
        body["grounds"][0]["claim"] = "Suspended members may not reserve."
        body["grounds"][1]["claim"] = "The scenario reports suspension."
        body["rationale"] = "The reported suspension activates the prohibition."
    p = qa.validate_prediction(req, raw(body))
    assert p["status"] == "valid"
    outcome = qa.reduce_answers(req, p, checked(req, p))
    assert outcome["direct_prediction"] == outcome["challenged_prediction"] == answer
    assert outcome["strict_proof"]["status"] == "absent"
    assert outcome["strict_proof"]["answer"] is None
    assert outcome["baseline_answer"] is None
    assert not outcome["prediction_is_formal_proof"]
    assert outcome["publication_authority"] == "none"


def test_generic_concerns_are_visible_without_automatic_veto():
    req = request()
    p = prediction(req, uncertain=True, default=True)
    body = challenge(req, p)
    body["diagnostics"] = [
        {
            **cited(req),
            "kind": "formal_entailment_unavailable",
            "affected_component_ids": ["u000", "d000"],
        }
    ]
    c = checked(req, p, body)
    assert c["challenge"]["uncertainty_assessments"]["u000"]["status"] == "unresolved"
    assert qa.reduce_answers(req, p, c)["challenged_prediction"] == "yes"


@pytest.mark.parametrize(
    "kind", ["source_contradiction", "unsupported_basis", "missing_target_rule"]
)
def test_concrete_answer_defects_block(kind):
    req = request()
    p = prediction(req)
    body = challenge(req, p)
    details = {
        "source_contradiction": {
            "source_rule": "Suspended members may not reserve.",
            "contradicted_claim": "Suspension permits reservation.",
        },
        "unsupported_basis": {
            "basis": "invented_case_fact",
            "unsupported_proposition": "An approval was granted.",
        },
        "missing_target_rule": {
            "needed_rule": "Whether this approval authorizes reservation.",
            "target_dependency": "No supplied rule connects approval to the requested permission.",
        },
    }[kind]
    body.update(findings=[finding(req, kind=kind, **details)], decision="abstain")
    outcome = qa.reduce_answers(req, p, checked(req, p, body))
    assert outcome["direct_prediction"] == "yes"
    assert outcome["challenged_prediction"] == "abstain"
    assert outcome["reason"] == "answer_defect" and not outcome["operational_failure"]


def test_wrong_procedure_changes_target_and_never_flips_polarity():
    req = request()
    p = prediction(req)
    body = challenge(req, p)
    body.update(
        findings=[
            finding(
                req,
                kind="target_change",
                change="wrong_procedure",
                assessed_proposition="A room booking was approved.",
                affected_component_ids=["target"],
            )
        ],
        decision="abstain",
    )
    body["target_scope"].update(status="changed", finding_ids=["f000"])
    assert qa.reduce_answers(req, p, checked(req, p, body))["challenged_prediction"] == "abstain"
    body["target_scope"]["finding_ids"] = []
    assert (
        qa.validate_challenge(req, p, qa.prepare_challenge(req, p), raw(body))["status"]
        == "invalid"
    )


def gap(req):
    return finding(
        req,
        kind="material_case_gap",
        primitive_question="Is the member suspended?",
        source_dependency="exception_activation",
        necessity_reason="Suspension activates the prohibition.",
        completions=[
            {
                "value": True,
                "answer": "no",
                "derivation": "Suspension prohibits reservation.",
                "compatibility_reason": "Suspension is unreported in this control.",
            },
            {
                "value": False,
                "answer": "yes",
                "derivation": "Membership permits reservation absent suspension.",
                "compatibility_reason": "Suspension is unreported in this control.",
            },
        ],
    )


def test_necessary_unknown_blocks_under_relaxed_standard():
    req = qa.prepare_prediction(
        {**PUBLIC, "id": "p-001", "scenario": "I am a member."}, protocol=qa.PREDICTION_PROTOCOL
    )
    p = prediction(req)
    body = challenge(req, p)
    body.update(findings=[gap(req)], decision="abstain")
    c = checked(req, p, body)
    assert not c["materiality_mechanically_verified"]
    assert qa.reduce_answers(req, p, c)["challenged_prediction"] == "abstain"


@pytest.mark.parametrize("malformation", ["same_answer", "same_value", "outcome", "added_fact"])
def test_gap_is_not_a_license_for_circular_or_multi_fact_completions(malformation):
    req = request()
    p = prediction(req)
    issue = gap(req)
    if malformation == "same_answer":
        issue["completions"][1]["answer"] = "no"
    elif malformation == "same_value":
        issue["completions"][1]["value"] = True
    elif malformation == "outcome":
        issue["primitive_question"] = req["public"]["question"]
    else:
        issue["completions"][0]["added_facts"] = ["A waiver exists."]
    body = challenge(req, p)
    body.update(findings=[issue], decision="abstain")
    assert (
        qa.validate_challenge(req, p, qa.prepare_challenge(req, p), raw(body))["status"]
        == "invalid"
    )


def test_default_cannot_hide_invented_decisive_fact():
    req = request()
    p = prediction(req, default=True)
    body = challenge(req, p)
    body.update(
        findings=[
            finding(
                req,
                kind="unsupported_basis",
                basis="invented_case_fact",
                unsupported_proposition="A helper was actually available.",
                affected_component_ids=["d000", "g000"],
            )
        ],
        decision="abstain",
    )
    body["assumption_assessments"]["d000"].update(status="linked_defect", finding_ids=["f000"])
    assert qa.reduce_answers(req, p, checked(req, p, body))["challenged_prediction"] == "abstain"


def test_unused_commitment_defect_does_not_defeat_actual_basis():
    req = request()
    p = prediction(req, unused=True)
    body = challenge(req, p)
    body["findings"] = [
        finding(
            req,
            kind="unsupported_basis",
            basis="invalid_inference",
            unsupported_proposition="Unused broad inference.",
            affected_component_ids=["g002"],
        )
    ]
    c = checked(req, p, body)
    assert c["nonblocking_finding_ids"] == ["f000"]
    assert qa.reduce_answers(req, p, c)["challenged_prediction"] == "yes"


@pytest.mark.parametrize(
    "malformation", ["missing_u", "foreign_d", "link", "scope", "citation", "decision", "component"]
)
def test_challenge_contract_rejects_incomplete_or_foreign_assessments(malformation):
    req = request()
    p = prediction(req, uncertain=True, default=True)
    body = challenge(req, p)
    if malformation == "missing_u":
        body["uncertainty_assessments"] = {}
    elif malformation == "foreign_d":
        body["assumption_assessments"]["d999"] = body["assumption_assessments"].pop("d000")
    elif malformation == "link":
        body["uncertainty_assessments"]["u000"].update(status="linked_defect", finding_ids=["f999"])
    elif malformation == "scope":
        body["target_scope"]["status"] = "unresolved"
    elif malformation == "citation":
        body["target_scope"]["policy_evidence_ids"] = [cite(req, "scenario")]
    elif malformation == "decision":
        body["decision"] = "abstain"
    else:
        body["diagnostics"] = [
            {**cited(req), "kind": "unused_commitment", "affected_component_ids": ["g999"]}
        ]
    c = qa.validate_challenge(req, p, qa.prepare_challenge(req, p), raw(body))
    assert c["status"] == "invalid"
    assert qa.reduce_answers(req, p, c)["operational_failure"]


@pytest.mark.parametrize(
    "malformation", ["duplicate", "trailer", "envelope", "citation", "no_rule", "default_fact"]
)
def test_prediction_strict_raw_contract(malformation):
    req = request()
    body = proposal(req)
    if malformation == "citation":
        body["grounds"][0]["evidence_ids"] = [cite(req, "scenario")]
    elif malformation == "no_rule":
        body["decisive_ground_indices"] = [1]
    elif malformation == "default_fact":
        body["assumptions"] = [
            {
                **cited(req),
                "kind": "assumed_case_fact",
                "description": "Approved.",
                "affected_ground_indices": [0],
            }
        ]
    encoded = raw(body)
    if malformation == "duplicate":
        encoded = encoded[:-1] + b',"answer":"yes"}'
    elif malformation == "trailer":
        encoded += b"\\n"
    elif malformation == "envelope":
        encoded = raw({"response": body, "response_attempts": 1})
    p = qa.validate_prediction(req, encoded)
    assert p["status"] == "invalid"
    out = qa.reduce_answers(req, p)
    assert out["direct_operational_failure"] and out["operational_failure"]


def test_raw_and_request_bindings_replay_instead_of_trusting_structured_results():
    req = request()
    p = prediction(req)
    c = checked(req, p)
    forged = copy.deepcopy(p)
    forged["proposal"]["answer"] = "no"
    with pytest.raises(ValueError):
        qa.reduce_answers(req, forged, c)
    other = qa.prepare_prediction({**PUBLIC, "id": "p-002"}, protocol=qa.PREDICTION_PROTOCOL)
    with pytest.raises(ValueError):
        qa.reduce_answers(other, p, c)
    forged_c = copy.deepcopy(c)
    forged_c["blockers"] = ["f000"]
    with pytest.raises(ValueError):
        qa.reduce_answers(req, p, forged_c)
    forged_req = copy.deepcopy(req)
    forged_req["evidence_standard"]["name"] = "replaced"
    forged_req = legacy._seal(forged_req)
    with pytest.raises(ValueError):
        qa.validate_prediction(forged_req, bytes.fromhex(p["raw_hex"]))


def test_actual_baseline_a_is_private_and_bound_to_public_text():
    req = request()
    br = legacy.prepare_proposal({**PUBLIC, "id": "old-case"})
    baseline = (br, raw(proposal(br, answer="abstain")))
    p = prediction(req)
    assert (
        qa.reduce_answers(req, p, checked(req, p), baseline=baseline)["baseline_answer"]
        == "abstain"
    )
    assert "baseline" not in json.dumps(qa.prepare_challenge(req, p))
    other = legacy.prepare_proposal({**PUBLIC, "scenario": "Another scenario."})
    with pytest.raises(ValueError, match="another public input"):
        qa.reduce_answers(req, p, checked(req, p), baseline=(other, raw(proposal(other))))


@pytest.mark.parametrize("native_answer", ["yes", "no"])
def test_real_native_replay_remains_a_separate_shadow(native_answer):
    br, attachment, _ = native_request(native_answer)
    req = qa.prepare_prediction(
        br["public"],
        semantic_target=br["semantic_target"],
        source_snapshot_identity=br["source_snapshot_identity"],
        protocol=qa.PREDICTION_PROTOCOL,
    )
    p = prediction(req)
    out = qa.reduce_answers(req, p, checked(req, p), native_attachment=attachment)
    assert out["strict_proof"]["answer"] == native_answer
    assert out["challenged_prediction"] == ("yes" if native_answer == "yes" else "abstain")
    assert not out["prediction_is_formal_proof"]
    broken = copy.deepcopy(attachment)
    broken["decision"]["sha256"] = "0" * 64
    out = qa.reduce_answers(req, p, checked(req, p), native_attachment=broken)
    assert out["reason"] == "strict_shadow_integrity_failure"


def test_scoring_requires_closed_complete_denominator_and_counts_lost_correct():
    req = request()
    p = prediction(req)
    missing = qa.reduce_answers(req, p)
    good = qa.reduce_answers(req, p, checked(req, p))
    rows = [{"case_id": "p-001", "label": "yes", "outcome": missing}]
    with pytest.raises(ValueError, match="close"):
        qa.score_comparison(rows, expected_case_ids=("p-001",))
    with pytest.raises(ValueError, match="complete"):
        qa.score_comparison(rows, expected_case_ids=("p-001", "p-002"), collection_closed=True)
    scores = qa.score_comparison(rows, expected_case_ids=("p-001",), collection_closed=True)
    assert scores["counts"] == {"direct": {"tp": 1}, "challenged": {"operational_failure": 1}}
    assert scores["correct_commitments_lost"] == scores["baseline_missing"] == 1
    budget = qa.assess_error_budget(scores, maximum_wrong_retained=0)
    assert not budget["ready_to_expand"] and budget["empirical_retained_accuracy"] is None
    wrong = {**good, "baseline_answer": "abstain"}
    scores = qa.score_comparison(
        [{"case_id": "p-001", "label": "no", "outcome": wrong, "must_abstain_control": True}],
        expected_case_ids=("p-001",),
        collection_closed=True,
    )
    assert scores["counts"]["challenged"] == {"fp": 1}
    assert scores["baseline_a_to_wrong_binary"] == scores["must_abstain_control_releases"] == 1
    assert not qa.assess_error_budget(scores, maximum_wrong_retained=0)["ready_to_expand"]


def test_honest_zero_release_is_not_infinite_precision():
    req = request()
    p = prediction(req, answer="abstain")
    outcome = qa.reduce_answers(req, p)
    assert not outcome["operational_failure"]
    scores = qa.score_comparison(
        [{"case_id": "p-001", "label": "yes", "outcome": outcome}],
        expected_case_ids=("p-001",),
        collection_closed=True,
    )
    budget = qa.assess_error_budget(scores, maximum_wrong_retained=0)
    assert budget["empirical_retained_accuracy"] is None and not budget["ready_to_expand"]


def test_published_schema_matches_citation_domains_and_frozen_identity_sets():
    from jsonschema import Draft202012Validator

    req = request()
    body = proposal(req)
    validator = Draft202012Validator(req["response_schema"])
    validator.validate(body)
    body["grounds"][0]["evidence_ids"] = [cite(req, "scenario")]
    assert list(validator.iter_errors(body))
    p = prediction(req, uncertain=True, default=True)
    cr = qa.prepare_challenge(req, p)
    value = challenge(req, p)
    validator = Draft202012Validator(cr["response_schema"])
    validator.validate(value)
    value["uncertainty_assessments"] = {}
    assert list(validator.iter_errors(value))


def test_ambiguity_needs_different_source_grounded_readings_with_opposite_answers():
    req = request()
    p = prediction(req)
    body = challenge(req, p)
    body.update(
        findings=[
            finding(
                req,
                kind="target_ambiguity",
                affected_component_ids=["target"],
                interpretations=[
                    {
                        "proposition": "A member may request a room.",
                        "answer": "yes",
                        "derivation": "The source permits requests.",
                    },
                    {
                        "proposition": "A member is guaranteed an assigned room.",
                        "answer": "no",
                        "derivation": "Requests do not establish assignment.",
                    },
                ],
            )
        ],
        decision="abstain",
    )
    body["target_scope"].update(status="unresolved", finding_ids=["f000"])
    assert qa.reduce_answers(req, p, checked(req, p, body))["challenged_prediction"] == "abstain"
    body["findings"][0]["interpretations"][1]["answer"] = "yes"
    assert (
        qa.validate_challenge(req, p, qa.prepare_challenge(req, p), raw(body))["status"]
        == "invalid"
    )


def test_score_counts_verified_recovery_and_predeclared_error_budget():
    req = request()
    p = prediction(req)
    br = legacy.prepare_proposal(PUBLIC)
    outcome = qa.reduce_answers(
        req, p, checked(req, p), baseline=(br, raw(proposal(br, answer="abstain")))
    )
    scores = qa.score_comparison(
        [{"case_id": "p-001", "label": "yes", "outcome": outcome}],
        expected_case_ids=("p-001",),
        collection_closed=True,
    )
    assert scores["baseline_a_to_correct_binary"] == scores["verified_baseline_abstains"] == 1
    assert scores["baseline_missing"] == scores["correct_commitments_lost"] == 0
    assert qa.assess_error_budget(scores, maximum_wrong_retained=0)["ready_to_expand"]
    with pytest.raises(ValueError):
        qa.assess_error_budget(scores, maximum_wrong_retained=True)
