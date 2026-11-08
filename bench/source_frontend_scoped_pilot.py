"""Provider-neutral scoped pilot; open policy gaps never authorize dispatch."""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.translation import source_frontend_scoped as frontend  # noqa: E402


def run_case(
    *,
    target: frontend.TargetBinding,
    policy_text: str,
    question: str,
    scenario: str,
    citation_catalog: list[dict[str, Any]],
    source_author: Callable[[frontend.Discovery], Mapping[str, Any]],
    source_reviewer: Callable[[frontend.ReviewRequest], Mapping[str, Any]],
    initial_dispatcher: Callable[[frontend.InitialRequest], Any] | None = None,
    observations: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    calls = dict(source_contract=0, source_reference=0, initial=0, repair=0, total=0)
    phase = "source_request"
    try:
        source = frontend.make_source_request(
            target, policy_text=policy_text, citation_catalog=citation_catalog
        )
        payloads = {"source_request": frontend.canonical_bytes(source)}
        phase = "source_author"
        calls["source_contract"] += 1
        authored = source_author(source)
        phase = "inventory_validation"
        if frontend.canonical_bytes(source) != payloads["source_request"]:
            raise frontend.Error("byte_binding", "source callback mutated its frozen request")
        inventory = frontend.Inventory.model_validate(authored)
        payloads["inventory"] = frontend.canonical_bytes(inventory)
        request = frontend.make_review_request(source, inventory)
        payloads["review_request"] = frontend.canonical_bytes(request)
        phase = "source_review"
        calls["source_reference"] += 1
        reviewed = source_reviewer(request)
        phase = "review_validation"
        if frontend.canonical_bytes(request) != payloads["review_request"]:
            raise frontend.Error("byte_binding", "review callback mutated its frozen request")
        review = frontend.Review.model_validate(reviewed)
        payloads["review"] = frontend.canonical_bytes(review)
        ready = frontend.prepare_vocabulary(target, source, inventory, request, review)
        if ready.open_policy_gap_ids:
            calls["total"] = sum(
                calls[k] for k in ("source_contract", "source_reference", "initial")
            )
            return dict(
                status="VOCABULARY_READY_SOURCE_PENDING",
                readiness=ready.model_dump(mode="json"),
                calls=calls,
                candidate_dispatch_authorized=False,
                release_authority=False,
            )
        phase = "initial_preflight"
        admission = frontend.admit_source(target, source, inventory, request, review)
        initial = frontend.make_initial_request(
            target,
            admission,
            source,
            inventory=inventory,
            question=question,
            scenario=scenario,
            observations=observations,
        )
        payloads["initial_request"] = frontend.canonical_bytes(initial)
        registration = frontend.make_registration(initial, payloads["initial_request"])
        payloads["registration"] = frontend.canonical_bytes(registration)
        preflight = frontend.preflight_dispatch(
            target=target,
            payloads=payloads,
            expected_hashes={k: frontend.v2.bytes_digest(v) for k, v in payloads.items()},
        )
        body = dict(
            status="SOURCE_ADMITTED",
            admission=admission.model_dump(mode="json"),
            preflight=preflight,
            initial_request=initial.model_dump(mode="json"),
            release_authority=False,
        )
        if initial_dispatcher is not None:
            phase = "initial_dispatch"
            calls["initial"] += 1
            response = initial_dispatcher(initial)
            if frontend.canonical_bytes(initial) != payloads["initial_request"]:
                raise frontend.Error("byte_binding", "initial callback mutated its frozen request")
            phase = "initial_validation"
            if not isinstance(response, Mapping):
                raise frontend.Error(
                    "formula_shape", "initial reply must be a native formula object"
                )
            frontend.validate_initial_formula(initial, response)
            body["initial_response"] = response
            body["status"] = "INITIAL_DISPATCHED"
        calls["total"] = sum(calls[k] for k in ("source_contract", "source_reference", "initial"))
        body["calls"] = calls
        return body
    except Exception as error:
        calls["total"] = sum(calls[k] for k in ("source_contract", "source_reference", "initial"))
        return dict(
            status="INITIAL_DISPATCH_FAILED" if calls["initial"] else "SOURCE_ADMISSION_FAILED",
            phase=phase,
            error_code=getattr(
                error,
                "code",
                "provider_error"
                if phase in {"source_author", "source_review", "initial_dispatch"}
                else "schema",
            ),
            reason=str(error),
            calls=calls,
            release_authority=False,
        )
