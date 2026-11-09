"""Requested, reserved and actual-use duration are separate reviewed quantities."""

from __future__ import annotations

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_quantity_role_binding as roles
from app.translation import source_quantity_target as quantity
from test_source_primitive_necessity import make_source


def duration_context(*, operator="le", bound=120):
    base = make_source(
        "A reservation may be made for a stated duration. Vehicle use has separate rules.",
        question="Can I obtain a vehicle booking for my requested duration?",
    )
    binding = typed.make_binding_set(
        base,
        [
            dict(
                measurement_id="requested_minutes",
                representation="whole_minutes",
                quantity_role="other_integer",
                canonical_unit="minutes",
                subject="requested booking duration",
                reference_time="reservation request",
                minimum=0,
                maximum=None,
            )
        ],
    )
    request = typed.make_authoring_request(base, binding)
    body = dict(
        protocol="source-primitive-typed-author-v2",
        request_sha256=request.request_sha256,
        source_request_sha256=base.request_sha256,
        target_sha256=base.target.target_sha256,
        citation_catalog_sha256=base.citation_catalog_sha256,
        measurements=[
            dict(
                measurement_id="requested_minutes",
                representation="whole_minutes",
                quantity_role="other_integer",
                unit="minutes",
                subject="requested booking duration",
                reference_time="reservation request",
                description="Requested booking duration in whole minutes.",
                minimum=0,
                maximum=None,
                source_quote_ids=["policy"],
            )
        ],
        necessities=[
            dict(
                claim_id="duration_bound",
                measurement_id="requested_minutes",
                operator=operator,
                bound=bound,
                source_quote_ids=["policy"],
                interpretation="Synthetic duration necessity.",
                unconditional=True,
            )
        ],
        uncertainties=[],
        interpretation="Synthetic typed duration fixture.",
    )
    raw = native.canonical_bytes(body)
    freeze = typed.materialize_authoring_reply(base, request, raw)
    return typed.Context(base, request, raw, freeze)


def role_binding(context, target_role="requested_duration"):
    return roles.make_binding_set(
        context,
        [dict(measurement_id="requested_minutes", target_role=target_role)],
    )


def quantity_pair(context, relationship, *, unit="minutes"):
    derived, binding = quantity.make_quantity_source(
        context.source,
        relationship=relationship,
        quantity_description="requested duration of the vehicle booking",
        unit=unit,
    )
    typed_binding = typed.make_binding_set(
        derived,
        [
            dict(
                measurement_id="requested_minutes",
                representation="whole_minutes",
                quantity_role="other_integer",
                canonical_unit="minutes",
                subject="requested booking duration",
                reference_time="reservation request",
                minimum=0,
                maximum=None,
            )
        ],
    )
    request = typed.make_authoring_request(derived, typed_binding)
    old = typed.AuthorResponse.model_validate_json(context.raw_author_response).model_dump(
        mode="json"
    )
    old["request_sha256"] = request.request_sha256
    old["source_request_sha256"] = derived.request_sha256
    old["target_sha256"] = derived.target.target_sha256
    raw = native.canonical_bytes(old)
    freeze = typed.materialize_authoring_reply(derived, request, raw)
    return typed.Context(derived, request, raw, freeze), binding


def raw_review(context, binding, source_role, *, quantity_target=None):
    request = roles.make_review_request(context, binding, quantity_target=quantity_target)
    review = roles.Review(
        request_sha256=request.request_sha256,
        role_binding_sha256=binding.binding_sha256,
        assessments=(
            roles.ClaimRoleAssessment(
                claim_id="duration_bound",
                measurement_id="requested_minutes",
                source_role=source_role,
                source_quote_ids=("policy",),
                reason="Synthetic independent role classification.",
            ),
        ),
        interpretation="Synthetic role review.",
    )
    return native.canonical_bytes(review)


