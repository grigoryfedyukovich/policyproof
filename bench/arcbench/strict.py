"""Strict (sealed-protocol) runner: ``strict_main`` and helpers."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import (
    answer_gates,
    bench_errors,
    constants,
    dataset,
    phase2_atoms,
    question_match,
)

_STRICT_PROTOCOL = "conditionalqa-sealed-v1"
_STRICT_FORBIDDEN_KEYS = frozenset({
    "answer", "answers", "answer_index", "evidence", "evidences", "gold",
    "gold_answer", "ground_truth", "id", "item_id", "label", "labels",
    "not_answerable", "oracle", "oracle_evidence", "url",
})
_MAX_PARTICIPANT_OUTPUT_BYTES = 1_000_000


def _strict_digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _strict_assert_public(value: Any, path: str = "$") -> None:
    """Reject accidental evaluator fields in the participant input.

    This is a key-based firewall.  It must not scan document text for a gold
    string: an answer can legitimately appear in the policy document the
    participant is supposed to reason over.
    """
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in _STRICT_FORBIDDEN_KEYS:
                raise bench_errors.BenchConfigError(f"sealed task contains forbidden field {path}.{key}")
            _strict_assert_public(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _strict_assert_public(child, f"{path}[{index}]")


def _negative_obligation_refs(expr: Any, negative: bool = False) -> set[str]:
    """Find obligation atoms in negative Boolean polarity, including implications."""
    op = getattr(getattr(expr, "op", None), "value", None)
    if op == "ref":
        sid = str(expr.symbol_id)
        return {sid} if negative and sid.lower().startswith("must_") and not phase2_atoms._sid_is_must_not(sid) else set()
    if op == "not":
        return _negative_obligation_refs(expr.arg, not negative)
    if op == "implies":
        return (_negative_obligation_refs(expr.antecedent, not negative)
                | _negative_obligation_refs(expr.consequent, negative))
    if op in ("and", "or"):
        return set().union(*(_negative_obligation_refs(x, negative) for x in expr.args))
    return set()


def _deterministic_semantic_audit(
    question_text: str, conclusion_expr: Any, outcome_candidates: list[str] | None,
    module: Any,
    unsupported_fragments: Any = None,
) -> tuple[bool, str]:
    """Validate the closed typed interface, without claiming to judge prose.

    Every well-typed Boolean formula over declared symbols is admissible,
    including negated modal atoms, input facts, and Boolean constants --
    except that a permission- or refusal-framed question is the proposition
    may_X, so a conclusion mentioning a ban (must_not_*) or a negated
    obligation (not must_*) is a different speech act and is rejected.

    B0+ adds two item-local abstention reasons: ``actor_mismatch`` when the
    queried sink's actor is not the question's actor, and
    ``unattached_exception`` when the queried action was tainted by an
    exception that could not be attached to a rule.
    """
    _ = question_text, outcome_candidates
    try:
        from app.dsl.ast import Expr
        from app.dsl.typecheck import validate_module, validate_claim_expressions
        conclusion = (Expr.model_validate(conclusion_expr) if isinstance(conclusion_expr, dict)
                      else conclusion_expr)
        if phase2_atoms._permission_framed(question_text):
            if _negative_obligation_refs(conclusion):
                return False, "negative obligation cannot express permission or refusal"
            bans = phase2_atoms._ban_symbol_ids(conclusion)
            if bans:
                return False, (
                    "ban literal cannot express permission or refusal "
                    f"(asks may_X, not must_not_X): {', '.join(sorted(bans))}"
                )
        env = validate_module(module)
        validate_claim_expressions(Expr.boolean(True), conclusion, env)
        from app.policy_builder.b0plus import (
            actor_mismatch_reason, unattached_exception_reason,
            unresolved_action_scope_reason,
        )
        mismatch = actor_mismatch_reason(
            question_text=question_text, conclusion_expr=conclusion, module=module,
        )
        if mismatch:
            return False, mismatch
        fragments = unsupported_fragments
        if fragments is None:
            fragments = getattr(module, "unsupported_fragments", None)
        scope_risk = unresolved_action_scope_reason(conclusion, module, fragments)
        if scope_risk:
            return False, scope_risk
        unattached = unattached_exception_reason(
            conclusion_expr=conclusion, unsupported=fragments,
        )
        if unattached:
            return False, unattached
        return True, "deterministic_semantic_audit:typed_declared_vocabulary"
    except Exception as exc:
        return False, f"deterministic_semantic_audit:invalid:{type(exc).__name__}:{exc}"


def _symbol_has_governing_rule(module: Any, symbol_id: str) -> bool:
    """True iff some compiled rule asserts ``symbol_id`` as a consequent.

    Structural only — walks ``module.rules``, no LLM, no renderer. Used
    exclusively by ``_deterministic_semantic_audit``.
    """
    if module is None or not symbol_id:
        return False
    for rule in getattr(module, "rules", None) or ():
        assertion = getattr(rule, "assertion", None)
        if assertion is None:
            continue
        op = getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", None))
        consequent = (
            getattr(assertion, "consequent", None)
            if op == "implies"
            else assertion
        )
        if consequent is None:
            continue
        try:
            asserted = question_match._collect_symbol_ids(consequent)
        except Exception:
            asserted = set(answer_gates._conclusion_symbol_ids(consequent))
        if symbol_id in asserted:
            return True
    return False


def _deterministic_outcome_presence_check(
    question_text: str,
    conclusion_expr: Any,
    outcome_candidates: list[str] | None,
    module: Any,
) -> tuple[bool, str]:
    """Back-compat alias. The real gate is ``_deterministic_semantic_audit``."""
    return _deterministic_semantic_audit(
        question_text, conclusion_expr, outcome_candidates, module,
    )


def _strict_public_task(item: dict[str, Any], document: dict[str, Any], max_chars: int) -> dict[str, Any]:
    """Build the complete, whitelist-only task disclosed to a participant."""
    source = dataset.doc_plain_text(document.get("contents") or [])
    scenario = dataset.strip_html(str(item.get("scenario") or ""))
    question = dataset.strip_html(str(item.get("question") or ""))
    if not source or not scenario or not question:
        raise bench_errors.BenchConfigError("item lacks a complete source document, scenario, or question")
    if len(source) > max_chars:
        raise bench_errors.BenchConfigError(
            f"source document ({len(source)} chars) exceeds --max-chars={max_chars}; "
            "the sealed evaluator refuses partial documents"
        )
    task = {
        "protocol": _STRICT_PROTOCOL,
        # Do not disclose item IDs or URLs: known corpus identifiers make
        # lookup/memorisation an avoidable source of benchmark contamination.
        "document": source,
        "scenario": scenario,
        "question": question,
        "response_contract": {
            "decisions": ["yes", "no", "abstain"],
            "committed_answer_requires_exact_document_citation": True,
            "abstain_when_unsupported": True,
        },
    }
    _strict_assert_public(task)
    return task


def _strict_parse_response(raw: str, document: str) -> tuple[str, str]:
    """Validate an adapter result, converting every protocol failure to abstain."""
    if len(raw.encode("utf-8")) > _MAX_PARTICIPANT_OUTPUT_BYTES:
        return "abstain", "participant_stdout_too_large"
    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        return "abstain", "participant_response_not_json"
    if not isinstance(result, dict) or set(result) != {"decision", "reason", "citations"}:
        return "abstain", "participant_response_wrong_schema"
    decision, reason, citations = result["decision"], result["reason"], result["citations"]
    if decision not in {"yes", "no", "abstain"}:
        return "abstain", "participant_response_bad_decision"
    if not isinstance(reason, str) or not reason.strip() or not isinstance(citations, list):
        return "abstain", "participant_response_missing_reason_or_citations"
    if decision == "abstain":
        return "abstain", "participant_abstained"
    if not citations:
        return "abstain", "committed_answer_without_citation"
    for citation in citations:
        if not isinstance(citation, dict) or set(citation) != {"start", "end", "quote"}:
            return "abstain", "citation_wrong_schema"
        start, end, quote = citation["start"], citation["end"], citation["quote"]
        if not isinstance(start, int) or not isinstance(end, int) or not isinstance(quote, str):
            return "abstain", "citation_wrong_types"
        if start < 0 or end <= start or end > len(document):
            return "abstain", "citation_out_of_range"
        if document[start:end] != quote or not quote.strip():
            return "abstain", "citation_not_exact_document_span"
    return decision, "participant_committed_with_exact_citation"


def _strict_run_participant(command: str, task: dict[str, Any], timeout_seconds: float) -> tuple[str, str, str]:
    """Run an adapter with only a public task file as its declared input.

    The empty working directory and minimal environment prevent accidental
    inheritance of a dataset path. This is an evaluation boundary, not a
    security sandbox against a deliberately malicious executable.
    """
    if command.count("{input}") != 1:
        raise bench_errors.BenchConfigError("--participant must contain exactly one '{input}' placeholder")
    with tempfile.TemporaryDirectory(prefix="conditionalqa-sealed-") as temp_dir:
        input_path = Path(temp_dir) / "task.json"
        input_path.write_text(json.dumps(task, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        try:
            argv = shlex.split(command.replace("{input}", str(input_path)))
        except ValueError as exc:
            raise bench_errors.BenchConfigError(f"invalid --participant command: {exc}") from exc
        if not argv:
            raise bench_errors.BenchConfigError("--participant command is empty")
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR") if key in os.environ}
        env["CONDITIONALQA_SEALED_PROTOCOL"] = _STRICT_PROTOCOL
        try:
            completed = subprocess.run(
                argv, cwd=temp_dir, env=env, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=timeout_seconds, check=False,
            )
        except subprocess.TimeoutExpired:
            return "abstain", "participant_timeout", ""
        except OSError as exc:
            return "abstain", f"participant_launch_error:{type(exc).__name__}", ""
        if completed.returncode != 0:
            return "abstain", f"participant_exit_{completed.returncode}", completed.stdout
        decision, reason = _strict_parse_response(completed.stdout, task["document"])
        return decision, reason, completed.stdout


def _strict_gold_label(item: dict[str, Any]) -> str | None:
    """Read gold only after inference; decline non-binary/multi-answer labels."""
    if item.get("not_answerable"):
        return None
    answers = item.get("answers")
    if not isinstance(answers, list) or len(answers) != 1:
        return None
    first = answers[0]
    raw = first[0] if isinstance(first, (list, tuple)) and first else first
    label = dataset.strip_html(str(raw or "")).strip().lower()
    return label if label in {"yes", "no"} else None


def strict_main() -> None:
    """Sealed-adapter entry point: build a gold-free public task, optionally
    run an external participant command against it in isolation, and score
    the result -- abstaining on any protocol failure rather than guessing.

    NOT the default/maintained entry point -- that's main() above, invoked
    from this file's own __main__ guard. This is a separate, optional path
    for external adapter experiments (a participant process that never
    sees item IDs, gold fields, or this file's own LLM-based pipeline);
    call it directly (`from bench.arc_bench import strict_main`) rather
    than through this file's CLI.
    """
    parser = argparse.ArgumentParser(
        description="ConditionalQA sealed evaluator (abstain over unsupported answers)",
    )
    parser.add_argument("--base", default=constants.DEFAULT_BASE, help="ConditionalQA v1_0 directory")
    parser.add_argument("--split", choices=["dev", "train"], default="dev")
    parser.add_argument("--item", required=True, help="Item ID; never disclosed to the participant")
    parser.add_argument("--participant", help="Adapter command with one {input} placeholder")
    parser.add_argument("--emit-input", type=Path, help="Write sealed input JSON (may be combined with --participant)")
    parser.add_argument("--trace-dir", type=Path, help="Write public task, adapter stdout, and trace-safe outcome")
    parser.add_argument("--timeout-seconds", type=float, default=180.0)
    parser.add_argument("--max-chars", type=int, default=constants.MAX_CHARS_DEFAULT)
    args = parser.parse_args()
    if args.timeout_seconds <= 0 or args.max_chars <= 0:
        raise bench_errors.BenchConfigError("--timeout-seconds and --max-chars must be positive")

    item = dataset.find_item(dataset.load_split(args.base, args.split), args.item)
    documents = dataset.load_docs(args.base)
    document = documents.get(item.get("url"))
    if not document:
        raise bench_errors.BenchConfigError("source document missing for selected item")
    task = _strict_public_task(item, document, args.max_chars)
    if args.emit_input:
        args.emit_input.parent.mkdir(parents=True, exist_ok=True)
        args.emit_input.write_text(json.dumps(task, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    if args.trace_dir:
        args.trace_dir.mkdir(parents=True, exist_ok=True)
        (args.trace_dir / "public_task.json").write_text(
            json.dumps(task, ensure_ascii=False, sort_keys=True), encoding="utf-8"
        )
    if not args.participant:
        print(json.dumps({"protocol": _STRICT_PROTOCOL, "task_sha256": _strict_digest(task), "prepared": True}, sort_keys=True))
        return

    decision, reason, raw_response = _strict_run_participant(args.participant, task, args.timeout_seconds)
    gold = _strict_gold_label(item)  # deliberately after the participant exits
    correct_commit: bool | None = None if decision == "abstain" or gold is None else decision == gold
    record = {
        "protocol": _STRICT_PROTOCOL,
        "task_sha256": _strict_digest(task),
        "decision": decision,
        "reason": reason,
        "scored": gold is not None,
        # ``None`` distinguishes abstention/unscorable from an incorrect
        # commitment. It must never be folded into a true-negative count.
        "correct_commit": correct_commit,
    }
    if args.trace_dir:
        (args.trace_dir / "participant_stdout.txt").write_text(raw_response, encoding="utf-8")
        (args.trace_dir / "outcome.json").write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    print(json.dumps(record, ensure_ascii=False, sort_keys=True))
