"""Prospective schema-visible wire constraints for unchanged native V3.6 IR.

The wire contract exposes structural native validators to an author. It neither
repairs replies nor supplies source meaning; native materialization and source
review still consume the original first-response bytes under V3.6.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v34 as authoring
from app.translation import source_frontend_scoped_v36 as v36

CONTRACT = (
    "Return the unchanged native V3.6 AuthoringInventory JSON object using the supplied "
    "wire inventory_schema. Observation predicates require role fact; derived, action "
    "and result predicates require role derived. Actions/results require Bool and the "
    "boolean value domain. Exceptions require explicit nonempty modification links; "
    "other requirement kinds cannot carry exception links. Acquisition targets require "
    "at least one explicit acquisition relation; necessary-only relations are allowed "
    "and add no grant. Do not invent relations, permissions or source meaning to satisfy "
    "this schema. No response wrapper, adapters, rewriting or repairs are authorized. "
    "Native validation, original-byte materialization and independent source review "
    "remain required; wire validation alone establishes no semantic approval."
)


class ObservationPredicate(native.Predicate):
    semantic_kind: Literal["observation"] = Field(...)
    role: Literal["fact"] = Field(...)


class DerivedPredicate(native.Predicate):
    semantic_kind: Literal["derived"] = Field(...)
    role: Literal["derived"] = Field(...)


class ActionPredicate(native.Predicate):
    semantic_kind: Literal["action"] = Field(...)
    role: Literal["derived"] = Field(...)
    sort: Literal["Bool"] = Field(...)
    value_domain: Literal["boolean"] = Field(...)


class ResultPredicate(native.Predicate):
    semantic_kind: Literal["result"] = Field(...)
    role: Literal["derived"] = Field(...)
    sort: Literal["Bool"] = Field(...)
    value_domain: Literal["boolean"] = Field(...)


WirePredicate = Annotated[
    ObservationPredicate | DerivedPredicate | ActionPredicate | ResultPredicate,
    Field(discriminator="semantic_kind"),
]


class OrdinaryRequirement(authoring.AuthoringRequirement):
    kind: Literal["prerequisite", "alternative", "definition", "constraint"] = Field(...)
    exception_links: tuple[native.ExceptionLink, ...] = Field(default=(), max_length=0)


class ExceptionRequirement(authoring.AuthoringRequirement):
    kind: Literal["exception"] = Field(...)
    exception_links: tuple[native.ExceptionLink, ...] = Field(..., min_length=1)


WireRequirement = Annotated[
    OrdinaryRequirement | ExceptionRequirement,
    Field(discriminator="kind"),
]


class WireInventory(v36.AuthoringInventory):
    predicates: tuple[WirePredicate, ...] = Field(min_length=1)
    requirements: tuple[WireRequirement, ...] = Field(min_length=1)


class AcquisitionInventory(WireInventory):
    acquisition_relations: tuple[authoring.AuthoringAcquisitionRelation, ...] = Field(
        ..., min_length=1
    )


def _inventory_model(request: v36.AuthoringRequest) -> type[WireInventory]:
    return (
        WireInventory
        if request.target.question_kind == "policy_condition"
        else AcquisitionInventory
    )


class WireRequest(native.Record):
    protocol: Literal["source-authoring-wire-v1"] = "source-authoring-wire-v1"
    native_request: v36.AuthoringRequest
    native_request_sha256: str = Field(pattern=native.HASH)
    inventory_schema: dict[str, Any]
    contract: str = CONTRACT
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> WireRequest:
        if self.native_request_sha256 != self.native_request.request_sha256:
            raise ValueError("wire native request hash changed")
        if self.inventory_schema != _inventory_model(self.native_request).model_json_schema():
            raise ValueError("wire inventory schema changed")
        if self.contract != CONTRACT:
            raise ValueError("wire contract changed")
        native.check_hash(self, "request_sha256")
        return self


def make_request(native_request: v36.AuthoringRequest) -> WireRequest:
    native_request = v36.AuthoringRequest.model_validate(native_request.model_dump(mode="json"))
    return native.sealed(
        WireRequest,
        dict(
            protocol="source-authoring-wire-v1",
            native_request=native_request.model_dump(mode="json"),
            native_request_sha256=native_request.request_sha256,
            inventory_schema=_inventory_model(native_request).model_json_schema(),
            contract=CONTRACT,
        ),
        "request_sha256",
    )


def verify_request(request: WireRequest) -> None:
    request = WireRequest.model_validate(request.model_dump(mode="json"))
    if request != make_request(request.native_request):
        raise native.Error(
            "wire_request_binding", "wire request differs from reproducible native binding"
        )


def validate_response(request: WireRequest, raw_response: bytes) -> v36.AuthoringInventory:
    """Validate original raw JSON directly; never reserialize or adapt a reply."""
    verify_request(request)
    raw = native.v2._strict_object(raw_response, "source authoring wire first response")
    _inventory_model(request.native_request).model_validate(raw)
    inventory = v36.AuthoringInventory.model_validate(raw)
    parent = request.native_request
    if (
        inventory.source_request_sha256 != parent.source_request_sha256
        or inventory.target_sha256 != parent.target.target_sha256
        or inventory.citation_catalog_sha256 != parent.citation_catalog_sha256
    ):
        raise native.Error(
            "wire_response_binding", "wire response belongs to another source or target"
        )
    return inventory
