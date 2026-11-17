"""V4 paired-counterproposal exploration with schema-visible native consistency.

The first model response supplies separate YES and NO provisional counterproposals plus
generator self-assessments and an advisory model endorsement.  Those generator judgments
are preserved as immutable diagnostic metadata but have no scheduling or release authority.
Every structurally valid, target-preserving binary hypothesis is independently revalidated
by both the native caveat review and the target-bound source-gap review.  A binary is
retained only when exactly one candidate passes, no required judgment remains unresolved,
and no review stage fails.  Otherwise the original abstention remains.

This separately versioned module is additive.  It does not change or replay the v1/v2/v3
pilot protocols, load labels, or grant publication/formal-proof authority.
"""

from __future__ import annotations

import copy
import fcntl
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any, cast

from bench import answer_specific_caveat_review_v1 as caveat
from bench import answer_specific_experiment_io as io
from bench import answer_specific_fact_completion as records
from bench import answer_specific_native_consistency_schema_v1 as native_consistency
from bench import answer_specific_original_target_v353 as native
from bench import answer_specific_review as legacy
from bench import answer_specific_schema_presentation as presentation
from bench import answer_specific_source_gap_review_v2 as gaps

PROTOCOL = "answer-specific-abstention-counterproposal-v4"
WITNESS_PROTOCOL = "answer-specific-abstention-counterproposal-v5"
MAXIMUM_RESPONSES = 5
POLARITIES = ("yes", "no")
COUNTERPROPOSAL_FIELDS = {
    "yes": "yes_counterproposal",
    "no": "no_counterproposal",
}
REVIEW_STAGES = {
    "yes": ("yes_native_review", "yes_gap_review"),
    "no": ("no_native_review", "no_gap_review"),
}
GUIDANCE = """This is a paired provisional exact-target exploration after an initial abstention.
Return separate YES and NO counterproposals in the same first response.  Each slot is a
hypothesis to test, not your final truth judgment.  Mark each slot supported_argument only
when the exact supplied source and reported case support that polarity; otherwise mark it
unsupported.  Even an unsupported slot must contain the strongest native-compatible
provisional proposal for that polarity so the two hypotheses remain explicit and auditable.
Your separate model_endorsement may be YES, NO, or abstain.  Slot assessments and the
model endorsement are advisory diagnostics only: they never suppress a structurally valid
hypothesis, schedule a review, or authorize release.  Both valid target-preserving binary
proposals will be frozen and sent to both independent review stages.

Do not force a binary, close the world, invent facts or rules, change target scope, copy a
reference label, or use unreported assistance, waivers, routes, or future events as actual
facts.  Preserve every initial uncertainty's kind, description, and citation IDs exactly in
BOTH provisional proposals (ground-index links may reflect each proposal; citation order is
immaterial).  You may add uncertainties.  An argument may explain why a preserved unknown
is immaterial, but may not delete it, assert it false, or silently narrow the question.

For a negative counterproposal, distinguish defeating the stated basis from proving that no
other imaginable basis or remedy exists.  For route-existence questions, assess the supplied
procedure and reported constraints; source silence does not prove a universal ban, while an
unmentioned hypothetical helper or workaround is not a reported available route.  Keep
missing case facts, missing necessary rules, and unresolved target meaning visible.

Neither counterproposal, slot assessment, nor model_endorsement authorizes release.  Both
structurally valid candidates are frozen and separately reviewed by the native caveat contract
and the separately versioned V2 exact-target source-gap contract.  The final V3 release gates
remain unchanged, and final abstention remains allowed."""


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
        raise ValueError("counterproposal exploration requires exactly the original target lane")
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
            req["public"][key] != actual["public"][key]
            for key in ["policy_text", "question", "scenario"]
        ):
            raise ValueError("historical initial abstention belongs to different public input")

        def citations(request: dict[str, Any]) -> list[dict[str, Any]]:
            return [
                {key: value for key, value in row.items() if key != "span_sha256"}
                for row in request["citation_catalog"]
            ]

        if citations(req) != citations(actual):
            raise ValueError("initial uncertainty citation identities changed")
    else:
        raise ValueError("unknown initial capture kind")
    if result["status"] != "valid" or candidate.get("answer") != "abstain":
        raise ValueError("a valid captured initial abstention is required")
    return cast(dict[str, Any], candidate)


