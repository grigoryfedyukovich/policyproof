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
    old = typed.AuthorResponse.model_validate_json(context.raw_author_response).model_dump(mode="json")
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
    assert roles.review_blockers(
        context, binding, review, quantity_target=quantity_target
    ) == []


def test_minimum_coverage_rejects_slot_minimum_as_demand_minimum():
    base = duration_context(operator="ge", bound=30)
    context, quantity_target = quantity_pair(base, "minimum_coverage")
    binding = role_binding(context, "requested_duration")
    review = raw_review(
        context, binding, "reserved_interval_duration", quantity_target=quantity_target
    )
    assert roles.review_blockers(
        context, binding, review, quantity_target=quantity_target
    ) == [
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
