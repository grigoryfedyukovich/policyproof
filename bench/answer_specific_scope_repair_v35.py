"""Reference-blind successor to V3.4 selective scope/source repair.

V3.5 leaves the frozen V3.4 protocol untouched.  It narrows repair authorization so a
review cannot open a model call merely by alleging target narrowing while all implicated
commitments remain supported.  It also makes binary repair and withdrawal disjoint wire
shapes.  A withdrawal is only a recommendation here; prediction selection is a separate
operator.

No evaluator labels or references enter authorization, repair requests, or validation.
Structural validation is not semantic certification.
"""

from __future__ import annotations

import copy
import json
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, model_validator

from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_revalidation_v33 as audit
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-selective-scope-repair-v3.5"
FORMAT = "answer-specific-selective-scope-repair-bundle-v3.5"
PROMPT = """Repair only the concrete source/scope defect authorized in this frozen packet.
The code-owned literal_target, complete question/context, observations, supported grounds,
ground kinds/order/count, and uncertainty inventory are immutable.  A target-narrowing
finding that cites supported grounds only is a review concern, not permission to rewrite
those commitments.  Distinguish a rule or accepted document/type from a claim that a
particular completed presentation satisfies every condition: repair the proposition the
parent actually committed to, not a stronger hypothetical proposition.  Rewrite only the
listed editable ground IDs and the rationale only when rationale_editable is true.  Do not
invent missing facts, rules, exceptions, conditions, completed processes, or certification.
A YES/NO polarity change requires at least one authorized non-identity ground edit.  If no
bounded binary correction is supportable, return the abstain alternative.  That alternative
is a withdrawal recommendation only; downstream selection separately decides whether the
empirical parent changes.  Return exactly one JSON object matching one branch of the supplied
discriminated schema, with no labels, reference answers, metadata, target rewrite, adapters,
or second repair."""


class GroundRepair(Record):
    component_id: str = Field(pattern=r"^g[0-9]{3}$")
    claim: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class BinaryRepairResponse(Record):
    disposition: Literal["repair"]
    answer: Literal["yes", "no"]
    ground_repairs: tuple[GroundRepair, ...] = Field(default=(), max_length=2)
    decisive_ground_ids: tuple[str, ...] = Field(min_length=1)
    rationale: str = Field(min_length=1)
    explanation: str = Field(min_length=1)

    @model_validator(mode="after")
    def unique_ids(self) -> BinaryRepairResponse:
        legacy._unique(tuple(item.component_id for item in self.ground_repairs), "repair component")
        legacy._unique(self.decisive_ground_ids, "decisive ground")
        return self


class WithdrawalResponse(Record):
    disposition: Literal["abstain"]
    explanation: str = Field(min_length=1)


SelectiveRepairResponse = Annotated[
    BinaryRepairResponse | WithdrawalResponse,
    Field(discriminator="disposition"),
]
_RESPONSE: TypeAdapter[BinaryRepairResponse | WithdrawalResponse] = TypeAdapter(
    SelectiveRepairResponse
)


def _raw(hex_bytes: str) -> bytes:
    if not isinstance(hex_bytes, str):
        raise ValueError("raw response must have an exact hexadecimal representation")
    result = bytes.fromhex(hex_bytes)
    if result.hex() != hex_bytes:
        raise ValueError("raw response hexadecimal representation is not canonical")
    return result


def _review_context(
    answer_bundle: dict[str, Any], raw_answer: bytes, raw_audit: bytes
) -> tuple[dict[str, Any], dict[str, Any]]:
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
    return review_bundle, review_result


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

    unsupported_editable = sorted(key for key in unsupported if key in editable)
    rationale_unsupported = "rationale" in unsupported
    rationale_editable = rationale_unsupported or bool(narrowed and editable)
    repair_authorized = bool(editable or rationale_unsupported)

    if repair_authorized:
        authorization_reason = (
            "unsupported_rationale"
            if rationale_unsupported and not editable
            else "editable_derivation_defect"
        )
    elif narrowed and not unsupported:
        authorization_reason = "narrowing_only_with_supported_commitments"
    elif unsupported:
        authorization_reason = "defect_has_no_mutable_local_surface"
    else:
        authorization_reason = "no_concrete_scope_or_source_defect"

    return {
        "repair_authorized": repair_authorized,
        "authorization_reason": authorization_reason,
        "narrowed_target_fields": narrowed,
        "unsupported_commitments": unsupported,
        "editable_ground_ids": editable,
        "required_ground_repairs": unsupported_editable,
        "rationale_editable": rationale_editable,
        "review_concern_only": bool(narrowed) and not repair_authorized,
    }


