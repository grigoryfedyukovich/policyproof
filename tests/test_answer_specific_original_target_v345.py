"""V3.4.5 typed exception/default materiality controls."""


from bench import answer_specific_original_target_v344 as V344
from bench import answer_specific_original_target_v345 as P
from test_answer_specific_original_target_v343 import answer_payload, citations, make_bundle, raw
from test_answer_specific_original_target_v344 import review_payload as literal_review_payload


def prepare(*, answer="yes", exact_reading=False, uncertainty=None):
    bundle = make_bundle(max_proposals=1, exact_reading=exact_reading)
    proposal = P.validate_proposal(
        bundle,
        "original",
        raw(answer_payload(bundle["requests"]["original"], answer, uncertainty=uncertainty)),
    )
    request = P.prepare_review_request(bundle, proposal)
    return bundle, proposal, request


def base_reply(request, *, decision="retain", truth=None):
    reply = literal_review_payload(request, decision=decision, truth=truth)
    for fact_id, item in reply["fact_assessments"].items():
        origin = next(row["origin"] for row in request["fact_catalog"] if row["fact_id"] == fact_id)
        item["role"] = {
            "candidate_uncertainty": "candidate_uncertainty",
            "interpretation_missing_fact": "interpretation_missing_fact",
        }.get(origin, "ordinary_prerequisite")
        item["exception_id"] = None
    reply["exception_assessments"] = {}
    return reply


def exception_profile(request, *, activation_fact, activation_status, override_fact=None, override_status="not_applicable"):
    policy = citations(request, "policy_text")
    context = citations(request, "question") + citations(request, "scenario")
    return {
        "activation_fact_ids": [activation_fact],
        "override_fact_ids": [override_fact] if override_fact else [],
        "default_rule": {
            "status": "supported",
            "reason": "The policy states an ordinary/default rule for the reported class.",
            "evidence_ids": policy,
        },
        "exception_rule": {
            "status": "supported",
            "reason": "The policy separately defines the exceptional category.",
            "evidence_ids": policy,
        },
        "activation_status": activation_status,
        "activation_reason": "Classify only the reported facts that activate the exception.",
        "activation_evidence_ids": context,
        "override_status": override_status,
        "override_reason": "Record any separately reported override/carry-back without inferring it.",
        "override_evidence_ids": policy + context,
    }


def type_exception(reply, request, fact_id, *, status="unknown", effect="answer_changes", activation="unreported_possible"):
    reply["fact_assessments"][fact_id].update(
        status=status,
        effect=effect,
        role="exception_activation",
        exception_id="e000",
    )
    reply["exception_assessments"]["e000"] = exception_profile(
        request, activation_fact=fact_id, activation_status=activation
    )


def test_unreported_possible_exception_no_longer_blocks_supported_default_yes():
    bundle, _, request = prepare(answer="yes")
    reply = base_reply(request, truth="yes")
    type_exception(reply, request, "a000")
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid"
    assert result["released_answer"] == "yes"


def test_same_unknown_exception_remains_blocking_under_strict_v344_semantics():
    bundle, proposal, _ = prepare(answer="yes")
    request = V344.prepare_review_request(bundle, proposal)
    reply = literal_review_payload(request, truth="yes")
    reply["fact_assessments"]["a000"].update(status="unknown", effect="answer_changes")
    assert V344.validate_review(bundle, request, raw(reply))["status"] == "invalid"
    reply["decision"] = "reject"
    assert V344.validate_review(bundle, request, raw(reply))["status"] == "valid"