@pytest.mark.parametrize(
    "source_role,target_role,operator,relationship,allowed",
    [
        ("actual_use_duration", "requested_duration", "le", "exact_request", False),
        ("actual_use_duration", "reserved_interval_duration", "le", None, False),
        ("reserved_interval_duration", "requested_duration", "ge", "exact_request", True),
        ("reserved_interval_duration", "requested_duration", "le", "exact_request", True),
        ("reserved_interval_duration", "requested_duration", "le", "minimum_coverage", True),
        ("reserved_interval_duration", "requested_duration", "lt", "minimum_coverage", True),
        ("reserved_interval_duration", "requested_duration", "ge", "minimum_coverage", False),
        ("reserved_interval_duration", "requested_duration", "gt", "minimum_coverage", False),
        ("requested_duration", "requested_duration", "ge", "minimum_coverage", True),
        ("reserved_interval_duration", "requested_duration", "le", None, False),
    ],
)
def test_code_owned_quantity_transfer_matrix(
    source_role, target_role, operator, relationship, allowed
):
    assert (
        roles.transfer_allowed(
            source_role=source_role,
            target_role=target_role,
            operator=operator,
            relationship=relationship,
        )
        is allowed
    )


def test_actual_use_review_is_blocked_for_requested_duration():
    context = duration_context(operator="le", bound=20160)
    binding = role_binding(context, "requested_duration")
    review = raw_review(context, binding, "actual_use_duration")
    assert roles.review_blockers(context, binding, review) == [
        "quantity_role:duration_bound:actual_use_duration->requested_duration"
    ]


def test_exact_request_allows_reviewed_reserved_interval_transfer():
    base = duration_context(operator="ge", bound=30)
    context, quantity_target = quantity_pair(base, "exact_request")
    binding = role_binding(context, "requested_duration")
    review = raw_review(
        context, binding, "reserved_interval_duration", quantity_target=quantity_target
    )
    assert roles.review_blockers(context, binding, review, quantity_target=quantity_target) == []


def test_minimum_coverage_rejects_slot_minimum_as_demand_minimum():
    base = duration_context(operator="ge", bound=30)
    context, quantity_target = quantity_pair(base, "minimum_coverage")
    binding = role_binding(context, "requested_duration")
    review = raw_review(
        context, binding, "reserved_interval_duration", quantity_target=quantity_target
    )
    assert roles.review_blockers(context, binding, review, quantity_target=quantity_target) == [
        "quantity_role:duration_bound:reserved_interval_duration->requested_duration"
    ]


def test_role_review_must_cover_exact_claim_and_measurement_lineage():
    context = duration_context()
    binding = role_binding(context)
    request = roles.make_review_request(context, binding)
    wrong = roles.Review(
        request_sha256=request.request_sha256,
        role_binding_sha256=binding.binding_sha256,
        assessments=(
            roles.ClaimRoleAssessment(
                claim_id="duration_bound",
                measurement_id="other_measurement",
                source_role="requested_duration",
                source_quote_ids=("policy",),
                reason="Wrong measurement.",
            ),
        ),
        interpretation="Synthetic wrong role review.",
    )
    with pytest.raises(native.Error, match="wrong measurement"):
        roles.review_blockers(context, binding, native.canonical_bytes(wrong))


def test_quantity_target_unit_must_match_canonical_typed_duration():
    base = duration_context()
    context, quantity_target = quantity_pair(base, "exact_request", unit="hours")
    rb = role_binding(context)
    with pytest.raises(native.Error, match="canonical typed duration"):
        roles.make_review_request(context, rb, quantity_target=quantity_target)


def rehash_object(body, key):
    body[key] = native.digest({k: v for k, v in body.items() if k != key})
    return body


@pytest.mark.parametrize(
    "tamper",
    [
        "typed_source",
        "typed_target",
        "quantity_catalog",
        "claim_coverage",
        "role_coverage",
        "role_representation",
    ],
)
def test_standalone_review_request_rejects_rehashed_lineage_splices(tamper):
    context, qt = quantity_pair(duration_context(), "exact_request")
    rb = role_binding(context)
    body = roles.make_review_request(context, rb, quantity_target=qt).model_dump(mode="json")
    if tamper in {"typed_source", "typed_target"}:
        key = "source_request_sha256" if tamper == "typed_source" else "target_sha256"
        body["typed_measurement_binding"][key] = "0" * 64
        tb = rehash_object(body["typed_measurement_binding"], "binding_sha256")
        body["role_binding"]["typed_binding_sha256"] = tb["binding_sha256"]
        body["typed_authoring_freeze"]["binding_sha256"] = tb["binding_sha256"]
        rehash_object(body["typed_authoring_freeze"], "freeze_sha256")
        rehash_object(body["role_binding"], "binding_sha256")
    elif tamper == "quantity_catalog":
        body["quantity_target"]["citation_catalog_sha256"] = "0" * 64
        rehash_object(body["quantity_target"], "binding_sha256")
        body["quantity_target_sha256"] = body["quantity_target"]["binding_sha256"]
    elif tamper == "claim_coverage":
        body["claim_ids"] = ["different_claim"]
    else:
        body["role_binding"]["roles"][0][
            "measurement_id" if tamper == "role_coverage" else "target_role"
        ] = "different_measurement" if tamper == "role_coverage" else "age_at_reference_time"
        rehash_object(body["role_binding"], "binding_sha256")
    rehash_object(body, "request_sha256")
    with pytest.raises((ValueError, native.Error)):
        roles.ReviewRequest.model_validate(body)


