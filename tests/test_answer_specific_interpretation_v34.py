"""V3.4 controls for question interpretation before candidate generation."""

import copy
import json

import pytest

from bench import answer_specific_interpretation_v34 as I
from bench import answer_specific_reference_v3 as R


def raw(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def citations(request, source):
    return [row["citation_id"] for row in request["citation_catalog"] if row["source"] == source]


def frozen(public):
    request = R.prepare_target_request(public, protocol=R.TARGET_PROTOCOL_V3)
    q = citations(request, "question")
    s = citations(request, "scenario")
    p = citations(request, "policy_text")
    target = {
        "target": {
            "yes_means": "The exact original question has a supported affirmative answer.",
            "answer_mode": "eligibility",
            "quantifier": "individual",
            "time": "For the situation described in the question.",
            "scope": "The complete original literal question.",
            "explicit_conditions": [],
            "question_evidence_ids": q,
            "context_evidence_ids": s,
        },
        "source_justification": "This freezes the pre-existing literal target before V3.4 treatment.",
        "policy_evidence_ids": p,
        "limitations": [],
    }
    bound = R.validate_target_qualification(request, raw(target))
    assert bound["status"] == "valid", bound
    return request, bound


def reading(
    request,
    *,
    fit,
    yes_means,
    mode,
    scope,
    support="definite",
    missing=(),
    quantifier="individual",
):
    return {
        "fit": fit,
        "proposition": {
            "yes_means": yes_means,
            "answer_mode": mode,
            "quantifier": quantifier,
            "time": "For the described situation.",
            "scope": scope,
            "explicit_conditions": [],
            "question_evidence_ids": citations(request, "question"),
            "context_evidence_ids": citations(request, "scenario"),
        },
        "interpretation_reason": "The question and scenario support this as a distinct reading.",
        "interpretation_evidence_ids": citations(request, "question")
        + citations(request, "scenario"),
        "missing_facts": list(missing),
        "support_status": support,
        "support_reason": "The policy and contextual proposition determine whether a binary answer is available without revealing its polarity.",
        "support_evidence_ids": citations(request, "policy_text") + citations(request, "question"),
    }


def missing(request, description, effect):
    return {
        "description": description,
        "effect": effect,
        "reason": "The policy makes this fact relevant to this exact reading and the scenario does not establish it.",
        "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
    }


def qualify(request, bound, payload):
    interpretation_request = I.prepare_interpretation_request(request, bound)
    binding = I.validate_interpretation_qualification(
        request, bound, interpretation_request, raw(payload)
    )
    return interpretation_request, binding


def test_source_only_interpretation_request_contains_no_label_candidate_or_score():
    public = {
        "id": "interpretation-blinding",
        "policy_text": "A person may use Route A if condition C holds.",
        "question": "May the person use Route A?",
        "scenario": "Condition C is stated to hold.",
    }
    request, bound = frozen(public)
    interpretation_request = I.prepare_interpretation_request(request, bound)
    text = json.dumps(interpretation_request, sort_keys=True).lower()
    for forbidden in (
        '"reference"',
        '"original_reference"',
        '"candidate_answer"',
        '"score"',
        '"arm"',
    ):
        assert forbidden not in text
    assert interpretation_request["original_literal_target"] == bound["target"]
    assert interpretation_request["original_target_raw_sha256"] == bound["raw_sha256"]


def test_preferred_source_definite_reading_authorizes_generation_without_applicability_frame():
    public = {
        "id": "route-v-outcome",
        "policy_text": (
            "A registered organization may submit Form X through Route A. "
            "Approval is decided separately after submission."
        ),
        "question": "May this registered organization submit Form X through Route A?",
        "scenario": "The organization is registered and wants to submit Form X.",
    }
    request, bound = frozen(public)
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question asks about permission to use the stated route, not eventual approval.",
        "preference_evidence_ids": citations(request, "question") + citations(request, "scenario"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The organization may submit Form X through Route A.",
                mode="permission_to_apply",
                scope="Permission to use Route A for Form X.",
            ),
            reading(
                request,
                fit="plausible_alternative",
                yes_means="The organization will ultimately receive approval after submitting Form X.",
                mode="approved_outcome",
                scope="Final approval after submission.",
                support="unresolved",
                missing=(
                    missing(request, "The later approval decision is not known.", "answer_changes"),
                ),
            ),
        ],
    }
    interpretation_request, binding = qualify(request, bound, payload)
    assert binding["status"] == "valid", binding
    assert binding["frame"]["disposition"] == "candidate_generation"
    assert binding["answer_polarity_qualified"] is False

    bundle = I.prepare_answer_bundle(request, bound, interpretation_request, binding)
    assert bundle["disposition"] == "candidate_generation"
    assert "source_applicability_frame" not in bundle["request"]
    assert bundle["request"]["selected_literal_target"]["answer_mode"] == "permission_to_apply"
    assert bundle["request"]["qualified_alternative_readings"][0]["support_status"] == "unresolved"

    answer = {
        "answer": "yes",
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The policy permits Route A submission for a registered organization.",
                "evidence_ids": citations(request, "policy_text"),
            },
            {
                "kind": "observed_fact",
                "claim": "The organization is registered.",
                "evidence_ids": citations(request, "scenario"),
            },
            {
                "kind": "inference",
                "claim": "The selected permission proposition is satisfied without deciding later approval.",
                "evidence_ids": citations(request, "policy_text") + citations(request, "question"),
            },
        ],
        "decisive_ground_indices": [0, 1, 2],
        "rationale": "The selected reading concerns submission permission only.",
        "uncertainties": [],
    }
    result = I.validate_answer(bundle, raw(answer))
    assert result["status"] == "valid", result
    assert result["selected_target_derived_in_code"]
    assert result["alternative_readings_preserved"][0]["reading_id"] == "r001"
    assert result["same_target_repair"] is False


