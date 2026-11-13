"""Code-owned target layer and source-qualified temporal anchor (V3.5.0).

The frozen literal target remains byte-identical.  This stage adds a separate
candidate-blind contract that derives applicability layer from ``answer_mode``
and asks only for a bounded temporal-basis classification.  The model cannot
rewrite the target or choose its applicability layer.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import Field

from bench import answer_specific_original_target_v343 as scheduling
from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-target-anchor-v3.5.0"
FORMAT = "answer-specific-target-anchor-binding-v3.5.0"
TemporalBasis = Literal[
    "attended_or_completed_hours",
    "cancelled_scheduled_hours",
    "unspecified_temporal_basis",
]

PROMPT = """Read only the frozen literal target and its cited question/scenario context.
Do not answer the policy question and do not rewrite, narrow or strengthen the target.
Classify only the temporal basis of the exact target:
- attended_or_completed_hours: the target expressly concerns time actually attended,
  completed, worked or otherwise elapsed/performed;
- cancelled_scheduled_hours: the target expressly concerns scheduled time that was
  cancelled, cut short before occurring, or otherwise not attended/completed;
- unspecified_temporal_basis: the exact target does not distinguish those two bases.
Preserve genuine temporal underspecification as unspecified_temporal_basis.  The
applicability claim layer is code-owned from answer_mode and is not yours to choose.
Return exactly one TargetTemporalQualification JSON object."""


class TargetTemporalQualification(Record):
    temporal_basis: TemporalBasis
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


def _derived_claim_layer(bound_target: dict[str, Any]) -> str:
    try:
        return scheduling._claim_layer_for_mode(bound_target["target"]["answer_mode"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(
            "literal target has no supported code-owned applicability layer"
        ) from error


def _response_schema(catalog: list[dict[str, Any]]) -> dict[str, Any]:
    schema: dict[str, Any] = TargetTemporalQualification.model_json_schema()
    context = [row["citation_id"] for row in catalog if row["source"] in {"question", "scenario"}]
    question = [row["citation_id"] for row in catalog if row["source"] == "question"]
    schema["properties"]["evidence_ids"] = {
        "type": "array",
        "minItems": 1,
        "items": {"enum": context},
        "allOf": [{"contains": {"enum": question}, "minContains": 1}],
    }
    return schema


def prepare_target_contract_request(
    target_request: dict[str, Any], bound_target: dict[str, Any]
) -> dict[str, Any]:
    reference.verify_target_binding(target_request, bound_target)
    claim_layer = _derived_claim_layer(bound_target)
    target = bound_target["target"]
    return legacy._seal(
        {
            "protocol": PROTOCOL,
            "stage": "target_time_layer_anchor",
            "prompt": PROMPT,
            "public": copy.deepcopy(target_request["public"]),
            "citation_catalog": copy.deepcopy(target_request["citation_catalog"]),
            "source_snapshot_identity": target_request["source_snapshot_identity"],
            "target_request_sha256": target_request["request_sha256"],
            "target_raw_sha256": bound_target["raw_sha256"],
            "target_sha256": bound_target["target_sha256"],
            "literal_target": copy.deepcopy(target),
            "target_time_text": target["time"],
            "target_answer_mode": target["answer_mode"],
            "code_owned_claim_layer": claim_layer,
            "response_schema": _response_schema(target_request["citation_catalog"]),
        }
    )


def verify_target_contract_request(
    target_request: dict[str, Any], bound_target: dict[str, Any], request: dict[str, Any]
) -> None:
    if not isinstance(request, dict) or request.get("protocol") != PROTOCOL:
        raise ValueError("not a V3.5.0 target-anchor request")
    expected = prepare_target_contract_request(target_request, bound_target)
    if expected != request:
        raise ValueError("V3.5.0 target-anchor request changed")


def validate_target_contract(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    request: dict[str, Any],
    raw_bytes: bytes,
) -> dict[str, Any]:
    verify_target_contract_request(target_request, bound_target, request)
    base = {
        "format": FORMAT,
        "request_sha256": request["request_sha256"],
        "target_sha256": bound_target["target_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "V3.5.0 target temporal response")
        qualification = TargetTemporalQualification.model_validate(value)
        catalog = legacy._citation_map(request)
        legacy._check_evidence(
            catalog,
            qualification.evidence_ids,
            allowed_sources={"question", "scenario"},
        )
        if not any(catalog[cid]["source"] == "question" for cid in qualification.evidence_ids):
            raise ValueError("target temporal anchor requires question evidence")
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v350_target_anchor_invalid",
            "error": str(error),
        }

    anchor = {
        "format": "answer-specific-target-contract-v3.5.0",
        "target_sha256": bound_target["target_sha256"],
        "answer_mode": bound_target["target"]["answer_mode"],
        "claim_layer": _derived_claim_layer(bound_target),
        "target_time_text": bound_target["target"]["time"],
        "temporal_basis": qualification.temporal_basis,
        "temporal_reason": qualification.reason,
        "temporal_evidence_ids": list(qualification.evidence_ids),
        "layer_derivation": "answer_mode_code_owned",
        "target_rewritten": False,
    }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "qualification": qualification.model_dump(mode="json"),
        "qualification_raw_hex": raw_bytes.hex(),
        "anchor": anchor,
        "anchor_sha256": legacy.digest(anchor),
        "candidate_answer_seen": False,
        "reference_seen": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def verify_target_contract_binding(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    request: dict[str, Any],
    binding: dict[str, Any],
) -> None:
    verify_target_contract_request(target_request, bound_target, request)
    if (
        not isinstance(binding, dict)
        or binding.get("format") != FORMAT
        or binding.get("status") != "valid"
        or binding.get("request_sha256") != request["request_sha256"]
        or binding.get("target_sha256") != bound_target["target_sha256"]
        or binding.get("anchor_sha256") != legacy.digest(binding.get("anchor"))
    ):
        raise ValueError("V3.5.0 target anchor is invalid or foreign")
    try:
        rebuilt = validate_target_contract(
            target_request,
            bound_target,
            request,
            bytes.fromhex(binding["qualification_raw_hex"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("V3.5.0 target anchor payload is invalid") from error
    if rebuilt != binding:
        raise ValueError("V3.5.0 target anchor binding changed")
