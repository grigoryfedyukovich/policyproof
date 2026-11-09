"""Code-owned quantity meaning fixed before primitive source authoring.

Choosing an exact requested amount or a minimum service demand changes the
question and its source/target hashes. This module adds no source permission.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_necessity as primitive

Relation = Literal["exact_request", "minimum_coverage"]
CONTRACT = (
    "The operator fixes this quantity relationship before authoring and reference cases. "
    "It defines the target, not a policy grant. All other source requirements remain "
    "unrestricted. A changed relationship requires a new source/target and fresh authoring "
    "and review; it cannot amend an existing frozen proposal."
)


def _target(
    base: native.TargetBinding,
    base_source_request_sha256: str,
    relationship: Relation,
    quantity_description: str,
    unit: str,
) -> native.TargetBinding:
    relationship_text = (
        "The chosen amount must equal the requested amount exactly."
        if relationship == "exact_request"
        else "The chosen amount must cover at least the requested amount; equality is not required."
    )
    meaning = (
        base.output_description
        + "\n\nCode-owned quantity target: "
        + quantity_description
        + " ["
        + unit
        + "]. "
        + relationship_text
        + " This fixes only the quantity requirement, without asserting that any choice is "
        "allowed by the policy or sufficient for the target."
    )
    identity = dict(
        protocol="source-quantity-target-v1",
        base_target=base.model_dump(mode="json"),
        base_source_request_sha256=base_source_request_sha256,
        relationship=relationship,
        quantity_description=quantity_description,
        unit=unit,
        contract=CONTRACT,
        output_description=meaning,
    )
    return native.TargetBinding.model_validate(
        {
            **base.model_dump(mode="json"),
            "output_description": meaning,
            "target_sha256": native.digest(identity),
        }
    )


class QuantityTarget(native.Record):
    protocol: Literal["source-quantity-target-v1"] = "source-quantity-target-v1"
    base_source_request_sha256: str = Field(pattern=native.HASH)
    base_target: native.TargetBinding
    source_sha256: str = Field(pattern=native.HASH)
    citation_catalog_sha256: str = Field(pattern=native.HASH)
    relationship: Relation
    quantity_description: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    target: native.TargetBinding
    source_request_sha256: str = Field(pattern=native.HASH)
    contract: str = CONTRACT
    binding_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> QuantityTarget:
        if not self.quantity_description.strip() or not self.unit.strip():
            raise ValueError("quantity target meaning and unit cannot be blank")
        if self.contract != CONTRACT:
            raise ValueError("quantity target contract changed")
        if self.base_target.question_kind != "feasible_acquisition":
            raise ValueError("quantity target requires a feasible-acquisition question")
        if self.target != _target(
            self.base_target,
            self.base_source_request_sha256,
            self.relationship,
            self.quantity_description,
            self.unit,
        ):
            raise ValueError("quantity target differs from code-owned construction")
        native.check_hash(self, "binding_sha256")
        return self


def make_quantity_source(
    source: native.Discovery,
    *,
    relationship: Relation,
    quantity_description: str,
    unit: str,
) -> tuple[native.Discovery, QuantityTarget]:
    """Return a new question/source binding before any author response exists."""
    source = native.Discovery.model_validate(source.model_dump(mode="json"))
    if source.target.question_kind != "feasible_acquisition":
        raise native.Error("quantity_target", "quantity target requires feasible acquisition")
    if relationship not in {"exact_request", "minimum_coverage"}:
        raise native.Error("quantity_target", "unknown quantity relationship")
    target = _target(source.target, source.request_sha256, relationship, quantity_description, unit)
    derived = native.make_source_request(
        target,
        policy_text=source.policy_text,
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
    )
    binding = native.sealed(
        QuantityTarget,
        dict(
            protocol="source-quantity-target-v1",
            base_source_request_sha256=source.request_sha256,
            base_target=source.target.model_dump(mode="json"),
            source_sha256=source.source_sha256,
            citation_catalog_sha256=source.citation_catalog_sha256,
            relationship=relationship,
            quantity_description=quantity_description,
            unit=unit,
            target=target.model_dump(mode="json"),
            source_request_sha256=derived.request_sha256,
            contract=CONTRACT,
        ),
        "binding_sha256",
    )
    return derived, binding


def verify_binding(context: primitive.Context, binding: QuantityTarget) -> None:
    primitive.verify_materialization(context)
    binding = QuantityTarget.model_validate(binding.model_dump(mode="json"))
    base = native.make_source_request(
        binding.base_target,
        policy_text=context.source.policy_text,
        citation_catalog=[q.model_dump(mode="json") for q in context.source.citation_catalog],
    )
    derived, expected = make_quantity_source(
        base,
        relationship=binding.relationship,
        quantity_description=binding.quantity_description,
        unit=binding.unit,
    )
    if binding != expected or context.source != derived:
        raise native.Error(
            "quantity_target_binding", "quantity meaning is not bound to the exact authored source"
        )
