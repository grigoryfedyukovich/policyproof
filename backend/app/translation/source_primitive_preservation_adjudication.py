"""Additive, citation-bound adjudication for preservation ``needs_source`` blocks.

Primitive-preservation V2 remains unchanged.  This module records one narrow
external-source dependency, freezes only material for the named instrument, and
allows a later independent adjudication to report exactly one of three outcomes:
a concrete weakening/override, a cited reason the material cannot weaken the
named bound within the frozen target, or unresolved uncertainty.

Only ``cannot_weaken_bound`` clears this module's blocker.  The adjudication is a
fallible cited source hypothesis; it never creates positive release authority and
cannot clear unrelated preservation failures.
"""

from __future__ import annotations

from copy import deepcopy
from functools import cache
from typing import Any, Literal

from pydantic import Field, model_validator

from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_necessity as primitive
from app.translation import source_primitive_preservation as preservation
from app.translation import source_quantity_target as quantity

FINDING_PROTOCOL: Literal["source-primitive-needs-source-v1"] = "source-primitive-needs-source-v1"
MATERIAL_PROTOCOL: Literal["source-primitive-primary-material-v1"] = (
    "source-primitive-primary-material-v1"
)
REQUEST_PROTOCOL: Literal["source-primitive-source-adjudication-request-v1"] = (
    "source-primitive-source-adjudication-request-v1"
)
ADJUDICATION_PROTOCOL: Literal["source-primitive-source-adjudication-v1"] = (
    "source-primitive-source-adjudication-v1"
)

CONTRACT = (
    "Adjudicate only the named external instrument against the exact frozen target and affected "
    "primitive bound(s). The finding's preservation_request supplies the exact target, original "
    "source and citations, code-owned quantities, and affected bound meanings. Use that frozen "
    "context and only the frozen primary material in this request; do not reconstruct the target "
    "from hashes or assume unprovided applicability facts. Report "
    "concrete_override when the material supplies an applicable rule that can weaken or override "
    "the bound. Report cannot_weaken_bound only when the cited material and its applicability to "
    "this target ground why the named dependency cannot weaken any affected bound. Otherwise "
    "report unknown. Generic confidence, silence about applicability, assumptions about "
    "enforceability, changing the target/reference, or relying on unprovided material are not "
    "resolutions. This is a fallible cited source adjudication and grants no positive authority."
)

Outcome = Literal["concrete_override", "cannot_weaken_bound", "unknown"]


class NeedsSourceDraft(native.Record):
    finding_id: str = Field(pattern=native.ID)
    instrument_name: str = Field(min_length=1)
    precedence_trigger_quote_ids: tuple[str, ...] = Field(min_length=1)
    affected_claim_ids: tuple[str, ...] = Field(min_length=1)
    missing_applicability_fact: str = Field(min_length=1)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> NeedsSourceDraft:
        native.unique(list(self.precedence_trigger_quote_ids), "needs-source precedence quote")
        native.unique(list(self.affected_claim_ids), "needs-source affected claim")
        return self


class AffectedBound(native.Record):
    claim_id: str = Field(pattern=native.ID)
    measurement_id: str = Field(pattern=native.ID)
    operator: Literal["le", "lt", "ge", "gt"]
    bound: int


class NeedsSourceFinding(native.Record):
    protocol: Literal["source-primitive-needs-source-v1"] = FINDING_PROTOCOL
    preservation_request: preservation.ReviewRequest
    source_context_sha256: str = Field(pattern=native.HASH)
    source_request_sha256: str = Field(pattern=native.HASH)
    target_sha256: str = Field(pattern=native.HASH)
    target_binding_sha256: str = Field(pattern=native.HASH)
    freeze_sha256: str = Field(pattern=native.HASH)
    quantity_target_sha256: str | None = Field(default=None, pattern=native.HASH)
    finding_id: str = Field(pattern=native.ID)
    instrument_name: str = Field(min_length=1)
    precedence_trigger_quote_ids: tuple[str, ...] = Field(min_length=1)
    affected_bounds: tuple[AffectedBound, ...] = Field(min_length=1)
    missing_applicability_fact: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    finding_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def seal(self) -> NeedsSourceFinding:
        request = self.preservation_request
        if (
            request.source_context_sha256 != self.source_context_sha256
            or request.source_request_sha256 != self.source_request_sha256
            or request.target.target_sha256 != self.target_sha256
            or request.target_binding_sha256 != self.target_binding_sha256
            or request.authoring_freeze.freeze_sha256 != self.freeze_sha256
            or request.quantity_target_sha256 != self.quantity_target_sha256
        ):
            raise ValueError("needs-source target/source context changed")
        native.unique(list(self.precedence_trigger_quote_ids), "needs-source precedence quote")
        native.unique([bound.claim_id for bound in self.affected_bounds], "needs-source bound")
        native.v2._check_quote_ids(
            self.precedence_trigger_quote_ids,
            {quote.citation_id for quote in request.citation_catalog},
            "needs-source precedence trigger",
        )
        claims = {
            binding.necessity.claim_id: binding.necessity
            for binding in request.authoring_freeze.necessities
        }
        for bound in self.affected_bounds:
            claim = claims.get(bound.claim_id)
            if claim is None or (bound.measurement_id, bound.operator, bound.bound) != (
                claim.measurement_id,
                claim.operator,
                claim.bound,
            ):
                raise ValueError("needs-source affected bound differs from frozen claim")
        native.check_hash(self, "finding_sha256")
        return self


