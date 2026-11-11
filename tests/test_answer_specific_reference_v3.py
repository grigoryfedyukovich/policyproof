"""Reference-target qualification controls for the next answer-specific experiment."""

import json

import pytest

from bench import answer_specific_reference_v3 as R

PUBLIC = {
    "id": "reference-control",
    "policy_text": "People born before 6 April 1953 qualify. Internet costs are excluded from the flat rate.",
    "question": "Did the claimant miss out by a day?",
    "scenario": "The claimant was born on 6 April 1951.",
}


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def cite(req, source):
    return next(x["citation_id"] for x in req["citation_catalog"] if x["source"] == source)


def target_reply(req):
    return {
        "target": {
            "yes_means": "The claimant missed the applicable cutoff by one day.",
            "answer_mode": "eligibility",
            "quantifier": "individual",
            "time": "At the cutoff described by the question.",
            "scope": "This claimant and the stated cutoff question.",
            "explicit_conditions": [],
            "question_evidence_ids": [cite(req, "question")],
            "context_evidence_ids": [cite(req, "scenario")],
        },
        "source_justification": "The policy supplies the cutoff used to interpret the literal question.",
        "policy_evidence_ids": [cite(req, "policy_text")],
        "limitations": [],
    }


def bound(req):
    result = R.validate_target_qualification(req, raw(target_reply(req)))
    assert result["status"] == "valid", result
    return result


def test_source_only_target_request_has_no_reference_or_model_answer():
    req = R.prepare_target_request(PUBLIC, source_snapshot_identity="snapshot")

    def keys(value):
        if isinstance(value, dict):
            return set(value) | {key for child in value.values() for key in keys(child)}
        if isinstance(value, list):
            return {key for child in value for key in keys(child)}
        return set()

    present = keys(req)
    for forbidden in ("original_reference", "reference_answer", "model_answer", "arm", "score"):
        assert forbidden not in present


def test_v1_target_request_keeps_its_historical_bytes_and_v2_is_explicit():
    old = R.prepare_target_request(PUBLIC, source_snapshot_identity="snapshot")
    assert (
        old["request_sha256"] == "fec7a12c9acfda51f3968c10d0cf7555706d966e1870e62aaee81df43ebcb4e1"
    )
    new = R.prepare_target_request(
        PUBLIC, source_snapshot_identity="snapshot", protocol=R.TARGET_PROTOCOL_V2
    )
    assert new["request_sha256"] != old["request_sha256"]
    assert (
        new["request_sha256"] == "c47580f868759b7bd19ebbcad6e3d9b4acc448818d3ba1e70dc5eab8075be969"
    )
    assert new["prompt"] == R.TARGET_PROMPT_V2
    R.verify_target_request(old)
    R.verify_target_request(new)


def test_bidirectional_target_prompt_is_opt_in_with_unchanged_schema_and_source():
    old = R.prepare_target_request(PUBLIC, source_snapshot_identity="snapshot")
    new = R.prepare_target_request(
        PUBLIC, source_snapshot_identity="snapshot", protocol=R.TARGET_PROTOCOL_V3
    )
    assert new["prompt"] == R.TARGET_PROMPT_V3
    assert new["request_sha256"] != old["request_sha256"]
    for field in [
        "public",
        "public_sha256",
        "citation_catalog",
        "response_schema",
        "source_snapshot_identity",
    ]:
        assert new[field] == old[field]
    R.verify_target_request(new)


@pytest.mark.parametrize(
    "mode", ["route_exists", "permission_to_apply", "eligibility", "approved_outcome"]
)
def test_v3_target_binding_flows_to_answer_without_code_changing_authored_modality(mode):
    from bench import answer_specific_policy_qualification_v32 as Q

    req = R.prepare_target_request(PUBLIC, protocol=R.TARGET_PROTOCOL_V3)
    value = target_reply(req)
    value["target"]["answer_mode"] = mode
    target = R.validate_target_qualification(req, raw(value))
    assert target["status"] == "valid"
    R.verify_target_binding(req, target)
    bundle = Q.prepare_answer_bundle(req, target)
    Q.verify_answer_bundle(bundle)
    assert bundle["request"]["literal_target"]["answer_mode"] == mode
    # Native validation binds the authored target; it cannot certify English meaning.


