"""Request-schema-only correction for atomic review; V3.4.6 semantics stay unchanged."""

from __future__ import annotations

import copy
from typing import Any

from bench import answer_specific_original_target_v346 as previous
from bench import answer_specific_review as legacy

REVIEW_PROTOCOL = "answer-specific-atomic-exception-revalidation-v3.4.6.1"
REVIEW_FORMAT = REVIEW_PROTOCOL
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.4.6.1"
PROTOCOL = previous.PROTOCOL
BUNDLE_FORMAT = previous.BUNDLE_FORMAT
ORIGINAL_LANE_ID = previous.ORIGINAL_LANE_ID
prepare_proposal_bundle = previous.prepare_proposal_bundle
verify_proposal_bundle = previous.verify_proposal_bundle
validate_proposal = previous.validate_proposal
verify_proposal_result = previous.verify_proposal_result
record_missing_proposal = previous.record_missing_proposal

REVIEW_PROMPT = (
    previous.REVIEW_PROMPT
    + """
Field convention: a fact's own identity is the key in fact_assessments (for example a000).
For source conditions and interpretation missing facts, source_fact_id and correspondence must
both be null. Do not put the fact's own ID in source_fact_id. Only a candidate_uncertainty may
use source_fact_id, to link to an existing source condition with an explicit correspondence
check; otherwise both fields are null. All truth and materiality rules above remain unchanged.
"""
)


def _upgrade(native: dict[str, Any]) -> dict[str, Any]:
    body = copy.deepcopy(native)
    body.pop("request_sha256")
    body["protocol"] = REVIEW_PROTOCOL
    body["stage"] = "atomic_exception_revalidation_schema_v3461"
    body["prompt"] = REVIEW_PROMPT
    props = body["response_schema"]["properties"]["fact_assessments"]["properties"]
    for row in body["fact_catalog"]:
        if row["origin"] != "candidate_uncertainty":
            props[row["fact_id"]]["allOf"].append(
                {
                    "properties": {
                        "source_fact_id": {"const": None},
                        "correspondence": {"const": None},
                    }
                }
            )
    body["response_schema"]["$defs"]["TypedFactAssessment"]["properties"]["source_fact_id"][
        "description"
    ] = "Candidate-to-source link only, never a fact's own identity. Null on every source or interpretation fact."
    return legacy._seal(body)


def prepare_review_request(
    bundle: dict[str, Any], proposal_result: dict[str, Any]
) -> dict[str, Any]:
    return _upgrade(previous.prepare_review_request(bundle, proposal_result))


def _native_request(bundle: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(request, dict) or request.get("protocol") != REVIEW_PROTOCOL:
        raise ValueError("not a V3.4.6.1 review request")
    body = copy.deepcopy(request)
    body.pop("request_sha256", None)
    body.update(
        protocol=previous.REVIEW_PROTOCOL,
        stage="atomic_exception_revalidation",
        prompt=previous.REVIEW_PROMPT,
    )
    body["response_schema"] = previous._review_schema(
        body["fact_catalog"],
        body["citation_catalog"],
        body["frozen_candidate"]["answer"],
        body["claim_layer"],
    )
    native = legacy._seal(body)
    previous.verify_review_request(bundle, native)
    if _upgrade(native) != request:
        raise ValueError("V3.4.6.1 review binding/schema changed")
    return native


def verify_review_request(bundle: dict[str, Any], request: dict[str, Any]) -> None:
    _native_request(bundle, request)


def _public_result(request: dict[str, Any], native: dict[str, Any]) -> dict[str, Any]:
    return {**native, "format": REVIEW_FORMAT, "request_sha256": request["request_sha256"]}


def validate_review(
    bundle: dict[str, Any], request: dict[str, Any], raw_bytes: bytes
) -> dict[str, Any]:
    native = _native_request(bundle, request)
    return _public_result(request, previous.validate_review(bundle, native, raw_bytes))


def verify_review_result(
    bundle: dict[str, Any], request: dict[str, Any], result: dict[str, Any]
) -> None:
    verify_review_request(bundle, request)
    if not isinstance(result, dict) or not isinstance(result.get("raw_hex"), str):
        raise ValueError("invalid V3.4.6.1 review result")
    if validate_review(bundle, request, bytes.fromhex(result["raw_hex"])) != result:
        raise ValueError("V3.4.6.1 review result changed")


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    # Reuse the unchanged engine, with canonical native request/result metadata.
    # This never edits or reparses a corrected response: identical raw bytes and
    # identical native truth/materiality validation are used in both APIs.
    native_reviews = {}
    for lane, (request, result) in review_results.items():
        if lane not in proposal_results or request != prepare_review_request(
            bundle, proposal_results[lane]
        ):
            raise ValueError("review does not belong to the exact proposal response")
        verify_review_result(bundle, request, result)
        native_req = _native_request(bundle, request)
        native_result = previous.validate_review(
            bundle, native_req, bytes.fromhex(result["raw_hex"])
        )
        assert _public_result(request, native_result) == result
        native_reviews[lane] = (native_req, native_result)
    resolved = previous.resolve_lanes(bundle, proposal_results, native_reviews)
    body = {k: v for k, v in resolved.items() if k != "request_sha256"}
    body.update(format=RESOLUTION_FORMAT, review_protocol=REVIEW_PROTOCOL)
    return legacy._seal(body)
