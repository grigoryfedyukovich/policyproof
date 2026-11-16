"""Opt-in, one-hypothesis initial-abstention trial with immutable captures.

The caller dispatches isolated jobs. Source disagreement never prevents exploration;
only two independent, target-bound reviews can authorize an empirical binary release.
This module loads no labels and grants no publication or formal-proof authority.
"""

from __future__ import annotations

import copy
import fcntl
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

from bench import answer_specific_caveat_review_v1 as caveat
from bench import answer_specific_experiment_io as io
from bench import answer_specific_fact_completion as records
from bench import answer_specific_original_target_v353 as native
from bench import answer_specific_review as legacy
from bench import answer_specific_schema_presentation as presentation
from bench import answer_specific_source_gap_review_v1 as gaps

PROTOCOL = "answer-specific-abstention-exploration-v1"
GUIDANCE = """This is one provisional exact-target exploration after an initial abstention.
Source findings are hypotheses, not authoritative vetoes or reported facts. Seek a cited
YES or NO supported by the exact supplied source, case and code-owned target; you may
still abstain. Do not force a binary, close the world, invent facts/rules, change scope,
or use unreported assistance or waivers as actual facts. Preserve every initial
uncertainty's kind, description and citation IDs exactly in uncertainties (ground-index
links may reflect your new grounds; citation order is immaterial). Additional uncertainties are allowed. Your answer
has no release authority until separate native and source-gap reviews both retain it."""


def _write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    records._write(path, value)


def _runtime() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    return {
        str(path): io._digest(path.read_bytes())
        for folder in [root / "bench", root / "backend" / "app"]
        for path in sorted(folder.rglob("*.py"))
    }


def _initial(manifest: dict[str, Any]) -> dict[str, Any]:
    bundle = manifest["bundle"]
    native.verify_proposal_bundle(bundle)
    if list(bundle["requests"]) != ["original"]:
        raise ValueError("exploration requires exactly the original target lane")
    raw = bytes.fromhex(manifest["initial_raw_hex"])
    req = manifest["initial_request"]
    if manifest["initial_kind"] == "native":
        if req != bundle["requests"]["original"]:
            raise ValueError("initial native request changed")
        result = native.validate_proposal(bundle, "original", raw)
        candidate = result.get("wire_answer", {})
    elif manifest["initial_kind"] == "legacy":
        legacy.verify_proposal_request(req)
        result = legacy.validate_proposal(req, raw)
        candidate = result.get("proposal", {})
        actual = bundle["requests"]["original"]
        if any(
            req["public"][k] != actual["public"][k] for k in ["policy_text", "question", "scenario"]
        ):
            raise ValueError("historical initial abstention belongs to different public input")

        # An identity-only alias may change span hashes, never citation meaning.
        def citations(r: dict[str, Any]) -> list[dict[str, Any]]:
            return [
                {k: v for k, v in row.items() if k != "span_sha256"}
                for row in r["citation_catalog"]
            ]

        if citations(req) != citations(actual):
            raise ValueError("initial uncertainty citation identities changed")
    else:
        raise ValueError("unknown initial capture kind")
    if result["status"] != "valid" or candidate.get("answer") != "abstain":
        raise ValueError("a valid captured initial abstention is required")
    return cast(dict[str, Any], candidate)


def _generation_request(manifest: dict[str, Any]) -> dict[str, Any]:
    initial = _initial(manifest)
    req = manifest["bundle"]["requests"]["original"]
    return legacy._seal(
        {
            **{k: copy.deepcopy(v) for k, v in req.items() if k != "request_sha256"},
            "protocol": PROTOCOL + "/hypothesis",
            "native_request_sha256": req["request_sha256"],
            "prompt": req["prompt"] + "\n" + GUIDANCE,
            "initial_uncertainties": copy.deepcopy(initial["uncertainties"]),
            "proposed_source_gaps": copy.deepcopy(manifest["findings"]),
            "response_schema": presentation.present_schema(req["response_schema"]),
        }
    )


def _job(root: Path, stage: str, request: dict[str, Any]) -> Path:
    request = legacy._seal(
        {
            **{k: copy.deepcopy(v) for k, v in request.items() if k != "request_sha256"},
            "unpresented_request_sha256": request["request_sha256"],
            "schema_presentation_profile": presentation.PROFILE,
            "response_schema": presentation.present_schema(request["response_schema"]),
        }
    )
    io.check_model_request(request)
    presentation.check_schema(request["response_schema"])
    job = root / "jobs" / ("j-" + legacy.digest([stage, request["request_sha256"]])[:24])
    if job.is_symlink():
        raise ValueError("regular trial job required")
    job.mkdir(parents=True, exist_ok=True)
    path = job / "request.json"
    if path.exists() or path.is_symlink():
        if path.is_symlink() or records._read(path) != request:
            raise ValueError("frozen trial request changed")
    else:
        _write(path, request)
    return job