def _proposal_schema(request: dict[str, Any], polarity: str) -> dict[str, Any]:
    schema = cast(dict[str, Any], copy.deepcopy(request["response_schema"]))
    schema.pop("$schema", None)
    schema.pop("$defs", None)
    properties = schema.get("properties")
    if not isinstance(properties, dict) or not isinstance(properties.get("answer"), dict):
        raise ValueError("native proposal schema lacks an answer property")
    properties["answer"] = {**properties["answer"], "const": polarity}
    return schema


def _counterproposal_schema(request: dict[str, Any]) -> dict[str, Any]:
    native_schema = copy.deepcopy(request["response_schema"])
    definitions = copy.deepcopy(native_schema.get("$defs", {}))
    if not isinstance(definitions, dict):
        raise ValueError("native proposal schema has malformed definitions")

    def slot(polarity: str) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "polarity": {"const": polarity},
                "assessment": {"enum": ["supported_argument", "unsupported"]},
                "assessment_reason": {"type": "string", "minLength": 1},
                "proposal": _proposal_schema(request, polarity),
            },
            "required": ["polarity", "assessment", "assessment_reason", "proposal"],
            "additionalProperties": False,
        }

    result: dict[str, Any] = {
        "type": "object",
        "properties": {
            "yes_counterproposal": slot("yes"),
            "no_counterproposal": slot("no"),
            "model_endorsement": {"enum": ["yes", "no", "abstain"]},
            "endorsement_reason": {"type": "string", "minLength": 1},
        },
        "required": [
            "yes_counterproposal",
            "no_counterproposal",
            "model_endorsement",
            "endorsement_reason",
        ],
        "additionalProperties": False,
    }
    if definitions:
        result["$defs"] = definitions
    return result


def _generation_request(manifest: dict[str, Any]) -> dict[str, Any]:
    initial = _initial(manifest)
    req = manifest["bundle"]["requests"]["original"]
    guidance = GUIDANCE
    if manifest["protocol"] == WITNESS_PROTOCOL:
        guidance = guidance.replace(
            "V2 exact-target source-gap contract", "V3 primitive-witness source-gap contract"
        )
    return legacy._seal(
        {
            **{key: copy.deepcopy(value) for key, value in req.items() if key != "request_sha256"},
            "protocol": manifest["protocol"] + "/counterproposals",
            "native_request_sha256": req["request_sha256"],
            "prompt": req["prompt"] + "\n" + guidance,
            "initial_uncertainties": copy.deepcopy(initial["uncertainties"]),
            "proposed_source_gaps": copy.deepcopy(manifest["findings"]),
            "response_schema": presentation.present_schema(_counterproposal_schema(req)),
        }
    )


def _job(root: Path, stage: str, request: dict[str, Any]) -> Path:
    native_stage = stage in {value[0] for value in REVIEW_STAGES.values()}
    profile = presentation.PROFILE
    prompt = request["prompt"]
    response_schema = presentation.present_schema(request["response_schema"])
    if native_stage:
        fact_ids = [
            notice["notice_id"]
            for notice in request.get("source_caveat_presentation", {}).get("notices", [])
        ]
        response_schema = native_consistency.bind_same_fact_role_effect(
            request["response_schema"], fact_ids=fact_ids
        )
        profile = native_consistency.PROFILE
        prompt = request["prompt"] + native_consistency.GUIDANCE
    request = legacy._seal(
        {
            **{
                key: copy.deepcopy(value)
                for key, value in request.items()
                if key not in {"request_sha256", "prompt", "response_schema"}
            },
            "prompt": prompt,
            "unpresented_request_sha256": request["request_sha256"],
            "schema_presentation_profile": profile,
            "response_schema": response_schema,
        }
    )
    io.check_model_request(request)
    presentation.check_schema(request["response_schema"])
    job = root / "jobs" / ("j-" + legacy.digest([stage, request["request_sha256"]])[:24])
    if job.is_symlink():
        raise ValueError("regular counterproposal job required")
    job.mkdir(parents=True, exist_ok=True)
    path = job / "request.json"
    if path.exists() or path.is_symlink():
        if path.is_symlink() or records._read(path) != request:
            raise ValueError("frozen counterproposal request changed")
    else:
        _write(path, request)
    return job


def _uncertainty_identity(uncertainty: dict[str, Any]) -> str:
    return legacy.digest(
        {
            "kind": uncertainty["kind"],
            "description": uncertainty["description"],
            "evidence_ids": sorted(uncertainty["evidence_ids"]),
        }
    )


