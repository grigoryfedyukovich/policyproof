"""V4 merges preservation and source-role review without weakening either gate."""

from __future__ import annotations

import copy

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_primitive_necessity as primitive
from app.translation import source_primitive_preservation as preservation
from app.translation import source_primitive_preservation_adjudication as source_adjudication
from app.translation import source_primitive_preservation_v4 as v4
from app.translation import source_quantity_role_binding as roles
from test_source_measurement_binding import typed_context
from test_source_primitive_necessity import make_source
from test_source_primitive_preservation import review_body
from test_source_quantity_role_binding import duration_context, quantity_pair, role_binding


def combined_review(
    context,
    rb,
    source_role,
    *,
    quantity_target=None,
    preservation_status="preserved",
    findings=(),
    needs_source=(),
):
    base = typed.base_context(context)
    request = v4.make_review_request(context, rb, quantity_target=quantity_target)
    prior = review_body(
        base,
        quantity_target=quantity_target,
        preservation_status=preservation_status,
        findings=findings,
    )
    return native.canonical_bytes(
        dict(
            protocol=v4.REVIEW_PROTOCOL,
            request_sha256=request.request_sha256,
            source_context_sha256=primitive.context_sha256(base),
            typed_context_sha256=typed.context_sha256(context),
            freeze_sha256=base.freeze.freeze_sha256,
            typed_freeze_sha256=context.freeze.freeze_sha256,
            role_binding_sha256=rb.binding_sha256,
            quantity_target_sha256=request.base_preservation_request.quantity_target_sha256,
            measurement_assessments=prior["measurement_assessments"],
            claim_assessments=prior["claim_assessments"],
            uncertainty_assessments=prior["uncertainty_assessments"],
            findings=prior["findings"],
            role_assessments=[
                dict(
                    claim_id=binding.necessity.claim_id,
                    measurement_id=binding.necessity.measurement_id,
                    source_role=source_role,
                    source_quote_ids=["policy"],
                    reason="Combined-review fixture source-role classification.",
                )
                for binding in base.freeze.necessities
            ],
            needs_source=list(needs_source),
            interpretation="One independent response covers preservation and role classification.",
        )
    )


def fake_base_proof(*, blockers=(), qualified=True, observations=None):
    body = dict(
        protocol="source-primitive-preservation-proof-v2",
        timeout_ms=2000,
        blocking_reasons=list(blockers),
        observations={} if observations is None else observations,
        formula_sha256="1" * 64,
        mathematical_answer="no",
        source_hypothesis_qualified=qualified,
    )
    return {**body, "sha256": native.digest(body)}


def count_context():
    source = make_source("One hold container may include at most four dogs, including puppies.")
    binding = typed.make_binding_set(
        source,
        [
            dict(
                measurement_id="dogs_in_container",
                representation="integer_count",
                quantity_role="count",
                canonical_unit="count",
                subject="dogs including puppies in one hold container",
                reference_time="check-in",
                minimum=0,
                maximum=None,
            )
        ],
    )
    request = typed.make_authoring_request(source, binding)
    body = dict(
        protocol="source-primitive-typed-author-v2",
        request_sha256=request.request_sha256,
        source_request_sha256=source.request_sha256,
        target_sha256=source.target.target_sha256,
        citation_catalog_sha256=source.citation_catalog_sha256,
        measurements=[
            dict(
                measurement_id="dogs_in_container",
                representation="integer_count",
                quantity_role="count",
                unit="count",
                subject="dogs including puppies in one hold container",
                reference_time="check-in",
                description="Total dogs in the one hold container, puppies included.",
                minimum=0,
                maximum=None,
                source_quote_ids=["policy"],
            )
        ],
        necessities=[
            dict(
                claim_id="container_limit",
                measurement_id="dogs_in_container",
                operator="le",
                bound=4,
                source_quote_ids=["policy"],
                interpretation="At most four dogs, with puppies counted in the total.",
                unconditional=True,
            )
        ],
        uncertainties=[],
        interpretation="Typed count fixture.",
    )
    raw = native.canonical_bytes(body)
    freeze = typed.materialize_authoring_reply(source, request, raw)
    return typed.Context(source, request, raw, freeze)