def assess_repair_authorization(
    answer_bundle: dict[str, Any], raw_answer: bytes, raw_audit: bytes
) -> dict[str, Any]:
    """Return the reference-blind authorization decision without preparing a dispatch."""

    review_bundle, review_result = _review_context(answer_bundle, raw_answer, raw_audit)
    result = _authorization(review_bundle, review_result)
    return {
        **result,
        "answer_request_sha256": answer_bundle["request"]["request_sha256"],
        "answer_raw_sha256": review_bundle["request"]["answer_raw_sha256"],
        "audit_request_sha256": review_bundle["request"]["request_sha256"],
        "audit_raw_sha256": review_result["raw_sha256"],
    }


def prepare_repair_bundle(
    answer_bundle: dict[str, Any], raw_answer: bytes, raw_audit: bytes
) -> dict[str, Any]:
    """Bind one authorized V3.5 repair while leaving V3.4 reconstruction unchanged."""

    review_bundle, review_result = _review_context(answer_bundle, raw_answer, raw_audit)
    authorization = _authorization(review_bundle, review_result)
    if not authorization["repair_authorized"]:
        raise ValueError(
            "selective repair is not authorized: " + authorization["authorization_reason"]
        )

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
            "answer_raw_sha256": review_bundle["request"]["answer_raw_sha256"],
            "audit_request_sha256": review_bundle["request"]["request_sha256"],
            "audit_raw_sha256": review_result["raw_sha256"],
            "frozen_answer": copy.deepcopy(review_bundle["request"]["frozen_answer"]),
            "authorized_findings": authorization,
            "response_schema": _RESPONSE.json_schema(),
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


def _candidate(bundle: dict[str, Any], reply: BinaryRepairResponse) -> dict[str, Any]:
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

    rationale_changed = reply.rationale != parent["rationale"]
    if rationale_changed and not authorization["rationale_editable"]:
        raise ValueError("repair edits a rationale without an authorized scope defect")
    if "rationale" in authorization["unsupported_commitments"] and not rationale_changed:
        raise ValueError("repair leaves an unsupported rationale unchanged")
    if not repairs and not rationale_changed:
        raise ValueError("repair must make an authorized non-identity content change")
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
    parsed = answers.LiteralAnswer.model_validate(
        {
            "answer": reply.answer,
            "grounds": grounds,
            "decisive_ground_indices": [ground_ids.index(key) for key in reply.decisive_ground_ids],
            "rationale": reply.rationale,
            "uncertainties": uncertainties,
        }
    )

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
    """Validate one proposal; do not select or score a prediction here."""

    verify_repair_bundle(bundle)
    base = {
        "request_sha256": bundle["request"]["request_sha256"],
        "answer_raw_sha256": bundle["request"]["answer_raw_sha256"],
        "audit_raw_sha256": bundle["request"]["audit_raw_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_repair),
        "ordinary_prediction": bundle["request"]["frozen_answer"]["answer"],
        "semantic_truth_verified": False,
        "source_review_complete": False,
        "publication_authority": "none",
    }
    try:
        value = legacy._strict_json_object(raw_repair, "selective scope repair")
        reply = _RESPONSE.validate_python(value)
        if isinstance(reply, WithdrawalResponse):
            return {
                **base,
                "status": "valid",
                "repair_status": "valid_withdrawal_recommendation",
                "proposal_kind": "withdrawal",
                "proposed_answer": None,
                "withdrawal_recommended": True,
                "candidate": None,
                "explanation": reply.explanation,
            }
        candidate = _candidate(bundle, reply)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "repair_status": "invalid",
            "proposal_kind": "operational_failure",
            "proposed_answer": None,
            "withdrawal_recommended": False,
            "candidate": None,
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "repair_status": "valid_candidate",
        "proposal_kind": "binary_repair",
        "proposed_answer": candidate["native_parent"]["proposal"]["answer"],
        "withdrawal_recommended": False,
        "candidate": candidate,
        "explanation": reply.explanation,
    }