def _preserves_initial_uncertainties(initial: dict[str, Any], candidate: dict[str, Any]) -> bool:
    return Counter(_uncertainty_identity(row) for row in initial["uncertainties"]) <= Counter(
        _uncertainty_identity(row) for row in candidate["uncertainties"]
    )


def _validate_counterproposal_reply(manifest: dict[str, Any], raw: bytes) -> dict[str, Any]:
    request = _generation_request(manifest)
    base = {
        "protocol": manifest["protocol"] + "/counterproposals",
        "request_sha256": request["request_sha256"],
        "raw_hex": raw.hex(),
        "raw_sha256": legacy._bytes_digest(raw),
    }
    try:
        value = legacy._strict_json_object(raw, "paired counterproposal response")
        from jsonschema import Draft202012Validator

        errors = sorted(
            Draft202012Validator(request["response_schema"]).iter_errors(value),
            key=lambda error: tuple(str(part) for part in error.absolute_path),
        )
        if errors:
            error = errors[0]
            location = ".".join(str(part) for part in error.absolute_path) or "<root>"
            raise ValueError(f"counterproposal schema error at {location}: {error.message}")
        initial = _initial(manifest)
        bundle = manifest["bundle"]
        proposals: dict[str, dict[str, Any]] = {}
        for polarity in POLARITIES:
            slot = value[COUNTERPROPOSAL_FIELDS[polarity]]
            proposal_raw = io._canonical(slot["proposal"])
            proposal = native.validate_proposal(bundle, "original", proposal_raw)
            if proposal["status"] != "valid":
                raise ValueError(polarity + " counterproposal failed native proposal validation")
            candidate = proposal["wire_answer"]
            if candidate["answer"] != polarity:
                raise ValueError(polarity + " counterproposal changed polarity")
            if not _preserves_initial_uncertainties(initial, candidate):
                raise ValueError(
                    polarity + " counterproposal dropped or changed an initial uncertainty"
                )
            proposals[polarity] = {
                "assessment": slot["assessment"],
                "assessment_reason": slot["assessment_reason"],
                "proposal": proposal,
            }
    except (ImportError, TypeError, ValueError, KeyError) as error:
        return {
            **base,
            "status": "invalid",
            "error": str(error),
            "release_authority": False,
        }
    return {
        **base,
        "status": "valid",
        "model_endorsement": value["model_endorsement"],
        "endorsement_reason": value["endorsement_reason"],
        "counterproposals": proposals,
        "generator_supported_polarities": [
            polarity
            for polarity in POLARITIES
            if proposals[polarity]["assessment"] == "supported_argument"
        ],
        "review_eligible_polarities": list(POLARITIES),
        "release_authority": False,
        "semantic_truth_verified": False,
    }


def create_trial(
    root: Path,
    bundle: dict[str, Any],
    initial_raw: bytes,
    *,
    source_findings: list[dict[str, Any]],
    enabled: bool = False,
    initial_request: dict[str, Any] | None = None,
    source_observations: list[dict[str, Any]] | None = None,
    use_primitive_witnesses: bool = False,
    materiality_binding: tuple[dict[str, Any], str] | None = None,
) -> str:
    """Freeze one paired trial and return its trusted manifest byte digest."""
    if not enabled:
        raise ValueError("paired counterproposal exploration requires explicit opt-in")
    if materiality_binding is not None and not use_primitive_witnesses:
        raise ValueError("primitive models require the separately versioned V5 contract")
    manifest = {
        "protocol": WITNESS_PROTOCOL if use_primitive_witnesses else PROTOCOL,
        "maximum_responses": MAXIMUM_RESPONSES,
        "bundle": copy.deepcopy(bundle),
        "initial_request": copy.deepcopy(initial_request or bundle["requests"]["original"]),
        "initial_kind": "legacy" if initial_request is not None else "native",
        "initial_raw_hex": initial_raw.hex(),
        "source_observations": copy.deepcopy(source_observations or []),
        "runtime": _runtime(),
    }
    if use_primitive_witnesses:
        manifest["materiality_model"] = (
            copy.deepcopy(materiality_binding[0]) if materiality_binding is not None else None
        )
        manifest["materiality_model_sha256"] = (
            materiality_binding[1] if materiality_binding is not None else None
        )
        _gap_configuration(manifest)
    initial = _initial(manifest)
    req = bundle["requests"]["original"]
    policy = [
        row["citation_id"] for row in req["citation_catalog"] if row["source"] == "policy_text"
    ]
    context = [
        row["citation_id"]
        for row in req["citation_catalog"]
        if row["source"] in {"question", "scenario"}
    ]
    findings = []
    for uncertainty in initial["uncertainties"]:
        ids = uncertainty["evidence_ids"]
        findings.append(
            {
                "description": uncertainty["description"],
                "policy_evidence_ids": [value for value in ids if value in policy] or policy,
                "context_evidence_ids": [value for value in ids if value in context] or context,
            }
        )
    manifest["findings"] = gaps.normalize_findings(req, findings + source_findings)
    generation = _generation_request(manifest)
    io.check_model_request(generation)
    io._canonical(manifest)
    root.mkdir(parents=True, exist_ok=False)
    _write(root / "manifest.json", manifest)
    _job(root, "counterproposals", generation)
    return io._digest((root / "manifest.json").read_bytes())