def create_trial(
    root: Path,
    bundle: dict[str, Any],
    initial_raw: bytes,
    *,
    source_findings: list[dict[str, Any]],
    enabled: bool = False,
    initial_request: dict[str, Any] | None = None,
    source_observations: list[dict[str, Any]] | None = None,
) -> str:
    """Freeze one trial; return the trusted manifest byte digest for every later call.

    Historical legacy initial-A bytes may be used after independent native target/source
    qualification of identical policy/question/scenario. They are never converted into
    native response bytes. Public ID aliasing is permitted; citation meaning must agree.
    """
    if not enabled:
        raise ValueError("abstention exploration requires explicit opt-in")
    manifest = {
        "protocol": PROTOCOL,
        "maximum_responses": 3,
        "bundle": copy.deepcopy(bundle),
        "initial_request": copy.deepcopy(initial_request or bundle["requests"]["original"]),
        "initial_kind": "legacy" if initial_request is not None else "native",
        "initial_raw_hex": initial_raw.hex(),
        "source_observations": copy.deepcopy(source_observations or []),
        "runtime": _runtime(),
    }
    initial = _initial(manifest)
    req = bundle["requests"]["original"]
    policy = [r["citation_id"] for r in req["citation_catalog"] if r["source"] == "policy_text"]
    context = [
        r["citation_id"] for r in req["citation_catalog"] if r["source"] in {"question", "scenario"}
    ]
    findings = []
    for uncertainty in initial["uncertainties"]:
        ids = uncertainty["evidence_ids"]
        findings.append(
            {
                "description": uncertainty["description"],
                "policy_evidence_ids": [i for i in ids if i in policy] or policy,
                "context_evidence_ids": [i for i in ids if i in context] or context,
            }
        )
    manifest["findings"] = gaps.normalize_findings(req, findings + source_findings)
    generation = _generation_request(manifest)
    # Complete validation before creating any trial files.
    io.check_model_request(generation)
    io._canonical(manifest)
    root.mkdir(parents=True, exist_ok=False)
    _write(root / "manifest.json", manifest)
    _job(root, "hypothesis", generation)
    return io._digest((root / "manifest.json").read_bytes())


def _load(root: Path, expected_manifest_sha256: str) -> dict[str, Any]:
    path = root / "manifest.json"
    if (
        root.is_symlink()
        or path.is_symlink()
        or io._digest(path.read_bytes()) != expected_manifest_sha256
    ):
        raise ValueError("trusted exploration manifest changed")
    manifest = records._read(path)
    if manifest.get("protocol") != PROTOCOL or manifest.get("maximum_responses") != 3:
        raise ValueError("invalid trial protocol/budget")
    if manifest.get("runtime") != _runtime():
        raise ValueError("frozen exploration runtime changed")
    _initial(manifest)
    normalized = gaps.normalize_findings(
        manifest["bundle"]["requests"]["original"], manifest["findings"]
    )
    if normalized != manifest["findings"]:
        raise ValueError("source findings changed")
    return manifest


def _reply(job: Path) -> bytes | None:
    failure = job / "failure.json"
    if failure.exists():
        raise ValueError("stage failed: " + records._read(failure)["reason"])
    raw, receipt = job / "response.json", job / "receipt.json"
    if not raw.exists() and not receipt.exists():
        return None
    if raw.is_symlink() or receipt.is_symlink() or not raw.is_file() or not receipt.is_file():
        raise ValueError("incomplete immutable stage capture")
    value = raw.read_bytes()
    expected = {
        "protocol": "answer-specific-first-reply-bytes-v1",
        "request_sha256": io._digest((job / "request.json").read_bytes()),
        "raw_sha256": io._digest(value),
        "raw_bytes": len(value),
    }
    if records._read(receipt) != expected:
        raise ValueError("stage capture changed")
    return value


