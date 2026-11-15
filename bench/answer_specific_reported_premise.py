"""Shared reviewed subject-bound premise presentation for V2 source/native requests.

The presentation is opt-in for native continuation requests.  It exposes the
same reviewed supplied-snapshot premise to independent source review and native
stages without assigning policy-predicate truth or authenticating an external
identity.  Source-document support is copied only from already verified bytes.
"""

from __future__ import annotations

import copy
from typing import Any, Final

PROFILE: Final = "reviewed-subject-bound-premise-v1"
_MAX_DOCUMENT_CONTEXT: Final = 1200

GUIDANCE: Final = """
Reviewed subject-bound premise presentation: the reported_value belongs only to the
reviewed clarification question.  It does not itself assign truth to every bound source
fact, threshold predicate, eligibility condition, or final policy answer.  Use the
reported_statement, reviewed subject scope, and exact byte-derived quote support together.
The subject association is a reviewed supplied-snapshot binding, not an authenticated
real-world identity.  A byte-derived context excerpt supplies surrounding source text only;
it is not an institutional parser result.  Preserve unknown residency, citizenship,
provenance, or other answer-material conditions.  A supplied age or other field may settle
that field while leaving a derived policy predicate or final answer false or unknown.
"""


def source_fact_bindings(draft: dict[str, Any]) -> list[dict[str, Any]]:
    """Return reviewed source-fact scope without treating the rows as truth assignments."""
    rows = []
    for fact in draft["plan"]["selected_source_facts"]:
        row = {
            key: copy.deepcopy(fact[key])
            for key in (
                "fact_id",
                "description",
                "condition_id",
                "predicate_id",
                "source_role",
                "source_exception_id",
            )
            if key in fact
        }
        if not row.get("fact_id") or not row.get("description"):
            raise ValueError("reviewed source fact lacks identity or subject description")
        rows.append(row)
    if not rows:
        raise ValueError("reviewed source fact binding required")
    return rows


def reviewed_reported_observation(draft: dict[str, Any]) -> dict[str, Any]:
    """Build the legacy-compatible reviewed observation shared by both presentations."""
    plan = draft["plan"]["specification"]
    evidence = draft["evidence"]["specification"]
    value = evidence["value"]
    if value not in {"true", "false"} or evidence["status"] != "supported":
        raise ValueError("only a supported explicit reported value can be presented")
    statement = plan["true_statement"] if value == "true" else plan["false_statement"]
    quoted = copy.deepcopy(evidence["citations"]) if evidence["origin"] == "source_document" else []
    return {
        "status": "reviewed_reported_observation",
        "reported_value": value,
        "reported_statement": statement,
        "source_fact_bindings": source_fact_bindings(draft),
        "record_id": evidence["record_id"],
        "origin": evidence["origin"],
        "observed_at": evidence["observed_at"],
        "recorded_at": evidence["recorded_at"],
        "evidence_status": evidence["status"],
        "quoted_evidence": quoted,
        "quote_integrity_verified": evidence["origin"] == "source_document",
        "reviewed_subject_binding": True,
        "typed_field_observations_present": bool(
            draft["evidence_context"].get("field_observations")
        ),
        "typed_field_verification_required": False,
        "source_authenticity_verified": False,
        "semantic_truth_verified": False,
        "scope": "supplied_snapshot_reported_premise_only",
    }


def _quote_support(draft: dict[str, Any]) -> dict[str, Any]:
    evidence = draft["evidence"]["specification"]
    if evidence["origin"] != "source_document":
        return {
            "origin": "user_report",
            "available": False,
            "reason": "No source-document bytes accompany a user report.",
        }

    raw_hex = draft["evidence"].get("document_raw_hex")
    if not isinstance(raw_hex, str):
        raise ValueError("source-document premise is missing retained document bytes")
    text = bytes.fromhex(raw_hex).decode("utf-8")
    contexts = []
    for citation in evidence["citations"]:
        start, end = citation["start"], citation["end"]
        if text[start:end] != citation["quote"]:
            raise ValueError("reviewed citation no longer matches retained evidence bytes")
        if len(text) <= _MAX_DOCUMENT_CONTEXT:
            context_start, context_end = 0, len(text)
        else:
            room = _MAX_DOCUMENT_CONTEXT - (end - start)
            if room < 0:
                context_start, context_end = start, end
            else:
                before = room // 2
                context_start = max(0, start - before)
                context_end = min(len(text), context_start + _MAX_DOCUMENT_CONTEXT)
                context_start = max(0, context_end - _MAX_DOCUMENT_CONTEXT)
        contexts.append(
            {
                "citation": copy.deepcopy(citation),
                "context_start": context_start,
                "context_end": context_end,
                "context_quote": text[context_start:context_end],
                "context_integrity_verified": True,
            }
        )
    return {
        "origin": "source_document",
        "available": True,
        "document_id": evidence["document_id"],
        "document_sha256": evidence["document_sha256"],
        "contexts": contexts,
        "support_kind": "byte_derived_context_around_reviewed_quote",
        "institutional_parser_claimed": False,
        "source_authenticity_verified": False,
        "semantic_truth_verified": False,
    }


def prepare_premise_view(draft: dict[str, Any]) -> dict[str, Any]:
    """Build the versioned shared view bound to all reviewed V2 input records."""
    basis = draft["assessment_basis"]
    basis_spec = basis["specification"]
    if basis_spec["basis"] != "supplied_snapshot":
        raise ValueError("subject-bound premise presentation requires supplied_snapshot")
    if draft["status"] != "ready_for_fresh_qualification":
        raise ValueError("subject-bound premise presentation requires a ready V2 draft")
    observation = reviewed_reported_observation(draft)
    context = draft["context_review"]["specification"]
    if context["status"] != "compatible":
        raise ValueError("subject-bound premise requires compatible reviewed context")

    return {
        "profile": PROFILE,
        "binding": {
            "original_public_sha256": draft["plan"]["original_public_sha256"],
            "literal_target_sha256": basis_spec["literal_target_sha256"],
            "plan_sha256": draft["plan"]["record_sha256"],
            "evidence_sha256": draft["evidence"]["record_sha256"],
            "context_review_sha256": draft["context_review"]["record_sha256"],
            "basis_record_sha256": basis["record_sha256"],
            "new_public_sha256": draft["new_public_sha256"],
        },
        "reviewed_subject_scope": {
            "status": "reviewed_same_hypothetical_subject",
            "source_fact_bindings": copy.deepcopy(observation["source_fact_bindings"]),
            "reported_statement": observation["reported_statement"],
            "binding_basis": "reviewed_plan_source_facts_and_reported_statement",
            "real_world_identity_verified": False,
        },
        "reviewed_reported_observation": observation,
        "subject_value_quote_support": _quote_support(draft),
        "context_review_provenance": {
            key: copy.deepcopy(context[key])
            for key in (
                "status",
                "evidence_ids",
                "reviewer_id",
                "review_record_id",
                "reviewed_at",
                "reason",
            )
        },
        "clarification_semantics": {
            "reported_value_scope": "clarification_query_only",
            "source_fact_truth_assigned": False,
            "policy_predicate_truth_assigned": False,
            "final_answer_truth_assigned": False,
        },
        "source_authenticity_verified": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
