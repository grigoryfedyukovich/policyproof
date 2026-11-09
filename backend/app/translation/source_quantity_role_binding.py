"""Reviewed quantity-role transfer for typed primitive necessities.

This layer is deliberately separate from both canonical representation and the
existing quantity-target relation.  A source statement about actual use is not
a reservation bound merely because both are durations.  Likewise, a bound on a
chosen reservation interval does not automatically become the same bound on a
minimum-coverage demand.

The reviewer identifies the source-side semantic role of every nominated claim.
Code then decides whether that role can soundly constrain the code-owned target
role under the frozen exact-request/minimum-coverage relationship.
"""

from __future__ import annotations

from functools import cache
from typing import Any, Literal

from pydantic import Field, model_validator

from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_quantity_target as quantity

PROTOCOL: Literal["source-quantity-role-binding-v1"] = "source-quantity-role-binding-v1"
REVIEW_REQUEST_PROTOCOL: Literal["source-quantity-role-review-request-v1"] = (
    "source-quantity-role-review-request-v1"
)
REVIEW_PROTOCOL: Literal["source-quantity-role-review-v1"] = "source-quantity-role-review-v1"
REVIEW_PROTOCOL_V2: Literal["source-quantity-role-review-v2"] = "source-quantity-role-review-v2"
REVIEW_REQUEST_PROTOCOL_V2: Literal["source-quantity-role-review-request-v2"] = (
    "source-quantity-role-review-request-v2"
)
type ReviewProtocol = Literal["source-quantity-role-review-v1", "source-quantity-role-review-v2"]

type QuantityRole = Literal[
    "age_at_reference_time",
    "total_party_size",
    "requested_duration",
    "reserved_interval_duration",
    "actual_use_duration",
    "generic_count",
    "other_integer",
]

REVIEW_CONTRACT = (
    "Independently classify the source-side quantity meaning of every nominated primitive "
    "necessity using the complete frozen source and exact target. Distinguish requested demand, "
    "the reserved interval, and actual vehicle/service use even when all are measured in minutes. "
    "Do not infer that an actual-use rule bounds the reserved interval or requested demand. The "
    "code-owned target role is frozen separately. Code, not the reviewer, decides whether a "
    "source-role to target-role transfer is sound under exact_request or minimum_coverage. "
    "Check that source meaning also matches the canonical measurement's subject, reference "
    "time and representation. A shared dimensional role alone does not establish those "
    "identities. Classify unsupported or conflicting subject/time/representation as other_integer. "
    "Unknown or mixed meaning must be reported as other_integer and will block role transfer."
)

REVIEW_CONTRACT_V2 = (
    "Independently classify the quantity ACTUALLY governed by each nominated source clause, "
    "using the complete frozen source and typed lineage. Classify first; code decides transfer "
    "to the separately frozen target quantity. A reservation rule is reserved_interval_duration "
    "even when the target measures requested_duration. An actual-use rule is actual_use_duration "
    "even when it cannot constrain that target. Do not replace a known source role with "
    "other_integer merely because source and target roles differ. Exact_request and "
    "minimum_coverage are code-owned relationships, not classification criteria. Whole-source "
    "preservation review separately checks fidelity to the target, subject, reference time, "
    "units and domains. Arithmetic expressions in hours/days can describe duration in minutes; "
    "the source need not prescribe the input's integer representation. Use other_integer only "
    "when the source-side role itself is unknown, mixed or outside the supported categories. "
    "Classification is not approval, preservation or permission to transfer a bound."
)


class TargetRole(native.Record):
    measurement_id: str = Field(pattern=native.ID)
    target_role: QuantityRole


