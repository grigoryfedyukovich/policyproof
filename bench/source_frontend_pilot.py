#!/usr/bin/env python3
"""Provider-neutral source-admission pilot controller.

The controller intentionally has no provider implementation.  Callers supply one
source-author callback, one independent source-review callback and optionally one
initial-generation callback.  The initial callback is unreachable until the
complete local frontend preflight succeeds.  No repair path is present here.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.translation.source_frontend import (  # noqa: E402
    FrontendPreflightError,
    InitialGenerationRequest,
    SourceDiscoveryRequest,
    SourceInventoryDraft,
    SourceInventoryReview,
    SourceReviewRequest,
    TargetOutputBinding,
    admit_source,
    bytes_digest,
    canonical_bytes,
    digest,
    make_initial_request,
    make_registration,
    make_source_request,
    make_source_review_request,
    preflight_dispatch,
)

SourceAuthor = Callable[[SourceDiscoveryRequest], Mapping[str, Any]]
SourceReviewer = Callable[[SourceReviewRequest], Mapping[str, Any]]
InitialDispatcher = Callable[[InitialGenerationRequest], Any]


def _accounting(source_contract: int, source_reference: int, initial: int) -> dict[str, int]:
    return {
        "source_contract": source_contract,
        "source_reference": source_reference,
        "initial": initial,
        "repair": 0,
        "total": source_contract + source_reference + initial,
    }


def run_case(
    *,
    target: TargetOutputBinding,
    policy_text: str,
    question: str,
    scenario: str,
    citation_catalog: list[dict[str, Any]],
    source_author: SourceAuthor,
    source_reviewer: SourceReviewer,
    initial_dispatcher: InitialDispatcher | None = None,
) -> dict[str, Any]:
    """Run one bounded source-first case with explicit call accounting."""

    source_calls = reference_calls = initial_calls = 0
    source_request = None
    phase = "source_request"
    try:
        source_request = make_source_request(
            target, policy_text=policy_text, citation_catalog=citation_catalog
        )
        source_bytes = canonical_bytes(source_request)
        phase = "source_author"
        source_calls += 1
        authored = source_author(source_request)
        phase = "source_inventory_validation"
        if canonical_bytes(source_request) != source_bytes:
            raise FrontendPreflightError(
                "byte_binding", "source provider mutated its frozen request"
            )
        inventory = SourceInventoryDraft.model_validate(authored)
        inventory_bytes = canonical_bytes(inventory)
        review_request = make_source_review_request(source_request, inventory)
        review_request_bytes = canonical_bytes(review_request)
        phase = "source_review"
        reference_calls += 1
        reviewed = source_reviewer(review_request)
        phase = "source_admission"
        if canonical_bytes(review_request) != review_request_bytes:
            raise FrontendPreflightError(
                "byte_binding", "review provider mutated its frozen request"
            )
        review = SourceInventoryReview.model_validate(reviewed)
        review_bytes = canonical_bytes(review)
        admission = admit_source(target, source_request, inventory, review_request, review)

        phase = "initial_preflight"
        initial = make_initial_request(
            target,
            admission,
            source_request,
            policy_text=policy_text,
            question=question,
            scenario=scenario,
        )
        initial_bytes = canonical_bytes(initial)
        registration = make_registration(initial, initial_bytes)
        registration_bytes = canonical_bytes(registration)
        preflight = preflight_dispatch(
            target=target,
            source_request_bytes=source_bytes,
            source_inventory_bytes=inventory_bytes,
            source_review_request_bytes=review_request_bytes,
            source_review_bytes=review_bytes,
            initial_request_bytes=initial_bytes,
            registration_bytes=registration_bytes,
            expected_source_request_bytes_sha256=bytes_digest(source_bytes),
            expected_source_inventory_bytes_sha256=bytes_digest(inventory_bytes),
            expected_source_review_request_bytes_sha256=bytes_digest(review_request_bytes),
            expected_source_review_bytes_sha256=bytes_digest(review_bytes),
            expected_initial_request_bytes_sha256=bytes_digest(initial_bytes),
            expected_registration_bytes_sha256=bytes_digest(registration_bytes),
        )
        body: dict[str, Any] = {
            "status": "SOURCE_ADMITTED",
            "calls": _accounting(source_calls, reference_calls, initial_calls),
            "source_request_sha256": source_request.request_sha256,
            "source_inventory_sha256": digest(inventory),
            "source_review_request_sha256": review_request.request_sha256,
            "source_review_sha256": digest(review),
            "source_admission_sha256": admission.admission_sha256,
            "initial_request_sha256": initial.request_sha256,
            "preflight": preflight.model_dump(mode="json"),
            "initial_request": initial.model_dump(mode="json"),
        }
        if initial_dispatcher is not None:
            phase = "initial_dispatch"
            initial_calls += 1
            body["initial_response"] = initial_dispatcher(initial)
            if canonical_bytes(initial) != initial_bytes:
                raise FrontendPreflightError(
                    "byte_binding", "initial provider mutated its frozen request"
                )
            body["status"] = "INITIAL_DISPATCHED"
            body["calls"] = _accounting(source_calls, reference_calls, initial_calls)
        return body
    except Exception as error:
        provider_phase = phase in {"source_author", "source_review", "initial_dispatch"}
        result = {
            "status": "INITIAL_DISPATCH_FAILED" if initial_calls else "SOURCE_ADMISSION_FAILED",
            "phase": phase,
            "calls": _accounting(source_calls, reference_calls, initial_calls),
            "error_code": getattr(error, "code", "provider_error" if provider_phase else "schema"),
            "reason": str(error),
        }
        if source_request is not None:
            result["source_request_sha256"] = source_request.request_sha256
        return result
