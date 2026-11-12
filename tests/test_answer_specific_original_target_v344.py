"""V3.4.4 literal-target truth is independent of layer diagnostics."""

import copy

from test_answer_specific_original_target_v343 import (
    answer_payload,
    citations,
    make_bundle,
    raw,
)
from test_answer_specific_original_target_v343 import (
    review_payload as previous_review_payload,
)

from bench import answer_specific_original_target_v343 as V343
from bench import answer_specific_original_target_v344 as P


def review_payload(request, *, decision="retain", truth=None, relation="aligned", diagnostic=None):
    candidate = request["frozen_candidate"]["answer"]
    truth = truth or candidate
    reply = previous_review_payload(request, decision=decision, exact=candidate)
    if diagnostic is not None:
        layer = request["claim_layer"]
        if layer in {"conditional_route", "rule_or_type"}:
            reply["applicability"]["rule_existence"] = diagnostic
        elif layer == "present_eligibility":
            reply["applicability"]["individual_applicability"] = diagnostic
        else:
            reply["applicability"]["successful_outcome"] = diagnostic
    reply["literal_target_truth"] = {
        "value": truth,
        "relation_to_selected_diagnostic": relation,
        "reason": "Assess the exact literal proposition separately from layer diagnostics.",
        "evidence_ids": citations(request, "policy_text")
        + citations(request, "question")
        + citations(request, "scenario"),
    }
    return reply


def prepare(*, answer="yes", layer="present_eligibility"):
    bundle = make_bundle(max_proposals=1, layer=layer)
    proposal = P.validate_proposal(
        bundle, "original", raw(answer_payload(bundle["requests"]["original"], answer))
    )
    request = P.prepare_review_request(bundle, proposal)
    return bundle, proposal, request


def test_governing_diagnostic_yes_and_literal_yes_retain_when_aligned():
    bundle, _, request = prepare(answer="yes", layer="rule_or_type")
    result = P.validate_review(bundle, request, raw(review_payload(request, relation="aligned")))
    assert result["status"] == "valid"
    assert result["released_answer"] == "yes"


def test_existing_rule_can_coexist_with_literal_no_when_relation_is_reversed():
    bundle, _, request = prepare(answer="no", layer="rule_or_type")
    reply = review_payload(request, truth="no", diagnostic="yes", relation="reversed")
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid"
    assert result["released_answer"] == "no"
    assert result["review"]["applicability"]["rule_existence"] == "yes"
    assert result["review"]["literal_target_truth"]["value"] == "no"


def test_literal_truth_not_layer_diagnostic_is_compared_with_candidate():
    bundle, _, request = prepare(answer="yes", layer="rule_or_type")
    reply = review_payload(request, truth="yes", diagnostic="no", relation="reversed")
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid"
    assert result["released_answer"] == "yes"


def test_binary_candidate_rejects_when_literal_target_is_undetermined():
    bundle, _, request = prepare(answer="no", layer="rule_or_type")
    reply = review_payload(
        request,
        decision="reject",
        truth="undetermined",
        diagnostic="yes",
        relation="not_equivalent",
    )
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid"
    assert result["released_answer"] == "abstain"


def test_wrong_literal_polarity_cannot_retain_even_if_diagnostic_matches_candidate():
    bundle, _, request = prepare(answer="yes", layer="rule_or_type")
    reply = review_payload(request, truth="no", diagnostic="yes", relation="reversed")
    assert P.validate_review(bundle, request, raw(reply))["status"] == "invalid"
    reply["decision"] = "reject"
    assert P.validate_review(bundle, request, raw(reply))["status"] == "valid"


def test_layer_fit_still_blocks_even_when_literal_truth_matches_candidate():
    bundle, _, request = prepare(answer="yes", layer="rule_or_type")
    reply = review_payload(request)
    reply["target_layer"] = {
        **reply["target_layer"],
        "status": "defective",
        "reason": "Rule existence weakens the exact individual future-status proposition.",
    }
    assert P.validate_review(bundle, request, raw(reply))["status"] == "invalid"
    reply["decision"] = "reject"
    assert P.validate_review(bundle, request, raw(reply))["status"] == "valid"


def test_declared_polarity_relation_must_match_recorded_values():
    bundle, _, request = prepare(answer="no", layer="rule_or_type")
    reply = review_payload(request, truth="no", diagnostic="yes", relation="aligned")
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "aligned diagnostic relation" in result["error"]


def test_v343_review_protocol_and_closed_semantics_remain_distinct():
    assert V343.REVIEW_PROTOCOL == "answer-specific-layered-revalidation-v3.4.3"
    assert P.REVIEW_PROTOCOL != V343.REVIEW_PROTOCOL
    bundle, _, request = prepare(answer="yes")
    reply = review_payload(request)
    old = copy.deepcopy(reply)
    old.pop("literal_target_truth")
    assert P.validate_review(bundle, request, raw(old))["status"] == "invalid"


def test_resolution_uses_v344_review_without_falling_back_to_v343_semantics():
    bundle, proposal, request = prepare(answer="no", layer="rule_or_type")
    reply = review_payload(request, truth="no", diagnostic="yes", relation="reversed")
    result = P.validate_review(bundle, request, raw(reply))
    resolved = P.resolve_lanes(
        bundle,
        {"original": proposal},
        {"original": (request, result)},
    )
    assert resolved["format"] == P.RESOLUTION_FORMAT
    assert resolved["original_target_primary"]["answer"] == "no"


def test_selected_diagnostic_must_be_assessed_even_if_truth_is_separate():
    bundle, _, request = prepare(answer="yes", layer="rule_or_type")
    reply = review_payload(request, diagnostic="not_required", relation="unresolved")
    assert P.validate_review(bundle, request, raw(reply))["status"] == "invalid"
