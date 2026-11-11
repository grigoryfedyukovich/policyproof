"""Reference-blind local repair for demonstrated answer scope/source defects.

This additive research protocol consumes one ordinary literal answer and its frozen
V3.3.1 audit. It opens a single repair only when that audit reports a concrete
narrowed target field or unsupported included commitment. Mere abstention,
unresolved review, or answer-changing uncertainty does not authorize repair.

Code freezes the literal target, all observations, supported grounds, ground kinds,
ground count, and the complete uncertainty inventory. A repair may rewrite at most
two audit-implicated non-observation grounds and the rationale. A polarity change is
allowed only with a ground edit; otherwise the repairer may withdraw to abstention.
The result is an empirical candidate only, never source certification or publication
authority. No evaluator labels or references enter the repair request.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import Field, model_validator

from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_revalidation_v33 as audit
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-selective-scope-repair-v3.4"
FORMAT = "answer-specific-selective-scope-repair-bundle-v3.4"
PROMPT = """Repair only the concrete source/scope defects listed in this frozen packet.
The code-owned literal_target is exact and immutable. The earlier audit is a fallible
source review, not an evaluator label and not new policy. Use only the complete supplied
policy, literal question, scenario and local citation IDs. You may rewrite only the listed
editable ground IDs and the rationale when rationale_editable is true. Ground kinds,
observed facts, all other grounds, the number/order of grounds and the entire uncertainty
inventory are frozen by code. Do not invent missing facts, policy rules, exceptions or
conditions. Keep genuine missing facts explicit by leaving the frozen uncertainties intact.
You may change YES/NO polarity only when the repaired local derivation supports the exact
unchanged target, and a polarity change must include at least one authorized ground edit.
If the defect cannot be repaired inside this scope, return abstain rather than guessing.
Return one SelectiveRepairResponse schema-root JSON object and nothing else. No labels,
reference answers, metadata, target rewrite or second repair."""


class GroundRepair(Record):
    component_id: str = Field(pattern=r"^g[0-9]{3}$")
    claim: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class SelectiveRepairResponse(Record):
    disposition: Literal["repair", "abstain"]
    answer: Literal["yes", "no"] | None = None
    ground_repairs: tuple[GroundRepair, ...] = Field(default=(), max_length=2)
    decisive_ground_ids: tuple[str, ...] = ()
    rationale: str | None = None
    explanation: str = Field(min_length=1)

    @model_validator(mode="after")
    def shape(self) -> SelectiveRepairResponse:
        legacy._unique(tuple(item.component_id for item in self.ground_repairs), "repair component")
        legacy._unique(self.decisive_ground_ids, "decisive ground")
        if self.disposition == "abstain":
            if (
                self.answer is not None
                or self.ground_repairs
                or self.decisive_ground_ids
                or self.rationale is not None
            ):
                raise ValueError("abstaining selective repair cannot carry candidate edits")
            return self
        if self.answer is None or not self.decisive_ground_ids:
            raise ValueError("binary selective repair needs an answer and decisive grounds")
        if self.rationale is None or not self.rationale.strip():
            raise ValueError("binary selective repair needs an updated rationale")
        return self


def _raw(hex_bytes: str) -> bytes:
    if not isinstance(hex_bytes, str):
        raise ValueError("raw response must have an exact hexadecimal representation")
    result = bytes.fromhex(hex_bytes)
    if result.hex() != hex_bytes:
        raise ValueError("raw response hexadecimal representation is not canonical")
    return result


def _authorization(review_bundle: dict[str, Any], review_result: dict[str, Any]) -> dict[str, Any]:
    request = review_bundle["request"]
    parsed = review_result["review"]
    parent = request["frozen_answer"]

    narrowed = {
        key: copy.deepcopy(value)
        for key, value in parsed["target_coverage"].items()
        if value["status"] == "narrowed"
    }
    unsupported = {
        key: copy.deepcopy(value)
        for key, value in parsed["commitment_fidelity"].items()
        if value["status"] == "unsupported"
    }
    implicated: set[str] = set()
    for value in narrowed.values():
        implicated.update(value["ground_ids"])
    implicated.update(key for key in unsupported if key != "rationale")

    ground_map = {ground["component_id"]: ground for ground in parent["grounds"]}
    unknown = implicated - set(ground_map)
    if unknown:
        raise ValueError("audit repair authorization references an unknown ground")
    editable = sorted(
        ground_id
        for ground_id in implicated
        if ground_map[ground_id]["kind"] != "observed_fact"
        and parsed["commitment_fidelity"][ground_id]["status"] != "supported"
    )
    if len(editable) > 2:
        raise ValueError("selective repair exceeds its two-ground local edit bound")

    rationale_editable = bool(narrowed) or "rationale" in unsupported
    unsupported_editable = sorted(key for key in unsupported if key in editable)
    concrete = bool(narrowed or unsupported)
    if not concrete:
        raise ValueError("selective repair requires a concrete scope/source defect")
    if not editable and not rationale_editable:
        raise ValueError("audit defect has no safe local repair surface")

    return {
        "narrowed_target_fields": narrowed,
        "unsupported_commitments": unsupported,
        "editable_ground_ids": editable,
        "required_ground_repairs": unsupported_editable,
        "rationale_editable": rationale_editable,
    }


def prepare_repair_bundle(
    answer_bundle: dict[str, Any], raw_answer: bytes, raw_audit: bytes
) -> dict[str, Any]:
    """Bind one ordinary answer and one concrete V3.3.1 audit to a local repair."""

    answers.verify_answer_bundle(answer_bundle)
    validated = answers.validate_answer(answer_bundle, raw_answer)
    if validated["status"] != "valid":
        raise ValueError("selective repair requires a valid ordinary answer")
    review_bundle = audit.prepare_review_bundle(
        answer_bundle, raw_answer, protocol=audit.PROTOCOL_V331
    )
    review_result = audit.validate_review(review_bundle, raw_audit)
    if review_result["status"] != "valid":
        raise ValueError("selective repair requires a valid frozen audit")
    authorization = _authorization(review_bundle, review_result)

    source = answer_bundle["request"]
    request = legacy._seal(
        {
            "protocol": PROTOCOL,
            "prompt": PROMPT,
            "public": copy.deepcopy(source["public"]),
            "citation_catalog": copy.deepcopy(source["citation_catalog"]),
            "source_snapshot_identity": source["source_snapshot_identity"],
            "literal_target": copy.deepcopy(source["literal_target"]),
            "answer_request_sha256": source["request_sha256"],
            "answer_raw_sha256": validated["raw_sha256"],
            "audit_request_sha256": review_bundle["request"]["request_sha256"],
            "audit_raw_sha256": review_result["raw_sha256"],
            "frozen_answer": copy.deepcopy(validated["native_parent"]["proposal"]),
            "authorized_findings": authorization,
            "response_schema": SelectiveRepairResponse.model_json_schema(),
        }
    )
    return legacy._seal(
        {
            "format": FORMAT,
            "answer_bundle": copy.deepcopy(answer_bundle),
            "answer_raw_hex": raw_answer.hex(),
            "audit_raw_hex": raw_audit.hex(),
            "request": request,
        }
    )


def verify_repair_bundle(bundle: dict[str, Any]) -> None:
    try:
        if (
            bundle.get("format") != FORMAT
            or prepare_repair_bundle(
                bundle["answer_bundle"],
                _raw(bundle["answer_raw_hex"]),
                _raw(bundle["audit_raw_hex"]),
            )
            != bundle
        ):
            raise ValueError("selective repair reconstruction changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("selective repair bundle binding changed") from error


def _candidate(bundle: dict[str, Any], reply: SelectiveRepairResponse) -> dict[str, Any]:
    request = bundle["request"]
    parent = request["frozen_answer"]
    authorization = request["authorized_findings"]
    editable = set(authorization["editable_ground_ids"])
    repairs = {item.component_id: item for item in reply.ground_repairs}
    if not set(repairs) <= editable:
        raise ValueError("repair edits a ground outside the audit-authorized local scope")
    if not set(authorization["required_ground_repairs"]) <= set(repairs):
        raise ValueError("repair leaves an unsupported editable commitment unchanged")
    ground_map = {ground["component_id"]: ground for ground in parent["grounds"]}
    for ground_id, edit in repairs.items():
        original = ground_map[ground_id]
        if edit.claim == original["claim"] and set(edit.evidence_ids) == set(
            original["evidence_ids"]
        ):
            raise ValueError("repair must change the claim or citation set of each listed ground")
    if reply.rationale != parent["rationale"] and not authorization["rationale_editable"]:
        raise ValueError("repair edits a rationale without an authorized scope defect")
    if authorization["rationale_editable"] and reply.rationale == parent["rationale"]:
        raise ValueError("repair leaves the authorized defective/narrowing rationale unchanged")
    if reply.answer != parent["answer"] and not repairs:
        raise ValueError("polarity change requires a concrete authorized ground edit")

    ground_ids = [ground["component_id"] for ground in parent["grounds"]]
    if not set(reply.decisive_ground_ids) <= set(ground_ids):
        raise ValueError("repair selects an unknown decisive ground")

    grounds: list[dict[str, Any]] = []
    for ground in parent["grounds"]:
        item = {key: copy.deepcopy(value) for key, value in ground.items() if key != "component_id"}
        replacement = repairs.get(ground["component_id"])
        if replacement is not None:
            item["claim"] = replacement.claim
            item["evidence_ids"] = list(replacement.evidence_ids)
        grounds.append(item)

    uncertainties = [
        {key: copy.deepcopy(value) for key, value in item.items() if key != "uncertainty_id"}
        for item in parent["uncertainties"]
    ]
    candidate = {
        "answer": reply.answer,
        "grounds": grounds,
        "decisive_ground_indices": [ground_ids.index(key) for key in reply.decisive_ground_ids],
        "rationale": reply.rationale,
        "uncertainties": uncertainties,
    }
    parsed = answers.LiteralAnswer.model_validate(candidate)

    interpretation = copy.deepcopy(request["literal_target"])
    interpretation["evidence_ids"] = interpretation.pop("question_evidence_ids")
    interpretation.pop("context_evidence_ids")
    native = review.AnswerProposalV3.model_validate(
        {**parsed.model_dump(mode="json"), "interpretation": interpretation}
    )
    review._validate_proposal_semantics(bundle["answer_bundle"]["base_proposal_request"], native)
    return {
        "wire_answer": parsed.model_dump(mode="json"),
        "native_parent": {
            "status": "valid",
            "proposal": review._bound_semantic(native),
        },
    }


def validate_repair(bundle: dict[str, Any], raw_repair: bytes) -> dict[str, Any]:
    """Validate one repair response without dispatching, scoring, or loading references."""

    verify_repair_bundle(bundle)
    base = {
        "request_sha256": bundle["request"]["request_sha256"],
        "answer_raw_sha256": bundle["request"]["answer_raw_sha256"],
        "audit_raw_sha256": bundle["request"]["audit_raw_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_repair),
        "initial_answer": bundle["request"]["frozen_answer"]["answer"],
        "semantic_truth_verified": False,
        "source_review_complete": False,
        "publication_authority": "none",
    }
    try:
        value = legacy._strict_json_object(raw_repair, "selective scope repair")
        reply = SelectiveRepairResponse.model_validate(value)
        if reply.disposition == "abstain":
            return {
                **base,
                "status": "valid",
                "repair_status": "valid_abstention",
                "final_answer": "abstain",
                "candidate": None,
                "explanation": reply.explanation,
            }
        candidate = _candidate(bundle, reply)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "repair_status": "invalid",
            "final_answer": base["initial_answer"],
            "candidate": None,
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "repair_status": "valid_candidate",
        "final_answer": candidate["native_parent"]["proposal"]["answer"],
        "candidate": candidate,
        "explanation": reply.explanation,
    }


def compare_repairs(
    baseline: dict[str, str], repaired: dict[str, dict[str, Any]], references: dict[str, str]
) -> dict[str, Any]:
    """Evaluator-only transition accounting for a predeclared binary reference cohort."""

    if baseline.keys() != repaired.keys() or baseline.keys() != references.keys():
        raise ValueError("baseline, repair results and references need identical case denominators")
    if any(value not in {"yes", "no", "abstain"} for value in baseline.values()):
        raise ValueError("baseline answers must be yes/no/abstain")
    if any(value not in {"yes", "no"} for value in references.values()):
        raise ValueError("repair comparison requires explicit binary references")

    transitions: dict[str, list[str]] = {
        key: []
        for key in (
            "correct_recovery",
            "new_wrong_binary",
            "correct_loss",
            "binary_to_abstain",
            "abstain_to_binary",
            "unchanged",
            "operational_failure",
        )
    }
    outcomes: dict[str, dict[str, str]] = {}
    for case_id, initial in baseline.items():
        row = repaired[case_id]
        if row.get("status") != "valid":
            transitions["operational_failure"].append(case_id)
            final = initial
        else:
            final = row["final_answer"]
        if final not in {"yes", "no", "abstain"}:
            raise ValueError("repair result has a foreign final answer")
        gold = references[case_id]
        before = "abstain" if initial == "abstain" else "correct" if initial == gold else "wrong"
        after = "abstain" if final == "abstain" else "correct" if final == gold else "wrong"
        outcomes[case_id] = {"before": before, "after": after, "final_answer": final}
        if before != "correct" and after == "correct":
            transitions["correct_recovery"].append(case_id)
        if before != "wrong" and after == "wrong":
            transitions["new_wrong_binary"].append(case_id)
        if before == "correct" and after != "correct":
            transitions["correct_loss"].append(case_id)
        if initial in {"yes", "no"} and final == "abstain":
            transitions["binary_to_abstain"].append(case_id)
        if initial == "abstain" and final in {"yes", "no"}:
            transitions["abstain_to_binary"].append(case_id)
        if initial == final:
            transitions["unchanged"].append(case_id)
    return {"cases": len(references), "transitions": transitions, "outcomes": outcomes}
