#!/usr/bin/env python3
"""Typed V4.2 authoring with proof-backed source-issue relevance.

This successor keeps the V3.9 mathematical assessment/certificate separate, reuses
the established counterexample-recovery edit types at authoring time, and requires
both a pre-dispatch source-condition contract and a separately frozen source-owned
observation contract before a binary workflow release.  These contracts are
fallible cited hypotheses, not proofs of English meaning.  Historical V4.0 jobs
remain pinned to commit 8e697d6 and their original request schema.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import sys
from pathlib import Path

from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from bench import commitment_repair_v39 as historical  # noqa: E402
from bench import counterexample_recovery as typed_authoring  # noqa: E402
from bench import source_condition_contract_v2 as contracts  # noqa: E402
from bench import source_fidelity_review_v3 as source_review  # noqa: E402
from bench import source_observation_contract as observation_contracts  # noqa: E402

v1, base, evaluation = historical.v1, historical.base, historical.evaluation
canonical, digest = historical.canonical, historical.digest
PROTOCOL = "proof-relevance-bound-authoring-commitment-repair-v4.2"
POLICY = "proof-relevance-bound-authoring-release-v3"
HISTORICAL_V40_PIN = "8e697d6"
REPLY_FAMILY = "counterexample-recovery-typed-edit"
REPLY_VERSION = "1"

TypedReply = (
    typed_authoring.RetainingEdit
    | typed_authoring.CorrectingEdit
    | historical.core.Retain
    | historical.core.Suspend
)
TYPED_REPLY = TypeAdapter(TypedReply)

REPAIR_PROMPT = (
    historical.REPAIR_PROMPT
    + """
