"""V2 preservation distinguishes necessary bounds from complete policy certainty."""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest
from app.compiler.evaluator import evaluate
from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_necessity as primitive
from app.translation import source_primitive_preservation as preservation
from app.translation import source_quantity_target as quantity
from pydantic import ValidationError
from test_source_primitive_necessity import approved_review as approved_v1
from test_source_primitive_necessity import build_context, response_body

from bench import source_primitive_preservation_observation as observation


def floor_context():
    return build_context(
        policy="The minimum age is either 16 or 17; nobody below 16 is authorized.",
        measurement_id="age_years",
        role="age_years",
        unit="years",
        minimum=0,
        operator="ge",
        bound=16,
        uncertainties=[
            dict(
                uncertainty_id="floor_choice",
                claim_ids=["source_bound"],
                source_quote_ids=["policy"],
                reason="Whether the floor is 16 or 17 remains unknown.",
            )
        ],
    )


def review_body(
    context,
    *,
    quantity_target=None,
    effect="cannot_weaken",
    measurement_status="supported",
    preservation_status="preserved",
    findings=(),
):
    request = preservation.make_review_request(context, quantity_target=quantity_target)
    return dict(
        protocol=preservation.REVIEW_PROTOCOL,
        request_sha256=request.request_sha256,
        source_context_sha256=request.source_context_sha256,
        freeze_sha256=context.freeze.freeze_sha256,
        quantity_target_sha256=request.quantity_target_sha256,
        measurement_assessments=[
            dict(
                measurement_id=m.measurement.measurement_id,
                status=measurement_status,
                source_quote_ids=["policy"],
                reason="Independent primitive/unit/physical-domain fidelity judgment.",
            )
            for m in context.freeze.measurements
        ],
        claim_assessments=[
            dict(
                claim_id=n.necessity.claim_id,
                preservation=preservation_status,
                source_quote_ids=["policy"],
                reason="Independent full-source necessary-bound preservation judgment.",
            )
            for n in context.freeze.necessities
        ],
        uncertainty_assessments=[
            dict(
                uncertainty_id=u.uncertainty_id,
                claim_id=cid,
                effect=effect,
                source_quote_ids=["policy"],
                reason="The source requires at least the nominated floor in every described completion.",
                remaining_policy_ambiguity="Broader source details remain unknown without weakening this bound.",
            )
            for u in context.freeze.uncertainties
            for cid in u.claim_ids
        ],
        findings=list(findings),
        interpretation="Synthetic fresh independent V2 preservation review; no global approval assertion.",
    )


def raw_review(context, **kwargs):
    return native.canonical_bytes(review_body(context, **kwargs))


def rehash(value, field="sha256"):
    body = {k: v for k, v in value.items() if k != field}
    return {**body, field: native.digest(body)}


def test_stronger_floor_can_remain_uncertain_while_weaker_necessity_releases_no():
    context = floor_context()
    background = preservation.Finding(
        finding_id="actual_floor_unknown",
        impact="background_only",
        claim_ids=("source_bound",),
        source_quote_ids=("policy",),
        reason="The actual threshold 16 or 17 is unresolved; all alternatives preserve at least 16.",
    )
    review = raw_review(context, findings=(background.model_dump(mode="json"),))
    assert preservation.review_blockers(context, review) == []
    proof = preservation.prove_case(context, {"age_years": 15}, raw_review=review)
    assert proof["mathematical_answer"] == "no" and proof["source_hypothesis_qualified"]
    assert proof["all_claims_preserved"] and proof["author_uncertainty_ids"] == ["floor_choice"]
    assert (
        proof["answer"] == "abstain"
        and not proof["release_authority"]
        and not proof["candidate_dispatch_authorized"]
    )
    preservation.verify_case(context, proof, raw_review=review)
    decision = observation.qualify_structured_case(
        context,
        proof,
        b'{"age_years":15}',
        case_id="below_weak_floor",
        quantifier="individual",
        raw_review=review,
    )
    assert (
        decision["answer"] == "no"
        and decision["release_authority"]
        and not decision["candidate_dispatch_authorized"]
    )
    observation.verify_decision(context, decision, raw_review=review)
    at_floor = preservation.prove_case(context, {"age_years": 16}, raw_review=review)
    assert at_floor["mathematical_answer"] == "unknown"


