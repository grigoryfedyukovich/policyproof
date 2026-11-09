"""Wire-schema visibility and original-byte native V3.6 compatibility."""

from __future__ import annotations

import copy

import pytest
from app.translation import source_authoring_wire as wire
from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v36 as v36
from pydantic import ValidationError
from test_source_frontend_scoped_v35 import authored_fixture


def packet(**kwargs):
    source, raw = authored_fixture(**kwargs)
    request = v36.make_authoring_request(source)
    return source, raw, request, wire.make_request(request)


def rehash(value, field="request_sha256"):
    body = {k: v for k, v in value.items() if k != field}
    return {**body, field: native.digest(body)}


def test_typed_native_inventory_is_unchanged_and_original_bytes_replay():
    source, raw, native_request, request = packet()
    original = b"  " + native.canonical_bytes(raw) + b"\n"
    parsed = wire.validate_response(request, original)
    assert type(parsed) is v36.AuthoringInventory
    assert parsed == v36.AuthoringInventory.model_validate(raw)
    assert request.native_request == native_request
    assert request.native_request.inventory_schema == native_request.inventory_schema
    assert wire.make_request(native_request) == request
    wire.verify_request(request)
    freeze = v36.materialize_authoring_reply(source, native_request, original)
    assert freeze.raw_response_sha256 == native.v2.bytes_digest(original)
    v36.verify_materialization(source, native_request, original, freeze)
    with pytest.raises(native.Error, match="authoring_replay"):
        v36.verify_materialization(source, native_request, native.canonical_bytes(raw), freeze)
    assert original == b"  " + native.canonical_bytes(raw) + b"\n"


def test_necessary_only_remains_accepted_without_inventing_a_grant():
    source, raw, native_request, request = packet(
        necessary_only=True, gap=True, explicit_gap_state=True
    )
    original = native.canonical_bytes(raw)
    parsed = wire.validate_response(request, original)
    assert [r.direction for r in parsed.acquisition_relations] == ["necessary"]
    freeze = v36.materialize_authoring_reply(source, native_request, original)
    assert not any(r.direction == "enables" for r in freeze.native_inventory.acquisition_relations)
    assert parsed.gaps == v36.AuthoringInventory.model_validate(raw).gaps


@pytest.mark.parametrize(
    "kind,wrong_role",
    [("observation", "derived"), ("derived", "fact"), ("action", "fact"), ("result", "fact")],
)
def test_native_role_constraints_are_visible_and_reject_observed_category_errors(kind, wrong_role):
    _, raw, _, request = packet()
    predicate = next(p for p in raw["predicates"] if p["semantic_kind"] == kind)
    predicate["role"] = wrong_role
    with pytest.raises(ValidationError):
        wire.validate_response(request, native.canonical_bytes(raw))


@pytest.mark.parametrize("kind", ["action", "result"])
@pytest.mark.parametrize(
    "mutation",
    [
        dict(sort="Int", value_domain="integer"),
        dict(value_domain="integer"),
        dict(sort=None),
        dict(role=None),
    ],
)
def test_action_and_result_boolean_wire_fields_are_required_constants(kind, mutation):
    _, raw, _, request = packet()
    predicate = next(p for p in raw["predicates"] if p["semantic_kind"] == kind)
    for field, value in mutation.items():
        if value is None:
            predicate.pop(field)
        else:
            predicate[field] = value
    with pytest.raises(ValidationError):
        wire.validate_response(request, native.canonical_bytes(raw))


def test_exception_links_required_only_for_exception_variant():
    _, raw, _, request = packet()
    exception = copy.deepcopy(raw["requirements"][1])
    exception.update(requirement_id="availability_exception", kind="exception")
    raw["requirements"].append(exception)
    for links in (None, []):
        if links is None:
            exception.pop("exception_links", None)
        else:
            exception["exception_links"] = links
        with pytest.raises(ValidationError):
            wire.validate_response(request, native.canonical_bytes(raw))
    exception["exception_links"] = [
        dict(
            requirement_id="availability",
            source_quote_ids=["policy"],
            basis="Synthetic typed modification link.",
        )
    ]
    parsed = wire.validate_response(request, native.canonical_bytes(raw))
    assert parsed.requirements[-1].kind == "exception"
    ordinary = raw["requirements"][0]
    ordinary["exception_links"] = exception["exception_links"]
    with pytest.raises(ValidationError):
        wire.validate_response(request, native.canonical_bytes(raw))