def test_selected_reading_answer_changing_missing_fact_forces_no_call_abstention():
    public = {
        "id": "adoption-diagnostic",
        "policy_text": (
            "Each spouse may receive individual adoption pay only if that spouse satisfies Q. "
            "Joint adopters may instead designate one paid joint appointment."
        ),
        "question": "Can both spouses be paid when they jointly adopt?",
        "scenario": "The spouses are joint adopters. Individual satisfaction of Q is not stated.",
    }
    request, bound = frozen(public)
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The ordinary contextual reading asks whether each spouse can receive pay.",
        "preference_evidence_ids": citations(request, "question") + citations(request, "scenario"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="Each spouse is individually eligible to receive adoption pay.",
                mode="eligibility",
                scope="Individual paid eligibility of both spouses.",
                support="unresolved",
                quantifier="all",
                missing=(
                    missing(
                        request,
                        "Each spouse's satisfaction of Q is not established.",
                        "answer_changes",
                    ),
                ),
            ),
            reading(
                request,
                fit="plausible_alternative",
                yes_means="The joint adopters may designate one paid joint appointment.",
                mode="route_exists",
                scope="Availability of the separate joint-paid-appointment route.",
            ),
        ],
    }
    interpretation_request, binding = qualify(request, bound, payload)
    assert binding["status"] == "valid", binding
    assert binding["frame"]["disposition"] == "abstain_without_generation"
    assert binding["frame"]["abstention_reason"] == "preferred_interpretation_source_unresolved"
    bundle = I.prepare_answer_bundle(request, bound, interpretation_request, binding)
    assert bundle["request"] is None
    assert bundle["base_proposal_request"] is None
    with pytest.raises(ValueError, match="retains abstention"):
        I.validate_answer(bundle, raw({}))


def test_ambiguous_question_keeps_two_plausible_readings_and_does_not_generate():
    public = {
        "id": "genuine-ambiguity",
        "policy_text": "A permit allows filing; a later board vote determines approval.",
        "question": "Can the applicant proceed?",
        "scenario": "The applicant holds the permit but no board vote has happened.",
    }
    request, bound = frozen(public)
    payload = {
        "preference_status": "ambiguous_no_unique_preference",
        "preference_reason": "Proceed can naturally refer either to filing or to ultimate approval here.",
        "preference_evidence_ids": citations(request, "question") + citations(request, "scenario"),
        "readings": [
            reading(
                request,
                fit="plausible_alternative",
                yes_means="The applicant may file using the permit.",
                mode="permission_to_apply",
                scope="Permission to file.",
            ),
            reading(
                request,
                fit="plausible_alternative",
                yes_means="The board will approve the application.",
                mode="approved_outcome",
                scope="Ultimate approval.",
                support="unresolved",
                missing=(missing(request, "The board vote has not occurred.", "answer_changes"),),
            ),
        ],
    }
    interpretation_request, binding = qualify(request, bound, payload)
    assert binding["status"] == "valid", binding
    assert binding["frame"]["preferred_reading_id"] is None
    assert binding["frame"]["abstention_reason"] == "question_interpretation_ambiguous"
    bundle = I.prepare_answer_bundle(request, bound, interpretation_request, binding)
    assert bundle["request"] is None