def test_combined_request_uses_one_response_and_reuses_unchanged_v2_validators():
    context, qt = quantity_pair(duration_context(operator="le", bound=120), "exact_request")
    rb = role_binding(context)
    raw = combined_review(context, rb, "reserved_interval_duration", quantity_target=qt)
    review, base_raw, role_raw, source_findings = v4._review(context, rb, raw, qt)
    base = typed.base_context(context)
    assert review.protocol == v4.REVIEW_PROTOCOL
    assert not source_findings
    assert preservation.review_blockers(base, base_raw, quantity_target=qt) == []
    assert roles.review_blockers(context, rb, role_raw, quantity_target=qt) == []
    # Historical standalone protocols are still independently constructible.
    assert preservation.make_review_request(base, quantity_target=qt).protocol.endswith("v2")
    assert roles.make_review_request(context, rb, quantity_target=qt).protocol.endswith("v1")


def test_actual_use_bound_still_cannot_transfer_to_requested_duration(monkeypatch):
    context = duration_context(operator="le", bound=20160)
    rb = role_binding(context)
    raw = combined_review(context, rb, "actual_use_duration")
    monkeypatch.setattr(v4.preservation, "verify_case", lambda *_args, **_kwargs: None)
    proof = v4._wrap(
        context,
        fake_base_proof(observations={"requested_minutes": 20161}),
        role_binding=rb,
        raw_review=raw,
        source_adjudications=None,
        quantity_target=None,
    )
    assert proof["review_calls_required"] == 1
    assert proof["quantity_role_blockers"] == [
        "quantity_role:duration_bound:actual_use_duration->requested_duration"
    ]
    assert not proof["source_hypothesis_qualified"]


def test_needs_source_stays_blocking_until_exact_cited_adjudication_clears_it(monkeypatch):
    context = typed_context()
    rb = roles.make_binding_set(
        context, [dict(measurement_id="age", target_role="age_at_reference_time")]
    )
    dependency = dict(
        finding_id="passenger_rights_precedence",
        instrument_name="Named Bus and Coach Passenger Rights Regulations",
        precedence_trigger_quote_ids=["policy"],
        affected_claim_ids=["minimum_age"],
        missing_applicability_fact="Whether the named instrument can weaken this age bound.",
        reason="The frozen source gives the named instrument precedence on inconsistency.",
    )
    raw = combined_review(
        context, rb, "age_at_reference_time", needs_source=[dependency]
    )
    _review, _base_raw, _role_raw, findings = v4._review(context, rb, raw, None)
    item = findings[0]
    monkeypatch.setattr(v4.preservation, "verify_case", lambda *_args, **_kwargs: None)
    base_proof = fake_base_proof(
        blockers=("finding:passenger_rights_precedence",),
        qualified=False,
        observations={"age": 11},
    )
    blocked = v4._wrap(
        context,
        base_proof,
        role_binding=rb,
        raw_review=raw,
        source_adjudications=None,
        quantity_target=None,
    )
    assert blocked["preservation_non_dependency_qualified"]
    assert blocked["blocking_reasons"] == [
        "source_dependency:passenger_rights_precedence:needs_source"
    ]

    text = "Article A is the only frozen primary material used by this development fixture."
    quote = "Article A is the only frozen primary material"
    primary = source_adjudication.freeze_primary_material(
        item,
        source_locator="https://example.invalid/passenger-rights",
        source_text=text,
        citation_catalog=[dict(citation_id="article_a", start=0, end=len(quote), quote=quote)],
    )
    request = source_adjudication.make_adjudication_request(item, primary)
    adjudication_raw = native.canonical_bytes(
        dict(
            protocol=source_adjudication.ADJUDICATION_PROTOCOL,
            request_sha256=request.request_sha256,
            finding_sha256=item.finding_sha256,
            material_sha256=primary.material_sha256,
            outcome="cannot_weaken_bound",
            source_quote_ids=["article_a"],
            reason="Frozen material is cited and adjudicated only for the named age bound.",
            concrete_override_effect=None,
        )
    )
    cleared = v4._wrap(
        context,
        base_proof,
        role_binding=rb,
        raw_review=raw,
        source_adjudications={item.finding_id: (primary, adjudication_raw)},
        quantity_target=None,
    )
    assert cleared["source_dependencies_qualified"]
    assert cleared["source_hypothesis_qualified"]
    assert cleared["blocking_reasons"] == []