@pytest.mark.parametrize("effect", ["may_weaken", "unknown"])
def test_weaker_or_unknown_possible_floor_blocks_even_with_claim_preserved(effect):
    context = floor_context()
    review = raw_review(context, effect=effect)
    proof = preservation.prove_case(context, {"age_years": 15}, raw_review=review)
    assert proof["mathematical_answer"] == "no" and not proof["source_hypothesis_qualified"]
    assert not proof["all_claims_preserved"]
    decision = observation.qualify_structured_case(
        context, proof, b'{"age_years":15}', case_id=effect, quantifier="all", raw_review=review
    )
    assert decision["answer"] == "abstain" and not decision["release_authority"]


@pytest.mark.parametrize(
    "possible_cap,effect,qualified",
    [(5, "cannot_weaken", True), (7, "may_weaken", False), (7, "unknown", False)],
)
def test_capacity_monotonic_directions_require_explicit_independent_effect(
    possible_cap, effect, qualified
):
    context = build_context(
        policy=f"The ordinary capacity is 6; a possible alternative capacity is {possible_cap}.",
        uncertainties=[
            dict(
                uncertainty_id="capacity_choice",
                claim_ids=["source_bound"],
                source_quote_ids=["policy"],
                reason="Alternative capacity is unresolved.",
            )
        ],
    )
    review = raw_review(context, effect=effect)
    proof = preservation.prove_case(context, {"party_size": 7}, raw_review=review)
    assert (
        proof["mathematical_answer"] == "no" and proof["source_hypothesis_qualified"] is qualified
    )


@pytest.mark.parametrize("status", ["unsupported", "unknown"])
def test_measurement_fidelity_blocks_regardless_of_other_preserved_statuses(status):
    context = floor_context()
    proof = preservation.prove_case(
        context, {"age_years": 15}, raw_review=raw_review(context, measurement_status=status)
    )
    assert proof["mathematical_answer"] == "no" and not proof["source_hypothesis_qualified"]


@pytest.mark.parametrize("status", ["not_preserved", "unknown"])
def test_claim_status_blocks_even_when_every_author_issue_cannot_weaken(status):
    context = floor_context()
    proof = preservation.prove_case(
        context, {"age_years": 15}, raw_review=raw_review(context, preservation_status=status)
    )
    assert not proof["source_hypothesis_qualified"]


def test_full_source_omission_finding_blocks_even_with_empty_author_uncertainties():
    context = build_context()
    finding = dict(
        finding_id="omitted_override",
        impact="blocks_preservation",
        claim_ids=["source_bound"],
        measurement_ids=[],
        source_quote_ids=["policy"],
        reason="Full-source review found a relevant possible override omitted by the author.",
    )
    review = raw_review(context, findings=(finding,))
    assert preservation.review_blockers(context, review) == ["finding:omitted_override"]
    proof = preservation.prove_case(context, {"party_size": 7}, raw_review=review)
    assert not proof["source_hypothesis_qualified"]
    assert "ENTIRE frozen source" in preservation.make_review_request(context).review_contract


def test_code_owned_counterexample_is_feasible_and_bound_false_not_sufficiency():
    context = floor_context()
    request = preservation.make_review_request(context)
    obligation = request.claim_obligations[0]
    assert obligation.implication == context.freeze.necessities[0].assertion
    mid = context.freeze.measurements[0].symbol_id
    feasible = context.freeze.feasibility_symbol_id
    assert evaluate(obligation.weakening_condition, {mid: 15, feasible: True}) is True
    assert evaluate(obligation.weakening_condition, {mid: 16, feasible: False}) is False
    assert evaluate(obligation.negated_consequent, {mid: 16, feasible: False}) is False
    assert "still being ineligible is NOT a weakening counterexample" in request.review_contract
    assert "observations" not in request.model_dump(mode="json")


def multi_context():
    base = floor_context()
    body = json.loads(base.raw_author_response)
    body["necessities"].append(
        {**body["necessities"][0], "claim_id": "second_bound", "operator": "le", "bound": 100}
    )
    body["uncertainties"][0]["claim_ids"].append("second_bound")
    raw = native.canonical_bytes(body)
    return primitive.Context(
        base.source,
        base.authoring_request,
        raw,
        primitive.materialize_authoring_reply(base.source, base.authoring_request, raw),
    )


