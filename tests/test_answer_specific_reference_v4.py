"""Mode-aware reference binding without rewriting V3 artifacts."""

import copy
import json

import pytest

from bench import answer_specific_reference_v3 as V3
from bench import answer_specific_reference_v4 as R

PUBLIC = {
    "id": "mode-reference-control",
    "policy_text": "A person may apply. The tribunal separately decides whether to appoint them.",
    "question": "Will the tribunal appoint this person?",
    "scenario": "The person has submitted the required application.",
}


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def cite(req, source):
    return next(x["citation_id"] for x in req["citation_catalog"] if x["source"] == source)


def bound_target(req, *, mode="approved_outcome"):
    value = {
        "target": {
            "yes_means": "The tribunal appoints this person.",
            "answer_mode": mode,
            "quantifier": "individual",
            "time": "For the application described in the question.",
            "scope": "The tribunal's appointment outcome for this person.",
            "explicit_conditions": [],
            "question_evidence_ids": [cite(req, "question")],
            "context_evidence_ids": [cite(req, "scenario")],
        },
        "source_justification": "The policy distinguishes an application route from appointment.",
        "policy_evidence_ids": [cite(req, "policy_text")],
        "limitations": [],
    }
    result = V3.validate_target_qualification(req, raw(value))
    assert result["status"] == "valid", result
    return result


def mapping(req, *, reference_mode, original="yes", qualified="unresolved"):
    return {
        "original_reference": original,
        "reference_proposition": {
            "yes_means": "The person has an available application route.",
            "answer_mode": reference_mode,
            "time": "At the time of the stated application.",
            "scope": "The application route for this person.",
            "evidence_ids": [cite(req, "policy_text")],
            "limitations": [],
        },
        "qualified_literal_reference": qualified,
        "mapping_reason": "Route availability does not itself establish the appointment outcome.",
        "mapping_evidence_ids": [cite(req, "policy_text"), cite(req, "question")],
    }


def test_mode_conflict_is_recorded_without_rewriting_target_or_label():
    req = V3.prepare_target_request(PUBLIC, protocol=V3.TARGET_PROTOCOL_V2)
    target = bound_target(req)
    reference = R.bind_reference(req, target, mapping(req, reference_mode="permission_to_apply"))

    assert reference["target"] == target["target"]
    assert reference["original_reference"] == "yes"
    assert reference["target_answer_mode"] == "approved_outcome"
    assert reference["reference_answer_mode"] == "permission_to_apply"
    assert reference["mode_relation"] == "conflict"
    assert reference["polarity_relation"] == "unresolved"
    assert reference["reference_coherent"] is False
    assert reference["preserves_original_reference"]
    assert reference["preserves_literal_target"]
    R.verify_reference_binding(req, target, reference)


def test_aligned_binary_reference_is_marked_coherent_even_when_polarity_is_reversed():
    public = {
        **PUBLIC,
        "id": "aligned-polarity-control",
        "question": "Is this person ineligible for appointment?",
    }
    req = V3.prepare_target_request(public)
    target = bound_target(req, mode="eligibility")
    value = mapping(req, reference_mode="eligibility", original="yes", qualified="no")
    value["reference_proposition"].update(
        yes_means="The person is eligible for appointment.",
        scope="Eligibility for appointment.",
    )
    value["mapping_reason"] = "The dataset proposition and literal question use opposite polarity."
    reference = R.bind_reference(req, target, value)

    assert reference["mode_relation"] == "aligned"
    assert reference["polarity_relation"] == "reversed"
    assert reference["reference_coherent"] is True


def test_unresolved_reference_mode_stays_out_of_reference_coherent_slice():
    req = V3.prepare_target_request(PUBLIC)
    target = bound_target(req)
    value = mapping(req, reference_mode="unresolved", qualified="no")
    value["reference_proposition"]["limitations"] = [
        "Historical materials do not establish what mode the original YES denotes."
    ]
    reference = R.bind_reference(req, target, value)
    assert reference["mode_relation"] == "unresolved"
    assert reference["reference_coherent"] is False


def test_v4_pack_recomputes_mode_and_coherence_fields():
    req = V3.prepare_target_request(PUBLIC)
    target = bound_target(req)
    reference = R.bind_reference(req, target, mapping(req, reference_mode="permission_to_apply"))
    row = R.pack_row(reference)
    pack = R.build_reference_pack([row])
    R.verify_reference_pack(pack)

    wrong_mode = {**row, "mode_relation": "aligned"}
    with pytest.raises(ValueError, match="mode relation"):
        R.build_reference_pack([wrong_mode])
    wrong_coherence = {**row, "reference_coherent": True}
    with pytest.raises(ValueError, match="reference coherence"):
        R.build_reference_pack([wrong_coherence])


def test_v3_pack_and_request_bytes_are_unchanged_by_importing_v4():
    req = V3.prepare_target_request(PUBLIC, source_snapshot_identity="snapshot")
    assert (
        req["request_sha256"]
        == V3.prepare_target_request(PUBLIC, source_snapshot_identity="snapshot")["request_sha256"]
    )

    target = bound_target(req)
    old = V3.bind_reference(
        req,
        target,
        {
            "original_reference": "yes",
            "reference_yes_means": "The historical dataset says yes.",
            "qualified_literal_reference": "unresolved",
            "mapping_reason": "The historical proposition is not independently established.",
            "mapping_evidence_ids": [cite(req, "question")],
        },
    )
    V3.verify_reference_binding(req, target, old)
    V3.verify_reference_pack(V3.build_reference_pack([V3.pack_row(old)]))


@pytest.mark.parametrize("field", ["target", "mapping", "target_sha256", "reference_coherent"])
def test_binding_verification_rejects_resealed_changes(field):
    req = V3.prepare_target_request(PUBLIC)
    target = bound_target(req)
    reference = R.bind_reference(req, target, mapping(req, reference_mode="permission_to_apply"))
    changed = copy.deepcopy(reference)
    if field == "target":
        changed[field]["answer_mode"] = "permission_to_apply"
    elif field == "mapping":
        # Even coherent metadata edits require a new binding, not just a new seal.
        changed[field]["reference_proposition"]["answer_mode"] = "approved_outcome"
    elif field == "target_sha256":
        changed[field] = "0" * 64
    else:
        changed[field] = True
    changed.pop("sha256")
    changed = V3._seal(changed)
    with pytest.raises(ValueError, match="binding changed"):
        R.verify_reference_binding(req, target, changed)


def test_foreign_citations_and_duplicate_pack_cases_are_rejected():
    req = V3.prepare_target_request(PUBLIC)
    target = bound_target(req)
    value = mapping(req, reference_mode="permission_to_apply")
    value["reference_proposition"]["evidence_ids"] = ["foreign-citation"]
    with pytest.raises(ValueError):
        R.bind_reference(req, target, value)

    reference = R.bind_reference(req, target, mapping(req, reference_mode="permission_to_apply"))
    row = R.pack_row(reference)
    with pytest.raises(ValueError, match="duplicate case"):
        R.build_reference_pack([row, row])


def test_reference_pack_rejects_resealed_inconsistent_relations():
    req = V3.prepare_target_request(PUBLIC)
    target = bound_target(req)
    reference = R.bind_reference(req, target, mapping(req, reference_mode="permission_to_apply"))
    pack = R.build_reference_pack([R.pack_row(reference)])
    pack["rows"][0]["mode_relation"] = "aligned"
    pack.pop("sha256")
    with pytest.raises(ValueError, match="mode relation"):
        R.verify_reference_pack(V3._seal(pack))
