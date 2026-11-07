#!/usr/bin/env python3
"""Prepare and collect a source challenge followed by a minimal native repair.

No models are dispatched here. Each stage consumes one immutable first response.
Challenges and their cited rebuttals remain fallible source interpretations; only
the unchanged native engine can grant mathematical release authority.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend"), str(ROOT / "bench")]

from pydantic import Field, TypeAdapter  # noqa: E402

from bench import commitment_repair_v39 as native  # noqa: E402
from bench import model_job_requests_v2 as jobs  # noqa: E402

FORMAT = "source-counterexample-recovery-v1"


class Finding(native.v1.Record):
    finding_id: str = Field(min_length=1)
    kind: Literal["opposing_route", "irrelevant_blocker"]
    route: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    policy_evidence: tuple[native.v31.PolicyQuote, ...] = Field(min_length=1)
    case_evidence: tuple[native.v31.ObservationQuote, ...] = ()
    missing_facts: tuple[str, ...] = ()


class Challenge(native.v1.Record):
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    rationale: str = Field(min_length=1)
    findings: tuple[Finding, ...] = ()


class RetainingEdit(native.Edit):
    intent: Literal["retain"]
    defect_kind: Literal["none"]
    uncertainties: None = None
    uncertainty_reason: None = None


class ScopeGuard(native.v1.Record):
    rule_id: str = Field(min_length=1)
    condition: native.v1.Expr
    reason: str = Field(min_length=1)
    evidence: tuple[native.v31.PolicyQuote, ...] = Field(min_length=1)


class CorrectingEdit(native.Edit):
    intent: Literal["correct", "withdraw"]
    defect_kind: Literal["query_meaning", "source_semantics", "source_scope", "observation_support"]
    evidence: tuple[native.base.Quote, ...] = Field(min_length=1)
    scope_guards: tuple[ScopeGuard, ...] = ()


EDIT = TypeAdapter(RetainingEdit | CorrectingEdit)


class Resolution(native.v1.Record):
    finding_id: str = Field(min_length=1)
    disposition: Literal["not_applicable", "already_guarded", "corrected", "unresolved"]
    reason: str = Field(min_length=1)
    policy_evidence: tuple[native.v31.PolicyQuote, ...] = Field(min_length=1)
    case_evidence: tuple[native.v31.ObservationQuote, ...] = ()


class Repair(native.v1.Record):
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    proposal: RetainingEdit | CorrectingEdit | native.core.Retain | native.core.Suspend
    resolutions: tuple[Resolution, ...] = ()


def read(path):
    return native.v1._decode(Path(path).read_bytes())


def write(path, value):
    native.v1._write(Path(path), native.canonical(value))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def identity():
    return dict(
        native=native.source_identity(),
        collector_sha256=sha(jobs.__file__),
        implementation_sha256=sha(__file__),
    )


def _seal(value):
    return {**value, "request_sha256": native.digest(value)}


def _request(directory):
    request = read(native.v1._file(directory, "request.json"))
    if request.get("request_sha256") != native.digest(
        {k: v for k, v in request.items() if k != "request_sha256"}
    ):
        raise ValueError("request self binding changed")
    return request


def _bindings(paths):
    return {str(Path(p).resolve()): sha(p) for p in paths}


def _verify_bindings(values):
    for filename, expected in values.items():
        path = native.v1._file(Path(filename).parent, Path(filename).name)
        if sha(path) != expected:
            raise ValueError("bound input changed: " + filename)


def _registration(out):
    out = native.v1._safe(Path(out))
    registration = read(native.v1._file(out, "registration.json"))
    if registration["format"] != FORMAT or registration["identity"] != identity():
        raise ValueError("registered recovery runtime changed")
    _verify_bindings(registration["bindings"])
    return registration


def _capture(directory):
    raw = native.v1._file(directory, "response.json").read_bytes()
    native.v1._write(directory / "captured-response.json", raw)
    return raw


def _check_challenge(out):
    registration = _registration(out)
    request = _request(out / "challenge")
    raw = _capture(out / "challenge")
    response = Challenge.model_validate(native.v1._decode(raw))
    if response.request_sha256 != request["request_sha256"]:
        raise ValueError("challenge belongs to another request")
    ids = [f.finding_id for f in response.findings]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate challenge finding")
    native.base.resolve_quotes(request["payload"]["public"], response.model_dump(mode="json"))
    write(out / "challenge" / "parsed-response.json", response.model_dump(mode="json"))
    return registration, request, response


def prepare(public_path, target_path, initial_job, out, *, requested_model, timeout_ms=2000):
    """Freeze a source-only challenge and a native repair; no fallback or dispatch."""
    out = native.v1._safe(Path(out))
    if out.exists():
        raise ValueError("recovery requires a new directory")
    initial_job = native.v1._safe(Path(initial_job))
    public = native.v1.RepairInput.model_validate(read(public_path)).model_dump(mode="json")
    target = read(target_path)
    native.evaluation.verify_target(public, target)
    initial_result = read(native.v1._file(initial_job, "result.json"))
    parent = native.v1._formula(initial_result["candidate"])
    view = native._load_initial(initial_job, public, parent, target)
    certificate = initial_result.get("certificate")
    if certificate is not None:
        native.verify_certificate(public, parent, target, certificate)
    out.mkdir(parents=True)
    for name, value in ("public", public), ("target", target), ("parent", parent):
        write(out / (name + ".json"), value)
    if certificate is not None:
        write(out / "parent-certificate.json", certificate)
    native.prepare(
        out / "public.json",
        out / "parent.json",
        out / "target.json",
        out / "native",
        initial_job=initial_job,
        certificate_path=out / "parent-certificate.json" if certificate else None,
        requested_model=requested_model,
        timeout_ms=timeout_ms,
        development=True,
    )
    directory = out / "challenge"
    directory.mkdir()
    request = _seal(
        dict(
            format=FORMAT,
            stage="source_challenge",
            prompt=(
                "Search the supplied source for a concrete route that could contradict the "
                "proposed answer. Check applicability, exceptions, new versus continuing "
                "status, actors, time and modality. Explain which supplied facts establish "
                "or exclude that route and which facts remain unknown. For an abstention, "
                "also check whether its named unknown actually changes the fixed question's "
                "answer. Cite exact policy and case text. Do not invent observations, infer "
                "bounds for approximate quantities or change the target. An absence of a "
                "found counterexample does not certify completeness. Return only the "
                "Challenge object, echoing this request_sha256. No labels or prior program "
                "are supplied; the proposed answer is a fallible hypothesis."
            ),
            schema=Challenge.model_json_schema(),
            payload=dict(
                public=public,
                sealed_target=target,
                proposed_answer=initial_result["answer"],
                uncertainties=view["initial"].get("uncertainties", []),
            ),
        )
    )
    write(directory / "request.json", request)
    paths = [out / (name + ".json") for name in ("public", "target", "parent")]
    paths.extend(
        [
            directory / "request.json",
            out / "native" / "request.json",
            out / "native" / "registration.json",
        ]
    )
    if certificate is not None:
        paths.append(out / "parent-certificate.json")
    paths.extend(initial_job / name for name in view["initial_bundle_hashes"])
    registration = dict(
        format=FORMAT,
        identity=identity(),
        requested_model=requested_model,
        stages=dict(source_challenge=1, minimal_repair=1),
        maximum_first_responses=2,
        qualification="Development only. Cited model interpretations are not source truth.",
        bindings=_bindings(paths),
    )
    write(out / "registration.json", registration)
    return dict(directory=str(out), challenge_request=str(directory / "request.json"))


def prepare_repair(out):
    """Bind the first challenge into the actual second-stage model request."""
    out = native.v1._safe(Path(out))
    _, _, challenge = _check_challenge(out)
    directory = out / "repair"
    directory.mkdir(exist_ok=True)
    native_request = read(out / "native" / "request.json")
    request = _seal(
        dict(
            format=FORMAT,
            stage="minimal_repair",
            prompt=(
                "Use the bound source challenge as fallible diagnostic evidence. Resolve "
                "each finding explicitly with owned citations, or suspend. Preserve facts, "
                "target and untouched rules. A relevant unresolved opposing route must "
                "prevent a binary answer. A cited rebuttal may explain that a route is "
                "not applicable or already guarded; a corrected finding requires an edit "
                "and fresh native assessment. Bare retention is not a resolution. Return "
                "only Repair, echoing this request_sha256. Allowed proposals: typed edit, "
                "retain or suspend; never full patch. The nested native_request is context; "
                "only this outer Repair schema is accepted. For a structural declaration addition "
                "that preserves meaning use intent retain and defect_kind none. A semantic "
                "correction/withdrawal requires a non-none defect and cited evidence. Code "
                "preserves the uncertainty ledger for retain edits; do not clear or restate it. "
                "Declare an already named unknown without asserting its value when only its "
                "declaration is missing. For an overbroad rule use scope_guards with a cited "
                "applicability condition; code preserves the original assertion inside that "
                "condition. This is a source_scope correction. A withdrawn observation alone "
                "does not repair a missing policy exception. Keep eligibility distinct from "
                "hypothetical possibility; a query correction must still match the frozen target. "
                "Code derives edit receipts. Neither the challenge nor your resolution grants "
                "source truth or release authority; the complete child is validated."
            ),
            schema=Repair.model_json_schema(),
            payload=dict(
                native_request=native_request, challenge=challenge.model_dump(mode="json")
            ),
        )
    )
    write(directory / "request.json", request)
    write(
        directory / "bindings.json",
        _bindings(
            [
                out / "registration.json",
                out / "challenge" / "request.json",
                out / "challenge" / "response.json",
                out / "challenge" / "captured-response.json",
                out / "challenge" / "parsed-response.json",
                out / "native" / "request.json",
                out / "native" / "registration.json",
                directory / "request.json",
            ]
        ),
    )
    return dict(directory=str(out), repair_request=str(directory / "request.json"))


def materialize_scope_guards(public, native_request, proposal):
    """Wrap explicitly selected rules in owned scope conditions, without new facts."""
    proposal = native._copy(proposal)
    guards = proposal.pop("scope_guards", [])
    if not guards:
        return proposal
    if proposal["intent"] != "correct" or proposal["defect_kind"] != "source_scope":
        raise ValueError("scope guards require an explicit source_scope correction")
    native.base.resolve_quotes(public, guards)
    initial = native_request["payload"]["authoring_view"]["initial"]
    declarations = {d["symbol_id"]: d for d in native_request["payload"]["parent"]["declarations"]}
    for operation in proposal["declaration_operations"]:
        if operation["operation"] == "remove":
            declarations.pop(operation["symbol_id"], None)
        else:
            declaration = operation["declaration"]
            declarations[declaration["symbol_id"]] = declaration
    rules = {rule["rule_id"]: rule for rule in initial["rules"]}
    touched = {
        op.get("rule_id", op.get("rule", {}).get("rule_id")) for op in proposal["rule_operations"]
    }
    for guard in guards:
        rid = guard["rule_id"]
        if rid not in rules or rid in touched:
            raise ValueError("scope guard names a missing or already edited rule")
        refs = native.v1.refs(guard["condition"])
        forbidden = set(native_request["payload"]["parent"]["outputs"])
        forbidden |= native.v1.refs(native_request["payload"]["parent"]["query"])
        if not refs or refs & forbidden:
            raise ValueError("scope guard needs a circumstance, not a constant or target output")
        # Check possibility over declared domains, without scenario observations
        # or old policy rules: an applicable guard can be false in this case.
        scope = native._copy(native_request["payload"]["parent"])
        scope.update(
            declarations=list(declarations.values()),
            rules=[],
            premise=dict(op="bool", bool_value=True),
            query=guard["condition"],
        )
        logic = native.v1.Logic(scope, native_request["payload"]["authoring_view"]["timeout_ms"])
        if any(
            logic.check(polarity)["status"] != "sat"
            for polarity in (logic.query, native.v1.z3.Not(logic.query))
        ):
            raise ValueError("scope guard must admit both polarities within declared domains")
        touched.add(rid)
        rule = native._copy(rules[rid])
        rule["assertion"] = dict(
            op="implies", antecedent=guard["condition"], consequent=rule["assertion"]
        )
        rule["evidence"] = [*rule["evidence"], *guard["evidence"]]
        proposal["rule_operations"].append(
            dict(operation="replace", rule=rule, reason=guard["reason"])
        )
    return proposal


def collect(out):
    """Freeze and validate outer first bytes; derive the native proposal explicitly."""
    out = native.v1._safe(Path(out))
    prepare_repair(out)  # Reconstruct, rather than trust the editable binding sidecar.
    registration, _, challenge = _check_challenge(out)
    _verify_bindings(read(native.v1._file(out / "repair", "bindings.json")))
    request = _request(out / "repair")
    raw = _capture(out / "repair")
    response = Repair.model_validate(native.v1._decode(raw))
    if response.request_sha256 != request["request_sha256"]:
        raise ValueError("repair belongs to another request")
    native.base.resolve_quotes(read(out / "public.json"), response.model_dump(mode="json"))
    findings = {f.finding_id: f for f in challenge.findings}
    resolutions = {r.finding_id: r for r in response.resolutions}
    if len(resolutions) != len(response.resolutions) or set(resolutions) != set(findings):
        raise ValueError("every challenge finding requires exactly one resolution")
    proposal = materialize_scope_guards(
        read(out / "public.json"),
        read(out / "native" / "request.json"),
        response.proposal.model_dump(mode="json"),
    )
    unresolved = any(r.disposition == "unresolved" for r in resolutions.values())
    corrected = any(r.disposition == "corrected" for r in resolutions.values())
    if corrected and proposal["action"] != "edit":
        raise ValueError("corrected finding requires a typed edit and new native assessment")
    if (
        corrected
        and not any(
            proposal.get(k)
            for k in (
                "declaration_operations",
                "rule_operations",
                "observation_operations",
                "query_operations",
            )
        )
        and proposal.get("uncertainties") is None
    ):
        raise ValueError("corrected finding requires an actual program or uncertainty edit")
    write(out / "repair" / "parsed-response.json", response.model_dump(mode="json"))
    if unresolved and proposal["action"] != "suspend":
        result = dict(
            answer="abstain",
            certified=False,
            disposition="UNRESOLVED_SOURCE_CHALLENGE",
            native_collected=False,
        )
    else:
        native_raw = native.canonical(proposal)
        native.v1._write(out / "native" / "response.json", native_raw)
        context = jobs.load_job_requests(
            native_job=out / "native",
            model_request_path=out / "native" / "request.json",
            native_request_path=out / "native" / "request.json",
            expected_model_request_sha256=registration["bindings"][
                str((out / "native" / "request.json").resolve())
            ],
            expected_registration_sha256=registration["bindings"][
                str((out / "native" / "registration.json").resolve())
            ],
        )
        collected = jobs.collect_job(context)
        native_result = collected.native_result
        if corrected:
            parent = read(out / "parent.json")
            child = native_result.get("candidate") or parent
            changed_program = any(
                child.get(k) != parent.get(k) for k in ("declarations", "rules", "premise", "query")
            )
            initial = context.native_payload["authoring_view"]["initial"]
            changed_uncertainty = proposal.get("uncertainties") is not None and proposal[
                "uncertainties"
            ] != initial.get("uncertainties", [])
            if not changed_program and not changed_uncertainty:
                raise ValueError("corrected finding did not change the program or uncertainty")
        result = dict(
            answer=native_result["answer"] if collected.binary_review_eligible else "abstain",
            certified=collected.binary_review_eligible,
            disposition=native_result["disposition"],
            native_collected=True,
            native_result_sha256=sha(out / "native" / "result.json"),
            derived_native_proposal_sha256=hashlib.sha256(native_raw).hexdigest(),
            native_errors=native_result.get("errors", []),
        )
    result.update(
        outer_raw_sha256=hashlib.sha256(raw).hexdigest(),
        repair_request_sha256=sha(out / "repair" / "request.json"),
        challenge_raw_sha256=sha(out / "challenge" / "response.json"),
        resolution_qualification="Cited fallible source interpretations, not English truth certification.",
    )
    write(out / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("prepare")
    for name in ("public", "target", "initial-job", "out"):
        p.add_argument("--" + name, required=True, type=Path)
    p.add_argument("--requested-model", required=True)
    p = commands.add_parser("prepare-repair")
    p.add_argument("--out", type=Path, required=True)
    p = commands.add_parser("collect")
    p.add_argument("--out", type=Path, required=True)
    args = vars(parser.parse_args())
    command = args.pop("command")
    try:
        if command == "prepare":
            args["public_path"] = args.pop("public")
            args["target_path"] = args.pop("target")
            result = prepare(**args)
        elif command == "prepare-repair":
            result = prepare_repair(**args)
        else:
            result = collect(**args)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(2, "error: " + str(error) + "\n")
    print(native.canonical(result).decode())


if __name__ == "__main__":
    main()
