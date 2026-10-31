"""Benchmark-leak firewall: forbidden-key scan, held-out strings, evidence-source resolution."""

from __future__ import annotations

import json
from typing import Any

from . import bench_errors, dataset, state

EVIDENCE_SOURCE_DOCUMENT = "document"
EVIDENCE_SOURCE_ORACLE_SPANS = "oracle-spans"
# ConditionalQA's ``evidences`` are annotator-selected answer-supporting
# spans.  They are not a retrieval result and therefore cannot be a valid
# input to an end-to-end evaluation.  Keep the legacy name solely to produce a
# clear configuration error below; do not make it a selectable mode.
EVIDENCE_SOURCE_CHOICES = (EVIDENCE_SOURCE_DOCUMENT,)
# Superset of EVIDENCE_SOURCE_CHOICES used only for the "is this even a
# recognized value" check inside resolve_evidence_source. EVIDENCE_SOURCE_
# CHOICES stays narrow so argparse's own --evidence-source choices list
# never offers oracle-spans as a selectable option; this set exists so a
# caller who passes "oracle-spans" directly (bypassing argparse, e.g. a
# test or another internal caller) still reaches the specific, clearly
# labelled BenchConfigError below instead of a generic "unknown value"
# ValueError -- without this, that branch is unreachable dead code, since
# "oracle-spans" would already fail the recognized-value check first.
_EVIDENCE_SOURCE_KNOWN = (EVIDENCE_SOURCE_DOCUMENT, EVIDENCE_SOURCE_ORACLE_SPANS)

# Benchmark/evaluator fields that must never appear as keys in an LLM payload.
# This is deliberately broader than just the answer label: annotator-selected
# evidence, dataset identifiers and source URLs can reveal benchmark structure
# or enable lookup/memorisation even when they do not literally contain gold.
_FORBIDDEN_GOLD_PAYLOAD_KEYS = frozenset({
    "answers",
    "answer_index",
    "gold",
    "gold_answer",
    "ground_truth",
    "not_answerable",
    "evidences",
    "oracle",
    "oracle_evidence",
    "item_id",
    "document_title",
    "document_url",
    "url",
})

# Fields whose content is HONESTLY derived from the source document via
# Phase 1 formalization (compiled rules rendered back to English --
# outcome_candidate_rules -- and filtered vocabulary labels --
# policy_vocabulary), exempted from assert_no_benchmark_leak's gold-string
# scan for exactly the reason Phase 1 payloads are exempted entirely (see
# that function's own comment): an accurate extractive gold answer is
# often a verbatim quote from the document, and honest, leak-free Phase 1
# formalization (EVIDENCE_SOURCE_DOCUMENT mode -- see
# resolve_evidence_source's docstring) can and should carry that fact
# forward into the compiled policy the question/scenario phases reason
# over. Scanning these fields would false-positive on exactly that kind of
# honest formalization -- for example, a gold value may also occur verbatim
# in the source document and therefore legitimately appear in a compiled
# policy rule. A naive value scan would mistake that source-derived content
# for leakage even though no withheld answer field entered the payload.
#
# NOT exempted, and still scanned: every OTHER field, including "question"
# and "scenario" themselves (a genuine leak pasted directly into either of
# those, rather than arising from honest compiled-rule content, is exactly
# what this scan exists to catch) and the unconditional withheld-KEY check
# above (_withheld_key_path / _FORBIDDEN_GOLD_PAYLOAD_KEYS), which this
# does not touch at all.
_DOCUMENT_DERIVED_PAYLOAD_KEYS = frozenset({
    "outcome_candidates",
    "outcome_candidate_rules",
    "outcome_modal_families",
    "policy_vocabulary",
    "grounding_candidates",
})

# Secondary scenario/question calls may resend the output of the immediately
# preceding isolated translator plus its local schema-validation diagnostics.
# Those values are derived only from already-permitted scenario/question text
# and document-derived vocabulary; they have no benchmark-gold input channel.
# Re-scanning them for literal gold overlap creates false positives when the
# model echoes a source phrase into an enum member, unsupported fragment, or
# validation error.  Keep this exemption scoped to audit/repair trace labels;
# initial scenario/question payloads do not get it.
_SECONDARY_DERIVED_PAYLOAD_KEYS = frozenset({
    "candidate_conclusion",
    "candidate_envelope",
    "candidate_premise",
    "existing_question",
    "existing_scenario",
    "refine_diagnostics",
    "refine_targets",
    "validation_error",
})