CANDIDATE_REVIEW_FORMAT = "answer-specific-selective-scope-repair-review-bundle-v3.5"


def _wire_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def prepare_candidate_review_bundle(
    repair_bundle: dict[str, Any], raw_repair: bytes
) -> dict[str, Any]:
    """Freeze an independent V3.3.1 review request for one binary repair candidate."""

    verify_repair_bundle(repair_bundle)
    repair_result = validate_repair(repair_bundle, raw_repair)
    if repair_result["status"] != "valid" or repair_result["proposal_kind"] != "binary_repair":
        raise ValueError("independent review requires one valid binary repair candidate")
    candidate_raw = _wire_bytes(repair_result["candidate"]["wire_answer"])
    review_bundle = audit.prepare_review_bundle(
        repair_bundle["answer_bundle"], candidate_raw, protocol=audit.PROTOCOL_V331
    )
    request = review_bundle["request"]
    if (
        request["literal_target"] != repair_bundle["request"]["literal_target"]
        or request["source_snapshot_identity"]
        != repair_bundle["request"]["source_snapshot_identity"]
    ):
        raise ValueError("binary repair review changed target or source snapshot")
    return legacy._seal(
        {
            "format": CANDIDATE_REVIEW_FORMAT,
            "repair_bundle": copy.deepcopy(repair_bundle),
            "repair_raw_hex": raw_repair.hex(),
            "repair_raw_sha256": repair_result["raw_sha256"],
            "candidate_answer_raw_hex": candidate_raw.hex(),
            "review_bundle": review_bundle,
            "request": copy.deepcopy(request),
        }
    )