def test_source_definite_cannot_hide_answer_changing_missing_fact():
    public = {
        "id": "material-missing-fact",
        "policy_text": "Eligibility requires condition C.",
        "question": "Is the claimant eligible?",
        "scenario": "Condition C is not stated.",
    }
    request, bound = frozen(public)
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question directly asks present eligibility.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The claimant is presently eligible.",
                mode="eligibility",
                scope="Present eligibility.",
                support="definite",
                missing=(missing(request, "Condition C is not established.", "answer_changes"),),
            )
        ],
    }
    _, binding = qualify(request, bound, payload)
    assert binding["status"] == "invalid"
    assert "source-definite" in binding["error"]


def test_duplicate_propositions_cannot_be_used_as_separate_readings():
    public = {
        "id": "duplicate-readings",
        "policy_text": "The stated route is available.",
        "question": "Is the stated route available?",
        "scenario": "The route is the one described by the policy.",
    }
    request, bound = frozen(public)
    one = reading(
        request,
        fit="plausible_alternative",
        yes_means="The stated route is available.",
        mode="route_exists",
        scope="Availability of the stated route.",
    )
    two = copy.deepcopy(one)
    payload = {
        "preference_status": "ambiguous_no_unique_preference",
        "preference_reason": "Purported ambiguity.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [one, two],
    }
    _, binding = qualify(request, bound, payload)
    assert binding["status"] == "invalid"
    assert "duplicate one proposition" in binding["error"]


def test_scope_mode_mismatch_cannot_be_selected_as_preferred_under_ambiguous_status():
    public = {
        "id": "mismatch-control",
        "policy_text": "The person may apply; approval is a separate decision.",
        "question": "May the person apply?",
        "scenario": "The person wants to apply.",
    }
    request, bound = frozen(public)
    payload = {
        "preference_status": "ambiguous_no_unique_preference",
        "preference_reason": "This intentionally malformed response names no two plausible readings.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [
            reading(
                request,
                fit="scope_mode_mismatch",
                yes_means="The person is already approved.",
                mode="approved_outcome",
                scope="Final approval.",
            )
        ],
    }
    _, binding = qualify(request, bound, payload)
    assert binding["status"] == "invalid"
    assert "at least two plausible" in binding["error"]


def test_candidate_cannot_return_or_replace_selected_interpretation():
    public = {
        "id": "candidate-target-immutable",
        "policy_text": "A holder may file Form Y.",
        "question": "May this holder file Form Y?",
        "scenario": "The person is a holder.",
    }
    request, bound = frozen(public)
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question asks filing permission.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The holder may file Form Y.",
                mode="permission_to_apply",
                scope="Permission to file Form Y.",
            )
        ],
    }
    interpretation_request, binding = qualify(request, bound, payload)
    bundle = I.prepare_answer_bundle(request, bound, interpretation_request, binding)
    answer = {
        "answer": "yes",
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The holder may file Form Y.",
                "evidence_ids": citations(request, "policy_text"),
            }
        ],
        "decisive_ground_indices": [0],
        "rationale": "The policy directly permits filing.",
        "uncertainties": [],
        "interpretation": {"yes_means": "A weaker replacement target."},
    }
    result = I.validate_answer(bundle, raw(answer))
    assert result["status"] == "invalid"
    assert "extra" in result["error"].lower()


def test_original_target_and_legacy_v3_request_are_byte_stable_after_v34_import():
    public = {
        "id": "legacy-stability",
        "policy_text": "A person may apply.",
        "question": "May the person apply?",
        "scenario": "The person wants to apply.",
    }
    request, bound = frozen(public)
    before_request = copy.deepcopy(request)
    before_target = copy.deepcopy(bound)
    interpretation_request = I.prepare_interpretation_request(request, bound)
    assert request == before_request
    assert bound == before_target
    R.verify_target_request(request)
    R.verify_target_binding(request, bound)
    assert interpretation_request["original_literal_target"] == before_target["target"]


