#!/usr/bin/env python3
"""Thin, offline three-arm recovery comparison using the existing v3.9 engine.

This module never calls a model. Prepare requests, save one first response per
arm, then collect all arms before supplying references to the scorer. Historical
initials may be separately revalidated by the caller; foreign certificates never
authorize a native edit. Direct source answers remain explicitly uncertified.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend"), str(ROOT / "bench")]

from pydantic import Field  # noqa: E402

from bench import commitment_repair_v39 as native  # noqa: E402
from bench import model_job_requests_v2 as native_jobs  # noqa: E402

ARMS = ("targeted", "reconstruction", "direct")
FORMAT = "native-recovery-comparison-v1"


class Citation(native.v1.Record):
    source: Literal["policy_text", "question", "scenario"]
    quote: str = Field(min_length=1)


class DirectAnswer(native.v1.Record):
    answer: Literal["yes", "no", "abstain"]
    rationale: str = Field(min_length=1)
    evidence: tuple[Citation, ...] = Field(min_length=1)


def read(path):
    return native.v1._decode(Path(path).read_bytes())


def write(path, value):
    native.v1._write(Path(path), native.canonical(value))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _eligible_initial(initial_job, public, target):
    """Return only a same-runtime, fully replayed candidate and its authority."""
    if initial_job is None:
        return None, None, "No valid initial bundle supplied; reconstruct from public input."
    try:
        directory = native.v1._safe(Path(initial_job))
        result = read(native.v1._file(directory, "result.json"))
        parent = native.v1._formula(result["candidate"])
        native._load_initial(directory, public, parent, target)
        certificate = result.get("certificate")
        if certificate is not None:
            native.verify_certificate(public, parent, target, certificate)
        return parent, certificate, "Same-runtime initial replay passed; native edit permitted."
    except (KeyError, TypeError, ValueError, OSError, native.v1.z3.Z3Exception) as error:
        return None, None, "Initial bundle ineligible; fresh reconstruction: " + str(error)


def prepare_case(
    public_path,
    target_path,
    out,
    *,
    case_id,
    requested_model,
    initial_job=None,
    timeout_ms=2000,
):
    """Freeze three one-response arms. No reference or desired answer is accepted."""
    out = native.v1._safe(Path(out))
    if out.exists():
        raise ValueError("comparison requires a new directory")
    if not isinstance(case_id, str) or not case_id:
        raise ValueError("case_id must be nonempty")
    public = native.v1.RepairInput.model_validate(read(public_path)).model_dump(mode="json")
    target = read(target_path)
    native.evaluation.verify_target(public, target)
    parent, certificate, routing = _eligible_initial(initial_job, public, target)
    out.mkdir(parents=True)
    write(out / "public.json", public)
    write(out / "target.json", target)
    if parent is not None:
        write(out / "parent.json", parent)
    if certificate is not None:
        write(out / "parent-certificate.json", certificate)
    records = {}
    for arm in ARMS[:2]:
        repair = arm == "targeted" and parent is not None
        directory = out / arm
        native.prepare(
            out / "public.json",
            out / "parent.json" if repair else None,
            out / "target.json",
            directory,
            initial_job=initial_job if repair else None,
            certificate_path=out / "parent-certificate.json" if repair and certificate else None,
            timeout_ms=timeout_ms,
            requested_model=requested_model,
            development=True,
        )
        records[arm] = dict(
            kind="repair" if repair else "initial",
            request_sha256=sha(directory / "request.json"),
            registration_sha256=sha(directory / "registration.json"),
        )
    directory = out / "direct"
    directory.mkdir()
    request = dict(
        format=FORMAT,
        kind="direct_uncertified",
        prompt=(
            "Answer the fixed question using only the supplied policy, question and scenario. "
            "Respect guards, exceptions, actor, time, modality and missing facts. Return yes "
            "or no only when the source supports that answer across the unresolved facts; "
            "otherwise abstain. Explain the decisive reasoning and cite exact verbatim "
            "quotes. Return only the DirectAnswer schema object. This arm produces no "
            "formal certificate."
        ),
        schema=DirectAnswer.model_json_schema(),
        payload=dict(public=public, sealed_target=target),
    )
    request["request_sha256"] = native.digest(request)
    write(directory / "request.json", request)
    write(
        directory / "registration.json",
        dict(attempt_budget=1, requested_model=requested_model, certified=False),
    )
    records["direct"] = dict(
        kind="direct_uncertified",
        request_sha256=sha(directory / "request.json"),
        registration_sha256=sha(directory / "registration.json"),
    )
    manifest = dict(
        format=FORMAT,
        case_id=case_id,
        source_identity=native.source_identity(),
        runner_sha256=sha(__file__),
        public_sha256=sha(out / "public.json"),
        target_sha256=sha(out / "target.json"),
        requested_model=requested_model,
        response_budget=3,
        routing=routing,
        arms=records,
    )
    write(out / "case-manifest.json", manifest)
    return manifest


def verify_case(out):
    out = native.v1._safe(Path(out))
    manifest = read(native.v1._file(out, "case-manifest.json"))
    if (
        manifest["format"] != FORMAT
        or manifest["source_identity"] != native.source_identity()
        or manifest["runner_sha256"] != sha(__file__)
        or set(manifest["arms"]) != set(ARMS)
    ):
        raise ValueError("comparison source or arm registration changed")
    for name in ("public", "target"):
        if sha(native.v1._file(out, name + ".json")) != manifest[name + "_sha256"]:
            raise ValueError(name + " changed")
    for arm in ARMS:
        for name in ("request", "registration"):
            if (
                sha(native.v1._file(out / arm, name + ".json"))
                != manifest["arms"][arm][name + "_sha256"]
            ):
                raise ValueError(arm + " " + name + " changed")
    return manifest


def freeze_responses(out):
    """Freeze all first-response bytes before any arm is collected or scored."""
    out = native.v1._safe(Path(out))
    verify_case(out)
    paths = {arm: native.v1._file(out / arm, "response.json") for arm in ARMS}
    # Read every arm before writing anything; a missing response cannot be hidden.
    hashes = {arm: sha(path) for arm, path in paths.items()}
    freeze = dict(manifest_sha256=sha(out / "case-manifest.json"), responses=hashes)
    write(out / "response-freeze.json", freeze)
    return freeze


def collect_case(out):
    """Collect all arms, retaining invalid first replies as abstentions."""
    out = native.v1._safe(Path(out))
    manifest = verify_case(out)
    freeze = freeze_responses(out)
    results = {}
    for arm in ARMS[:2]:
        context = native_jobs.load_job_requests(
            native_job=out / arm,
            model_request_path=out / arm / "request.json",
            native_request_path=out / arm / "request.json",
            expected_model_request_sha256=manifest["arms"][arm]["request_sha256"],
            expected_registration_sha256=manifest["arms"][arm]["registration_sha256"],
        )
        collected = native_jobs.collect_job(context)
        result = collected.native_result
        results[arm] = dict(
            answer=result["answer"] if collected.binary_review_eligible else "abstain",
            native_answer=result["answer"],
            certified=collected.binary_review_eligible,
            certificate_replayed=collected.certificate_replayed,
            qualification_errors=list(collected.qualification_errors),
            disposition=result["disposition"],
            result_sha256=sha(out / arm / "result.json"),
        )
    public = read(out / "public.json")
    direct = dict(answer="abstain", certified=False, errors=[])
    try:
        reply = DirectAnswer.model_validate(read(out / "direct" / "response.json"))
        for quote in reply.evidence:
            if quote.quote not in (public.get(quote.source) or ""):
                raise ValueError("direct citation does not occur in its named public source")
        direct.update(answer=reply.answer, authored=reply.model_dump(mode="json"))
    except (TypeError, ValueError, UnicodeError) as error:
        direct["errors"] = [str(error)]
    write(out / "direct" / "result.json", direct)
    results["direct"] = dict(
        answer=direct["answer"],
        certified=False,
        disposition="DIRECT_UNCERTIFIED" if not direct["errors"] else "DIRECT_REJECTED",
        result_sha256=sha(out / "direct" / "result.json"),
    )
    complete = dict(
        case_id=manifest["case_id"],
        response_freeze_sha256=sha(out / "response-freeze.json"),
        responses=freeze["responses"],
        arms=results,
    )
    write(out / "comparison-result.json", complete)
    return complete


def score_case(out, *, reference, baseline_answer):
    """Score only completed frozen cases; direct successes are never certificates."""
    if reference not in {"yes", "no", "undetermined", "unresolved"}:
        raise ValueError("invalid reference")
    if baseline_answer not in {"yes", "no", "abstain"}:
        raise ValueError("invalid baseline answer")
    out = native.v1._safe(Path(out))
    verify_case(out)
    # Revalidate the cached native results and exact direct body. The immutable
    # completion file must agree with this reconstruction, not just its own hashes.
    complete = collect_case(out)
    freeze = freeze_responses(out)
    if complete["responses"] != freeze["responses"] or complete["response_freeze_sha256"] != sha(
        out / "response-freeze.json"
    ):
        raise ValueError("completed response freeze changed")

    def state(answer):
        if reference == "unresolved":
            return "unscored"
        if answer == "abstain":
            return "abstain"
        return "correct" if answer == reference else "wrong"

    scores = {}
    for arm in ARMS:
        result = complete["arms"][arm]
        if sha(out / arm / "result.json") != result["result_sha256"]:
            raise ValueError("collected arm result changed")
        outcome = state(result["answer"])
        scores[arm] = dict(
            **result,
            outcome=outcome,
            transition=state(baseline_answer) + "_to_" + outcome,
            appropriate_abstention=reference == "undetermined" and result["answer"] == "abstain",
        )
    return dict(case_id=complete["case_id"], reference=reference, arms=scores)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    for name in ("public", "target", "out"):
        p.add_argument("--" + name, required=True, type=Path)
    p.add_argument("--case-id", required=True)
    p.add_argument("--requested-model", required=True)
    p.add_argument("--initial-job", type=Path)
    p.add_argument("--timeout-ms", type=int, default=2000)
    p = sub.add_parser("collect")
    p.add_argument("--out", required=True, type=Path)
    p = sub.add_parser("score")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument(
        "--reference", required=True, choices=("yes", "no", "undetermined", "unresolved")
    )
    p.add_argument("--baseline-answer", required=True, choices=("yes", "no", "abstain"))
    args = vars(parser.parse_args())
    command = args.pop("command")
    try:
        if command == "prepare":
            args["public_path"] = args.pop("public")
            args["target_path"] = args.pop("target")
            result = prepare_case(**args)
        elif command == "collect":
            result = collect_case(**args)
        else:
            result = score_case(**args)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(2, "error: " + str(error) + "\n")
    print(native.canonical(result).decode())


if __name__ == "__main__":
    main()