def test_target_roles_can_be_frozen_before_authoring_and_replayed_afterward():
    context = duration_context()
    source = context.source
    tb = context.authoring_request.binding_set
    before = roles.make_target_binding_set(
        source, tb, [dict(measurement_id="requested_minutes", target_role="requested_duration")]
    )
    assert before == role_binding(context)


def test_scalar_quantity_relation_cannot_be_reused_across_multiple_durations():
    from dataclasses import replace

    context, qt = quantity_pair(duration_context(), "minimum_coverage")
    first = context.authoring_request.binding_set.measurements[0].model_dump(mode="json")
    second = {**first, "measurement_id": "separate_duration", "subject": "a separate interval"}
    tb = typed.make_binding_set(context.source, [first, second])
    req = typed.make_authoring_request(context.source, tb)
    body = typed.AuthorResponse.model_validate_json(context.raw_author_response).model_dump(
        mode="json"
    )
    body["request_sha256"] = req.request_sha256
    m = body["measurements"][0]
    body["measurements"].append(
        {**m, "measurement_id": "separate_duration", "subject": "a separate interval"}
    )
    n = body["necessities"][0]
    body["necessities"].append(
        {**n, "claim_id": "separate_bound", "measurement_id": "separate_duration"}
    )
    raw = native.canonical_bytes(body)
    ctx = replace(
        context,
        authoring_request=req,
        raw_author_response=raw,
        freeze=typed.materialize_authoring_reply(context.source, req, raw),
    )
    rb = roles.make_binding_set(
        ctx,
        [
            dict(measurement_id=m, target_role="requested_duration")
            for m in ("requested_minutes", "separate_duration")
        ],
    )
    with pytest.raises(native.Error, match="exactly one canonical duration"):
        roles.make_review_request(ctx, rb, quantity_target=qt)


@pytest.mark.parametrize(
    "relationship,source_role,qualified",
    [
        ("exact_request", "reserved_interval_duration", True),
        ("minimum_coverage", "reserved_interval_duration", False),
        ("exact_request", "actual_use_duration", False),
    ],
)
def test_role_v2_classifies_source_before_code_decides_transfer(
    relationship, source_role, qualified
):
    context, qt = quantity_pair(duration_context(operator="ge", bound=30), relationship)
    rb = role_binding(context)
    req = roles.make_review_request(
        context, rb, quantity_target=qt, review_protocol=roles.REVIEW_PROTOCOL_V2
    )
    old = roles.make_review_request(context, rb, quantity_target=qt)
    assert old.protocol == roles.REVIEW_REQUEST_PROTOCOL
    assert (
        req.protocol == roles.REVIEW_REQUEST_PROTOCOL_V2
        and req.request_sha256 != old.request_sha256
    )
    assert (
        old.review_contract == roles.REVIEW_CONTRACT
        and req.review_contract == roles.REVIEW_CONTRACT_V2
    )
    body = dict(
        protocol=roles.REVIEW_PROTOCOL_V2,
        request_sha256=req.request_sha256,
        role_binding_sha256=rb.binding_sha256,
        assessments=[
            dict(
                claim_id="duration_bound",
                measurement_id="requested_minutes",
                source_role=source_role,
                source_quote_ids=["policy"],
                reason="Synthetic source role; transfer is a separate code decision.",
            )
        ],
        interpretation="Synthetic classification-only v2 response.",
    )
    raw = native.canonical_bytes(body)
    assert (not roles.review_blockers(context, rb, raw, quantity_target=qt)) is qualified
    body["request_sha256"] = old.request_sha256
    with pytest.raises(native.Error, match="belongs elsewhere"):
        roles.review_blockers(context, rb, native.canonical_bytes(body), quantity_target=qt)