class PrimaryMaterial(native.Record):
    protocol: Literal["source-primitive-primary-material-v1"] = MATERIAL_PROTOCOL
    finding_sha256: str = Field(pattern=native.HASH)
    instrument_name: str = Field(min_length=1)
    source_locator: str = Field(min_length=1)
    source_text: str = Field(min_length=1)
    source_sha256: str = Field(pattern=native.HASH)
    citation_catalog: tuple[native.v2.SourceCitation, ...] = Field(min_length=1)
    citation_catalog_sha256: str = Field(pattern=native.HASH)
    material_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def seal(self) -> PrimaryMaterial:
        if self.source_sha256 != native.v2.text_digest(self.source_text):
            raise ValueError("primary-material source text hash changed")
        native.unique([entry.citation_id for entry in self.citation_catalog], "material citation")
        for entry in self.citation_catalog:
            if not 0 <= entry.start < entry.end <= len(self.source_text):
                raise ValueError("primary-material citation span is outside source text")
            if self.source_text[entry.start : entry.end] != entry.quote:
                raise ValueError("primary-material citation does not match source text")
        if self.citation_catalog_sha256 != native.digest(self.citation_catalog):
            raise ValueError("primary-material citation catalog hash changed")
        native.check_hash(self, "material_sha256")
        return self


class Adjudication(native.Record):
    protocol: Literal["source-primitive-source-adjudication-v1"] = Field(...)
    request_sha256: str = Field(pattern=native.HASH)
    finding_sha256: str = Field(pattern=native.HASH)
    material_sha256: str = Field(pattern=native.HASH)
    outcome: Outcome
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    concrete_override_effect: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def outcome_shape(self) -> Adjudication:
        native.unique(list(self.source_quote_ids), "source adjudication quote")
        if (self.outcome == "concrete_override") != (self.concrete_override_effect is not None):
            raise ValueError("only a concrete override may carry a concrete override effect")
        return self


@cache
def _adjudication_schema() -> dict[str, Any]:
    return Adjudication.model_json_schema()


class AdjudicationRequest(native.Record):
    protocol: Literal["source-primitive-source-adjudication-request-v1"] = REQUEST_PROTOCOL
    finding: NeedsSourceFinding
    primary_material: PrimaryMaterial
    adjudication_schema: dict[str, Any]
    adjudication_contract: str = CONTRACT
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> AdjudicationRequest:
        if self.primary_material.finding_sha256 != self.finding.finding_sha256:
            raise ValueError("primary material belongs to another needs-source finding")
        if self.primary_material.instrument_name != self.finding.instrument_name:
            raise ValueError("primary material names another instrument")
        if (
            self.adjudication_schema != _adjudication_schema()
            or self.adjudication_contract != CONTRACT
        ):
            raise ValueError("source adjudication schema or contract changed")
        native.check_hash(self, "request_sha256")
        return self