def _gap_configuration(manifest: dict[str, Any]) -> tuple[ModuleType, dict[str, Any]]:
    if manifest["protocol"] == WITNESS_PROTOCOL:
        from bench import answer_specific_source_gap_review_v3 as primitive_gaps

        model, digest = manifest["materiality_model"], manifest["materiality_model_sha256"]
        if (model is None) != (digest is None):
            raise ValueError("incomplete trusted primitive registration")
        binding = None
        if model is not None:
            primitive_gaps.primitive.verify_model(manifest["bundle"], model, digest)
            binding = (model, digest)
        return primitive_gaps, {"materiality_binding": binding}
    if manifest["protocol"] != PROTOCOL or any(
        key in manifest for key in ["materiality_model", "materiality_model_sha256"]
    ):
        raise ValueError("invalid gap contract or primitive model in a legacy V4 trial")
    return gaps, {}


def _load(root: Path, expected_manifest_sha256: str) -> dict[str, Any]:
    path = root / "manifest.json"
    if (
        root.is_symlink()
        or path.is_symlink()
        or io._digest(path.read_bytes()) != expected_manifest_sha256
    ):
        raise ValueError("trusted counterproposal manifest changed")
    manifest = records._read(path)
    if (
        manifest.get("protocol") not in {PROTOCOL, WITNESS_PROTOCOL}
        or manifest.get("maximum_responses") != MAXIMUM_RESPONSES
    ):
        raise ValueError("invalid counterproposal protocol/budget")
    if manifest.get("runtime") != _runtime():
        raise ValueError("frozen counterproposal runtime changed")
    _initial(manifest)
    _gap_configuration(manifest)
    normalized = gaps.normalize_findings(
        manifest["bundle"]["requests"]["original"], manifest["findings"]
    )
    if normalized != manifest["findings"]:
        raise ValueError("source findings changed")
    return manifest


def _stage_capture(job: Path) -> dict[str, Any] | None:
    failure = job / "failure.json"
    raw = job / "response.json"
    receipt = job / "receipt.json"
    if failure.exists():
        if failure.is_symlink() or not failure.is_file() or raw.exists() or receipt.exists():
            raise ValueError("failed stage has conflicting immutable capture")
        value = records._read(failure)
        reason = value.get("reason") if isinstance(value, dict) else None
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("failed stage has malformed failure reason")
        return {"kind": "failure", "reason": reason}
    if not raw.exists() and not receipt.exists():
        return None
    if raw.is_symlink() or receipt.is_symlink() or not raw.is_file() or not receipt.is_file():
        raise ValueError("incomplete immutable stage capture")
    raw_bytes = raw.read_bytes()
    expected = {
        "protocol": "answer-specific-first-reply-bytes-v1",
        "request_sha256": io._digest((job / "request.json").read_bytes()),
        "raw_sha256": io._digest(raw_bytes),
        "raw_bytes": len(raw_bytes),
    }
    if records._read(receipt) != expected:
        raise ValueError("stage capture changed")
    return {"kind": "reply", "raw": raw_bytes}


def _native_resolution(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    request: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any] | None:
    if result.get("status") != "valid":
        return None
    return caveat.resolve_lanes(
        bundle,
        {"original": proposal},
        {"original": (request, result)},
    )