def _advance(root: Path, expected_manifest_sha256: str) -> dict[str, Any]:
    """Return pending jobs or one terminal empirical answer; never dispatch a model."""
    manifest = _load(root, expected_manifest_sha256)
    initial = _initial(manifest)
    base: dict[str, Any] = {
        "protocol": PROTOCOL,
        "denominator": 1,
        "maximum_responses": 3,
        "initial_answer": "abstain",
        "initial_raw_hex": manifest["initial_raw_hex"],
        "source_findings": copy.deepcopy(manifest["findings"]),
        "source_observations": copy.deepcopy(manifest["source_observations"]),
        "empirical_answer": "abstain",
        "exploration_grants_release_authority": False,
        "empirical_release_authorized": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
    pending: dict[str, Any] = {}
    try:
        req = _generation_request(manifest)
        job = _job(root, "hypothesis", req)
        raw = _reply(job)
        if raw is None:
            return {**base, "status": "pending", "pending": {"hypothesis": str(job)}}
        bundle = manifest["bundle"]
        proposal = native.validate_proposal(bundle, "original", raw)
        base["hypothesis"] = proposal
        if proposal["status"] != "valid":
            raise ValueError("hypothesis native validation failed")
        candidate = proposal["wire_answer"]

        def identity(u: dict[str, Any]) -> str:
            return legacy.digest(
                {
                    "kind": u["kind"],
                    "description": u["description"],
                    "evidence_ids": sorted(u["evidence_ids"]),
                }
            )

        if not Counter(identity(u) for u in initial["uncertainties"]) <= Counter(
            identity(u) for u in candidate["uncertainties"]
        ):
            raise ValueError("hypothesis dropped or changed an initial uncertainty")
        if candidate["answer"] == "abstain":
            return {**base, "status": "complete", "reason": "hypothesis_abstained", "pending": {}}
        requests = {
            "native_review": caveat.prepare_review_request(bundle, proposal),
            "gap_review": gaps.prepare_review_request(bundle, proposal, manifest["findings"]),
        }
        replies = {}
        # Freeze both review requests before exposing either pending job.
        for stage, request in requests.items():
            stage_job = _job(root, stage, request)
            replies[stage] = _reply(stage_job)
            if replies[stage] is None:
                pending[stage] = str(stage_job)
        if pending:
            return {**base, "status": "pending", "pending": pending}
        native_raw, gap_raw = replies["native_review"], replies["gap_review"]
        assert native_raw is not None and gap_raw is not None
        nv = caveat.validate_review(bundle, requests["native_review"], native_raw)
        gv = gaps.validate_review(
            bundle,
            proposal,
            requests["gap_review"],
            gap_raw,
            native_review=(requests["native_review"], nv),
        )
        base.update(native_review=nv, gap_review=gv)
        if nv["status"] != "valid" or gv["status"] != "valid":
            raise ValueError("independent review operational failure")
        resolution = caveat.resolve_lanes(
            bundle, {"original": proposal}, {"original": (requests["native_review"], nv)}
        )
        base["native_resolution"] = resolution
        if (
            resolution["original_target_primary"]["answer"] == candidate["answer"]
            and gv["decision"] == "retain"
        ):
            base["empirical_answer"] = candidate["answer"]
            base["empirical_release_authorized"] = True
            return {
                **base,
                "status": "complete",
                "reason": "both_independent_reviews_retained",
                "pending": {},
            }
        return {
            **base,
            "status": "complete",
            "reason": "independent_review_rejected",
            "pending": {},
        }
    except (OSError, TypeError, ValueError) as error:
        return {**base, "status": "operational_failure", "error": str(error), "pending": {}}


@contextmanager
def _locked(root: Path) -> Iterator[None]:
    """Serialize POSIX captures/readers so neither sees a half-written receipt."""
    path = root / "capture.lock"
    if root.is_symlink() or not root.is_dir() or path.is_symlink():
        raise ValueError("regular trial directory required")
    with path.open("a+b") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def advance(root: Path, expected_manifest_sha256: str) -> dict[str, Any]:
    with _locked(root):
        return _advance(root, expected_manifest_sha256)


def capture_reply(root: Path, manifest_sha256: str, stage: str, raw: bytes) -> dict[str, Any]:
    with _locked(root):
        state = _advance(root, manifest_sha256)
        if stage not in state["pending"]:
            raise ValueError("stage is not pending; no retry or cross-stage fallback")
        job = Path(state["pending"][stage])
        receipt = io.capture_reply(job, io._digest((job / "request.json").read_bytes()), raw)
        _write(job / "receipt.json", receipt)
        return receipt


def record_failure(root: Path, manifest_sha256: str, stage: str, reason: str) -> None:
    """Consume a failed stage without inventing response bytes or permitting retry."""
    with _locked(root):
        state = _advance(root, manifest_sha256)
        if stage not in state["pending"] or not isinstance(reason, str) or not reason.strip():
            raise ValueError("a pending stage and nonempty failure reason are required")
        _write(Path(state["pending"][stage]) / "failure.json", {"reason": reason})


def main() -> None:
    """Fixed stdin writer for isolated workers; never interpolate reply bytes in code."""
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument(
        "--stage", required=True, choices=["hypothesis", "native_review", "gap_review"]
    )
    args = parser.parse_args()
    receipt = capture_reply(args.root, args.manifest_sha256, args.stage, sys.stdin.buffer.read())
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
