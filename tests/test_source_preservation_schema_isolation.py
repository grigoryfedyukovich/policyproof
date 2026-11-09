"""Mutating a returned schema must not redefine the replay validator's contract."""

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_primitive_preservation as preservation
from app.translation import source_primitive_preservation_adjudication as adjudication
from app.translation import source_primitive_preservation_v4 as v4
from app.translation import source_quantity_role_binding as roles
from test_source_measurement_binding import typed_context
from test_source_primitive_preservation_adjudication import finding, material


@pytest.mark.parametrize("kind", ["v2", "v4", "adjudication"])
def test_nested_request_schema_mutation_cannot_poison_cached_contract(kind):
    ctx = typed_context()
    rb = roles.make_binding_set(
        ctx, [dict(measurement_id="age", target_role="age_at_reference_time")]
    )
    item = finding()
    primary = material(item)
    factories = {
        "v2": lambda: preservation.make_review_request(typed.base_context(ctx)),
        "v4": lambda: v4.make_review_request(ctx, rb),
        "adjudication": lambda: adjudication.make_adjudication_request(item, primary),
    }
    factory = factories[kind]
    first = factory()
    original_hash = first.request_sha256
    field = "adjudication_schema" if kind == "adjudication" else "review_schema"
    getattr(first, field)["properties"]["protocol"]["const"] = "forged_protocol"
    fresh = factory()
    assert fresh.request_sha256 == original_hash
    assert getattr(fresh, field)["properties"]["protocol"]["const"] != "forged_protocol"
    forged = first.model_dump(mode="json")
    forged["request_sha256"] = native.digest(
        {k: v for k, v in forged.items() if k != "request_sha256"}
    )
    with pytest.raises(ValueError, match="schema or contract changed"):
        type(first).model_validate(forged)
