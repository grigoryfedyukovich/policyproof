"""Admission for a caller-verified, complete set of record facts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-complete-record-v1"


class CompleteRecordCapture(Record):
    """Literal lookup bytes and their evaluator-trusted receipt."""

    request: dict[str, Any]
    raw_hex: str
    receipt: dict[str, Any]


@dataclass(frozen=True)
class CompletePrediction:
    request: dict[str, Any]
    target: dict[str, Any]
    required_support: tuple[tuple[frozenset[str], str], ...]
    replies: tuple[qa.FactReply, ...]

    def instructions(self) -> bytes:
        return (
            b"Copy the three bound target values verbatim into interpretation. "
            b"For a binary answer, cite each supplied record lookup as a decisive observed_fact, "
            b"along with the decisive policy clauses. Treat the stated target, scope, and lookup "
            b"results as supplied inputs. Leave assumptions empty when those inputs suffice. "
            b"Abstain if the decision requires an additional assumption or lacks support.\n"
            b"Bound target: " + io._canonical(self.target) + b"\n"
        )


def required_fields(initial_request: dict[str, Any]) -> list[dict[str, Any]]:
    """Check the exact public target and its explicitly anchored record fields."""
    qa.verify_prediction_request(initial_request)
    if not initial_request.get("record_only") or not initial_request.get("semantic_target"):
        raise ValueError("complete record lookup requires an explicit record-only target")
    target = initial_request["semantic_target"]["target"]
    parts = target["identity"]["parts"]
    if len(parts) != 1 or parts[0]["polarity"] != "positive":
        raise ValueError("complete record lookup requires one affirmative proposition")
    if not target["meaning"].strip() or not target["scope_description"].strip():
        raise ValueError("complete record lookup requires a nonblank proposition and scope")
    coverage: list[dict[str, Any]] = initial_request["record_coverage"]
    if not coverage:
        raise ValueError("a qualified record lookup requires record fields")
    identities = [entry["record_identity"] for entry in coverage]
    if len(set(map(io._canonical, identities))) != len(identities):
        raise ValueError("complete record lookup requires distinct record fields")
    scope_anchors = {a["quote"] for a in parts[0]["scope"] + parts[0]["time"]}
    if any(identity["scope"] not in scope_anchors for identity in identities):
        raise ValueError("each record scope must be explicitly anchored in the target")
    return coverage


def prepare_lookup(
    initial_request: dict[str, Any], *, snapshot_sha256s: list[str]
) -> dict[str, Any]:
    """Bind the caller's exhaustive field plan to the original reviewed question.

    The trusted caller qualifies the target, exhaustiveness, snapshot provenance
    and literal lookup values. The runner checks identity and capture binding.
    Snapshots follow the order of the original verified record coverage.
    Capture a JSON object with a fields list, copying each lookup field and
    adding its literal reply. Only definite yes and no replies qualify.
    """
    coverage = required_fields(initial_request)
    if len(coverage) != len(snapshot_sha256s):
        raise ValueError("one verified snapshot is required for each required record field")
    if any(re.fullmatch(io._SHA_PATTERN, sha) is None for sha in snapshot_sha256s):
        raise ValueError("complete record lookup requires literal snapshot digests")
    return {
        "protocol": PROTOCOL,
        "initial_request_sha256": io._digest(io._canonical(initial_request)),
        "fields": [
            {
                "record_identity": dict(entry["record_identity"]),
                "snapshot_sha256": sha,
                "question": entry["primitive_question"],
            }
            for entry, sha in zip(coverage, snapshot_sha256s, strict=True)
        ],
    }


def verify_lookup(initial: dict[str, Any], lookup: dict[str, Any]) -> None:
    """Verify that the evaluator's lookup plan binds the exact initial request."""
    try:
        expected = prepare_lookup(
            initial,
            snapshot_sha256s=[row["snapshot_sha256"] for row in lookup["fields"]],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("invalid lookup plan") from error
    if expected != lookup:
        raise ValueError("lookup plan belongs to different inputs")


def verify_reply(
    lookup: dict[str, Any], raw: bytes, receipt: dict[str, Any]
) -> list[dict[str, Any]]:
    """Check a captured observation against the exact requested fact identities."""
    io.verify_capture_receipt(receipt, request_bytes=io._canonical(lookup), reply_bytes=raw)
    reply = qa._strict(raw)
    fields = reply.get("fields")
    if set(reply) != {"fields"} or not isinstance(fields, list):
        raise ValueError("lookup reply requires a fields list")
    if len(fields) != len(lookup["fields"]):
        raise ValueError("lookup reply needs exactly the requested fields")
    for expected, supplied in zip(lookup["fields"], fields, strict=True):
        if not isinstance(supplied, dict) or supplied.get("reply") not in ("yes", "no", "unknown"):
            raise ValueError("lookup reply must give literal yes, no or unknown")
        if {k: v for k, v in supplied.items() if k != "reply"} != expected:
            raise ValueError("lookup reply does not match its field identity and snapshot")
    return fields


def prepare_answer(
    initial: dict[str, Any], fields: list[dict[str, Any]], *, reviewed: bool = False
) -> CompletePrediction | None:
    """Present definite verified replies to the original decision."""
    coverage = {entry["primitive_question"]: entry for entry in initial["record_coverage"]}
    lines = []
    for index, field in enumerate(fields, 1):
        observation = {k: v for k, v in field.items() if k != "snapshot_sha256"}
        lines.append(f"Record lookup {index}: {io._canonical(observation).decode('utf-8')}")

    public = dict(initial["public"])
    start = len(public["scenario"]) + 2
    public["scenario"] = "\n\n".join((public["scenario"], *lines))
    target = initial["semantic_target"]["target"]
    request = qa.prepare_prediction(
        public,
        protocol=qa.PREDICTION_PROTOCOL_V17 if reviewed else qa.PREDICTION_PROTOCOL,
        source_snapshot_identity=initial["source_snapshot_identity"],
        record_only=reviewed,
        record_coverage=[] if reviewed else None,
    )
    io.check_model_request(request)
    support = []
    for line, field in zip(lines, fields, strict=True):
        end = start + len(line)
        citations = frozenset(
            entry["citation_id"]
            for entry in request["citation_catalog"]
            if entry["source"] == "scenario" and entry["start"] <= start and end <= entry["end"]
        )
        if not citations:
            return None
        support.append((citations, coverage[field["question"]]["policy_clause"]))
        start = end + 2
    return CompletePrediction(
        request,
        {
            "yes_means": target["meaning"],
            "scope": target["scope_description"],
            "mode": target["identity"]["parts"][0]["mode"],
        },
        tuple(support),
        tuple(field["reply"] for field in fields),
    )


def scoped_reply_bytes(observation: dict[str, Any]) -> bytes:
    """Encode one source observation in the scoped reply format."""
    return io._canonical({"fields": [observation]})


def admit(
    initial: dict[str, Any],
    capture: CompleteRecordCapture,
    *,
    scoped_reply_sha256s: tuple[str, ...] | None = None,
) -> CompletePrediction | None:
    """Prepare an up-front prediction only for a complete, bound lookup reply."""
    try:
        verify_lookup(initial, capture.request)
        fields = verify_reply(capture.request, bytes.fromhex(capture.raw_hex), capture.receipt)
    except (TypeError, ValueError):
        return None
    if scoped_reply_sha256s is not None and scoped_reply_sha256s != tuple(
        io._digest(scoped_reply_bytes(field)) for field in fields
    ):
        return None
    if any(field["reply"] == "unknown" for field in fields):
        return None
    return prepare_answer(initial, fields)


def decide(
    prepared: CompletePrediction,
    raw: bytes,
) -> dict[str, Any]:
    return assess(prepared, qa.validate_prediction(prepared.request, raw))


def assess(prepared: CompletePrediction, checked: dict[str, Any]) -> dict[str, Any]:
    """Release only a same-target response citing every required record and rule."""
    if checked["status"] != "valid":
        return {"answer": "abstain", "reason": "prediction_invalid", "operational_failure": True}
    proposal = checked["proposal"]
    answer: Literal["yes", "no", "abstain"] = proposal["answer"]
    if answer == "abstain":
        return {"answer": answer, "reason": "initial_abstain"}
    interpretation = proposal["interpretation"]
    if any(interpretation[key] != value for key, value in prepared.target.items()):
        return {"answer": "abstain", "reason": "complete_record_target_changed"}
    if proposal["uncertainties"] or proposal["assumptions"]:
        return {"answer": "abstain", "reason": "complete_record_unresolved"}
    catalog = qa.legacy._citation_map(prepared.request)
    decisive = [proposal["grounds"][i] for i in proposal["decisive_ground_indices"]]
    observed = {
        cid
        for ground in decisive
        if ground["kind"] == "observed_fact"
        for cid in ground["evidence_ids"]
    }
    rules = [
        catalog[cid]
        for ground in decisive
        if ground["kind"] == "source_rule"
        for cid in ground["evidence_ids"]
    ]
    if any(
        not citations & observed
        or not qa._matches_cited_policy_span(
            prepared.request["public"]["policy_text"], clause, rules
        )
        for citations, clause in prepared.required_support
    ):
        return {"answer": "abstain", "reason": "complete_record_missing_support"}
    return {"answer": answer, "reason": "complete_record_supported"}