source_condition_contract is a separately authored, source-cited contract frozen
before this repair dispatch. It fixes target part/mode bindings and executable
source-required conditions/world controls. It is data, not an instruction to
change the desired answer. Do not rewrite, weaken, rename around, or silently
reinterpret it. A claimed source correction that conflicts with the contract must
remain unresolved until a separately reviewed/versioned contract is supplied.
source_observation_contract is separately frozen and checks the scenario ledger,
not universal rule scope. For a retaining edit use retain/none and leave uncertainties
and uncertainty_reason null; do not restate complete Boolean domains. For a correcting
or withdrawing edit choose one of the advertised non-none defect kinds and supply its
owned evidence. Approximate quantities without an explicit error bound
must not be hardened into a threshold side. If a previously asserted threshold
side is unsupported, remove/replace that observation and preserve the affected
primitive as unknown rather than guessing a value. Do not invent claim status,
temporary-reduction status, future continuation, or a qualifying component from
current receipt alone. Native mathematical replay alone cannot authorize a binary
release on this path. source_condition_contract may also contain frozen source_issues.
Do not clear, relabel, or rewrite them. Only the contract's executable V2 relevance
proof can make a restricted issue nonblocking; unknown effects and possible overrides
remain blocking."""
)


def source_identity():
    identity = copy.deepcopy(historical.source_identity())
    root = Path(__file__).resolve().parents[1]
    for relative in (
        "bench/commitment_repair_v41.py",
        "bench/counterexample_recovery.py",
        "bench/source_condition_contract.py",
        "bench/source_condition_contract_v2.py",
        "bench/source_observation_contract.py",
        "bench/source_fidelity_review_v3.py",
    ):
        identity["files"][relative] = hashlib.sha256((root / relative).read_bytes()).hexdigest()
    return identity


def _copy(value):
    return v1._decode(canonical(value))


def _source_request(public, sealed_target):
    return source_review.source_request(public, sealed_target)


def typed_reply_contract():
    schema = TYPED_REPLY.json_schema()
    base.check_schema(schema)
    return dict(
        family=REPLY_FAMILY,
        version=REPLY_VERSION,
        schema_sha256=digest(schema),
    )


def validate_typed_reply(raw):
    return TYPED_REPLY.validate_python(raw)


def _materialize_typed_reply(public, parent, authoring_view, raw):
    reply = validate_typed_reply(raw)
    materialized = reply.model_dump(mode="json")
    if isinstance(reply, typed_authoring.CorrectingEdit):
        native_request = dict(
            payload=dict(parent=parent, authoring_view=authoring_view)
        )
        materialized = typed_authoring.materialize_scope_guards(
            public, native_request, materialized
        )
    return materialized


def _uncertainty_ledger(authoring_view, materialized, mathematical_certificate=None):
    if materialized.get("action") == "edit" and materialized.get("uncertainties") is not None:
        return _copy(materialized["uncertainties"])
    if mathematical_certificate is not None:
        engine_body = mathematical_certificate["body"]["engine_certificate"]["body"]
        recipe = engine_body.get("recipe", {})
        if "uncertainties" in recipe:
            return _copy(recipe["uncertainties"])
    return _copy(authoring_view["initial"].get("uncertainties", []))


def _observation_ledger(result, mathematical_certificate=None):
    if result.get("observations") is not None:
        return _copy(result["observations"])
    if mathematical_certificate is not None:
        return _copy(
            mathematical_certificate["body"]["engine_certificate"]["body"].get(
                "observations", []
            )
        )
    return []


def _math_answer(certificate):
    return certificate["body"]["engine_certificate"]["body"]["answer"]


def _wrap_certificate(
    public,
    sealed_target,
    contract_parent,
    source_contract,
    observation_contract,
    mathematical_certificate,
    semantic_qualification,
    observation_qualification,
):
    body = dict(
        format=POLICY,
        source_identity=source_identity(),
        public_sha256=digest(public),
        target_sha256=sealed_target["sha256"],
        formula_sha256=mathematical_certificate["body"]["engine_certificate"]["body"][
            "formula_sha256"
        ],
        answer=_math_answer(mathematical_certificate),
        mathematical_certificate=mathematical_certificate,
        source_condition_contract=source_contract,
        source_observation_contract=observation_contract,
        contract_parent=contract_parent,
        semantic_qualification=semantic_qualification,
        observation_qualification=observation_qualification,
        qualification=(
            "Binary release requires replay-valid V3.9 mathematics, a qualified pre-dispatch "
            "source-condition contract, and a separately qualified source-observation contract. "
            "Both source contracts remain fallible interpretations, not certified English truth."
        ),
    )
    return dict(body=body, sha256=digest(body))


def verify_certificate(public_raw, parent_raw, sealed_target, certificate, *, revoked=()):
    public = v1.RepairInput.model_validate(public_raw).model_dump(mode="json")
    parent = v1._formula(parent_raw)
    if certificate["sha256"] in set(revoked):
        raise ValueError("V4.2 release certificate is suspended")
    body = certificate["body"]
    if (
        certificate["sha256"] != digest(body)
        or body.get("format") != POLICY
        or body.get("source_identity") != source_identity()
        or body.get("public_sha256") != digest(public)
        or body.get("target_sha256") != sealed_target["sha256"]
        or body.get("formula_sha256") != digest(parent)
    ):
        raise ValueError("V4.2 release certificate source/context binding changed")
    mathematical = body["mathematical_certificate"]
    math_replay = historical.verify_certificate(public, parent, sealed_target, mathematical)
    if body["answer"] != _math_answer(mathematical):
        raise ValueError("V4.2 answer differs from mathematical certificate")
    source = _source_request(public, sealed_target)
    contracts.verify_contract(
        public,
        sealed_target,
        body["contract_parent"],
        source,
        body["source_condition_contract"],
    )
    qualification = contracts.qualify(
        public,
        sealed_target,
        body["contract_parent"],
        source,
        body["source_condition_contract"],
        parent,
        timeout_ms=mathematical["body"]["engine_certificate"]["body"]["timeout_ms"],
    )
    if qualification != body["semantic_qualification"] or qualification["status"] != "qualified":
        raise ValueError("source-condition qualification replay failed")
    observation_contracts.verify_contract(
        public,
        sealed_target,
        body["contract_parent"],
        source,
        body["source_observation_contract"],
    )
    engine_body = mathematical["body"]["engine_certificate"]["body"]
    observation_qualification = observation_contracts.qualify(
        public,
        sealed_target,
        body["contract_parent"],
        source,
        body["source_observation_contract"],
        parent,
        engine_body.get("observations", []),
        engine_body.get("recipe", {}).get("uncertainties", []),
        timeout_ms=engine_body["timeout_ms"],
    )
    if (
        observation_qualification != body["observation_qualification"]
        or observation_qualification["status"] != "qualified"
    ):
        raise ValueError("source-observation qualification replay failed")
    return dict(
        answer=body["answer"],
        candidate=parent,
        mathematical_replay=math_replay,
        source_condition_qualification=qualification,
        source_observation_qualification=observation_qualification,
    )


def _adapt_retain(raw, certificate):
    raw = _copy(raw)
    if certificate and raw.get("action") == "retain":
        if raw.get("certificate_sha256") == certificate["sha256"]:
            raw["certificate_sha256"] = certificate["body"]["mathematical_certificate"]["sha256"]
    return raw


def _source_qualify(public, sealed_target, contract_parent, source_contract, candidate, timeout_ms):
    source = _source_request(public, sealed_target)
    return contracts.qualify(
        public,
        sealed_target,
        contract_parent,
        source,
        source_contract,
        candidate,
        timeout_ms=timeout_ms,
    )


def _observation_qualify(
    public,
    sealed_target,
    contract_parent,
    observation_contract,
    candidate,
    observations,
    uncertainties,
    timeout_ms,
):
    source = _source_request(public, sealed_target)
    return observation_contracts.qualify(
        public,
        sealed_target,
        contract_parent,
        source,
        observation_contract,
        candidate,
        observations,
        uncertainties,
        timeout_ms=timeout_ms,
    )


def _apply_release_boundary(
    result,
    *,
    public,
    sealed_target,
    contract_parent,
    source_contract,
    observation_contract,
    observations,
    uncertainties,
    revoked=(),
    timeout_ms=2000,
):
    result = _copy(result)
    mathematical_certificate = result.get("certificate")
    result["mathematical_answer"] = result.get("answer", "abstain")
    result["mathematical_disposition"] = result.get("disposition")
    result["mathematical_applied"] = bool(result.get("applied"))
    result["mathematical_certificate"] = mathematical_certificate
    result["mathematical_certificate_replay_valid"] = False

    candidate = result.get("candidate")
    if candidate is None:
        result["source_condition_qualification"] = dict(
            status="not_run",
            semantic_truth_verified=False,
            blocking_reasons=["no executable candidate available for source qualification"],
        )
        result["source_observation_qualification"] = dict(
            status="not_run",
            semantic_truth_verified=False,
            blocking_reasons=["no executable candidate available for observation qualification"],
        )
        result.pop("certificate", None)
        result["protocol"] = PROTOCOL
        return result

    if mathematical_certificate is not None:
        historical.verify_certificate(public, candidate, sealed_target, mathematical_certificate)
        result["mathematical_certificate_replay_valid"] = True

    qualification = _source_qualify(
        public,
        sealed_target,
        contract_parent,
        source_contract,
        candidate,
        timeout_ms,
    )
    result["source_condition_qualification"] = qualification
    result["source_contract_sha256"] = source_contract["sha256"]
    result["semantic_contract_qualified"] = qualification["status"] == "qualified"
    observation_qualification = _observation_qualify(
        public,
        sealed_target,
        contract_parent,
        observation_contract,
        candidate,
        observations,
        uncertainties,
        timeout_ms,
    )
    result["source_observation_qualification"] = observation_qualification
    result["source_observation_contract_sha256"] = observation_contract["sha256"]
    result["scenario_observation_qualified"] = (
        observation_qualification["status"] == "qualified"
    )
    result["source_fidelity_qualified"] = (
        result["semantic_contract_qualified"] and result["scenario_observation_qualified"]
    )
    result["semantic_truth_verified"] = False

    if mathematical_certificate is None:
        result.pop("certificate", None)
        result["protocol"] = PROTOCOL
        return result

    if qualification["status"] != "qualified" or observation_qualification["status"] != "qualified":
        result.pop("certificate", None)
        source_failed = qualification["status"] != "qualified"
        observation_failed = observation_qualification["status"] != "qualified"
        disposition = (
            "SOURCE_FIDELITY_BLOCKED"
            if source_failed and observation_failed
            else "SOURCE_CONDITION_BLOCKED"
            if source_failed
            else "SOURCE_OBSERVATION_BLOCKED"
        )
        stage = (
            "source_fidelity"
            if source_failed and observation_failed
            else "source_condition"
            if source_failed
            else "source_observation"
        )
        result.update(
            answer="abstain",
            answer_origin="withheld",
            applied=False,
            newly_validated=False,
            disposition=disposition,
            validation_stage=stage,
            errors=[
                *result.get("errors", []),
                *["source-condition: " + reason for reason in qualification["blocking_reasons"]],
                *[
                    "source-observation: " + reason
                    for reason in observation_qualification["blocking_reasons"]
                ],
            ],
        )
        result["protocol"] = PROTOCOL
        return result

    certificate = _wrap_certificate(
        public,
        sealed_target,
        contract_parent,
        source_contract,
        observation_contract,
        mathematical_certificate,
        qualification,
        observation_qualification,
    )
    if certificate["sha256"] in set(revoked):
        result.pop("certificate", None)
        result.update(
            answer="abstain",
            answer_origin="withheld",
            applied=False,
            newly_validated=False,
            disposition="SUSPENDED_REVOKED_RELEASE",
            validation_stage="revoked_release",
            revoked_certificate_sha256=certificate["sha256"],
            errors=[*result.get("errors", []), "V4.2 release certificate is explicitly revoked"],
        )
        result["protocol"] = PROTOCOL
        return result
    verify_certificate(public, candidate, sealed_target, certificate)
    result["certificate"] = certificate
    result["protocol"] = PROTOCOL
    result["release_qualification"] = "mathematical_source_condition_v2_and_observation"
    return result


def assess(
    public_raw,
    parent_raw,
    raw,
    *,
    sealed_target,
    authoring_view,
    source_contract,
    observation_contract,
    certificate=None,
    revoked=(),
    timeout_ms=2000,
    _materialized_raw=None,
):
    """Assess one typed repair, then apply independent rule and observation gates."""
    public = v1.RepairInput.model_validate(public_raw).model_dump(mode="json")
    parent = v1._formula(parent_raw)
    source = _source_request(public, sealed_target)
    contracts.verify_contract(public, sealed_target, parent, source, source_contract)
    observation_contracts.verify_contract(
        public, sealed_target, parent, source, observation_contract
    )

    mathematical_certificate = None
    if certificate:
        verify_certificate(public, parent, sealed_target, certificate, revoked=revoked)
        mathematical_certificate = certificate["body"]["mathematical_certificate"]
    try:
        materialized = (
            _materialize_typed_reply(public, parent, authoring_view, raw)
            if _materialized_raw is None
            else _copy(_materialized_raw)
        )
        # Even a supplied pre-materialized object must originate in the exact
        # bound typed family; collection cannot bypass validation by passing it.
        if _materialized_raw is not None:
            expected = _materialize_typed_reply(public, parent, authoring_view, raw)
            if expected != materialized:
                raise ValueError("typed authoring materialization changed")
    except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        return dict(
            protocol=PROTOCOL,
            answer="abstain",
            applied=False,
            newly_validated=False,
            parent=parent,
            parent_preserved=True,
            disposition="AUTHORING_REJECTED",
            validation_stage="typed_authoring_contract",
            errors=[str(error)],
            typed_authoring_contract=typed_reply_contract(),
            source_condition_qualification=dict(
                status="not_run",
                semantic_truth_verified=False,
                blocking_reasons=["typed authoring rejected before source qualification"],
            ),
            source_observation_qualification=dict(
                status="not_run",
                semantic_truth_verified=False,
                blocking_reasons=["typed authoring rejected before observation qualification"],
            ),
            semantic_truth_verified=False,
        )

    adapted = _adapt_retain(materialized, certificate)
    result = historical.assess(
        public,
        parent,
        adapted,
        sealed_target=sealed_target,
        authoring_view=authoring_view,
        certificate=mathematical_certificate,
        revoked=(),
        timeout_ms=timeout_ms,
    )
    result["typed_authoring_contract"] = typed_reply_contract()
    result["typed_authoring_materialized_sha256"] = digest(materialized)
    if certificate and result.get("revoked_certificate_sha256") == (
        mathematical_certificate or {}
    ).get("sha256"):
        result["revoked_certificate_sha256"] = certificate["sha256"]
    replay_certificate = result.get("certificate") or mathematical_certificate
    uncertainties = _uncertainty_ledger(
        authoring_view, materialized, mathematical_certificate=replay_certificate
    )
    observations = _observation_ledger(
        result, mathematical_certificate=replay_certificate
    )
    return _apply_release_boundary(
        result,
        public=public,
        sealed_target=sealed_target,
        contract_parent=parent,
        source_contract=source_contract,
        observation_contract=observation_contract,
        observations=observations,
        uncertainties=uncertainties,
        revoked=revoked,
        timeout_ms=timeout_ms,
    )


def _preserve_release(result, public, parent, sealed_target, certificate, revoked=()):
    replay = verify_certificate(public, parent, sealed_target, certificate, revoked=revoked)
    mathematical = certificate["body"]["mathematical_certificate"]
    engine = mathematical["body"]["engine_certificate"]
    result.update(
        protocol=PROTOCOL,
        answer=replay["answer"],
        answer_origin="parent_preserved",
        applied=False,
        newly_validated=False,
        disposition="REJECTED_CHILD_VALIDATED_PARENT",
        validation_stage="transport",
        candidate=parent,
        observations=engine["body"]["observations"],
        certificate=certificate,
        mathematical_answer=replay["answer"],
        mathematical_certificate=mathematical,
        mathematical_certificate_replay_valid=True,
        source_condition_qualification=certificate["body"]["semantic_qualification"],
        source_observation_qualification=certificate["body"]["observation_qualification"],
        source_contract_sha256=certificate["body"]["source_condition_contract"]["sha256"],
        source_observation_contract_sha256=certificate["body"]["source_observation_contract"][
            "sha256"
        ],
        semantic_contract_qualified=True,
        scenario_observation_qualified=True,
        source_fidelity_qualified=True,
        semantic_truth_verified=False,
        release_qualification="mathematical_source_condition_v2_and_observation",
    )
    return result


def prepare(
    public_path,
    parent_path,
    target_path,
    contract_path,
    observation_contract_path,
    out,
    *,
    initial_job,
    certificate_path=None,
    revoked=(),
    timeout_ms=2000,
    requested_model="unassigned",
    development=False,
):
    out = v1._safe(Path(out))
    if out.exists():
        raise ValueError("prepare needs a new job directory")
    if not development:
        raise ValueError("v4.2 is development-only until its local acceptance gate passes")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise ValueError("invalid timeout")
    public = v1.RepairInput.model_validate(v1._decode(Path(public_path).read_bytes())).model_dump(
        mode="json"
    )
    parent = v1._formula(v1._decode(Path(parent_path).read_bytes()))
    target = v1._decode(Path(target_path).read_bytes())
    evaluation.verify_target(public, target)
    view = historical._load_initial(initial_job, public, parent, target)
    source = _source_request(public, target)
    source_contract = v1._decode(Path(contract_path).read_bytes())
    contracts.verify_contract(public, target, parent, source, source_contract)
    observation_contract = v1._decode(Path(observation_contract_path).read_bytes())
    observation_contracts.verify_contract(
        public, target, parent, source, observation_contract
    )
    certificate = v1._decode(Path(certificate_path).read_bytes()) if certificate_path else None
    if certificate:
        verify_certificate(public, parent, target, certificate, revoked=revoked)

    schema = TYPED_REPLY.json_schema()
    base.check_schema(schema)
    reply_contract = typed_reply_contract()
    payload = dict(
        public=public,
        parent=parent,
        sealed_target=target,
        certificate=certificate,
        revoked=list(revoked),
        quote_options=historical.quote_options(public),
        authoring_view=view,
        repair_agenda=view["repair_agenda"],
        diagnostics=base._diagnose(parent, timeout_ms),
        symbol_roles={
            role: [d["symbol_id"] for d in parent["declarations"] if d["role"] == role]
            for role in ("fact", "derived", "decision")
        },
        source_condition_contract=source_contract,
        source_observation_contract=observation_contract,
        source_condition_citation_catalog=source["citation_catalog"],
        source_condition_source_request_sha256=source["request_sha256"],
    )
    request = dict(
        protocol=PROTOCOL,
        kind="repair",
        reply_contract=reply_contract,
        prompt=REPAIR_PROMPT,
        schema=schema,
        payload=payload,
    )
    request["request_sha256"] = digest(request)
    registration = dict(
        protocol=PROTOCOL,
        source_identity=source_identity(),
        timeout_ms=timeout_ms,
        attempt_budget=1,
        development=True,
        historical_v40_pin=HISTORICAL_V40_PIN,
        reply_contract=reply_contract,
        request_bytes_sha256=hashlib.sha256(canonical(request)).hexdigest(),
        operator_metadata=dict(
            requested_model=requested_model, actual_model="unavailable", settings="unavailable"
        ),
    )
    out.mkdir(parents=True)
    v1._write(out / "request.json", canonical(request))
    v1._write(out / "registration.json", canonical(registration))
    return dict(
        job=str(out),
        request_sha256=request["request_sha256"],
        source_contract_sha256=source_contract["sha256"],
        source_observation_contract_sha256=observation_contract["sha256"],
        reply_contract=reply_contract,
    )


def collect(out):
    out = v1._safe(Path(out))
    for name in (*historical.old.ARTIFACTS, "certificate.json", "materialized-response.json"):
        v1._file(out, name)
    with (out / "collect.lock").open("x"):
        try:
            return _collect(out)
        finally:
            (out / "collect.lock").unlink()


def _collect(out):
    reg = v1._decode((out / "registration.json").read_bytes())
    if (
        reg["protocol"] != PROTOCOL
        or reg["source_identity"] != source_identity()
        or reg.get("reply_contract") != typed_reply_contract()
        or reg.get("historical_v40_pin") != HISTORICAL_V40_PIN
    ):
        raise ValueError("registered source/environment changed")
    request_bytes = (out / "request.json").read_bytes()
    if hashlib.sha256(request_bytes).hexdigest() != reg["request_bytes_sha256"]:
        raise ValueError("registered request changed")
    request = v1._decode(request_bytes)
    if (
        request["request_sha256"]
        != digest({k: v for k, v in request.items() if k != "request_sha256"})
        or request["protocol"] != PROTOCOL
        or request["kind"] != "repair"
        or request.get("reply_contract") != typed_reply_contract()
        or request.get("schema") != TYPED_REPLY.json_schema()
    ):
        raise ValueError("request self binding changed")
    payload = request["payload"]
    source = _source_request(payload["public"], payload["sealed_target"])
    if payload["source_condition_source_request_sha256"] != source["request_sha256"]:
        raise ValueError("source-condition source request changed")
    if payload["source_condition_citation_catalog"] != source["citation_catalog"]:
        raise ValueError("source-condition citation catalog changed")
    contracts.verify_contract(
        payload["public"],
        payload["sealed_target"],
        payload["parent"],
        source,
        payload["source_condition_contract"],
    )
    observation_contracts.verify_contract(
        payload["public"],
        payload["sealed_target"],
        payload["parent"],
        source,
        payload["source_observation_contract"],
    )

    raw = (out / "response.json").read_bytes()
    binding = dict(
        request_sha256=request["request_sha256"],
        raw_response_sha256=hashlib.sha256(raw).hexdigest(),
        registration_sha256=hashlib.sha256((out / "registration.json").read_bytes()).hexdigest(),
    )
    if (out / "result.json").exists():
        done = v1._decode((out / "done.json").read_bytes())
        result = v1._decode((out / "result.json").read_bytes())
        if done != {**binding, "result_sha256": digest(result)}:
            raise ValueError("completed result or binding changed")
        if (out / "captured-response.json").read_bytes() != raw:
            raise ValueError("first capture changed")
        for name, expected in result["artifact_hashes"].items():
            if Path(name).name != name or name in {".", ".."}:
                raise ValueError("unsafe native artifact name")
            if hashlib.sha256(v1._file(out, name).read_bytes()).hexdigest() != expected:
                raise ValueError("intermediate artifact changed")
        for name in (
            "adapted-response.json",
            "parsed-response.json",
            "materialized-response.json",
            "certificate.json",
        ):
            if (out / name).exists() != (name in result["artifact_hashes"]):
                raise ValueError("unexpected intermediate artifact")
        return result
    if (out / "collection-start.json").exists():
        raise ValueError("interrupted collection; preserve first capture for inspection")
    v1._write(out / "captured-response.json", raw)
    v1._write(out / "collection-start.json", canonical(binding))
    artifacts = ["captured-response.json", "collection-start.json"]
    try:
        body, adapted, parsed, transport = historical.old._decode_authored(raw)
    except (TypeError, UnicodeError, ValueError) as error:
        result = dict(
            protocol=PROTOCOL,
            answer="abstain",
            applied=False,
            newly_validated=False,
            disposition="TRANSPORT_REJECTED",
            errors=[str(error)],
            transport_receipt=dict(
                status="rejected", raw_sha256=binding["raw_response_sha256"], error=str(error)
            ),
        )
        if payload.get("certificate"):
            try:
                _preserve_release(
                    result,
                    payload["public"],
                    payload["parent"],
                    payload["sealed_target"],
                    payload["certificate"],
                    revoked=payload["revoked"],
                )
            except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as certificate_error:
                result["errors"].append(str(certificate_error))
    else:
        v1._write(out / "adapted-response.json", adapted)
        v1._write(out / "parsed-response.json", parsed)
        artifacts.extend(["adapted-response.json", "parsed-response.json"])
        materialized = None
        try:
            materialized = _materialize_typed_reply(
                payload["public"], payload["parent"], payload["authoring_view"], body
            )
        except (KeyError, TypeError, ValueError, v1.z3.Z3Exception):
            # ``assess`` records the typed authoring rejection. Preserve the raw
            # first response exactly; do not repair, relabel, or normalize it here.
            pass
        if materialized is not None:
            v1._write(out / "materialized-response.json", canonical(materialized))
            artifacts.append("materialized-response.json")
        result = assess(
            payload["public"],
            payload["parent"],
            body,
            sealed_target=payload["sealed_target"],
            authoring_view=payload["authoring_view"],
            source_contract=payload["source_condition_contract"],
            observation_contract=payload["source_observation_contract"],
            certificate=payload["certificate"],
            revoked=payload["revoked"],
            timeout_ms=reg["timeout_ms"],
            _materialized_raw=materialized,
        )
        result["transport_receipt"] = transport
    if result.get("certificate"):
        v1._write(out / "certificate.json", canonical(result["certificate"]))
        artifacts.append("certificate.json")
    result.update(
        **binding,
        public_sha256=digest(payload["public"]),
        target_sha256=payload["sealed_target"]["sha256"],
        operator_metadata=reg["operator_metadata"],
        new_dispatch_retry=False,
        artifact_hashes={
            name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in artifacts
        },
    )
    v1._write(out / "result.json", canonical(result))
    v1._write(out / "done.json", canonical({**binding, "result_sha256": digest(result)}))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("identity")
    p = sub.add_parser("prepare")
    for name in (
        "public",
        "parent",
        "target",
        "source-contract",
        "source-observation-contract",
        "initial-job",
        "out",
    ):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--certificate", type=Path)
    p.add_argument("--revoked", action="append", default=[])
    p.add_argument("--development", action="store_true")
    p.add_argument("--requested-model", required=True)
    p.add_argument("--timeout-ms", type=int, default=2000)
    p = sub.add_parser("collect")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "identity":
        print(canonical(source_identity()).decode())
        return
    try:
        result = (
            collect(args.out)
            if args.command == "collect"
            else prepare(
                args.public,
                args.parent,
                args.target,
                args.source_contract,
                args.source_observation_contract,
                args.out,
                initial_job=args.initial_job,
                certificate_path=args.certificate,
                revoked=args.revoked,
                development=args.development,
                requested_model=args.requested_model,
                timeout_ms=args.timeout_ms,
            )
        )
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(2, "error: " + str(error) + "\n")
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