def test_every_exact_uncertainty_claim_edge_is_required_no_subset_filtering():
    context = multi_context()
    body = review_body(context)
    assert len(body["uncertainty_assessments"]) == 2
    preservation.review_blockers(context, native.canonical_bytes(body))
    body["uncertainty_assessments"].pop()
    with pytest.raises(native.Error, match="preservation_review_coverage"):
        preservation.review_blockers(context, native.canonical_bytes(body))
    body = review_body(context)
    body["claim_assessments"][0]["preservation"] = "unknown"
    assert preservation.review_blockers(context, native.canonical_bytes(body))


@pytest.mark.parametrize(
    "mutation",
    [
        lambda b: b["measurement_assessments"].clear(),
        lambda b: b["claim_assessments"].clear(),
        lambda b: b["uncertainty_assessments"].clear(),
        lambda b: b["measurement_assessments"].append(
            copy.deepcopy(b["measurement_assessments"][0])
        ),
        lambda b: b["claim_assessments"].append(copy.deepcopy(b["claim_assessments"][0])),
        lambda b: b["uncertainty_assessments"].append(
            copy.deepcopy(b["uncertainty_assessments"][0])
        ),
        lambda b: b["measurement_assessments"][0].update(measurement_id="foreign"),
        lambda b: b["claim_assessments"][0].update(claim_id="foreign"),
        lambda b: b["uncertainty_assessments"][0].update(uncertainty_id="foreign"),
        lambda b: b["uncertainty_assessments"][0].update(claim_id="foreign"),
        lambda b: b["claim_assessments"][0].update(source_quote_ids=["foreign"]),
    ],
)
def test_missing_duplicate_foreign_or_wrong_citation_assessments_reject(mutation):
    context = floor_context()
    body = review_body(context)
    mutation(body)
    with pytest.raises((ValueError, native.Error)):
        preservation.review_blockers(context, native.canonical_bytes(body))


def test_contradictory_duplicate_claim_judgments_are_not_merged():
    context = floor_context()
    body = review_body(context)
    body["claim_assessments"].append(
        {**body["claim_assessments"][0], "preservation": "not_preserved"}
    )
    with pytest.raises(ValueError, match="duplicate"):
        preservation.review_blockers(context, native.canonical_bytes(body))


@pytest.mark.parametrize(
    "field", ["request_sha256", "source_context_sha256", "freeze_sha256", "quantity_target_sha256"]
)
def test_response_binding_headers_are_exact(field):
    context = floor_context()
    body = review_body(context)
    body[field] = "f" * 64
    with pytest.raises(native.Error, match="preservation_review_binding"):
        preservation.review_blockers(context, native.canonical_bytes(body))


def test_v2_protocol_is_required_and_v1_reply_or_global_bool_cannot_substitute():
    context = floor_context()
    body = review_body(context)
    body.pop("protocol")
    with pytest.raises(ValidationError):
        preservation.review_blockers(context, native.canonical_bytes(body))
    with pytest.raises(ValidationError):
        preservation.review_blockers(context, approved_v1(context))
    for updates in ({"approved": True}, {"unresolved_uncertainty_ids": []}):
        with pytest.raises(ValidationError):
            preservation.review_blockers(
                context, native.canonical_bytes({**review_body(context), **updates})
            )


