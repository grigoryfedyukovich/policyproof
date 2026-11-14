"""Provider-free, one-step clarification and fact-intake workflow.

Reviews attest meaning; hashes bind bytes, not truth or source authenticity.
Original abstentions are immutable. Changed inputs require fresh qualification,
generation and V3.5.3 binary review. Nothing here dispatches a provider.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from pydantic import (
    Field,
    StrictInt,
    StrictStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from bench import answer_specific_applicability_qualification_v350 as applicability
from bench import answer_specific_interpretation_v34 as interpretation
from bench import answer_specific_original_target_v353 as review
from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as legacy
from bench import answer_specific_target_contract_v350 as anchor
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-fact-completion-v1"
STAGES = ("target", "interpretation", "anchor", "source", "generation", "review")
Stage = Literal["target", "interpretation", "anchor", "source", "generation", "review"]
Text = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)]
SHA = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-f0-9]{64}$")]


class ReviewedQuery(Record):
    uncertainty_indices: tuple[StrictInt, ...] = ()
    source_fact_ids: tuple[Text, ...] = ()
    evidence_ids: tuple[Text, ...] = Field(min_length=1)
    kind: Literal["substantive_fact", "operational_status", "source_meaning", "target_meaning"]
    relevance: Literal["answer_changing", "answer_invariant", "unresolved"]
    link_status: Literal["supported", "unsupported", "unresolved"]
    question: Text
    evidence_needed: Text
    true_statement: Text
    false_statement: Text
    reason: Text
    reviewer_id: Text
    review_record_id: Text
    reviewed_at: Text

    @model_validator(mode="after")
    def shape(self) -> ReviewedQuery:
        _time(self.reviewed_at)
        for values in (self.uncertainty_indices, self.source_fact_ids, self.evidence_ids):
            if len(values) != len(set(values)):
                raise ValueError("duplicate query index, fact or citation")
        if self.true_statement == self.false_statement:
            raise ValueError("true and false statements must remain distinct")
        if self.link_status == "supported" and (
            not self.uncertainty_indices or not self.source_fact_ids
        ):
            raise ValueError("supported query needs selected uncertainties and source facts")
        return self


class DocumentCitation(Record):
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(gt=0)
    quote: Annotated[str, StringConstraints(strict=True, min_length=1)]


class FactEvidence(Record):
    plan_sha256: SHA
    value: Literal["true", "false", "unknown"]
    origin: Literal["user_report", "source_document"]
    status: Literal["supported", "unsupported", "conflicting", "unverifiable"]
    record_id: Text
    reporter_id: Text
    recorded_at: Text
    observed_at: Text
    reviewer_id: Text
    review_record_id: Text
    reason: Text
    document_id: Text | None = None
    document_sha256: SHA | None = None
    citations: tuple[DocumentCitation, ...] = ()

    @model_validator(mode="after")
    def shape(self) -> FactEvidence:
        if _time(self.observed_at) > _time(self.recorded_at):
            raise ValueError("observation cannot follow recording time")
        if self.origin == "source_document":
            if not self.document_id or not self.document_sha256 or not self.citations:
                raise ValueError("source document needs identity, byte hash and citations")
        elif self.document_id or self.document_sha256 or self.citations:
            raise ValueError("a user report cannot inherit document provenance")
        return self


class ContextReview(Record):
    plan_sha256: SHA
    evidence_sha256: SHA
    original_public_sha256: SHA
    status: Literal["compatible", "contradictory", "unresolved"]
    evidence_ids: tuple[Text, ...] = Field(min_length=1)
    reviewer_id: Text
    review_record_id: Text
    reviewed_at: Text
    reason: Text


class FirstResponse(Record):
    stage: Stage
    request_sha256: SHA
    capture_id: Text
    captured_at: Text
    attempt: Literal[1] = 1
    origin: Literal["declared_fresh_first_response"] = "declared_fresh_first_response"
    raw_hex: StrictStr | None

    @field_validator("attempt", mode="before")
    @classmethod
    def exact_attempt(cls, value: Any) -> Any:
        if type(value) is not int or value != 1:
            raise ValueError("exactly one first response required")
        return value


def _time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return parsed


def _bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _record(kind: str, **body: Any) -> dict[str, Any]:
    value = {"format": PROTOCOL + "/" + kind, **copy.deepcopy(body)}
    return {**value, "record_sha256": _sha(_bytes(value))}


def _sealed(value: dict[str, Any], kind: str) -> None:
    body = {k: v for k, v in value.items() if k != "record_sha256"}
    if body.get("format") != PROTOCOL + "/" + kind or value.get("record_sha256") != _sha(
        _bytes(body)
    ):
        raise ValueError("changed or foreign " + kind + " record")


def _same(actual: dict[str, Any], expected: dict[str, Any]) -> None:
    if actual != expected:
        raise ValueError("record content or binding changed")


def _original(bundle: dict[str, Any], proposal: dict[str, Any]) -> dict[str, Any]:
    review.verify_proposal_bundle(bundle)
    review.verify_proposal_result(bundle, "original", proposal)
    if proposal["status"] != "valid" or proposal["wire_answer"]["answer"] != "abstain":
        raise ValueError("native-valid original-lane model abstention required")
    return cast(dict[str, Any], bundle["requests"]["original"])


def _ground(request: dict[str, Any], ids: tuple[str, ...], *, policy: bool) -> None:
    catalog = legacy._citation_map(request)
    legacy._check_evidence(catalog, ids)
    domains = {catalog[c]["source"] for c in ids}
    if not domains & {"question", "scenario"} or (policy and "policy_text" not in domains):
        raise ValueError("query needs policy/context citations; context review needs context")
    if not policy and not domains <= {"question", "scenario"}:
        raise ValueError("context review cites question/scenario only")


def prepare_plan(
    bundle: dict[str, Any], proposal: dict[str, Any], specification: dict[str, Any]
) -> dict[str, Any]:
    """Bind one reviewed question; never infer a source link or release an answer."""
    request = _original(bundle, proposal)
    query = ReviewedQuery.model_validate(specification)
    uncertainties = proposal["wire_answer"]["uncertainties"]
    if any(i < 0 or i >= len(uncertainties) for i in query.uncertainty_indices):
        raise ValueError("query uncertainty index outside original abstention")
    facts = {
        row["fact_id"]: row
        for row in request["source_facts"]
        if row["origin"] == "source_applicability_condition"
    }
    if not set(query.source_fact_ids) <= set(facts):
        raise ValueError("query names a foreign or non-source fact")
    _ground(request, query.evidence_ids, policy=True)
    if query.kind in {"source_meaning", "target_meaning"} or any(
        uncertainties[i]["kind"] != "missing_fact" for i in query.uncertainty_indices
    ):
        status = "interpretation_review_required"
    elif query.link_status != "supported" or query.relevance == "unresolved":
        status = "unresolved_query"
    elif query.relevance == "answer_invariant":
        status = "irrelevant_to_bound_target"
    else:
        status = "clarification_ready"
    return _record(
        "plan",
        specification=query.model_dump(mode="json"),
        original_public_sha256=legacy.digest(request["public"]),
        original_request_sha256=request["request_sha256"],
        original_proposal_raw_sha256=proposal["raw_sha256"],
        original_bundle_sha256=bundle["request_sha256"],
        source_snapshot_identity=request["source_snapshot_identity"],
        literal_target=request["lane_literal_target"],
        claim_layer=request["claim_layer"],
        temporal_basis=bundle["target_contract_binding"]["anchor"]["temporal_basis"],
        selected_uncertainties=[uncertainties[i] for i in query.uncertainty_indices],
        selected_source_facts=[facts[f] for f in query.source_fact_ids],
        status=status,
        original_answer="abstain",
        clarification_step=1,
        maximum_clarification_steps=1,
        semantic_truth_verified=False,
        publication_authority="none",
    )


def _verify_plan(bundle: dict[str, Any], proposal: dict[str, Any], plan: dict[str, Any]) -> None:
    _sealed(plan, "plan")
    _same(plan, prepare_plan(bundle, proposal, plan["specification"]))


def record_evidence(
    plan: dict[str, Any], specification: dict[str, Any], *, document: bytes | None = None
) -> dict[str, Any]:
    """Record reported provenance; locating a quote does not authenticate its meaning."""
    _sealed(plan, "plan")
    evidence = FactEvidence.model_validate(specification)
    if evidence.plan_sha256 != plan["record_sha256"]:
        raise ValueError("evidence belongs to another clarification")
    if evidence.origin == "source_document":
        if not isinstance(document, bytes) or _sha(document) != evidence.document_sha256:
            raise ValueError("source document bytes absent or hash mismatch")
        text = document.decode("utf-8")
        for citation in evidence.citations:
            if (
                not 0 <= citation.start < citation.end <= len(text)
                or text[citation.start : citation.end] != citation.quote
            ):
                raise ValueError("document citation does not locate its exact quote")
    elif document is not None:
        raise ValueError("user report cannot attach a document as authenticated evidence")
    return _record(
        "evidence",
        specification=evidence.model_dump(mode="json"),
        document_raw_hex=document.hex() if document is not None else None,
        trust_origin=evidence.origin,
        source_authenticity_verified=False,
        semantic_truth_verified=False,
        publication_authority="none",
    )


def _verify_evidence(plan: dict[str, Any], evidence: dict[str, Any]) -> None:
    _sealed(evidence, "evidence")
    raw = evidence["document_raw_hex"]
    _same(
        evidence,
        record_evidence(
            plan,
            evidence["specification"],
            document=bytes.fromhex(raw) if raw is not None else None,
        ),
    )


def record_context_review(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    plan: dict[str, Any],
    evidence: dict[str, Any],
    specification: dict[str, Any],
) -> dict[str, Any]:
    _verify_plan(bundle, proposal, plan)
    _verify_evidence(plan, evidence)
    assessment = ContextReview.model_validate(specification)
    _time(assessment.reviewed_at)
    if (
        assessment.plan_sha256 != plan["record_sha256"]
        or assessment.evidence_sha256 != evidence["record_sha256"]
        or assessment.original_public_sha256 != plan["original_public_sha256"]
    ):
        raise ValueError("context review has foreign plan, evidence or public inputs")
    _ground(bundle["requests"]["original"], assessment.evidence_ids, policy=False)
    return _record(
        "context", specification=assessment.model_dump(mode="json"), semantic_truth_verified=False
    )


def prepare_draft(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    plan: dict[str, Any],
    evidence: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Append a reported fact only after explicit, provenance-bound compatibility review."""
    _sealed(context, "context")
    _same(
        context,
        record_context_review(bundle, proposal, plan, evidence, context["specification"]),
    )
    e, q, c = evidence["specification"], plan["specification"], context["specification"]
    status = (
        "plan_not_actionable"
        if plan["status"] != "clarification_ready"
        else "evidence_unresolved"
        if e["value"] == "unknown" or e["status"] != "supported"
        else "context_review_required"
        if c["status"] != "compatible"
        else "ready_for_fresh_qualification"
    )
    public = None
    if status == "ready_for_fresh_qualification":
        public = copy.deepcopy(bundle["target_request"]["public"])
        public["id"] = (
            "c-"
            + _sha(
                _bytes([plan["record_sha256"], evidence["record_sha256"], context["record_sha256"]])
            )[:24]
        )
        statement = q["true_statement"] if e["value"] == "true" else q["false_statement"]
        public["scenario"] += (
            "\n\nAdditional reported case fact (origin="
            + e["origin"]
            + "; record="
            + e["record_id"]
            + "; recorded_at="
            + e["recorded_at"]
            + "; source authenticity not established by this workflow):\n"
            + statement
        )
    return _record(
        "draft",
        plan=plan,
        evidence=evidence,
        context_review=context,
        original_bundle=bundle,
        original_proposal=proposal,
        parent_public_sha256=plan["original_public_sha256"],
        new_public=public,
        new_public_sha256=legacy.digest(public) if public is not None else None,
        status=status,
        target_changed=False,
        source_policy_changed=False,
        original_answer="abstain",
        publication_authority="none",
    )


