"""Versioned canonical measurement bindings for primitive source necessities.

This module is additive: the existing source-primitive-necessity V1 and
primitive-preservation V2 serialized paths remain unchanged.  A typed request
binds representation, subject and reference time in code *before* authoring,
then validates the author's structured measurement against that binding before
lowering it into the unchanged V1 primitive kernel.

The legacy mapping diagnostic is intentionally non-authoritative.  It exists to
measure whether an old literal-unit failure was only a mapper defect without
rewriting or rescoring the historical run.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import Any, Literal

from pydantic import Field, StrictInt, model_validator

from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_necessity as primitive

PROTOCOL: Literal["source-canonical-measurement-binding-v1"] = (
    "source-canonical-measurement-binding-v1"
)
AUTHORING_PROTOCOL: Literal["source-primitive-typed-authoring-v2"] = (
    "source-primitive-typed-authoring-v2"
)
AUTHOR_RESPONSE_PROTOCOL: Literal["source-primitive-typed-author-v2"] = (
    "source-primitive-typed-author-v2"
)
FREEZE_PROTOCOL: Literal["source-primitive-typed-freeze-v2"] = "source-primitive-typed-freeze-v2"
DIAGNOSTIC_PROTOCOL: Literal["source-legacy-measurement-map-diagnostic-v1"] = (
    "source-legacy-measurement-map-diagnostic-v1"
)

type Representation = Literal[
    "completed_integer_years",
    "whole_minutes",
    "total_persons",
    "integer_count",
    "signed_integer",
]
type PrimitiveRole = Literal["total_party_size", "age_years", "count", "other_integer"]

_CANONICAL_UNIT: dict[Representation, str] = {
    "completed_integer_years": "years",
    "whole_minutes": "minutes",
    "total_persons": "persons",
    "integer_count": "count",
    "signed_integer": "integer",
}
_ROLE: dict[Representation, PrimitiveRole] = {
    "completed_integer_years": "age_years",
    "whole_minutes": "other_integer",
    "total_persons": "total_party_size",
    "integer_count": "count",
    "signed_integer": "other_integer",
}
_DEFAULT_MINIMUM: dict[Representation, int | None] = {
    "completed_integer_years": 0,
    "whole_minutes": 0,
    "total_persons": 1,
    "integer_count": 0,
    "signed_integer": None,
}

AUTHOR_CONTRACT = (
    "The operator has frozen canonical typed measurement bindings before authoring. "
    "For each measurement, copy the code-owned measurement_id, representation, quantity_role, "
    "canonical unit, subject, reference time and physical domain exactly. Put harmless source "
    "wording in description; do not alter scale, rounding, subject or reference time. Author only "
    "directly stated primitive necessities under the unchanged V1 negative-only contract. A "
    "binding mismatch is a hard local validation failure, not an alias-repair opportunity."
)


class CanonicalMeasurement(native.Record):
    measurement_id: str = Field(pattern=native.ID)
    representation: Representation
    quantity_role: PrimitiveRole
    canonical_unit: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    reference_time: str = Field(min_length=1)
    minimum: StrictInt | None = None
    maximum: StrictInt | None = None

    @model_validator(mode="after")
    def canonical(self) -> CanonicalMeasurement:
        if not self.subject.strip() or not self.reference_time.strip():
            raise ValueError("canonical measurement subject/reference time cannot be blank")
        expected_unit = _CANONICAL_UNIT[self.representation]
        expected_role = _ROLE[self.representation]
        expected_minimum = _DEFAULT_MINIMUM[self.representation]
        if self.canonical_unit != expected_unit:
            raise ValueError(f"{self.representation} must use canonical unit {expected_unit!r}")
        if self.quantity_role != expected_role:
            raise ValueError(
                f"{self.representation} must use primitive quantity role {expected_role!r}"
            )
        if expected_minimum is not None and self.minimum != expected_minimum:
            raise ValueError(f"{self.representation} must bind physical minimum {expected_minimum}")
        if self.representation == "signed_integer" and self.minimum is not None:
            raise ValueError("signed_integer cannot silently impose a nonnegative physical minimum")
        if self.maximum is not None and self.minimum is not None and self.minimum > self.maximum:
            raise ValueError("canonical measurement minimum exceeds maximum")
        return self


class BindingSet(native.Record):
    protocol: Literal["source-canonical-measurement-binding-v1"] = PROTOCOL
    source_request_sha256: str = Field(pattern=native.HASH)
    target_sha256: str = Field(pattern=native.HASH)
    target_binding_sha256: str = Field(pattern=native.HASH)
    measurements: tuple[CanonicalMeasurement, ...] = Field(min_length=1)
    binding_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> BindingSet:
        native.unique([m.measurement_id for m in self.measurements], "canonical measurement")
        native.check_hash(self, "binding_sha256")
        return self


class TypedPrimitiveMeasurement(native.Record):
    measurement_id: str = Field(pattern=native.ID)
    representation: Representation
    quantity_role: PrimitiveRole
    unit: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    reference_time: str = Field(min_length=1)
    description: str = Field(min_length=1)
    minimum: StrictInt | None = None
    maximum: StrictInt | None = None
    source_quote_ids: tuple[str, ...] = Field(min_length=1)


class AuthorResponse(native.Record):
    protocol: Literal["source-primitive-typed-author-v2"] = AUTHOR_RESPONSE_PROTOCOL
    request_sha256: str = Field(pattern=native.HASH)
    source_request_sha256: str = Field(pattern=native.HASH)
    target_sha256: str = Field(pattern=native.HASH)
    citation_catalog_sha256: str = Field(pattern=native.HASH)
    measurements: tuple[TypedPrimitiveMeasurement, ...] = Field(min_length=1)
    necessities: tuple[primitive.PrimitiveNecessity, ...] = Field(min_length=1)
    uncertainties: tuple[primitive.AuthorUncertainty, ...] = ()
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> AuthorResponse:
        native.unique([m.measurement_id for m in self.measurements], "typed primitive measurement")
        native.unique([n.claim_id for n in self.necessities], "typed primitive necessity")
        native.unique([u.uncertainty_id for u in self.uncertainties], "typed primitive uncertainty")
        measurements = {m.measurement_id for m in self.measurements}
        claims = {n.claim_id for n in self.necessities}
        if any(n.measurement_id not in measurements for n in self.necessities):
            raise ValueError("typed primitive necessity names an undeclared measurement")
        if {n.measurement_id for n in self.necessities} != measurements:
            raise ValueError("every typed primitive measurement must be used by a necessity")
        for uncertainty in self.uncertainties:
            native.unique(list(uncertainty.claim_ids), "typed primitive uncertainty claim")
            if not set(uncertainty.claim_ids) <= claims:
                raise ValueError("typed primitive uncertainty names an unknown necessity")
        return self


@cache
def _author_response_schema() -> dict[str, Any]:
    return AuthorResponse.model_json_schema()


class AuthoringRequest(native.Record):
    protocol: Literal["source-primitive-typed-authoring-v2"] = AUTHORING_PROTOCOL
    source_request_sha256: str = Field(pattern=native.HASH)
    target_sha256: str = Field(pattern=native.HASH)
    target_binding_sha256: str = Field(pattern=native.HASH)
    binding_set: BindingSet
    base_authoring_request: primitive.AuthoringRequest
    response_schema: dict[str, Any]
    author_contract: str = AUTHOR_CONTRACT
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> AuthoringRequest:
        if self.binding_set.source_request_sha256 != self.source_request_sha256:
            raise ValueError("typed measurement binding belongs to another source request")
        if self.binding_set.target_sha256 != self.target_sha256:
            raise ValueError("typed measurement binding belongs to another target")
        if self.binding_set.target_binding_sha256 != self.target_binding_sha256:
            raise ValueError("typed measurement binding target hash changed")
        if self.base_authoring_request.source_request_sha256 != self.source_request_sha256:
            raise ValueError("base primitive request belongs to another source")
        if self.base_authoring_request.target_sha256 != self.target_sha256:
            raise ValueError("base primitive request belongs to another target")
        if self.response_schema != _author_response_schema():
            raise ValueError("typed primitive author response schema changed")
        if self.author_contract != AUTHOR_CONTRACT:
            raise ValueError("typed primitive author contract changed")
        native.check_hash(self, "request_sha256")
        return self


class AuthoringFreeze(native.Record):
    protocol: Literal["source-primitive-typed-freeze-v2"] = FREEZE_PROTOCOL
    source_request_sha256: str = Field(pattern=native.HASH)
    typed_request_sha256: str = Field(pattern=native.HASH)
    binding_sha256: str = Field(pattern=native.HASH)
    raw_response_sha256: str = Field(pattern=native.HASH)
    typed_author_response_sha256: str = Field(pattern=native.HASH)
    lowered_v1_response_sha256: str = Field(pattern=native.HASH)
    base_freeze: primitive.AuthoringFreeze
    freeze_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> AuthoringFreeze:
        if self.source_request_sha256 != self.base_freeze.source_request_sha256:
            raise ValueError("typed freeze source differs from base V1 freeze")
        native.check_hash(self, "freeze_sha256")
        return self


@dataclass(frozen=True)
class Context:
    source: native.Discovery
    authoring_request: AuthoringRequest
    raw_author_response: bytes
    freeze: AuthoringFreeze


class LegacyMappingDiagnostic(native.Record):
    protocol: Literal["source-legacy-measurement-map-diagnostic-v1"] = DIAGNOSTIC_PROTOCOL
    source_request_sha256: str = Field(pattern=native.HASH)
    source_context_sha256: str = Field(pattern=native.HASH)
    binding_sha256: str = Field(pattern=native.HASH)
    mapped_observations: dict[str, StrictInt]
    authored_units: dict[str, str]
    canonical_units: dict[str, str]
    literal_unit_mismatches: tuple[str, ...]
    release_authority: Literal[False] = False
    qualification: Literal["mapping_only_diagnostic_no_primary_rescore"] = (
        "mapping_only_diagnostic_no_primary_rescore"
    )
    diagnostic_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> LegacyMappingDiagnostic:
        native.check_hash(self, "diagnostic_sha256")
        return self


def make_binding_set(
    source: native.Discovery, measurements: list[CanonicalMeasurement | dict[str, Any]]
) -> BindingSet:
    source = native.Discovery.model_validate(source.model_dump(mode="json"))
    parsed = tuple(
        m if isinstance(m, CanonicalMeasurement) else CanonicalMeasurement.model_validate(m)
        for m in measurements
    )
    return native.sealed(
        BindingSet,
        dict(
            protocol=PROTOCOL,
            source_request_sha256=source.request_sha256,
            target_sha256=source.target.target_sha256,
            target_binding_sha256=native.digest(source.target),
            measurements=[m.model_dump(mode="json") for m in parsed],
        ),
        "binding_sha256",
    )


def make_authoring_request(source: native.Discovery, binding_set: BindingSet) -> AuthoringRequest:
    source = native.Discovery.model_validate(source.model_dump(mode="json"))
    binding_set = BindingSet.model_validate(binding_set.model_dump(mode="json"))
    expected_binding = make_binding_set(source, list(binding_set.measurements))
    if binding_set != expected_binding:
        raise native.Error("typed_measurement_binding", "canonical binding is not exact replay")
    base = primitive.make_authoring_request(source)
    return native.sealed(
        AuthoringRequest,
        dict(
            protocol=AUTHORING_PROTOCOL,
            source_request_sha256=source.request_sha256,
            target_sha256=source.target.target_sha256,
            target_binding_sha256=native.digest(source.target),
            binding_set=binding_set.model_dump(mode="json"),
            base_authoring_request=base.model_dump(mode="json"),
            response_schema=_author_response_schema(),
            author_contract=AUTHOR_CONTRACT,
        ),
        "request_sha256",
    )


def _typed_by_id(request: AuthoringRequest) -> dict[str, CanonicalMeasurement]:
    return {m.measurement_id: m for m in request.binding_set.measurements}


def _validate_response(
    source: native.Discovery, request: AuthoringRequest, response: AuthorResponse
) -> None:
    if request != make_authoring_request(source, request.binding_set):
        raise native.Error(
            "typed_measurement_binding", "typed authoring request is not exact replay"
        )
    if (
        response.request_sha256 != request.request_sha256
        or response.source_request_sha256 != source.request_sha256
        or response.target_sha256 != source.target.target_sha256
        or response.citation_catalog_sha256 != source.citation_catalog_sha256
    ):
        raise native.Error("typed_measurement_binding", "typed author response belongs elsewhere")
    expected = _typed_by_id(request)
    actual = {m.measurement_id: m for m in response.measurements}
    if set(actual) != set(expected):
        raise native.Error(
            "typed_measurement_coverage", "typed author must cover every canonical measurement"
        )
    known_quotes = {q.citation_id for q in source.citation_catalog}
    for measurement_id, authored in actual.items():
        bound = expected[measurement_id]
        mismatches = []
        if authored.representation != bound.representation:
            mismatches.append("representation")
        if authored.quantity_role != bound.quantity_role:
            mismatches.append("quantity_role")
        if authored.unit != bound.canonical_unit:
            mismatches.append("unit")
        if authored.subject != bound.subject:
            mismatches.append("subject")
        if authored.reference_time != bound.reference_time:
            mismatches.append("reference_time")
        if authored.minimum != bound.minimum or authored.maximum != bound.maximum:
            mismatches.append("physical_domain")
        if mismatches:
            raise native.Error(
                "typed_measurement_mismatch",
                measurement_id + " changed code-owned " + ", ".join(mismatches),
            )
        native.v2._check_quote_ids(
            authored.source_quote_ids, known_quotes, "typed primitive measurement " + measurement_id
        )
    for claim in response.necessities:
        native.v2._check_quote_ids(
            claim.source_quote_ids, known_quotes, "typed primitive necessity " + claim.claim_id
        )
    claims = {n.claim_id for n in response.necessities}
    for uncertainty in response.uncertainties:
        if not set(uncertainty.claim_ids) <= claims:
            raise native.Error(
                "typed_measurement_uncertainty", "typed uncertainty names an unknown claim"
            )
        native.v2._check_quote_ids(
            uncertainty.source_quote_ids,
            known_quotes,
            "typed primitive uncertainty " + uncertainty.uncertainty_id,
        )


def _lower_v1_response(request: AuthoringRequest, response: AuthorResponse) -> bytes:
    body = dict(
        protocol="source-primitive-necessity-author-v1",
        request_sha256=request.base_authoring_request.request_sha256,
        source_request_sha256=response.source_request_sha256,
        target_sha256=response.target_sha256,
        citation_catalog_sha256=response.citation_catalog_sha256,
        measurements=[
            dict(
                measurement_id=m.measurement_id,
                quantity_role=m.quantity_role,
                unit=m.unit,
                description=m.description,
                minimum=m.minimum,
                maximum=m.maximum,
                source_quote_ids=list(m.source_quote_ids),
            )
            for m in response.measurements
        ],
        necessities=[n.model_dump(mode="json") for n in response.necessities],
        uncertainties=[u.model_dump(mode="json") for u in response.uncertainties],
        interpretation=response.interpretation,
    )
    return native.canonical_bytes(body)


def materialize_authoring_reply(
    source: native.Discovery, request: AuthoringRequest, raw_response: bytes
) -> AuthoringFreeze:
    raw = native.v2._strict_object(raw_response, "typed primitive author first response")
    response = AuthorResponse.model_validate(raw)
    _validate_response(source, request, response)
    lowered = _lower_v1_response(request, response)
    base_freeze = primitive.materialize_authoring_reply(
        source, request.base_authoring_request, lowered
    )
    body = dict(
        protocol=FREEZE_PROTOCOL,
        source_request_sha256=source.request_sha256,
        typed_request_sha256=request.request_sha256,
        binding_sha256=request.binding_set.binding_sha256,
        raw_response_sha256=native.v2.bytes_digest(raw_response),
        typed_author_response_sha256=native.digest(response),
        lowered_v1_response_sha256=native.v2.bytes_digest(lowered),
        base_freeze=base_freeze.model_dump(mode="json"),
    )
    return native.sealed(AuthoringFreeze, body, "freeze_sha256")


def verify_materialization(context: Context) -> None:
    source = native.Discovery.model_validate(context.source.model_dump(mode="json"))
    request = AuthoringRequest.model_validate(context.authoring_request.model_dump(mode="json"))
    freeze = AuthoringFreeze.model_validate(context.freeze.model_dump(mode="json"))
    replay = materialize_authoring_reply(source, request, context.raw_author_response)
    if replay != freeze:
        raise native.Error("typed_measurement_replay", "typed authoring freeze differs from replay")


def base_context(context: Context) -> primitive.Context:
    verify_materialization(context)
    response = AuthorResponse.model_validate(
        native.v2._strict_object(
            context.raw_author_response, "typed primitive author first response"
        )
    )
    lowered = _lower_v1_response(context.authoring_request, response)
    return primitive.Context(
        source=context.source,
        authoring_request=context.authoring_request.base_authoring_request,
        raw_author_response=lowered,
        freeze=context.freeze.base_freeze,
    )


def context_sha256(context: Context) -> str:
    verify_materialization(context)
    return native.digest(
        dict(
            source_request_sha256=context.source.request_sha256,
            typed_request_sha256=context.authoring_request.request_sha256,
            raw_author_response_sha256=native.v2.bytes_digest(context.raw_author_response),
            typed_freeze_sha256=context.freeze.freeze_sha256,
        )
    )


def validate_observations(context: Context, observations: dict[str, object]) -> dict[str, int]:
    """Validate integer observations using the frozen typed binding, never unit prose."""
    verify_materialization(context)
    return primitive.validate_observations(base_context(context), observations)


def diagnose_legacy_mapping(
    context: primitive.Context,
    binding_set: BindingSet,
    observations: dict[str, object],
) -> LegacyMappingDiagnostic:
    """Map an old V1 context by explicit typed identity for development diagnostics only.

    Literal author unit strings are recorded, but intentionally do not decide mapping.
    This function cannot authorize release or modify a historical score.
    """
    primitive.verify_materialization(context)
    binding_set = BindingSet.model_validate(binding_set.model_dump(mode="json"))
    if (
        binding_set.source_request_sha256 != context.source.request_sha256
        or binding_set.target_sha256 != context.source.target.target_sha256
        or binding_set.target_binding_sha256 != native.digest(context.source.target)
    ):
        raise native.Error(
            "legacy_measurement_map", "typed binding belongs to another source/target"
        )
    authored = {m.measurement.measurement_id: m.measurement for m in context.freeze.measurements}
    canonical = {m.measurement_id: m for m in binding_set.measurements}
    if set(authored) != set(canonical):
        raise native.Error(
            "legacy_measurement_map",
            "legacy diagnostic requires exact measurement identity coverage",
        )
    for measurement_id, old in authored.items():
        bound = canonical[measurement_id]
        if (
            old.quantity_role != bound.quantity_role
            or old.minimum != bound.minimum
            or old.maximum != bound.maximum
        ):
            raise native.Error(
                "legacy_measurement_map",
                measurement_id
                + " changes role or physical domain; this is not a unit-only diagnostic",
            )
    mapped = primitive.validate_observations(context, observations)
    mismatches = tuple(
        sorted(mid for mid in authored if authored[mid].unit != canonical[mid].canonical_unit)
    )
    body = dict(
        protocol=DIAGNOSTIC_PROTOCOL,
        source_request_sha256=context.source.request_sha256,
        source_context_sha256=primitive.context_sha256(context),
        binding_sha256=binding_set.binding_sha256,
        mapped_observations=mapped,
        authored_units={mid: authored[mid].unit for mid in sorted(authored)},
        canonical_units={mid: canonical[mid].canonical_unit for mid in sorted(canonical)},
        literal_unit_mismatches=list(mismatches),
        release_authority=False,
        qualification="mapping_only_diagnostic_no_primary_rescore",
    )
    return native.sealed(LegacyMappingDiagnostic, body, "diagnostic_sha256")