def test_reported_exception_activation_can_support_literal_no_without_relaxation():
    bundle, _, request = prepare(answer="no")
    reply = base_reply(request, truth="no")
    type_exception(
        reply,
        request,
        "a000",
        status="established_true",
        effect="answer_changes",
        activation="reported_true",
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid"
    assert result["released_answer"] == "no"


def test_reported_override_is_recorded_separately_from_exception_activation():
    bundle, _, request = prepare(answer="yes", exact_reading=True)
    assert {row["fact_id"] for row in request["fact_catalog"]} == {"a000", "i_r000_m000"}
    reply = base_reply(request, truth="yes")
    reply["fact_assessments"]["a000"].update(
        status="established_true",
        effect="answer_changes",
        role="exception_activation",
        exception_id="e000",
    )
    reply["fact_assessments"]["i_r000_m000"].update(
        status="established_true",
        effect="answer_changes",
        role="exception_override",
        exception_id="e000",
    )
    reply["exception_assessments"]["e000"] = exception_profile(
        request,
        activation_fact="a000",
        activation_status="reported_true",
        override_fact="i_r000_m000",
        override_status="reported_true",
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid"
    assert result["released_answer"] == "yes"


def test_genuinely_ambiguous_exception_membership_remains_blocking():
    bundle, _, request = prepare(answer="yes")
    reply = base_reply(request, decision="reject", truth="undetermined")
    reply["literal_target_truth"]["relation_to_selected_diagnostic"] = "not_equivalent"
    type_exception(reply, request, "a000", activation="genuinely_ambiguous")
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid"
    assert result["released_answer"] == "abstain"


def test_unknown_ordinary_prerequisite_remains_blocking_in_defeasible_arm():
    bundle, _, request = prepare(answer="yes")
    reply = base_reply(request, truth="yes")
    reply["fact_assessments"]["a000"].update(
        status="unknown", effect="answer_changes", role="ordinary_prerequisite"
    )
    assert P.validate_review(bundle, request, raw(reply))["status"] == "invalid"
    reply["decision"] = "reject"
    assert P.validate_review(bundle, request, raw(reply))["status"] == "valid"


def test_candidate_uncertainty_cannot_be_laundered_into_unreported_exception():
    bundle, _, request = prepare(answer="yes", uncertainty="A candidate-only possible exception.")
    reply = base_reply(request, truth="yes")
    reply["fact_assessments"]["u000"].update(
        status="unknown",
        effect="answer_changes",
        role="exception_activation",
        exception_id="e000",
    )
    reply["exception_assessments"]["e000"] = exception_profile(
        request, activation_fact="u000", activation_status="unreported_possible"
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "candidate uncertainty cannot be retyped" in result["error"]


def test_unreported_exception_relaxation_requires_supported_default_and_exception_rules():
    bundle, _, request = prepare(answer="yes")
    reply = base_reply(request, truth="yes")
    type_exception(reply, request, "a000")
    reply["exception_assessments"]["e000"]["default_rule"].update(
        status="unresolved",
        reason="The ordinary/default rule itself is not established.",
    )
    assert P.validate_review(bundle, request, raw(reply))["status"] == "invalid"
    reply["decision"] = "reject"
    assert P.validate_review(bundle, request, raw(reply))["status"] == "valid"


def test_exception_links_must_match_typed_fact_roles_exactly():
    bundle, _, request = prepare(answer="yes")
    reply = base_reply(request, truth="yes")
    type_exception(reply, request, "a000")
    reply["exception_assessments"]["e000"]["activation_fact_ids"] = ["missing"]
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "activation links differ" in result["error"]


def test_v344_strict_protocol_remains_distinct_from_defeasible_arm():
    assert V344.REVIEW_PROTOCOL == "answer-specific-literal-truth-revalidation-v3.4.4"
    assert P.REVIEW_PROTOCOL != V344.REVIEW_PROTOCOL
    bundle, proposal, request = prepare(answer="yes")
    strict = V344.prepare_review_request(bundle, proposal)
    assert "materiality_policy" not in strict
    assert request["materiality_policy"] == P.MATERIALITY_POLICY


def test_resolution_uses_defeasible_review_and_retains_original_primary():
    bundle, proposal, request = prepare(answer="yes")
    reply = base_reply(request, truth="yes")
    type_exception(reply, request, "a000")
    result = P.validate_review(bundle, request, raw(reply))
    resolved = P.resolve_lanes(
        bundle,
        {"original": proposal},
        {"original": (request, result)},
    )
    assert resolved["format"] == P.RESOLUTION_FORMAT
    assert resolved["original_target_primary"]["answer"] == "yes"
