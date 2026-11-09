"""Native negative releases require resolved dependencies and exact observations."""

import copy

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_preservation_v5 as v5
from test_source_measurement_binding import typed_context
from test_source_primitive_preservation_v5 import age_roles, cited_adjudication, combined_reply

from bench import source_primitive_preservation_observation_v5 as observation


@pytest.mark.parametrize(
    "outcome,facts,answer",
    [
        ("cannot_weaken_bound", {"age": 11}, "no"),
        ("unknown", {"age": 11}, "abstain"),
        ("cannot_weaken_bound", {"age": 12}, "abstain"),
        ("cannot_weaken_bound", {}, "abstain"),
    ],
)
def test_native_release_and_exact_decision_replay(outcome, facts, answer):
    ctx = typed_context()
    rb = age_roles(ctx)
    raw = combined_reply(ctx, rb)
    finding = v5._review(ctx, rb, raw, None)[3][0]
    kwargs = dict(
        role_binding=rb,
        raw_review=raw,
        source_adjudications={finding.finding_id: cited_adjudication(finding, outcome)},
    )
    proof = v5.prove_case(ctx, facts, **kwargs)
    decision = observation.qualify_structured_case(
        ctx,
        proof,
        native.canonical_bytes(facts),
        case_id="v5_native",
        quantifier="individual",
        **kwargs,
    )
    observation.verify_decision(ctx, decision, **kwargs)
    assert decision["answer"] == answer
    assert decision["release_authority"] == (answer == "no")
    assert not proof["release_authority"] and not decision["candidate_dispatch_authorized"]
    assert not decision["semantic_truth_verified"]
    forged = copy.deepcopy(decision)
    forged["release_authority"] = not decision["release_authority"]
    forged["sha256"] = native.digest({k: v for k, v in forged.items() if k != "sha256"})
    with pytest.raises(native.Error, match="differs from replay"):
        observation.verify_decision(ctx, forged, **kwargs)


def test_v5_schema_cache_isolation_and_forged_request_rejection():
    ctx = typed_context()
    rb = age_roles(ctx)
    request = v5.make_review_request(ctx, rb)
    original_hash = request.request_sha256
    request.review_schema["properties"]["protocol"]["const"] = "forged"
    assert v5.make_review_request(ctx, rb).request_sha256 == original_hash
    forged = request.model_dump(mode="json")
    forged["request_sha256"] = native.digest(
        {k: v for k, v in forged.items() if k != "request_sha256"}
    )
    with pytest.raises(ValueError, match="schema or contract changed"):
        v5.ReviewRequest.model_validate(forged)


def test_missing_review_never_qualifies_even_with_a_mathematical_negative():
    ctx = typed_context()
    rb = age_roles(ctx)
    proof = v5.prove_case(ctx, {"age": 11}, role_binding=rb)
    v5.verify_case(ctx, proof, role_binding=rb)
    assert proof["mathematical_answer"] == "no"
    assert not proof["source_hypothesis_qualified"]
