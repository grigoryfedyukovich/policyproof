"""Opt-in V2 assessment-basis presentation for independent source references.

The wrapper keeps the source request's public input, literal target, citation
catalog and response schema byte-for-byte at the semantic-object level. It adds
only a reviewed V2 basis binding and a source-observation view. Quotes and
reviewed reports remain supplied-snapshot premises, not authenticated facts.
"""

from __future__ import annotations

import copy
from typing import Any, Final, cast

from bench import answer_specific_experiment_io as io
from bench import answer_specific_fact_completion as base
from bench import answer_specific_fact_completion_v2 as v2
from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_reported_premise as premise
from bench import answer_specific_review as legacy

PROTOCOL: Final = "answer-specific-source-reference-v2"
_CANDIDATE_KEYS = {"candidate", "frozen_candidate", "candidate_sha256", "proposal_raw_sha256"}

GUIDANCE: Final = (
    "\n"
    + v2.ASSESSMENT_BASIS_GUIDANCE
    + """
Independent source-reference clarification: under supplied_snapshot, assess explicitly
supplied hypothetical/report premises for the subject to which the reviewed observation
binds them. Exact quoted text and a reviewed reported statement may establish what premise
is supplied without an institution-specific typed parser. Empty typed field observations,
source_authenticity_verified=false and semantic_truth_verified=false are verification-limit
facts, not reasons to discard an otherwise intact reviewed supplied premise. They still do
not authenticate an issuer, establish real-world or legal truth, or prove omitted facts.
Preserve unknown residency, conflicting records, ambiguous subject binding, missing required
provenance and other genuinely answer-material gaps as unknown or unresolved where
appropriate. Do not convert a supplied hypothetical premise into evidence about a real
applicant. For external_verification, supplied quotes, reports and hashes are not sufficient;
external verification remains required before treating the proposition as verified. The
reviewed observation and assessment basis are not an expected YES/NO label or a command to
agree. Keep the complete literal target and use the unchanged citation catalog and response
schema. Return exactly the requested schema-root response.
"""
)


def _check_candidate_blinding(request: dict[str, Any]) -> None:
    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if _CANDIDATE_KEYS & value.keys():
                raise ValueError("candidate data cannot enter source qualification")
            for item in value.values():
                walk(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)

    walk({k: value for k, value in request.items() if k != "response_schema"})


def _check_base_request(base_request: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
    io.check_model_request(base_request)
    _check_candidate_blinding(base_request)
    legacy.PublicCase.model_validate(base_request["public"])
    body = {k: value for k, value in base_request.items() if k != "request_sha256"}
    if base_request.get("request_sha256") != legacy.digest(body):
        raise ValueError("source request seal changed")
    if base_request["public"] != draft["new_public"]:
        raise ValueError("source reference public input differs from the V2 draft")
    if base_request.get("citation_catalog") != legacy._catalog(base_request["public"]):
        raise ValueError("source reference citation catalog differs from the public input")

    target = reference.LiteralTarget.model_validate(base_request.get("literal_target")).model_dump(
        mode="json"
    )
    if base._meaning(target) != base._meaning(draft["plan"]["literal_target"]):
        raise ValueError("source reference literal target differs from the V2 draft")
    catalog = legacy._citation_map(base_request)
    legacy._check_evidence(catalog, target["question_evidence_ids"], allowed_sources={"question"})
    if target["context_evidence_ids"]:
        legacy._check_evidence(
            catalog,
            target["context_evidence_ids"],
            allowed_sources={"question", "scenario"},
        )
    return cast(dict[str, Any], target)


def _source_fact_bindings(draft: dict[str, Any]) -> list[dict[str, Any]]:
    """Compatibility wrapper around the shared reviewed subject scope."""
    return premise.source_fact_bindings(draft)


def _reviewed_reported_observation(draft: dict[str, Any]) -> dict[str, Any]:
    """Compatibility wrapper preserving the pre-profile source-request bytes."""
    return premise.reviewed_reported_observation(draft)


def prepare_reference_request(
    base_request: dict[str, Any], draft: dict[str, Any]
) -> dict[str, Any]:
    """Add V2 basis/observation framing without changing the source-review answer contract."""
    v2._verify_draft(draft)
    basis_spec = draft["assessment_basis"]["specification"]
    basis = basis_spec["basis"]
    if basis == "external_verification":
        raise ValueError("external verification is required before source-reference presentation")
    if basis != "supplied_snapshot" or draft["status"] != "ready_for_fresh_qualification":
        raise ValueError("a ready supplied-snapshot V2 draft is required")
    if any(
        key in base_request
        for key in (
            "assessment_basis",
            "reviewed_reported_observation",
            "reviewed_subject_bound_premise",
            "premise_presentation_profile",
            "base_source_request_sha256",
        )
    ):
        raise ValueError("source reference is already basis-presented")
    _check_base_request(base_request, draft)

    premise_profile = basis_spec.get("premise_presentation_profile")
    extra: dict[str, Any] = {}
    prompt = base_request["prompt"] + GUIDANCE
    protocol = PROTOCOL
    if premise_profile is not None:
        if premise_profile != premise.PROFILE:
            raise ValueError("unsupported premise presentation profile")
        extra = {
            "premise_presentation_profile": premise_profile,
            "reviewed_subject_bound_premise": premise.prepare_premise_view(draft),
        }
        prompt += premise.GUIDANCE
        protocol += "/" + premise_profile

    result = legacy._seal(
        {
            **{
                key: copy.deepcopy(value)
                for key, value in base_request.items()
                if key != "request_sha256"
            },
            "protocol": protocol,
            "base_source_request_sha256": base_request["request_sha256"],
            "assessment_basis": v2.assessment_basis_view(draft),
            "evidence_context": copy.deepcopy(draft["evidence_context"]),
            "reviewed_reported_observation": _reviewed_reported_observation(draft),
            **extra,
            "prompt": prompt,
        }
    )
    io.check_model_request(result)
    _check_candidate_blinding(result)
    return result


def verify_reference_request(
    request: dict[str, Any], base_request: dict[str, Any], draft: dict[str, Any]
) -> None:
    """Rebuild an opt-in presentation and reject any changed basis, quote or subject binding."""
    base._same(request, prepare_reference_request(base_request, draft))
