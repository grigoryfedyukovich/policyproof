"""Target-anchored atomic source applicability qualification (V3.5.0).

The source author no longer chooses ``claim_layer``.  Code derives it from the
frozen target's answer mode, while a separately frozen target contract carries
the exact temporal basis into source authoring.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import Field, model_validator

from bench import answer_specific_applicability_qualification_v346 as atomic
from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as legacy
from bench import answer_specific_target_contract_v350 as target_contract
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-applicability-qualification-v3.5.0"
FORMAT = "answer-specific-applicability-frame-v3.5.0"
FRAME_FORMAT = "answer-specific-source-applicability-frame-v3"

AtomicSourceCondition = atomic.AtomicSourceCondition
OrdinarySourceCondition = atomic.OrdinarySourceCondition
SourceExceptionDefinition = atomic.SourceExceptionDefinition

PROMPT = """Read only the complete frozen policy, literal question/scenario, literal_target,
and the code-owned target_contract. Before any candidate answer exists, qualify source
applicability for that exact target. Do not answer the question or choose a claim layer.
The claim_layer is fixed by code from answer_mode. The target temporal basis is also frozen:
do not reinterpret attended/completed time as cancelled scheduled time, do not reinterpret
cancelled scheduled time as attended/completed time, and preserve an unspecified temporal
basis as unspecified rather than narrowing it.

