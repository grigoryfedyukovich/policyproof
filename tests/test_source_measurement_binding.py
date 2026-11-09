"""Canonical typed measurements are code-owned before primitive authoring."""

from __future__ import annotations

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_primitive_necessity as primitive
from test_source_primitive_necessity import build_context, make_source


def canonical_age(source):
    return typed.make_binding_set(
        source,
        [
            dict(
                measurement_id="age",
                representation="completed_integer_years",
                quantity_role="age_years",
                canonical_unit="years",
                subject="traveller",
                reference_time="departure",
                minimum=0,
                maximum=None,
            )
        ],
    )


def response(source, request, **changes):
    measurement = dict(
        measurement_id="age",
        representation="completed_integer_years",
        quantity_role="age_years",
        unit="years",
        subject="traveller",
        reference_time="departure",
        description="completed years at departure",
        minimum=0,
        maximum=None,
        source_quote_ids=["policy"],
    )
    measurement.update(changes)
    return dict(
        protocol="source-primitive-typed-author-v2",
        request_sha256=request.request_sha256,
        source_request_sha256=source.request_sha256,
        target_sha256=source.target.target_sha256,
        citation_catalog_sha256=source.citation_catalog_sha256,
        measurements=[measurement],
        necessities=[
            dict(
                claim_id="minimum_age",
                measurement_id="age",
                operator="ge",
                bound=12,
                source_quote_ids=["policy"],
                interpretation="Feasible unaccompanied travel requires age at least 12.",
                unconditional=True,
            )
        ],
        uncertainties=[],
        interpretation="Typed synthetic age fixture.",
    )


def typed_context():
    source = make_source("Unaccompanied travellers must be at least 12 years old at departure.")
    binding = canonical_age(source)
    request = typed.make_authoring_request(source, binding)
    raw = native.canonical_bytes(response(source, request))
    freeze = typed.materialize_authoring_reply(source, request, raw)
    return typed.Context(source, request, raw, freeze)


def test_temporal_wording_lives_in_description_not_unit_and_maps_by_typed_identity():
    context = typed_context()
    typed.verify_materialization(context)
    base = typed.base_context(context)
    measurement = base.freeze.measurements[0].measurement
    assert measurement.unit == "years"
    assert measurement.description == "completed years at departure"
    assert typed.validate_observations(context, {"age": 11}) == {"age": 11}


@pytest.mark.parametrize(
    "change,fragment",
    [
        ({"representation": "whole_minutes", "unit": "minutes"}, "representation"),
        ({"unit": "months"}, "unit"),
        ({"reference_time": "application"}, "reference_time"),
        ({"subject": "accompanying adult"}, "subject"),
        ({"quantity_role": "count"}, "quantity_role"),
        ({"minimum": 1}, "physical_domain"),
    ],
)
def test_changed_scale_time_subject_role_or_domain_rejects(change, fragment):
    source = make_source("Unaccompanied travellers must be at least 12 years old at departure.")
    request = typed.make_authoring_request(source, canonical_age(source))
    raw = native.canonical_bytes(response(source, request, **change))
    with pytest.raises(native.Error, match=fragment):
        typed.materialize_authoring_reply(source, request, raw)


def test_binding_itself_rejects_years_months_party_and_companion_confusions():
    source = make_source("Policy text.")
    with pytest.raises(ValueError, match="canonical unit"):
        typed.make_binding_set(
            source,
            [
                dict(
                    measurement_id="age",
                    representation="completed_integer_years",
                    quantity_role="age_years",
                    canonical_unit="months",
                    subject="traveller",
                    reference_time="departure",
                    minimum=0,
                    maximum=None,
                )
            ],
        )
    with pytest.raises(ValueError, match="quantity role"):
        typed.make_binding_set(
            source,
            [
                dict(
                    measurement_id="party",
                    representation="total_persons",
                    quantity_role="count",
                    canonical_unit="persons",
                    subject="party",
                    reference_time="pickup",
                    minimum=1,
                    maximum=None,
                )
            ],
        )