def verify_candidate_review_bundle(bundle: dict[str, Any]) -> None:
    try:
        if (
            bundle.get("format") != CANDIDATE_REVIEW_FORMAT
            or prepare_candidate_review_bundle(
                bundle["repair_bundle"], _raw(bundle["repair_raw_hex"])
            )
            != bundle
        ):
            raise ValueError("binary repair review reconstruction changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("binary repair review lineage changed") from error


def validate_candidate_review(bundle: dict[str, Any], raw_review: bytes) -> dict[str, Any]:
    verify_candidate_review_bundle(bundle)
    result = audit.validate_review(bundle["review_bundle"], raw_review)
    return {
        **result,
        "repair_request_sha256": bundle["repair_bundle"]["request"]["request_sha256"],
        "repair_raw_sha256": bundle["repair_raw_sha256"],
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def _source_qualification(
    review_result: dict[str, Any], authorization: dict[str, Any]
) -> dict[str, Any]:
    assessment = review_result["assessment"]
    return {
        "initial_audit_status": review_result["status"],
        "initial_action": assessment["action"],
        "initial_source_review_complete": assessment["source_review_complete"],
        "reported_defective_commitments": copy.deepcopy(
            assessment["reported_defective_commitments"]
        ),
        "unresolved_commitments": copy.deepcopy(assessment["unresolved_commitments"]),
        "narrowed_target_fields": copy.deepcopy(assessment["narrowed_target_fields"]),
        "repair_authorization": copy.deepcopy(authorization),
        "candidate_review_status": "not_applicable",
        "candidate_source_review_complete": False,
    }


def _selection_base(
    initial: str,
    review_result: dict[str, Any],
    authorization: dict[str, Any],
) -> dict[str, Any]:
    return {
        "initial_prediction": initial,
        "proposed_repair": None,
        "source_qualification": _source_qualification(review_result, authorization),
        "withdrawal": {"recommended": False, "applied": False},
        "selected_prediction": initial,
        "selection_disposition": "default_retention",
        "selection_reason": "no_replacement_selected",
        "repair_opportunity": authorization["repair_authorized"],
        "actual_replacement": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def select_prediction(
    answer_bundle: dict[str, Any],
    raw_answer: bytes,
    raw_audit: bytes,
    *,
    raw_repair: bytes | None = None,
    candidate_review_bundle: dict[str, Any] | None = None,
    raw_candidate_review: bytes | None = None,
    apply_withdrawal: bool = False,
) -> dict[str, Any]:
    """Select separately from review and repair; default is to retain the empirical parent.

    A withdrawal response is recommendation-only unless ``apply_withdrawal`` is explicitly
    enabled and the frozen source audit identifies an unsupported included commitment.  A
    binary repair never replaces the parent without its separately frozen, valid independent
    review. Review concerns remain qualification metadata rather than an empirical-answer veto.
    """

    review_bundle, review_result = _review_context(answer_bundle, raw_answer, raw_audit)
    authorization = _authorization(review_bundle, review_result)
    initial = review_bundle["request"]["frozen_answer"]["answer"]
    result = _selection_base(initial, review_result, authorization)

    if (candidate_review_bundle is None) != (raw_candidate_review is None):
        raise ValueError("binary repair review bundle and raw response must be supplied together")

    if not authorization["repair_authorized"]:
        if raw_repair is not None or candidate_review_bundle is not None:
            raise ValueError("unauthorized repair material cannot enter prediction selection")
        result["selection_reason"] = authorization["authorization_reason"]
        return result

    if raw_repair is None:
        if candidate_review_bundle is not None:
            raise ValueError("candidate review cannot exist without a repair response")
        result["selection_reason"] = "authorized_repair_not_attempted"
        return result

    repair_bundle = prepare_repair_bundle(answer_bundle, raw_answer, raw_audit)
    repair_result = validate_repair(repair_bundle, raw_repair)
    result["proposed_repair"] = {
        "status": repair_result["status"],
        "kind": repair_result["proposal_kind"],
        "proposed_answer": repair_result["proposed_answer"],
        "withdrawal_recommended": repair_result["withdrawal_recommended"],
        "raw_sha256": repair_result["raw_sha256"],
    }

    if repair_result["status"] != "valid":
        result["selection_disposition"] = "operational_failure"
        result["selection_reason"] = "repair_invalid"
        return result

    if repair_result["proposal_kind"] == "withdrawal":
        result["withdrawal"]["recommended"] = True
        unsupported = authorization["unsupported_commitments"]
        if apply_withdrawal and unsupported:
            result["selected_prediction"] = "abstain"
            result["withdrawal"]["applied"] = True
            result["selection_disposition"] = "actual_replacement"
            result["selection_reason"] = "explicit_unsupported_commitment_withdrawal_policy"
            result["actual_replacement"] = initial != "abstain"
        else:
            result["selection_disposition"] = "recommendation_only_withdrawal"
            result["selection_reason"] = (
                "withdrawal_policy_disabled"
                if not apply_withdrawal
                else "withdrawal_lacks_explicit_unsupported_commitment"
            )
        return result

    if candidate_review_bundle is None:
        result["selection_reason"] = "binary_repair_pending_independent_review"
        return result

    assert raw_candidate_review is not None
    expected_review_bundle = prepare_candidate_review_bundle(repair_bundle, raw_repair)
    if candidate_review_bundle != expected_review_bundle:
        raise ValueError("binary repair review belongs to a different candidate")
    candidate_review = validate_candidate_review(candidate_review_bundle, raw_candidate_review)
    source = result["source_qualification"]
    source["candidate_review_status"] = candidate_review["status"]
    if candidate_review["status"] != "valid":
        result["selection_disposition"] = "operational_failure"
        result["selection_reason"] = "binary_repair_review_invalid"
        return result

    source["candidate_source_review_complete"] = candidate_review["assessment"][
        "source_review_complete"
    ]
    source["candidate_action"] = candidate_review["assessment"]["action"]
    result["selected_prediction"] = repair_result["proposed_answer"]
    result["selection_disposition"] = "actual_replacement"
    result["selection_reason"] = "independently_reviewed_binary_repair"
    result["actual_replacement"] = repair_result["proposed_answer"] != initial
    return result


def compare_selections(
    initial: dict[str, dict[str, Any]],
    selected: dict[str, dict[str, Any]],
    references: dict[str, str],
) -> dict[str, Any]:
    """Evaluator-only same-denominator metrics for the explicit selection operator."""

    if initial.keys() != selected.keys() or initial.keys() != references.keys():
        raise ValueError("initial, selected and reference rows need identical denominators")
    if any(value not in {"yes", "no"} for value in references.values()):
        raise ValueError("selection comparison requires explicit yes/no references")

    def initial_outcome(row: dict[str, Any], gold: str) -> tuple[str, str | None]:
        if row.get("prediction_status") != "valid":
            if row.get("prediction") is not None:
                raise ValueError("initial operational row cannot carry a prediction")
            return "operational", None
        prediction = row.get("prediction")
        if prediction not in {"yes", "no", "abstain"}:
            raise ValueError("valid initial row has a foreign prediction")
        if prediction == "abstain":
            return "abstain", prediction
        return ("correct" if prediction == gold else "wrong"), prediction

    def selected_outcome(
        initial_result: str, row: dict[str, Any], gold: str
    ) -> tuple[str, str | None]:
        if initial_result == "operational":
            if row.get("selected_prediction") is not None:
                raise ValueError(
                    "selection cannot fabricate an answer from initial operational loss"
                )
            return "operational", None
        prediction = row.get("selected_prediction")
        if prediction not in {"yes", "no", "abstain"}:
            raise ValueError("selection row has a foreign prediction")
        if prediction == "abstain":
            return "abstain", prediction
        return ("correct" if prediction == gold else "wrong"), prediction

    tallies = {
        "initial": dict.fromkeys(("TP", "TN", "FP", "FN", "abstain", "operational"), 0),
        "selected": dict.fromkeys(("TP", "TN", "FP", "FN", "abstain", "operational"), 0),
    }
    transitions: dict[str, list[str]] = {
        key: []
        for key in (
            "additional_correct",
            "new_wrong_binary",
            "correct_losses",
            "correct_to_wrong",
            "abstain_to_wrong",
            "proposed_withdrawals",
            "actual_replacements",
            "initial_operational_failures",
            "repair_operational_failures",
            "repair_opportunities",
        )
    }
    outcomes: dict[str, dict[str, str]] = {}

    def tally(which: str, outcome: str, prediction: str | None, gold: str) -> None:
        if outcome in {"abstain", "operational"}:
            tallies[which][outcome] += 1
            return
        if prediction not in {"yes", "no"}:
            raise ValueError("binary outcome needs a binary prediction")
        if prediction == gold:
            tallies[which]["TP" if prediction == "yes" else "TN"] += 1
        else:
            tallies[which]["FP" if prediction == "yes" else "FN"] += 1

    for case_id, gold in references.items():
        before, before_prediction = initial_outcome(initial[case_id], gold)
        after, after_prediction = selected_outcome(before, selected[case_id], gold)
        tally("initial", before, before_prediction, gold)
        tally("selected", after, after_prediction, gold)
        outcomes[case_id] = {"before": before, "after": after}

        if before != "correct" and after == "correct":
            transitions["additional_correct"].append(case_id)
        if before != "wrong" and after == "wrong":
            transitions["new_wrong_binary"].append(case_id)
        if before == "correct" and after != "correct":
            transitions["correct_losses"].append(case_id)
        if before == "correct" and after == "wrong":
            transitions["correct_to_wrong"].append(case_id)
        if before == "abstain" and after == "wrong":
            transitions["abstain_to_wrong"].append(case_id)
        if selected[case_id].get("withdrawal", {}).get("recommended"):
            transitions["proposed_withdrawals"].append(case_id)
        if selected[case_id].get("actual_replacement"):
            transitions["actual_replacements"].append(case_id)
        if before == "operational":
            transitions["initial_operational_failures"].append(case_id)
        elif selected[case_id].get("selection_disposition") == "operational_failure":
            transitions["repair_operational_failures"].append(case_id)
        if selected[case_id].get("repair_opportunity"):
            transitions["repair_opportunities"].append(case_id)

    return {
        "cases": len(references),
        "arms": tallies,
        "transitions": transitions,
        "outcomes": outcomes,
    }