def test_combined_review_rejects_wrong_role_measurement_even_when_rehashed():
    context = duration_context()
    rb = role_binding(context)
    raw = combined_review(context, rb, "requested_duration")
    body = native.v2._strict_object(raw, "test")
    body["role_assessments"][0]["measurement_id"] = "different_measurement"
    with pytest.raises(native.Error, match="wrong measurement"):
        v4._review(context, rb, native.canonical_bytes(body), None)


def test_completed_age_reference_time_and_puppy_inclusive_count_survive_combined_review():
    age = typed_context()
    age_rb = roles.make_binding_set(
        age, [dict(measurement_id="age", target_role="age_at_reference_time")]
    )
    age_raw = combined_review(age, age_rb, "age_at_reference_time")
    _review, base_raw, role_raw, _ = v4._review(age, age_rb, age_raw, None)
    assert age.authoring_request.binding_set.measurements[0].reference_time == "departure"
    assert preservation.review_blockers(typed.base_context(age), base_raw) == []
    assert roles.review_blockers(age, age_rb, role_raw) == []

    count = count_context()
    count_rb = roles.make_binding_set(
        count, [dict(measurement_id="dogs_in_container", target_role="generic_count")]
    )
    count_raw = combined_review(count, count_rb, "generic_count")
    _review, base_raw, role_raw, _ = v4._review(count, count_rb, count_raw, None)
    assert "puppies" in count.authoring_request.binding_set.measurements[0].subject
    assert preservation.review_blockers(typed.base_context(count), base_raw) == []
    assert roles.review_blockers(count, count_rb, role_raw) == []


def test_exact_reserved_duration_transfers_but_default_like_floor_remains_unknown(monkeypatch):
    exact, qt = quantity_pair(duration_context(operator="ge", bound=30), "exact_request")
    rb = role_binding(exact)
    raw = combined_review(exact, rb, "reserved_interval_duration", quantity_target=qt)
    _review, base_raw, role_raw, _ = v4._review(exact, rb, raw, qt)
    assert preservation.review_blockers(typed.base_context(exact), base_raw, quantity_target=qt) == []
    assert roles.review_blockers(exact, rb, role_raw, quantity_target=qt) == []

    coverage, coverage_qt = quantity_pair(
        duration_context(operator="ge", bound=30), "minimum_coverage"
    )
    coverage_rb = role_binding(coverage)
    # A default is not promoted to a necessary minimum: the preservation reviewer
    # must leave the claim unresolved even though its scalar type is known.
    coverage_raw = combined_review(
        coverage,
        coverage_rb,
        "requested_duration",
        quantity_target=coverage_qt,
        preservation_status="unknown",
    )
    monkeypatch.setattr(v4.preservation, "verify_case", lambda *_args, **_kwargs: None)
    blocked = v4._wrap(
        coverage,
        fake_base_proof(
            blockers=("claim:duration_bound:unknown",),
            qualified=False,
            observations={"requested_minutes": 29},
        ),
        role_binding=coverage_rb,
        raw_review=coverage_raw,
        source_adjudications=None,
        quantity_target=coverage_qt,
    )
    assert blocked["quantity_role_qualified"]
    assert blocked["blocking_reasons"] == ["claim:duration_bound:unknown"]
    assert not blocked["source_hypothesis_qualified"]


def test_old_v3_module_and_schema_are_not_mutated():
    from app.translation import source_primitive_preservation_v3 as v3

    assert v3.PROTOCOL == "source-primitive-preservation-proof-v3"
    assert "role_assessments" not in preservation.Review.model_fields
    assert "needs_source" not in preservation.Review.model_fields