def test_typed_v2_is_additive_and_does_not_change_v1_request_or_raw_schema():
    source = make_source("Unaccompanied travellers must be at least 12 years old at departure.")
    before = primitive.make_authoring_request(source)
    typed_request = typed.make_authoring_request(source, canonical_age(source))
    after = primitive.make_authoring_request(source)
    assert before == after == typed_request.base_authoring_request
    assert before.response_schema == primitive.AuthorResponse.model_json_schema()
    assert typed_request.response_schema == typed.AuthorResponse.model_json_schema()
    assert before.request_sha256 != typed_request.request_sha256


def test_rehashed_typed_request_or_binding_edits_cannot_replay():
    context = typed_context()
    request = context.authoring_request.model_dump(mode="json")
    request["binding_set"]["measurements"][0]["reference_time"] = "application"
    request["binding_set"]["binding_sha256"] = native.digest(
        {k: v for k, v in request["binding_set"].items() if k != "binding_sha256"}
    )
    request["request_sha256"] = native.digest(
        {k: v for k, v in request.items() if k != "request_sha256"}
    )
    changed = typed.AuthoringRequest.model_validate(request)
    with pytest.raises(native.Error, match="typed_measurement_binding"):
        typed.materialize_authoring_reply(context.source, changed, context.raw_author_response)


def test_legacy_unit_only_diagnostic_recovers_mapping_without_release_authority():
    legacy = build_context(
        policy="Unaccompanied travellers must be at least 12 years old at departure.",
        measurement_id="age",
        role="age_years",
        unit="completed years at departure",
        minimum=0,
        operator="ge",
        bound=12,
    )
    binding = typed.make_binding_set(
        legacy.source,
        [
            dict(
                measurement_id="age",
                representation="completed_integer_years",
                quantity_role="age_years",
                canonical_unit="years",
                subject="traveller",
                reference_time="departure",
                minimum=0,
                maximum=None,
            )
        ],
    )
    diagnostic = typed.diagnose_legacy_mapping(legacy, binding, {"age": 11})
    assert diagnostic.mapped_observations == {"age": 11}
    assert diagnostic.literal_unit_mismatches == ("age",)
    assert not diagnostic.release_authority
    assert diagnostic.qualification == "mapping_only_diagnostic_no_primary_rescore"


def test_legacy_diagnostic_rejects_non_unit_semantic_change():
    legacy = build_context(
        policy="Unaccompanied travellers must be at least 12 years old at departure.",
        measurement_id="age",
        role="age_years",
        unit="completed years at departure",
        minimum=0,
        operator="ge",
        bound=12,
    )
    body = typed.make_binding_set(
        legacy.source,
        [
            dict(
                measurement_id="age",
                representation="completed_integer_years",
                quantity_role="age_years",
                canonical_unit="years",
                subject="traveller",
                reference_time="departure",
                minimum=0,
                maximum=None,
            )
        ],
    ).model_dump(mode="json")
    body["measurements"][0]["maximum"] = 99
    body["binding_sha256"] = native.digest({k: v for k, v in body.items() if k != "binding_sha256"})
    changed = typed.BindingSet.model_validate(body)
    with pytest.raises(native.Error, match="role or physical domain"):
        typed.diagnose_legacy_mapping(legacy, changed, {"age": 11})


def test_typed_freeze_replay_detects_raw_response_edit():
    context = typed_context()
    body = typed.AuthorResponse.model_validate_json(context.raw_author_response).model_dump(
        mode="json"
    )
    body["measurements"][0]["description"] = "different harmless prose"
    edited = typed.Context(
        context.source,
        context.authoring_request,
        native.canonical_bytes(body),
        context.freeze,
    )
    with pytest.raises(native.Error, match="typed authoring freeze differs"):
        typed.verify_materialization(edited)