def _review_has_unresolved_judgment(
    native_review: dict[str, Any], gap_review: dict[str, Any]
) -> bool:
    if native_review.get("status") == "valid":
        review = native_review.get("review", {})
        for field in ["target_layer", "decisive_rule", "reported_facts", "scope_interpretation"]:
            if review.get(field, {}).get("status") == "unresolved":
                return True
        if review.get("literal_target_truth", {}).get("value") in {"undetermined", "unresolved"}:
            return True
        if review.get("diagnostic_semantics", {}).get("comparability") == "unresolved":
            return True
        # Aggregate exception/branch reasoning can make an atomic unknown or
        # non-complete mapping irrelevant. Respect the native blocker decision;
        # do not reintroduce an unconditional unknown/mapping veto here.
        blockers = native_review.get("blockers", [])
        blocking_facts = {b.get("fact_id") for b in blockers if b.get("fact_id") is not None}
        for fact_id, fact in review.get("fact_assessments", {}).items():
            if fact_id in blocking_facts and fact.get("status") == "unknown":
                return True
        for blocker in blockers:
            if blocker.get("blocker_id") in {
                "alternative_bases.unresolved",
                "alternative_bases.missing",
            }:
                return True
            exception_id = blocker.get("exception_id")
            if exception_id is not None:
                profile = review.get("exception_assessments", {}).get(exception_id, {})
                if any(
                    profile.get(field, {}).get("status") == "unresolved"
                    for field in ["default_rule", "exception_rule"]
                ):
                    return True
            if blocker.get("blocker_id") == "negative_branch.unestablished":
                if (review.get("decisive_negative_branch") or {}).get("status") == "unresolved":
                    return True
    if gap_review.get("status") == "valid":
        review = gap_review.get("review", {})
        if review.get("scope", {}).get("relation") == "ambiguous":
            return True
        if review.get("literal_truth", {}).get("value") in {"undetermined", "unresolved"}:
            return True
        for gap in review.get("gaps", {}).values():
            if gap.get("kind") in {"material_case_fact", "missing_necessary_rule", "unresolved"}:
                return True
    return False