def test_answer_invariant_missing_fact_does_not_block_decisive_categorical_answer():
    public = {
        "id": "postal-ban-invariant",
        "policy_text": "Applications sent by post are not accepted. Applications also have a filing deadline.",
        "question": "May this application be sent by post?",
        "scenario": "The applicant plans to use post. Whether the deadline has passed is not stated.",
    }
    request, bound = frozen(public)
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question asks specifically whether postal submission is permitted.",
        "preference_evidence_ids": citations(request, "question") + citations(request, "scenario"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The application may be submitted by post.",
                mode="permission_to_apply",
                scope="Permission to use postal submission.",
                support="definite",
                missing=(
                    missing(
                        request, "Deadline satisfaction is not established.", "answer_invariant"
                    ),
                ),
            )
        ],
    }
    interpretation_request, binding = qualify(request, bound, payload)
    assert binding["status"] == "valid", binding
    assert binding["frame"]["disposition"] == "candidate_generation"
    bundle = I.prepare_answer_bundle(request, bound, interpretation_request, binding)
    answer = {
        "answer": "no",
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The policy categorically excludes postal submissions.",
                "evidence_ids": citations(request, "policy_text"),
            },
            {
                "kind": "observed_fact",
                "claim": "The applicant plans to submit by post.",
                "evidence_ids": citations(request, "scenario"),
            },
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "Deadline uncertainty does not change the policy's postal-submission prohibition.",
        "uncertainties": [
            {
                "kind": "missing_fact",
                "description": "Deadline satisfaction remains unknown but does not change the selected claim.",
                "affected_ground_indices": [],
                "evidence_ids": citations(request, "policy_text") + citations(request, "scenario"),
            }
        ],
    }
    result = I.validate_answer(bundle, raw(answer))
    assert result["status"] == "valid", result
    assert result["wire_answer"]["answer"] == "no"


def test_true_source_gap_on_preferred_reading_retains_abstention_without_generation():
    public = {
        "id": "source-gap-control",
        "policy_text": "The policy describes filing dates but says nothing about waiver fees.",
        "question": "Is the waiver fee refundable?",
        "scenario": "A waiver fee was paid.",
    }
    request, bound = frozen(public)
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question directly asks refundability of the stated fee.",
        "preference_evidence_ids": citations(request, "question") + citations(request, "scenario"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The waiver fee is refundable.",
                mode="fact",
                scope="Refundability of the waiver fee.",
                support="unresolved",
            )
        ],
    }
    interpretation_request, binding = qualify(request, bound, payload)
    assert binding["status"] == "valid", binding
    assert binding["frame"]["abstention_reason"] == "preferred_interpretation_source_unresolved"
    bundle = I.prepare_answer_bundle(request, bound, interpretation_request, binding)
    assert bundle["request"] is None


def test_citation_only_differences_cannot_create_distinct_readings():
    request, bound = frozen(
        {
            "id": "citation-variants",
            "policy_text": "A holder may file Form Y.",
            "question": "May this holder file Form Y?",
            "scenario": "The person is a holder.",
        }
    )
    one = reading(
        request,
        fit="plausible_alternative",
        yes_means="The holder may file Form Y.",
        mode="permission_to_apply",
        scope="Permission to file Form Y.",
    )
    two = copy.deepcopy(one)
    two["proposition"]["context_evidence_ids"] = []
    _, binding = qualify(
        request,
        bound,
        {
            "preference_status": "ambiguous_no_unique_preference",
            "preference_reason": "Citation variants do not create another meaning.",
            "preference_evidence_ids": citations(request, "question"),
            "readings": [one, two],
        },
    )
    assert binding["status"] == "invalid"
    assert "duplicate one proposition" in binding["error"]


def test_scope_mismatches_are_preserved_as_rejected_not_qualified_alternatives():
    request, bound = frozen(
        {
            "id": "rejected-scope",
            "policy_text": "A holder may file Form Y. Approval is decided separately.",
            "question": "May this holder file Form Y?",
            "scenario": "The person is a holder.",
        }
    )
    preferred = reading(
        request,
        fit="preferred_contextual",
        yes_means="The holder may file Form Y.",
        mode="permission_to_apply",
        scope="Permission to file Form Y.",
    )
    rejected = reading(
        request,
        fit="scope_mode_mismatch",
        yes_means="The application is approved.",
        mode="approved_outcome",
        scope="Completed approval.",
        support="unresolved",
    )
    req, binding = qualify(
        request,
        bound,
        {
            "preference_status": "unique_preference",
            "preference_reason": "The question asks permission, not completed approval.",
            "preference_evidence_ids": citations(request, "question"),
            "readings": [preferred, rejected],
        },
    )
    bundle = I.prepare_answer_bundle(request, bound, req, binding)
    assert bundle["request"]["qualified_alternative_readings"] == []
    assert bundle["request"]["rejected_readings"][0]["fit"] == "scope_mode_mismatch"
    assert bundle["interpretation_binding"]["frame"]["readings"][1]["reading_id"] == "r001"


