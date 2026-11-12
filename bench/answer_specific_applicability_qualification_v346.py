"""Atomic source applicability qualification for original-target review V3.4.6.

This candidate-blind successor keeps the V3.3.3 authoring stage count unchanged,
but represents ordinary prerequisites, exception activation predicates and
exception overrides separately.  Code assigns every atomic predicate and every
exception a stable identity after validating one source-only response.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import Field, model_validator

from bench import answer_specific_applicability_qualification_v333 as previous
from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-applicability-qualification-v3.4.6"
FORMAT = "answer-specific-applicability-frame-v3.4.6"
FRAME_FORMAT = "answer-specific-source-applicability-frame-v2"

ClaimLayer = previous.ClaimLayer
AtomicRole = Literal["ordinary_prerequisite", "other_substantive_condition"]

PROMPT = """Read only the complete frozen policy, literal question, literal scenario and
already-bound literal_target. Before any candidate answer exists, qualify the applicability
frame of that exact target. Do not answer the question and do not infer a preferred polarity.

Choose claim_layer: conditional_route for a rule/route under stated antecedents;
present_eligibility for this instance satisfying substantive eligibility requirements;
rule_or_type for a general rule/category rather than an individual completed outcome; and
actual_outcome for an actual approval, payment, decision or other completed/current outcome.
Do not weaken an individual outcome into a general rule or strengthen a conditional route into
present eligibility. Cite the overall layer to both question and policy. Conditional-route
qualification must include source antecedents.
Represent source conditions atomically. One atomic condition must express one independently
assessable predicate. Do not combine an ordinary prerequisite, exception membership, exceptional
time/activity, or a separate override/carry-back in one condition description. If an exception
requires multiple predicates, list each activation predicate separately. List an override only
when the source separately defines one.
Activation predicates within one exception are conjunctive. Do not turn alternative qualifying
categories into an AND requirement. A single independently assessable membership predicate may
refer to the source-defined union of named programmes; keep the distinct training-hours predicate
separate from that membership test.

Return ordinary_conditions for non-exception prerequisites, exceptions for source-defined
exceptional rules, and other_conditions only for substantive conditions that are neither. For
each exception, provide its source definition plus activation_predicates and any
 override_predicates. Generic similarity is not activation evidence: for example, evidence that
