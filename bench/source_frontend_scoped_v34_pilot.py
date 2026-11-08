"""Provider-neutral V3.4 source pilot with a frozen code-derived inventory."""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.translation import source_frontend_scoped as v33  # noqa: E402
from app.translation import source_frontend_scoped_v34 as v34  # noqa: E402


def run_case(
    *,
    target: v33.TargetBinding,
    policy_text: str,
    question: str,
    scenario: str,
    citation_catalog: list[dict[str, Any]],
    source_author: Callable[[v34.AuthoringRequest], bytes],
    source_reviewer: Callable[[v33.ReviewRequest], Mapping[str, Any]],
    initial_dispatcher: Callable[[v33.InitialRequest], Any] | None = None,
    observations: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    calls = dict(source_contract=0, source_reference=0, initial=0, repair=0, total=0)
    phase = "source_request"
    try:
        source = v33.make_source_request(
            target, policy_text=policy_text, citation_catalog=citation_catalog
        )
        authoring_request = v34.make_authoring_request(source)
        authoring_request_bytes = v34.canonical_bytes(authoring_request)
        phase = "source_author"
        calls["source_contract"] += 1
        authored = source_author(authoring_request)
        if v34.canonical_bytes(authoring_request) != authoring_request_bytes:
            raise v33.Error("byte_binding", "source callback mutated its frozen authoring request")
        if not isinstance(authored, bytes):
            raise v33.Error("authoring_shape", "V3.4 source author must return raw JSON bytes")
        phase = "inventory_materialization"
        freeze = v34.materialize_authoring_reply(source, authoring_request, authored)
        freeze_bytes = v34.canonical_bytes(freeze)
        review_request = v34.make_review_request(
            source, freeze, authoring_request=authoring_request, raw_response=authored
        )
        review_request_bytes = v33.canonical_bytes(review_request)
        phase = "source_review"
        calls["source_reference"] += 1
        reviewed = source_reviewer(review_request)
        phase = "review_validation"
        if v33.canonical_bytes(review_request) != review_request_bytes:
            raise v33.Error("byte_binding", "review callback mutated its frozen request")
        if v34.canonical_bytes(freeze) != freeze_bytes:
            raise v33.Error("byte_binding", "review callback mutated the inventory freeze")
        v34.verify_materialization(source, authoring_request, authored, freeze)
        review = v33.Review.model_validate(reviewed)
        inventory = freeze.native_inventory
        ready = v33.prepare_vocabulary(target, source, inventory, review_request, review)
        if ready.open_policy_gap_ids:
            calls["total"] = sum(
                calls[k] for k in ("source_contract", "source_reference", "initial")
            )
            return dict(
                status="VOCABULARY_READY_SOURCE_PENDING",
                readiness=ready.model_dump(mode="json"),
                inventory_freeze=freeze.model_dump(mode="json"),
                calls=calls,
                candidate_dispatch_authorized=False,
                release_authority=False,
            )
        phase = "initial_preflight"
        admission = v33.admit_source(target, source, inventory, review_request, review)
        initial = v33.make_initial_request(
            target,
            admission,
            source,
            inventory=inventory,
            question=question,
            scenario=scenario,
            observations=observations,
        )
        payloads = {
            "source_request": v33.canonical_bytes(source),
            "inventory": v33.canonical_bytes(inventory),
            "review_request": v33.canonical_bytes(review_request),
            "review": v33.canonical_bytes(review),
            "initial_request": v33.canonical_bytes(initial),
        }
        registration = v33.make_registration(initial, payloads["initial_request"])
        payloads["registration"] = v33.canonical_bytes(registration)
        preflight = v33.preflight_dispatch(
            target=target,
            payloads=payloads,
            expected_hashes={k: v33.v2.bytes_digest(v) for k, v in payloads.items()},
        )
        body = dict(
            status="SOURCE_ADMITTED",
            admission=admission.model_dump(mode="json"),
            inventory_freeze=freeze.model_dump(mode="json"),
            preflight=preflight,
            initial_request=initial.model_dump(mode="json"),
            release_authority=False,
        )
        if initial_dispatcher is not None:
            phase = "initial_dispatch"
            calls["initial"] += 1
            response = initial_dispatcher(initial)
            if v33.canonical_bytes(initial) != payloads["initial_request"]:
                raise v33.Error("byte_binding", "initial callback mutated its frozen request")
            phase = "initial_validation"
            if not isinstance(response, Mapping):
                raise v33.Error("formula_shape", "initial reply must be a native formula object")
            v33.validate_initial_formula(initial, response)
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