@pytest.mark.parametrize(
    "field",
    ["review_schema", "review_contract", "source_context_sha256", "claim_obligations", "target"],
)
def test_rehashed_request_schema_contract_obligations_and_target_edits_reject(field):
    context = floor_context()
    request = preservation.make_review_request(context).model_dump(mode="json")
    if field == "review_schema":
        request[field] = {}
    elif field == "review_contract":
        request[field] += " altered"
    elif field == "source_context_sha256":
        request[field] = "f" * 64
    elif field == "claim_obligations":
        request[field][0]["negated_consequent"] = request[field][0]["implication"]["consequent"]
    else:
        request[field]["target_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        preservation.ReviewRequest.model_validate(rehash(request, "request_sha256"))


@pytest.mark.parametrize("facts", [{"age_years": 16}, {"age_years": 18}, {}])
def test_supported_nonviolating_or_missing_measurement_never_gives_yes(facts):
    context = floor_context()
    review = raw_review(context)
    proof = preservation.prove_case(context, facts, raw_review=review)
    assert proof["mathematical_answer"] == "unknown"
    decision = observation.qualify_structured_case(
        context,
        proof,
        native.canonical_bytes(facts),
        case_id="not_no",
        quantifier="all",
        raw_review=review,
    )
    assert decision["answer"] == "abstain" and not decision["release_authority"]
    assert not decision["candidate_dispatch_authorized"]


def test_missing_review_math_no_remains_unqualified():
    context = floor_context()
    proof = preservation.prove_case(context, {"age_years": 15})
    assert proof["mathematical_answer"] == "no" and not proof["source_hypothesis_qualified"]
    decision = observation.qualify_structured_case(
        context, proof, b'{"age_years":15}', case_id="missing", quantifier="all"
    )
    assert decision["answer"] == "abstain" and not decision["release_authority"]


def test_native_physical_domains_and_strict_integer_observations_are_unchanged():
    party = build_context()
    age = floor_context()
    for facts in ({"party_size": 0}, {"party_size": -1}, {"party_size": True}, {"policy_state": 1}):
        with pytest.raises(native.Error):
            preservation.prove_case(party, facts)
    with pytest.raises(native.Error, match="primitive_observation_domain"):
        preservation.prove_case(age, {"age_years": -1})
    assert preservation.prove_case(age, {"age_years": 0})["mathematical_answer"] == "no"


def test_rehashed_proof_formula_status_and_sat_polarity_forgery_reject():
    context = floor_context()
    review = raw_review(context)
    proof = preservation.prove_case(context, {"age_years": 16}, raw_review=review)
    for field in ("formula", "source_context_sha256", "all_claims_preserved", "release_authority"):
        edited = copy.deepcopy(proof)
        if field == "formula":
            edited[field]["rules"].pop()
            edited["formula_sha256"] = native.digest(edited[field])
        elif field == "source_context_sha256":
            edited[field] = "f" * 64
        else:
            edited[field] = not edited[field]
        with pytest.raises(native.Error, match="preservation_proof_replay"):
            preservation.verify_case(context, rehash(edited), raw_review=review)
    edited = copy.deepcopy(proof)
    positive = next(r for r in edited["solver_checks"] if r["check"] == "positive")
    positive["witness"][context.freeze.feasibility_symbol_id] = False
    positive["witness"][context.source.target.output_symbol_id] = False
    with pytest.raises(native.Error, match="primitive_witness"):
        preservation.verify_case(context, rehash(edited), raw_review=review)
    edited = copy.deepcopy(proof)
    edited["solver_checks"][0]["status"] = "unsat"
    with pytest.raises(native.Error, match="preservation_proof_replay"):
        preservation.verify_case(context, rehash(edited), raw_review=review)
    edited = copy.deepcopy(proof)
    edited["solver_checks"][0]["witness"]["spn_obs_age_years"] = True
    with pytest.raises(native.Error, match="primitive_witness"):
        preservation.verify_case(context, rehash(edited), raw_review=review)


def test_raw_review_and_author_source_edits_cannot_replay():
    context = floor_context()
    review = raw_review(context)
    proof = preservation.prove_case(context, {"age_years": 15}, raw_review=review)
    with pytest.raises(native.Error, match="preservation_proof_replay"):
        preservation.verify_case(context, proof, raw_review=review + b"\n")
    with pytest.raises(native.Error, match="primitive_replay"):
        preservation.prove_case(
            replace(context, raw_author_response=context.raw_author_response + b"\n"),
            {"age_years": 15},
            raw_review=review,
        )
    changed = context.source.model_copy(
        update={"policy_text": context.source.policy_text + " Changed."}
    )
    with pytest.raises((ValueError, native.Error)):
        preservation.make_review_request(replace(context, source=changed))
    text = review.decode()
    duplicate = (text[:-1] + ',"protocol":"' + preservation.REVIEW_PROTOCOL + '"}').encode()
    with pytest.raises(ValueError, match="duplicate"):
        preservation.review_blockers(context, duplicate)


def test_rehashed_decision_positive_or_source_lineage_edit_rejects():
    context = floor_context()
    review = raw_review(context)
    proof = preservation.prove_case(context, {"age_years": 15}, raw_review=review)
    decision = observation.qualify_structured_case(
        context, proof, b'{"age_years":15}', case_id="tamper", quantifier="all", raw_review=review
    )
    for field, value in [
        ("answer", "yes"),
        ("source_context_sha256", "f" * 64),
        ("candidate_dispatch_authorized", True),
    ]:
        edited = copy.deepcopy(decision)
        edited[field] = value
        with pytest.raises(native.Error, match="preservation_decision_replay"):
            observation.verify_decision(context, rehash(edited), raw_review=review)


@pytest.mark.parametrize("budget", [0, -1, True, 60001])
def test_solver_budget_is_strict_and_bounded(budget):
    with pytest.raises(ValueError):
        preservation.prove_case(floor_context(), {}, timeout_ms=budget)


def test_original_target_stays_unchanged_without_quantity_binding():
    context = build_context(
        policy="A chosen booking slot lasts 30 to 120 minutes.",
        measurement_id="minutes",
        role="count",
        unit="minutes",
        minimum=0,
        operator="ge",
        bound=30,
    )
    request = preservation.make_review_request(context)
    assert request.target == context.source.target and request.quantity_target is None
    assert "ORIGINAL question and its ambiguity" in request.review_contract
    _derived, binding = quantity.make_quantity_source(
        context.source,
        relationship="exact_request",
        quantity_description="Requested duration",
        unit="minutes",
    )
    with pytest.raises(native.Error, match="quantity_target_binding"):
        preservation.make_review_request(context, quantity_target=binding)


def test_pre_authoring_quantity_binding_is_full_lineage_and_cannot_be_dropped_on_replay():
    base = build_context(
        policy="A chosen booking slot lasts 30 to 120 minutes.",
        measurement_id="minutes",
        role="count",
        unit="minutes",
        minimum=0,
        operator="ge",
        bound=30,
    )
    source, binding = quantity.make_quantity_source(
        base.source,
        relationship="exact_request",
        quantity_description="Requested duration",
        unit="minutes",
    )
    request = primitive.make_authoring_request(source)
    body = response_body(
        source,
        request,
        measurement_id="minutes",
        role="count",
        unit="minutes",
        minimum=0,
        maximum=None,
        operator="ge",
        bound=30,
    )
    raw = native.canonical_bytes(body)
    context = primitive.Context(
        source, request, raw, primitive.materialize_authoring_reply(source, request, raw)
    )
    request2 = preservation.make_review_request(context, quantity_target=binding)
    assert (
        request2.quantity_target == binding
        and request2.quantity_target_sha256 == binding.binding_sha256
    )
    review = raw_review(context, quantity_target=binding)
    proof = preservation.prove_case(
        context, {"minutes": 29}, raw_review=review, quantity_target=binding
    )
    preservation.verify_case(context, proof, raw_review=review, quantity_target=binding)
    with pytest.raises(native.Error):
        preservation.verify_case(context, proof, raw_review=review)
    decision = observation.qualify_structured_case(
        context,
        proof,
        b'{"minutes":29}',
        case_id="exact",
        quantifier="all",
        raw_review=review,
        quantity_target=binding,
    )
    assert decision["quantity_target_sha256"] == binding.binding_sha256
    observation.verify_decision(context, decision, raw_review=review, quantity_target=binding)
    with pytest.raises(native.Error):
        observation.verify_decision(context, decision, raw_review=review)


@pytest.mark.parametrize("field", ["source_sha256", "citation_catalog_sha256"])
def test_rehashed_quantity_metadata_must_match_full_review_source(field):
    base = build_context()
    source, binding = quantity.make_quantity_source(
        base.source,
        relationship="exact_request",
        quantity_description="Requested quantity",
        unit="people",
    )
    request = primitive.make_authoring_request(source)
    body = response_body(
        source,
        request,
        measurement_id="party_size",
        role="total_party_size",
        unit="people",
        minimum=1,
        maximum=None,
        operator="le",
        bound=6,
    )
    raw = native.canonical_bytes(body)
    context = primitive.Context(
        source, request, raw, primitive.materialize_authoring_reply(source, request, raw)
    )
    packet = preservation.make_review_request(context, quantity_target=binding).model_dump(
        mode="json"
    )
    packet["quantity_target"][field] = "f" * 64
    packet["quantity_target"] = rehash(packet["quantity_target"], "binding_sha256")
    packet["quantity_target_sha256"] = packet["quantity_target"]["binding_sha256"]
    with pytest.raises(ValueError, match="quantity binding belongs"):
        preservation.ReviewRequest.model_validate(rehash(packet, "request_sha256"))