someone is learning must not by itself establish membership in a separately named programme.
Each predicate must cite the policy definition and may cite only question/scenario passages that
bear on that exact predicate. The validator assigns all condition, predicate, uncertainty and
exception IDs after the response. Return exactly one AtomicSourceApplicabilityQualification."""


class AtomicSourceCondition(Record):
    description: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)
    context_evidence_ids: tuple[str, ...] = ()


class OrdinarySourceCondition(AtomicSourceCondition):
    role: Literal["ordinary_prerequisite"] = "ordinary_prerequisite"


class SourceExceptionDefinition(Record):
    description: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)
    activation_predicates: tuple[AtomicSourceCondition, ...] = Field(min_length=1)
    override_predicates: tuple[AtomicSourceCondition, ...] = ()

    @model_validator(mode="after")
    def distinct_predicates(self) -> SourceExceptionDefinition:
        descriptions = [item.description for item in self.activation_predicates]
        descriptions += [item.description for item in self.override_predicates]
        if len(descriptions) != len(set(descriptions)):
            raise ValueError("exception predicates must be distinct atomic conditions")
        return self


class AtomicSourceApplicabilityQualification(Record):
    claim_layer: ClaimLayer
    ordinary_conditions: tuple[OrdinarySourceCondition, ...] = ()
    exceptions: tuple[SourceExceptionDefinition, ...] = ()
    other_conditions: tuple[AtomicSourceCondition, ...] = ()
    rationale: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def nonvacuous_route_and_unique_atoms(self) -> AtomicSourceApplicabilityQualification:
        atoms = list(self.ordinary_conditions) + list(self.other_conditions)
        atoms += [p for exc in self.exceptions for p in exc.activation_predicates]
        atoms += [p for exc in self.exceptions for p in exc.override_predicates]
        descriptions = [item.description for item in atoms]
        if len(descriptions) != len(set(descriptions)):
            raise ValueError("applicability predicates must have distinct atomic descriptions")
        if self.claim_layer == "conditional_route" and not atoms:
            raise ValueError("conditional-route qualification requires source antecedents")
        return self


def prepare_applicability_request(
    target_request: dict[str, Any], bound_target: dict[str, Any]
) -> dict[str, Any]:
    reference.verify_target_binding(target_request, bound_target)
    return legacy._seal(
        {
            "protocol": PROTOCOL,
            "stage": "atomic_source_applicability_qualification",
            "prompt": PROMPT,
            "public": copy.deepcopy(target_request["public"]),
            "public_sha256": target_request["public_sha256"],
            "citation_catalog": copy.deepcopy(target_request["citation_catalog"]),
            "citation_catalog_sha256": target_request["citation_catalog_sha256"],
            "source_snapshot_identity": target_request["source_snapshot_identity"],
            "target_request_sha256": target_request["request_sha256"],
            "target_raw_sha256": bound_target["raw_sha256"],
            "target_sha256": bound_target["target_sha256"],
            "literal_target": copy.deepcopy(bound_target["target"]),
            "response_schema": _qualification_schema(target_request["citation_catalog"]),
        }
    )


def _qualification_schema(catalog: list[dict[str, Any]]) -> dict[str, Any]:
    schema: dict[str, Any] = AtomicSourceApplicabilityQualification.model_json_schema()
    policy = [x["citation_id"] for x in catalog if x["source"] == "policy_text"]
    question = [x["citation_id"] for x in catalog if x["source"] == "question"]
    context = [x["citation_id"] for x in catalog if x["source"] in {"question", "scenario"}]
    all_ids = [x["citation_id"] for x in catalog]
    schema["properties"]["evidence_ids"] = {
        "type": "array",
        "minItems": 1,
        "items": {"enum": all_ids},
        "allOf": [{"contains": {"enum": question}}, {"contains": {"enum": policy}}],
    }
    for name in ["AtomicSourceCondition", "OrdinarySourceCondition"]:
        schema["$defs"][name]["properties"]["policy_evidence_ids"] = {
            "type": "array",
            "minItems": 1,
            "items": {"enum": policy},
        }
        schema["$defs"][name]["properties"]["context_evidence_ids"] = {
            "type": "array",
            "items": {"enum": context},
        }
    schema["$defs"]["SourceExceptionDefinition"]["properties"]["policy_evidence_ids"] = {
        "type": "array",
        "minItems": 1,
        "items": {"enum": policy},
    }
    return schema


def verify_applicability_request(request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != PROTOCOL:
        raise ValueError("not a V3.4.6 atomic source-applicability request")
    try:
        if legacy.digest(request["public"]) != request["public_sha256"]:
            raise ValueError("public hash changed")
        if (
            legacy._catalog_identity(request["public"], request["citation_catalog"])
            != request["citation_catalog_sha256"]
        ):
            raise ValueError("citation catalog changed")
        if legacy.digest(request["literal_target"]) != request["target_sha256"]:
            raise ValueError("literal target hash changed")
        if (
            not isinstance(request["source_snapshot_identity"], str)
            or not request["source_snapshot_identity"]
        ):
            raise ValueError("source snapshot missing")
        for key in ["target_request_sha256", "target_raw_sha256", "target_sha256"]:
            h = request[key]
            if (
                not isinstance(h, str)
                or len(h) != 64
                or any(c not in "0123456789abcdef" for c in h)
            ):
                raise ValueError("malformed target binding")
        fields = {
            key: copy.deepcopy(request[key])
            for key in [
                "public",
                "public_sha256",
                "citation_catalog",
                "citation_catalog_sha256",
                "source_snapshot_identity",
                "target_request_sha256",
                "target_raw_sha256",
                "target_sha256",
                "literal_target",
            ]
        }
        expected = legacy._seal(
            {
                **fields,
                "protocol": PROTOCOL,
                "stage": "atomic_source_applicability_qualification",
                "prompt": PROMPT,
                "response_schema": _qualification_schema(request["citation_catalog"]),
            }
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("atomic applicability request is incomplete or foreign") from error
    if expected != request:
        raise ValueError("V3.4.6 applicability request changed")


def _check_atom(request: dict[str, Any], atom: AtomicSourceCondition) -> None:
    catalog = legacy._citation_map(request)
    legacy._check_evidence(catalog, atom.policy_evidence_ids, allowed_sources={"policy_text"})
    legacy._check_evidence(
        catalog, atom.context_evidence_ids, allowed_sources={"question", "scenario"}
    )


def _condition_row(
    *, index: int, atom: AtomicSourceCondition, role: str, exception_id: str | None
) -> dict[str, Any]:
    return {
        "condition_id": f"c{index:03d}",
        "predicate_id": f"p{index:03d}",
        "uncertainty_id": f"a{index:03d}",
        "description": atom.description,
        "role": role,
        "exception_id": exception_id,
        "policy_evidence_ids": list(atom.policy_evidence_ids),
        "context_evidence_ids": list(atom.context_evidence_ids),
    }


def validate_applicability_qualification(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    request: dict[str, Any],
    raw_bytes: bytes,
) -> dict[str, Any]:
    reference.verify_target_binding(target_request, bound_target)
    verify_applicability_request(request)
    if request != prepare_applicability_request(target_request, bound_target):
        raise ValueError("atomic source-applicability request belongs to a different target")
    base = {
        "request_sha256": request["request_sha256"],
        "target_request_sha256": target_request["request_sha256"],
        "target_raw_sha256": bound_target["raw_sha256"],
        "target_sha256": bound_target["target_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "atomic source-applicability response")
        qualification = AtomicSourceApplicabilityQualification.model_validate(value)
        previous._check_layer_evidence(request, qualification.evidence_ids)
        catalog = legacy._citation_map(request)
        for atom in qualification.ordinary_conditions:
            _check_atom(request, atom)
        for atom in qualification.other_conditions:
            _check_atom(request, atom)
        for exc in qualification.exceptions:
            legacy._check_evidence(
                catalog, exc.policy_evidence_ids, allowed_sources={"policy_text"}
            )
            for atom in exc.activation_predicates + exc.override_predicates:
                _check_atom(request, atom)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "atomic_source_applicability_invalid",
            "error": str(error),
        }

    conditions: list[dict[str, Any]] = []
    exceptions: list[dict[str, Any]] = []
    index = 0
    for atom in qualification.ordinary_conditions:
        conditions.append(_condition_row(index=index, atom=atom, role=atom.role, exception_id=None))
        index += 1
    for exc_index, exc in enumerate(qualification.exceptions):
        exception_id = f"e{exc_index:03d}"
        activation_ids: list[str] = []
        override_ids: list[str] = []
        for atom in exc.activation_predicates:
            row = _condition_row(
                index=index, atom=atom, role="exception_activation", exception_id=exception_id
            )
            conditions.append(row)
            activation_ids.append(row["condition_id"])
            index += 1
        for atom in exc.override_predicates:
            row = _condition_row(
                index=index, atom=atom, role="exception_override", exception_id=exception_id
            )
            conditions.append(row)
            override_ids.append(row["condition_id"])
            index += 1
        exceptions.append(
            {
                "exception_id": exception_id,
                "description": exc.description,
                "policy_evidence_ids": list(exc.policy_evidence_ids),
                "activation_condition_ids": activation_ids,
                "override_condition_ids": override_ids,
            }
        )
    for atom in qualification.other_conditions:
        conditions.append(
            _condition_row(
                index=index, atom=atom, role="other_substantive_condition", exception_id=None
            )
        )
        index += 1

    authored = qualification.model_dump(mode="json")
    frame = {
        "format": FRAME_FORMAT,
        "claim_layer": qualification.claim_layer,
        "conditions": conditions,
        "exceptions": exceptions,
        "rationale": qualification.rationale,
        "evidence_ids": list(qualification.evidence_ids),
    }
    return {
        **base,
        "format": FORMAT,
        "status": "valid",
        "operational_reason": None,
        "qualification": authored,
        "qualification_raw_hex": raw_bytes.hex(),
        "frame": frame,
        "frame_sha256": legacy.digest(frame),
        "candidate_answer_seen": False,
        "reference_seen": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def verify_applicability_binding(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    request: dict[str, Any],
    bound: dict[str, Any],
) -> None:
    reference.verify_target_binding(target_request, bound_target)
    verify_applicability_request(request)
    if (
        not isinstance(bound, dict)
        or bound.get("format") != FORMAT
        or bound.get("status") != "valid"
        or bound.get("request_sha256") != request["request_sha256"]
        or bound.get("target_sha256") != bound_target["target_sha256"]
        or bound.get("frame_sha256") != legacy.digest(bound.get("frame"))
    ):
        raise ValueError("atomic source-applicability binding is invalid or foreign")
    try:
        rebuilt = validate_applicability_qualification(
            target_request,
            bound_target,
            request,
            bytes.fromhex(bound["qualification_raw_hex"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("atomic source-applicability payload is invalid") from error
    if rebuilt != bound:
        raise ValueError("atomic source-applicability binding changed")