def _verify_draft(draft: dict[str, Any]) -> None:
    _sealed(draft, "draft")
    _same(
        draft,
        prepare_draft(
            draft["original_bundle"],
            draft["original_proposal"],
            draft["plan"],
            draft["evidence"],
            draft["context_review"],
        ),
    )


def capture_response(
    stage: Stage,
    request: dict[str, Any],
    raw: bytes | None,
    *,
    capture_id: str,
    captured_at: str,
) -> dict[str, Any]:
    """Preserve literal bytes, including invalid JSON. Freshness is operator-declared."""
    if raw is not None and not isinstance(raw, bytes):
        raise TypeError("first response must be bytes or explicit missing")
    body = {k: v for k, v in request.items() if k != "request_sha256"}
    if request.get("request_sha256") != legacy.digest(body):
        raise ValueError("changed request before first-response capture")
    value = FirstResponse(
        stage=stage,
        request_sha256=request["request_sha256"],
        capture_id=capture_id,
        captured_at=captured_at,
        raw_hex=raw.hex() if raw is not None else None,
    )
    _time(value.captured_at)
    return _record(
        "capture",
        specification=value.model_dump(mode="json"),
        raw_sha256=_sha(raw) if raw is not None else None,
    )


def _meaning(target: dict[str, Any]) -> dict[str, Any]:
    return {
        k: v
        for k, v in target.items()
        if k not in {"question_evidence_ids", "context_evidence_ids"}
    }