Represent source conditions atomically. One condition is one independently assessable
predicate. Keep ordinary prerequisites, exception activators and exception overrides
separate. Activation predicates within one exception are conjunctive. List an override only
when the source separately defines one. Generic similarity is not activation evidence.
Source-defined alternatives must remain alternatives: membership in any of several qualifying
programmes can be one union-category predicate, separate from the training-hours predicate.
Do not accidentally require membership in every alternative programme at once.
Cite each predicate to its policy definition and only question/scenario passages bearing on
that exact predicate. Return exactly one AnchoredAtomicSourceApplicabilityQualification."""


class AnchoredAtomicSourceApplicabilityQualification(Record):
    ordinary_conditions: tuple[OrdinarySourceCondition, ...] = ()
    exceptions: tuple[SourceExceptionDefinition, ...] = ()
    other_conditions: tuple[AtomicSourceCondition, ...] = ()
    rationale: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_atoms(self) -> AnchoredAtomicSourceApplicabilityQualification:
        atoms = list(self.ordinary_conditions) + list(self.other_conditions)
        atoms += [p for exc in self.exceptions for p in exc.activation_predicates]
        atoms += [p for exc in self.exceptions for p in exc.override_predicates]
        descriptions = [item.description for item in atoms]
        if len(descriptions) != len(set(descriptions)):
            raise ValueError("applicability predicates must have distinct atomic descriptions")
        return self


def _qualification_schema(catalog: list[dict[str, Any]]) -> dict[str, Any]:
    schema: dict[str, Any] = AnchoredAtomicSourceApplicabilityQualification.model_json_schema()
    policy = [x["citation_id"] for x in catalog if x["source"] == "policy_text"]
    question = [x["citation_id"] for x in catalog if x["source"] == "question"]
    context = [x["citation_id"] for x in catalog if x["source"] in {"question", "scenario"}]
    all_ids = [x["citation_id"] for x in catalog]
    schema["properties"]["evidence_ids"] = {
        "type": "array",
        "minItems": 1,
        "items": {"enum": all_ids},
        "allOf": [
            {"contains": {"enum": question}, "minContains": 1},
            {"contains": {"enum": policy}, "minContains": 1},
        ],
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


def prepare_applicability_request(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    anchor_request: dict[str, Any],
    anchor_binding: dict[str, Any],
) -> dict[str, Any]:
    reference.verify_target_binding(target_request, bound_target)
    target_contract.verify_target_contract_binding(
        target_request, bound_target, anchor_request, anchor_binding
    )
    anchor = anchor_binding["anchor"]
    return legacy._seal(
        {
            "protocol": PROTOCOL,
            "stage": "anchored_atomic_source_applicability_qualification",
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
            "target_contract_request_sha256": anchor_request["request_sha256"],
            "target_contract_sha256": anchor_binding["anchor_sha256"],
            "target_contract": copy.deepcopy(anchor),
            "response_schema": _qualification_schema(target_request["citation_catalog"]),
        }
    )


def verify_applicability_request(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    anchor_request: dict[str, Any],
    anchor_binding: dict[str, Any],
    request: dict[str, Any],
) -> None:
    if not isinstance(request, dict) or request.get("protocol") != PROTOCOL:
        raise ValueError("not a V3.5.0 anchored source-applicability request")
    expected = prepare_applicability_request(
        target_request, bound_target, anchor_request, anchor_binding
    )
    if expected != request:
        raise ValueError("V3.5.0 source-applicability request changed")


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
    anchor_request: dict[str, Any],
    anchor_binding: dict[str, Any],
    request: dict[str, Any],
    raw_bytes: bytes,
) -> dict[str, Any]:
    verify_applicability_request(
        target_request, bound_target, anchor_request, anchor_binding, request
    )
    base = {
        "request_sha256": request["request_sha256"],
        "target_request_sha256": target_request["request_sha256"],
        "target_raw_sha256": bound_target["raw_sha256"],
        "target_sha256": bound_target["target_sha256"],
        "target_contract_sha256": anchor_binding["anchor_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
    }
    try:
        value = legacy._strict_json_object(
            raw_bytes, "V3.5.0 anchored source-applicability response"
        )
        qualification = AnchoredAtomicSourceApplicabilityQualification.model_validate(value)
        catalog = legacy._citation_map(request)
        legacy._check_evidence(
            catalog,
            qualification.evidence_ids,
            allowed_sources={"policy_text", "question", "scenario"},
        )
        if not any(catalog[cid]["source"] == "policy_text" for cid in qualification.evidence_ids):
            raise ValueError("anchored applicability requires policy evidence")
        if not any(catalog[cid]["source"] == "question" for cid in qualification.evidence_ids):
            raise ValueError("anchored applicability requires question evidence")
        for atom in qualification.ordinary_conditions + qualification.other_conditions:
            _check_atom(request, atom)
        for exc in qualification.exceptions:
            legacy._check_evidence(
                catalog, exc.policy_evidence_ids, allowed_sources={"policy_text"}
            )
            for atom in exc.activation_predicates + exc.override_predicates:
                _check_atom(request, atom)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v350_source_applicability_invalid",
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

    anchor = anchor_binding["anchor"]
    frame = {
        "format": FRAME_FORMAT,
        "claim_layer": anchor["claim_layer"],
        "claim_layer_derivation": "target_answer_mode_code_owned",
        "answer_mode": anchor["answer_mode"],
        "target_time_text": anchor["target_time_text"],
        "temporal_basis": anchor["temporal_basis"],
        "target_contract_sha256": anchor_binding["anchor_sha256"],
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
        "qualification": qualification.model_dump(mode="json"),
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
    anchor_request: dict[str, Any],
    anchor_binding: dict[str, Any],
    request: dict[str, Any],
    binding: dict[str, Any],
) -> None:
    verify_applicability_request(
        target_request, bound_target, anchor_request, anchor_binding, request
    )
    if (
        not isinstance(binding, dict)
        or binding.get("format") != FORMAT
        or binding.get("status") != "valid"
        or binding.get("request_sha256") != request["request_sha256"]
        or binding.get("target_contract_sha256") != anchor_binding["anchor_sha256"]
        or binding.get("frame_sha256") != legacy.digest(binding.get("frame"))
    ):
        raise ValueError("V3.5.0 source-applicability binding is invalid or foreign")
    try:
        rebuilt = validate_applicability_qualification(
            target_request,
            bound_target,
            anchor_request,
            anchor_binding,
            request,
            bytes.fromhex(binding["qualification_raw_hex"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("V3.5.0 source-applicability payload is invalid") from error
    if rebuilt != binding:
        raise ValueError("V3.5.0 source-applicability binding changed")