class BindingSet(native.Record):
    protocol: Literal["source-quantity-role-binding-v1"] = PROTOCOL
    source_request_sha256: str = Field(pattern=native.HASH)
    target_sha256: str = Field(pattern=native.HASH)
    typed_binding_sha256: str = Field(pattern=native.HASH)
    roles: tuple[TargetRole, ...] = Field(min_length=1)
    binding_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> BindingSet:
        native.unique([r.measurement_id for r in self.roles], "quantity target role")
        native.check_hash(self, "binding_sha256")
        return self


class ClaimRoleAssessment(native.Record):
    claim_id: str = Field(pattern=native.ID)
    measurement_id: str = Field(pattern=native.ID)
    source_role: QuantityRole
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class Review(native.Record):
    protocol: Literal["source-quantity-role-review-v1"] = REVIEW_PROTOCOL
    request_sha256: str = Field(pattern=native.HASH)
    role_binding_sha256: str = Field(pattern=native.HASH)
    assessments: tuple[ClaimRoleAssessment, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> Review:
        native.unique([a.claim_id for a in self.assessments], "quantity role claim assessment")
        return self


class ReviewV2(native.Record):
    protocol: Literal["source-quantity-role-review-v2"] = Field(...)
    request_sha256: str = Field(pattern=native.HASH)
    role_binding_sha256: str = Field(pattern=native.HASH)
    assessments: tuple[ClaimRoleAssessment, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self) -> ReviewV2:
        native.unique([a.claim_id for a in self.assessments], "quantity role claim assessment")
        return self


@cache
def _review_schema(review_protocol: ReviewProtocol = REVIEW_PROTOCOL) -> dict[str, Any]:
    return (Review if review_protocol == REVIEW_PROTOCOL else ReviewV2).model_json_schema()


class ReviewRequest(native.Record):
    protocol: Literal[
        "source-quantity-role-review-request-v1", "source-quantity-role-review-request-v2"
    ] = REVIEW_REQUEST_PROTOCOL
    source_request_sha256: str = Field(pattern=native.HASH)
    typed_context_sha256: str = Field(pattern=native.HASH)
    target: native.TargetBinding
    target_binding_sha256: str = Field(pattern=native.HASH)
    source_sha256: str = Field(pattern=native.HASH)
    citation_catalog_sha256: str = Field(pattern=native.HASH)
    policy_text: str = Field(min_length=1)
    citation_catalog: tuple[native.v2.SourceCitation, ...] = Field(min_length=1)
    typed_measurement_binding: typed.BindingSet
    typed_authoring_freeze: typed.AuthoringFreeze
    role_binding: BindingSet
    claim_ids: tuple[str, ...] = Field(min_length=1)
    quantity_target: quantity.QuantityTarget | None = None
    quantity_target_sha256: str | None = Field(default=None, pattern=native.HASH)
    review_schema: dict[str, Any]
    review_contract: str = REVIEW_CONTRACT
    request_sha256: str = Field(pattern=native.HASH)

    @model_validator(mode="after")
    def binding(self) -> ReviewRequest:
        source = native.make_source_request(
            self.target,
            policy_text=self.policy_text,
            citation_catalog=[q.model_dump(mode="json") for q in self.citation_catalog],
        )
        if (
            source.request_sha256 != self.source_request_sha256
            or source.source_sha256 != self.source_sha256
            or source.citation_catalog_sha256 != self.citation_catalog_sha256
        ):
            raise ValueError("quantity-role review source lineage changed")
        if self.target_binding_sha256 != native.digest(self.target):
            raise ValueError("quantity-role target binding changed")
        if (
            self.typed_measurement_binding.source_request_sha256 != source.request_sha256
            or self.typed_measurement_binding.target_sha256 != self.target.target_sha256
            or self.typed_measurement_binding.target_binding_sha256 != self.target_binding_sha256
            or self.typed_authoring_freeze.source_request_sha256 != source.request_sha256
            or self.typed_authoring_freeze.base_freeze.target_sha256 != self.target.target_sha256
            or self.typed_authoring_freeze.base_freeze.target_binding_sha256
            != self.target_binding_sha256
        ):
            raise ValueError("quantity-role typed source/target lineage changed")
        if self.typed_measurement_binding.binding_sha256 != self.role_binding.typed_binding_sha256:
            raise ValueError("quantity-role binding names another typed measurement binding")
        if self.source_request_sha256 != self.role_binding.source_request_sha256:
            raise ValueError("quantity-role binding names another source")
        if self.target.target_sha256 != self.role_binding.target_sha256:
            raise ValueError("quantity-role binding names another target")
        if (
            self.typed_authoring_freeze.binding_sha256
            != self.typed_measurement_binding.binding_sha256
        ):
            raise ValueError("quantity-role review freeze and typed measurement binding differ")
        _validate_roles(self.typed_measurement_binding, self.role_binding.roles)
        frozen_claims = tuple(
            sorted(
                n.necessity.claim_id for n in self.typed_authoring_freeze.base_freeze.necessities
            )
        )
        if tuple(sorted(self.claim_ids)) != frozen_claims:
            raise ValueError("quantity-role review claim coverage differs from typed freeze")
        expected_quantity = (
            None if self.quantity_target is None else self.quantity_target.binding_sha256
        )
        if self.quantity_target_sha256 != expected_quantity:
            raise ValueError("quantity-role quantity-target hash changed")
        if self.quantity_target is not None and (
            self.quantity_target.source_request_sha256 != source.request_sha256
            or self.quantity_target.target != self.target
            or self.quantity_target.source_sha256 != source.source_sha256
            or self.quantity_target.citation_catalog_sha256 != source.citation_catalog_sha256
        ):
            raise ValueError("quantity-role quantity-target source/catalog lineage changed")
        review_protocol = (
            REVIEW_PROTOCOL if self.protocol == REVIEW_REQUEST_PROTOCOL else REVIEW_PROTOCOL_V2
        )
        if self.review_schema != _review_schema(review_protocol):
            raise ValueError("quantity-role review schema changed")
        contract = REVIEW_CONTRACT if review_protocol == REVIEW_PROTOCOL else REVIEW_CONTRACT_V2
        if self.review_contract != contract:
            raise ValueError("quantity-role review contract changed")
        native.unique(list(self.claim_ids), "quantity-role review claim")
        native.check_hash(self, "request_sha256")
        return self


def _validate_roles(binding: typed.BindingSet, parsed: tuple[TargetRole, ...]) -> None:
    measurements = {m.measurement_id: m for m in binding.measurements}
    if {r.measurement_id for r in parsed} != set(measurements):
        raise native.Error(
            "quantity_role_coverage", "target quantity roles must cover every typed measurement"
        )
    allowed_by_representation = {
        "completed_integer_years": {"age_at_reference_time"},
        "whole_minutes": {
            "requested_duration",
            "reserved_interval_duration",
            "actual_use_duration",
        },
        "total_persons": {"total_party_size"},
        "integer_count": {"generic_count"},
        "signed_integer": {"other_integer"},
    }
    for role in parsed:
        representation = measurements[role.measurement_id].representation
        if role.target_role not in allowed_by_representation[representation]:
            raise native.Error(
                "quantity_role_binding",
                f"{role.measurement_id} target role is incompatible with {representation}",
            )


def make_binding_set(
    context: typed.Context, roles: list[TargetRole | dict[str, Any]]
) -> BindingSet:
    typed.verify_materialization(context)
    return make_target_binding_set(context.source, context.authoring_request.binding_set, roles)


def make_target_binding_set(
    source: native.Discovery,
    typed_binding: typed.BindingSet,
    roles: list[TargetRole | dict[str, Any]],
) -> BindingSet:
    """Freeze target roles before authoring, without consulting a model response."""
    source = native.Discovery.model_validate(source.model_dump(mode="json"))
    typed_binding = typed.BindingSet.model_validate(typed_binding.model_dump(mode="json"))
    if typed_binding != typed.make_binding_set(source, list(typed_binding.measurements)):
        raise native.Error(
            "quantity_role_binding", "typed binding belongs to another source/target"
        )
    parsed = tuple(r if isinstance(r, TargetRole) else TargetRole.model_validate(r) for r in roles)
    _validate_roles(typed_binding, parsed)
    return native.sealed(
        BindingSet,
        dict(
            protocol=PROTOCOL,
            source_request_sha256=source.request_sha256,
            target_sha256=source.target.target_sha256,
            typed_binding_sha256=typed_binding.binding_sha256,
            roles=[r.model_dump(mode="json") for r in parsed],
        ),
        "binding_sha256",
    )


def _quantity_hash(
    context: typed.Context, quantity_target: quantity.QuantityTarget | None
) -> str | None:
    if quantity_target is None:
        return None
    base = typed.base_context(context)
    quantity.verify_binding(base, quantity_target)
    canonical = {m.measurement_id: m for m in context.authoring_request.binding_set.measurements}
    duration_measurements = [m for m in canonical.values() if m.representation == "whole_minutes"]
    if len(duration_measurements) != 1:
        raise native.Error(
            "quantity_role_binding",
            "scalar quantity transfer requires exactly one canonical duration measurement",
        )
    if quantity_target.unit != duration_measurements[0].canonical_unit:
        raise native.Error(
            "quantity_role_binding",
            "quantity target unit differs from canonical typed duration representation",
        )
    return quantity_target.binding_sha256


def make_review_request(
    context: typed.Context,
    role_binding: BindingSet,
    *,
    quantity_target: quantity.QuantityTarget | None = None,
    review_protocol: ReviewProtocol = REVIEW_PROTOCOL,
) -> ReviewRequest:
    if review_protocol not in {REVIEW_PROTOCOL, REVIEW_PROTOCOL_V2}:
        raise native.Error("quantity_role_review_binding", "unknown role review protocol")
    typed.verify_materialization(context)
    role_binding = BindingSet.model_validate(role_binding.model_dump(mode="json"))
    expected = make_binding_set(context, list(role_binding.roles))
    if role_binding != expected:
        raise native.Error("quantity_role_binding", "quantity-role binding is not exact replay")
    base = typed.base_context(context)
    quantity_hash = _quantity_hash(context, quantity_target)
    claim_ids = tuple(sorted(n.necessity.claim_id for n in base.freeze.necessities))
    return native.sealed(
        ReviewRequest,
        dict(
            protocol=REVIEW_REQUEST_PROTOCOL
            if review_protocol == REVIEW_PROTOCOL
            else REVIEW_REQUEST_PROTOCOL_V2,
            source_request_sha256=context.source.request_sha256,
            typed_context_sha256=typed.context_sha256(context),
            target=context.source.target.model_dump(mode="json"),
            target_binding_sha256=native.digest(context.source.target),
            source_sha256=context.source.source_sha256,
            citation_catalog_sha256=context.source.citation_catalog_sha256,
            policy_text=context.source.policy_text,
            citation_catalog=[q.model_dump(mode="json") for q in context.source.citation_catalog],
            typed_measurement_binding=context.authoring_request.binding_set.model_dump(mode="json"),
            typed_authoring_freeze=context.freeze.model_dump(mode="json"),
            role_binding=role_binding.model_dump(mode="json"),
            claim_ids=list(claim_ids),
            quantity_target=None
            if quantity_target is None
            else quantity_target.model_dump(mode="json"),
            quantity_target_sha256=quantity_hash,
            review_schema=_review_schema(review_protocol),
            review_contract=REVIEW_CONTRACT
            if review_protocol == REVIEW_PROTOCOL
            else REVIEW_CONTRACT_V2,
        ),
        "request_sha256",
    )


def transfer_allowed(
    *,
    source_role: QuantityRole,
    target_role: QuantityRole,
    operator: str,
    relationship: str | None,
) -> bool:
    """Return whether a source bound soundly constrains the target quantity.

    minimum_coverage means chosen reserved duration >= requested duration.  Thus
    an upper bound on the chosen reservation transfers to the request; a lower
    bound does not.  Exact-request equates the two quantities.  Actual-use
    duration never transfers to reservation/request duration by default.
    """
    if "other_integer" in {source_role, target_role}:
        return False
    if source_role == target_role:
        return True
    if "actual_use_duration" in {source_role, target_role}:
        return False
    duration_pair = {source_role, target_role} == {
        "requested_duration",
        "reserved_interval_duration",
    }
    if not duration_pair:
        return False
    if relationship == "exact_request":
        return True
    if relationship != "minimum_coverage":
        return False
    if source_role == "reserved_interval_duration" and target_role == "requested_duration":
        return operator in {"le", "lt"}
    # requested demand <= reserved interval does not let a request-side bound
    # constrain the chosen interval in the reverse direction.
    return False


def parse_review(raw_review: bytes) -> Review | ReviewV2:
    raw = native.v2._strict_object(raw_review, "quantity-role review first response")
    model = ReviewV2 if raw.get("protocol") == REVIEW_PROTOCOL_V2 else Review
    return model.model_validate(raw)


def _review(
    context: typed.Context,
    role_binding: BindingSet,
    raw_review: bytes,
    quantity_target: quantity.QuantityTarget | None,
) -> Review | ReviewV2:
    review = parse_review(raw_review)
    request = make_review_request(
        context, role_binding, quantity_target=quantity_target, review_protocol=review.protocol
    )
    if (
        review.request_sha256 != request.request_sha256
        or review.role_binding_sha256 != role_binding.binding_sha256
    ):
        raise native.Error("quantity_role_review_binding", "quantity-role review belongs elsewhere")
    base = typed.base_context(context)
    claims = {n.necessity.claim_id: n.necessity for n in base.freeze.necessities}
    if {a.claim_id for a in review.assessments} != set(claims):
        raise native.Error(
            "quantity_role_review_coverage", "quantity-role review must cover every primitive claim"
        )
    role_by_measurement = {r.measurement_id: r.target_role for r in role_binding.roles}
    known_quotes = {q.citation_id for q in context.source.citation_catalog}
    for assessment in review.assessments:
        claim = claims[assessment.claim_id]
        if assessment.measurement_id != claim.measurement_id:
            raise native.Error(
                "quantity_role_review_binding", "quantity-role assessment names wrong measurement"
            )
        if assessment.measurement_id not in role_by_measurement:
            raise native.Error(
                "quantity_role_review_binding", "quantity-role assessment lacks target role"
            )
        native.unique(list(assessment.source_quote_ids), "quantity-role assessment source quote")
        native.v2._check_quote_ids(
            assessment.source_quote_ids, known_quotes, "quantity-role assessment"
        )
    return review


def review_blockers(
    context: typed.Context,
    role_binding: BindingSet,
    raw_review: bytes,
    *,
    quantity_target: quantity.QuantityTarget | None = None,
) -> list[str]:
    review = _review(context, role_binding, raw_review, quantity_target)
    base = typed.base_context(context)
    claims = {n.necessity.claim_id: n.necessity for n in base.freeze.necessities}
    target_roles = {r.measurement_id: r.target_role for r in role_binding.roles}
    relationship = None if quantity_target is None else quantity_target.relationship
    blockers: list[str] = []
    for assessment in review.assessments:
        claim = claims[assessment.claim_id]
        target_role = target_roles[claim.measurement_id]
        if not transfer_allowed(
            source_role=assessment.source_role,
            target_role=target_role,
            operator=claim.operator,
            relationship=relationship,
        ):
            blockers.append(
                "quantity_role:"
                + claim.claim_id
                + ":"
                + assessment.source_role
                + "->"
                + target_role
            )
    return blockers
