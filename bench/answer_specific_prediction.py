"""Binary estimates with an independent, nonblocking support audit.

Predictions and source qualification are separate experimental outputs. This
module never dispatches, retries, selects a replacement answer or loads labels.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_review as legacy

PROTOCOL = "answer-specific-binary-estimate-v1"
FORMAT = "answer-specific-binary-estimate-bundle-v1"
PROMPT = """Read the complete frozen policy, literal question and scenario. Give your best
source-supported binary estimate of the exact code-owned literal_target: YES or NO. This is
an empirical prediction, not a guarantee, formal proof or certified eligibility decision.
Choose the better-supported polarity even when the source or case facts do not establish it
with certainty. Use qualified/default rules where relevant, and make every needed assumption
or missing fact explicit in uncertainties and rationale; do not present it as observed.
Keep the whole target, modality, scope, quantifier, time and conditions unchanged. Do not
answer an easier question. Evaluate under this frozen policy snapshot; hypothetical future
rule changes do not change its rules. Do not invent exceptions or external information.
Cite policy for source rules and question/scenario for observed facts. Inferences may cite
either domain. Return exactly one BinaryEstimate schema-root JSON object. Do not return
abstain, interpretation, evaluator labels, metadata or a second target."""


class BinaryEstimate(answers.LiteralAnswer):
    answer: Literal["yes", "no"]


def prepare_estimate_bundle(answer_bundle: dict[str, Any]) -> dict[str, Any]:
    answers.verify_answer_bundle(answer_bundle)
    body = copy.deepcopy(answer_bundle["request"])
    body.pop("request_sha256")
    body.update(
        protocol=PROTOCOL, prompt=PROMPT, response_schema=BinaryEstimate.model_json_schema()
    )
    return legacy._seal(
        {
            "format": FORMAT,
            "answer_bundle": copy.deepcopy(answer_bundle),
            "request": legacy._seal(body),
        }
    )


def verify_estimate_bundle(bundle: dict[str, Any]) -> None:
    try:
        if (
            bundle.get("format") != FORMAT
            or prepare_estimate_bundle(bundle["answer_bundle"]) != bundle
        ):
            raise ValueError("estimate reconstruction changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("binary-estimate bundle binding changed") from error


def validate_estimate(bundle: dict[str, Any], raw_prediction: bytes) -> dict[str, Any]:
    verify_estimate_bundle(bundle)
    base = {
        "request_sha256": bundle["request"]["request_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_prediction),
        "derived_answer_request_sha256": bundle["answer_bundle"]["request"]["request_sha256"],
    }
    try:
        BinaryEstimate.model_validate(legacy._strict_json_object(raw_prediction, "binary estimate"))
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "binary_estimate_invalid",
            "error": str(error),
        }
    native = answers.validate_answer(bundle["answer_bundle"], raw_prediction)
    return {**native, **base, "prediction_is_estimate": True, "semantic_truth_verified": False}


def observe_prediction(
    answer_bundle: dict[str, Any],
    raw_prediction: bytes | None,
    raw_audit: bytes | None,
    *,
    estimate_bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record the prediction unchanged, with independent audit attrition visible."""

    from bench import answer_specific_revalidation_v33 as audit

    answers.verify_answer_bundle(answer_bundle)
    origin = answer_bundle["request"]
    if estimate_bundle is not None:
        verify_estimate_bundle(estimate_bundle)
        if estimate_bundle["answer_bundle"] != answer_bundle:
            raise ValueError("estimate origin belongs to a different answer bundle")
        origin = estimate_bundle["request"]
    out: dict[str, Any] = {
        "prediction": None,
        "prediction_status": "missing",
        "prediction_request_sha256": origin["request_sha256"],
        "prediction_raw_sha256": None,
        "audit_status": "not_eligible",
        "audit_raw_sha256": None,
        "source_review_complete": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
    if raw_prediction is None:
        if raw_audit is not None:
            raise ValueError("missing prediction cannot have an audit")
        return out
    validated = (
        validate_estimate(estimate_bundle, raw_prediction)
        if estimate_bundle is not None
        else answers.validate_answer(answer_bundle, raw_prediction)
    )
    out.update(prediction_status=validated["status"], prediction_raw_sha256=validated["raw_sha256"])
    if validated["status"] != "valid":
        if raw_audit is not None:
            raise ValueError("invalid prediction cannot have an audit")
        out["prediction_error"] = validated.get("error")
        return out
    out["prediction"] = validated["native_parent"]["proposal"]["answer"]
    out["audit_status"] = "missing"
    if raw_audit is None:
        return out
    bundle = audit.prepare_review_bundle(
        answer_bundle, raw_prediction, estimate_bundle=estimate_bundle, protocol=audit.PROTOCOL_V331
    )
    result = audit.validate_review(bundle, raw_audit)
    out.update(audit_status=result["status"], audit_raw_sha256=result["raw_sha256"])
    if result["status"] == "valid":
        out["audit_assessment"] = result["assessment"]
        out["source_review_complete"] = result["assessment"]["source_review_complete"]
    else:
        out["audit_error"] = result.get("error")
    return out


def compare_predictions(
    ordinary: dict[str, dict[str, Any]],
    estimates: dict[str, dict[str, Any]],
    references: dict[str, str],
) -> dict[str, Any]:
    """Evaluator-only metrics, including operational rows on the full denominator."""

    if ordinary.keys() != estimates.keys() or ordinary.keys() != references.keys():
        raise ValueError("paired arms and references need identical case denominators")
    if any(value not in {"yes", "no"} for value in references.values()):
        raise ValueError("binary-label comparison needs explicit yes/no references")

    def outcome(row: dict[str, Any], gold: str) -> str:
        if row["prediction_status"] != "valid":
            if row["prediction"] is not None:
                raise ValueError("operational prediction cannot carry a categorical answer")
            return "operational"
        prediction = row["prediction"]
        if prediction not in {"yes", "no", "abstain"}:
            raise ValueError("valid prediction has a foreign answer")
        if prediction == "abstain":
            return "abstain"
        return "correct" if prediction == gold else "wrong"

    counts = {}
    outcomes: dict[str, dict[str, str]] = {}
    for name, rows in (("ordinary", ordinary), ("estimate", estimates)):
        tally = dict.fromkeys(
            (
                "TP",
                "TN",
                "FP",
                "FN",
                "abstain",
                "operational",
                "audit_invalid",
                "audit_missing",
                "source_review_complete",
            ),
            0,
        )
        outcomes[name] = {}
        for cid, row in rows.items():
            result = outcome(row, references[cid])
            outcomes[name][cid] = result
            if result in {"abstain", "operational"}:
                tally[result] += 1
            else:
                prediction = row["prediction"]
                tally[
                    ("TP" if prediction == "yes" else "TN")
                    if result == "correct"
                    else ("FP" if prediction == "yes" else "FN")
                ] += 1
            tally["audit_invalid"] += row["audit_status"] == "invalid"
            tally["audit_missing"] += row["audit_status"] == "missing"
            tally["source_review_complete"] += row["source_review_complete"]
        counts[name] = tally
    transitions: dict[str, list[str]] = {
        key: []
        for key in (
            "additional_correct",
            "new_wrong_binary",
            "correct_losses",
            "abstain_to_correct",
        )
    }
    for cid in references:
        left = outcomes["ordinary"][cid]
        right = outcomes["estimate"][cid]
        if left != "correct" and right == "correct":
            transitions["additional_correct"].append(cid)
        if left != "wrong" and right == "wrong":
            transitions["new_wrong_binary"].append(cid)
        if left == "correct" and right != "correct":
            transitions["correct_losses"].append(cid)
        if left == "abstain" and right == "correct":
            transitions["abstain_to_correct"].append(cid)
    return {
        "cases": len(references),
        "arms": counts,
        "transitions": transitions,
        "outcomes": outcomes,
    }