def _target_request(draft: dict[str, Any], native: dict[str, Any]) -> dict[str, Any]:
    target = _meaning(draft["plan"]["literal_target"])
    schema = copy.deepcopy(native["response_schema"])
    schema["properties"]["target"] = {
        "allOf": [
            schema["properties"]["target"],
            {"properties": {k: {"const": v} for k, v in target.items()}, "required": list(target)},
        ]
    }
    return legacy._seal(
        {
            **{k: v for k, v in native.items() if k != "request_sha256"},
            "protocol": PROTOCOL + "/target-rebinding",
            "prompt": native["prompt"]
            + "\nThe literal question is unchanged. Keep frozen_target meaning fields exactly; "
            "ground them with citations from this NEW public snapshot. Assess source fidelity "
            "without an answer/reference. Do not copy old reply bytes or old citation bindings.",
            "frozen_target": target,
            "response_schema": schema,
        }
    )


def evaluate_continuation(
    draft: dict[str, Any], captures: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Rebuild every stage from request-bound first bytes; return the next request or terminal state."""
    return _evaluate_continuation(draft, captures, verify_draft=_verify_draft)


def _evaluate_continuation(
    draft: dict[str, Any],
    captures: dict[str, dict[str, Any]],
    *,
    verify_draft: Callable[[dict[str, Any]], None],
    outcome_record: Callable[..., dict[str, Any]] = _record,
    present_request: Callable[[str, dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    parse_response: Callable[[dict[str, Any], bytes], bytes] | None = None,
) -> dict[str, Any]:
    """Shared serial executor. Versioned callers supply presentation, never native gates."""
    verify_draft(draft)
    if set(captures) - set(STAGES):
        raise ValueError("unscheduled capture stage")
    original = draft["original_bundle"]
    completed: list[dict[str, Any]] = []
    calls: set[str] = set()

    def finish(
        status: str, answer: str | None = None, *, stage: str | None = None, request: Any = None
    ) -> dict[str, Any]:
        if set(captures) - {r["stage"] for r in completed}:
            raise ValueError("capture supplied before its prerequisite stage succeeded")
        return outcome_record(
            "outcome",
            draft_sha256=draft["record_sha256"],
            original={
                "case_id": original["target_request"]["public"]["id"],
                "answer": "abstain",
                "status": "model_abstention",
                "raw_sha256": draft["original_proposal"]["raw_sha256"],
            },
            continuation={
                "case_id": draft["new_public"]["id"] if draft["new_public"] else None,
                "answer": answer,
                "status": status,
            },
            stages=completed,
            next_stage=stage,
            next_request=request,
            counts={
                "original_cases": 1,
                "continuation_attempts": 1,
                "prepared_new_cases": int(draft["new_public"] is not None),
                "recorded_stage_attempts": len(completed),
                "received_model_responses": sum(r["raw_sha256"] is not None for r in completed),
                "binary_continuations": int(answer in {"yes", "no"}),
            },
            maximum_model_responses=6,
            attempts_per_stage=1,
            publication_authority="none",
            semantic_truth_verified=False,
            historical_score_modified=False,
        )

    if draft["status"] != "ready_for_fresh_qualification":
        return finish(draft["status"], "abstain")
    target_request = reference.prepare_target_request(
        draft["new_public"],
        source_snapshot_identity=original["target_request"]["source_snapshot_identity"],
        protocol=original["target_request"]["protocol"],
    )
    bound: dict[str, Any] = {}
    irequest: dict[str, Any] = {}
    ibinding: dict[str, Any] = {}
    arequest: dict[str, Any] = {}
    abinding: dict[str, Any] = {}
    srequest: dict[str, Any] = {}
    bundle: dict[str, Any] = {}
    proposal: dict[str, Any] = {}
    for stage in STAGES:
        if stage == "target":
            request = _target_request(draft, target_request)
        elif stage == "interpretation":
            request = irequest = interpretation.prepare_interpretation_request(
                target_request, bound, protocol=original["interpretation_request"]["protocol"]
            )
        elif stage == "anchor":
            request = arequest = anchor.prepare_target_contract_request(target_request, bound)
        elif stage == "source":
            request = srequest = applicability.prepare_applicability_request(
                target_request, bound, arequest, abinding
            )
        elif stage == "generation":
            request = bundle["requests"]["original"]
        else:
            request = review.prepare_review_request(bundle, proposal)
        native_request = request
        if present_request is not None:
            request = present_request(stage, native_request, draft)
        if stage not in captures:
            return finish("awaiting_" + stage, stage=stage, request=request)
        record = captures[stage]
        _sealed(record, "capture")
        capture = FirstResponse.model_validate(record["specification"])
        raw = bytes.fromhex(capture.raw_hex) if capture.raw_hex is not None else None
        _same(
            record,
            capture_response(
                cast(Stage, stage),
                request,
                raw,
                capture_id=capture.capture_id,
                captured_at=capture.captured_at,
            ),
        )
        if capture.capture_id in calls:
            raise ValueError("one capture identity cannot serve multiple stages")
        calls.add(capture.capture_id)
        entry: dict[str, Any] = {
            "stage": stage,
            "request_sha256": request["request_sha256"],
            "capture_sha256": record["record_sha256"],
            "raw_sha256": record["raw_sha256"],
            "status": "missing" if raw is None else "pending_validation",
        }
        if present_request is not None:
            entry["validation_request_sha256"] = (
                target_request if stage == "target" else native_request
            )["request_sha256"]
        completed.append(entry)
        if raw is None:
            return finish(stage + "_missing")
        try:
            _json(raw)
            if parse_response is not None:
                raw = parse_response(request, raw)
                entry["native_response_sha256"] = _sha(raw)
        except (ValueError, UnicodeError) as error:
            entry.update(status="invalid", error=str(error))
            return finish(stage + "_invalid")
        if stage == "target":
            result = bound = reference.validate_target_qualification(target_request, raw)
            if result["status"] == "valid" and _meaning(result["target"]) != _meaning(
                draft["plan"]["literal_target"]
            ):
                result = {"status": "invalid", "error": "literal target meaning changed"}
        elif stage == "interpretation":
            result = ibinding = interpretation.validate_interpretation_qualification(
                target_request, bound, irequest, raw
            )
        elif stage == "anchor":
            result = abinding = anchor.validate_target_contract(
                target_request, bound, arequest, raw
            )
            if result["status"] == "valid" and any(
                result["anchor"][k] != original["target_contract_binding"]["anchor"][k]
                for k in ("claim_layer", "target_time_text", "temporal_basis")
            ):
                result = {"status": "invalid", "error": "target time or claim layer changed"}
        elif stage == "source":
            result = applicability.validate_applicability_qualification(
                target_request, bound, arequest, abinding, srequest, raw
            )
            if result["status"] == "valid":
                bundle = review.prepare_proposal_bundle(
                    target_request,
                    bound,
                    irequest,
                    ibinding,
                    arequest,
                    abinding,
                    srequest,
                    result,
                    max_proposals=1,
                )
        elif stage == "generation":
            result = proposal = review.validate_proposal(bundle, "original", raw)
        else:
            result = review.validate_review(bundle, native_request, raw)
        entry.update(
            status=result["status"],
            error=result.get("error"),
            operational_reason=result.get("operational_reason"),
        )
        if result["status"] != "valid":
            return finish(stage + "_invalid")
        if stage == "generation" and proposal["wire_answer"]["answer"] == "abstain":
            return finish("model_abstention", "abstain")
        if stage == "review":
            resolved = review.resolve_lanes(
                bundle, {"original": proposal}, {"original": (native_request, result)}
            )["original_target_primary"]
            entry["blockers"] = result["blockers"]
            return finish(resolved["status"], resolved["answer"])
    raise AssertionError("unreachable continuation state")


def _json(raw: bytes) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key: " + key)
            result[key] = value
        return result

    def constant(value: str) -> Any:
        raise ValueError("nonfinite JSON number: " + value)

    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=constant)
    if not isinstance(value, dict):
        raise ValueError("JSON object required")
    return cast(dict[str, Any], value)


def _read(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular artifact file required")
    return _json(path.read_bytes())


def _write(path: Path, value: dict[str, Any]) -> None:
    raw = _bytes(value)
    with path.open("xb") as stream:
        stream.write(raw)


def start_session(
    root: Path, bundle: dict[str, Any], proposal: dict[str, Any], specification: dict[str, Any]
) -> dict[str, Any]:
    plan = prepare_plan(bundle, proposal, specification)
    original = {"bundle": copy.deepcopy(bundle), "proposal": copy.deepcopy(proposal)}
    root.mkdir(parents=True, exist_ok=False)
    _write(root / "original.json", original)
    _write(root / "plan.json", plan)
    manifest = _record(
        "session",
        original_sha256=_sha(_bytes(original)),
        plan_sha256=plan["record_sha256"],
        maximum_clarification_steps=1,
        maximum_model_responses=6,
        attempts_per_stage=1,
        provider_dispatch=False,
    )
    _write(root / "session.json", manifest)
    return manifest


def _session(root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("regular session directory required")
    original, plan, manifest = (
        _read(root / n) for n in ("original.json", "plan.json", "session.json")
    )
    expected = _record(
        "session",
        original_sha256=_sha(_bytes(original)),
        plan_sha256=plan["record_sha256"],
        maximum_clarification_steps=1,
        maximum_model_responses=6,
        attempts_per_stage=1,
        provider_dispatch=False,
    )
    _same(manifest, expected)
    _verify_plan(original["bundle"], original["proposal"], plan)
    return original["bundle"], original["proposal"], plan


def session_outcome(root: Path) -> dict[str, Any]:
    bundle, proposal, plan = _session(root)
    for prefix in ("capture", "request"):
        if any(
            p.name not in {f"{prefix}-{s}.json" for s in STAGES}
            for p in root.glob(prefix + "-*.json")
        ):
            raise ValueError("unscheduled stage artifact")

    def awaiting(status: str) -> dict[str, Any]:
        if any(
            (root / ("capture-" + s + ".json")).exists()
            or (root / ("capture-" + s + ".json")).is_symlink()
            for s in STAGES
        ):
            raise ValueError("capture supplied before intake completed")
        return _record(
            "intake-state",
            plan_sha256=plan["record_sha256"],
            original={"case_id": bundle["target_request"]["public"]["id"], "answer": "abstain"},
            continuation={"case_id": None, "answer": None, "status": status},
            counts={
                "original_cases": 1,
                "continuation_attempts": 1,
                "prepared_new_cases": 0,
                "recorded_stage_attempts": 0,
                "received_model_responses": 0,
                "binary_continuations": 0,
            },
            next_stage=None,
            next_request=None,
            publication_authority="none",
            semantic_truth_verified=False,
            historical_score_modified=False,
        )

    def absent(name: str) -> bool:
        path = root / name
        return not path.exists() and not path.is_symlink()

    if plan["status"] != "clarification_ready" and absent("draft.json"):
        return awaiting(plan["status"])
    if absent("evidence.json"):
        if not absent("context.json") or not absent("draft.json"):
            raise ValueError("context or draft supplied before evidence")
        return awaiting("awaiting_evidence")
    evidence = _read(root / "evidence.json")
    _verify_evidence(plan, evidence)
    if absent("context.json"):
        if not absent("draft.json"):
            raise ValueError("draft supplied before context review")
        return awaiting("awaiting_context_review")
    context = _read(root / "context.json")
    _same(
        context, record_context_review(bundle, proposal, plan, evidence, context["specification"])
    )
    if absent("draft.json"):
        return awaiting("awaiting_draft")
    evidence, context, draft = (
        _read(root / n) for n in ("evidence.json", "context.json", "draft.json")
    )
    _same(draft, prepare_draft(bundle, proposal, plan, evidence, context))
    captures = {
        stage: _read(root / ("capture-" + stage + ".json"))
        for stage in STAGES
        if (root / ("capture-" + stage + ".json")).exists()
        or (root / ("capture-" + stage + ".json")).is_symlink()
    }
    outcome = evaluate_continuation(draft, captures)
    for entry in outcome["stages"]:
        request = _read(root / ("request-" + entry["stage"] + ".json"))
        if (
            request["request_sha256"] != entry["request_sha256"]
            or legacy.digest({k: v for k, v in request.items() if k != "request_sha256"})
            != entry["request_sha256"]
        ):
            raise ValueError("prepared request file changed")
    return outcome


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=["start", "evidence", "context", "draft", "next", "capture", "status", "export"],
    )
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--proposal", type=Path)
    parser.add_argument("--spec", type=Path)
    parser.add_argument("--document", type=Path)
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--reply", type=Path)
    parser.add_argument("--missing", action="store_true")
    parser.add_argument("--capture-id")
    parser.add_argument("--at")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        root = args.session
        if args.command == "start":
            if not args.bundle or not args.proposal or not args.spec:
                raise ValueError("start requires bundle, proposal and reviewed spec")
            result = start_session(root, _read(args.bundle), _read(args.proposal), _read(args.spec))
        else:
            bundle, proposal, plan = _session(root)
            if args.command == "evidence":
                if not args.spec:
                    raise ValueError("evidence specification required")
                result = record_evidence(
                    plan,
                    _read(args.spec),
                    document=args.document.read_bytes() if args.document else None,
                )
                _write(root / "evidence.json", result)
            elif args.command == "context":
                if not args.spec:
                    raise ValueError("context review specification required")
                result = record_context_review(
                    bundle, proposal, plan, _read(root / "evidence.json"), _read(args.spec)
                )
                _write(root / "context.json", result)
            elif args.command == "draft":
                result = prepare_draft(
                    bundle,
                    proposal,
                    plan,
                    _read(root / "evidence.json"),
                    _read(root / "context.json"),
                )
                _write(root / "draft.json", result)
            else:
                result = session_outcome(root)
                if args.command == "next" and result["next_request"] is not None:
                    path = root / ("request-" + result["next_stage"] + ".json")
                    if path.exists() or path.is_symlink():
                        _same(_read(path), result["next_request"])
                    else:
                        _write(path, result["next_request"])
                elif args.command == "capture":
                    if args.stage != result["next_stage"] or result["next_request"] is None:
                        raise ValueError("capture stage is not currently prepared")
                    if bool(args.reply) == bool(args.missing) or not args.capture_id or not args.at:
                        raise ValueError(
                            "one reply/missing marker, capture ID and timestamp required"
                        )
                    _same(_read(root / ("request-" + args.stage + ".json")), result["next_request"])
                    captured = capture_response(
                        cast(Stage, args.stage),
                        result["next_request"],
                        args.reply.read_bytes() if args.reply else None,
                        capture_id=args.capture_id,
                        captured_at=args.at,
                    )
                    _write(root / ("capture-" + args.stage + ".json"), captured)
                    result = session_outcome(root)
                elif args.command == "export" and not args.output:
                    raise ValueError("export requires an exclusive output path")
        if args.output:
            _write(args.output, result)
        print(
            json.dumps(
                {
                    k: result[k]
                    for k in (
                        "format",
                        "record_sha256",
                        "status",
                        "original",
                        "continuation",
                        "counts",
                        "next_stage",
                    )
                    if k in result
                }
            )
        )
        return 0
    except (KeyError, TypeError, ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