def test_interpretation_binding_preserves_pretty_first_bytes_and_rejects_substituted_context():
    request, bound = frozen(
        {
            "id": "exact-first-bytes",
            "policy_text": "A holder may file Form Y.",
            "question": "May this holder file Form Y?",
            "scenario": "The person is a holder.",
        }
    )
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question asks filing permission.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The holder may file Form Y.",
                mode="permission_to_apply",
                scope="Permission to file Form Y.",
            )
        ],
    }
    req = I.prepare_interpretation_request(request, bound)
    first = (json.dumps(payload, indent=2) + "\n").encode()
    binding = I.validate_interpretation_qualification(request, bound, req, first)
    I.verify_interpretation_binding(request, bound, req, binding)
    assert bytes.fromhex(binding["qualification_raw_hex"]) == first
    public = copy.deepcopy(request["public"])
    public["scenario"] = "Whether the person is a holder is not stated."
    other = R.prepare_target_request(public, protocol=request["protocol"])
    changed = copy.deepcopy(req)
    for key in ("public", "public_sha256", "citation_catalog", "citation_catalog_sha256"):
        changed[key] = other[key]
    changed.pop("request_sha256")
    changed = I.legacy._seal(changed)
    with pytest.raises(ValueError, match="different frozen target"):
        I.validate_interpretation_qualification(request, bound, changed, first)


def versioned_fixture():
    request, bound = frozen(
        {
            "id": "versioned-interpretation-contract",
            "policy_text": "A holder may file Form Y. Approval is decided separately.",
            "question": "May this holder file Form Y?",
            "scenario": "The person is a holder.",
        }
    )
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The question concerns filing permission.",
        "preference_evidence_ids": citations(request, "question"),
        "readings": [
            reading(
                request,
                fit="preferred_contextual",
                yes_means="The holder may file Form Y.",
                mode="permission_to_apply",
                scope="Filing permission.",
            )
        ],
    }
    req = I.prepare_interpretation_request(request, bound, protocol=I.PROTOCOL_V341)
    return request, bound, req, payload


def test_v341_advertises_citation_domains_and_preference_consistency_without_changing_default():
    request, bound, req, _ = versioned_fixture()
    old = I.prepare_interpretation_request(request, bound)
    assert old["protocol"] == I.PROTOCOL
    assert old["prompt"] == I.PROMPT
    assert old["response_schema"] == I.QuestionInterpretationQualification.model_json_schema()
    assert req["protocol"] == I.PROTOCOL_V341 and req["request_sha256"] != old["request_sha256"]
    schema = req["response_schema"]
    assert schema["$defs"]["LiteralTarget"]["properties"]["question_evidence_ids"]["items"][
        "enum"
    ] == citations(request, "question")
    support = schema["$defs"]["ReadingQualification"]["properties"]["support_evidence_ids"]
    assert [row["contains"]["enum"] for row in support["allOf"]] == [
        citations(request, "question"),
        citations(request, "policy_text"),
    ]
    unique, ambiguous = schema["allOf"]
    assert unique["then"]["properties"]["readings"]["maxContains"] == 1
    assert ambiguous["then"]["properties"]["readings"]["minContains"] == 2
    assert (
        "preferred_contextual"
        not in ambiguous["then"]["properties"]["readings"]["items"]["properties"]["fit"]["enum"]
    )
    I.verify_interpretation_request(req)


@pytest.mark.parametrize("defect", ["ambiguous_preferred", "support_without_question"])
def test_v341_keeps_native_rejections_for_observed_first_response_defects(defect):
    request, bound, req, payload = versioned_fixture()
    if defect == "ambiguous_preferred":
        payload["preference_status"] = "ambiguous_no_unique_preference"
    else:
        payload["readings"][0]["support_evidence_ids"] = citations(request, "policy_text")
    result = I.validate_interpretation_qualification(request, bound, req, raw(payload))
    assert result["status"] == "invalid"
    assert (
        "ambiguous interpretation" if defect == "ambiguous_preferred" else "policy and question"
    ) in result["error"]


def test_v341_preserves_exact_bytes_and_rejects_protocol_relabeling():
    request, bound, req, payload = versioned_fixture()
    first = (json.dumps(payload, indent=2) + "\n").encode()
    binding = I.validate_interpretation_qualification(request, bound, req, first)
    assert binding["status"] == "valid"
    I.verify_interpretation_binding(request, bound, req, binding)
    assert bytes.fromhex(binding["qualification_raw_hex"]) == first
    I.verify_answer_bundle(I.prepare_answer_bundle(request, bound, req, binding))
    changed = copy.deepcopy(req)
    changed["protocol"] = I.PROTOCOL
    changed.pop("request_sha256")
    with pytest.raises(ValueError, match="reconstruction changed"):
        I.verify_interpretation_request(I.legacy._seal(changed))
    with pytest.raises(ValueError, match="unknown"):
        I.prepare_interpretation_request(request, bound, protocol="unknown")