def _blob_for_leak_scan(payload: Any, *, trace_label: str = "") -> Any:
    """Return the payload view used only for held-out-value substring scans.

    Deterministic Phase-1/source-derived fields are always omitted.  On
    scenario/question semantic-audit and repair hops, prior-model/validator
    artifacts are omitted as well.  Withheld-key checks still inspect the full
    original payload before this function is called.
    """
    label = (trace_label or "").lower()
    omitted = set(_DOCUMENT_DERIVED_PAYLOAD_KEYS)
    if "repair" in label or "semantic_audit" in label or label.startswith("refine_"):
        omitted.update(_SECONDARY_DERIVED_PAYLOAD_KEYS)
    if isinstance(payload, dict):
        return {
            k: _blob_for_leak_scan(v, trace_label=trace_label)
            for k, v in payload.items()
            if str(k).lower() not in omitted
        }
    if isinstance(payload, list):
        return [_blob_for_leak_scan(v, trace_label=trace_label) for v in payload]
    return payload


def collect_held_out_leak_strings(item: dict[str, Any], answer_index: int = 0) -> list[str]:
    """Distinctive gold strings that must not appear as dedicated payload fields.

    Short yes/no answers are omitted: those tokens occur in ordinary policy
    English and cannot be scanned for. Isolation for yes/no is key-based
    (see assert_no_benchmark_leak). Longer WH_VALUE answers are included.
    Gold *conditions* are not scanned against document text — they are
    usually excerpts of the source policy itself.
    """
    out: list[str] = []
    answers = item.get("answers") or []
    if not answers:
        return out
    idx = min(max(answer_index, 0), len(answers) - 1)
    ans = answers[idx]
    text = ans[0] if isinstance(ans, (list, tuple)) else str(ans)
    # strip_html() can now emit embedded newlines for a multi-block answer
    # (see its own docstring) -- collapsed to spaces here because this
    # string is matched with a plain substring check against a
    # json.dumps()'d payload blob (assert_no_benchmark_leak), where a
    # literal newline is escaped to the two-character sequence "\n" and
    # would silently never match a raw newline byte on this side.
    text = " ".join(dataset.strip_html(str(text)).split())
    # Skip yes/no (key-based isolation only).
    if not text or text.lower() in {"yes", "no"}:
        return out
    # Skip short single-token golds: they routinely appear in ordinary policy
    # English and produce false BenchmarkLeakError hits when
    # formalizer labels reuse the same word. Require either multi-word gold
    # or a longer distinctive phrase.
    tokens = text.split()
    if len(tokens) < 2 and len(text) < 24:
        return out
    if len(text) < 12:
        return out
    out.append(text)
    return out


def resolve_evidence_source(
    *,
    evidence_source: str,
    evidences: list[Any] | None,
    document_text: str,
    max_chars: int,
) -> tuple[str, str, bool]:
    """Choose Phase 1 policy text.

    Returns (text, source_label, oracle_evidence).

    ``document`` (default, leak-free): full source document only. Never
    falls back to annotator spans — that would reintroduce oracle retrieval.

    ``oracle-spans`` was accepted by older versions but is now rejected.  A
    prominently labelled oracle run still contaminates aggregate metrics and
    makes it too easy for callers to mix incomparable numbers.
    """
    source = (evidence_source or EVIDENCE_SOURCE_DOCUMENT).strip().lower()
    if source not in _EVIDENCE_SOURCE_KNOWN:
        raise ValueError(
            f"unknown --evidence-source {evidence_source!r}; "
            f"expected one of {EVIDENCE_SOURCE_CHOICES}"
        )
    # Do not even derive a candidate string from ``evidences`` here.  Keeping
    # oracle spans out of this path avoids accidental trace/log exposure and
    # makes the document-only contract locally obvious.
    doc_text = (document_text or "").strip()
    cap = int(max_chars)
    if cap <= 0:
        raise bench_errors.BenchConfigError("--max-chars must be positive; partial/empty evidence is not evaluated")
    if source == EVIDENCE_SOURCE_ORACLE_SPANS:
        raise bench_errors.BenchConfigError(
            "oracle annotator spans are evaluation labels, not retrieval input; "
            "this runner accepts only --evidence-source document"
        )
    if doc_text:
        if len(doc_text) > cap:
            raise bench_errors.BenchConfigError(
                f"source document is {len(doc_text)} characters, above --max-chars={cap}; "
                "refusing to score a truncated document"
            )
        return doc_text, "full source document (no gold spans)", False
    return "", "full source document missing", False