@pytest.mark.parametrize("missing", [True, False])
def test_acquisition_inventory_requires_explicit_nonempty_relations(missing):
    _, raw, _, request = packet()
    if missing:
        raw.pop("acquisition_relations")
    else:
        raw["acquisition_relations"] = []
    # Native author IR permits this field to be absent; its later native parent
    # rejects an acquisition target. The wire exposes that requirement upfront.
    v36.AuthoringInventory.model_validate(raw)
    with pytest.raises(ValidationError):
        wire.validate_response(request, native.canonical_bytes(raw))


def test_schema_has_discriminators_required_constants_and_array_bounds():
    _, _, _, request = packet()
    schema = request.inventory_schema
    definitions = schema["$defs"]
    predicate_items = schema["properties"]["predicates"]["items"]
    assert predicate_items["discriminator"]["propertyName"] == "semantic_kind"
    assert set(predicate_items["discriminator"]["mapping"]) == {
        "observation",
        "derived",
        "action",
        "result",
    }
    for kind, name, role in [
        ("observation", "ObservationPredicate", "fact"),
        ("derived", "DerivedPredicate", "derived"),
        ("action", "ActionPredicate", "derived"),
        ("result", "ResultPredicate", "derived"),
    ]:
        variant = definitions[name]
        assert {"semantic_kind", "role"} <= set(variant["required"])
        assert variant["properties"]["semantic_kind"]["const"] == kind
        assert variant["properties"]["role"]["const"] == role
        if kind in {"action", "result"}:
            assert {"sort", "value_domain"} <= set(variant["required"])
            assert variant["properties"]["sort"]["const"] == "Bool"
            assert variant["properties"]["value_domain"]["const"] == "boolean"
    requirements = schema["properties"]["requirements"]["items"]
    assert requirements["discriminator"]["propertyName"] == "kind"
    assert "exception_links" in definitions["ExceptionRequirement"]["required"]
    assert definitions["ExceptionRequirement"]["properties"]["exception_links"]["minItems"] == 1
    assert definitions["OrdinaryRequirement"]["properties"]["exception_links"]["maxItems"] == 0
    assert "acquisition_relations" in schema["required"]
    assert schema["properties"]["acquisition_relations"]["minItems"] == 1


def test_policy_condition_wire_does_not_invent_an_acquisition_obligation():
    source, _raw = authored_fixture()
    target = native.TargetBinding.model_validate(
        {
            **source.target.model_dump(mode="json"),
            "question_kind": "policy_condition",
            "stages": ["eligibility"],
        }
    )
    source = native.make_source_request(
        target,
        policy_text=source.policy_text,
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
    )
    request = wire.make_request(v36.make_authoring_request(source))
    assert "acquisition_relations" not in request.inventory_schema["required"]
    assert "minItems" not in request.inventory_schema["properties"]["acquisition_relations"]


@pytest.mark.parametrize(
    "field", ["source_request_sha256", "target_sha256", "citation_catalog_sha256"]
)
def test_response_lineage_mismatch_is_rejected(field):
    _, raw, _, request = packet()
    raw[field] = "f" * 64
    with pytest.raises(native.Error, match="wire_response_binding"):
        wire.validate_response(request, native.canonical_bytes(raw))


def test_rehashed_request_schema_contract_and_native_lineage_edits_reject():
    _, raw, _, request = packet()
    for field in ("inventory_schema", "contract", "native_request_sha256", "native_request"):
        mutation = request.model_dump(mode="json")
        if field == "inventory_schema":
            mutation[field]["properties"]["acquisition_relations"].pop("minItems")
        elif field == "contract":
            mutation[field] += " changed"
        elif field == "native_request_sha256":
            mutation[field] = "f" * 64
        else:
            mutation[field]["policy_text"] += " changed"
            mutation[field] = rehash(mutation[field])
        with pytest.raises(ValueError):
            wire.WireRequest.model_validate(rehash(mutation))
    forged = request.model_copy(update={"inventory_schema": {}})
    with pytest.raises(ValueError):
        wire.validate_response(forged, native.canonical_bytes(raw))


def test_strict_raw_json_is_parsed_without_repairs():
    _, raw, _, request = packet()
    valid = native.canonical_bytes(raw)
    for bad in (b"```json\n" + valid + b"\n```", valid + b" {}", b'{"x":1,"x":2}', b'{"x":NaN}'):
        with pytest.raises((ValueError, native.Error)):
            wire.validate_response(request, bad)
    assert wire.validate_response(request, valid) == v36.AuthoringInventory.model_validate_json(
        valid
    )