def freeze_needs_source(
    context: primitive.Context,
    draft: NeedsSourceDraft | dict[str, Any],
    *,
    quantity_target: quantity.QuantityTarget | None = None,
) -> NeedsSourceFinding:
    """Bind a model/operator finding to code-owned claims and exact source lineage."""
    primitive.verify_materialization(context)
    parsed = NeedsSourceDraft.model_validate(draft)
    quantity_sha = None
    if quantity_target is not None:
        quantity.verify_binding(context, quantity_target)
        quantity_sha = quantity_target.binding_sha256
    claims = {
        binding.necessity.claim_id: binding.necessity for binding in context.freeze.necessities
    }
    if not set(parsed.affected_claim_ids) <= set(claims):
        raise native.Error("needs_source_binding", "needs-source finding names a foreign claim")
    known_quotes = {entry.citation_id for entry in context.source.citation_catalog}
    native.v2._check_quote_ids(
        parsed.precedence_trigger_quote_ids, known_quotes, "needs-source precedence trigger"
    )
    bounds = []
    for claim_id in parsed.affected_claim_ids:
        claim = claims[claim_id]
        bounds.append(
            AffectedBound(
                claim_id=claim.claim_id,
                measurement_id=claim.measurement_id,
                operator=claim.operator,
                bound=claim.bound,
            )
        )
    return native.sealed(
        NeedsSourceFinding,
        dict(
            protocol=FINDING_PROTOCOL,
            preservation_request=preservation.make_review_request(
                context, quantity_target=quantity_target
            ).model_dump(mode="json"),
            source_context_sha256=primitive.context_sha256(context),
            source_request_sha256=context.source.request_sha256,
            target_sha256=context.source.target.target_sha256,
            target_binding_sha256=native.digest(context.source.target),
            freeze_sha256=context.freeze.freeze_sha256,
            quantity_target_sha256=quantity_sha,
            finding_id=parsed.finding_id,
            instrument_name=parsed.instrument_name,
            precedence_trigger_quote_ids=list(parsed.precedence_trigger_quote_ids),
            affected_bounds=[bound.model_dump(mode="json") for bound in bounds],
            missing_applicability_fact=parsed.missing_applicability_fact,
            reason=parsed.reason,
        ),
        "finding_sha256",
    )


def verify_finding(
    context: primitive.Context,
    finding: NeedsSourceFinding,
    *,
    quantity_target: quantity.QuantityTarget | None = None,
) -> None:
    replay = freeze_needs_source(
        context,
        NeedsSourceDraft(
            finding_id=finding.finding_id,
            instrument_name=finding.instrument_name,
            precedence_trigger_quote_ids=finding.precedence_trigger_quote_ids,
            affected_claim_ids=tuple(bound.claim_id for bound in finding.affected_bounds),
            missing_applicability_fact=finding.missing_applicability_fact,
            reason=finding.reason,
        ),
        quantity_target=quantity_target,
    )
    if replay != finding:
        raise native.Error("needs_source_replay", "needs-source finding differs from exact replay")


def freeze_primary_material(
    finding: NeedsSourceFinding,
    *,
    source_locator: str,
    source_text: str,
    citation_catalog: list[dict[str, Any]],
) -> PrimaryMaterial:
    """Freeze exactly one primary-source snapshot for the named dependency."""
    citations = tuple(native.v2.SourceCitation.model_validate(entry) for entry in citation_catalog)
    body = dict(
        protocol=MATERIAL_PROTOCOL,
        finding_sha256=finding.finding_sha256,
        instrument_name=finding.instrument_name,
        source_locator=source_locator,
        source_text=source_text,
        source_sha256=native.v2.text_digest(source_text),
        citation_catalog=[entry.model_dump(mode="json") for entry in citations],
        citation_catalog_sha256=native.digest(citations),
    )
    return native.sealed(PrimaryMaterial, body, "material_sha256")


def make_adjudication_request(
    finding: NeedsSourceFinding, primary_material: PrimaryMaterial
) -> AdjudicationRequest:
    return native.sealed(
        AdjudicationRequest,
        dict(
            protocol=REQUEST_PROTOCOL,
            finding=finding.model_dump(mode="json"),
            primary_material=primary_material.model_dump(mode="json"),
            adjudication_schema=deepcopy(_adjudication_schema()),
            adjudication_contract=CONTRACT,
        ),
        "request_sha256",
    )


def parse_adjudication(
    finding: NeedsSourceFinding,
    primary_material: PrimaryMaterial,
    raw_adjudication: bytes,
) -> Adjudication:
    request = make_adjudication_request(finding, primary_material)
    adjudication = Adjudication.model_validate(
        native.v2._strict_object(raw_adjudication, "source adjudication first response")
    )
    if (
        adjudication.request_sha256 != request.request_sha256
        or adjudication.finding_sha256 != finding.finding_sha256
        or adjudication.material_sha256 != primary_material.material_sha256
    ):
        raise native.Error(
            "source_adjudication_binding", "source adjudication belongs to another request/material"
        )
    known_quotes = {entry.citation_id for entry in primary_material.citation_catalog}
    native.v2._check_quote_ids(adjudication.source_quote_ids, known_quotes, "source adjudication")
    return adjudication


def adjudication_blockers(
    finding: NeedsSourceFinding,
    primary_material: PrimaryMaterial,
    raw_adjudication: bytes,
) -> list[str]:
    adjudication = parse_adjudication(finding, primary_material, raw_adjudication)
    if adjudication.outcome == "cannot_weaken_bound":
        return []
    return ["source_dependency:" + finding.finding_id + ":" + adjudication.outcome]