def vocab_learn_block_reason(
    *,
    vocab_learn: bool,
    split: str,
    allow_eval_vocab_learn: bool,
) -> str | None:
    """Disallow benchmark-time vocabulary mutation on every split.

    The former dev-only block missed the larger reproducibility problem: a
    mutable ontology lets the outcome of one run change the inputs of a later
    one.  A vocabulary can be trained and versioned outside this harness, but
    this evaluator must consume a frozen file.
    """
    if vocab_learn:
        return (
            "--vocab-learn is disabled: benchmark runs must use a frozen "
            "vocabulary and may not mutate it from any evaluated item."
        )
    return None


def _forbidden_key_path(obj: Any, path: str = "$") -> str | None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            child = f"{path}.{key}"
            if str(key).lower() in _FORBIDDEN_GOLD_PAYLOAD_KEYS:
                return child
            found = _forbidden_key_path(value, child)
            if found:
                return found
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            found = _forbidden_key_path(value, f"{path}[{i}]")
            if found:
                return found
    return None


def withheld_fields_for_phase(trace_label: str) -> frozenset[str]:
    """Fields that a given LLM phase must never receive, plus gold keys."""
    gold = _FORBIDDEN_GOLD_PAYLOAD_KEYS
    label = (trace_label or "").lower()
    if "question" in label:
        return gold | frozenset({"scenario"})
    if "scenario" in label or "premise" in label:
        return gold | frozenset({"question"})
    # Phase 1 formalize / CAR / atom / formalize_repair
    return gold | frozenset({"question", "scenario"})


def _withheld_key_path(obj: Any, withheld: frozenset[str], path: str = "$") -> str | None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            child = f"{path}.{key}"
            if str(key).lower() in withheld:
                return child
            found = _withheld_key_path(value, withheld, child)
            if found:
                return found
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            found = _withheld_key_path(value, withheld, f"{path}[{i}]")
            if found:
                return found
    return None


def _safe_validation_error_details(exc: Any) -> list[dict[str, Any]]:
    """Return only repair-useful, leak-safe Pydantic validation diagnostics.

    Pydantic v2's JSON serialization adds a documentation ``url`` field to
    each error and may also include raw ``input`` / ``ctx`` values.  Those
    fields are unnecessary for repair and can collide with the benchmark's
    withheld-key guard (``url`` is intentionally forbidden on LLM payloads).
    Keep only the structural location, human-readable message, and stable
    error type.  This projection is JSON-serializable and contains no raw
    exception objects or framework metadata.
    """
    try:
        errors = exc.errors(include_url=False, include_context=False, include_input=False)
    except TypeError:
        # Compatibility with Pydantic versions whose ``errors`` method does
        # not expose all of the v2 keyword switches.
        errors = exc.errors()
    safe: list[dict[str, Any]] = []
    for entry in errors:
        if not isinstance(entry, dict):
            continue
        loc = entry.get("loc", ())
        if isinstance(loc, (list, tuple)):
            safe_loc = [str(part) if not isinstance(part, (str, int)) else part for part in loc]
        else:
            safe_loc = [str(loc)]
        safe.append({
            "loc": safe_loc,
            "msg": str(entry.get("msg", "validation failed"))[:1500],
            "type": str(entry.get("type", "validation_error"))[:300],
        })
    return safe


def assert_no_benchmark_leak(
    payload: dict[str, Any],
    *,
    trace_label: str = "",
    leak_strings: list[str] | None = None,
) -> None:
    """Hard-fail if a payload would send held-out gold or a withheld phase field.

    Called from _raw_call so every formalize / scenario / question / repair
    hop is covered, including replay.
    """
    withheld = withheld_fields_for_phase(trace_label)
    path = _withheld_key_path(payload, withheld)
    if path:
        raise bench_errors.BenchmarkLeakError(
            f"LLM payload for phase {trace_label!r} contains held-out field "
            f"{path}. Gold answers and cross-phase inputs must never be sent "
            "to the model."
        )
    # Distinctive (non yes/no) gold strings are checked only on scenario /
    # question hops. Phase 1 payloads *are* the policy text, which often
    # contains a WH_VALUE gold span as a substring — scanning them would
    # false-positive on honest full-document formalization. The withheld-
    # fields check above still runs unconditionally for every phase,
    # including Phase 1 -- only this substring scan is scoped to
    # scenario/question.
    label = (trace_label or "").lower()
    if "scenario" not in label and "question" not in label:
        return
    blob = json.dumps(_blob_for_leak_scan(payload, trace_label=trace_label), ensure_ascii=False).lower()
    strings = leak_strings if leak_strings is not None else state._HELD_OUT_LEAK_STRINGS
    for raw in strings:
        text = (raw or "").strip()
        if len(text) < 12:
            continue
        if text.lower() in blob:
            raise bench_errors.BenchmarkLeakError(
                f"LLM payload for phase {trace_label!r} contains held-out "
                f"gold string {text[:80]!r}."
            )