def test_v3_prompt_cannot_be_resealed_under_an_older_protocol():
    req = R.prepare_target_request(PUBLIC, protocol=R.TARGET_PROTOCOL_V3)
    req["protocol"] = R.TARGET_PROTOCOL_V2
    req = R.previous._seal({k: v for k, v in req.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="reconstruction"):
        R.verify_target_request(req)


def test_target_root_cannot_drift_from_the_sealed_source_qualification():
    import copy

    req = R.prepare_target_request(PUBLIC)
    target = bound(req)
    altered = copy.deepcopy(target)
    altered["target"]["yes_means"] = "A different question."
    altered["target_sha256"] = R.previous.digest(altered["target"])
    with pytest.raises(ValueError, match="source-qualification"):
        R.verify_target_binding(req, altered)


def test_target_requires_question_and_policy_domains():
    req = R.prepare_target_request(PUBLIC)
    value = target_reply(req)
    value["target"]["question_evidence_ids"] = [cite(req, "policy_text")]
    assert R.validate_target_qualification(req, raw(value))["status"] == "invalid"
    value = target_reply(req)
    value["policy_evidence_ids"] = [cite(req, "scenario")]
    assert R.validate_target_qualification(req, raw(value))["status"] == "invalid"


def test_resealed_target_request_substitution_is_rejected():
    req = R.prepare_target_request(PUBLIC)
    req["public"]["question"] = "A different question"
    req = R.previous._seal({k: v for k, v in req.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="reconstruction"):
        R.verify_target_request(req)


def test_reference_binding_can_record_reversed_literal_polarity_without_rewriting_label():
    req = R.prepare_target_request(PUBLIC)
    target = bound(req)
    reference = R.bind_reference(
        req,
        target,
        {
            "original_reference": "yes",
            "reference_yes_means": "The underlying dataset label indicates substantive eligibility.",
            "qualified_literal_reference": "no",
            "mapping_reason": "Eligibility and the negatively worded missed-out question have opposite literal polarity.",
            "mapping_evidence_ids": [cite(req, "question"), cite(req, "policy_text")],
        },
    )
    assert reference["original_reference"] == "yes"
    assert reference["qualified_literal_reference"] == "no"
    assert reference["polarity_relation"] == "reversed"
    assert reference["preserves_original_reference"]
    assert not reference["model_answer_used_for_target_selection"]
    R.verify_reference_binding(req, target, reference)


def test_reference_binding_can_leave_label_target_conflict_unresolved():
    req = R.prepare_target_request(
        {
            **PUBLIC,
            "id": "flat-rate-control",
            "question": "Can the home-working flat rate be used for this internet expense?",
            "scenario": "The claimant has an internet expense.",
        }
    )
    value = target_reply(req)
    value["target"]["yes_means"] = "The flat rate can be used for the stated internet expense."
    target = R.validate_target_qualification(req, raw(value))
    assert target["status"] == "valid"
    reference = R.bind_reference(
        req,
        target,
        {
            "original_reference": "yes",
            "reference_yes_means": "The dataset label is yes, but its proposition is not independently established.",
            "qualified_literal_reference": "unresolved",
            "mapping_reason": "Source-only qualification does not certify that the dataset yes denotes the literal expense question.",
            "mapping_evidence_ids": [cite(req, "question"), cite(req, "policy_text")],
        },
    )
    assert reference["polarity_relation"] == "unresolved"


def test_reference_pack_is_deterministic_and_rejects_duplicate_cases():
    req = R.prepare_target_request(PUBLIC)
    target = bound(req)
    reference = R.bind_reference(
        req,
        target,
        {
            "original_reference": "yes",
            "reference_yes_means": "The dataset yes proposition.",
            "qualified_literal_reference": "no",
            "mapping_reason": "Literal polarity is reversed.",
            "mapping_evidence_ids": [cite(req, "question")],
        },
    )
    row = R.pack_row(reference)
    pack = R.build_reference_pack([row])
    R.verify_reference_pack(pack)
    assert R.build_reference_pack(list(reversed(pack["rows"]))) == pack
    with pytest.raises(ValueError, match="duplicate"):
        R.build_reference_pack([row, row])
    contradictory = {**row, "polarity_relation": "aligned"}
    with pytest.raises(ValueError, match="polarity relation"):
        R.build_reference_pack([contradictory])
