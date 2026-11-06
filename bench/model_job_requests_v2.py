"""Typed operator boundary for direct and review-guided native v3.9 jobs.

This adapter checks already frozen requests; it changes neither the native
transport decoder nor authoring/release semantics. Expected byte hashes must
come from the caller's trusted dispatch registration, not from the files read.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from bench import commitment_repair_v39 as native
from bench import source_fidelity_review_v3 as review

WRAPPER_PROTOCOL = "cross-policy-review-guided-v39-input-v1"
OUTCOME_PROTOCOL = "native-v39-model-job-outcome-v1"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _object(raw: bytes, label: str) -> dict[str, Any]:
    value = native.v1._decode(raw)
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _keys(value: dict[str, Any], expected: set[str], label: str) -> None:
    if set(value) != expected:
        raise ValueError(f"{label} fields differ: expected {sorted(expected)}")


def _equal(left: Any, right: Any) -> bool:
    # JSON equality must not silently equate true with 1 (Python dict equality).
    return native.canonical(left) == native.canonical(right)


def _hash(raw: bytes, expected: str, label: str) -> None:
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError(f"{label} needs a trusted SHA-256")
    if _sha(raw) != expected:
        raise ValueError(f"{label} byte hash changed")


def _self_hash(value: dict[str, Any], label: str) -> None:
    if value["request_sha256"] != native.digest(
        {k: v for k, v in value.items() if k != "request_sha256"}
    ):
        raise ValueError(f"{label} self hash changed")


def _path(value: str | Path) -> Path:
    # Reuse the native ban on symlinks, code roots and Python environments.
    return native.v1._safe(Path(value))


@dataclass(frozen=True)
class JobRequestContext:
    """Validated immutable bytes and explicit file roles; JSON views are copies."""

    native_job: Path
    model_request_path: Path
    native_request_path: Path
    model_request_sha256: str
    native_request_sha256: str
    registration_sha256: str
    request_kind: Literal["native", "review-guided-repair"]
    review_request_path: Path | None
    review_response_path: Path | None
    review_request_sha256: str | None
    review_response_sha256: str | None
    _model_bytes: bytes = field(repr=False)
    _native_bytes: bytes = field(repr=False)
    _registration_bytes: bytes = field(repr=False)

    @property
    def native_request(self) -> dict[str, Any]:
        return _object(self._native_bytes, "native request")

    @property
    def native_payload(self) -> dict[str, Any]:
        return self.native_request["payload"]

    @property
    def model_request(self) -> dict[str, Any]:
        return _object(self._model_bytes, "model request")


def _native_request(request: dict[str, Any], registration: dict[str, Any], raw: bytes) -> None:
    _keys(
        request,
        {"protocol", "kind", "prompt", "schema", "payload", "request_sha256"},
        "native request",
    )
    _self_hash(request, "native request")
    if request["protocol"] != native.PROTOCOL or request["kind"] not in {"initial", "repair"}:
        raise ValueError("unknown native request protocol or kind")
    initial = request["kind"] == "initial"
    if request["prompt"] != (native.INITIAL_PROMPT if initial else native.REPAIR_PROMPT):
        raise ValueError("native prompt changed")
    schema = native.Initial.model_json_schema() if initial else native.REPLY.json_schema()
    if not _equal(request["schema"], schema):
        raise ValueError("native schema changed")
    _keys(
        registration,
        {
            "protocol",
            "source_identity",
            "timeout_ms",
            "attempt_budget",
            "development",
            "request_bytes_sha256",
            "operator_metadata",
        },
        "native registration",
    )
    if (
        registration["protocol"] != native.PROTOCOL
        or not _equal(registration["source_identity"], native.source_identity())
        or type(registration["timeout_ms"]) is not int
        or not 1 <= registration["timeout_ms"] <= 60000
        or type(registration["attempt_budget"]) is not int
        or registration["attempt_budget"] != 1
        or registration["development"] is not True
    ):
        raise ValueError("native registration source or settings changed")
    _hash(raw, registration["request_bytes_sha256"], "registered native request")
    metadata = registration["operator_metadata"]
    if not isinstance(metadata, dict):
        raise ValueError("native operator metadata must be an object")
    _keys(metadata, {"requested_model", "actual_model", "settings"}, "native operator metadata")
    if any(not isinstance(v, str) or not v for v in metadata.values()):
        raise ValueError("native operator metadata values must be nonempty strings")
    payload = request["payload"]
    if not isinstance(payload, dict):
        raise ValueError("native payload must be an object")
    keys = {"public", "parent", "sealed_target", "certificate", "revoked", "quote_options"}
    if not initial:
        keys |= {"authoring_view", "repair_agenda", "diagnostics", "symbol_roles"}
    _keys(payload, keys, "native payload")
    public = native.v1.RepairInput.model_validate(payload["public"]).model_dump(mode="json")
    if not _equal(public, payload["public"]) or not _equal(
        payload["quote_options"], native.quote_options(public)
    ):
        raise ValueError("native public input or quote options changed")
    native.evaluation.verify_target(public, payload["sealed_target"])
    revoked = payload["revoked"]
    if not isinstance(revoked, list) or any(
        not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v) for v in revoked
    ):
        raise ValueError("native revocations must be SHA-256 strings")
    if initial:
        if payload["parent"] is not None or payload["certificate"] is not None or revoked:
            raise ValueError("initial request cannot inherit parent, certificate or revocations")
        return
    parent = native.v1._formula(payload["parent"])
    if not _equal(parent, payload["parent"]):
        raise ValueError("native parent is not normalized")
    view = payload["authoring_view"]
    native.verify_authoring_view(public, parent, payload["sealed_target"], view)
    if payload["repair_agenda"] != view["repair_agenda"] or payload["symbol_roles"] != {
        role: [d["symbol_id"] for d in parent["declarations"] if d["role"] == role]
        for role in ("fact", "derived", "decision")
    }:
        raise ValueError("native repair agenda or symbol roles changed")
    if payload["certificate"] is not None:
        native.verify_certificate(
            public, parent, payload["sealed_target"], payload["certificate"], revoked=revoked
        )


def _wrapper(
    wrapper: dict[str, Any],
    request: dict[str, Any],
    native_raw: bytes,
    review_request_path: Path,
    review_response_path: Path,
) -> tuple[str, str]:
    _keys(
        wrapper,
        {
            "protocol",
            "prompt",
            "schema",
            "native_request",
            "native_request_file_sha256",
            "source_review_context",
            "request_sha256",
        },
        "model wrapper",
    )
    _self_hash(wrapper, "model wrapper")
    if wrapper["protocol"] != WRAPPER_PROTOCOL or request["kind"] != "repair":
        raise ValueError("review-guided wrapper requires a native repair")
    if not isinstance(wrapper["prompt"], str) or not wrapper["prompt"].strip():
        raise ValueError("model wrapper needs a prompt")
    if not _equal(wrapper["native_request"], request) or not _equal(
        wrapper["schema"], request["schema"]
    ):
        raise ValueError("model wrapper nested native request or schema changed")
    _hash(native_raw, wrapper["native_request_file_sha256"], "wrapper native request")
    context = wrapper["source_review_context"]
    if not isinstance(context, dict):
        raise ValueError("source review context must be an object")
    _keys(
        context,
        {
            "comparison_request_sha256",
            "comparison_raw_sha256",
            "recommendation",
            "citation_catalog_sha256",
            "citation_catalog",
            "component_catalog",
            "qualification",
        },
        "source review context",
    )
    if not isinstance(context["qualification"], str) or not context["qualification"].strip():
        raise ValueError("source review context needs a qualification")
    review_raw, response_raw = review_request_path.read_bytes(), review_response_path.read_bytes()
    previous = _object(review_raw, "source review request")
    reply = _object(response_raw, "source review response")
    review.assess_recommendation(previous, reply)
    if (
        context["comparison_request_sha256"] != previous["request_sha256"]
        or not _equal(context["recommendation"], reply)
        or any(
            not _equal(context[k], previous[k])
            for k in ("citation_catalog_sha256", "citation_catalog", "component_catalog")
        )
    ):
        raise ValueError("source review context differs from supplied parent review")
    _hash(response_raw, context["comparison_raw_sha256"], "source review response")
    payload = request["payload"]
    certificate = payload["certificate"]
    if certificate is None or (
        not _equal(previous["public"], payload["public"])
        or not _equal(previous["sealed_target"], payload["sealed_target"])
        or not _equal(previous["historical_candidate"], payload["parent"])
        or previous["historical_certificate_sha256"] != certificate["sha256"]
        or not _equal(
            previous["historical_observations"],
            certificate["body"]["engine_certificate"]["body"]["observations"],
        )
    ):
        raise ValueError("source review belongs to a different native parent, source or target")
    return _sha(review_raw), _sha(response_raw)


def load_job_requests(
    *,
    native_job: str | Path,
    model_request_path: str | Path,
    native_request_path: str | Path,
    expected_model_request_sha256: str,
    expected_registration_sha256: str,
    review_request_path: str | Path | None = None,
    review_response_path: str | Path | None = None,
) -> JobRequestContext:
    """Validate request/context bindings without collecting or writing artifacts."""
    job, model_path, native_path = map(_path, (native_job, model_request_path, native_request_path))
    if native_path != job / "request.json":
        raise ValueError("native_request_path must name native_job/request.json")
    registration_path = native.v1._file(job, "registration.json")
    model_raw, native_raw, registration_raw = (
        model_path.read_bytes(),
        native_path.read_bytes(),
        registration_path.read_bytes(),
    )
    _hash(model_raw, expected_model_request_sha256, "model request")
    _hash(registration_raw, expected_registration_sha256, "native registration")
    model, request, registration = (
        _object(model_raw, "model request"),
        _object(native_raw, "native request"),
        _object(registration_raw, "native registration"),
    )
    _native_request(request, registration, native_raw)
    review_path = None if review_request_path is None else _path(review_request_path)
    response_path = None if review_response_path is None else _path(review_response_path)
    review_sha = response_sha = None
    if model.get("protocol") == native.PROTOCOL:
        if model_path != native_path or model != request:
            raise ValueError("direct model request must be the native request file")
        if review_path is not None or response_path is not None:
            raise ValueError("direct native request cannot have external review context")
        kind = "native"
    else:
        if review_path is None or response_path is None:
            raise ValueError("review-guided wrapper requires both parent review paths")
        review_sha, response_sha = _wrapper(model, request, native_raw, review_path, response_path)
        kind = "review-guided-repair"
    return JobRequestContext(
        job,
        model_path,
        native_path,
        _sha(model_raw),
        _sha(native_raw),
        _sha(registration_raw),
        kind,
        review_path,
        response_path,
        review_sha,
        response_sha,
        model_raw,
        native_raw,
        registration_raw,
    )


@dataclass(frozen=True)
class CollectedJob:
    context: JobRequestContext
    raw_response_sha256: str
    binary_review_eligible: bool
    certificate_replayed: bool
    qualification_errors: tuple[str, ...]
    _result_bytes: bytes = field(repr=False)

    @property
    def native_result(self) -> dict[str, Any]:
        return _object(self._result_bytes, "native result")

    @property
    def derived_outcome(self) -> dict[str, Any]:
        result = self.native_result
        context = self.context
        return dict(
            protocol=OUTCOME_PROTOCOL,
            model_request_path=str(context.model_request_path),
            native_request_path=str(context.native_request_path),
            native_job=str(context.native_job),
            model_request_sha256=context.model_request_sha256,
            native_request_sha256=context.native_request_sha256,
            registration_sha256=context.registration_sha256,
            review_request_sha256=context.review_request_sha256,
            review_response_sha256=context.review_response_sha256,
            raw_response_sha256=self.raw_response_sha256,
            native_result_sha256=native.digest(result),
            answer=result.get("answer"),
            applied=result.get("applied", False),
            newly_validated=result.get("newly_validated", False),
            disposition=result.get("disposition"),
            binary_review_eligible=self.binary_review_eligible,
            certificate_replayed=self.certificate_replayed,
            retained_parent=result.get("disposition") == "RETAINED_VALIDATED_PARENT",
            qualification_errors=list(self.qualification_errors),
            qualification="Native mathematical certificate replay and clean binary result only; no English-source truth or independent repair-success claim.",
        )


def collect_job(
    context: JobRequestContext, *, report_path: str | Path | None = None
) -> CollectedJob:
    """Recheck every input before unchanged native collection; never replace reports.

    A report path is optional, must be outside the native job, and is reserved
    exclusively before collection. A native failure leaves a failure report.
    """
    fresh = load_job_requests(
        native_job=context.native_job,
        model_request_path=context.model_request_path,
        native_request_path=context.native_request_path,
        expected_model_request_sha256=context.model_request_sha256,
        expected_registration_sha256=context.registration_sha256,
        review_request_path=context.review_request_path,
        review_response_path=context.review_response_path,
    )
    if fresh != context:
        raise ValueError("request context changed since loading")
    response_path = native.v1._file(context.native_job, "response.json")
    raw = response_path.read_bytes()
    report = None
    if report_path is not None:
        path = _path(report_path)
        if path == context.native_job or path.is_relative_to(context.native_job):
            raise ValueError("derived report must be outside native_job")
        report = path.open("xb")
    try:
        result = native.collect(context.native_job)
        if response_path.read_bytes() != raw:
            raise ValueError("first response bytes changed during collection")
        errors: list[str] = []
        replayed = False
        certificate, candidate = result.get("certificate"), result.get("candidate")
        if certificate is not None and candidate is not None:
            try:
                payload = context.native_payload
                revoked = list(payload["revoked"])
                if result.get("revoked_certificate_sha256"):
                    revoked.append(result["revoked_certificate_sha256"])
                native.verify_certificate(
                    payload["public"],
                    candidate,
                    payload["sealed_target"],
                    certificate,
                    revoked=revoked,
                )
                if certificate["body"]["engine_certificate"]["body"]["answer"] != result.get(
                    "answer"
                ):
                    raise ValueError("result answer differs from replayed certificate")
                replayed = True
            except (KeyError, TypeError, ValueError, native.v1.z3.Z3Exception) as error:
                errors.append(type(error).__name__ + ": " + str(error))
        eligible = result.get("answer") in {"yes", "no"} and not result.get("errors") and replayed
        collected = CollectedJob(
            context, _sha(raw), eligible, replayed, tuple(errors), native.canonical(result)
        )
        if report is not None:
            report.write(native.canonical(collected.derived_outcome))
        return collected
    except Exception as error:
        if report is not None and report.tell() == 0:
            report.write(
                native.canonical(
                    dict(
                        protocol=OUTCOME_PROTOCOL,
                        status="collection_failed",
                        error=type(error).__name__ + ": " + str(error),
                    )
                )
            )
        raise
    finally:
        if report is not None:
            report.close()
