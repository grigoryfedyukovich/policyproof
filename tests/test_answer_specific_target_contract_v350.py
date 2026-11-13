"""V3.5.0 code-owned layer and explicit temporal target anchor."""

from test_answer_specific_original_target_v343 import citations, raw

from bench import answer_specific_reference_v3 as R
from bench import answer_specific_target_contract_v350 as T


def frozen(
    *,
    mode="permission_to_apply",
    time="For the interrupted period.",
    question="Is this person entitled to pay for the interrupted course period?",
    scenario="Hail interrupted a scheduled training period.",
):
    public = {
        "id": "v350-target-anchor",
        "policy_text": "Workers may be paid for covered course time.",
        "question": question,
        "scenario": scenario,
    }
    request = R.prepare_target_request(public, protocol=R.TARGET_PROTOCOL_V3)
    payload = {
        "target": {
            "yes_means": "This person is entitled to pay for the exact interrupted period.",
            "answer_mode": mode,
            "quantifier": "individual",
            "time": time,
            "scope": "The exact interrupted course period.",
            "explicit_conditions": [],
            "question_evidence_ids": citations(request, "question"),
            "context_evidence_ids": citations(request, "scenario"),
        },
        "source_justification": "Freeze the exact literal target.",
        "policy_evidence_ids": citations(request, "policy_text"),
        "limitations": [],
    }
    bound = R.validate_target_qualification(request, raw(payload))
    assert bound["status"] == "valid"
    return request, bound


def qualify(request, bound, basis="unspecified_temporal_basis"):
    req = T.prepare_target_contract_request(request, bound)
    payload = {
        "temporal_basis": basis,
        "reason": "Classify only the exact frozen target and cited context; preserve "
        + basis
        + ".",
        "evidence_ids": citations(request, "question") + citations(request, "scenario"),
    }
    result = T.validate_target_contract(request, bound, req, raw(payload))
    assert result["status"] == "valid", result
    return req, result


def test_claim_layer_is_derived_from_frozen_answer_mode_not_model_authored():
    request, bound = frozen(mode="permission_to_apply")
    req, result = qualify(request, bound)
    assert req["code_owned_claim_layer"] == "present_eligibility"
    assert "claim_layer" not in req["response_schema"]["properties"]
    assert result["anchor"]["claim_layer"] == "present_eligibility"
    assert result["anchor"]["layer_derivation"] == "answer_mode_code_owned"


def test_route_exists_maps_to_conditional_route_without_source_author_choice():
    request, bound = frozen(mode="route_exists")
    _, result = qualify(request, bound, "attended_or_completed_hours")
    assert result["anchor"]["claim_layer"] == "conditional_route"


def test_unspecified_time_is_preserved_as_unspecified_not_silently_narrowed():
    request, bound = frozen(time="For the specific period cut short by hail.")
    _, result = qualify(request, bound, "unspecified_temporal_basis")
    assert result["anchor"]["target_time_text"] == "For the specific period cut short by hail."
    assert result["anchor"]["temporal_basis"] == "unspecified_temporal_basis"
    assert result["anchor"]["target_rewritten"] is False


def test_temporal_anchor_accepts_explicit_completed_and_cancelled_controls():
    for basis in ("attended_or_completed_hours", "cancelled_scheduled_hours"):
        time = (
            "The two course hours actually attended."
            if basis == "attended_or_completed_hours"
            else "The two scheduled course hours cancelled before attendance."
        )
        request, bound = frozen(
            time=time, question="Am I entitled to pay for " + time.lower() + "?", scenario=time
        )
        _, result = qualify(request, bound, basis)
        assert result["anchor"]["temporal_basis"] == basis


def test_temporal_response_cannot_smuggle_a_claim_layer():
    request, bound = frozen()
    req = T.prepare_target_contract_request(request, bound)
    payload = {
        "temporal_basis": "unspecified_temporal_basis",
        "reason": "Time is not distinguished.",
        "evidence_ids": citations(request, "question"),
        "claim_layer": "conditional_route",
    }
    result = T.validate_target_contract(request, bound, req, raw(payload))
    assert result["status"] == "invalid"