def _advance(root: Path, expected_manifest_sha256: str) -> dict[str, Any]:
    """Return pending jobs or one terminal empirical answer; never dispatch a model."""
    manifest = _load(root, expected_manifest_sha256)
    base: dict[str, Any] = {
        "protocol": manifest["protocol"],
        "denominator": 1,
        "maximum_responses": MAXIMUM_RESPONSES,
        "initial_answer": "abstain",
        "initial_raw_hex": manifest["initial_raw_hex"],
        "source_findings": copy.deepcopy(manifest["findings"]),
        "source_observations": copy.deepcopy(manifest["source_observations"]),
        "empirical_answer": "abstain",
        "exploration_grants_release_authority": False,
        "empirical_release_authorized": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
        "candidate_availability": {polarity: False for polarity in POLARITIES},
        "candidate_retention": {polarity: False for polarity in POLARITIES},
        "retired_review_slots": 4,
        "contradictory_retentions": 0,
        "review_failures": {},
        "unresolved_required_judgment": False,
    }
    try:
        generation_request = _generation_request(manifest)
        generation_job = _job(root, "counterproposals", generation_request)
        generation_capture = _stage_capture(generation_job)
        if generation_capture is None:
            return {
                **base,
                "status": "pending",
                "pending": {"counterproposals": str(generation_job)},
            }
        if generation_capture["kind"] == "failure":
            return {
                **base,
                "status": "complete",
                "reason": "counterproposal_stage_failure",
                "review_failures": {"counterproposals": generation_capture["reason"]},
                "pending": {},
            }
        generation = _validate_counterproposal_reply(manifest, generation_capture["raw"])
        base["counterproposal_generation"] = generation
        if generation["status"] != "valid":
            return {
                **base,
                "status": "complete",
                "reason": "counterproposal_response_invalid",
                "review_failures": {"counterproposals": generation["error"]},
                "pending": {},
            }

        review_eligible = list(generation["review_eligible_polarities"])
        base["candidate_availability"] = {
            polarity: polarity in review_eligible for polarity in POLARITIES
        }
        base["retired_review_slots"] = 4 - (2 * len(review_eligible))

        bundle = manifest["bundle"]
        gap_contract, gap_kwargs = _gap_configuration(manifest)
        requests: dict[str, dict[str, Any]] = {}
        proposal_by_polarity = {
            polarity: generation["counterproposals"][polarity]["proposal"]
            for polarity in review_eligible
        }
        for polarity in review_eligible:
            proposal = proposal_by_polarity[polarity]
            native_stage, gap_stage = REVIEW_STAGES[polarity]
            requests[native_stage] = caveat.prepare_review_request(bundle, proposal)
            requests[gap_stage] = gap_contract.prepare_review_request(
                bundle, proposal, manifest["findings"], **gap_kwargs
            )

        # Freeze ALL review-eligible candidates and BOTH review requests for each candidate
        # before exposing any review job as pending.
        jobs = {stage: _job(root, stage, request) for stage, request in requests.items()}
        captures = {stage: _stage_capture(job) for stage, job in jobs.items()}
        pending = {
            stage: str(jobs[stage]) for stage, capture in captures.items() if capture is None
        }
        if pending:
            return {**base, "status": "pending", "pending": pending}

        reviews: dict[str, dict[str, Any]] = {}
        review_failures: dict[str, str] = {}
        candidate_retention = {polarity: False for polarity in POLARITIES}
        unresolved = False
        for polarity in review_eligible:
            proposal = proposal_by_polarity[polarity]
            native_stage, gap_stage = REVIEW_STAGES[polarity]
            native_capture = captures[native_stage]
            gap_capture = captures[gap_stage]
            assert native_capture is not None and gap_capture is not None
            if native_capture["kind"] == "failure":
                review_failures[native_stage] = native_capture["reason"]
                continue
            if gap_capture["kind"] == "failure":
                review_failures[gap_stage] = gap_capture["reason"]
                continue

            native_result = caveat.validate_review(
                bundle, requests[native_stage], native_capture["raw"]
            )
            gap_result = gap_contract.validate_review(
                bundle,
                proposal,
                requests[gap_stage],
                gap_capture["raw"],
                native_review=(requests[native_stage], native_result),
                **gap_kwargs,
            )
            resolution = _native_resolution(bundle, proposal, requests[native_stage], native_result)
            reviews[polarity] = {
                "native_review": native_result,
                "gap_review": gap_result,
                "native_resolution": resolution,
            }
            if native_result.get("status") != "valid":
                review_failures[native_stage] = "invalid review: " + str(
                    native_result.get("error", "unknown error")
                )
            if gap_result.get("status") != "valid":
                review_failures[gap_stage] = "invalid review: " + str(
                    gap_result.get("error", "unknown error")
                )
            unresolved = unresolved or _review_has_unresolved_judgment(native_result, gap_result)
            candidate_retention[polarity] = bool(
                native_result.get("status") == "valid"
                and gap_result.get("status") == "valid"
                and resolution is not None
                and resolution["original_target_primary"]["answer"] == polarity
                and gap_result.get("decision") == "retain"
            )

        base["candidate_reviews"] = reviews
        base["candidate_retention"] = candidate_retention
        base["review_failures"] = review_failures
        base["unresolved_required_judgment"] = unresolved
        retained = [polarity for polarity in review_eligible if candidate_retention[polarity]]
        base["contradictory_retentions"] = int(len(retained) > 1)

        if review_failures:
            return {
                **base,
                "status": "complete",
                "reason": "review_stage_failure",
                "pending": {},
            }
        if unresolved:
            return {
                **base,
                "status": "complete",
                "reason": "required_judgment_unresolved",
                "pending": {},
            }
        if len(retained) > 1:
            return {
                **base,
                "status": "complete",
                "reason": "contradictory_retentions",
                "pending": {},
            }
        if len(retained) == 1:
            answer = retained[0]
            return {
                **base,
                "status": "complete",
                "reason": "one_counterproposal_independently_retained",
                "empirical_answer": answer,
                "empirical_release_authorized": True,
                "pending": {},
            }
        return {
            **base,
            "status": "complete",
            "reason": "no_counterproposal_independently_retained",
            "pending": {},
        }
    except (OSError, TypeError, ValueError, KeyError) as error:
        return {
            **base,
            "status": "operational_failure",
            "error": str(error),
            "pending": {},
        }


@contextmanager
def _locked(root: Path) -> Iterator[None]:
    path = root / "capture.lock"
    if root.is_symlink() or not root.is_dir() or path.is_symlink():
        raise ValueError("regular counterproposal trial directory required")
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
    """Consume a failed stage; the trial remains abstaining and the stage is never retried."""
    with _locked(root):
        state = _advance(root, manifest_sha256)
        if stage not in state["pending"] or not isinstance(reason, str) or not reason.strip():
            raise ValueError("a pending stage and nonempty failure reason are required")
        _write(Path(state["pending"][stage]) / "failure.json", {"reason": reason})


def main() -> None:
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument(
        "--stage",
        required=True,
        choices=[
            "counterproposals",
            "yes_native_review",
            "yes_gap_review",
            "no_native_review",
            "no_gap_review",
        ],
    )
    args = parser.parse_args()
    receipt = capture_reply(args.root, args.manifest_sha256, args.stage, sys.stdin.buffer.read())
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
