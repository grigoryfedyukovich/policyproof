"""
bench/arc_bench.py
==================
ConditionalQA × PolicyProof — single-item terminal experiment runner.

STRICT EVALUATION REVISION
--------------------------
This version is intentionally conservative. Its default CLI retains the
PolicyProof formalization → scenario → question → solver flow, but uses only
the complete source document; annotator spans and mutable evaluation vocabulary
are refused. Prompt templates use two invented (non-corpus) match-calibration
examples plus a proposition-test / topical-neighbor rule (also invented;
never corpus items). Question mapping matches a declared outcome sink by the
proposition it asserts (same *claim* — action AND the question's speech act —
not same polarity as a YES), not shared wording. Claim-restricting qualifiers
named in the question (time bound, rate/amount, unpaid vs paid, only/solely,
legal form, means/eligibility) are part of that claim: a generic sink that
drops them is unmatched. Mapping is backed by a provenance-backed deterministic
audit (hard gate) plus an LLM semantic-link judgment (also a hard gate on a
genuine negative result, but not on the audit call itself merely failing to
run). Phase 1 must declare a prohibition as a first-class ``must_not_*``
sink; Phase 2b cannot invent one. Leftover unmodeled narrative does not override a completed VALID/INVALID
proof; Phase-1 ERROR diagnostics and load-bearing ungrounded facts still do.
The optional sealed-adapter helper near the end is available for external
isolation experiments.

Gold labels remain for post-run reporting only.  An abstention is reported as
an abstention for either gold label; it is never counted as a true negative.
Non-binary ConditionalQA answers remain unscored rather than being inferred
from a Boolean solver finding.

Pipeline (no server, no database):
  1. Load one QA item from ConditionalQA dev/train split.
  2. Build a NormalizedDocument from the complete source document. Annotator
     evidence spans are evaluation labels and are rejected as model input.
  3. FORMALIZE (Phase 1)  — policy text → PolicyModule (Rules).
       Modes (CLI --formalize-mode):
         monolithic      — one LLM call on the whole evidence block, freeform
                            PolicyDSL (default)
         car_monolithic  — one LLM call on the whole evidence block, but asking
                            for self-contained CAR atoms (condition/action/
                            relation) instead of freeform PolicyDSL, composed
                            deterministically like preprocess mode
         preprocess      — NL→logic tree split, one LLM call per atomic clause,
                            deterministic composition into a PolicyUnitEnvelope
       Optional --formalize-repair: after either mode, send the original
       paragraph + composed JSON back to the LLM for validate/repair.
  4. SCENARIO  (Phase 2a) — scenario → premise Expr.
  5. QUESTION  (Phase 2b) — question → conclusion Expr (Answer(Question)).
  6. VERIFY    (Phase 3)  — check  Rules ∧ Scenario ⊨ Answer(Question).
  7. Print a one-line summary vs gold (gold is never shown to the LLM).

Evidence / leakage
------------------
Default Phase 1 input is the **full source document**, not annotator
`evidences`. Those spans are gold evidence that already locate the
answer; using them silently turns ConditionalQA into an oracle-retrieval
task. This revision rejects `oracle-spans` entirely. `--vocab-learn` is also
refused on every split: evaluated runs must use a frozen vocabulary.

Configuration
-------------
All LLM settings are read from the repo root .env file. Supported live
providers: ``gemini`` (Google Gemini API — no OpenAI package), ``ollama``
(local, needs ``openai`` package for the compatible client), or ``openai``.

CLI overrides on top of .env:

  --model NAME        sets GEMINI_MODEL / OLLAMA_MODEL / OPENAI_MODEL
  --llm-timeout N     sets OPENAI_TIMEOUT_SECONDS  (seconds, int; shared name)

Minimum .env for Gemini (recommended lightweight cloud path):
  POLICYPROOF_LLM_PROVIDER=gemini
  GEMINI_API_KEY=...
  # or, for Vertex AI with Application Default Credentials (no API key):
  #   GOOGLE_GENAI_USE_VERTEXAI=1
  #   GOOGLE_CLOUD_PROJECT=your-project
  #   GOOGLE_CLOUD_LOCATION=global
  GEMINI_MODEL=gemini-2.5-flash
  OPENAI_TIMEOUT_SECONDS=180
  OPENAI_MAX_ATTEMPTS=1
  POLICYPROOF_LLM_CACHE_ENABLED=false

Minimum .env for Ollama:
  POLICYPROOF_LLM_PROVIDER=ollama
  OLLAMA_MODEL=llama3.1:latest
  OLLAMA_BASE_URL=http://localhost:11434/v1
  OPENAI_API_MODE=chat_completions
  OPENAI_TIMEOUT_SECONDS=180
  OPENAI_MAX_ATTEMPTS=1
  POLICYPROOF_LLM_CACHE_ENABLED=false

Usage
-----
  # Use whatever is in .env:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-2

  # Override model and timeout on top of .env:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-2 \\
      --model gemini-2.5-flash --llm-timeout 300

  # Train split:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item train-10 \\
      --split train

  # Different answer branch for a multi-answer item:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-88 \\
      --answer-index 1

  # Honest full-document formalization (default):
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-2 \\
      --evidence-source document

  # `oracle-spans` is intentionally rejected by this revision.
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-2 \\
      --evidence-source document

Isolated frontier protocol (car_monolithic only — never one zip of three prompts)
---------------------------------------------------------------------------------
  # Wave 1: emit formalize_car pack ONLY (no scenario/question files in the zip)
  python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \\
      --emit-phase formalize_car --bundle-dir work/dev-0
  #   equivalent: --emit-bundle work/dev-0
  #   send ONLY work/dev-0_formalize_car.zip  →  fill formalize_car.json

  # Compose atoms → write isolated scenario + question packs with REAL vocab
  python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \\
      --advance-bundle work/dev-0
  #   two isolated sessions (no shared context):
  #     work/dev-0_scenario.zip  →  scenario.json
  #     work/dev-0_question.zip  →  question.json

  # Wave 3: parse + deterministic gates + SMT (no live LLM; llm_audit=skipped)
  python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \\
      --consume-bundle work/dev-0
  #   Smart denial: if primary is SAT, dual-check ¬C; FAIL only when ¬C
  #   is entailed. Plain "not entailed" stays DEFERRED (no closed-world).

Install (Gemini path — no OpenAI, no CUDA):
  cd policyproof && pip install -e ".[gemini]"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from app.llm.config import LLMSettings

# Line-buffer stdout/stderr when redirected to a file so a hard kill
# (OOM / external wall-clock) mid-Phase-2a still leaves a readable trail
# instead of truncating the last few KB of fully-buffered output.
# Equivalent to running under `python -u` / PYTHONUNBUFFERED=1.
try:
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
    sys.stderr.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
except Exception:
    pass

# ── path bootstrap ────────────────────────────────────────────────────────────
_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
# Allow importing nl2logic_preprocessor from the same directory as this script
# (bench/) or from artifacts/ during local experiments.
_BENCH_DIR = Path(__file__).resolve().parent
if str(_BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(_BENCH_DIR))

# ── constants ─────────────────────────────────────────────────────────────────
SEPARATOR = "─" * 72
DEFAULT_BASE = "./ConditionalQA-master/v1_0"
# A source document must be evaluated in full.  This is a safety ceiling, not
# a retrieval budget: a document above it causes an abstention/configuration
# error rather than silently dropping its tail.
MAX_CHARS_DEFAULT = 1_000_000
INDENT = "  "
DEFAULT_TRACE_DIR = "./bench/traces"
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

# Gold / eval fields that must never appear as keys in an LLM payload.
_FORBIDDEN_GOLD_PAYLOAD_KEYS = frozenset({
    "answers",
    "gold",
    "gold_answer",
    "ground_truth",
    "not_answerable",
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
# honest formalization -- e.g. a gold answer like
# "within 10 days" that is the source document's own stated deadline,
# correctly formalized into a rule during Phase 1: outcome_candidate_rules
# correctly surfaces that rule's rendered text for Phase 2b to reason
# over, and a naive scan would hard-crash the run on exactly that honest
# case.
#
# NOT exempted, and still scanned: every OTHER field, including "question"
# and "scenario" themselves (a genuine leak pasted directly into either of
# those, rather than arising from honest compiled-rule content, is exactly
# what this scan exists to catch) and the unconditional withheld-KEY check
# above (_withheld_key_path / _FORBIDDEN_GOLD_PAYLOAD_KEYS), which this
# does not touch at all.
_DOCUMENT_DERIVED_PAYLOAD_KEYS = frozenset({"outcome_candidate_rules", "policy_vocabulary"})


def _blob_for_leak_scan(payload: Any) -> Any:
    """Copy of `payload` with any _DOCUMENT_DERIVED_PAYLOAD_KEYS-named
    sub-tree (at any depth) dropped, for building the substring-scan blob
    in assert_no_benchmark_leak. Never mutates `payload` itself, and the
    real payload sent to the model is never touched by this -- it only
    affects what the SCAN sees."""
    if isinstance(payload, dict):
        return {
            k: _blob_for_leak_scan(v)
            for k, v in payload.items()
            if str(k).lower() not in _DOCUMENT_DERIVED_PAYLOAD_KEYS
        }
    if isinstance(payload, list):
        return [_blob_for_leak_scan(v) for v in payload]
    return payload

# Per-run isolation context. Set at the start of main() so _raw_call can
# refuse a leaked payload without threading the item dict through every
# formalize/encode helper.
_HELD_OUT_LEAK_STRINGS: list[str] = []
_RUN_LEAK_META: dict[str, Any] = {}

# Which LLM provider this process is talking to (settings.provider from
# main()'s LLMSettings.from_env(), or "openai" in replay mode, where
# _raw_call never reaches the network branch that reads this). Same
# rationale as _HELD_OUT_LEAK_STRINGS above: _raw_call is the one choke
# point every formalize/scenario/question/repair call funnels through, so
# rather than thread a new "is this Ollama" parameter through every one of
# those wrapper functions, it reads this instead.
_LLM_PROVIDER_NAME = "openai"

# Per-call wall-clock timings (seconds) for every _raw_call() this process
# makes. Reset at the start of each item's run (see main()) — batch_run.py
# gives each item its own subprocess, so there is never cross-item
# contamination, but a single arc_bench.py invocation can still make many
# calls (atom extraction ×N, premise, question, repairs) and this is the
# one place all of them funnel through. Exists to answer "why did this item
# take so long" directly from the trace instead of by diffing trace_dir
# timestamps across a whole batch after the fact — a slow LOCAL model call
# with no retries, no errors, and small input is otherwise invisible: the
# trace shows a normal-looking request and a normal-looking response with
# nothing to indicate the ten extra minutes that happened between them.
_LLM_CALL_TIMINGS: list[float] = []

# Per-call token usage (prompt / completion / total). Populated alongside
# timings for every _raw_call(). Values may be provider-reported or, when
# the API omits usage (or the call is replayed), a lightweight estimate
# from character length (~4 chars/token). Aggregate printed at end of run.
_LLM_TOKEN_STATS: list[dict[str, int | bool]] = []

# A single call slower than this gets a visible ⚠ marker next to its
# elapsed-time field, so an anomaly is scannable without doing arithmetic
# on timestamps. Not a timeout — purely a display threshold. Chosen well
# above normal local-model latency (single-digit seconds even for the
# longest rendered prompts) so it only fires on genuine outliers.
_SLOW_CALL_WARN_SECONDS = 30.0

# Models known to handle the DSL's nested schema reliably.
# Both 8B general-purpose models (llama3.1, mistral) and all coder variants
# fail on the TranslationEnvelope because they:
#   - produce camelCase field names (proposalId) instead of snake_case (proposal_id)
#   - invent operators like 'len', 'list', 'iff-then' not in ExprOp
#   - emit raw bool/int literals where typed Expr objects are required
RECOMMENDED_MODELS = ["qwen2.5:14b", "qwen2.5:32b"]
WEAK_MODEL_PATTERNS = ["coder"]
WEAK_SIZE_THRESHOLD_B = 10  # models smaller than ~10B are unreliable on this schema

# ── DSL prompt card (generated from app.dsl.ast) ──────────────────────────────
# Production LLM calls inject the full Pydantic JSON schema (~8k chars), which
# confuses local models. The bench uses a human-readable card instead — but the
# card is *generated* from the live AST (ExprOp, model_fields, SortKind) so it
# cannot drift from ast.py the way a hand-copied string would.
#
# Narrative framing and worked examples stay hand-written; structural inventory
# (ops, field shapes, declaration/rule fields) is rendered at call time.

# Ops local models often invent that are NOT in ExprOp.
# NOTE: "forall"/"exists" are deliberately absent from this list — they are
# real ExprOp members (see EXPR NODES → Quantifiers below), not hallucinations.
_HALLUCINATED_OPS = (
    "len", "list", "in", "iff-then", "if-true", "if",
    "contains", "all", "any",
)

# Example JSON shapes for each op group — values are illustrative only.
_EXPR_EXAMPLES: dict[str, list[str]] = {
    "ref":     ['{"op": "ref",  "symbol_id": "<symbol_id>"}'],
    "bool":    [
        '{"op": "bool", "bool_value": true}',
        '{"op": "bool", "bool_value": false}',
    ],
    "int":     ['{"op": "int",  "int_value": 42}'],
    "real":    ['{"op": "real", "real_value": {"numerator": 3, "denominator": 4}}'],
    "enum":    ['{"op": "enum", "enum_id": "<eid>", "enum_member": "<member>"}'],
    "not":     ['{"op": "not",     "arg": <Expr>}'],
    "and":     ['{"op": "and",     "args": [<Expr>, <Expr>, ...]}   ← args must be non-empty'],
    "or":      ['{"op": "or",      "args": [<Expr>, <Expr>, ...]}   ← args must be non-empty'],
    "implies": ['{"op": "implies", "antecedent": <Expr>, "consequent": <Expr>}'],
    "eq":      ['{"op": "eq",  "left": <Expr>, "right": <Expr>}'],
    "ne":      ['{"op": "ne",  "left": <Expr>, "right": <Expr>}'],
    "lt":      ['{"op": "lt",  "left": <Expr>, "right": <Expr>}'],
    "le":      ['{"op": "le",  "left": <Expr>, "right": <Expr>}'],
    "gt":      ['{"op": "gt",  "left": <Expr>, "right": <Expr>}'],
    "ge":      ['{"op": "ge",  "left": <Expr>, "right": <Expr>}'],
    "add":     ['{"op": "add", "args": [<Expr>, <Expr>, ...]}   ← variadic, non-empty'],
    "sub":     ['{"op": "sub", "left": <Expr>, "right": <Expr>}'],
    "mul":     ['{"op": "mul", "args": [<Expr>, <Expr>, ...]}   ← variadic, non-empty'],
    "div":     ['{"op": "div", "left": <Expr>, "right": <Expr>}'],
    "forall":  ['{"op": "forall", "group_id": "<declared group_id>", "attribute": "<declared attribute>"}   ← TRUE iff EVERY member of that group has the Bool attribute (needs a matching GroupDecl; empty group ⇒ vacuously TRUE)'],
    "exists":  ['{"op": "exists", "group_id": "<declared group_id>", "attribute": "<declared attribute>"}   ← TRUE iff AT LEAST ONE member of that group has the Bool attribute (needs a matching GroupDecl; empty group ⇒ FALSE)'],
}


def _load_ast_types() -> dict[str, Any]:
    """Import DSL types from the live package (same source the validator uses)."""
    from app.dsl.ast import (  # noqa: PLC0415
        Ambiguity,
        EnumDecl,
        Expr,
        ExprOp,
        GroupDecl,
        Rule,
        SortKind,
        SourceRef,
        SymbolDecl,
        UnsupportedFragment,
    )
    return {
        "Ambiguity": Ambiguity,
        "EnumDecl": EnumDecl,
        "Expr": Expr,
        "ExprOp": ExprOp,
        "GroupDecl": GroupDecl,
        "Rule": Rule,
        "SortKind": SortKind,
        "SourceRef": SourceRef,
        "SymbolDecl": SymbolDecl,
        "UnsupportedFragment": UnsupportedFragment,
    }


def _expr_op_groups(ExprOp: Any) -> dict[str, list[Any]]:
    """Classify ops the same way Expr.operation_shape does.

    Returns ordered groups for the prompt card. Any ExprOp member that is not
    classified is collected under "unclassified" so schema drift is visible.
    """
    unary = {ExprOp.NOT}
    variadic = {ExprOp.AND, ExprOp.OR, ExprOp.ADD, ExprOp.MUL}
    binary = {
        ExprOp.EQ, ExprOp.NE, ExprOp.LT, ExprOp.LE,
        ExprOp.GT, ExprOp.GE, ExprOp.SUB, ExprOp.DIV,
    }
    literals = {ExprOp.REF, ExprOp.BOOL, ExprOp.INT, ExprOp.REAL, ExprOp.ENUM}
    logical = {ExprOp.NOT, ExprOp.AND, ExprOp.OR, ExprOp.IMPLIES}
    comparison = {ExprOp.EQ, ExprOp.NE, ExprOp.LT, ExprOp.LE, ExprOp.GT, ExprOp.GE}
    arithmetic = {ExprOp.ADD, ExprOp.SUB, ExprOp.MUL, ExprOp.DIV}
    quantifiers = {ExprOp.FORALL, ExprOp.EXISTS}

    classified = unary | variadic | binary | literals | {ExprOp.IMPLIES} | quantifiers
    all_ops = set(ExprOp)
    unclassified = sorted(all_ops - classified, key=lambda o: o.value)

    def ordered(ops: set[Any]) -> list[Any]:
        return sorted(ops, key=lambda o: list(ExprOp).index(o))

    return {
        "literals": ordered(literals),
        "logical": ordered(logical),
        "comparison": ordered(comparison),
        "arithmetic": ordered(arithmetic),
        "quantifiers": ordered(quantifiers),
        "unclassified": unclassified,
        "unary": unary,
        "variadic": variadic,
        "binary": binary,
    }


def render_expr_nodes_card(
    *,
    symbol_id_placeholder: str = "<declared symbol_id>",
    context: str = "rule",
    include_quantifiers: bool = True,
) -> str:
    """Human-readable EXPR NODES section derived from ExprOp + operation_shape.

    context="rule"  — for prompts that produce PolicyModule rules (Phase 1:
                       policy-unit, atom, repair). forall/exists are shown as
                       FORBIDDEN there, with the correct workaround, because
                       typecheck.py's _reject_group_refs() rejects any
                       group_id reference in a rule's guard/exception/
                       assertion — a rule is compiled once and reused across
                       many claims, but a group's membership is only known
                       per-claim.
    context="claim" — for prompts that produce Claim.premise/conclusion
                       (Phase 2: scenario, question) — the only place
                       forall/exists may legally appear.
    include_quantifiers — whether to render the Quantifiers section at all.
                       Callers that already know THIS item's
                       policy_vocabulary has no declared groups (Phase 2,
                       where the vocabulary is fixed before the call) should
                       pass False: there is nothing to quantify over, so the
                       section is dead weight on every such call. Callers
                       that are themselves discovering the vocabulary from
                       raw text (context="rule", Phase 1) can't know this in
                       advance and should leave the default True.
    """
    types = _load_ast_types()
    ExprOp = types["ExprOp"]
    groups = _expr_op_groups(ExprOp)

    lines: list[str] = [
        "═══════════════════════════════════════════════════════════════",
        "EXPR NODES (closed set from the DSL — use EXACTLY these ops and fields)",
        "═══════════════════════════════════════════════════════════════",
        "Every value is an Expr object with an \"op\" field. Never place raw JSON",
        "values (true, false, 0, 42) directly — always wrap them in the",
        "corresponding Expr. Each op uses EXACTLY the fields shown.",
        "",
    ]

    section_titles = [
        ("literals", "── Literals ──"),
        ("logical", "── Logical ──"),
        ("comparison", "── Comparison (left/right both required) ──"),
        ("arithmetic", "── Arithmetic ──"),
        ("quantifiers", "── Quantifiers over a declared GROUP (see DECLARATIONS → GroupDecl) ──"),
    ]
    for key, title in section_titles:
        if key == "quantifiers" and not include_quantifiers:
            continue  # this item's vocabulary has no declared groups
        lines.append(title)
        if key == "quantifiers" and groups[key] and context == "rule":
            lines.extend([
                "  forall/exists exist in the DSL but MUST NEVER appear in a rule's",
                "  guard, exception, or assertion — REJECTED at validation time. A rule",
                "  is compiled once and reused across many claims, but a group's",
                "  membership is only known per-claim.",
                "  For a role with an unfixed number of people ('everyone who has",
                "  expedition permit', 'all crew leads', 'any co-signer'):",
                "    1. Declare a GroupDecl for the role (group_id + a Bool attribute).",
                "    2. ALSO declare an ordinary Bool SymbolDecl for the aggregate fact",
                '       itself (e.g. "all_have_consented") — THIS is what the rule uses.',
                "    3. Write the rule entirely in terms of that plain symbol, exactly",
                "       like any other condition/outcome:",
                '         {"op":"ref","symbol_id":"all_have_consented"}',
                '  The forall/exists linkage — asserting "all_have_consented" really',
                "  does equal FOR ALL members of the group — is established later, per",
                "  scenario, by the scenario compiler. NEVER write forall/exists here.",
                "",
            ])
            continue  # do not print the forall/exists JSON shapes in rule context
        if key == "quantifiers" and groups[key]:
            lines.append("  Use these — do NOT flatten a quantified clause into a single Bool —")
            lines.append("  whenever the text quantifies over a role with an unfixed number of")
            lines.append("  people ('everyone named on the expedition permit', 'all crew leads',")
            lines.append("  'any co-signer'), not a single fixed party.")
            lines.append("  group_id must name a GroupDecl you also emit in \"declarations\";")
            lines.append("  attribute must be one of that GroupDecl's declared \"attributes\".")
        for op in groups[key]:
            examples = _EXPR_EXAMPLES.get(op.value)
            if examples is None:
                # Fallback: emit a generic shape so new ops are still documented.
                lines.append(f'  {{"op": "{op.value}", ...}}   ← see Expr.operation_shape')
                continue
            for ex in examples:
                # Specialize the ref placeholder when the caller asks for vocabulary ids.
                if op.value == "ref" and symbol_id_placeholder != "<declared symbol_id>":
                    ex = ex.replace("<symbol_id>", symbol_id_placeholder)
                elif op.value == "ref":
                    ex = ex.replace("<symbol_id>", "<declared symbol_id>")
                lines.append(f"  {ex}")
        lines.append("")

    if groups["unclassified"]:
        lines.append("── Unclassified (present in ExprOp but not grouped — update renderer) ──")
        for op in groups["unclassified"]:
            lines.append(f'  {{"op": "{op.value}", ...}}')
        lines.append("")

    # Forbidden = common hallucinations minus anything that actually exists.
    live_ops = {op.value for op in ExprOp}
    forbidden = [name for name in _HALLUCINATED_OPS if name not in live_ops]
    lines.append("FORBIDDEN — these ops do not exist in the schema:")
    lines.append("  " + "  ".join(forbidden))

    return "\n".join(lines)


def _field_required(model: Any, name: str) -> bool:
    field = model.model_fields[name]
    # Pydantic v2: required if no default and not default_factory.
    return field.is_required()


def _field_inventory(model: Any, *, skip: frozenset[str] = frozenset()) -> str:
    """Compact required/optional field list from a Pydantic model."""
    required: list[str] = []
    optional: list[str] = []
    for name, field in model.model_fields.items():
        if name in skip:
            continue
        if field.is_required():
            required.append(name)
        else:
            optional.append(name)
    parts: list[str] = []
    if required:
        parts.append("required: " + ", ".join(required))
    if optional:
        parts.append("optional: " + ", ".join(optional))
    return "; ".join(parts) if parts else "(no fields)"


def render_declarations_card() -> str:
    types = _load_ast_types()
    SymbolDecl = types["SymbolDecl"]
    EnumDecl = types["EnumDecl"]
    GroupDecl = types["GroupDecl"]
    SortKind = types["SortKind"]

    sort_lines = []
    for kind in SortKind:
        if kind.value == "Enum":
            sort_lines.append(
                '  {"kind": "Enum", "enum_id": "AgeClass"}   — named enum (must declare the EnumDecl too)'
            )
        else:
            label = {
                "Bool": "true/false",
                "Int": "integer",
                "Real": "rational number",
            }.get(kind.value, kind.value)
            sort_lines.append(f'  {{"kind": "{kind.value}"}}                          — {label}')

    sym_req = _field_required(SymbolDecl, "description")
    desc_note = (
        '"description" is REQUIRED (non-empty string).'
        if sym_req
        else '"description" is optional.'
    )

    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "DECLARATIONS",
        "═══════════════════════════════════════════════════════════════",
        "Declare every symbol, enum type, and group you use in rules.",
        "Every symbol referenced by a rule MUST appear in declarations.",
        "Allowed kinds: \"symbol\", \"enum\", \"group\". Do not invent \"alias\" decls —",
        "that kind is reserved for human-reviewed vocabulary aliases, never for",
        "formalization output.",
        "",
        "Always declare BOTH:",
        "  • condition symbols (inputs: consent, age, status, …)",
        "  • at least one outcome/action symbol (the permission, obligation, or",
        "    prohibition the policy decides — e.g. may_perform_action,",
        "    must_notify, must_not_perform_action).",
        "A module with only condition symbols and no action symbol is incomplete.",
        "A ban-only policy is not incomplete: must_not_* IS the governed action.",
        "",
        "── SymbolDecl ──",
        f'A typed variable. "kind" is always "symbol". {desc_note}',
        f"Fields ({_field_inventory(SymbolDecl, skip=frozenset({'kind', 'status', 'aliases'}))}):",
        "  {",
        '    "kind":        "symbol",',
        '    "symbol_id":   "has_consent",',
        '    "name":        "Has consent",',
        '    "sort":        {"kind": "Bool"},',
        '    "description": "Whether all named permit holders have signed the waiver.",',
        '    "provenance":  [{"span_id": "<span_id>", "start": 0, "end": 45}]',
        "  }",
        "",
        "Sort options (Sort.kind values from the DSL):",
        *sort_lines,
        "",
        "Optional bounds for Int or Real symbols (stringified numbers):",
        '  "bounds": {"minimum": "0", "maximum": "150"}   — both optional; omit if no bound',
        "",
        "── EnumDecl ──",
        'A named set of values. "kind" is always "enum".',
        "Members must be non-empty and unique. Declare this BEFORE any SymbolDecl that uses it.",
        f"Fields ({_field_inventory(EnumDecl, skip=frozenset({'kind'}))}):",
        "  {",
        '    "kind":      "enum",',
        '    "enum_id":   "AgeClass",',
        '    "name":      "Age class",',
        '    "members":   ["ADULT", "MINOR", "SENIOR"],',
        '    "provenance": [{"span_id": "<span_id>", "start": 0, "end": 20}]',
        "  }",
        "",
        "── GroupDecl ──",
        'A scenario-bounded set of people who share Bool attributes. "kind" is',
        'always "group". Use this — instead of one hand-rolled symbol per',
        "person — whenever the text quantifies over a role with an unfixed",
        "number of members: \"everyone named on the expedition permit\",",
        '"all crew leads", "any co-signer". Do NOT use it for a single fixed',
        'party ("the applicant", "the landlord") — that stays an ordinary',
        "SymbolDecl. How many members exist, and each member's attribute",
        "values, are NOT decided here — they are supplied later per-scenario;",
        "you are only declaring that the role and its quantified attribute(s)",
        "exist.",
        f"Fields ({_field_inventory(GroupDecl, skip=frozenset({'kind', 'status'}))}):",
        "  {",
        '    "kind":        "group",',
        '    "group_id":    "expedition_permit_holders",',
        '    "name":        "Named permit holders",',
        '    "attributes":  ["has_consented"],',
        '    "description": "Everyone named on the expedition permit.",',
        '    "provenance":  [{"span_id": "<span_id>", "start": 0, "end": 60}]',
        "  }",
        "",
        '"attributes" is a non-empty list of Bool attribute names scoped to this',
        "group (they are NOT separate SymbolDecls) — never write",
        '{"op":"ref","symbol_id":"<an attribute name>"}, since an attribute name',
        "was not declared as its own symbol_id and that reference fails",
        "validation. IMPORTANT: forall/exists over this group can NEVER appear",
        "in a RULE — only in a scenario's claim, later. A GroupDecl by itself is",
        "not enough for the rules you write in THIS response: also declare a",
        "SEPARATE ordinary Bool SymbolDecl, with its own symbol_id, for the",
        "aggregate fact (e.g. \"all_have_consented\") and use a plain ref to",
        "THAT symbol_id in your rules — see EXPR NODES → Quantifiers and",
        "STAGE 6.F.",
    ])


def render_rule_card() -> str:
    types = _load_ast_types()
    Rule = types["Rule"]
    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "RULES",
        "═══════════════════════════════════════════════════════════════",
        f"Fields ({_field_inventory(Rule, skip=frozenset({'review_status', 'author'}))}):",
        "  {",
        '    "rule_id":    "r-001",',
        '    "name":       "Human-readable name",',
        '    "guard":      <Expr>,        ← activation condition; use {"op":"bool","bool_value":true} if always active',
        '    "exceptions": [ <Expr>, ...],  ← omit or use [] if no exceptions',
        '    "assertion":  <Expr>,        ← the logical claim this rule makes',
        '    "provenance": [{"span_id": "<span_id>", "start": 0, "end": 100}]',
        "  }",
        "",
        "The most common assertion shape is implies:",
        '  IF <antecedent> THEN <consequent>  →  {"op":"implies","antecedent":<Expr>,"consequent":<Expr>}',
        "",
        "OUTCOME SYMBOL (mandatory):",
        "  The policy regulates some action, permission, obligation, or ban",
        "  (e.g. may_perform_action, must_notify, must_not_perform_action).",
        "  You MUST:",
        "  1. Declare that action as a Bool SymbolDecl.",
        "  2. Use a ref to that symbol as the consequent of at least one rule.",
        "  Do NOT use a bare bool literal as the sole consequent of the only rule",
        "  (e.g. NOT consent IMPLIES false). That names no governed action and the",
        "  pipeline cannot verify anything.",
        "  Prefer positive permission form when the text grants permission:",
        "    condition_holds  →  may_perform_action",
        "    NOT condition_holds → may_use_alternative_path   (when the text says so)",
        "  A prohibition is itself the governed action. Declare must_not_Y and",
        "  assert it as the consequent:",
        "    condition_holds  →  must_not_Y",
        "  Do NOT encode a ban-only clause as IF X THEN NOT may_Y (that makes",
        "  may_Y the sink and hides the ban). Invent may_Y only if the source",
        "  already names that positive permission.",
    ])


def render_ambiguity_card() -> str:
    types = _load_ast_types()
    Ambiguity = types["Ambiguity"]
    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "AMBIGUITIES (prefer empty unless the text is genuinely ambiguous)",
        "═══════════════════════════════════════════════════════════════",
        f"Fields ({_field_inventory(Ambiguity)}):",
        "  {",
        '    "ambiguity_id": "a-001",',
        '    "message":      "<what is unclear>",',
        '    "blocking":     true,',
        '    "provenance":   [{"span_id": "<span_id>", "start": 0, "end": 20}]',
        "  }",
    ])


def render_unsupported_fragment_card(*, include_quantifiers: bool = True) -> str:
    types = _load_ast_types()
    UnsupportedFragment = types["UnsupportedFragment"]
    quantifier_caveat = (
        [
            "inventing operators. Quantified clauses ('everyone who…', 'all",
            "crew leads') ARE expressible — use a GroupDecl with forall/exists",
            "(see DECLARATIONS and EXPR NODES → Quantifiers) instead of putting",
            "them here.",
        ]
        if include_quantifiers
        else ["inventing operators."]
    )
    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "UNSUPPORTED FRAGMENTS",
        "═══════════════════════════════════════════════════════════════",
        "If part of the text cannot be expressed in this schema",
        "(e.g. procedural steps, free-text references to forms, definitions of",
        "terms, vague cross-references), put it here instead of omitting it or",
        *quantifier_caveat,
        f"Fields ({_field_inventory(UnsupportedFragment, skip=frozenset({'provenance'}))}):",
        '  {"text": "<verbatim text>", "reason": "<why it cannot be expressed>"}',
        "",
        'NOT "fragment" — the field name is "text". Do not invent ops outside the',
        "Expr set above; put untranslatable text here instead.",
    ])


def render_provenance_card() -> str:
    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "PROVENANCE",
        "═══════════════════════════════════════════════════════════════",
        "Every SymbolDecl, EnumDecl, and Rule SHOULD carry a provenance list",
        "pointing back to the span they came from. Use the span_id supplied in",
        "the input.",
        '  "provenance": [{"span_id": "<span_id from input>", "start": <int>, "end": <int>}]',
        "start/end are character offsets within the span text (0-indexed, end >= start).",
    ])


def build_policy_unit_prompt() -> str:
    """Formalize prompt: compilation-style reasoning pipeline + AST cards."""
    return "\n".join([
        "You are a policy compiler. You translate natural-language policy text into a",
        "PolicyUnitEnvelope JSON object — a typed intermediate representation that a",
        "solver can check. Work like a compiler frontend: analyse the source, build",
        "an intermediate form, then emit the IR. Do not skip stages.",
        "",
        "Perform the following stages **in order** (silently — do not write them out).",
        "Only after stage 8, emit the final JSON object and nothing else.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 1 — SEGMENT THE SOURCE",
        "═══════════════════════════════════════════════════════════════",
        "Segment the policy text into normative units. Prefer sentence boundaries, but",
        "also split on semicolons, numbered/bulleted items, and clear 'if/when/unless'",
        "boundaries. When a unit uses OR/AND of conditions for the same permission",
        "(e.g. 'if A or B then may X'), keep that Boolean structure together — do not",
        "fragment it into unrelated rules with different action symbols. Either encode",
        "the combination in one condition, or emit parallel rules that share the same",
        "action symbol_id — but ONLY when doing so preserves the source's logic:",
        "parallel rules are correct for OR governing a permission/obligation grant",
        "(IF A THEN may_X) and (IF B THEN may_X), since either being sufficient",
        "matches OR; and for AND governing a necessity rule (IF NOT A THEN NOT",
        "may_X) and (IF NOT B THEN NOT may_X), since both being required matches",
        "AND. NEVER emit parallel rules for AND governing a permission/obligation",
        "grant, or for OR governing a necessity rule — splitting those silently",
        "swaps AND for OR (or OR for AND) in the compiled logic (e.g. 'X requires",
        "A and B' split into (IF NOT A THEN NOT may_X) and (IF NOT B THEN NOT",
        "may_X) is correct necessity, but 'A and B together grant X' split into",
        "(IF A THEN may_X) and (IF B THEN may_X) wrongly lets EITHER alone grant",
        "X). Encode those two cases in one compound condition instead.",
        "When source text gives an illustrative list under one condition, preserve each listed action rather than inventing an umbrella action.",
        "For each unit note approximate character offsets in the source span",
        "(0-based start/end) for later provenance.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 2 — CLASSIFY EACH CLAUSE",
        "═══════════════════════════════════════════════════════════════",
        "Label every clause with one primary kind:",
        "  • PERMISSION   — may / can / is allowed / is entitled",
        "  • OBLIGATION   — must / shall / need to / is required to",
        "  • PROHIBITION  — must not / may not / cannot / is not allowed",
        "  • CONDITION    — if / when / provided that / before / unless / except",
        "  • ALTERNATIVE  — otherwise / if you cannot / failing that",
        "  • DEFINITION   — means / refers to / includes",
        "  • PROCEDURE    — use form X / apply online / send to / steps",
        "  • OTHER        — narrative, examples, non-normative guidance",
        "PROCEDURE and pure narrative usually become unsupported_fragments later,",
        "not rules.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 3 — EXTRACT CONDITIONS (inputs)",
        "═══════════════════════════════════════════════════════════════",
        "From CONDITION / ALTERNATIVE clauses, and from precondition phrases",
        "inside other clauses ('before you may…', 'only if…', 'need X to…'):",
        "  • State the condition as a yes/no fact or a comparison on a quantity.",
        "  • Give it a stable snake_case symbol_id (e.g. has_consent, age, is_resident).",
        "  • Prefer Bool for yes/no facts; Int/Real for numeric thresholds; Enum only",
        "    when the text uses a closed set of named categories.",
        "  • Note polarity: positive ('has consent') vs negated ('cannot get consent').",
        "These symbols are INPUTS — they will appear in antecedents, guards, or",
        "exceptions, not as the final governed action.",
        "  • Exception: if the condition is quantified over a role with an",
        "    unfixed number of people ('everyone named on the expedition",
        "    permit', 'all crew leads', 'any co-signer') rather than",
        "    a single fixed party, do NOT invent one flattened Bool that stands",
        "    for a single person — declare a GroupDecl for the role AND a plain",
        "    aggregate Bool symbol for the rule to use (forall/exists never",
        "    appear in a rule itself). See STAGE 6.F and DECLARATIONS → GroupDecl.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 4 — EXTRACT REGULATED ACTIONS (outputs)",
        "═══════════════════════════════════════════════════════════════",
        "From PERMISSION / OBLIGATION / PROHIBITION clauses, identify what the",
        "policy decides or controls — the action, status, entitlement, or ban:",
        "  e.g. may_perform_action, must_notify, must_not_perform_action,",
        "  benefit_payable, application_accepted.",
        "Each such action becomes a Bool symbol (unless the text clearly assigns a",
        "numeric result). These symbols are OUTPUTS — they must appear as rule",
        "consequents (or the thing equated in the consequent).",
        "A prohibition ('must not Y', 'may not Y', 'cannot Y', 'Y is not allowed')",
        "is itself a regulated action: declare must_not_Y as a Bool OUTPUT and use",
        "it as a consequent. Do not flatten it into NOT may_Y unless the source",
        "already names that positive permission. Later stages can only attach to",
        "symbols that exist as sinks — a dropped or rewritten ban is invisible.",
        "Do not dump a prohibition into unsupported_fragments or PROCEDURE just",
        "because it is negative.",
        "If the same underlying goal has several procedural paths (direct vs court,",
        "online vs post), you may introduce one symbol per path, and optionally a",
        "shared umbrella symbol (e.g. may_proceed) that each path implies.",
        "  • Exception: if the obligation is quantified over a role with an",
        "    unfixed number of people ('all crew leads have to agree'), see",
        "    STAGE 6.F — declare a GroupDecl plus a plain aggregate Bool symbol,",
        "    and use that symbol as the assertion (forall/exists never appear",
        "    in a rule itself).",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 5 — IDENTIFY ACTORS AND OBJECTS (only if needed)",
        "═══════════════════════════════════════════════════════════════",
        "Name roles or objects only when the rules branch on them (applicant vs",
        "sponsor, child vs adult). If the text is written to a single addressee and",
        "never branches on role, do not invent actor symbols.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 6 — BIND CLAUSES INTO RULE SKELETONS",
        "═══════════════════════════════════════════════════════════════",
        "For each normative clause, draft an English skeleton before coding Expr:",
        "",
        "  A. Permission with precondition",
        "       'You may do Y if X' / 'need X before Y'",
        "       →  IF X THEN may_Y",
        "       When the text says Y requires X ('need X before Y', 'only if X'),",
        "       ALSO encode the necessity half when it is clearly implied:",
        "       →  IF NOT X THEN NOT may_Y",
        "       (skip the necessity half only when the text gives an explicit",
        "       alternative path that still achieves Y without X.)",
        "",
        "  B. Alternative path",
        "       'If you cannot X, you may Z instead'",
        "       →  IF NOT X THEN may_Z",
        "",
        "  C. Obligation",
        "       'You must Y when X'",
        "       →  IF X THEN must_Y   (must_Y is still a Bool outcome symbol)",
        "       This is not a prohibition. 'Must I Y?' later asks whether",
        "       must_Y holds; do not rewrite an obligation as must_not_skip_Y",
        "       or as NOT may_Y.",
        "",
        "  D. Prohibition",
        "       'You must not Y if X' / 'you may not Y' / 'Y is not allowed'",
        "       →  IF X THEN must_not_Y",
        "       Declare must_not_Y as a Bool OUTPUT and use it as the consequent.",
        "       Do NOT encode a ban-only clause as IF X THEN NOT may_Y — that",
        "       makes may_Y the sink and hides the prohibition from later stages.",
        "       Invent may_Y only if the source already",
        "       names that positive permission (this clause then restricts it).",
        "       Unconditional ban: guard true, assertion must_not_Y.",
        "",
        "  E. Unconditional permission/obligation/prohibition",
        "       →  guard true, assertion may_Y / must_Y / must_not_Y directly, or",
        "          IF true THEN may_Y (or must_Y / must_not_Y)",
        "",
        "  F. Quantified condition or action over a role",
        "       'Everyone named on the permit must sign' /",
        "       'All crew leads have to agree' / 'Any co-signer may object'",
        "       → forall/exists can NEVER appear in a rule — a rule is compiled",
        "         once and reused across many scenarios, but a group's",
        "         membership is only known per-scenario (see EXPR NODES →",
        "         Quantifiers). Instead:",
        "         1. Declare a GroupDecl for the role (group_id + the Bool",
        "            attribute being quantified, e.g. \"has_consented\").",
        "         2. ALSO declare an ordinary Bool SymbolDecl for the aggregate",
        "            fact itself (e.g. \"all_have_consented\" for a universal",
        "            quantifier, \"any_has_objected\" for an existential one) —",
        "            THIS is what the rule uses, exactly like any other",
        "            condition or outcome symbol:",
        "            →  IF all_have_consented THEN may_proceed   (aggregate as input)",
        "            →  guard true, assertion any_has_objected   (aggregate as outcome)",
        "         The forall/exists linkage — establishing that",
        "         \"all_have_consented\" really does equal FOR ALL members of",
        "         the group — happens later, per scenario, never in the rule.",
        "       Only reach for a GroupDecl when the count of people is unfixed",
        "       by the policy itself. A single fixed party ('the applicant',",
        "       'the landlord') is still just an ordinary Bool SymbolDecl.",
        "",
        "Never encode a rule whose only consequent is a bare bool literal",
        "(IF NOT X THEN false). Always name the governed action as a symbol.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 7 — ALLOCATE DECLARATIONS AND RESIDUALS",
        "═══════════════════════════════════════════════════════════════",
        "  • Every symbol used in any rule appears in declarations (EnumDecl before",
        "    any SymbolDecl that references it; a GroupDecl before any rule uses",
        "    forall/exists over its group_id).",
        "  • At least one OUTPUT symbol must exist and appear as a consequent.",
        "    A ban-only policy still needs that must_not_* output — do not drop",
        "    a prohibition as PROCEDURE / unsupported_fragments.",
        "  • Procedural residue (form names, URLs, 'apply online', filing steps)",
        "    → unsupported_fragments with reason.",
        "  • Genuinely unclear normative text → ambiguities (rare; prefer a rule).",
        "  • Attach provenance {span_id, start, end} on each declaration and rule.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 8 — EMIT THE IR (JSON only)",
        "═══════════════════════════════════════════════════════════════",
        "Copy proposal_id, proposer_id, document_id, span_ids verbatim from INPUT.",
        "Emit exactly this top-level shape:",
        "",
        "{",
        '  "schema_version":      "0.2",',
        '  "proposal_id":         "<copy from input>",',
        '  "proposer_id":         "<copy from input>",',
        '  "document_id":         "<copy from input>",',
        '  "span_ids":            ["<copy from input>"],',
        '  "declarations":        [ ...EnumDecl, SymbolDecl, or GroupDecl... ],',
        '  "rules":               [ ...Rule... ],',
        '  "ambiguities":         [],',
        '  "unsupported_fragments": []',
        "}",
        "",
        "═══════════════════════════════════════════════════════════════",
        "CRITICAL — FIELD NAMING",
        "═══════════════════════════════════════════════════════════════",
        "Use snake_case for ALL field names. Never camelCase.",
        "  ✓  proposal_id  rule_id  span_id  symbol_id  enum_id  bool_value",
        "     int_value  real_value  enum_member  antecedent  consequent",
        "  ✗  proposalId  ruleId  spanId  symbolId  enumId  boolValue",
        "For Expr op 'not', the child field is 'arg' — never 'expr', 'operand', or 'inner'.",
        "",
        render_declarations_card(),
        "",
        render_rule_card(),
        "",
        render_expr_nodes_card(context="rule"),
        "",
        render_provenance_card(),
        "",
        render_ambiguity_card(),
        "",
        render_unsupported_fragment_card(),
        "",
        # Do not include a policy worked example here.  Concrete examples can
        # encode a benchmark item's answer mapping and turn the prompt into a
        # hidden lookup table.  The generated schema cards above are enough to
        # specify the formal language without teaching a task-specific rule.
        "",
        "Return ONLY the JSON object — no prose, no markdown fences, no stage notes.",
    ])


def build_premise_prompt(*, has_groups: bool = True) -> str:
    """Scenario compiler: facts only -> premise Expr. Truly example-free."""
    stage_4b: list[str] = []
    if has_groups:
        stage_4b = [
            "STAGE 4B - GROUP MEMBERSHIP",
            "If the scenario states facts about the members of a declared GROUP",
            "(policy_vocabulary.groups), emit one group_instantiations entry per",
            "group the scenario actually describes:",
            '  {"group_id": "<group_id>", "members": [',
            '     {"member_id": "m1", "values": [["attr", true]]}',
            "  ]}",
            "  - One GroupMember per distinct person.",
            "  - values holds only attributes explicitly stated.",
            "  - If scenario states group has NO members, emit members: [] (meaningful zero).",
            "  - If scenario says nothing about a group, OMIT it entirely.",
            "",
            "TYING THE AGGREGATE SYMBOL TO THE GROUP:",
            "Find the Bool symbol matching this group+attribute, then fold EQ into premise.",
            "",
        ]

    return chr(10).join([
        "You are a conservative scenario compiler.",
        "Translate only facts explicitly stated in SCENARIO into INPUT policy_vocabulary.",
        "A lexical match, intent, relationship, request, or plausible inference is not an explicit fact.",
        "Never assert an outcome/permission symbol unless scenario explicitly states permission holds/denied.",
        "Do not invent symbols, conditions, negations, or implicit opposites.",
        "",
        "STAGE 1 - SEGMENT, STAGE 2 - CLASSIFY FACT_EXPLICIT vs OTHER, STAGE 3 - MATCH exact symbol_id,",
        "STAGE 4 - BIND zero->bool true, one->ref/not, several->and,",
        *stage_4b,
        "STAGE 5 - RESIDUALS -> unsupported_fragments",
        "HARD CONSTRAINTS: Assert only explicitly established facts.",
        "",
        "Return only this JSON object, copying identity fields from INPUT:",
        '{"schema_version":"0.2","translator_id":"<copy>",',
        '"policy_model_id":"<copy>","policy_semantic_hash":"<copy>",',
        '"premise":<Expr>,"group_instantiations":[],"ambiguities":[],',
        '"unsupported_fragments":[]}',
        render_expr_nodes_card(symbol_id_placeholder="<id from policy_vocabulary>",
                               context="claim", include_quantifiers=has_groups),
        render_unsupported_fragment_card(include_quantifiers=has_groups),
    ])




def build_question_prompt(*, has_groups: bool = True) -> str:
    """Question compiler: question -> conclusion Expr.

    Uses two synthetic (invented, non-ConditionalQA) worked examples for
    match-judgment calibration -- see the two QUESTION/MATCH blocks below --
    plus a proposition-test / topical-neighbor rule that does not add a
    third full unmatched example (a 1-yes/2-no tilt reintroduced unmatched
    collapse), and a permission-vs-ban polarity rule with one synthetic
    MATCH example: a "can I X?" question whose only sink about X is a ban
    encodes as not(ref(must_not_X)), not as matched=false.
    A fully example-free version of this prompt was tried first, as part
    of the same pass that removed real-document worked examples elsewhere
    for leakage reasons; confirmed live on a 285-item run, it collapsed
    the match rate catastrophically (matched=false on 217/285 items, most
    with a plausible candidate present and a clearly-answerable yes/no
    question) -- with no calibration at all for what counts as a genuine
    match, the model defaulted to matching almost nothing. These two
    examples restore that calibration without reusing real document
    content: both are fully invented, cover both failure directions (a
    real match despite wording difference; a real non-match despite
    lexical overlap), and are clearly labeled as synthetic so they can't
    be mistaken for actual source material.

    The proposition test restates the opening rule so paraphrase (same
    action, different wording) stays a match and a topical neighbor
    (same subject, different action) does not. Match is the same *claim*,
    including the question's speech act (permission vs ban vs "is X not
    required?" vs "must X?" vs "may they refuse?"). A ban of the asked
    action remains a match for a permission question via polarity
    encoding: conclusion is not(ref(must_not_X)). One-line invented
    contrasts only -- not items from the evaluation corpus.

    Claim-restricting qualifiers in the question (time bound, numeric
    rate/amount, "only/solely", unpaid vs paid, type of legal person,
    means/eligibility) are part of the asked claim: they must appear in
    the chosen sink's symbol, ASSERT, or governing WHEN, otherwise
    unmatched. Who the applicant is, and "in this case", remain scenario
    conditions. A more general or more specific *name* of the same
    asserted claim is not a near-miss -- confirmed live as a false-negative
    when the auditor auto-rejected may_apply_to_reduce_payments as merely
    "narrower". Permission questions against a ban of the same action
    are a polarity encoding, not a non-match: conclusion is
    not(ref(must_not_X)). Bare ref(must_not_X) and not(ref(may_X)) are
    the wrong shapes for "can I X?" (the latter is the underdetermined
    shape _negated_positive_modality_ref abstains on).
    """
    group_match_bullet: list[str] = []
    if has_groups:
        group_match_bullet = [
            "  - If question asks about all/any members of a role and no candidate matches,",
            "    check groups and build forall/exists over group_id+attribute.",
        ]

    return chr(10).join([
        "You are a question compiler.",
        "Map QUESTION to a proposition over INPUT policy_vocabulary.",
        "INPUT includes outcome_candidates and their provenance-backed rules.",
        "Select a candidate when its rule ASSERTS the asked claim —",
        "same action AND the question's speech act (permission vs ban vs",
        "\"is X not required?\" vs \"must X?\" vs \"may they refuse?\").",
        "Same topic is not enough. Judge by the asserted sink, not",
        "by whether the rule text or symbol_id shares words with the question.",
        "Match YES means \"this sink is about the asked action\" (a ban of that",
        "action counts, encoded as not(ref(must_not_X))). Solver YES means",
        "\"the asked permission holds\". A YES to \"Can I X?\" does not have to",
        "affirm the ASSERT as written.",
        "If no declared candidate is about that action or status, set matched=false and",
        'conclusion to {"op":"bool","bool_value":false} (placeholder; harness abstains).',
        "Never invent a symbol. Never use bool true. Never put scenario facts in the conclusion.",
        "When uncertain whether sink ≡ question claim, leave unmatched.",
        "A deferred answer is better than a committed yes on a related rule.",
        "",
        "SEMANTIC FIT IS REQUIRED, JUDGED BY MEANING, NOT WORDING -- both",
        "directions of mismatch below are equally real; two synthetic",
        "examples (not from any real policy -- illustrate the judgment,",
        "not a template to copy):",
        '  QUESTION: "Can I get money back for my child\'s swimming lessons?"',
        "  outcome_candidates includes may_claim_activity_subsidy, governed by:",
        "    WHEN child_enrolled_in_approved_activity",
        "    ASSERT may_claim_activity_subsidy",
        '  MATCH: "get money back" and "claim a subsidy" are the same real-world',
        "  claim even though the wording differs -- matched=true,",
        "  conclusion=ref(may_claim_activity_subsidy).",
        "",
        '  QUESTION: "What is the annual permit fee?"',
        "  outcome_candidates includes may_renew_permit_without_inspection, governed by:",
        "    WHEN has_valid_prior_permit ASSERT may_renew_permit_without_inspection",
        '  NO MATCH: shares the word "permit" but answers a different claim (a',
        "  renewal exemption, not the cost) -- lexical overlap alone is not",
        "  semantic fit -- matched=false.",
        "",
        "PROPOSITION TEST: a candidate matches iff its ASSERT is about the same",
        "action or status the question asks, with the question's speech act —",
        "not iff a YES would affirm that ASSERT's polarity. Who the applicant",
        "is, and \"in this case\", are scenario facts for the solver. Claim-",
        "restricting qualifiers named in the question (time bound, numeric",
        "rate/amount, \"only/solely\", unpaid vs paid, type of legal person,",
        "means/eligibility) ARE the asked claim: they must appear in the chosen",
        "sink's symbol, ASSERT, or governing WHEN, otherwise matched=false.",
        "Do not answer with a bare may_* / must_* that omits the restriction.",
        "Paraphrase is a match (swimming / subsidy above). A topical",
        "neighbor is not. A ban of the asked action is a match for a permission",
        "question (PERMISSION vs BAN); a ban of a different action is a neighbor.",
        "NEAR-MISS (unmatched even if it is the only sink, even if words overlap):",
        "two outcome-like statuses can share a subject and still be different",
        "propositions. Invented contrasts, not templates and not from any real",
        "policy:",
        '  "Will they send my expedition kit back after the review?"',
        "      is not must_notify_review_outcome",
        "      (return of property is not notice of the decision)",
        '  "Can I get the activity subsidy?"',
        "      is not may_receive_enrolment_confirmation",
        "      (the claim itself is not being told enrolment was processed)",
        "If no declared sink asserts the asked action or status, set matched=false",
        "rather than taking the closest neighbor or OR-ing related sinks. Do not",
        "treat a more generally or more specifically worded name of the SAME",
        "asserted claim as a near-miss.",
        "",
        "STAGE 1 - QUESTION KIND, STAGE 2 - ASKED ACTION, STAGE 3 - MAP exact symbol_id,",
        *group_match_bullet,
        "  - \"Can I / May I / Am I allowed to X?\" is YES_NO_PERMISSION.",
        "  - If several sinks are alternative paths to EXACT SAME direct action, DISJUNCTION as or(ref).",
        "  - DO NOT OR direct permission with procedural fallback unless question mentions fallback.",
        "  - If exactly one sink matches: ref(may_*/must_*) for a permission or",
        "    obligation, or not(ref(must_not_*)) when a permission question maps",
        "    onto a ban of that same action (PERMISSION vs BAN).",
        "PERMISSION vs BAN: encode a permission question against the sink whose",
        "ASSERT is about the asked action X:",
        "  - If a may_* (or equivalent permission) of X is declared, conclusion=",
        "    ref(that symbol). Prefer this when both a permission and a ban of X exist.",
        "  - If the only declared sink about X is must_not_X (a ban of that same",
        "    action), that is still a match: conclusion=not(ref(must_not_X)).",
        "    Match YES: this sink is about X. Solver YES: the asked permission",
        "    holds (the ban does not). Do not set matched=false just",
        "    because no may_* is present, and do not emit a bare ref(must_not_X)",
        "    -- that asserts the ban, the opposite of \"is it allowed?\".",
        "  - Never encode a permission question as not(ref(may_*)) or",
        "    not(ref(must_*)) -- that shape is underdetermined and the harness",
        "    abstains.",
        "  - A ban of a DIFFERENT action is a topical neighbor, not a polarity",
        "    flip -- matched=false.",
        "  Synthetic (not from any real policy -- polarity, not a template):",
        '    QUESTION: "Can I camp on the ridge after dark?"',
        "    outcome_candidates includes must_not_camp_after_dark (no may_camp_*),",
        "      governed by: WHEN after_dark ASSERT must_not_camp_after_dark",
        "    MATCH: the asked action is camping after dark; the only sink about",
        "    that action is the ban. Match YES (same action) + solver YES",
        "    (permission holds) -- matched=true,",
        "    conclusion=not(ref(must_not_camp_after_dark)).",
        "DO NOT INVERT VIA A DIFFERENT SPEECH ACT",
        "  - \"Is X not required / not needed?\" must not be answered by proving",
        "    must_X. Encode as not(ref(must_X)) only when that duty (and any",
        "    named condition such as a licence) is the asked exemption; else",
        "    unmatched.",
        "  - \"Is only one Y OK?\" must not be answered by proving must_two_Y as a yes.",
        "  - \"May they refuse Z?\" must not be answered by proving must_Z as a yes,",
        "    and not(ref(must_Z)) is NOT a sound encoding of it either: \"not",
        "    obligated to Z\" and \"permitted to refuse Z\" are different",
        "    propositions here (no axiom connects them; must_X -> may_X is",
        "    deliberately not assumed). Encode as ref(may_refuse_Z) only if that",
        "    exact sink exists; else unmatched.",
        "CLAIM QUALIFIERS vs SCENARIO CIRCUMSTANCES",
        "  - Who the applicant is, and \"in this case\", stay scenario conditions",
        "    (STAGE 4) — not a reason to unmatch an otherwise-identical claim.",
        "  - A restriction that narrows the asked outcome IS the claim:",
        "    time bound (\"for 5 years\"), numeric rate/amount, unpaid vs paid,",
        "    \"only/solely\", type of legal person, means/eligibility.",
        "    If the chosen sink's symbol / ASSERT / WHEN does not mention that",
        "    restriction, matched=false. Invented contrasts, not corpus items:",
        '      "Can I claim benefit B for goods with no payment?" is not',
        "      may_claim_benefit_b (generic claim omits unpaid/non-cash)",
        '      "Can I get support for 5 years?" is not',
        "      may_get_support_max_3_years (3-year cap does not entail 5)",
        "  - A more generally or more specifically worded *name* of the SAME",
        "    asserted claim (no extra restriction) is still a match.",
        "STAGE 4 - DO NOT ENCODE SCENARIO",
        "",
        "Return only this JSON object, copying identity fields from INPUT:",
        '{"schema_version":"0.2","translator_id":"<copy>",',
        '"policy_model_id":"<copy>","policy_semantic_hash":"<copy>",',
        '"question_kind":"YES_NO_PERMISSION|YES_NO_OBLIGATION|YES_NO_FACT|OTHER",',
        '"matched":true,"conclusion":<Expr>,"ambiguities":[],',
        '"unsupported_fragments":[]}',
        render_expr_nodes_card(symbol_id_placeholder="<id from policy_vocabulary>",
                               context="claim", include_quantifiers=has_groups),
        render_unsupported_fragment_card(include_quantifiers=has_groups),
    ])




# ── .env loader ───────────────────────────────────────────────────────────────

def _load_env_file(path: Path) -> None:
    """Parse a .env file and populate os.environ.

    Rules:
    - Blank lines and lines starting with # are skipped.
    - Existing environment variables are NEVER overwritten (actual env wins).
    - Values may be optionally quoted with ' or "; quotes are stripped.
    - Leading 'export ' is stripped.
    - Inline comments (# after value) are not stripped — keep values clean.
    """
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip('\n')
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, val = stripped.partition("=")
            key = key.strip().removeprefix("export ").strip()
            val = val.strip()
            if not key:
                continue
            if len(val) >= 2 and val[0] in ('"', "'") and val[-1] == val[0]:
                val = val[1:-1]
            if key not in os.environ:
                os.environ[key] = val


# ── terminal helpers ──────────────────────────────────────────────────────────

def _c(text: str, code: str) -> str:
    if not sys.stdout.isatty():
        return text
    return f"\033[{code}m{text}\033[0m"


def header(title: str) -> None:
    print()
    print(_c(SEPARATOR, "90"))
    print(_c(f"  {title}", "1"))
    print(_c(SEPARATOR, "90"))


def subheader(title: str) -> None:
    print(_c(f"\n── {title} ──", "36"))


def ok(msg: str) -> None:
    print(_c(f"  ✓ {msg}", "32"))


def warn(msg: str) -> None:
    print(_c(f"  ⚠ {msg}", "33"))


def err(msg: str) -> None:
    print(_c(f"  ✗ {msg}", "31"))


def field(label: str, value: str, width: int = 16) -> None:
    print(f"  {label:<{width}}: {value}")


def wrap_print(text: str, indent: str = INDENT, width: int = 72) -> None:
    for line in textwrap.wrap(text, width=width - len(indent)):
        print(f"{indent}{line}")


# ── HTML helpers ──────────────────────────────────────────────────────────────

def strip_html(text: str) -> str:
    """HTML -> plain text, preserving block-level structure as newlines.

    Block-level elements (headings, paragraphs, list containers, table
    rows) become a BLANK line; list items and <br> become a single
    newline. Every other tag (inline formatting: <a>, <strong>, <em>,
    <span>, ...) is replaced with a space, same as before this function
    tracked structure at all.

    This matters because discourse.py's own sentence/paragraph/list-item
    segmentation depends on exactly this signal: split_sentences()
    splits paragraphs on a BLANK line, and _join_soft_linebreaks() only
    recognizes a list-item boundary (vs. a plain word-wrap) via a real
    "\\n" between lines. Before this fix, strip_html() replaced every
    HTML tag -- headings, paragraph breaks, list items alike -- with a
    single space and then collapsed ALL whitespace (including any
    newlines) down to one space, so an entire multi-heading,
    multi-paragraph, multi-bullet section of a real document collapsed
    into one run-on string with no periods or newlines anywhere,
    reproducibly: a synthetic heading+paragraph+list-item HTML fragment,
    run through the old version, showed a heading's last word running
    directly into the next paragraph's first word and one bullet's last
    word running into the next bullet's first, with no separator of any
    kind. With no boundaries left to find, several logically independent
    eligibility rules from a source document could get merged into one
    discourse tree and composed into one materially incoherent rule.
    """
    text = re.sub(r"</?(?:h[1-6]|p|div|tr|table|ul|ol)(?:\s[^>]*)?>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<(?:li|br)(?:\s[^>]*)?/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    # Collapse horizontal whitespace only -- a plain \s+ collapse (the
    # pre-fix behavior) would erase the newlines just inserted above right
    # back out.
    text = re.sub(r"[ \t]+", " ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def doc_plain_text(contents: list[str]) -> str:
    return "\n".join(strip_html(c) for c in contents if strip_html(c))


# ── ConditionalQA loading ─────────────────────────────────────────────────────

def load_split(base: str, split: str) -> list[dict[str, Any]]:
    path = Path(base) / f"{split}.json"
    if not path.exists():
        raise BenchConfigError(f"ERROR: file not found: {path}")
    with open(path, encoding="utf-8") as f:
        return cast(list[dict[str, Any]], json.load(f))


def load_docs(base: str) -> dict[str, dict[str, Any]]:
    path = Path(base) / "documents.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    return {d["url"]: d for d in raw}


def find_item(items: list[dict[str, Any]], item_id: str) -> dict[str, Any]:
    matches = [i for i in items if i["id"] == item_id]
    if not matches:
        raise BenchConfigError(f"ERROR: no item with id '{item_id}'")
    return matches[0]


class BenchConfigError(RuntimeError):
    """Raised for invalid CLI args / missing data, not LLM failures."""


_WORK_DIR: Path | None = None
# Set for --consume-bundle: no live LLM, no repair hops, LLM audits skipped
# (deterministic semantic audit still runs). Not a "supported=true" stub.
_CONSUME_BUNDLE_MODE: bool = False
# --consume-bundle and live only: when primary finding is
# SATISFIABLE_BUT_NOT_ENTAILED, optionally re-verify ¬conclusion. If that
# is VALID (rules entail the negation), commit FAIL/no. Never map plain
# "not entailed" to no (that caused mass FNs). Replay / sequential
# --work-dir / emit / advance skip this dual-check.
_SMART_DENIAL_DUAL_CHECK: bool = False
# Set for --refine-bundle: after a --consume-bundle-equivalent run, if
# suspect rules or a necessary-guard-discharge failure were found, write a
# refine_car.prompt.txt + isolated zip asking an LLM to revise just the
# implicated rule(s). A no-op (prints a message, writes nothing) when the
# run found nothing wrong to refine.
_REFINE_BUNDLE_MODE: bool = False


class EmitPending(RuntimeError):
    """Staged offline mode: prompt pack written; LLM response not filled yet.

    The runner stops cleanly so a frontier model (or human) can fill
    ``{phase}.json`` under --work-dir, then the same command is re-run.
    """


class OfflineSecondarySkip(RuntimeError):
    """Offline bundle: skip an LLM audit/repair hop rather than inventing a pass."""


class BenchmarkLeakError(RuntimeError):
    """Raised when held-out gold would be sent to the LLM or learned into vocab."""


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
    text = " ".join(strip_html(str(text)).split())
    # Skip yes/no (key-based isolation only).
    if not text or text.lower() in {"yes", "no"}:
        return out
    # Skip single-token golds (e.g. "automatically"): they routinely appear in
    # ordinary policy English and produce false BenchmarkLeakError hits when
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
        raise BenchConfigError("--max-chars must be positive; partial/empty evidence is not evaluated")
    if source == EVIDENCE_SOURCE_ORACLE_SPANS:
        raise BenchConfigError(
            "oracle annotator spans are evaluation labels, not retrieval input; "
            "this runner accepts only --evidence-source document"
        )
    if doc_text:
        if len(doc_text) > cap:
            raise BenchConfigError(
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
        raise BenchmarkLeakError(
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
    blob = json.dumps(_blob_for_leak_scan(payload), ensure_ascii=False).lower()
    strings = leak_strings if leak_strings is not None else _HELD_OUT_LEAK_STRINGS
    for raw in strings:
        text = (raw or "").strip()
        if len(text) < 12:
            continue
        if text.lower() in blob:
            raise BenchmarkLeakError(
                f"LLM payload for phase {trace_label!r} contains held-out "
                f"gold string {text[:80]!r}."
            )


# ── CLI overrides ─────────────────────────────────────────────────────────────

def apply_cli_overrides(args: argparse.Namespace) -> None:
    if args.model is not None:
        # Write to whichever model env the active provider reads.
        provider = os.environ.get("POLICYPROOF_LLM_PROVIDER", "disabled").strip().casefold()
        if provider == "gemini":
            os.environ["GEMINI_MODEL"] = args.model
        elif provider == "openai":
            os.environ["OPENAI_MODEL"] = args.model
        elif provider == "ollama":
            os.environ["OLLAMA_MODEL"] = args.model
        else:
            # Provider not resolved yet; set all model env keys so from_env
            # picks the right one after .env / _check_env.
            os.environ["GEMINI_MODEL"] = args.model
            os.environ["OPENAI_MODEL"] = args.model
            os.environ["OLLAMA_MODEL"] = args.model
    if args.llm_timeout is not None:
        os.environ["OPENAI_TIMEOUT_SECONDS"] = str(args.llm_timeout)


# ── provider helpers ──────────────────────────────────────────────────────────

def _provider_display_name(settings: LLMSettings) -> str:
    if settings.provider == "gemini":
        return "Gemini"
    if settings.provider == "ollama":
        return "Ollama (openai-compat)"
    if settings.base_url:
        return f"openai-compat ({settings.base_url})"
    return "openai"


def print_config(settings: LLMSettings) -> None:
    print()
    field("LLM provider", _provider_display_name(settings))
    field("Model", settings.model)
    if settings.provider != "gemini":
        field("API mode", settings.api_mode)
    field("LLM timeout", f"{settings.timeout_seconds:g} s")
    if settings.base_url:
        field("Base URL", settings.base_url)


# ── model capability warning ──────────────────────────────────────────────────

def _warn_if_weak_model(model: str) -> None:
    name = model.lower()
    is_coder = any(p in name for p in WEAK_MODEL_PATTERNS)
    size_b: float | None = None
    m = re.search(r"(\d+(?:\.\d+)?)b", name)
    if m:
        size_b = float(m.group(1))
    is_small = size_b is not None and size_b < WEAK_SIZE_THRESHOLD_B

    if is_coder or is_small:
        reason = []
        if is_coder:
            reason.append("coder variant")
        if is_small:
            reason.append(f"{size_b:.0f}B parameters (< {WEAK_SIZE_THRESHOLD_B}B threshold)")
        warn(f"Model '{model}' may struggle with the DSL schema ({', '.join(reason)}).")
        warn("Recommended models: " + ", ".join(RECOMMENDED_MODELS))


# ── raw LLM calls (no output_schema injection) ────────────────────────────────
#
# The provider's _chat_generate() appends an 8,000-char Pydantic JSON schema
# dump to every user payload as "output_schema". For local models this
# contradicts our human-readable system prompt and produces hallucinated field
# names. Both Phase 1 and Phase 2 bypass the service layer and call the OpenAI
# SDK client directly so only our prompts reach the model.

def _extract_raw_client(provider: Any) -> Any:
    """Unwrap a caching layer if present and return the underlying OpenAI client."""
    from app.llm.cache import CachingStructuredOutputProvider  # noqa: PLC0415
    target: Any = provider.provider if isinstance(provider, CachingStructuredOutputProvider) else provider
    return target.client


def _load_replay_response(replay_dir: Path, trace_label: str) -> str:
    """Find and return the raw response content for one phase from --replay-dir.

    Two accepted file shapes, checked in this order:
      1. "*-{trace_label}-response.json" — the exact envelope _raw_call()
         writes under --trace-dir: {"call", "phase", "response_id",
         "raw_content"}. This means a PRIOR REAL RUN'S TRACE DIRECTORY can be
         passed straight to --replay-dir with zero conversion — record once,
         replay forever. If several match (e.g. two runs merged into one
         directory), the lexically-last "NN-" prefix wins.
      2. "{trace_label}.json" — a bare, hand-authored file containing just
         the response body itself (e.g. {"declarations": [...], "expr": ...}
         for an atom call, {"premise": ...} for the scenario call). This is
         the natural format to hand-write a hypothetical LLM answer in.

    Never falls back to a live call on a miss — replay is all-or-nothing so a
    run never silently mixes replayed and real responses. Exits with a clear
    error listing what phases the directory actually has instead.
    """
    enveloped = sorted(replay_dir.glob(f"*-{trace_label}-response.json"))
    if enveloped:
        raw = json.loads(enveloped[-1].read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "raw_content" in raw:
            return raw["raw_content"]
        return json.dumps(raw, ensure_ascii=False)

    bare = replay_dir / f"{trace_label}.json"
    if bare.exists():
        raw = json.loads(bare.read_text(encoding="utf-8"))
        # Tolerate someone hand-writing the enveloped shape too.
        if isinstance(raw, dict) and "raw_content" in raw and set(raw) <= {
            "call", "phase", "model", "response_id", "raw_content",
        }:
            return raw["raw_content"]
        return json.dumps(raw, ensure_ascii=False)

    available = sorted({
        p.name.split("-", 1)[1].removesuffix("-response.json")
        if p.name[:1].isdigit() else p.stem
        for p in replay_dir.glob("*.json")
    })
    raise BenchConfigError(
        f"ERROR: --replay-dir has no response for phase '{trace_label}'\n"
        f"  looked in:  {replay_dir}\n"
        f"  for:        *-{trace_label}-response.json  or  {trace_label}.json\n"
        f"  available:  {', '.join(available) if available else '(no .json files found)'}\n"
        "Replay mode requires a prerecorded response for every phase this run\n"
        "needs — it never silently falls back to a live LLM call."
    )



_EMIT_PLACEHOLDER = {
    "_fill_me": True,
    "_instruction": (
        "Paste the frontier-model JSON reply into raw_content (a string "
        "containing the JSON object), OR replace this whole file with the "
        "bare JSON object the model returned (e.g. {\"atoms\": [...]}). "
        "Then re-run the same arc_bench command with the same --work-dir."
    ),
    "raw_content": None,
}


def _work_response_path(work_dir: Path, trace_label: str) -> Path:
    return work_dir / f"{trace_label}.json"


def _work_prompt_path(work_dir: Path, trace_label: str) -> Path:
    return work_dir / f"{trace_label}.prompt.txt"


def _is_unfilled_placeholder(raw: object) -> bool:
    """True if the work-dir response file is still the emit template."""
    if not isinstance(raw, dict):
        return False
    if raw.get("_fill_me") is True:
        return True
    if "raw_content" in raw and raw.get("raw_content") in (None, "", {}):
        # Enveloped but empty body — still waiting for a model fill.
        if set(raw.keys()) <= {
            "call", "phase", "model", "response_id", "raw_content",
            "replayed", "_fill_me", "_instruction",
        }:
            return True
    return False



def _offline_stub_for_phase(trace_label: str) -> str | None:
    """No longer stubs audits as supported=true (that was a silent protocol change).

    Offline secondary hops are skipped via OfflineSecondarySkip in ``_raw_call``.
    """
    _ = trace_label
    return None


def _parse_json_text(text: str, *, path: str = "") -> Any:
    """json.loads, then fence/prose salvage via _extract_json_value."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        extracted = _extract_json_value(text)
        if extracted is not None:
            return extracted
        where = f" ({path})" if path else ""
        raise BenchConfigError(
            f"ERROR: response is not valid JSON{where}. "
            "Strip markdown fences and save the JSON object only."
        )


def _read_json_maybe_fenced(path: Path) -> Any:
    return _parse_json_text(path.read_text(encoding="utf-8"), path=str(path))


def _try_load_work_response(work_dir: Path, trace_label: str) -> str | None:
    """Return response body if filled; None if missing or still a placeholder."""
    # Prefer same shapes as --replay-dir (enveloped NN-phase-response.json, bare phase.json)
    enveloped = sorted(work_dir.glob(f"*-{trace_label}-response.json"))
    if enveloped:
        raw = _read_json_maybe_fenced(enveloped[-1])
        if isinstance(raw, dict) and "raw_content" in raw:
            if _is_unfilled_placeholder(raw):
                return None
            body = raw["raw_content"]
            return body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        if _is_unfilled_placeholder(raw):
            return None
        return json.dumps(raw, ensure_ascii=False)

    bare = _work_response_path(work_dir, trace_label)
    if not bare.exists():
        return None
    raw = _read_json_maybe_fenced(bare)
    if _is_unfilled_placeholder(raw):
        return None
    if isinstance(raw, dict) and "raw_content" in raw and set(raw.keys()) <= {
        "call", "phase", "model", "response_id", "raw_content", "replayed",
        "_fill_me", "_instruction",
    }:
        body = raw["raw_content"]
        if body in (None, ""):
            return None
        return body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    return json.dumps(raw, ensure_ascii=False)


def _write_emit_pack(
    work_dir: Path,
    *,
    call_n: int,
    trace_label: str,
    model: str,
    system_prompt: str,
    user_payload: dict,
    combined: str,
    schema_name: str | None,
) -> Path:
    """Write human-readable prompt + machine request + empty response placeholder.

    Returns path to the response file the operator must fill.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    resp_path = _work_response_path(work_dir, trace_label)
    prompt_path = _work_prompt_path(work_dir, trace_label)
    req_path = work_dir / f"{call_n:02d}-{trace_label}-request.json"

    prompt_path.write_text(
        (
            f"# Phase: {trace_label}\n"
            f"# Model hint: {model} (use any frontier model; paste JSON only)\n"
            f"# Schema: {schema_name or 'json object'}\n"
            f"#\n"
            f"# Instructions: send EVERYTHING below the line to the model as the\n"
            f"# user message. Put the model's JSON reply into:\n"
            f"#   {resp_path.name}\n"
            f"# either as the whole file, or as the string value of raw_content.\n"
            f"{'=' * 72}\n\n"
            f"{combined}\n"
        ),
        encoding="utf-8",
    )
    req_path.write_text(
        json.dumps(
            {
                "call": call_n,
                "phase": trace_label,
                "model": model,
                "combined_message": combined,
                "user_payload": user_payload,
                "response_schema": schema_name,
                "system_prompt": system_prompt,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    if not resp_path.exists() or _is_unfilled_placeholder(
        json.loads(resp_path.read_text(encoding="utf-8"))
        if resp_path.exists() else _EMIT_PLACEHOLDER
    ):
        resp_path.write_text(
            json.dumps(_EMIT_PLACEHOLDER, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    status = work_dir / "STATUS.md"
    status.write_text(
        (
            f"# Staged run — waiting on LLM\n\n"
            f"- **phase:** `{trace_label}`\n"
            f"- **prompt (send to model):** `{prompt_path.name}`\n"
            f"- **response (fill this):** `{resp_path.name}`\n"
            f"- **machine request:** `{req_path.name}`\n\n"
            f"## What to do\n\n"
            f"1. Open `{prompt_path.name}` and copy everything below the `====` line.\n"
            f"2. Paste into a frontier model (Gemini / Claude / GPT).\n"
            f"3. Put the model's **JSON only** into `{resp_path.name}` "
            f"(replace the whole file, or set `raw_content` to that JSON string).\n"
            f"4. Re-run the **same** `arc_bench.py` command with the same `--work-dir`.\n"
            f"5. Repeat until the run finishes (SMT / verdict) or STATUS asks for the next phase.\n"
        ),
        encoding="utf-8",
    )
    return resp_path




# ── Frontier bundle: isolated phases, compose between waves ─────────────────
#
# Protocol (not one zip of three prompts):
#   1. --emit-bundle DIR     → formalize_car.prompt.txt ONLY (+ isolated zip)
#   2. fill formalize_car.json
#   3. --advance-bundle DIR  → compose atoms → write scenario + question packs
#                              (separate zips; real vocabulary / sinks)
#   4. fill scenario.json and question.json in ISOLATED model sessions
#   5. --consume-bundle DIR  → parse + deterministic gates + SMT
#
# Isolation is which files go in the upload zip, not INSTRUCTIONS.md.

_BUNDLE_PROTOCOL = "conditionalqa-frontier-phased-v1"
_BUNDLE_CORE_PHASES = ("formalize_car", "scenario", "question")
_PHASE_PLACEHOLDER = {
    "_fill_me": True,
    "_instruction": (
        "Replace this whole file with the model's JSON object for this phase. "
        "JSON only — no markdown fences."
    ),
}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _combined_live_message(system_prompt: str, user_payload: dict[str, Any]) -> str:
    return f"{system_prompt}\n\nINPUT:\n{json.dumps(user_payload, ensure_ascii=False)}"


def _manifest_path(bundle_dir: Path) -> Path:
    return Path(bundle_dir) / "manifest.json"


def _load_manifest(bundle_dir: Path) -> dict[str, Any]:
    path = _manifest_path(bundle_dir)
    if not path.exists():
        raise BenchConfigError(
            f"ERROR: missing {path} — run --emit-bundle {bundle_dir} first."
        )
    raw = _read_json_maybe_fenced(path)
    if not isinstance(raw, dict):
        raise BenchConfigError(f"ERROR: {path} is not a JSON object")
    return raw


def _save_manifest(bundle_dir: Path, data: dict[str, Any]) -> None:
    path = _manifest_path(bundle_dir)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _phase_filled(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        raw = _read_json_maybe_fenced(path)
    except BenchConfigError:
        return False
    return not _is_unfilled_placeholder(raw)


def _write_phase_placeholder(path: Path, *, force: bool = False) -> None:
    if path.exists() and not force:
        try:
            raw = _read_json_maybe_fenced(path)
        except BenchConfigError:
            return
        if not _is_unfilled_placeholder(raw):
            return
    path.write_text(
        json.dumps(_PHASE_PLACEHOLDER, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _isolated_zip_path(bundle_dir: Path, phase: str) -> Path:
    return Path(bundle_dir).parent / f"{Path(bundle_dir).name}_{phase}.zip"


def _write_isolated_phase_pack(
    bundle_dir: Path,
    *,
    phase: str,
    system_prompt: str,
    user_payload: dict[str, Any],
    invalidate_if_prompt_changed: bool = True,
    previous_prompt_sha256: str | None = None,
) -> dict[str, Any]:
    """Write one prompt + placeholder JSON + a zip that contains ONLY that pair.

    Leak-checks the payload before writing. Does not put item ids or URLs in
    the prompt. Does not include sibling phase files in the zip.
    """
    import zipfile

    assert_no_benchmark_leak(user_payload, trace_label=phase)
    bundle_dir = Path(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    combined = _combined_live_message(system_prompt, user_payload)
    prompt_path = bundle_dir / f"{phase}.prompt.txt"
    json_path = bundle_dir / f"{phase}.json"
    file_text = (
        f"# Phase: {phase}\n"
        f"# Isolated pack: send THIS FILE ONLY. Do not open other *.prompt.txt files.\n"
        f"# Write JSON only into {phase}.json (no markdown fences).\n"
        f"{'=' * 72}\n\n"
        f"{combined}\n"
    )
    new_sha = _sha256_text(file_text)
    combined_sha = _sha256_text(combined)
    stale = (
        invalidate_if_prompt_changed
        and previous_prompt_sha256 is not None
        and previous_prompt_sha256 != new_sha
        and _phase_filled(json_path)
    )
    prompt_path.write_text(file_text, encoding="utf-8")
    if stale:
        warn(
            f"Resetting {json_path.name}: prompt changed since the last fill "
            f"(sha {previous_prompt_sha256[:12]}… → {new_sha[:12]}…)"
        )
        _write_phase_placeholder(json_path, force=True)
    else:
        _write_phase_placeholder(json_path, force=False)

    # Zip always contains a placeholder so a re-emit cannot leak a prior fill
    # into the upload. The on-disk JSON is left as-is (never overwrite a fill
    # unless the prompt hash changed above).
    zip_path = _isolated_zip_path(bundle_dir, phase)
    placeholder_bytes = json.dumps(_PHASE_PLACEHOLDER, ensure_ascii=False, indent=2).encode("utf-8")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(prompt_path, arcname=prompt_path.name)
        zf.writestr(json_path.name, placeholder_bytes)
        names = set(zf.namelist())
    expected = {prompt_path.name, json_path.name}
    if names != expected:
        raise BenchConfigError(
            f"isolated zip for {phase} must contain only {sorted(expected)}, got {sorted(names)}"
        )
    return {
        "phase": phase,
        "prompt_file": prompt_path.name,
        "output_file": json_path.name,
        "prompt_sha256": new_sha,
        "combined_sha256": combined_sha,
        "payload_sha256": _sha256_text(
            json.dumps(user_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        ),
        "zip": str(zip_path),
        "status": "awaiting_fill" if not _phase_filled(json_path) else "filled",
    }


def _write_operator_md(bundle_dir: Path, body: str) -> None:
    (Path(bundle_dir) / "OPERATOR.md").write_text(body, encoding="utf-8")


def _require_car_monolithic(mode: str, flag: str) -> None:
    if mode != "car_monolithic":
        raise BenchConfigError(
            f"{flag} requires --formalize-mode car_monolithic "
            f"(got {mode!r}). Isolated packs only exist for the one-call CAR path."
        )


def _resolve_frontier_bundle_args(
    args: argparse.Namespace,
) -> tuple[str | None, Path | None]:
    """Map CLI flags onto exactly one of emit / advance / consume / apply_refine.

    Canonical shape:
      --emit-phase formalize_car --bundle-dir DIR
      --advance-bundle DIR
      --consume-bundle DIR
      --refine-bundle DIR   (an alias for --consume-bundle DIR that ALSO
                             writes a refine_car pack afterward if the run
                             found a suspect rule or a necessary-guard
                             discharge failure -- see maybe_write_refine_bundle)
      --apply-refine DIR    (a distinct action: applies a filled
                             refine_car.json -- see apply_refine_bundle)
    ``--emit-bundle DIR`` is an alias for emit-phase formalize_car.
    """
    emit_bundle = getattr(args, "emit_bundle", None)
    emit_phase = getattr(args, "emit_phase", None)
    bundle_dir = getattr(args, "bundle_dir", None)
    advance_bundle = getattr(args, "advance_bundle", None)
    consume_bundle = getattr(args, "consume_bundle", None)
    refine_bundle = getattr(args, "refine_bundle", None)
    apply_refine = getattr(args, "apply_refine", None)

    actions: list[tuple[str, Path]] = []
    if emit_bundle:
        actions.append(("emit", Path(emit_bundle)))
    if emit_phase or bundle_dir:
        if not emit_phase or not bundle_dir:
            raise BenchConfigError(
                "--emit-phase and --bundle-dir must be used together "
                "(or pass --emit-bundle DIR)."
            )
        if emit_phase != "formalize_car":
            raise BenchConfigError(
                f"--emit-phase {emit_phase!r} is not valid at emit time. "
                "Wave 1 can only emit formalize_car. Scenario and question "
                "packs are written by --advance-bundle after composition."
            )
        actions.append(("emit", Path(bundle_dir)))
    if advance_bundle:
        actions.append(("advance", Path(advance_bundle)))
    if consume_bundle:
        actions.append(("consume", Path(consume_bundle)))
    if refine_bundle:
        actions.append(("consume", Path(refine_bundle)))
    if apply_refine:
        actions.append(("apply_refine", Path(apply_refine)))

    if len(actions) > 1:
        labels = [a[0] for a in actions]
        # Two emit aliases pointing at the same directory is one action.
        if labels == ["emit", "emit"] and actions[0][1].resolve() == actions[1][1].resolve():
            return "emit", actions[0][1]
        # --consume-bundle and --refine-bundle pointing at the same dir is
        # also one action (refine always implies consume).
        if labels == ["consume", "consume"] and actions[0][1].resolve() == actions[1][1].resolve():
            return "consume", actions[0][1]
        raise BenchConfigError(
            "ERROR: use only one of --emit-bundle / --emit-phase, "
            "--advance-bundle, --consume-bundle, --refine-bundle, --apply-refine"
        )
    if not actions:
        return None, None
    return actions[0]


def prepare_consume_bundle(bundle_dir: Path, *, formalize_mode: str) -> dict[str, Any]:
    """Hard-gate consume: filled JSON, prompt hashes, car_monolithic only."""
    _require_car_monolithic(formalize_mode, "--consume-bundle")
    assert_consume_ready(bundle_dir)
    return _load_manifest(bundle_dir)


def emit_formalize_bundle(
    bundle_dir: Path,
    *,
    item_id: str,
    document_title: str,
    document_url: str,
    evidence_text: str,
    formalize_mode: str,
    proposal_id: str,
) -> Path:
    """Wave 1: write formalize_car pack only. No scenario/question prompts."""
    from app.llm.services import CAR_LIST_PROMPT  # noqa: PLC0415

    _require_car_monolithic(formalize_mode, "--emit-bundle")
    bundle_dir = Path(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    # Never leave a one-shot INSTRUCTIONS.md (it listed the QA pair). Isolation
    # is which files exist in the upload, not what a master instruction file
    # asks the model to ignore.
    leftover_instructions = bundle_dir / "INSTRUCTIONS.md"
    if leftover_instructions.exists():
        leftover_instructions.unlink()
    prev = {}
    if _manifest_path(bundle_dir).exists():
        try:
            prev = _load_manifest(bundle_dir)
        except BenchConfigError:
            prev = {}
    prev_sha = ((prev.get("phases") or {}).get("formalize_car") or {}).get("prompt_sha256")
    payload = {"text": evidence_text, "known_labels": {"conditions": [], "actions": []}}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase="formalize_car",
        system_prompt=CAR_LIST_PROMPT,
        user_payload=payload,
        previous_prompt_sha256=prev_sha,
    )
    manifest = {
        "protocol": _BUNDLE_PROTOCOL,
        "item_id": item_id,
        "formalize_mode": formalize_mode,
        "proposal_id": proposal_id,
        "document_title": document_title,
        "document_url": document_url,
        "llm_audit": "skipped_on_consume",
        "phases": {"formalize_car": pack},
    }
    _save_manifest(bundle_dir, manifest)
    zip_path = pack["zip"]
    _write_operator_md(
        bundle_dir,
        (
            "# Operator — wave 1 (formalize only)\n\n"
            "**Upload the zip, not this folder.** The zip contains only\n"
            "`formalize_car.prompt.txt` and `formalize_car.json`.\n"
            "A model that sees `scenario.prompt.txt` or `question.prompt.txt`\n"
            "in the same session breaks the evaluation protocol.\n\n"
            f"- **upload:** `{zip_path}`\n"
            "- Open `formalize_car.prompt.txt` (system prompt + INPUT).\n"
            "- Write **JSON only** into `formalize_car.json` (replace placeholder).\n"
            "- **No markdown fences, no commentary.**\n"
            "- Expected shape: `{\"atoms\": [{\"condition\": ..., \"action\": ..., \"relation\": ...}, ...]}`\n"
            "- Atoms must be self-contained CAR atoms: condition/action/relation with grounded symbol_ids from policy text.\n"
            "- A prohibition ('must not', 'may not', 'cannot', 'is not allowed') is an ACTION atom with `modality=must_not` as a first-class sink. Do not drop it as procedure/unsupported and do not rewrite it as NOT may_*. Phase 2b cannot invent a ban symbol Wave 1 never emitted.\n"
            "- Keep `known_labels` as in INPUT (empty), do not invent.\n"
            "- Copy no gold answer, keep policy text as-is.\n\n"
            "Then compose and emit Phase 2 packs:\n\n"
            "```bash\n"
            f"python bench/arc_bench.py --item {item_id} "
            f"--formalize-mode car_monolithic --advance-bundle {bundle_dir}\n"
            "```\n"
        ),
    )
    print(f"  Bundle dir:     {bundle_dir}")
    print(f"  Upload zip:     {zip_path}")
    print("  Prompt:         formalize_car.prompt.txt  (send this file ONLY)")
    print("  Fill:           formalize_car.json")
    print(f"  Operator notes: {bundle_dir / 'OPERATOR.md'}")
    return bundle_dir


def _parse_formalize_car_payload(raw: Any) -> Any:
    from app.llm.schemas import AtomEnvelope, AtomListEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    candidate: Any = raw
    if isinstance(raw, str):
        candidate = _extract_json_value(raw)
        if candidate is None:
            candidate = json.loads(raw)
    try:
        if isinstance(candidate, dict):
            return AtomListEnvelope.model_validate(candidate)
    except ValidationError:
        pass
    if isinstance(candidate, (dict, list)):
        coerced = _coerce_atom_list_envelope(candidate)
        try:
            return AtomListEnvelope.model_validate(coerced)
        except ValidationError:
            kept, dropped = _partial_validate_atoms(coerced, AtomEnvelope, ValidationError)
            if kept:
                if dropped:
                    warn(f"Dropped {dropped} invalid atom(s) during coerce")
                return AtomListEnvelope(atoms=kept)
    raise BenchConfigError(
        "formalize_car.json could not be parsed as {\"atoms\": [...]} "
        "even after coerce. Re-fill it with a JSON object, no markdown."
    )


def _compose_module_from_atoms(
    atom_list: Any,
    *,
    proposal_id: str,
    document_id: str,
    span_id: str,
    norm_doc: Any,
) -> tuple[Any, Any]:
    from app.llm.schemas import PolicyUnitEnvelope  # noqa: PLC0415
    from app.llm.services import atom_to_answer_dict  # noqa: PLC0415
    from app.policy_builder.intake import diagnose_policy_unit  # noqa: PLC0415
    from app.policy_builder.relation_rules import compose_envelope_from_atoms  # noqa: PLC0415

    atoms = [atom_to_answer_dict(atom) for atom in atom_list.atoms]
    composed = compose_envelope_from_atoms(
        atoms,
        proposal_id=proposal_id,
        document_id=document_id,
        span_id=span_id,
        proposer_id="arc_bench",
    )
    envelope = PolicyUnitEnvelope.model_validate(composed)
    _envelope_out, diagnostics, module = diagnose_policy_unit(
        envelope.model_dump_json(), norm_doc
    )
    errors = [d for d in diagnostics if getattr(d, "severity", None) and d.severity.name == "ERROR"]
    if not errors:
        try:
            from app.policy_builder.intake import DiagnosticSeverity  # noqa: PLC0415
            errors = [d for d in diagnostics if d.severity == DiagnosticSeverity.ERROR]
        except Exception:
            errors = []
    if module is None:
        msgs = "; ".join(getattr(d, "message", str(d)) for d in errors) or "no module"
        raise BenchConfigError(
            f"Phase 1 composition produced no valid PolicyModule ({msgs}). "
            "Fix formalize_car.json before --advance-bundle."
        )
    if errors:
        warn(
            f"Phase 1 composition has {len(errors)} ERROR diagnostic(s); "
            "writing Phase 2 prompts anyway (same as live: later consume may abstain)."
        )
    return envelope, module


def advance_frontier_bundle(
    bundle_dir: Path,
    *,
    item_id: str,
    formalize_mode: str,
    scenario_text: str,
    question_text: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    norm_doc: Any,
) -> Path:
    """Wave 2: compose filled formalize_car.json, then emit isolated Phase 2 packs."""
    from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
    from app.llm.services import policy_vocabulary  # noqa: PLC0415

    _require_car_monolithic(formalize_mode, "--advance-bundle")
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    if manifest.get("protocol") != _BUNDLE_PROTOCOL:
        warn(
            f"manifest protocol {manifest.get('protocol')!r} != {_BUNDLE_PROTOCOL}; continuing"
        )
    fc_path = bundle_dir / "formalize_car.json"
    if not _phase_filled(fc_path):
        raise BenchConfigError(
            f"ERROR: {fc_path} is missing or still a placeholder. "
            "Fill it from formalize_car.prompt.txt, then re-run --advance-bundle."
        )
    rec = (manifest.get("phases") or {}).get("formalize_car") or {}
    prompt_path = bundle_dir / "formalize_car.prompt.txt"
    if rec.get("prompt_sha256") and prompt_path.exists():
        actual = _sha256_text(prompt_path.read_text(encoding="utf-8"))
        if actual != rec["prompt_sha256"]:
            raise BenchConfigError(
                "ERROR: formalize_car.prompt.txt hash mismatch "
                "(prompt edited after emit). Re-run --emit-bundle or restore the prompt."
            )

    raw = _read_json_maybe_fenced(fc_path)
    atom_list = _parse_formalize_car_payload(raw)
    stored_pid = str(manifest.get("proposal_id") or proposal_id)
    envelope, module = _compose_module_from_atoms(
        atom_list,
        proposal_id=stored_pid,
        document_id=document_id,
        span_id=span_id,
        norm_doc=norm_doc,
    )
    _ = envelope
    outcome_candidates = infer_outcome_symbols(module)
    if not outcome_candidates:
        raise BenchConfigError(
            "ERROR: composed module has no outcome sink symbols. "
            "The question pack cannot be built. Re-fill formalize_car.json "
            "so at least one atom names a governed action."
        )
    vocab = policy_vocabulary(module)
    policy_hash = module_semantic_hash(module)
    translator_id = "arc_bench_t0"
    rules_ctx = outcome_candidate_context(module, outcome_candidates)

    scenario_payload = {
        "translator_id": translator_id,
        "policy_model_id": module.module_id,
        "policy_semantic_hash": policy_hash,
        "scenario": scenario_text,
        "policy_vocabulary": vocab,
    }
    question_payload = {
        "translator_id": translator_id,
        "policy_model_id": module.module_id,
        "policy_semantic_hash": policy_hash,
        "question": question_text,
        "outcome_candidates": outcome_candidates,
        "outcome_candidate_rules": rules_ctx,
        "policy_vocabulary": vocab,
    }
    has_groups = bool(vocab.get("groups"))
    prev_phases = manifest.get("phases") or {}
    scenario_pack = _write_isolated_phase_pack(
        bundle_dir,
        phase="scenario",
        system_prompt=build_premise_prompt(has_groups=has_groups),
        user_payload=scenario_payload,
        previous_prompt_sha256=(prev_phases.get("scenario") or {}).get("prompt_sha256"),
    )
    question_pack = _write_isolated_phase_pack(
        bundle_dir,
        phase="question",
        system_prompt=build_question_prompt(has_groups=has_groups),
        user_payload=question_payload,
        previous_prompt_sha256=(prev_phases.get("question") or {}).get("prompt_sha256"),
    )
    fc_pack = dict(prev_phases.get("formalize_car") or {})
    fc_pack["status"] = "filled"
    manifest["proposal_id"] = stored_pid
    manifest["policy_semantic_hash"] = policy_hash
    manifest["outcome_candidates"] = list(outcome_candidates)
    manifest["phases"] = {
        "formalize_car": fc_pack,
        "scenario": scenario_pack,
        "question": question_pack,
    }
    _save_manifest(bundle_dir, manifest)
    _write_operator_md(
        bundle_dir,
        (
            "# Operator — wave 2 (scenario + question, isolated)\n\n"
            "Composition succeeded. **Two separate model sessions (isolation required):**\n\n"
            f"1. Upload `{scenario_pack['zip']}` only → fill `scenario.json` (session A — scenario only)\n"
            f"2. Upload `{question_pack['zip']}` only → fill `question.json` (session B — question only)\n\n"
            "Do **not** upload this folder or both zips to the same chat.\n"
            "The scenario pack must not see the question; the question pack\n"
            "must not see the scenario. Vocabulary in each prompt is the\n"
            "compiled module from `formalize_car.json`.\n\n"
            "**For scenario.json:**\n"
            "- Open `scenario.prompt.txt` — system prompt + INPUT (translator_id, policy_model_id, policy_semantic_hash, scenario, policy_vocabulary).\n"
            "- Write **JSON only** (no markdown fences) into `scenario.json`.\n"
            "- Copy identity fields from INPUT: schema_version, translator_id, policy_model_id, policy_semantic_hash.\n"
            "- Expected shape: `{\"premise\": Expr, \"group_instantiations\": [], \"ambiguities\": [], \"unsupported_fragments\": []}` (+ identity).\n"
            "- Translate **only facts explicitly stated** in scenario text — lexical match/intent/request is not a fact.\n"
            "- Never assert `may_*/must_*` outcome sinks as bare facts unless scenario explicitly states permission holds/denied.\n"
            "- Use `bool true` for zero-fact case, `ref/not/and/or` for facts, handle groups via STAGE 4B if vocab has groups.\n\n"
            "**For question.json:**\n"
            "- Open `question.prompt.txt` — system prompt + INPUT (translator_id, policy_model_id, policy_semantic_hash, question, outcome_candidates, outcome_candidate_rules, policy_vocabulary).\n"
            "- Write **JSON only** (no markdown fences) into `question.json`.\n"
            "- Copy identity fields from INPUT.\n"
            "- Expected shape: `{\"question_kind\": ..., \"matched\": bool, \"conclusion\": Expr, \"ambiguities\": [], \"unsupported_fragments\": []}` (+ identity).\n"
            "- If no declared candidate is about the asked action or status, set `matched=false` and conclusion to `bool false` placeholder — harness abstains. Match is same *claim* (action AND speech act), not whether a YES would affirm the ASSERT's polarity.\n"
            "- A topical neighbor (same subject, different asserted action/status) is not a match; do not take the closest sink. A more general/specific name of the same asserted claim still matches.\n"
            "- Claim-restricting qualifiers (time bound, rate/amount, unpaid vs paid, only/solely, legal form, means/eligibility) ARE the asked claim: if the sink's symbol/ASSERT/WHEN omits them, unmatched. Who the applicant is, and \"in this case\", stay scenario conditions.\n"
            "- Do not invert speech acts: proving must_X is not a yes to \"is X not required?\"; proving must_Z is not a yes to \"may they refuse Z?\"; proving must_two_Y is not a yes to \"is only one Y OK?\". When uncertain, unmatched.\n"
            "- Permission vs ban: \"Can I / May I X?\" is YES_NO_PERMISSION. If the only sink about X is must_not_X, that is still a match: conclusion is `not(ref(must_not_X))` (solver YES = the asked permission holds = the ban does not). Prefer ref(may_X) when both exist. Never bare-ref a ban for a permission question, and never `not(ref(may_*))`.\n"
            "- Never invent symbol_id, never use `bool true`, never put scenario facts in conclusion, conclusion must be from outcome_candidates.\n"
            "- For all/any questions over a role, build `forall/exists` over `group_id+attribute` if needed.\n\n"
            "Then verify:\n\n"
            "```bash\n"
            f"python bench/arc_bench.py --item {item_id} "
            f"--formalize-mode car_monolithic --consume-bundle {bundle_dir}\n"
            "```\n"
        ),
    )
    print(f"  Composed module: {len(getattr(module, 'rules', ()) or ())} rule(s)")
    print(f"  Outcome sinks:   {', '.join(outcome_candidates)}")
    print(f"  Policy hash:     {policy_hash}")
    print(f"  Scenario zip:    {scenario_pack['zip']}  (session A — scenario only)")
    print(f"  Question zip:    {question_pack['zip']}  (session B — question only)")
    print("  Fill:            scenario.json , question.json")
    print(f"  Operator notes:  {bundle_dir / 'OPERATOR.md'}")
    return bundle_dir


def _verify_prompt_hash(bundle_dir: Path, phase: str, manifest: dict[str, Any]) -> None:
    rec = (manifest.get("phases") or {}).get(phase) or {}
    expected = rec.get("prompt_sha256")
    path = Path(bundle_dir) / f"{phase}.prompt.txt"
    if not expected:
        raise BenchConfigError(
            f"ERROR: manifest has no prompt_sha256 for phase {phase!r}. "
            "Re-run --emit-bundle / --advance-bundle; refuse to consume an unhashed prompt."
        )
    if not path.exists():
        raise BenchConfigError(
            f"ERROR: missing {path.name} (hash was stored at emit). "
            "Re-run --emit-bundle / --advance-bundle; do not consume a pack with no prompt."
        )
    actual = _sha256_text(path.read_text(encoding="utf-8"))
    if actual != expected:
        raise BenchConfigError(
            f"ERROR: {path.name} hash mismatch (prompt edited after emit). "
            "Re-run --emit-bundle / --advance-bundle; do not reuse a stale fill."
        )


def assert_consume_ready(bundle_dir: Path) -> None:
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    missing: list[str] = []
    unfilled: list[str] = []
    for phase in _BUNDLE_CORE_PHASES:
        path = bundle_dir / f"{phase}.json"
        if not path.exists():
            missing.append(phase)
            continue
        if not _phase_filled(path):
            unfilled.append(phase)
        _verify_prompt_hash(bundle_dir, phase, manifest)
    if missing:
        hint = ""
        if "scenario" in missing or "question" in missing:
            hint = f" Run --advance-bundle {bundle_dir} after filling formalize_car.json."
        raise BenchConfigError(
            f"ERROR: consume-bundle missing {missing} under {bundle_dir}.{hint}"
        )
    if unfilled:
        raise BenchConfigError(
            f"ERROR: still placeholder: {unfilled} under {bundle_dir}. "
            "Fill each *.json from its isolated prompt/zip."
        )


def _estimate_tokens_from_text(text: str) -> int:
    """Rough token count when the provider does not report usage.

    ~4 characters per token is a common rule of thumb for English + JSON
    mixed prompts. Intentionally coarse — good enough for aggregate cost
    visibility, not for billing.
    """
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _extract_token_usage(
    *,
    response: Any,
    prompt_text: str,
    completion_text: str,
    replayed: bool,
) -> dict[str, int | bool]:
    """Pull prompt/completion/total tokens from a chat completion response.

    Handles OpenAI-compatible ``response.usage`` objects (attribute or dict)
    and Ollama-style fields when present. Falls back to character-based
    estimates when usage is missing (replay, some local servers).
    """
    prompt_t: int | None = None
    completion_t: int | None = None
    total_t: int | None = None

    usage = None if response is None else getattr(response, "usage", None)
    if usage is not None:
        if isinstance(usage, dict):
            prompt_t = usage.get("prompt_tokens") or usage.get("input_tokens")
            completion_t = usage.get("completion_tokens") or usage.get("output_tokens")
            total_t = usage.get("total_tokens")
        else:
            prompt_t = getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", None)
            completion_t = getattr(usage, "completion_tokens", None) or getattr(usage, "output_tokens", None)
            total_t = getattr(usage, "total_tokens", None)

    # Some local servers put token counts on the response root (e.g. Ollama).
    if response is not None and prompt_t is None:
        prompt_t = getattr(response, "prompt_eval_count", None)
        if completion_t is None:
            completion_t = getattr(response, "eval_count", None)

    estimated = False
    if prompt_t is None:
        prompt_t = _estimate_tokens_from_text(prompt_text)
        estimated = True
    if completion_t is None:
        completion_t = _estimate_tokens_from_text(completion_text)
        estimated = True
    if total_t is None:
        total_t = int(prompt_t) + int(completion_t)

    return {
        "prompt_tokens": int(prompt_t),
        "completion_tokens": int(completion_t),
        "total_tokens": int(total_t),
        "estimated": bool(estimated or replayed),
    }


# Matches a response that's ENTIRELY wrapped in a single ``` / ```json
# fence (leading/trailing whitespace tolerated) -- e.g. a local model that
# ignores "no markdown" and answers with:
#   ```json
#   {"atoms": [...]}
#   ```
_MARKDOWN_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?```\s*$", re.DOTALL)


def _strip_markdown_fence(content: str) -> str:
    """Strip a wrapping ``` / ```json code fence some models add despite
    every system prompt in this file ending with "no prose, no markdown".

    Deliberately narrow: only strips a fence that wraps the WHOLE response.
    Does not try to extract JSON embedded in surrounding prose -- that's a
    much less certain transformation (which sentence is the "real" answer
    when there's prose before *and* after the fence?) and is better left to
    the repair pass, which gets to see the model's actual words and decide.
    A response with no fence is returned unchanged.
    """
    if not isinstance(content, str):
        return content
    match = _MARKDOWN_FENCE_RE.match(content)
    return match.group(1).strip() if match else content


def _is_gemma_model(model: str) -> bool:
    """True for Gemma 4 / Gemma 12B-class Ollama tags (gemma4:12b, gemma4:e4b, …).

    Confirmed live on a 285-item car_monolithic run (gemma4:12b via Ollama):
    every Phase-1 AtomListEnvelope call failed schema validation, most with
    empty message.content while still burning ~4096 completion tokens. Gemma 4
    is a thinking model on recent Ollama builds; thinking consumes num_predict
    and the OpenAI-compat client only surfaces message.content. Pairing that
    with native json_schema constrained decoding made it worse (empty JSON,
    or think=false causing format to be ignored -- ollama/ollama#15260).
    """
    return "gemma" in (model or "").casefold()


def _ollama_num_predict(model: str) -> int:
    """Output-token cap for one Ollama call.

    Honors OLLAMA_NUM_PREDICT when set. Gemma 4 thinking + CAR atom lists
    routinely exhaust the 4096 default before any JSON lands in content, so
    Gemma gets a higher floor unless the env already asked for more.
    """
    from app.llm.config import DEFAULT_OLLAMA_NUM_PREDICT  # noqa: PLC0415

    raw = os.getenv("OLLAMA_NUM_PREDICT")
    if raw and raw.strip():
        try:
            cap = int(raw.strip())
        except ValueError:
            cap = DEFAULT_OLLAMA_NUM_PREDICT
    else:
        cap = DEFAULT_OLLAMA_NUM_PREDICT
    if _is_gemma_model(model):
        return max(cap, 16384)
    return cap


def _ollama_think_flag(model: str) -> bool | None:
    """Value for Ollama's native ``think`` field, or None to omit it.

    Gemma 4 defaults to thinking ON. Leaving it on emptied content in the
    Sep22 local run. Sending think=false *together with* json_schema/format
    is a known Gemma 4 bug (format silently ignored). Callers that need
    JSON should therefore send think=false AND json_object, not json_schema.
    """
    if _is_gemma_model(model):
        return False
    return None


_GEMMA_JSON_ONLY_SUFFIX = """
LOCAL MODEL CONTRACT (Gemma / Ollama):
Reply with ONE JSON object and nothing else. First character must be '{'.
No markdown, no headings, no 'Based on the text', no thinking preamble.
For CAR extraction the object MUST be {"atoms":[...]} where each atom is
{"kind":"mixed"|"condition"|"action"|"procedure",
 "condition": null or {"label":"<2-8 words>","polarity":"positive"|"negative"},
 "action": null or {"label":"<2-8 words>","modality":"may"|"must"|"must_not"},
 "relation": null or "enables"|"necessary"|"prohibits"|"obligation"|"exception"|"alternative",
 "unsupported": null}.
""".strip()


def _chat_message_text(response: Any) -> str:
    """Final assistant text from an OpenAI-compat chat completion.

    Prefers message.content. When that is empty (Gemma 4 thinking models on
    Ollama: tokens land in message.thinking / model_extra instead), fall
    back to the thinking/reasoning field so the rest of the pipeline still
    sees *something* to coerce or repair instead of EOF-on-empty-string.
    """
    if response is None:
        return ""
    try:
        msg = response.choices[0].message
    except (AttributeError, IndexError, TypeError):
        return ""
    content = getattr(msg, "content", None)
    if isinstance(content, str) and content.strip():
        return content
    for attr in ("thinking", "reasoning"):
        extra = getattr(msg, attr, None)
        if isinstance(extra, str) and extra.strip():
            return extra
    extra_map = getattr(msg, "model_extra", None)
    if isinstance(extra_map, dict):
        for key in ("thinking", "reasoning", "reasoning_content"):
            val = extra_map.get(key)
            if isinstance(val, str) and val.strip():
                return val
    return content if isinstance(content, str) else ""


def _extract_json_value(content: str) -> Any | None:
    """Best-effort JSON value from a local-model completion.

    Gemma 12B often wraps a JSON object in markdown, a '{thought}{...}'
    preamble, or trailing prose. Strict json.loads of the whole string
    then fails even when a usable object is sitting in the middle.
    Returns None when nothing parseable is found -- callers still fail
    schema validation rather than inventing an empty envelope.
    """
    if not isinstance(content, str) or not content.strip():
        return None
    text = _strip_markdown_fence(content).strip()
    text = re.sub(r"^\{thought\}[^{}\[\]]*", "", text, count=1, flags=re.IGNORECASE)
    text = re.sub(r"</?think>", "", text, flags=re.IGNORECASE)
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for idx, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            value, _end = decoder.raw_decode(text[idx:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, (dict, list)):
            return value
    return None


def _atom_from_loose_phrase(text: Any) -> dict[str, Any] | None:
    """One Gemma-style English phrase → a minimal AtomEnvelope-shaped dict."""
    if not isinstance(text, str):
        return None
    label = " ".join(text.split())
    if not label:
        return None
    label = label[:200]
    low = label.casefold()
    if low.startswith(("if ", "when ", "unless ", "provided ", "except ")):
        return {
            "kind": "condition",
            "condition": {"label": label, "polarity": "negative" if low.startswith("unless ") else "positive"},
            "action": None,
            "relation": None,
            "unsupported": None,
        }
    if re.search(r"\b(must not|may not|cannot|can't)\b", low) or low.startswith("do not "):
        modality = "must_not"
    elif re.search(r"\bmust\b", low):
        modality = "must"
    else:
        modality = "may"
    return {
        "kind": "action",
        "condition": None,
        "action": {"label": label, "modality": modality},
        "relation": None,
        "unsupported": None,
    }


def _coerce_gemma_condition_action_lists(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Gemma 12B's observed CAR failure shape: a JSON object with parallel
    English lists ``conditions`` / ``actions`` instead of ``{"atoms": [...]}``.

    Confirmed live (sep22 gemma4:12b car_monolithic): pydantic extra_forbid
    rejected the whole envelope. Each phrase becomes its own atom -- lists
    are NOT zip-paired, because an off-by-one pairing would compile
    unconditional or crossed implications.
    """
    if not isinstance(raw, dict) or "atoms" in raw:
        return None
    phrases: list[Any] = []
    for key in ("conditions", "actions", "clauses", "rules"):
        val = raw.get(key)
        if isinstance(val, list):
            phrases.extend(val)
    if not phrases:
        return None
    atoms = [atom for atom in (_atom_from_loose_phrase(p) for p in phrases) if atom]
    return {"atoms": atoms} if atoms else None


def _is_transient_error(error: BaseException) -> bool:
    """True for network-level failures worth retrying with a fresh
    attempt -- timeouts, dropped connections, DNS hiccups -- as opposed to
    schema/validation errors (never transient: retrying the exact same
    malformed prompt won't fix a shape mistake, that's what coercion/repair
    are for) or programming errors.

    Checked first, ahead of every provider-SDK-specific check below:
    app.llm.provider.ProviderCallError's own `retryable` flag. Confirmed
    live: gemini_provider.py's generate_structured() runs its own internal
    retry loop against the raw google-genai SDK exception, and only wraps
    the failure as ProviderCallError(reason=..., retryable=_is_transient(
    last_error)) once THAT budget is exhausted -- retryable=True there
    means the underlying failure (e.g. a sustained 429 RESOURCE_EXHAUSTED)
    still looked transient even after the provider's own attempts, not
    that it looked transient on the first try. ProviderCallError carries
    no status_code and isn't a TimeoutError/ConnectionError/OSError
    subclass, so without this check it matched none of the checks below
    and _raw_call's retry loop treated a flagged-retryable rate limit as
    an immediate, unretried crash -- worse than a bare timeout, which at
    least the openai-specific check further down did catch. Retrying here
    on top of the provider's own already-exhausted retry loop is
    deliberate, not redundant: this is a second, independent attempt
    budget at the orchestration layer for a failure that outlasted the
    provider's, which is exactly the situation (a sustained rate limit)
    where a longer overall backoff has the best chance of succeeding.
    Duck-typed on the `retryable` attribute rather than an isinstance
    check against an imported ProviderCallError, consistent with this
    function's existing status_code duck-typing below and so this file
    doesn't need a hard import of app.llm.provider just to check it.

    Mirrors app.llm.openai_provider._is_transient's intent, with the SAME
    fix applied: the openai SDK's own APITimeoutError/APIConnectionError
    are NOT subclasses of the builtin TimeoutError/ConnectionError/OSError,
    so an isinstance check against just the builtins misses them -- a
    plain httpx.ReadTimeout surfaces through the SDK as
    openai.APITimeoutError with no status_code at all, so without this
    check a long-running batch had no retry of ANY kind for exactly the
    error this was built to catch.
    """
    retryable = getattr(error, "retryable", None)
    if isinstance(retryable, bool):
        return retryable
    status = getattr(error, "status_code", None)
    if isinstance(status, int) and (status in {408, 409, 429} or status >= 500):
        return True
    if isinstance(error, (TimeoutError, ConnectionError, OSError)):
        return True
    try:
        import openai  # noqa: PLC0415
    except ImportError:
        return False
    # APIConnectionError/APITimeoutError are the only openai exception
    # types that carry no HTTP status at all (the request never got a
    # response to inspect above), so they need their own isinstance check.
    # Deliberately NOT openai.APIStatusError here: that's the base class
    # of every status-carrying openai exception, including BadRequestError
    # (400) and AuthenticationError (401) -- neither is transient, and
    # including it meant a permanently-broken request (malformed schema,
    # bad API key) got retried max_attempts times before failing instead
    # of failing fast. RateLimitError(429)/InternalServerError(5xx) are
    # already covered by the status_code check above; listing them again
    # here would be harmless but redundant.
    return isinstance(error, (openai.APIConnectionError, openai.APITimeoutError))


# Extended attempt budget used ONLY for a reason="rate_limit" failure inside
# _raw_call's retry loop, not the default max_attempts (3) every other
# transient error still gets. Paired with that loop's 5.0*2^(attempt-1),
# capped-at-60s backoff: 5+10+20+40+60 = 135s of total wait across the 6
# attempts, enough to span a typical ~60s per-minute quota reset with room
# to spare, rather than the ~6s (2s+4s) the default budget gives before
# giving up. See _raw_call's except block for why only this reason gets it.
_RATE_LIMIT_MAX_ATTEMPTS = 6


def _raw_call(
    client: Any,
    *,
    model: str,
    system_prompt: str,
    user_payload: dict[str, Any],
    timeout: float,
    trace_label: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
    work_dir: Path | None = None,
    response_schema: type | None = None,
    max_attempts: int = 3,
    sleep: Any = time.sleep,
) -> str:
    """Provider-neutral LLM call; returns response content string.

    Sends a SINGLE user message: instructions (system_prompt) followed by
    'INPUT:' and the JSON payload.

    When ``response_schema`` is provided and the client supports
    ``generate_structured`` (Gemini), the request is schema-constrained at
    the provider. OpenAI-compatible clients keep JSON-object mode; schema is
    still enforced post-hoc by the caller.

    When replay_dir is given, no network call is made.

    When work_dir is given (staged offline mode), each phase loads a filled
    response from work_dir if present; otherwise writes a prompt pack and
    raises EmitPending so a frontier model can fill the file offline.

    Every payload is checked by ``assert_no_benchmark_leak`` before it is
    sent (or, in replay mode, before the recorded response is read) — this
    is the single choke point every formalize/scenario/question/repair hop
    passes through, so it is the one place a held-out gold field or gold
    string can be caught regardless of which phase or mode triggered the
    call.

    A network-level failure (timeout, dropped connection -- see
    _is_transient_error) gets up to ``max_attempts`` tries with a short
    backoff between them before propagating -- except a failure flagged
    reason="rate_limit" (see app.llm.provider.ProviderCallError), which
    gets a longer, separately-extended budget (_RATE_LIMIT_MAX_ATTEMPTS)
    and backoff ceiling instead, since that failure mode reliably clears
    if you wait long enough rather than possibly reflecting a genuinely
    broken environment. A schema/validation error from the response
    itself is never retried here (retrying the exact same prompt against
    the exact same model wouldn't fix a shape mistake -- that's what the
    coercion/repair layers built on top of this function are for). replay
    mode never retries, since there's no network call to fail.
    """
    call_counter[0] += 1
    n = call_counter[0]
    # trace_label ends up in trace file/directory names (see the trace_dir
    # writes further down and in main()) -- sanitize it to a safe filename
    # character set before it's used anywhere, rather than trusting it to
    # already be filesystem-safe.
    trace_label = re.sub(r"[^A-Za-z0-9._-]+", "_", trace_label)[:120]
    assert_no_benchmark_leak(user_payload, trace_label=trace_label)
    user_json = json.dumps(user_payload, ensure_ascii=False)

    # Combine instructions and payload into one user message —
    # identical to what you would paste into a fresh model manually.
    combined = f"{system_prompt}\n\nINPUT:\n{user_json}"

    api_schema = response_schema
    if hasattr(client, "generate_structured") and response_schema is not None:
        try:
            from app.llm.gemini_provider import gemini_api_schema as _gemini_api_schema
            api_schema = _gemini_api_schema(response_schema)
        except Exception:
            api_schema = None

    schema_name = getattr(api_schema, "__name__", None) if api_schema else None
    mode_label = (
        f"schema-constrained ({schema_name})"
        if api_schema is not None
        else "json-object"
    )

    # ── print request ──────────────────────────────────────────────────────
    subheader(f"LLM request #{n} — {trace_label} ({mode_label})")
    field("Model",   f"{model}  [REPLAYED]" if replay_dir is not None else model)
    field("Message", f"{len(combined)} chars (instructions + INPUT combined)")
    if schema_name:
        field("Schema", schema_name)
    print()
    print("  ── message (exact) ──")
    wrap_print(system_prompt, width=76)
    print()
    print("  INPUT:")
    for line in user_json.splitlines():
        print(f"  {line}")

    if run_dir is not None:
        (run_dir / f"{n:02d}-{trace_label}-request.json").write_text(
            json.dumps(
                {
                    "call": n,
                    "phase": trace_label,
                    "model": model,
                    "combined_message": combined,
                    "user_payload": user_payload,
                    "response_schema": schema_name,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    # ── call (or replay) ─────────────────────────────────────────────────────
    call_start = time.monotonic()
    response = None
    if work_dir is None:
        work_dir = _WORK_DIR
    response = None  # may stay None in work-dir / pure-replay paths
    if work_dir is not None:
        content = _try_load_work_response(work_dir, trace_label)
        if content is None:
            label_l = (trace_label or "").lower()
            is_audit = "semantic_audit" in label_l or label_l.endswith("_audit")
            is_repair = "repair" in label_l
            if is_audit:
                raise OfflineSecondarySkip(
                    f"offline: skipping LLM {trace_label} "
                    "(deterministic audit still runs; llm_audit=skipped)"
                )
            if _CONSUME_BUNDLE_MODE:
                if is_repair:
                    raise OfflineSecondarySkip(
                        f"consume-bundle: no repair hop for {trace_label}"
                    )
                raise BenchConfigError(
                    f"consume-bundle missing filled {trace_label}.json under {work_dir}. "
                    "Fill that phase (isolated session) or run --advance-bundle first."
                )
            resp_path = _write_emit_pack(
                work_dir,
                call_n=n,
                trace_label=trace_label,
                model=model,
                system_prompt=system_prompt,
                user_payload=user_payload if isinstance(user_payload, dict) else {},
                combined=combined,
                schema_name=schema_name,
            )
            raise EmitPending(
                f"EMIT: wrote prompt pack for phase '{trace_label}'.\n"
                f"  prompt:   {_work_prompt_path(work_dir, trace_label)}\n"
                f"  fill:     {resp_path}\n"
                f"  then re-run the same command with --work-dir {work_dir}"
            )
        else:
            field("Model", f"{model}  [WORK-DIR]")
    elif replay_dir is not None:
        content = _load_replay_response(replay_dir, trace_label)
    else:
        content = None
        attempt = 1
        # Extended dynamically, not a fixed loop bound, so a rate-limited
        # call gets more room than a call failing for some other transient
        # reason -- see the except block below for why.
        effective_max_attempts = max_attempts
        while attempt <= effective_max_attempts:
            try:
                if hasattr(client, "generate_structured"):
                    # Gemini (and any future native structured client): schema at the API.
                    response = client.generate_structured(
                        model=model,
                        contents=combined,
                        schema=api_schema,
                        timeout=timeout,
                    )
                    content = response.choices[0].message.content or ""
                else:
                    # OpenAI-compatible path (OpenAI cloud / Ollama).
                    is_ollama = _LLM_PROVIDER_NAME == "ollama"
                    response_format: dict[str, Any] = {"type": "json_object"}
                    create_kwargs: dict[str, Any] = {
                        "model": model,
                        "messages": [{"role": "user", "content": combined}],
                        "timeout": timeout,
                    }
                    if is_ollama:
                        # See app.llm.ollama_provider (schema_has_recursive_defs /
                        # ollama_response_format / OllamaStructuredProvider) for the
                        # full rationale -- this mirrors the production provider's
                        # call shaping exactly, since _raw_call talks to the raw
                        # openai.OpenAI client directly and never goes through
                        # OllamaStructuredProvider itself.
                        from app.llm.config import (  # noqa: PLC0415
                            DEFAULT_OLLAMA_TEMPERATURE,
                            DEFAULT_OLLAMA_TOP_P,
                        )
                        from app.llm.ollama_provider import ollama_response_format  # noqa: PLC0415
                        from app.llm.openai_provider import (  # noqa: PLC0415
                            _is_gateway_request_error,
                        )

                        num_predict = _ollama_num_predict(model)
                        # Gemma 4: native json_schema + default thinking emptied
                        # content for a full 285-item run. Use json_object and
                        # think=false instead; schema is still enforced post-hoc.
                        use_native_schema = (
                            response_schema is not None
                            and not _is_gemma_model(model)
                        )
                        if use_native_schema:
                            response_format = ollama_response_format(response_schema)
                        create_kwargs["temperature"] = DEFAULT_OLLAMA_TEMPERATURE
                        create_kwargs["top_p"] = DEFAULT_OLLAMA_TOP_P
                        create_kwargs["max_tokens"] = num_predict
                        extra_body: dict[str, Any] = {
                            "options": {"num_predict": num_predict}
                        }
                        think_flag = _ollama_think_flag(model)
                        if think_flag is not None:
                            extra_body["think"] = think_flag
                        create_kwargs["extra_body"] = extra_body
                        if _is_gemma_model(model) and _GEMMA_JSON_ONLY_SUFFIX not in combined:
                            combined_local = combined + "\n\n" + _GEMMA_JSON_ONLY_SUFFIX
                            create_kwargs["messages"] = [
                                {"role": "user", "content": combined_local}
                            ]
                    create_kwargs["response_format"] = response_format
                    try:
                        response = client.chat.completions.create(**create_kwargs)
                    except Exception as native_format_exc:
                        # Ollama/llama.cpp's grammar
                        # compiler can reject a schema it can't turn into a GBNF
                        # grammar outright -- "400 Failed to initialize samplers:
                        # failed to parse grammar" -- rather than silently
                        # ignoring it the way ollama/ollama#10001 describes for
                        # other builds/schemas. The production provider already
                        # tolerates this (OpenAIAPIKeyStructuredProvider._chat_
                        # generate retries bare on any _is_gateway_request_error);
                        # _raw_call talks to the client directly and had no such
                        # net, so this crashed the whole bench run. Retry ONLY
                        # the one thing that plausibly caused a schema-shaped
                        # 400 -- drop back to unconstrained json_object and keep
                        # everything else (temperature/top_p/max_tokens are not
                        # what a grammar compiler chokes on).
                        if not (
                            is_ollama
                            and response_format.get("type") == "json_schema"
                            and _is_gateway_request_error(native_format_exc)
                        ):
                            raise
                        err(
                            "Ollama rejected the native schema-constrained request "
                            f"({native_format_exc}); retrying as json_object …"
                        )
                        create_kwargs["response_format"] = {"type": "json_object"}
                        response = client.chat.completions.create(**create_kwargs)
                    content = _chat_message_text(response)
                    if (
                        is_ollama
                        and not content.strip()
                        and create_kwargs.get("response_format", {}).get("type") == "json_schema"
                    ):
                        # Grammar compiled, HTTP 200, but Gemma 4 spent the
                        # token budget in thinking and left content empty.
                        err(
                            "Ollama returned empty content under json_schema; "
                            "retrying as json_object with think=false …"
                        )
                        create_kwargs["response_format"] = {"type": "json_object"}
                        extra_retry = dict(create_kwargs.get("extra_body") or {})
                        extra_retry["think"] = False
                        create_kwargs["extra_body"] = extra_retry
                        response = client.chat.completions.create(**create_kwargs)
                        content = _chat_message_text(response)
                break
            except (MemoryError, RecursionError):
                raise
            except Exception as error:
                if not _is_transient_error(error):
                    raise
                # Confirmed live twice (dev-261, dev-117): a sustained
                # Gemini rate limit outlived the plain 3-attempt/30s-ceiling
                # budget below even after _is_transient_error started
                # recognizing ProviderCallError.retryable and retrying at
                # all -- the retries were real, just too few and too short
                # to span a rate-limit window (often ~60s for a per-minute
                # quota). A rate limit is qualitatively different from a
                # generic dropped connection: it reliably clears if you
                # wait long enough, rather than possibly reflecting a
                # genuinely broken environment where more attempts just
                # delay an inevitable failure -- so only this reason gets
                # a larger budget, not every transient error indiscriminately.
                reason = getattr(error, "reason", None)
                if reason == "rate_limit":
                    effective_max_attempts = max(effective_max_attempts, _RATE_LIMIT_MAX_ATTEMPTS)
                    wait_s = min(5.0 * (2 ** (attempt - 1)), 60.0)
                else:
                    wait_s = min(2.0 * (2 ** (attempt - 1)), 30.0)
                if attempt >= effective_max_attempts:
                    raise
                print(
                    f"  ⚠ transient error on attempt {attempt}/{effective_max_attempts} "
                    f"({type(error).__name__}: {error}) -- retrying in {wait_s:.0f}s"
                )
                sleep(wait_s)
                attempt += 1
    content = _strip_markdown_fence(content)
    extracted = _extract_json_value(content)
    if extracted is not None:
        content = json.dumps(extracted, ensure_ascii=False)
    elapsed = time.monotonic() - call_start
    _LLM_CALL_TIMINGS.append(elapsed)

    # Token accounting: prefer provider usage; fall back to a cheap char-based
    # estimate so replay / usage-less endpoints still yield aggregate stats.
    token_info = _extract_token_usage(
        response=response,
        prompt_text=combined,
        completion_text=content,
        replayed=replay_dir is not None,
    )
    _LLM_TOKEN_STATS.append(token_info)

    # ── print response ─────────────────────────────────────────────────────
    print()
    elapsed_str = f"{elapsed:.1f}s"
    if elapsed > _SLOW_CALL_WARN_SECONDS:
        elapsed_str += f"  ⚠ SLOW (> {_SLOW_CALL_WARN_SECONDS:.0f}s — no retry/error here;"
        elapsed_str += " likely an external stall, e.g. local model reload/eviction)"
    field("Elapsed", elapsed_str)
    tok_src = "est." if token_info.get("estimated") else "api"
    field(
        "Tokens",
        f"prompt={token_info['prompt_tokens']}  "
        f"completion={token_info['completion_tokens']}  "
        f"total={token_info['total_tokens']}  ({tok_src})",
    )
    label = f"raw response #{n} — {trace_label}"
    label += " (REPLAYED, before parsing)" if replay_dir is not None else " (exact, before parsing)"
    print(f"  ── {label} ──")
    try:
        pretty = json.dumps(json.loads(content), indent=2, ensure_ascii=False)
    except json.JSONDecodeError:
        pretty = content
    for line in pretty.splitlines():
        print(f"  {line}")
    print()

    if run_dir is not None:
        (run_dir / f"{n:02d}-{trace_label}-response.json").write_text(
            json.dumps({"call": n, "phase": trace_label,
                        "response_id": None if replay_dir is not None else getattr(response, "id", None),
                        "raw_content": content, "replayed": replay_dir is not None,
                        "elapsed_seconds": round(elapsed, 3),
                        "tokens": token_info},
                       indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    return content


# Common op-name aliases models invent for Expr nodes. Keys are wrong names;
# values are the canonical ExprOp token. Applied to node["op"] before the
# field-alias pass in _normalize_expr_dict. Seeded only from observed typos
# (do not invent synonyms the model has never produced).
_EXPR_OP_ALIASES: dict[str, str] = {
    "boolean_not": "not",
}

# Common field-name aliases models invent for Expr nodes. Keys are wrong names;
# values are the canonical AST field. Applied recursively before validation.
_EXPR_FIELD_ALIASES: dict[str, str] = {
    # unary (not) — models invent many names for the single child
    "expr": "arg",
    "operand": "arg",
    "argument": "arg",
    "child": "arg",
    "inner": "arg",
    "body": "arg",
    "value": "arg",  # only applied when op is not (see filter below)
    # variadic (and / or / add / mul)
    "operands": "args",
    "arguments": "args",
    "children": "args",
    "items": "args",
    # binary / comparison
    "lhs": "left",
    "rhs": "right",
    # implies
    "if": "antecedent",
    "then": "consequent",
    "premise": "antecedent",  # only remap when op is implies (handled below)
    "conclusion": "consequent",
    # quantifiers (forall / exists)
    "group": "group_id",
    "id": "group_id",
    "attr": "attribute",
    "attribute_name": "attribute",
}


def _normalize_expr_dict(node: Any) -> None:
    """Recursively patch Expr-shaped dicts to match ast.Expr field names."""
    if not isinstance(node, dict):
        return
    # Normalize invented op names before field aliases (aliases key off op).
    raw_op = node.get("op")
    if isinstance(raw_op, str) and raw_op in _EXPR_OP_ALIASES:
        node["op"] = _EXPR_OP_ALIASES[raw_op]
    op = node.get("op")

    # Rename known alias keys → canonical, without clobbering an existing field.
    for alias, canonical in _EXPR_FIELD_ALIASES.items():
        if alias not in node or canonical in node:
            continue
        # "premise"/"conclusion" are only implies aliases; skip for other ops
        # and for top-level envelope fields (those live outside Expr trees).
        if alias in ("premise", "conclusion") and op != "implies":
            continue
        if alias in ("if", "then") and op != "implies":
            continue
        # "value" is too generic — only treat as unary child for not
        if alias == "value" and op != "not":
            continue
        # "operand" is unary; "operands" is variadic — already distinct keys
        if alias == "operand" and op in ("and", "or", "add", "mul"):
            continue
        if alias in ("operands", "arguments", "children", "items") and op == "not":
            # not is unary — if model put a 1-element list under operands, unwrap
            val = node[alias]
            if isinstance(val, list) and len(val) == 1:
                node["arg"] = val[0]
                node.pop(alias)
            continue
        # "group"/"id"/"attr"/"attribute_name" are only quantifier aliases —
        # "id" in particular is too generic to rename on every op (a ref node
        # might use "id" to mean symbol_id, not group_id).
        if alias in ("group", "id", "attr", "attribute_name") and op not in (
            "forall", "exists",
        ):
            continue
        node[canonical] = node.pop(alias)

    # Recurse into nested Expr slots and args lists.
    for key in ("arg", "left", "right", "antecedent", "consequent"):
        if key in node:
            _normalize_expr_dict(node[key])
    args = node.get("args")
    if isinstance(args, list):
        for item in args:
            _normalize_expr_dict(item)


# Top-level fields allowed on Phase 2 bench envelopes (used to strip stray keys).
_BENCH_PREMISE_ENVELOPE_FIELDS = frozenset({
    "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
    "premise", "group_instantiations", "ambiguities", "unsupported_fragments",
})
_BENCH_QUESTION_ENVELOPE_FIELDS = frozenset({
    "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
    "question_kind", "matched", "conclusion", "ambiguities", "unsupported_fragments",
})


def _coerce_phase2_envelope(
    raw_dict: dict[str, Any],
    *,
    kind: str,
) -> dict[str, Any]:
    """Deterministic shape repairs for known Phase-2 LLM response quirks.

    Applied before schema validation. Does not call an LLM. Handles:
      1. Answer nested under an invented top-level "result" key (echo-INPUT pattern).
      2. Bare boolean where a premise/conclusion Expr is required.
      3. Stray unrecognized top-level keys (strip rather than reject).
    """
    if not isinstance(raw_dict, dict):
        return raw_dict

    # 1. Lift nested "result" if it looks like the real envelope payload.
    result = raw_dict.get("result")
    if isinstance(result, dict):
        expected = (
            ("premise",) if kind == "premise"
            else ("conclusion", "matched")
        )
        if any(k in result for k in expected) and not any(k in raw_dict for k in expected):
            promoted = dict(result)
            for id_key in (
                "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
            ):
                if id_key in raw_dict and id_key not in promoted:
                    promoted[id_key] = raw_dict[id_key]
            raw_dict = promoted

    # 2. Bare boolean → wrap as Expr bool node under the expected field.
    if kind == "premise":
        if isinstance(raw_dict.get("premise"), bool):
            raw_dict["premise"] = {"op": "bool", "bool_value": raw_dict["premise"]}
        elif "premise" not in raw_dict:
            if isinstance(raw_dict.get("bool_value"), bool) and raw_dict.get("op") == "bool":
                expr = {k: raw_dict.pop(k) for k in list(raw_dict.keys())
                        if k in ("op", "bool_value", "symbol_id", "arg", "args",
                                 "left", "right", "antecedent", "consequent")}
                if expr:
                    raw_dict["premise"] = expr
            elif set(raw_dict.keys()) <= {
                "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
                "value", "answer", "bool", "bool_value",
            }:
                for k in ("value", "answer", "bool", "bool_value"):
                    if isinstance(raw_dict.get(k), bool):
                        raw_dict["premise"] = {"op": "bool", "bool_value": raw_dict.pop(k)}
                        break

    if kind == "question":
        if isinstance(raw_dict.get("conclusion"), bool):
            raw_dict["conclusion"] = {
                "op": "bool", "bool_value": raw_dict["conclusion"],
            }

    # 3. Strip unrecognized top-level keys (narrow: Phase-2 envelopes only).
    allowed = (
        _BENCH_PREMISE_ENVELOPE_FIELDS if kind == "premise"
        else _BENCH_QUESTION_ENVELOPE_FIELDS
    )
    for key in list(raw_dict.keys()):
        if key not in allowed:
            raw_dict.pop(key)

    return raw_dict


# ── Phase 2 CAR-atom path (local models) ────────────────────────────────────
# Motivation: the Expr-authoring machinery just above (_EXPR_OP_ALIASES /
# _EXPR_FIELD_ALIASES / _normalize_expr_dict / _coerce_phase2_envelope) exists
# because Phase 2a/2b ask the model to directly author a full recursive Expr
# tree (op names, arg/left/right/antecedent/consequent nesting) for the
# premise/conclusion. Both build_premise_prompt and build_question_prompt's
# own STAGE 4 already reduce that tree to a fixed, shallow shape in the
# COMMON case (has_groups=False, i.e. no STAGE 4B aggregate tie-in needed):
#   premise:    bool true (no facts) | ref/not (one fact) | and(args) (several)
#   conclusion: bool false (no match) | ref (one candidate) | or(args) (several)
# A local model doesn't need to reproduce the Expr AST's op vocabulary to
# state that shape — it only needs to name WHICH symbol_ids apply, with what
# polarity, exactly the same CAR-atom language (condition label + polarity)
# Phase 1 already uses for the same job. build_premise_atom_prompt /
# build_question_atom_prompt below ask for that flat list instead;
# _compile_premise_atoms / _compile_conclusion_atoms do STAGE 4 deterministically.
# No op-name or field-name mistake is even possible on this path, because the
# model never writes Expr JSON at all.
#
# Scoped to has_groups=False by the call sites in _raw_translate_scenario /
# _raw_encode_question: STAGE 4B's group-aggregate tie-in (an `eq` node
# binding a plain Bool symbol to a forall/exists over a declared group) is a
# genuinely different, low-frequency shape that doesn't reduce to a flat
# signed-literal-or-selection list the same way. Items with groups keep
# using the existing full-Expr prompts/path, for every provider, unchanged.


def _resolve_atom_symbol_id(candidate: str, *, vocab: dict[str, Any]) -> str | None:
    """Match one model-named symbol_id against THIS item's OWN declared
    vocabulary.

    Deliberately does not consult the cross-item learned vocab_ontology
    (_load_vocab_ontology / _match_label_to_concept) used elsewhere in this
    file: that ontology is a label-canonicalization aid for MINTING new
    symbol_ids during Phase 1 formalization, and a guess from it is not
    guaranteed to land on a symbol_id this specific already-compiled module
    actually declares. Phase 2 only ever matches against an EXISTING,
    closed vocabulary (policy_vocabulary(module)), so this only ever looks
    there.

    Tries, in order: exact symbol_id; case-insensitive symbol_id; exact
    (case-insensitive) match against a symbol's declared name or any
    alias; slug match (_slug_label) against symbol_id / name / aliases —
    catches the model writing the *label* instead of the *symbol_id*
    (e.g. "is an employee" for is_an_employee). Returns None — never
    guesses — if nothing matches; the caller treats that exactly like an
    unmatched Phase-1 CAR-atom clause: residual, not a premise/conclusion
    fact.
    """
    candidate = (candidate or "").strip()
    if not candidate:
        return None
    symbols = vocab.get("symbols") or []
    by_id = {s.get("symbol_id"): s for s in symbols if s.get("symbol_id")}
    if candidate in by_id:
        return candidate
    lowered = candidate.lower()
    for sid, sym in by_id.items():
        if sid.lower() == lowered:
            return sid
        if (sym.get("name") or "").strip().lower() == lowered:
            return sid
        if any((alias or "").strip().lower() == lowered for alias in sym.get("aliases") or []):
            return sid
    slug = _slug_label(candidate)
    if slug:
        for sid, sym in by_id.items():
            if _slug_label(sid) == slug or _slug_label(sym.get("name") or "") == slug:
                return sid
            if any(_slug_label(str(alias)) == slug for alias in sym.get("aliases") or []):
                return sid
    return None


def _compile_premise_atoms(
    facts: list[dict[str, Any]],
    *,
    vocab: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Deterministically compile flat CAR-style premise atoms into a premise
    Expr, mirroring build_premise_prompt's own STAGE 4 rule exactly: zero
    matched facts -> bool true; one -> ref/not; several -> and(args).

    Returns (premise Expr dict, dropped) where `dropped` lists the raw
    symbol_id text of atoms that did not resolve against `vocab` (see
    _resolve_atom_symbol_id) — the caller reports these as
    unsupported_fragments rather than silently discarding them, the same
    "if no vocabulary symbol fits, the clause is residual" rule the
    full-Expr prompt states explicitly.
    """
    literals: list[dict[str, Any]] = []
    seen: set[str] = set()
    dropped: list[str] = []
    for fact in facts:
        raw_sid = str(fact.get("symbol_id") or "").strip()
        resolved = _resolve_atom_symbol_id(raw_sid, vocab=vocab)
        if resolved is None:
            if raw_sid:
                dropped.append(raw_sid)
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        node: dict[str, Any] = {"op": "ref", "symbol_id": resolved}
        if fact.get("polarity") == "negative":
            node = {"op": "not", "arg": node}
        literals.append(node)
    if not literals:
        return {"op": "bool", "bool_value": True}, dropped
    if len(literals) == 1:
        return literals[0], dropped
    return {"op": "and", "args": literals}, dropped


def _conclusion_atom_pick(item: Any) -> tuple[str, str] | None:
    """Normalize one matched_outcome_candidates element to (symbol_id, polarity).

    Accepts a plain symbol_id string (positive, the historical shape) or
    {"symbol_id": "...", "polarity": "positive"|"negative"}. polarity
    defaults to positive. Returns None for empty/unusable items.
    """
    if isinstance(item, str):
        sid = item.strip()
        return (sid, "positive") if sid else None
    if isinstance(item, dict):
        sid = str(item.get("symbol_id") or "").strip()
        if not sid:
            return None
        pol = str(item.get("polarity") or "positive").strip().lower()
        if pol not in ("positive", "negative"):
            pol = "positive"
        return sid, pol
    return None


_PERMISSION_QUESTION_RE = re.compile(
    r"\b(can i|may i|could i|am i allowed|am i able|is it ok(?:ay)? to|"
    r"is it allowed|am i permitted)\b",
    re.IGNORECASE,
)


def _question_is_permission(question_text: str) -> bool:
    """True iff the question is a 'can / may / am I allowed' permission ask."""
    return bool(_PERMISSION_QUESTION_RE.search(question_text or ""))


# A "may they refuse X?" question asks for PERMISSION to refuse -- a
# different proposition from "is X not required?" (see the block comment in
# _compile_conclusion_atoms). Detected as a permission-type modal co-occurring
# with a refusal verb, so an unrelated "may ..." question isn't caught.
_REFUSAL_VERB_RE = re.compile(r"\b(refuse|decline|opt out|turn down)\b", re.IGNORECASE)
_PERMISSION_MODAL_RE = re.compile(r"\b(may|can|could|allowed|permitted|entitled)\b", re.IGNORECASE)


def _question_is_refusal(question_text: str) -> bool:
    """True iff the question asks for permission to refuse/decline something,
    as opposed to whether an obligation exists at all."""
    text = question_text or ""
    return bool(_REFUSAL_VERB_RE.search(text) and _PERMISSION_MODAL_RE.search(text))


def _sid_is_must_not(symbol_id: str) -> bool:
    return str(symbol_id or "").lower().startswith("must_not_")


def _wrap_bare_must_not_ref(node: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Wrap a bare ref(must_not_X) as not(ref(...)). Recurses into top-level or.

    Returns (node, changed). Idempotent: not(ref(must_not_X)) is left alone.
    """
    if not isinstance(node, dict):
        return node, False
    op = node.get("op")
    if hasattr(op, "value"):
        op = op.value
    op = str(op or "")
    if op == "ref" and _sid_is_must_not(str(node.get("symbol_id") or "")):
        return {"op": "not", "arg": {"op": "ref", "symbol_id": node["symbol_id"]}}, True
    if op == "or":
        changed = False
        new_args: list[Any] = []
        for arg in node.get("args") or []:
            rewritten, arg_changed = _wrap_bare_must_not_ref(arg)
            new_args.append(rewritten)
            changed = changed or arg_changed
        if changed:
            out = dict(node)
            out["args"] = new_args
            return out, True
        return node, False
    return node, False


def apply_permission_ban_encoding(question_text: str, conclusion: Any) -> Any:
    """Never bare-ref a ban as the answer to 'is it allowed?'.

    If the question is a permission question and ``conclusion`` is a bare
    ``ref(must_not_X)`` (or a top-level OR of those), wrap those refs in
    ``not(...)``. Idempotent. Does not invent symbols, unmatch neighbors,
    or rewrite ``not(ref(may_X))``.
    """
    if not _question_is_permission(question_text) or conclusion is None:
        return conclusion
    if isinstance(conclusion, dict):
        rewritten, changed = _wrap_bare_must_not_ref(conclusion)
        return rewritten if changed else conclusion
    dump = getattr(conclusion, "model_dump", None)
    if not callable(dump):
        return conclusion
    try:
        raw = dump()
    except Exception:
        return conclusion
    if not isinstance(raw, dict):
        return conclusion
    rewritten, changed = _wrap_bare_must_not_ref(raw)
    if not changed:
        return conclusion
    load = getattr(type(conclusion), "model_validate", None)
    if callable(load):
        try:
            return load(rewritten)
        except Exception:
            return conclusion
    return rewritten


# Separator in the `dropped` list returned by _compile_conclusion_atoms for
# entries that are *rejections* ("<sid> ⟂ <reason>") rather than ids that simply
# were not among outcome_candidates. Lets the caller report the right reason.
_CONCLUSION_REJECT_MARK = " ⟂ "


def _compile_conclusion_atoms(
    selected: Any,
    *,
    outcome_candidates: list[str],
    question_kind: str = "",
    question_text: str = "",
) -> tuple[dict[str, Any], bool, list[str]]:
    """Deterministically compile a flat selection of outcome_candidates into
    a conclusion Expr, mirroring build_question_prompt's own STAGE 3 rule:
    none selected -> matched=false + bool false (abstain sentinel, same as
    today — the harness never runs a real entailment check against it);
    one -> ref or not(ref); several -> or(args) of those literals
    (alternative paths to the same asked-about outcome).

    Polarity: a dict item with polarity="negative" compiles to not(ref(id)),
    which is the permission-vs-ban encoding (a "can I X?" question whose
    only sink about X is must_not_X). A bare string stays a positive ref,
    so historical fills keep working. Selections not present in
    `outcome_candidates` are dropped (never invented) and returned as
    `dropped` for the caller to report.

    Permission vs ban (mechanical, not a match judgment): if the question
    is a permission ask (question_kind YES_NO_PERMISSION, or the question
    text itself) and the model selected a bare must_not_* string, rewrite
    that pick to polarity=negative so the compiled conclusion is
    not(ref(must_not_X)) rather than a bare ban asserted as a yes to
    "is it allowed?".
    """
    allowed = list(dict.fromkeys(outcome_candidates))
    literals: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    dropped: list[str] = []
    rejected: list[str] = []
    if isinstance(selected, dict):
        selected = [selected]
    elif not isinstance(selected, list):
        selected = list(selected or ())
    for item in selected:
        parsed = _conclusion_atom_pick(item)
        if parsed is None:
            continue
        sid, pol = parsed
        if sid not in allowed:
            dropped.append(sid)
            continue
        if (
            pol == "positive"
            and _sid_is_must_not(sid)
            and (
                str(question_kind or "").upper() == "YES_NO_PERMISSION"
                or _question_is_permission(question_text)
            )
        ):
            pol = "negative"
        # build_question_atom_prompt forbids polarity=negative on a may_*
        # symbol; that was prompt-only. Enforce it here: not(may_X) is the
        # "is it not permitted" reading, which this deterministic compiler has
        # no mechanism to distinguish from a mis-encoded permission question.
        if pol == "negative" and sid.lower().startswith("may_"):
            rejected.append(f"{sid}{_CONCLUSION_REJECT_MARK}negative polarity on a may_* symbol")
            continue
        # {must_X, negative} compiles to not(ref(must_X)), the direct and
        # sound encoding of "is X not required?" -- allowed. It is NOT a
        # sound encoding of "may they refuse X?": "not obligated to X" and
        # "permitted to refuse X" are different propositions here (no axiom
        # connects them; must_X -> may_X is deliberately not assumed -- see
        # app.dsl.deontic). Reject it specifically for refusal-framed
        # questions rather than blanket-banning must_* negative polarity,
        # which would also break the sound "not required" case.
        if (
            pol == "negative"
            and sid.lower().startswith("must_")
            and not _sid_is_must_not(sid)
            and _question_is_refusal(question_text)
        ):
            rejected.append(
                f"{sid}{_CONCLUSION_REJECT_MARK}negative polarity on a must_* symbol for a "
                "refusal-framed question ('not obligated' is not 'permitted to refuse')"
            )
            continue
        key = (sid, pol)
        if key in seen:
            continue
        seen.add(key)
        node: dict[str, Any] = {"op": "ref", "symbol_id": sid}
        if pol == "negative":
            node = {"op": "not", "arg": node}
        literals.append(node)

    # Same symbol picked with both polarities: or(X, not(X)) is a tautology,
    # i.e. an unconditional VALID -> false "yes" for any premise.
    both = sorted(
        {s for s, p in seen if p == "positive"} & {s for s, p in seen if p == "negative"}
    )
    for sid in both:
        rejected.append(f"{sid}{_CONCLUSION_REJECT_MARK}selected with both polarities")

    if not rejected and literals:
        concl: dict[str, Any] = (
            literals[0] if len(literals) == 1 else {"op": "or", "args": literals}
        )
        # Catch-all beyond the same-symbol case (any selection that reduces to
        # a tautology). Semantic check, not shape matching.
        if _is_tautology_true(concl):
            rejected.append(f"(selection){_CONCLUSION_REJECT_MARK}conclusion is a tautology")
    if rejected:
        # One malformed pick makes the whole selection untrustworthy: fail
        # closed to the abstain sentinel (matched=False) rather than silently
        # keeping a subset (which would change what is being asked).
        return {"op": "bool", "bool_value": False}, False, dropped + rejected
    if not literals:
        return {"op": "bool", "bool_value": False}, False, dropped
    if len(literals) == 1:
        return literals[0], True, dropped
    return {"op": "or", "args": literals}, True, dropped


# Top-level fields allowed on the flat CAR-atom Phase-2 envelopes.
_BENCH_PREMISE_ATOM_FIELDS = frozenset({
    "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
    "facts", "ambiguities", "unsupported_fragments",
})
_BENCH_QUESTION_ATOM_FIELDS = frozenset({
    "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
    "question_kind", "matched_outcome_candidates", "ambiguities", "unsupported_fragments",
})


def _coerce_phase2_atom_envelope(raw_dict: dict[str, Any], *, kind: str) -> dict[str, Any]:
    """_coerce_phase2_envelope's two provider-agnostic repairs (echo-INPUT
    "result" nesting, stray top-level keys), for the flat CAR-atom
    envelopes. Nothing else applies here — there is no Expr tree, bare
    boolean, or field-alias case to repair, because the model never
    authors an Expr on this path at all.
    """
    if not isinstance(raw_dict, dict):
        return raw_dict

    result = raw_dict.get("result")
    if isinstance(result, dict):
        expected = ("facts",) if kind == "premise_atoms" else ("matched_outcome_candidates",)
        if any(k in result for k in expected) and not any(k in raw_dict for k in expected):
            promoted = dict(result)
            for id_key in (
                "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
            ):
                if id_key in raw_dict and id_key not in promoted:
                    promoted[id_key] = raw_dict[id_key]
            raw_dict = promoted

    for uf in raw_dict.get("unsupported_fragments", []) or []:
        if isinstance(uf, dict) and "fragment" in uf and "text" not in uf:
            uf["text"] = uf.pop("fragment")

    allowed = (
        _BENCH_PREMISE_ATOM_FIELDS if kind == "premise_atoms" else _BENCH_QUESTION_ATOM_FIELDS
    )
    for key in list(raw_dict.keys()):
        if key not in allowed:
            raw_dict.pop(key)

    moc = raw_dict.get("matched_outcome_candidates")
    if moc is not None and not isinstance(moc, list):
        raw_dict["matched_outcome_candidates"] = [moc]

    return raw_dict


def build_premise_atom_prompt() -> str:
    """Scenario compiler, CAR-atom path: facts only -> flat list of
    (symbol_id, polarity). No Expr authoring — see the module comment
    above _resolve_atom_symbol_id for why. Same STAGE 1-3 reasoning as
    build_premise_prompt (segment the scenario, classify FACT_EXPLICIT
    clauses, match to policy_vocabulary), stopping before that prompt's
    STAGE 4 (binding facts into an Expr tree) — _compile_premise_atoms does
    STAGE 4 deterministically instead. Only used when this item's
    policy_vocabulary has no groups; build_premise_prompt is still used,
    for every provider, whenever it does.
    """
    return "\n".join([
        "You are a conservative scenario compiler.",
        "Select only explicit scenario facts from INPUT policy_vocabulary.",
        "Do not infer permissions, outcomes, negation, or facts from intent,",
        "relationships, requests, or lexical similarity. Mark all uncertain text",
        "unsupported rather than selecting a symbol.",
        "Return only the required top-level JSON fields: schema_version,",
        "translator_id, policy_model_id, policy_semantic_hash, facts,",
        "ambiguities, unsupported_fragments.",
    ])


def build_question_atom_prompt() -> str:
    """Question compiler, CAR-atom path: question -> flat SELECTION from
    outcome_candidates (a small closed list, unlike the open policy_vocabulary
    the premise side matches against). No Expr authoring — see the module
    comment above _resolve_atom_symbol_id. Same STAGE 1-3 reasoning as
    build_question_prompt, stopping before that prompt's Expr-assembly step;
    _compile_conclusion_atoms builds the ref / not(ref) / or(args) /
    bool-false shape deterministically instead, including the
    permission-vs-ban polarity (polarity=negative -> not(ref(must_not_*))).
    Includes the same synthetic camping MATCH as build_question_prompt so
    the atom shortcut does not silently drop that calibration (the shortcut
    is currently off; isolated frontier packs use the Expr prompt).
    Only used when this item's policy_vocabulary has no groups;
    build_question_prompt is still used, for every provider, whenever it does.
    """
    return "\n".join([
        "You are a question compiler.",
        "Select an outcome candidate when its rule ASSERTS the asked claim —",
        "same action AND the question's speech act (permission vs ban vs",
        "\"is X not required?\" vs \"must X?\" vs \"may they refuse?\").",
        "Shared wording is neither required nor sufficient. A topical neighbor",
        "(same subject, different asserted action or status) is not a match;",
        "select none rather than the closest sink. A more general or more",
        "specific name of the same asserted claim still matches.",
        "Claim-restricting qualifiers in the question (time bound, numeric",
        "rate/amount, unpaid vs paid, only/solely, legal form, means) are part",
        "of the claim: if the sink's symbol/ASSERT/WHEN omits them, select none.",
        "Who the applicant is, and \"in this case\", are scenario conditions.",
        "If no declared candidate is about that action or status, select none",
        "and record the question as unsupported.",
        "When uncertain whether sink ≡ question claim, select none.",
        "Never invent a symbol.",
        "Each matched_outcome_candidates item is a symbol_id string (positive",
        "ref) or {\"symbol_id\": \"<id>\", \"polarity\": \"positive\"|\"negative\"}.",
        "\"Can I / May I / Am I allowed to X?\" is YES_NO_PERMISSION. If the only",
        "declared sink about X is a must_not_X ban of that same action, select",
        "{\"symbol_id\": \"must_not_X\", \"polarity\": \"negative\"} -- the compiler",
        "emits not(ref(must_not_X)). Do not select the ban as a bare string (that",
        "asserts the ban). If a may_X of the same action exists, select that",
        "string instead. A ban of a different action is not a match. Never select",
        "polarity=negative on a may_* symbol. polarity=negative on a must_*",
        "(not a must_not_*) symbol is allowed ONLY when the question itself asks",
        "whether the obligation holds or not (\"is X required?\", \"is X still",
        "mandatory?\") -- there {must_X, polarity=negative} is the direct",
        "encoding of the asked proposition. It is NOT allowed as a stand-in for",
        "a permission/refusal question: \"not obligated to X\" and \"permitted to",
        "refuse X\" are different propositions here, and no axiom connects them",
        "(must_X -> may_X is deliberately not assumed).",
        "Match YES means \"this sink is about the asked action\" (a ban of X",
        "counts). Solver YES means \"the asked permission holds\".",
        "Do not invert via a different speech act:",
        "  \"Is X not required?\" — do not select must_X as a positive ref;",
        "    encode {must_X, polarity=negative} only if the rule names the",
        "    exemption condition, else select none.",
        "  \"May they refuse Z?\" — do not select must_Z as a positive ref, and",
        "    do not select {must_Z, polarity=negative} either (that encodes",
        "    \"not obligated\", not \"permitted to refuse\"). Select may_refuse_Z",
        "    only if that exact sink exists; else select none.",
        "  \"Is only one Y OK?\" — do not select must_two_Y as a positive ref.",
        "Synthetic (not from any real policy -- polarity, not a template):",
        '  QUESTION: "Can I camp on the ridge after dark?"',
        "  outcome_candidates includes must_not_camp_after_dark (no may_camp_*),",
        "    governed by: WHEN after_dark ASSERT must_not_camp_after_dark",
        "  MATCH: the asked action is camping after dark; the only sink about",
        "  that action is the ban. Select {\"symbol_id\":",
        '  "must_not_camp_after_dark", "polarity": "negative"}.',
        '  QUESTION: "Can I claim benefit B for goods with no payment?"',
        "  sink may_claim_benefit_b — NO MATCH (qualifier dropped).",
        "Return only the required top-level JSON fields: schema_version,",
        "translator_id, policy_model_id, policy_semantic_hash, question_kind,",
        "matched_outcome_candidates, ambiguities, unsupported_fragments.",
    ])


def build_phase2_atom_repair_prompt(*, kind: str) -> str:
    """Repair prompt for the flat CAR-atom Phase-2 envelopes — mirrors
    build_phase2_repair_prompt's structure/rules, adapted to the flat shape
    (no Expr field to describe)."""
    if kind == "premise_atoms":
        role = "scenario compiler"
        target = "premise fact-list envelope"
        shape = (
            '{"schema_version","translator_id","policy_model_id",'
            '"policy_semantic_hash","facts","ambiguities","unsupported_fragments"}'
        )
        field_hint = "facts"
    else:
        role = "question compiler"
        target = "outcome-selection envelope"
        shape = (
            '{"schema_version","translator_id","policy_model_id",'
            '"policy_semantic_hash","question_kind","matched_outcome_candidates",'
            '"ambiguities","unsupported_fragments"}'
        )
        field_hint = "matched_outcome_candidates"

    return "\n".join([
        f"You are a {role} repairer. You receive:",
        "  1. original_text — the source scenario or question paragraph",
        f"  2. candidate_envelope — an invalid {target} JSON from a prior attempt",
        "  3. validation_error — why the candidate failed schema validation",
        "",
        f"Return a corrected {target} that satisfies the schema.",
        "",
        "Rules:",
        "  • Copy translator_id, policy_model_id, policy_semantic_hash from the",
        "    candidate (or from INPUT identity fields) when present.",
        f"  • Put {field_hint} at the TOP LEVEL — do not nest under \"result\"",
        "    or any other key.",
        "  • Do not echo INPUT fields back into the response.",
        "  • Do not write an \"op\"/Expr tree anywhere — this envelope is flat.",
        f"  • Emit exactly: {shape}",
        "  • Return ONLY the JSON object — no prose, no markdown.",
        "",
        "INPUT is a JSON object with keys original_text, candidate_envelope,",
        "and validation_error.",
    ])


# ── Deterministic CAR atom-list coercion ───────────────────────────────────
# Mirrors _coerce_phase2_envelope's role for Phase 2, for AtomListEnvelope /
# CAR (condition/action/relation) atoms -- see build_atom_list_repair_prompt's
# docstring for the failure-mode data this is built from (two live runs,
# 19/19 and 27/27 atom-list calls, all failing schema validation the SAME
# way: the model flattens condition/action fields onto the atom's top
# level instead of nesting them). That prompt already documents four
# specific wrong-vs-right shapes; everything below fixes those same four
# shapes deterministically, for free, before ever spending a second LLM
# call on it. Applied before schema validation at every AtomListEnvelope
# call site; a repair LLM call is the fallback for whatever coerce can't
# make sense of, not the first resort.

_ATOM_KIND_VALUES = frozenset({"condition", "action", "procedure", "mixed"})
_ATOM_POLARITY_VALUES = frozenset({"positive", "negative"})
_ATOM_MODALITY_VALUES = frozenset({"may", "must", "must_not"})
_ATOM_RELATION_VALUES = frozenset({
    "necessary", "enables", "prohibits", "alternative", "exception", "obligation",
})
# Keys that identify a dict as "atom-shaped" even when everything is flattened
# onto the top level (MISTAKE 1) -- used to decide a bare dict is a single
# atom rather than an unrelated/unrecognizable response.
_ATOM_SHAPE_HINT_FIELDS = frozenset(
    {"kind", "condition", "action", "relation", "unsupported", "label", "polarity", "modality", "type"}
)


def _group_is_valid(group: Any) -> bool:
    """True iff `group` matches AtomGroup's actual (role_label,
    attribute_label) shape. Anything else -- e.g. the observed live
    invention {"roles": ["you", "deceased"], "quantifier": "both"} -- is
    NOT a group we can safely repair: there's no reliable mapping from a
    role LIST plus a quantifier keyword to the single role_label/
    attribute_label pair the schema wants, so guessing one risks
    fabricating content, not just reformatting it."""
    return (
        isinstance(group, dict)
        and isinstance(group.get("role_label"), str) and bool(group["role_label"].strip())
        and isinstance(group.get("attribute_label"), str) and bool(group["attribute_label"].strip())
    )


def _coerce_atom_condition(raw: Any) -> dict[str, Any] | None:
    """Coerce a candidate condition sub-object. None (not a dict, or no
    usable label) means "nothing salvageable" -- caller drops it."""
    if not isinstance(raw, dict):
        return None
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        return None
    out: dict[str, Any] = {"label": label}
    # MISTAKE 2: null instead of omitted for a field with a schema default --
    # both AtomCondition.polarity and AtomAction.modality below default to a
    # real value if the key is left out entirely, so a null (which neither
    # accepts) is dropped rather than passed through to fail validation.
    polarity = raw.get("polarity")
    if polarity in _ATOM_POLARITY_VALUES:
        out["polarity"] = polarity
    group = raw.get("group")
    if _group_is_valid(group):
        out["group"] = {"role_label": group["role_label"], "attribute_label": group["attribute_label"]}
    return out


def _coerce_atom_action(raw: Any) -> dict[str, Any] | None:
    """Coerce a candidate action sub-object. See _coerce_atom_condition."""
    if not isinstance(raw, dict):
        return None
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        return None
    out: dict[str, Any] = {"label": label}
    modality = raw.get("modality")
    if modality in _ATOM_MODALITY_VALUES:
        out["modality"] = modality
    group = raw.get("group")
    if _group_is_valid(group):
        out["group"] = {"role_label": group["role_label"], "attribute_label": group["attribute_label"]}
    return out


def _coerce_atom_unsupported(raw: Any) -> dict[str, Any] | None:
    """Coerce a candidate unsupported sub-object.

    Handles the same "fragment"->"text" quirk _normalize_raw already
    patches for PolicyUnitEnvelope's unsupported_fragments (MISTAKE 3's
    sibling), plus MISTAKE 3 itself: reason arriving as a non-string
    (observed: a bare bool).
    """
    if not isinstance(raw, dict):
        return None
    text = raw.get("text")
    if not isinstance(text, str) or not text.strip():
        text = raw.get("fragment") if isinstance(raw.get("fragment"), str) else None
    if not isinstance(text, str) or not text.strip():
        return None
    reason = raw.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        reason = "unsupported"
    return {"text": text, "reason": reason}


def _describe_atom_for_unsupported(raw: dict[str, Any]) -> str:
    """Best-effort human-readable text for an unsupported placeholder atom,
    built from whatever condition/action labels are present on the raw
    atom -- so a malformed-relation atom's unsupported_fragment entry still
    says what clause it was, not just that something went wrong."""
    parts: list[str] = []
    condition = raw.get("condition")
    if isinstance(condition, dict) and isinstance(condition.get("label"), str):
        parts.append(condition["label"])
    action = raw.get("action")
    if isinstance(action, dict) and isinstance(action.get("label"), str):
        parts.append(action["label"])
    if not parts and isinstance(raw.get("label"), str):
        parts.append(raw["label"])
    return " / ".join(p.strip() for p in parts if p.strip()) or "unlabeled clause"


def _coerce_atom_dict(raw: Any) -> dict[str, Any] | None:
    """Reshape one candidate atom into AtomEnvelope's nested {kind,
    condition, action, relation, unsupported} shape.

    Handles MISTAKE 1 (build_atom_list_repair_prompt): a condition's or
    action's own fields (label, polarity/modality, plus a stray "type":
    "condition"/"action" discriminator) sitting directly on the atom
    instead of nested under "condition"/"action". Also strips every other
    unrecognized key anywhere in the atom or its sub-objects (MISTAKE 4 --
    symbol_id, expr, verb, or any other invented field: an atom must never
    carry Rule/Expr content, per AtomEnvelope's own docstring).

    Returns None when there's nothing salvageable at all (not a dict, or a
    dict with no label/condition/action/unsupported content) -- caller
    drops that atom rather than emitting a hollow placeholder.
    """
    if not isinstance(raw, dict):
        return None

    condition_raw = raw.get("condition")
    action_raw = raw.get("action")
    if not isinstance(action_raw, dict) and isinstance(raw.get("consequent"), dict):
        # "consequent" sometimes shows up as an alternate name for "action":
        #   {"label": "mental disability present", "relation": "necessary",
        #    "consequent": {"label": "child put at risk", ...}}
        # Without this, "consequent" is just an unrecognized key that gets
        # silently dropped -- the action content isn't malformed, it's
        # sitting under a synonym this atom never looked for, so the whole
        # atom fell back to condition-only with its relation orphaned and
        # the actual consequent content gone entirely.
        action_raw = raw.get("consequent")
    label = raw.get("label")
    atom_type = raw.get("type")
    has_flattened_label = isinstance(label, str) and bool(label.strip())

    if not isinstance(condition_raw, dict) and not isinstance(action_raw, dict):
        # Fully flattened: label/polarity/modality/type live at top level
        # with NEITHER side nested. A stray "type" discriminator settles
        # which one it is; failing that, presence of "modality"
        # (action-only field) vs "polarity" (condition-only field) does.
        if has_flattened_label:
            wants_action = atom_type == "action" or "modality" in raw
            wants_condition = atom_type == "condition" or "polarity" in raw
            if wants_action and not wants_condition:
                action_raw = raw
            elif wants_condition and not wants_action:
                condition_raw = raw
            elif atom_type == "action":
                action_raw = raw
            else:
                condition_raw = raw
    elif not isinstance(condition_raw, dict) and isinstance(action_raw, dict):
        # Partially flattened: action is already nested, but the
        # CONDITION's own fields (label, polarity) sit on the atom's top
        # level instead of nested alongside it:
        #   {"label": "on benefits or low income", "polarity": "positive",
        #    "relation": "necessary",
        #    "action": {"label": "get help with court fees", "modality": "may"}}
        # Without this, the flattened condition was silently dropped and
        # the compiled rule became an unconditional grant (
        # `TRUE IMPLIES may_get_help_with_court_fees` instead of
        # `on_benefits_or_low_income IMPLIES may_get_help_with_court_fees`)
        # -- exactly the kind of silent, plausible-looking wrongness this
        # whole coercion layer exists to avoid, not just a lost atom.
        if has_flattened_label and atom_type != "action" and "modality" not in raw:
            condition_raw = raw
    elif not isinstance(action_raw, dict) and isinstance(condition_raw, dict):
        # Symmetric case: condition already nested, action's own fields
        # (label, modality) flattened alongside it.
        if has_flattened_label and atom_type != "condition" and "polarity" not in raw:
            action_raw = raw

    # A "group" that's PRESENT but not a valid AtomGroup shape (role_label
    # + attribute_label) is a different kind of mistake than a missing
    # group -- see _group_is_valid's docstring for why there's no safe
    # reshaping for it (observed shape: {"roles": ["you", "deceased"],
    # "quantifier": "both"} instead of {"role_label": ..., "attribute_label":
    # ...} -- a genuinely different structure, not a renaming). Silently
    # dropping it and keeping the bare label would lose the multi-actor
    # quantification the group exists to capture (e.g. "you AND the
    # deceased jointly", not just "you"), which is exactly the kind of
    # silent, load-bearing content loss this whole coercion layer exists
    # to avoid -- so, like a malformed/orphaned relation, this atom is
    # surfaced as unsupported instead of silently losing the group or
    # (the pre-fix behavior) passing the bad group through unexamined and
    # failing AtomListEnvelope validation for the whole list.
    #
    # bool(...) here, NOT "is not None" -- a FALSY group (observed:
    # "group": false) is
    # the model's own way of saying "no group", same as omitting the key
    # entirely, not an attempted-but-malformed value. Treating it as
    # malformed would throw away perfectly good condition/action content
    # over a benign false-instead-of-omitted quirk.
    condition_group_bad = (
        isinstance(condition_raw, dict) and bool(condition_raw.get("group"))
        and not _group_is_valid(condition_raw.get("group"))
    )
    action_group_bad = (
        isinstance(action_raw, dict) and bool(action_raw.get("group"))
        and not _group_is_valid(action_raw.get("group"))
    )
    if condition_group_bad or action_group_bad:
        bad_group = condition_raw.get("group") if condition_group_bad else action_raw.get("group")
        return {
            "kind": "procedure",
            "condition": None,
            "action": None,
            "relation": None,
            "unsupported": {
                "text": _describe_atom_for_unsupported(raw),
                "reason": f"group field present but not a valid role_label/attribute_label shape: {bad_group!r}"[:500],
            },
        }

    # "relation" sometimes arrives as a sub-object (e.g. {"verb": ...,
    # "action_label": ...}) instead of the plain string literal the schema
    # wants, or as a valid string with the condition it's supposed to
    # relate to missing entirely. Whether either is safe to just
    # drop/ignore depends on what was actually said:
    #   - relation absent / explicit null: a genuine, common, and CORRECT
    #     signal for plain sufficiency -- see relation_expr's own
    #     "enables / obligation / None -- sufficiency only" comment. Fine
    #     to treat as None.
    #   - relation present but unparseable, OR present-and-valid but the
    #     condition it relates to is missing: the model WAS asserting a
    #     relationship between a condition and this action, and
    #     compose_envelope_from_atoms only calls relation_expr when BOTH
    #     condition and action are present -- with no condition, it
    #     silently falls back to an UNCONDITIONAL `TRUE IMPLIES action`,
    #     discarding the relation entirely (observed: the model tried to
    #     express the condition via an invented, non-schema "if": [...]
    #     cross-reference to an earlier atom instead of nesting it in
    #     THIS atom -- "ask court's permission to apply" with
    #     relation="necessary" and no condition compiled to an
    #     unconditional "must ask court's permission", not the
    #     conditional obligation the source text describes). And when a
    #     condition IS present but the relation value itself is
    #     unparseable, relation_expr compiles "prohibits"/"exception"
    #     with a NEGATED antecedent or consequent and "necessary" as a
    #     two-way implication -- all materially different from, and in
    #     the negated cases literally the LOGICAL OPPOSITE of, the
    #     plain-sufficiency rule silently defaulting to None would
    #     produce (same condition/action, relation
    #     "prohibits" vs None compile to `not X` vs `X` as the
    #     consequent). Either way we can't tell what was meant, so we
    #     don't guess -- and we don't drop it silently either, since both
    #     cases risk compiling a rule that looks perfectly well-formed
    #     but isn't what the source text said. Surface it as unsupported
    #     (routed to unsupported_fragments by compose_envelope_from_atoms,
    #     since condition/action are both cleared) so it's reviewed
    #     instead of silently miscompiled.
    relation_raw = raw.get("relation")
    relation_malformed = relation_raw is not None and (
        not isinstance(relation_raw, str) or relation_raw not in _ATOM_RELATION_VALUES
    )
    condition = _coerce_atom_condition(condition_raw) if condition_raw is not None else None
    action = _coerce_atom_action(action_raw) if action_raw is not None else None
    relation_orphaned = (
        not relation_malformed and relation_raw is not None
        and condition is None and action is not None
    )
    if relation_malformed or relation_orphaned:
        reason = (
            f"relation field present but not a recognized value: {relation_raw!r}"
            if relation_malformed
            else f"relation {relation_raw!r} set but no condition present to attach it to"
        )
        return {
            "kind": "procedure",
            "condition": None,
            "action": None,
            "relation": None,
            "unsupported": {
                "text": _describe_atom_for_unsupported(raw),
                "reason": reason[:500],
            },
        }
    relation = relation_raw if isinstance(relation_raw, str) else None

    # unsupported flattening: the same disease as the condition/action
    # flattening above, but for procedure/unsupported atoms -- observed:
    #   {"kind": "procedure", "unsupported": true, "text": "Fill in..."}
    # instead of the nested {"unsupported": {"text": "...", "reason":
    # "..."}}. Detect a non-dict TRUTHY "unsupported" marker (observed:
    # bare `true`) with "text"/"fragment" sitting as a sibling key on the
    # atom, and reassemble the nested shape those were meant to form.
    unsupported_raw = raw.get("unsupported")
    if not isinstance(unsupported_raw, dict) and unsupported_raw:
        flattened_text = raw.get("text") if isinstance(raw.get("text"), str) else raw.get("fragment")
        flattened_reason = raw.get("reason")
        if not isinstance(flattened_reason, str) and isinstance(unsupported_raw, str):
            # A bare unsupported STRING (rather than `true`) doubles as a
            # reason if nothing more specific is given.
            flattened_reason = unsupported_raw
        if isinstance(flattened_text, str) and flattened_text.strip():
            unsupported_raw = {"text": flattened_text, "reason": flattened_reason}
    unsupported = _coerce_atom_unsupported(unsupported_raw)

    kind = raw.get("kind")
    if kind not in _ATOM_KIND_VALUES:
        if condition is not None and action is not None:
            kind = "mixed"
        elif action is not None:
            kind = "action"
        elif condition is not None:
            kind = "condition"
        elif unsupported is not None:
            kind = "procedure"
        else:
            return None

    if condition is None and action is None and unsupported is None:
        return None

    return {
        "kind": kind,
        "condition": condition,
        "action": action,
        "relation": relation,
        "unsupported": unsupported,
    }


def _coerce_atom_list_envelope(raw: Any) -> Any:
    """Deterministic shape repairs for known AtomListEnvelope quirks.

    Handles:
      1. A bare JSON list instead of {"atoms": [...]}.
      2. A single bare atom (flattened or not) instead of a one-element list.
      3. Per-atom MISTAKE 1-4 shape quirks, via _coerce_atom_dict.

    Returns the input UNCHANGED (not a fabricated {"atoms": []}) when the
    top level isn't recognizable as an atom or a list of atoms at all --
    e.g. an unrelated dict -- OR when a recognized, non-empty atoms list
    coerces down to nothing (every candidate atom was individually
    unsalvageable). Both cases still fail schema validation normally (and
    can still reach the repair LLM call) instead of silently reporting zero
    atoms extracted, which would look identical to a span that legitimately
    contained none.
    """
    if isinstance(raw, list):
        raw = {"atoms": raw}
    if not isinstance(raw, dict):
        return raw

    gemma_lists = _coerce_gemma_condition_action_lists(raw)
    if gemma_lists is not None:
        raw = gemma_lists

    atoms = raw.get("atoms")
    if atoms is None and _ATOM_SHAPE_HINT_FIELDS.intersection(raw):
        atoms = [raw]  # whole response is one atom, not a list of them
    if not isinstance(atoms, list):
        return raw

    coerced = [_coerce_atom_dict(atom) for atom in atoms]
    kept = [atom for atom in coerced if atom is not None]
    if atoms and not kept:
        # Every candidate atom was unsalvageable -- report this as an
        # unrecognized shape (falls through to normal validation failure,
        # and from there to the repair path) rather than a spuriously-valid
        # empty envelope, which would look identical to a span that
        # legitimately contained zero atoms.
        return raw
    return {"atoms": kept}


def _partial_validate_atoms(
    coerced: Any, atom_schema: type, validation_error: type[BaseException]
) -> tuple[list[Any], int]:
    """Validate each atom in coerced["atoms"] INDIVIDUALLY against
    atom_schema, keeping only the ones that pass -- the fallback tier
    below _coerce_atom_list_envelope's reshaping, for when the whole-list
    AtomListEnvelope.model_validate(coerced) call still fails.

    That whole-list call validates `atoms: list[AtomEnvelope]` as one
    unit: if even a single reshaped atom has a validation problem
    _coerce_atom_dict's heuristics don't specifically know how to fix
    (e.g. a condition's `group` sub-object with the wrong shape --
    reported as atoms.4.condition.group by pydantic), that ONE atom fails
    the whole list, discarding every other -- correct -- atom along with
    it. Validating here per-atom means pydantic's own per-atom error is
    exactly what decides that atom's fate, so a problem specific to one
    atom can only ever cost that one atom.

    Returns (kept_atom_instances, dropped_count). Takes atom_schema /
    validation_error as parameters rather than importing AtomEnvelope /
    pydantic.ValidationError itself, so this stays as dependency-free at
    import time as every other coercion helper in this file -- the two
    call sites already have both deferred-imported when they need this.
    """
    if not isinstance(coerced, dict) or not isinstance(coerced.get("atoms"), list):
        return [], 0
    kept: list[Any] = []
    dropped = 0
    for item in coerced["atoms"]:
        try:
            kept.append(atom_schema.model_validate(item))
        except validation_error:
            dropped += 1
    return kept, dropped


def _filter_vocabulary_for_text(
    vocab: dict[str, Any],
    text: str,
    *,
    always_keep_groups: bool = True,
) -> dict[str, Any]:
    """Drop vocabulary symbols that share no content tokens with `text`.

    Reuses the Phase-2b lexical-overlap heuristic (_label_tokens /
    _symbol_tokens / _expand_question_tokens) so we don't invent a second
    relevance measure. Always keeps groups (small, needed for STAGE 4B).
    If filtering would remove *everything*, return the original vocab
    unchanged so the model still has something to work with.

    Not called at all for scenario encoding (_raw_translate_scenario uses
    the unfiltered vocab directly -- token-overlap filtering has a real
    blind spot for antonym-shaped implicit facts, which can share no tokens
    with a corresponding negated symbol. Scenario vocabularies are normally
    small enough that skipping filtering there does not increase prompt size
    materially).
    Not currently called for question encoding either -- both phases now
    use the unfiltered vocabulary/candidate set directly, for the same
    reason _cap_outcome_candidate_rules stopped pruning candidates: any
    pre-filtering heuristic can delete the correct symbol before the model
    sees it, an unobservable false negative. Kept as a standalone,
    independently testable function (and still directly unit-tested) in
    case a future caller wants an explicit, opt-in relevance filter --
    just not wired into the default pipeline.
    """
    if not text or not vocab:
        return vocab
    q_toks = _expand_question_tokens(text)
    if not q_toks:
        return vocab

    symbols = list(vocab.get("symbols") or [])
    kept_symbols = []
    for sym in symbols:
        sid = sym.get("symbol_id") or ""
        name = sym.get("name") or ""
        desc = sym.get("description") or ""
        stoks = _symbol_tokens(sid, name) | _label_tokens(desc)
        for alias in sym.get("aliases") or []:
            stoks |= _label_tokens(str(alias))
        if q_toks & stoks:
            kept_symbols.append(sym)

    if not kept_symbols and symbols:
        return vocab

    out = dict(vocab)
    out["symbols"] = kept_symbols
    if not always_keep_groups:
        out["groups"] = list(vocab.get("groups") or [])
    return out


def _wrap_non_dict_phase2_response(raw: Any) -> dict[str, Any]:
    """Wrap a non-dict Phase-2 response so it still flows into the normal
    validate/repair path instead of aborting unrepaired.

    Observed shape: the whole response is a bare `true`/
    `false` (or some other non-object JSON value) rather than an envelope
    object. Wrapping it as `{"_raw_value": raw}` guarantees the subsequent
    `_BenchPremiseEnvelope`/`_BenchQuestionEnvelope` validation fails with a
    clear "field required" style error (since none of the required fields
    are present) and falls into the existing repair-pass except block --
    with the actual raw value still visible to the repair prompt under
    "_raw_value", rather than silently discarded. "_raw_value" is never a
    real envelope field, so `_coerce_phase2_envelope`'s stray-key stripping
    would otherwise just delete it -- callers should NOT run it through
    `_coerce_phase2_envelope` before validation for that reason (see call
    sites: the dict branch normalizes/coerces, the non-dict branch here
    does not).
    """
    return {"_raw_value": raw}


def _cap_outcome_candidate_rules(
    rules_by_candidate: dict[str, list[str]],
    *,
    max_candidates: int = 24,
    question_text: str = "",
) -> dict[str, list[str]]:
    """Return the complete candidate context without semantic pruning.

    Always a no-op pass-through of `rules_by_candidate`, unchanged --
    `max_candidates` and `question_text` are accepted only so existing
    callers/imports don't break, and are not read.

    History: `infer_outcome_symbols` returns candidates in module
    declaration order, which has no relationship to relevance for the
    current question -- for a large module (tens of symbols) a blind
    positional truncation could just as easily drop the one candidate
    that actually matters as keep it. A lexical-overlap ranking (prefer
    candidates whose symbol_id or rendered rule text shares a token with
    the question, positional order as filler) was tried as a fix, but
    candidate filtering is itself a question-answering decision: any
    pre-filtering heuristic -- ranked or purely positional -- can delete
    the correct candidate before the question compiler ever sees it,
    which creates unobservable false negatives and benchmark-specific
    selection bias. Prompt-size pressure is not a justification for
    changing the candidate set: callers must abstain or use a separately
    evaluated retrieval component instead.
    """
    return rules_by_candidate


def build_phase2_repair_prompt(*, kind: str) -> str:
    """Shared Phase-2 repair prompt for premise (2a) or question (2b) envelopes."""
    if kind == "premise":
        role = "scenario compiler"
        target = "premise Expr envelope"
        shape = (
            '{"schema_version","translator_id","policy_model_id",'
            '"policy_semantic_hash","premise","group_instantiations",'
            '"ambiguities","unsupported_fragments"}'
        )
        field_hint = "premise"
    else:
        role = "question compiler"
        target = "conclusion Expr envelope"
        shape = (
            '{"schema_version","translator_id","policy_model_id",'
            '"policy_semantic_hash","question_kind","matched","conclusion",'
            '"ambiguities","unsupported_fragments"}'
        )
        field_hint = "conclusion / matched"

    return "\n".join([
        f"You are a {role} repairer. You receive:",
        "  1. original_text — the source scenario or question paragraph",
        f"  2. candidate_envelope — an invalid {target} JSON from a prior attempt",
        "  3. validation_error — why the candidate failed schema validation",
        "",
        f"Return a corrected {target} that satisfies the schema.",
        "",
        "Rules:",
        "  • Copy translator_id, policy_model_id, policy_semantic_hash from the",
        "    candidate (or from INPUT identity fields) when present.",
        f"  • Put {field_hint} at the TOP LEVEL — do not nest under \"result\"",
        "    or any other key.",
        "  • Do not echo INPUT fields (scenario/question/policy_vocabulary/…)",
        "    back into the response.",
        "  • Do not return a PolicyModule shape (declarations / formula / rules).",
        f"  • Emit exactly: {shape}",
        "  • Return ONLY the JSON object — no prose, no markdown.",
        "",
        "INPUT is a JSON object with keys original_text, candidate_envelope,",
        "and validation_error.",
    ])


# Allowed top-level fields on formalize IR objects (ast.Rule / decls / fragments).
# Models often add description/notes/comment; extra="forbid" rejects them.
_RULE_FIELDS = frozenset({
    "rule_id", "name", "guard", "exceptions", "assertion",
    "provenance", "review_status", "author",
})
_SYMBOL_DECL_FIELDS = frozenset({
    "kind", "symbol_id", "name", "sort", "description", "bounds",
    "aliases", "provenance", "status",
})
_ENUM_DECL_FIELDS = frozenset({
    "kind", "enum_id", "name", "members", "provenance",
})
_GROUP_DECL_FIELDS = frozenset({
    "kind", "group_id", "name", "attributes", "description", "provenance", "status",
})
_UNSUPPORTED_FIELDS = frozenset({"text", "reason", "provenance"})
_AMBIGUITY_FIELDS = frozenset({
    "ambiguity_id", "message", "blocking", "provenance",
})


def _strip_unknown(obj: dict[str, Any], allowed: frozenset[str]) -> None:
    for key in list(obj.keys()):
        if key not in allowed:
            obj.pop(key)


def _bare_unsupported_fragment_shape(raw_dict: dict[str, Any]) -> dict[str, str] | None:
    """Detect a response that's just {"text"/"fragment": ..., "reason": ...}
    at the top level instead of a full envelope.

    When the scenario compiler can't map
    anything in the text to the policy vocabulary, it sometimes reports why
    in exactly the shape Phase 1's own unsupported_fragments entries use
    (this is already tolerated *inside* unsupported_fragments via the
    "fragment"->"text" patch in _normalize_raw -- this is the same model
    quirk surfacing at the top level instead of nested).

    IMPORTANT: this is diagnostic-only. It exists to turn a confusing wall
    of 7 unrelated "field required" Pydantic errors into one clear message
    -- it must NOT be used to synthesize a placeholder envelope that
    proceeds to verification. _BenchPremiseEnvelope has no "matched"/
    abstain flag; premise_envelope.premise is taken as-is straight into
    the Z3 entailment check with no guard. A placeholder bool_value=False
    premise would make "Rules ∧ FALSE ⊨ Conclusion" vacuously entailed for
    *any* conclusion -- a new, systematic false-positive class, which is
    exactly what this whole round of fixes has been about closing. The
    caller still aborts the item exactly as before; only the error message
    changes.

    Returns {"text": ..., "reason": ...} when the shape matches, else None.
    """
    text = raw_dict.get("text") or raw_dict.get("fragment")
    if not isinstance(text, str) or not text.strip():
        return None
    other_keys = set(raw_dict) - {"text", "fragment", "reason"}
    if other_keys:
        return None
    return {"text": text, "reason": raw_dict.get("reason", "") or ""}


def _normalize_raw(raw: dict[str, Any], fallback_text: str = "") -> dict[str, Any]:
    """Patch known model quirks in-place before Pydantic validation.

    - unsupported_fragments: model sometimes uses "fragment" instead of "text"
    - claims: model sometimes omits the required "source_text" field
    - Expr nodes: model sometimes uses expr/operand/inner/lhs/rhs instead of arg/left/right
    - rules/decls: model sometimes adds description/notes (not in AST)
    """
    for uf in raw.get("unsupported_fragments", []):
        if not isinstance(uf, dict):
            continue
        if "fragment" in uf and "text" not in uf:
            uf["text"] = uf.pop("fragment")
        _strip_unknown(uf, _UNSUPPORTED_FIELDS)

    for amb in raw.get("ambiguities", []):
        if isinstance(amb, dict):
            _strip_unknown(amb, _AMBIGUITY_FIELDS)

    for claim in raw.get("claims", []):
        if "source_text" not in claim or not claim["source_text"]:
            claim["source_text"] = fallback_text
        _normalize_expr_dict(claim.get("premise"))
        _normalize_expr_dict(claim.get("conclusion"))

    for decl in raw.get("declarations", []):
        if not isinstance(decl, dict):
            continue
        kind = decl.get("kind")
        if kind == "symbol":
            _strip_unknown(decl, _SYMBOL_DECL_FIELDS)
        elif kind == "enum":
            _strip_unknown(decl, _ENUM_DECL_FIELDS)
        elif kind == "group":
            if "id" in decl and "group_id" not in decl:
                decl["group_id"] = decl.pop("id")
            if "roles" in decl and "attributes" not in decl:
                decl["attributes"] = decl.pop("roles")
            if "members" in decl and "attributes" not in decl:
                decl["attributes"] = decl.pop("members")
            if "attribute" in decl and "attributes" not in decl:
                # model gave a single attribute instead of the attributes list
                val = decl.pop("attribute")
                decl["attributes"] = [val] if isinstance(val, str) else val
            _strip_unknown(decl, _GROUP_DECL_FIELDS)

    # Formalize envelope: walk every Expr under rules; drop unknown rule keys.
    for rule in raw.get("rules", []):
        if not isinstance(rule, dict):
            continue
        _strip_unknown(rule, _RULE_FIELDS)
        _normalize_expr_dict(rule.get("guard"))
        _normalize_expr_dict(rule.get("assertion"))
        for exc in rule.get("exceptions") or []:
            _normalize_expr_dict(exc)

    # Scenario envelopes: group_instantiations (scenario-specific group
    # membership — established by Phase 2a, never by policy formalization).
    for gi in raw.get("group_instantiations", []):
        if not isinstance(gi, dict):
            continue
        if "id" in gi and "group_id" not in gi:
            gi["group_id"] = gi.pop("id")
        if "group" in gi and "group_id" not in gi:
            gi["group_id"] = gi.pop("group")
        for member in gi.get("members", []) or []:
            if not isinstance(member, dict):
                continue
            if "id" in member and "member_id" not in member:
                member["member_id"] = member.pop("id")
            if "name" in member and "member_id" not in member:
                member["member_id"] = member.pop("name")
            # note → text (optional GroupMember annotation)
            if "note" in member and "text" not in member:
                member["text"] = member.pop("note")
            values = member.get("values")
            if isinstance(values, dict):
                # model gave {"attr": true, ...} instead of [["attr", true], ...]
                member["values"] = [[k, v] for k, v in values.items()]
            elif "attributes" in member and "values" not in member:
                attrs = member.pop("attributes")
                if isinstance(attrs, dict):
                    member["values"] = [[k, v] for k, v in attrs.items()]

    # Translate envelopes: premise and/or conclusion Expr roots.
    if "premise" in raw:
        _normalize_expr_dict(raw["premise"])
    if "conclusion" in raw:
        _normalize_expr_dict(raw["conclusion"])

    return raw


# ── outcome-symbol inference (structural, no LLM) ───────────────────────────────
#
# A rule's guard/exceptions/antecedent are inputs; its consequent is an output.
# Because these are distinct, typed fields on the Expr AST — not just positions
# in a free-form logic string — the "thing this policy governs" can be found by
# graph analysis alone: collect every symbol ever used as an output, drop any
# that are *also* used as an input somewhere, and what's left are sinks.

def _collect_symbol_ids(expr: Any) -> set[str]:
    """Recursively collect every symbol_id referenced anywhere in an Expr tree.

    NOTE: this deliberately does NOT look at forall/exists group_id/attribute.
    A rule's guard/exceptions/assertion can never legally contain forall/exists
    — typecheck.py's _reject_group_refs() rejects that at validate_module()
    time, because a rule is compiled once and reused across many claims while
    a group's membership is only known per-claim. So there is no such thing as
    a "group sink" to discover here: quantifiers only ever appear in a claim's
    premise/conclusion (Phase 2), never in a policy module's rules (Phase 1).
    The correct pattern is a plain aggregate Bool symbol in the rule, whose
    value a scenario later ties to a forall/exists — see build_premise_prompt
    STAGE 4B and render_expr_nodes_card(context="rule").
    """
    if expr is None:
        return set()
    ids: set[str] = set()
    if expr.symbol_id:
        ids.add(expr.symbol_id)
    for sub in (expr.arg, expr.left, expr.right, expr.antecedent, expr.consequent):
        ids |= _collect_symbol_ids(sub)
    for sub in expr.args:
        ids |= _collect_symbol_ids(sub)
    return ids


# Domain alias clusters: question tokens expand to these so "costs?" can match
# symbols named fee/expense/charge/paid, but NOT unrelated sinks like equipment.
_QUESTION_TOKEN_ALIASES: dict[str, frozenset[str]] = {
    "cost": frozenset({"cost", "costs", "fee", "fees", "charge", "charges",
                       "expense", "expenses", "price", "payment", "payments",
                       "paid", "pay", "money", "outlay", "outlays"}),
    "costs": frozenset({"cost", "costs", "fee", "fees", "charge", "charges",
                        "expense", "expenses", "price", "payment", "payments",
                        "paid", "pay", "money", "outlay", "outlays"}),
    "fee": frozenset({"fee", "fees", "cost", "costs", "charge", "charges", "price"}),
    "fees": frozenset({"fee", "fees", "cost", "costs", "charge", "charges", "price"}),
    "charge": frozenset({"charge", "charges", "fee", "fees", "cost", "costs"}),
    "charges": frozenset({"charge", "charges", "fee", "fees", "cost", "costs"}),
    "expense": frozenset({"expense", "expenses", "cost", "costs", "outlay"}),
    "expenses": frozenset({"expense", "expenses", "cost", "costs", "outlay"}),
    "eligible": frozenset({"eligible", "eligibility", "qualify", "qualifies", "entitled"}),
    "eligibility": frozenset({"eligible", "eligibility", "qualify", "qualifies", "entitled"}),
    "entitled": frozenset({"entitled", "eligible", "eligibility", "qualify"}),
    "claim": frozenset({"claim", "claims", "apply", "application", "request"}),
    "apply": frozenset({"apply", "application", "claim", "claims", "request"}),
    "application": frozenset({"application", "apply", "claim", "claims"}),
    "pay": frozenset({"pay", "paid", "payment", "payments", "salary", "wage", "wages"}),
    "paid": frozenset({"pay", "paid", "payment", "payments", "salary", "wage", "wages"}),
    "payment": frozenset({"pay", "paid", "payment", "payments"}),
}


# General gap in the lexical-overlap filter above (_filter_vocabulary_for_text):
# a scenario stating a bare age ("I'm 71", "64-year-old") shares no token at
# all with a symbol whose name spells the concept out in words (e.g. one
# built around "... age"), because the fact is expressed as a number, not the
# word itself. That silently drops a symbol the governing rule may actually
# need before the LLM ever sees the scenario -- a filtering-out bug, not a
# formalization gap (the symbol can be correctly declared and used upstream
# and still never reach this stage).
# No amount of alias-listing fixes this the way _QUESTION_TOKEN_ALIASES does
# for synonym clusters like cost/fee/charge, since the "alias" here is a
# number, not a synonym -- so instead of enumerating ages, detect the HABIT
# of stating one (age N / aged N / N-year(s)-old / first-person "I'm N" /
# "turned N") and inject the literal token "age" so it can overlap with any
# symbol whose name contains that word. False positives just keep one extra
# symbol in front of the LLM (harmless noise); false negatives silently take
# the symbol away from the LLM entirely -- so this errs toward over-matching.
_AGE_REFERENCE_PATTERN = re.compile(
    r"""
    \baged?\s+\d{1,3}\b                    # "age 21", "aged 21"
    | \b\d{1,3}\s*-?\s*years?\s*-?\s*old\b # "64-year-old", "71 years old"
    | \b(?:i'?m|i\s+am)\s+\d{1,3}\b        # "I'm 71", "I am 71"
    | \bturn(?:ed|ing|s)?\s+\d{1,3}\b      # "turned 65", "turning 18"
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _mentions_age_reference(text: str) -> bool:
    """True if `text` states a concrete age via a number rather than the
    word "age" itself -- see _AGE_REFERENCE_PATTERN for the phrasings
    covered and why this exists.
    """
    return bool(text) and _AGE_REFERENCE_PATTERN.search(text) is not None


def _expand_question_tokens(question_text: str) -> frozenset[str]:
    """Content tokens from the question, expanded with light domain aliases."""
    base = set(_label_tokens(question_text))
    # Also drop interrogatives that survive the stopword list
    base -= {"are", "is", "do", "does", "did", "can", "may", "must", "should",
             "would", "will", "what", "which", "who", "how", "when", "where",
             "why", "there", "this", "that", "these", "those", "about", "into"}
    expanded: set[str] = set(base)
    for tok in base:
        expanded |= _QUESTION_TOKEN_ALIASES.get(tok, frozenset())
    if _mentions_age_reference(question_text):
        expanded.add("age")
    return frozenset(expanded)


def _symbol_tokens(symbol_id: str, display_name: str | None = None) -> frozenset[str]:
    """Tokens from a symbol_id (underscores → spaces) plus its display name."""
    raw = (symbol_id or "").replace("_", " ")
    if display_name:
        raw = f"{raw} {display_name}"
    # Strip modality prefixes so may_claim_expenses → claim expenses
    raw = re.sub(
        r"\b(may|must|must not|can|should|shall|is|has)\b",
        " ",
        raw,
        flags=re.I,
    )
    return _label_tokens(raw)


def conclusion_relevant_to_question(
    question_text: str,
    conclusion_expr: Any,
    *,
    name_map: dict[str, str] | None = None,
) -> tuple[bool, list[str]]:
    """Return (ok, irrelevant_symbol_ids).

    Every ref symbol in the conclusion must share at least one content token
    (after alias expansion) with the question.  This blocks the Phase 2b FP
    pattern where the LLM ORs every outcome_candidate regardless of whether
    any of them answers the question (e.g. costs? → equipment OR not-paid).
    """
    name_map = name_map or {}
    q_toks = _expand_question_tokens(question_text)
    if not q_toks:
        # Degenerate question — don't force a reject
        return True, []

    sids = sorted(_collect_symbol_ids(conclusion_expr))
    if not sids:
        # Pure bool / literal conclusion with no symbols — leave to other guards
        return True, []

    irrelevant: list[str] = []
    for sid in sids:
        stoks = _symbol_tokens(sid, name_map.get(sid))
        if not (q_toks & stoks):
            irrelevant.append(sid)
    return (len(irrelevant) == 0), irrelevant


def infer_outcome_symbols(module: Any) -> list[str]:
    """Find candidate outcome symbols: sinks in the rule dependency graph.

    A symbol is a sink if it is ever used as a rule's consequent (output) and
    never used as a guard, exception, or antecedent (input) anywhere in the
    module. No LLM call — pure structural analysis over the typed AST.

    ``must_not_*`` consequents are first-class sinks. Phase 2b can only write
    ``not(ref(must_not_X))`` if Wave 1 / Phase 1 actually declared that
    symbol as a consequent. Encoding a ban as ``NOT may_Y`` leaves ``may_Y``
    as the only sink and hides the ban from the question compiler.
    """
    consequent_ids: set[str] = set()
    input_ids: set[str] = set()

    for rule in module.rules:
        input_ids |= _collect_symbol_ids(rule.guard)
        for exc in rule.exceptions:
            input_ids |= _collect_symbol_ids(exc)
        if rule.assertion.op.value == "implies":
            input_ids |= _collect_symbol_ids(rule.assertion.antecedent)
            consequent_ids |= _collect_symbol_ids(rule.assertion.consequent)
        else:
            # No explicit antecedent/consequent split (e.g. a bare "and" or
            # "ref" assertion) — everything it touches is output, gated only
            # by the rule's guard, which was already collected above.
            consequent_ids |= _collect_symbol_ids(rule.assertion)

    sinks = consequent_ids - input_ids
    # Preserve declaration order for determinism ("the first one" per spec).
    declared_order = [
        d.symbol_id for d in module.declarations if getattr(d, "symbol_id", None)
    ]
    return [s for s in declared_order if s in sinks]


def _dedupe_repeated_rule_text(context: dict[str, list[str]]) -> dict[str, list[str]]:
    """When the SAME rendered rule text appears in more than one
    candidate's list, keep the full text on its FIRST occurrence only and
    replace every later occurrence with a short back-reference.

    A single rule whose consequent asserts several candidate symbols at
    once -- e.g. "(A OR B) AND (C OR D)" -- naturally produces this via
    outcome_candidate_context's per-candidate loop: the same rendered rule
    gets appended to every candidate it governs. In one observed run this
    meant a single rule duplicated across all 12 of 12 surviving
    candidates, accounting for roughly a third of the entire prompt on
    pure repetition of the exact same text.

    Preserves the exact dict[str, list[str]] shape callers/the prompt
    already expect -- this only shrinks what's INSIDE the lists, not the
    payload's structure -- so the model still sees, for every candidate,
    that a rule governs it and can follow the reference to read it where
    it first appears.
    """
    first_seen_at: dict[str, str] = {}
    deduped: dict[str, list[str]] = {}
    for candidate, rule_texts in context.items():
        new_list = []
        for text in rule_texts:
            owner = first_seen_at.get(text)
            if owner is None or owner == candidate:
                first_seen_at.setdefault(text, candidate)
                new_list.append(text)
            else:
                new_list.append(f"(same rule as for {owner!r} above)")
        deduped[candidate] = new_list
    return deduped


def outcome_candidate_context(module: Any, candidates: list[str]) -> dict[str, list[str]]:
    """For each outcome candidate, render the rule(s) that actually assert
    it -- source-derived name + structured English (WHEN/ASSERT) -- so the
    Phase 2b question compiler can judge fit from real rule context instead
    of just a bare symbol_id.

    This is the fix for a confirmed bug class: a candidate's symbol_id can
    look like a plausible lexical match for the
    question ("must_not_hand_over_management_of_the_account" vs. "can I
    pass responsibility to my brother?") while the RULE that actually
    defines it says something narrower or different ("IF authorised by the
    Court of Protection THEN must not hand over management" -- a
    prohibition on a specific unilateral act, not a fact about whether
    responsibility can be transferred through the proper channel at all).
    Seeing the governing rule, not just the name, is what a human would
    actually check before treating a candidate as a match.

    Renders at most 3 rules per candidate to keep the prompt bounded when a
    symbol is asserted by many rules.
    """
    from app.dsl.renderer import render_rule  # noqa: PLC0415

    name_map = {
        d.symbol_id: d.name
        for d in module.declarations
        if getattr(d, "symbol_id", None)
    }
    candidate_set = set(candidates)
    context: dict[str, list[str]] = {c: [] for c in candidates}
    for rule in module.rules:
        assertion = rule.assertion
        consequent = (
            assertion.consequent if assertion.op.value == "implies" else assertion
        )
        for sid in _collect_symbol_ids(consequent):
            if sid in candidate_set and len(context[sid]) < 3:
                context[sid].append(render_rule(rule, name_map))
    return _dedupe_repeated_rule_text({sid: rules for sid, rules in context.items() if rules})


def _necessity_components(assertion: Any) -> tuple[Any, Any] | None:
    """If `assertion` is necessity_implies()'s output shape --
    implies(not(X), not(Y)) -- return (X, Y). Else None.

    Untagged direct form Y → X is intentionally *not* recognized here:
    that shape is indistinguishable from ordinary sufficiency/obligation
    (e.g. may_vote → must_be_recorded) and caused live false-positive
    abstains. Pipeline-minted necessity rules use the double-negated
    shape *and* a ``nec-`` rule_id prefix (see relation_rules).

    Tagged direct form is handled by ``_necessity_components_for_rule``,
    which may accept Y → X only when the rule_id carries that prefix.
    """
    if getattr(assertion, "op", None) is None or assertion.op.value != "implies":
        return None
    ant, cons = assertion.antecedent, assertion.consequent
    if ant is None or cons is None:
        return None
    if ant.op.value != "not" or cons.op.value != "not":
        return None
    return ant.arg, cons.arg


_NECESSITY_RULE_ID_PREFIX = "nec-"


def _is_necessity_rule_id(rule_id: str | None) -> bool:
    return str(rule_id or "").startswith(_NECESSITY_RULE_ID_PREFIX)


def _direct_necessity_components(assertion: Any) -> tuple[Any, Any] | None:
    """Y → X with both sides bare refs → (X, Y) i.e. (guard, outcome).

    Only safe when the rule is explicitly tagged as necessity (nec- id);
    callers must gate on that before using this.
    """
    if getattr(assertion, "op", None) is None or assertion.op.value != "implies":
        return None
    ant, cons = assertion.antecedent, assertion.consequent
    if ant is None or cons is None:
        return None
    if getattr(ant, "op", None) is None or getattr(cons, "op", None) is None:
        return None
    if ant.op.value != "ref" or cons.op.value != "ref":
        return None
    # C → G  encoded as implies(outcome, guard)? No: necessity as direct
    # form is outcome → guard i.e. Y → X where Y is conclusion, X is guard.
    # components return (guard, outcome) = (cons, ant)? 
    # C → G means implies(C, G): ant=C (outcome), cons=G (guard).
    # Return (guard, outcome) = (cons, ant).
    return cons, ant


def _necessity_components_for_rule(rule: Any) -> tuple[Any, Any] | None:
    """Necessity (guard, outcome) from assertion shape and optional nec- tag.

    1. Always accept implies(not(X), not(Y)) → (X, Y).
    2. If rule_id starts with ``nec-``, also accept implies(ref(Y), ref(X))
       as (X, Y) — tagged direct encoding only, never untagged.
    """
    assertion = getattr(rule, "assertion", None)
    components = _necessity_components(assertion)
    if components is not None:
        return components
    rid = str(getattr(rule, "rule_id", "") or "")
    if _is_necessity_rule_id(rid):
        return _direct_necessity_components(assertion)
    return None


def _expr_is_ref_to(expr: Any, symbol_ids: set[str]) -> bool:
    """True iff expr is exactly ref(sid) for some sid in symbol_ids."""
    if expr is None or not symbol_ids:
        return False
    op = getattr(expr, "op", None)
    op_v = getattr(op, "value", op)
    if op_v != "ref":
        return False
    sid = getattr(expr, "symbol_id", None)
    return bool(sid) and str(sid) in symbol_ids


def _guard_label(expr: Any) -> str:
    try:
        sid = getattr(expr, "symbol_id", None)
        if sid:
            return str(sid)
        op = getattr(getattr(expr, "op", None), "value", None)
        if op == "not":
            arg = getattr(expr, "arg", None)
            sid = getattr(arg, "symbol_id", None)
            if sid:
                return f"not:{sid}"
        if op == "and":
            args = getattr(expr, "args", None) or ()
            parts = [_guard_label(a) for a in args]
            return " and ".join(parts)
    except Exception:
        pass
    return "guard"


def collect_necessary_guards_for_conclusion(
    module: Any,
    conclusion_expr: Any,
) -> list[tuple[Any, str]]:
    """Return (guard_expr, rule_id) for each necessity rule targeting conclusion C.

    Necessity means C → G (equivalently ¬G → ¬C). Under the beer example:
      b → a  and  b → m
    are two necessary guards for b. Sufficiency (a ∧ m) → b is a separate
    enables/iff rule and is NOT returned here.

    Guard discharge must prove each G from Scenario *without* these C→G
    rules, otherwise a partial enables rule can derive C and the necessity
    rules then "prove" unmet guards from C.

    Rule.guard / rule.exceptions are not filtered here (no scenario yet).
    ``discharge_necessary_guards_with_scenario`` skips a collected pair
    when the scenario *proves* the necessity rule inapplicable
    (scenario ⊨ ¬guard, or scenario ⊨ some exception). Unknown applicability
    stays conservative: G is still demanded.

    Relies exclusively on `_necessity_components`'s narrow, unambiguous
    detection (the double-negated implies(not(X), not(Y)) shape that only
    ever comes out of necessity_implies()). An earlier draft of this
    function also tried to recognize a *direct*, non-negated
    implies(ref(C), ref(G)) as necessity -- that shape is indistinguishable
    from an ordinary sufficiency/obligation rule where C happens to be the
    antecedent (e.g. "may_vote IMPLIES must_be_recorded", a downstream
    consequence of C, not a prerequisite for it). Confirmed live: that
    direct-form detector misfired on exactly this pattern, wrongly forcing
    an abstain on an otherwise-sound VALID answer whenever some unrelated
    rule happened to use the conclusion symbol as its antecedent. Only the
    double-negated form is used here for that reason.
    """
    conclusion_sids = set(_conclusion_symbol_ids(conclusion_expr) or [])
    if not conclusion_sids:
        return []
    out: list[tuple[Any, str]] = []
    seen: set[str] = set()
    for rule in getattr(module, "rules", ()) or ():
        components = _necessity_components_for_rule(rule)
        if components is None:
            continue
        guard_expr, outcome_expr = components
        if not _expr_is_ref_to(outcome_expr, conclusion_sids):
            continue
        rid = str(getattr(rule, "rule_id", "") or "")
        key = f"{rid}:{_guard_label(guard_expr)}"
        if key in seen:
            continue
        seen.add(key)
        # Candidate carries the rule's own guard/exceptions for discharge
        # applicability (scenario-relative); collection stays scenario-free.
        out.append((guard_expr, rid))
    return out


def _rule_by_id(module: Any, rule_id: str) -> Any | None:
    if not rule_id:
        return None
    for rule in getattr(module, "rules", ()) or ():
        if str(getattr(rule, "rule_id", "") or "") == rule_id:
            return rule
    return None


def _expr_is_trivial_true(expr: Any) -> bool:
    op = getattr(expr, "op", None)
    op_v = getattr(op, "value", op)
    if op_v == "bool":
        return bool(getattr(expr, "bool_value", False)) is True
    return False


def _necessity_rule_proven_inapplicable(
    *,
    rule: Any,
    premise_expr: Any,
    thin_module: Any,
    group_instantiations: Any,
    verify_claim_fn: Any,
    finding_cls: Any,
    claim_cls: Any,
    expr_cls: Any,
    timeout_ms: int,
    smt_dump_session: Any,
    claim_prefix: str,
) -> bool:
    """True when Scenario proves the necessity rule cannot fire.

    A rule with guard H and exceptions E is inapplicable when
    Scenario ⊨ ¬H, or Scenario ⊨ E_i for some exception. If applicability
    is unknown, return False so discharge stays conservative (still demand G).
    """
    if rule is None:
        return False

    def _entailed(conclusion: Any, tag: str) -> bool:
        try:
            claim = claim_cls(
                claim_id=f"{claim_prefix}-{tag}",
                premise=premise_expr,
                conclusion=conclusion,
                source_text=f"necessity-rule applicability ({tag})",
                group_instantiations=group_instantiations or (),
            )
            result = verify_claim_fn(
                claim=claim,
                module=thin_module,
                timeout_ms=timeout_ms,
                smt_dump_session=smt_dump_session,
            )
            return result.finding == finding_cls.VALID
        except Exception:  # noqa: BLE001
            return False

    guard = getattr(rule, "guard", None)
    if guard is not None and not _expr_is_trivial_true(guard):
        # Scenario ⊨ ¬H  →  rule does not apply
        neg_guard = None
        try:
            from app.dsl.ast import ExprOp as _EO
            neg_guard = expr_cls(op=_EO.NOT, arg=guard)
        except Exception:
            try:
                neg_guard = expr_cls.model_validate(
                    {"op": "not", "arg": guard.model_dump()}
                )
            except Exception:
                neg_guard = None
        if neg_guard is not None and _entailed(neg_guard, "not-guard"):
            return True

    for i, exc in enumerate(getattr(rule, "exceptions", ()) or ()):
        if exc is not None and _entailed(exc, f"exc-{i}"):
            return True
    return False


def discharge_necessary_guards_with_scenario(
    *,
    module: Any,
    premise_expr: Any,
    conclusion_expr: Any,
    group_instantiations: Any,
    verify_claim_fn: Any,
    finding_cls: Any,
    claim_cls: Any,
    expr_cls: Any,
    timeout_ms: int,
    smt_dump_session: Any = None,
) -> tuple[bool, list[str]]:
    """Beer-style soundness gate for PASS/yes.

    Primary already checked F ∧ ¬C is UNSAT (Rules ∧ Scenario ⊨ C).
    That is not enough when F contains an over-strong enables clause
    (e.g. m → b) plus necessity (b → a): F ∧ ¬b is UNSAT and F even
    forces a from m, yet the scenario never stated age.

    Method (matches the CNF analysis):
      For each necessary guard G of C (from C → G / ¬G → ¬C rules):
        Let F' = F without those necessity rules targeting C.
        Require F' ∧ Scenario ⊨ G  (i.e. F' ∧ Scenario ∧ ¬G is UNSAT).
      If any G fails, C is not a sound "must buy" conclusion → abstain.

    With full iff encoding (a ∧ m) ↔ b and scenario only m:
      primary already fails (F ⊭ b). Discharge is not reached.
    With broken m → b and b → a and scenario m:
      primary passes; discharge fails on a → abstain.
    """
    pairs = collect_necessary_guards_for_conclusion(module, conclusion_expr)
    if not pairs:
        return True, []

    drop_ids = {rid for _, rid in pairs if rid}
    remaining_rules = tuple(
        r for r in (getattr(module, "rules", ()) or ())
        if str(getattr(r, "rule_id", "") or "") not in drop_ids
    )
    thin_module = module.model_copy(update={"rules": remaining_rules})

    failed: list[str] = []
    for idx, (guard_expr, rid) in enumerate(pairs):
        label = _guard_label(guard_expr)
        nec_rule = _rule_by_id(module, rid)
        # Skip when scenario proves this necessity rule inapplicable
        # (guard false or an exception holds). Avoids demanding G from a
        # rule that cannot fire — pure conservatism reduction, not fail-open.
        if _necessity_rule_proven_inapplicable(
            rule=nec_rule,
            premise_expr=premise_expr,
            thin_module=thin_module,
            group_instantiations=group_instantiations,
            verify_claim_fn=verify_claim_fn,
            finding_cls=finding_cls,
            claim_cls=claim_cls,
            expr_cls=expr_cls,
            timeout_ms=timeout_ms,
            smt_dump_session=smt_dump_session,
            claim_prefix=f"c-guard-applicable-{idx + 1}",
        ):
            continue
        try:
            guard_claim = claim_cls(
                claim_id=f"c-guard-{idx + 1}",
                premise=premise_expr,
                conclusion=guard_expr,
                source_text=f"necessary-guard discharge ({rid or idx}: {label})",
                group_instantiations=group_instantiations or (),
            )
            guard_result = verify_claim_fn(
                claim=guard_claim,
                module=thin_module,
                timeout_ms=timeout_ms,
                smt_dump_session=smt_dump_session,
            )
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{label} (rule {rid or '?'}): error ({exc})")
            continue
        if guard_result.finding != finding_cls.VALID:
            failed.append(
                f"{label} (rule {rid or '?'} → {guard_result.finding.value}; "
                "scenario does not establish this necessary condition without C→G)"
            )
    return (len(failed) == 0), failed


# ── Refine bundle: revise a specific rule, keep everything else ────────────
#
# --refine-bundle DIR does everything --consume-bundle DIR does, then ALSO
# checks two independent signals for "this rule is possibly wrong":
#   1. Evidence.suspect_rule_ids / suspect_rule_reasons (SAT-counterexample
#      analysis in app.verifier.verification._find_suspect_rules).
#   2. necessary_guard_abstain (this file's discharge_necessary_guards_with_scenario,
#      the beer-example soundness gate above).
# When either fires, it writes refine_car.prompt.txt + a placeholder
# refine_car.json + an isolated dev-*_refine_car.zip carrying the EXISTING
# formalize_car.json atoms plus the flagged rule_id(s)/reason(s), asking a
# model to revise just those atoms and leave the rest alone. A no-op when
# nothing was flagged.


def build_refine_car_prompt() -> str:
    """System prompt for the refine_car phase.

    Deliberately mirrors the "keep everything else unchanged" contract:
    the model is given the FULL existing atom list (not a diff) and must
    return the FULL corrected atom list, changing only what the named
    refine_targets require -- unless it finds another clear error while
    reviewing, in which case it may fix that too, but must not make
    speculative or stylistic changes elsewhere.
    """
    return (
        "You are revising an ALREADY-FORMALIZED policy encoding (CAR atoms) "
        "in response to specific problem(s) found during independent SAT/SMT "
        "verification of a downstream claim over this same policy.\n\n"
        "You will be given, in INPUT:\n"
        "  - existing_atoms: the full JSON object previously submitted for "
        "the formalize_car phase (the same shape: {\"atoms\": [...]}).\n"
        "  - refine_targets: a list of {rule_id, reason} — each one names a "
        "rule (identified by its deterministic rule_id, derived from an "
        "atom's condition/action/relation) that verification flagged as "
        "possibly wrong, and explains why.\n\n"
        "Two kinds of reason you may see:\n"
        "  - \"Suspect (SAT counterexample)\": this rule shares a symbol with "
        "the question's conclusion but did not fire in the SAT witness where "
        "the conclusion came out false — its condition/guard was likely "
        "formalized too narrowly (e.g. a condition atom was dropped, or a "
        "guard/exception was mis-stated).\n"
        "  - \"Candidate over-broad rule\": this rule successfully proves the "
        "conclusion, but a condition the conclusion is supposed to also "
        "require could not be independently established from the scenario — "
        "this rule is likely missing a required condition (e.g. it grants an "
        "outcome from one criterion alone when the source text requires "
        "several together).\n\n"
        "Your task:\n"
        "  1. For each entry in refine_targets, find the atom(s) in "
        "existing_atoms responsible for that rule_id. If you cannot map a "
        "rule_id back to a specific atom with confidence, revise whichever "
        "atom's condition/action most plausibly matches the reason given.\n"
        "  2. Revise ONLY those atom(s) to fix the described problem. Common "
        "fixes: re-adding a missing condition atom, narrowing an "
        "over-broad condition to include a required guard, or correcting the "
        "relation type (necessary vs enables vs prohibits vs exception).\n"
        "  3. Leave every OTHER atom EXACTLY as it was, byte-for-byte, "
        "UNLESS you find an additional, clear error while reviewing them — "
        "if so, fix that too, but do not make speculative or stylistic "
        "changes elsewhere.\n"
        "  4. Return the FULL corrected atom list (not a diff, not just the "
        "changed atoms) in the same {\"atoms\": [...]} shape as "
        "existing_atoms.\n\n"
        "Write JSON only into refine_car.json — no markdown fences, no "
        "commentary outside the JSON object."
    )


def identify_refine_targets(
    *,
    module: Any,
    conclusion_expr: Any,
    suspect_rule_ids: tuple[str, ...] = (),
    suspect_rule_reasons: dict[str, str] | None = None,
    necessary_guard_abstain: bool = False,
    guard_failures: list[str] | None = None,
    necessary_guard_rule_ids: tuple[str, ...] = (),
) -> list[dict[str, str]]:
    """Turn suspect-rule evidence and/or a guard-discharge failure into a
    list of {"rule_id", "reason"} refine targets. Pure function -- no I/O.

    The two signals are attributed differently:
      - suspect_rule_ids/reasons already name the exact rule (SAT-witness
        analysis in the verifier); used as-is.
      - necessary_guard_abstain does NOT name the exact rule at fault --
        the necessity rule itself is correct (it's what caught the
        problem). Every OTHER rule that asserts the conclusion and is not
        itself necessity-shaped is listed as a candidate, with the missing
        guard(s) named in the reason, so a reviewer can tell which one is
        actually over-broad without this function guessing wrong.
    """
    suspect_rule_reasons = suspect_rule_reasons or {}
    guard_failures = guard_failures or []
    targets: dict[str, str] = {}
    for rid in suspect_rule_ids:
        reason = suspect_rule_reasons.get(rid, "")
        targets[rid] = (
            "Suspect (SAT counterexample): shares a symbol with the "
            "question conclusion but did not fire in the SAT witness "
            "where the conclusion came out false"
            + (f" — {reason}." if reason else ".")
        )
    if necessary_guard_abstain:
        conclusion_sids = set(_conclusion_symbol_ids(conclusion_expr) or [])
        failure_text = "; ".join(guard_failures) if guard_failures else "a necessary guard"
        for rule in getattr(module, "rules", ()) or ():
            rid = str(getattr(rule, "rule_id", "") or "")
            if not rid or rid in necessary_guard_rule_ids or rid in targets:
                continue
            assertion = getattr(rule, "assertion", None)
            op = getattr(assertion, "op", None)
            consequent = (
                assertion.consequent
                if op is not None and op.value == "implies"
                else assertion
            )
            if not _expr_is_ref_to(consequent, conclusion_sids):
                continue
            targets[rid] = (
                "Candidate over-broad rule: asserts the conclusion, but the "
                "scenario cannot independently establish a condition the "
                f"conclusion is supposed to require ({failure_text}). This "
                "rule may be missing a required guard."
            )
    return [{"rule_id": rid, "reason": reason} for rid, reason in targets.items()]


def write_refine_bundle(
    bundle_dir: Path,
    *,
    existing_atoms_payload: Any,
    targets: list[dict[str, str]],
    proposal_id: str,
) -> dict[str, Any]:
    """Write refine_car.prompt.txt + refine_car.json placeholder + an
    isolated dev-*_refine_car.zip, mirroring the formalize_car pack, and
    record it in manifest.json. Caller (maybe_write_refine_bundle) is
    responsible for only calling this when `targets` is non-empty.
    """
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    payload = {
        "translator_id": "arc_bench_t0",
        "proposal_id": proposal_id,
        "existing_atoms": existing_atoms_payload,
        "refine_targets": targets,
    }
    prev_phases = manifest.get("phases") or {}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase="refine_car",
        system_prompt=build_refine_car_prompt(),
        user_payload=payload,
        previous_prompt_sha256=(prev_phases.get("refine_car") or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, "refine_car": pack}
    _save_manifest(bundle_dir, manifest)
    return pack


def maybe_write_refine_bundle(
    bundle_dir: Path,
    *,
    module: Any,
    conclusion_expr: Any,
    proposal_id: str,
    suspect_rule_ids: tuple[str, ...] = (),
    suspect_rule_reasons: dict[str, str] | None = None,
    necessary_guard_abstain: bool = False,
    guard_failures: list[str] | None = None,
    necessary_guard_rule_ids: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    """Entry point main() calls under --refine-bundle, after the normal
    --consume-bundle-equivalent run has computed a verdict. Reads
    formalize_car.json fresh off disk (the existing atoms, exactly as
    submitted) rather than re-deriving it from the composed module, so the
    LLM gets back precisely what it's meant to revise. Returns the written
    pack's manifest entry, or None (and prints a message) when nothing was
    flagged.
    """
    targets = identify_refine_targets(
        module=module,
        conclusion_expr=conclusion_expr,
        suspect_rule_ids=suspect_rule_ids,
        suspect_rule_reasons=suspect_rule_reasons,
        necessary_guard_abstain=necessary_guard_abstain,
        guard_failures=guard_failures,
        necessary_guard_rule_ids=necessary_guard_rule_ids,
    )
    if not targets:
        print(
            "  Refine bundle: nothing to refine (no suspect rules, "
            "no necessary-guard discharge failure)."
        )
        return None
    bundle_dir = Path(bundle_dir)
    fc_path = bundle_dir / "formalize_car.json"
    existing_atoms_payload = _read_json_maybe_fenced(fc_path)
    pack = write_refine_bundle(
        bundle_dir,
        existing_atoms_payload=existing_atoms_payload,
        targets=targets,
        proposal_id=proposal_id,
    )
    print(f"  Refine bundle: {len(targets)} target rule(s) flagged")
    for t in targets:
        print(f"    - {t['rule_id']}: {t['reason']}")
    print(f"  Refine zip:      {pack['zip']}")
    print("  Fill:            refine_car.json (existing atoms + flagged rules in the prompt)")
    return pack


# ── Core check: re-validate the encoding of the rules behind a yes/no ──────
#
# Extension of refine mode. The refine_car signals (suspect rules, guard
# discharge) look for encodings that are probably wrong *because the verdict
# looks wrong*. This one runs when the solver reached a DEFINITE answer, i.e.
# found an UNSAT query:
#
#   Finding.VALID      Rules ∧ P ∧ ¬C  UNSAT  -> "yes"   (core: rules entailing C)
#   Finding.INVALID    Rules ∧ P ∧  C  UNSAT  -> "no"    (core: rules excluding C)
#   dual-check refuted Rules ∧ P ∧  C  UNSAT  -> "no"    (smart denial, ¬C entailed)
#
# verify_claim already returns a minimized, independently rechecked unsat core
# in Evidence.sufficient_rule_ids: the exact rules the answer depends on. Those
# rules are load-bearing, so a mis-encoded one turns a sound proof into a wrong
# answer. We map each core rule back to the CAR atom that produced it and ask a
# model to audit exactly those atoms against the source text, and to fix them
# if they are unfaithful. Unlike refine_car (which is handed a symptom), this
# pack also carries the policy text, because faithfulness can only be judged
# against the source. It deliberately does NOT carry scenario, question, or the
# answer, so the audit cannot be steered toward or away from a verdict.

CORE_CHECK_PHASE = "core_check"


def build_core_check_prompt() -> str:
    """System prompt for the core_check phase (see block comment above)."""
    return (
        "You are an independent reviewer of a policy ENCODING. A policy text "
        "was translated into CAR atoms (condition / action / relation), which "
        "were compiled deterministically into logic rules. A solver then "
        "derived a definite answer from a small set of those rules (an "
        "unsat core). Every rule in that set is load-bearing: if one of them "
        "misstates the policy text, the answer can be wrong even though the "
        "logic is sound.\n\n"
        "Your task: for each rule in the core, decide whether it faithfully "
        "encodes what policy_text says, and fix the encoding if it does not.\n\n"
        "You will be given, in INPUT:\n"
        "  - policy_text: the source the atoms were extracted from. It is the "
        "ONLY authority on what the policy says.\n"
        "  - core_rules: the load-bearing rules. Each has rule_id, atom_index "
        "(0-based position in existing_atoms.atoms, or null if it could not "
        "be determined), atom (exactly as submitted) and compiled_rule (the "
        "logic that atom compiled to).\n"
        "  - background_axioms: possibly empty. Solver-side may/must/must_not "
        "exclusion axioms that were also used in the proof. Listed for "
        "completeness; do not review them.\n"
        "  - outcome: the outcome expression the proof decided. Context only.\n"
        "  - existing_atoms: the full atom list, {\"atoms\": [...]}.\n\n"
        "You are NOT told the scenario, the question or the answer, and must "
        "not try to reconstruct them. Judge each rule against policy_text "
        "alone. Never change an encoding to make some outcome more or less "
        "likely; change it only when policy_text clearly contradicts or "
        "omits something the atom asserts.\n\n"
        "How a relation compiles (C = the atom's condition after polarity, "
        "A = its action):\n"
        "  - necessary:  NOT C IMPLIES NOT A. C is required for A. It does "
        "NOT by itself grant A. Use for \"only if\", \"must\", \"need\", "
        "\"required\".\n"
        "  - enables:    C IMPLIES A. C alone is enough for A; other routes to "
        "A may exist. Use for \"if\", \"can ... if\", \"eligible when\".\n"
        "  - obligation: same as enables.\n"
        "  - prohibits:  C IMPLIES NOT A. (If the action's modality is "
        "must_not the action symbol already means the ban, and it compiles to "
        "C IMPLIES that must_not symbol.)\n"
        "  - exception:  NOT C IMPLIES A. A holds unless C holds.\n"
        "  - alternative: NOT C IMPLIES A. The raw fact is always negated, "
        "whatever the stated polarity.\n"
        "  - polarity \"negative\" makes C the negation of the stated fact.\n"
        "  - Separate atoms with the same action are independent alternatives "
        "(any one suffices under enables). If the text requires ALL of several "
        "conditions together, they must be ONE atom whose condition states the "
        "conjunction.\n\n"
        "For each rule in core_rules check:\n"
        "  1. Grounding: does policy_text actually say this? Find the "
        "supporting passage.\n"
        "  2. Relation: is necessary / enables / prohibits / exception / "
        "alternative / obligation the right one for that passage? Confusing "
        "necessary with enables is the most damaging mistake: it either "
        "invents a grant or drops a requirement.\n"
        "  3. Condition: right polarity? Complete (no required conjunct "
        "dropped) and not too narrow or too broad? Alternatives merged into "
        "one, or a required conjunction split into several?\n"
        "  4. Action: right outcome, right subject, right modality "
        "(may / must / must_not), and scope qualifiers (time limits, amounts, "
        "\"only\", \"unless\") kept?\n"
        "  5. Overriding text: does policy_text state an exception, "
        "qualification or priority that restricts this rule but that no atom "
        "in existing_atoms encodes?\n\n"
        "Editing rules:\n"
        "  - Revise only atoms that fail a check above, and only with the "
        "smallest change that makes them faithful to policy_text.\n"
        "  - You may add an atom when check 5 finds text that no atom "
        "encodes. Do not add atoms for anything else.\n"
        "  - Leave every other atom EXACTLY as it was, byte-for-byte. No "
        "stylistic or speculative changes.\n"
        "  - If every core rule is faithful, return existing_atoms.atoms "
        "unchanged.\n"
        "  - When unsure, mark the rule \"uncertain\" and leave its atom "
        "unchanged.\n\n"
        "Output: ONE JSON object, no markdown fences, no text outside it:\n"
        "{\n"
        "  \"reviews\": [\n"
        "    {\"rule_id\": \"...\", \"atom_index\": 0, "
        "\"verdict\": \"faithful\" | \"revise\" | \"uncertain\",\n"
        "     \"evidence\": \"shortest quote from policy_text that bears on "
        "this rule\",\n"
        "     \"issue\": \"what is wrong, or empty string if faithful\"}\n"
        "  ],\n"
        "  \"atoms\": [ ...the FULL atom list, same shape as "
        "existing_atoms.atoms, with any fixes applied... ]\n"
        "}\n"
        "Give exactly one review per entry in core_rules. Return the full "
        "atom list, not a diff. Write JSON only into core_check.json."
    )


def identify_core_rules(
    *,
    finding_value: str,
    core_rule_ids: tuple[str, ...] | list[str] = (),
    dual_check_refuted: bool = False,
    dual_core_rule_ids: tuple[str, ...] | list[str] = (),
) -> dict[str, Any] | None:
    """Decide whether an UNSAT-based yes/no was reached and, if so, which
    rules it rests on. Pure function -- no I/O.

    Returns None when the solver reached no definite answer. Otherwise
    {"decision": "yes"|"no", "rule_ids": [...], "axiom_ids": [...]}, where
    rule_ids are the unsat-core policy rules in core order and axiom_ids the
    verification-only deontic axioms that were also in the core (they are not
    atoms and cannot be mis-encoded by the formalizer).
    """
    if dual_check_refuted:
        decision, raw_ids = "no", dual_core_rule_ids
    elif finding_value == "VALID":
        decision, raw_ids = "yes", core_rule_ids
    elif finding_value == "INVALID":
        decision, raw_ids = "no", core_rule_ids
    else:
        return None
    ids = [str(rid) for rid in dict.fromkeys(raw_ids) if rid]
    return {
        "decision": decision,
        "rule_ids": [rid for rid in ids if not rid.startswith(_DEONTIC_AXIOM_PREFIX)],
        "axiom_ids": [rid for rid in ids if rid.startswith(_DEONTIC_AXIOM_PREFIX)],
    }


def map_rule_ids_to_atom_indices(raw_atoms: list[Any]) -> dict[str, int]:
    """Map compiled rule ids back to positions in formalize_car.json's atoms.

    compose_envelope_from_atoms numbers rules r-001, r-002, ... in atom order,
    counting only atoms that carry BOTH a condition and an action (condition-
    only atoms declare a fact, action-only atoms become unsupported
    fragments; neither yields a rule). Rules later dropped (unconditional
    TRUE -> outcome) keep their number, so the numbering is stable.

    Atoms are parsed the way the consume path parses them: as submitted when
    valid, otherwise through _coerce_atom_dict, with unsalvageable atoms
    dropped. That keeps the count aligned with the module that was actually
    verified. Returned indices are positions in the ORIGINAL raw list.
    """
    from app.llm.schemas import AtomEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    mapping: dict[str, int] = {}
    rule_n = 0
    for index, raw in enumerate(raw_atoms or []):
        try:
            atom = AtomEnvelope.model_validate(raw)
        except ValidationError:
            coerced = _coerce_atom_dict(raw)
            if coerced is None:
                continue
            try:
                atom = AtomEnvelope.model_validate(coerced)
            except ValidationError:
                continue
        if atom.condition is not None and atom.action is not None:
            rule_n += 1
            mapping[f"r-{rule_n:03d}"] = index
    return mapping


def _expected_rule_name(atom: Any) -> str | None:
    """The Rule.name compose_envelope_from_atoms gives a condition+action atom."""
    if not isinstance(atom, dict):
        return None
    cond, act = atom.get("condition"), atom.get("action")
    if not isinstance(cond, dict) or not isinstance(act, dict):
        return None
    label_c, label_a = cond.get("label"), act.get("label")
    if not isinstance(label_c, str) or not isinstance(label_a, str):
        return None
    return (label_c + " / " + label_a)[:80]


def build_core_rule_entries(
    *,
    core_rule_ids: list[str],
    rules_by_id: dict[str, Any],
    raw_atoms: list[Any],
    name_map: dict[str, str] | None,
) -> list[dict[str, Any]]:
    """One INPUT.core_rules entry per core rule: id, atom position (verified
    against the rule's name, else null), the atom as submitted, and the rule
    as compiled. Rules missing from rules_by_id are skipped."""
    from app.dsl.renderer import render_rule  # noqa: PLC0415

    mapping = map_rule_ids_to_atom_indices(raw_atoms)
    entries: list[dict[str, Any]] = []
    for rid in core_rule_ids:
        rule = rules_by_id.get(rid)
        if rule is None:
            continue
        index = mapping.get(rid)
        atom = raw_atoms[index] if index is not None and index < len(raw_atoms) else None
        if atom is not None and _expected_rule_name(atom) != getattr(rule, "name", None):
            # Numbering drifted (or the atom was coerced into something
            # different): do not claim a position we cannot verify.
            index, atom = None, None
        compiled = "\n".join(
            line for line in render_rule(rule, name_map).splitlines()
            if not line.startswith("SOURCE ")
        )
        entries.append({
            "rule_id": rid,
            "atom_index": index,
            "atom": atom,
            "compiled_rule": compiled,
        })
    return entries


def write_core_check_bundle(
    bundle_dir: Path,
    *,
    existing_atoms_payload: Any,
    policy_text: str,
    outcome: str,
    core_rules: list[dict[str, Any]],
    background_axioms: list[str],
    proposal_id: str,
    decision: str,
) -> dict[str, Any]:
    """Write core_check.prompt.txt + placeholder core_check.json + an isolated
    dev-*_core_check.zip and record it in manifest.json."""
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    payload = {
        "translator_id": "arc_bench_t0",
        "proposal_id": proposal_id,
        "policy_text": policy_text,
        "outcome": outcome,
        "core_rules": core_rules,
        "background_axioms": background_axioms,
        "existing_atoms": existing_atoms_payload,
    }
    prev_phases = manifest.get("phases") or {}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase=CORE_CHECK_PHASE,
        system_prompt=build_core_check_prompt(),
        user_payload=payload,
        previous_prompt_sha256=(prev_phases.get(CORE_CHECK_PHASE) or {}).get("prompt_sha256"),
    )
    pack = {
        **pack,
        "decision": decision,
        "core_rule_ids": [entry["rule_id"] for entry in core_rules],
    }
    manifest["phases"] = {**prev_phases, CORE_CHECK_PHASE: pack}
    _save_manifest(bundle_dir, manifest)
    return pack


def maybe_write_core_check_bundle(
    bundle_dir: Path,
    *,
    module: Any,
    verify_module: Any,
    conclusion_expr: Any,
    name_map: dict[str, str] | None,
    evidence_text: str,
    proposal_id: str,
    finding_value: str,
    core_rule_ids: tuple[str, ...] | list[str] = (),
    dual_check_refuted: bool = False,
    dual_core_rule_ids: tuple[str, ...] | list[str] = (),
    refine_car_written: bool = False,
) -> dict[str, Any] | None:
    """Entry point main() calls under --refine-bundle, after the verdict's
    solver work is done. Writes the core_check pack when the solver reached a
    definite yes/no; otherwise prints why not and returns None.

    refine_car_written: a refine_car pack found a concrete problem this run,
    and both packs are edits of the same formalize_car.json, so it goes first
    (rules-first ordering); re-run --refine-bundle after --apply-refine to
    audit the core of the revised encoding.
    """
    from app.dsl.renderer import render_expr, render_rule  # noqa: PLC0415

    found = identify_core_rules(
        finding_value=finding_value,
        core_rule_ids=core_rule_ids,
        dual_check_refuted=dual_check_refuted,
        dual_core_rule_ids=dual_core_rule_ids,
    )
    if found is None:
        print("  Core check: no definite yes/no from the solver — nothing to audit.")
        return None
    if refine_car_written:
        print(
            "  Core check: deferred — refine_car already flagged rule(s) this run. "
            "Apply it (--apply-refine), then re-run --refine-bundle."
        )
        return None
    if not found["rule_ids"]:
        print("  Core check: the unsat core contains no formalized policy rules — nothing to audit.")
        return None

    bundle_dir = Path(bundle_dir)
    existing_atoms_payload = _read_json_maybe_fenced(bundle_dir / "formalize_car.json")
    raw_atoms = (
        existing_atoms_payload.get("atoms")
        if isinstance(existing_atoms_payload, dict) else None
    )
    if not isinstance(raw_atoms, list):
        raw_atoms = []
    rules_by_id = {rule.rule_id: rule for rule in getattr(module, "rules", ()) or ()}
    core_rules = build_core_rule_entries(
        core_rule_ids=found["rule_ids"],
        rules_by_id=rules_by_id,
        raw_atoms=raw_atoms,
        name_map=name_map,
    )
    if not core_rules:
        print("  Core check: no core rule could be resolved in the composed module — skipped.")
        return None

    axiom_by_id = {rule.rule_id: rule for rule in getattr(verify_module, "rules", ()) or ()}
    background_axioms = [
        "\n".join(
            line for line in render_rule(axiom_by_id[aid], name_map).splitlines()
            if not line.startswith("SOURCE ")
        )
        for aid in found["axiom_ids"] if aid in axiom_by_id
    ]
    pack = write_core_check_bundle(
        bundle_dir,
        existing_atoms_payload=existing_atoms_payload,
        policy_text=evidence_text,
        outcome=render_expr(conclusion_expr, name_map=name_map),
        core_rules=core_rules,
        background_axioms=background_axioms,
        proposal_id=proposal_id,
        decision=found["decision"],
    )
    print(
        f"  Core check: '{found['decision']}' rests on {len(core_rules)} rule(s); "
        "writing an encoding audit for them"
    )
    for entry in core_rules:
        where = (
            f"atom #{entry['atom_index']}" if entry["atom_index"] is not None
            else "atom position unknown"
        )
        print(f"    - {entry['rule_id']} ({where})")
    print(f"  Core-check zip:  {pack['zip']}")
    print("  Fill:            core_check.json (then --apply-refine)")
    return pack


def _retire_unwritten_refine_fills(bundle_dir: Path, written: set[str]) -> None:
    """--refine-bundle is a fresh diagnostic round. A Stage-1 pack (refine_car
    or core_check) that this round did NOT regenerate belongs to an earlier
    round, so a fill sitting in it must not be applied against today's
    atoms/verdict: reset it to a placeholder."""
    for phase in ("refine_car", CORE_CHECK_PHASE):
        path = Path(bundle_dir) / f"{phase}.json"
        if phase not in written and _phase_filled(path):
            warn(
                f"{path.name} holds a fill from an earlier round that this run did "
                "not regenerate; resetting it so --apply-refine cannot apply it."
            )
            _write_phase_placeholder(path, force=True)


def _atom_diff_summary(existing: list[Any], refined: list[Any]) -> tuple[list[int], str]:
    """(indices of changed atoms when the lengths match, one-line summary)."""
    if len(existing) != len(refined):
        return [], f"atom count {len(existing)} -> {len(refined)}"
    changed = [i for i, (a, b) in enumerate(zip(existing, refined)) if a != b]
    return changed, f"atom(s) changed at index {changed}"


def _apply_core_check(
    bundle_dir: Path,
    *,
    existing_atoms: Any,
    apply_changed: Any,
) -> dict[str, Any]:
    """Apply a filled core_check.json.

    Unchanged atoms: the audit confirmed the core encoding; nothing else is
    touched (the verdict stands, so there is no scenario/question re-refine).
    Changed atoms: same as refine_car Branch A (apply_changed callback).
    The reviews are archived to core_check.reviews.json either way.
    """
    core_path = bundle_dir / f"{CORE_CHECK_PHASE}.json"
    raw = _read_json_maybe_fenced(core_path)
    atoms = raw.get("atoms") if isinstance(raw, dict) else None
    if not isinstance(atoms, list):
        raise BenchConfigError(f"ERROR: {core_path} has no 'atoms' list.")
    reviews = raw.get("reviews") if isinstance(raw.get("reviews"), list) else []
    (bundle_dir / "core_check.reviews.json").write_text(
        json.dumps({"reviews": reviews}, ensure_ascii=False, indent=2), encoding="utf-8",
    )

    print("  Core-check reviews:")
    for review in reviews:
        if not isinstance(review, dict):
            continue
        issue = str(review.get("issue") or "").strip()
        print(
            f"    - {review.get('rule_id', '?')}: {review.get('verdict', '?')}"
            + (f" — {issue}" if issue else "")
        )
    flagged = [
        r for r in reviews if isinstance(r, dict) and r.get("verdict") == "revise"
    ]

    if atoms == existing_atoms:
        if flagged:
            warn(
                f"{len(flagged)} rule(s) were marked 'revise' but atoms were returned "
                "unchanged; treating the encoding as unchanged."
            )
        print("  Core encoding confirmed: atoms identical to formalize_car.json.")
        print("  Nothing to apply; the verdict's rules were audited and kept.")
        return {"stage": "core_confirmed", "reviews": reviews}

    _, summary = _atom_diff_summary(existing_atoms or [], atoms)
    print(f"  Core check revised the encoding ({summary}).")
    try:
        _, sent = _split_phase_prompt_file(bundle_dir, CORE_CHECK_PHASE)
        audited = {
            e.get("atom_index") for e in sent.get("core_rules") or []
            if isinstance(e, dict) and e.get("atom_index") is not None
        }
    except BenchConfigError:
        audited = set()
    changed, _ = _atom_diff_summary(existing_atoms or [], atoms)
    outside = [i for i in changed if audited and i not in audited]
    if outside:
        warn(
            f"atom(s) {outside} changed but were not behind a core rule; the prompt "
            "only allows that for text no atom encodes. Review before trusting."
        )
    if not flagged:
        warn("atoms changed but no review has verdict 'revise'; reviewing the diff is advised.")
    result = apply_changed(atoms, CORE_CHECK_PHASE)
    return {**result, "source": CORE_CHECK_PHASE, "reviews": reviews}


# ── Stage 2 of refine mode: scenario/question (--apply-refine) ─────────────
#
# maybe_write_refine_bundle above is Stage 1: it always writes refine_car
# first (never scenario/question directly), because the rules are checked
# first. --apply-refine DIR is run once refine_car.json has been filled,
# and implements the branch:
#   - rules were actually revised  -> apply them, and UNCONDITIONALLY reset
#     + regenerate scenario/question (vocabulary may have shifted even if
#     the fills looked fine before)
#   - rules were NOT revised       -> the issue must be elsewhere; write
#     symmetric refine_scenario / refine_question prompts instead, reusing
#     the SAME refine_targets diagnostic Stage 1 used.


def _split_phase_prompt_file(bundle_dir: Path, phase: str) -> tuple[str, dict[str, Any]]:
    """Recover (system_prompt, user_payload) from an already-written
    {phase}.prompt.txt.

    Exactly inverts _write_isolated_phase_pack's construction:
        file_text = header + "="*72 + "\n\n" + combined + "\n"
        combined  = f"{system_prompt}\n\nINPUT:\n{json.dumps(user_payload)}"
    (see _combined_live_message). Used to (a) recover the original
    refine_targets from refine_car.prompt.txt, and (b) recover the
    original scenario/question system prompt to build on for Stage 2,
    without needing either persisted anywhere else.
    """
    path = Path(bundle_dir) / f"{phase}.prompt.txt"
    if not path.exists():
        raise BenchConfigError(f"ERROR: {path} not found.")
    text = path.read_text(encoding="utf-8")
    header_sep = "=" * 72 + "\n\n"
    sep_idx = text.find(header_sep)
    combined = text[sep_idx + len(header_sep):] if sep_idx != -1 else text
    combined = combined.rstrip("\n")
    marker = "\n\nINPUT:\n"
    idx = combined.rfind(marker)
    if idx == -1:
        raise BenchConfigError(
            f"ERROR: {path} does not contain the expected INPUT marker "
            "(was it hand-edited?)."
        )
    system_prompt = combined[:idx]
    try:
        payload = json.loads(combined[idx + len(marker):])
    except json.JSONDecodeError as exc:
        raise BenchConfigError(f"ERROR: could not parse INPUT JSON in {path}: {exc}") from exc
    return system_prompt, payload


def build_refine_addendum(phase: str) -> str:
    """Appended to the ORIGINAL {phase}.prompt.txt (scenario or question) to
    turn it into a Stage 2 refine prompt.

    Reuses the exact original phase prompt as the base — recovered fresh
    via _split_phase_prompt_file — rather than re-deriving its schema,
    since the exact required shape (has_groups True/False; the full
    permission-vs-ban / speech-act rules for question) depends on which
    prompt variant this particular bundle actually used. Reading it back
    guarantees the refine response has to satisfy the SAME contract the
    original fill did.

    Reached ONLY when Stage 1 (refine_car, via apply_refine_bundle)
    determined the rules were NOT the problem — i.e. refine_car.json's
    atoms were identical to formalize_car.json's. That is the specific
    claim this addendum tells the model: a rules-side fix was already
    ruled out, so it should seriously consider revising {phase}.
    """
    if phase == "scenario":
        phase_specific = (
            "     - A fact stated in the scenario text was not asserted at "
            "all, was asserted with the wrong polarity, or an outcome/"
            "action symbol was wrongly asserted as a bare fact (only facts "
            "explicitly stated may be asserted).\n"
        )
    else:
        phase_specific = (
            "     - The wrong outcome symbol was selected as the "
            "conclusion, `matched` was set incorrectly, or the polarity/"
            "speech-act was inverted (e.g. proving must_X answered a "
            "question about may_X).\n"
        )
    return (
        f"\n\n{'=' * 72}\n\n"
        f"ADDENDUM — refine {phase} (Stage 2 of refine mode; read this after "
        "the instructions above, which still define the required output "
        "shape in full)\n\n"
        "Independent SAT/SMT verification of a downstream claim over this "
        "policy found the problem(s) given below as INPUT.refine_targets "
        "(a list of {rule_id, reason}). A prior attempt to fix this by "
        "revising the RULES (formalize_car) found the rules were NOT at "
        f"fault — the atoms were returned unchanged — so this problem may "
        f"instead stem from how {phase} was translated.\n\n"
        f"You are additionally given INPUT.existing_{phase} — the {phase} "
        "content previously submitted, in the exact shape the instructions "
        "above define.\n\n"
        "Your task:\n"
        f"  1. Re-read each refine_targets reason and ask: could this stem "
        f"from how {phase} was translated? In particular:\n"
        f"{phase_specific}"
        f"  2. If yes for at least one target: revise ONLY what's needed to "
        f"fix it, following the instructions above exactly, and return the "
        f"FULL corrected {phase} content (not a diff).\n"
        f"  3. If no — the {phase} translation looks correct by the rules "
        f"above and the issue must lie elsewhere — return "
        f"INPUT.existing_{phase} UNCHANGED, byte-for-byte. Do NOT add any "
        f"field that the {phase} schema above does not define: the schema "
        f"rejects unknown fields, and refine_{phase}.json must remain usable "
        f"as a drop-in replacement for {phase}.json.\n"
        f"  4. Write JSON only into refine_{phase}.json — no markdown "
        "fences, no commentary outside the JSON object.\n"
    )


def write_refine_bundle_for_phase(
    bundle_dir: Path,
    *,
    phase: str,
    targets: list[dict[str, str]],
    proposal_id: str,
) -> dict[str, Any]:
    """Write refine_{phase}.prompt.txt + placeholder + isolated zip for
    Stage 2 of refine mode. `phase` is "scenario" or "question".
    """
    if phase not in ("scenario", "question"):
        raise BenchConfigError(f"ERROR: write_refine_bundle_for_phase: unknown phase {phase!r}")
    bundle_dir = Path(bundle_dir)
    existing_content_path = bundle_dir / f"{phase}.json"
    if not _phase_filled(existing_content_path):
        raise BenchConfigError(
            f"ERROR: {existing_content_path} is missing or still a "
            "placeholder — nothing to refine."
        )
    original_system_prompt, _original_payload = _split_phase_prompt_file(bundle_dir, phase)
    existing_content = _read_json_maybe_fenced(existing_content_path)

    system_prompt = original_system_prompt + build_refine_addendum(phase)
    payload = {
        "translator_id": "arc_bench_t0",
        "proposal_id": proposal_id,
        f"existing_{phase}": existing_content,
        "refine_targets": targets,
    }
    manifest = _load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    refine_phase_name = f"refine_{phase}"
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase=refine_phase_name,
        system_prompt=system_prompt,
        user_payload=payload,
        previous_prompt_sha256=(prev_phases.get(refine_phase_name) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, refine_phase_name: pack}
    _save_manifest(bundle_dir, manifest)
    return pack


def apply_refine_bundle(
    bundle_dir: Path,
    *,
    item_id: str,
    formalize_mode: str,
    scenario_text: str,
    question_text: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    norm_doc: Any,
) -> dict[str, Any]:
    """Entry point for --apply-refine DIR: the sequential refine workflow.

    Exactly one Stage-1 fill is applied per call: refine_car.json (a symptom
    was diagnosed) or core_check.json (the rules behind a yes/no were
    audited). --refine-bundle only ever writes one of them per round, and
    retires a fill it did not regenerate; a directory where both are filled
    is refused rather than guessed at.

    refine_car.json:
      1. Rules are checked first: does its atom list differ from
         formalize_car.json's?
      2a. Different (rules were revised): overwrite formalize_car.json
          (backing up the previous version to formalize_car.prev.json),
          then UNCONDITIONALLY reset scenario.json/question.json to
          placeholders and re-run advance_frontier_bundle to recompose the
          module and regenerate fresh scenario/question prompts — even if
          the regenerated prompts would happen to hash identically to the
          old ones. A rule revision can change the module's vocabulary
          (symbol_ids, outcome_candidates, policy_vocabulary) in ways a
          person filling refine_car.json may not realize, and a stale
          scenario/question fill against the OLD vocabulary is never safe
          to reuse regardless of whether this particular edit happened to
          change the resulting prompt text.
      2b. Identical (rules were NOT revised): the rules were not the
          problem. Write refine_scenario.prompt.txt and
          refine_question.prompt.txt (Stage 2, symmetric with refine_car),
          carrying the SAME refine_targets diagnostic recovered from
          refine_car.prompt.txt, so scenario and question can each be
          independently reconsidered as the actual source of the problem.

    core_check.json: identical atoms confirm the audited core encoding and
    end there; changed atoms take branch 2a above.

    Branch 2a consumes the fill it applied (reset to a placeholder), so
    running --apply-refine again cannot re-apply it or, worse, compare it
    against the already-updated atoms and misread that as "rules unchanged".
    """
    bundle_dir = Path(bundle_dir)
    fc_path = bundle_dir / "formalize_car.json"
    refine_path = bundle_dir / "refine_car.json"
    core_path = bundle_dir / f"{CORE_CHECK_PHASE}.json"
    car_filled = _phase_filled(refine_path)
    core_filled = _phase_filled(core_path)
    if car_filled and core_filled:
        raise BenchConfigError(
            f"ERROR: both {refine_path.name} and {core_path.name} are filled. They are "
            "alternative edits of the same formalize_car.json. Reset the one you do not "
            "want to apply (or re-run --refine-bundle, which retires the stale one)."
        )
    if not car_filled and not core_filled:
        raise BenchConfigError(
            f"ERROR: {refine_path} is missing or still a placeholder. "
            f"Fill it from refine_car.prompt.txt first (or fill {core_path.name} "
            f"from {CORE_CHECK_PHASE}.prompt.txt)."
        )
    existing_raw = _read_json_maybe_fenced(fc_path)
    existing_atoms = existing_raw.get("atoms") if isinstance(existing_raw, dict) else None

    def apply_changed(refined_atoms: list[Any], source_phase: str) -> dict[str, Any]:
        print(
            f"  Rules WERE changed by {source_phase}.json "
            f"({len(existing_atoms or [])} -> {len(refined_atoms)} atom(s))."
        )
        backup_path = bundle_dir / "formalize_car.prev.json"
        if backup_path.exists():
            warn(f"Overwriting existing backup {backup_path.name} from a prior refine cycle.")
        if fc_path.exists():
            backup_path.write_text(fc_path.read_text(encoding="utf-8"), encoding="utf-8")
        fc_path.write_text(
            json.dumps({"atoms": refined_atoms}, ensure_ascii=False, indent=2), encoding="utf-8",
        )

        # Unconditionally reset BEFORE re-advancing: the staleness check inside
        # _write_isolated_phase_pack only resets when the regenerated prompt
        # happens to hash differently from before, which is not a strong
        # enough guarantee here (see docstring above).
        _write_phase_placeholder(bundle_dir / "scenario.json", force=True)
        _write_phase_placeholder(bundle_dir / "question.json", force=True)

        advance_frontier_bundle(
            bundle_dir,
            item_id=item_id,
            formalize_mode=formalize_mode,
            scenario_text=scenario_text,
            question_text=question_text,
            proposal_id=proposal_id,
            document_id=document_id,
            span_id=span_id,
            norm_doc=norm_doc,
        )
        # The fill is consumed: it is now formalize_car.json.
        _write_phase_placeholder(bundle_dir / f"{source_phase}.json", force=True)
        print("  Rules were refined — vocabulary may have changed.")
        print("  scenario.json and question.json have been reset; refill them from")
        print("  the newly-written scenario.prompt.txt / question.prompt.txt, then")
        print(f"  re-run --consume-bundle {bundle_dir} (or --refine-bundle).")
        return {"stage": "rules_changed", "backup": str(backup_path)}

    if core_filled:
        return _apply_core_check(
            bundle_dir, existing_atoms=existing_atoms, apply_changed=apply_changed,
        )

    refined_raw = _read_json_maybe_fenced(refine_path)
    refined_atoms = refined_raw.get("atoms") if isinstance(refined_raw, dict) else None
    if refined_atoms is None:
        raise BenchConfigError(f"ERROR: {refine_path} has no 'atoms' list.")

    if refined_atoms == existing_atoms:
        print(
            "  Rules were NOT changed by refine_car.json (identical to "
            "formalize_car.json's atoms)."
        )
        print("  Stage 2: writing symmetric refine_scenario / refine_question prompts.")
        _, refine_car_input = _split_phase_prompt_file(bundle_dir, "refine_car")
        targets = refine_car_input.get("refine_targets") or []
        scenario_pack = write_refine_bundle_for_phase(
            bundle_dir, phase="scenario", targets=targets, proposal_id=proposal_id,
        )
        question_pack = write_refine_bundle_for_phase(
            bundle_dir, phase="question", targets=targets, proposal_id=proposal_id,
        )
        print(f"  Refine-scenario zip:  {scenario_pack['zip']}")
        print(f"  Refine-question zip:  {question_pack['zip']}")
        print("  Fill:                 refine_scenario.json, refine_question.json")
        return {
            "stage": "scenario_question",
            "scenario_pack": scenario_pack,
            "question_pack": question_pack,
        }

    return apply_changed(refined_atoms, "refine_car")


def build_heuristic_sufficiency_rules(module: Any) -> list[Any]:
    """For each outcome symbol governed ONLY by necessity-shaped rules
    (see _necessity_components) -- one or more -- build a single companion
    rule ANDing all their antecedents together and asserting sufficiency:
    (X_1 ∧ X_2 ∧ ...) IMPLIES Y. Recovers "the stated criteria are also
    sufficient" as an explicit, separately-tagged, lower-confidence rule.

    This is Option 3 from the recall discussion: a "must: A. B." sentence
    only licenses necessity (¬(A∧B) → ¬outcome) -- there could be other
    unstated requirements, so a positive ("yes") proof is never available
    from that rule alone (e.g. "paid Income Tax = True" still can't prove
    a donor may claim back a refund, since the antecedent being false is
    the only thing the rule says anything about). Rather than silently assuming
    completeness (which would reopen exactly the soundness question this
    session's fixes have been closing), the companion rule is built but
    never used in the primary verification pass -- see main()'s Phase 3
    handling, which only consults it as an explicit, separately-reported
    second pass when the primary (sound) pass comes back inconclusive, and
    reports the result as a distinct verdict tier rather than a plain PASS.

    Scoped conservatively: fires when EVERY rule governing that outcome
    symbol is necessity-shaped -- i.e. nothing else in the evidence spans
    already shows there's a *different kind* of information for this
    symbol (a plain sufficiency rule from unrelated "if" text, a
    "prohibits"/"exception" rule signalling alternative pathways, etc).
    Multiple necessity rules for the SAME symbol are common and expected
    -- GOV.UK eligibility criteria routinely get split across several
    "must:" sentences that Phase 1 composes as separate rules (e.g. a
    donor-refund policy might have exactly two: "The donor must: have paid
    ..." and "The donor must: have paid the same amount..."). Requiring exactly one governing rule
    would treat that ordinary split as a red flag and never fire on the
    single most common shape this feature exists for. What actually
    signals "there's more to the story" is a governing rule that ISN'T
    necessity-shaped -- that's still a hard block, unchanged from before.

    This doesn't make the assumption "safe" in any absolute sense (the
    evidence spans themselves are a partial slice of a larger source
    page), just narrower than "no other information exists for this
    symbol at all," which was too strict to fire on the common case.
    """
    # A necessary condition is not evidence that it is sufficient.  Earlier
    # benchmark runs exposed this optional guessed direction as
    # PASS_HEURISTIC; even with a label, such a result is an unsupported
    # affirmative answer.  Keep this function as a compatibility no-op for
    # callers/imports, but never synthesize a rule from missing information.
    return []

    from app.dsl.ast import Expr, Rule  # noqa: PLC0415

    # Group every rule by which symbol(s) it governs as a consequent.
    rules_by_symbol: dict[str, list[Any]] = {}
    for rule in module.rules:
        assertion = rule.assertion
        consequent = (
            assertion.consequent if assertion.op.value == "implies" else assertion
        )
        for sid in _collect_symbol_ids(consequent):
            rules_by_symbol.setdefault(sid, []).append(rule)

    heuristic_rules: list[Any] = []
    for symbol_id, governing_rules in rules_by_symbol.items():
        components = [_necessity_components_for_rule(r) for r in governing_rules]
        if any(c is None for c in components):
            # At least one governing rule is NOT necessity-shaped -- a
            # real signal of a different kind of information for this
            # symbol (a separate sufficiency/if rule, an exception, an
            # alternative pathway). Block entirely, as before.
            continue
        antecedents = [c[0] for c in components]
        consequents = [c[1] for c in components]
        # All governing rules should be asserting the same outcome symbol
        # via a structurally-identical consequent (typically a bare
        # ref(symbol_id)) -- if they don't agree, don't guess at how to
        # combine them.
        first_cons_ids = _collect_symbol_ids(consequents[0])
        if any(_collect_symbol_ids(c) != first_cons_ids for c in consequents[1:]):
            continue
        combined_antecedent = (
            antecedents[0] if len(antecedents) == 1
            else Expr(op="and", args=tuple(antecedents))
        )
        source_ids = "+".join(r.rule_id for r in governing_rules)
        source_names = "; ".join(r.name for r in governing_rules)
        heuristic_rules.append(
            Rule(
                rule_id=f"{source_ids}-heuristic",
                name=f"[heuristic — treats stated criteria as complete] {source_names}",
                assertion=Expr(op="implies", antecedent=combined_antecedent, consequent=consequents[0]),
                provenance=tuple(p for r in governing_rules for p in r.provenance),
            ),
        )
    return heuristic_rules


def _raw_formalize(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    evidence_text: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
) -> Any:
    """Call LLM directly (no output_schema) for Phase 1 and parse the result."""
    from app.llm.schemas import PolicyUnitEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    user_payload = {
        "proposal_id":  proposal_id,
        "proposer_id":  "arc_bench",
        "document_id":  document_id,
        "span_ids":     [span_id],
        "text":         evidence_text,
    }

    content = _raw_call(
        raw_client,
        model=model,
        system_prompt=build_policy_unit_prompt(),
        user_payload=user_payload,
        timeout=timeout,
        trace_label="formalize",
        run_dir=run_dir,
        call_counter=call_counter,
        replay_dir=replay_dir,
        response_schema=PolicyUnitEnvelope,
    )

    # Normalize before validation: patch 'fragment'→'text' in unsupported_fragments
    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        err(f"Formalization response is not valid JSON: {exc}")
        raise
    _normalize_raw(raw_dict)
    content = json.dumps(raw_dict, ensure_ascii=False)

    try:
        envelope = PolicyUnitEnvelope.model_validate_json(content)
    except ValidationError as exc:
        err("Formalization response failed schema validation:")
        for e in exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        raise

    return envelope



# ── Phase 1 formalize modes: preprocess (multi-query) + optional repair ───────


def _raw_formalize_car_monolithic(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    evidence_text: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
) -> Any:
    """CAR atoms in one call: same relation_expr necessity guarantees as
    preprocess mode, same one-call-per-span cost as monolithic mode.

    Reuses CAR_LIST_PROMPT / AtomListEnvelope / atom_to_answer_dict from
    app.llm.services (the same production monolithic-CAR path,
    PolicyUnitFormalizationService.propose_via_car_monolithic) and
    compose_envelope_from_atoms from app.policy_builder.relation_rules, so
    this mode can't drift from what production actually runs.
    """
    from app.llm.schemas import AtomEnvelope, AtomListEnvelope, PolicyUnitEnvelope  # noqa: PLC0415
    from app.llm.services import CAR_LIST_PROMPT, atom_to_answer_dict  # noqa: PLC0415
    from app.policy_builder.relation_rules import compose_envelope_from_atoms  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    user_payload = {
        "text": evidence_text,
        "known_labels": {"conditions": [], "actions": []},
    }

    content = _raw_call(
        raw_client,
        model=model,
        system_prompt=CAR_LIST_PROMPT,
        user_payload=user_payload,
        timeout=timeout,
        trace_label="formalize_car",
        run_dir=run_dir,
        call_counter=call_counter,
        replay_dir=replay_dir,
        response_schema=AtomListEnvelope,
    )

    try:
        atom_list = AtomListEnvelope.model_validate_json(content)
    except (ValidationError, json.JSONDecodeError) as first_exc:
        # Deterministic coerce before giving up. Gemma 12B often emits empty
        # content, markdown, or {conditions, actions} lists instead of
        # {"atoms": [...]}; coerce + JSON salvage recover those without a
        # second call. An LLM repair pass is the fallback for local models
        # when coerce still can't make an envelope -- car_monolithic used to
        # abort the item instead, which zeroed a 285-item Gemma run.
        candidate = _extract_json_value(content)
        if candidate is None:
            try:
                candidate = json.loads(content) if content else None
            except json.JSONDecodeError:
                candidate = content
        atom_list = None
        dropped = 0
        if isinstance(candidate, (dict, list)):
            coerced = _coerce_atom_list_envelope(candidate)
            try:
                atom_list = AtomListEnvelope.model_validate(coerced)
            except ValidationError:
                kept, dropped = _partial_validate_atoms(coerced, AtomEnvelope, ValidationError)
                if kept:
                    atom_list = AtomListEnvelope(atoms=kept)
        if atom_list is None and _LLM_PROVIDER_NAME == "ollama":
            err(
                "CAR atom-list failed schema validation; "
                "trying one local-model repair call …"
            )
            try:
                repair_content = _raw_call(
                    raw_client,
                    model=model,
                    system_prompt=build_atom_list_repair_prompt(),
                    user_payload={
                        "original_text": evidence_text,
                        "candidate_atoms": candidate if candidate is not None else content,
                        "validation_error": str(first_exc)[:1500],
                    },
                    timeout=timeout,
                    trace_label="formalize_car_repair",
                    run_dir=run_dir,
                    call_counter=call_counter,
                    replay_dir=replay_dir,
                    response_schema=AtomListEnvelope,
                )
                repair_candidate = _extract_json_value(repair_content)
                if repair_candidate is None:
                    repair_candidate = json.loads(repair_content)
                coerced = _coerce_atom_list_envelope(repair_candidate)
                try:
                    atom_list = AtomListEnvelope.model_validate(coerced)
                except ValidationError:
                    kept, dropped = _partial_validate_atoms(
                        coerced, AtomEnvelope, ValidationError
                    )
                    if kept:
                        atom_list = AtomListEnvelope(atoms=kept)
            except Exception as repair_exc:
                err(f"CAR atom-list repair failed: {repair_exc}")
        if atom_list is None:
            err("CAR atom-list response failed schema validation:")
            errors = getattr(first_exc, "errors", None)
            if callable(errors):
                for e in first_exc.errors():
                    loc = " → ".join(str(x) for x in e["loc"])
                    print(f"    [{loc}]  {e['msg']}")
            else:
                print(f"    {first_exc}")
            raise
        if dropped:
            print(
                f"    → recovered via deterministic coerce, {dropped} atom(s) "
                "individually dropped (see _coerce_atom_list_envelope / "
                "_partial_validate_atoms)"
            )
        else:
            print("    → recovered via deterministic coerce (see _coerce_atom_list_envelope)")

    print(f"    → {len(atom_list.atoms)} atom(s) extracted in one call")
    atoms = [atom_to_answer_dict(atom) for atom in atom_list.atoms]
    composed = compose_envelope_from_atoms(
        atoms, proposal_id=proposal_id, document_id=document_id,
        span_id=span_id, proposer_id="arc_bench",
    )
    return PolicyUnitEnvelope.model_validate(composed)


# ── Composition validation (preprocess mode, --validate-composition) ──────────

def _raw_validate_composition_node(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    node_path: str,
    node_surface: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
    canonical_condition_id: Any = None,
    canonical_action_id: Any = None,
) -> dict[str, Any]:
    """Independently (re-)formalize one discourse-tree node's full surface
    text, for comparison against however preprocess mode's bottom-up
    per-leaf-then-compose pipeline formalized that same span.

    Deliberately reuses the exact CAR_LIST_PROMPT / AtomListEnvelope /
    compose_envelope_from_atoms path car_monolithic mode already uses (see
    _raw_formalize_car_monolithic) rather than a bespoke prompt, so a
    disagreement means something about the *comparison*, not about two
    independently-invented formalization strategies. canonical_condition_id
    / canonical_action_id should be the SAME callables the main run passed
    to compose_envelope_from_trees, so matching English labels land on the
    same symbol_ids on both sides instead of drifting into incomparable
    strings that look like a disagreement but aren't.

    Two known characteristics of what this can and can't meaningfully catch,
    both inherent to the atom-list representation itself, not bugs in this
    function -- see --validate-composition's own caveat and
    _raw_formalize_preprocess's "not_comparable" handling at the call site:
      - A span with no action of its own (most conjunction nodes that only
        build up an antecedent) can never produce a rule here at all --
        compose_envelope_from_atoms only emits a rule from a condition+
        action pair. Reported as not-comparable, not a disagreement.
      - A span with several conditions and ONE action (e.g. "A and B, must
        C") may come back as several independent atoms, each its own
        condition-enables-action rule, which is NOT the same claim as one
        rule with a conjunctive antecedent (A alone sufficient vs. A-and-B
        jointly required are genuinely different statements) -- a
        disagreement here may be surfacing a real strategic difference in
        how the two formalization paths handle compound antecedents, not
        necessarily an extraction error in either one. Interpret
        accordingly rather than assuming the tree-composed side is always
        the ground truth.

    Returns {"ok": bool, "assertions": list[Expr dict], "error": str|None,
    "repaired": bool, "atoms_dropped": int}. "repaired" is True only when
    the first AtomListEnvelope response failed schema validation AND a
    deterministic coerce (_coerce_atom_list_envelope) couldn't rescue it
    either, so a second LLM call (see build_atom_list_repair_prompt) was
    actually spent -- a malformed-but-coerced response still reports
    "repaired": False, same as a clean first try, since no second call was
    made either way. "atoms_dropped" is the count of individual atoms lost
    to per-atom validation after coercion (see _partial_validate_atoms) --
    nonzero only when the whole-list validate still failed post-coerce but
    SOME atoms were individually salvageable, so this happened without a
    second call either. Together these three distinguish "worked first
    time", "fixed for free" (repaired=False, atoms_dropped=0), "fixed for
    free but lost some atoms" (repaired=False, atoms_dropped>0), and
    "needed a second call to work at all" (repaired=True) -- which matters
    for judging how much this feature actually costs in practice. Never
    raises: this pass is diagnostic (see
    --validate-composition) and a malformed/unparseable validator response
    -- even after the repair retry -- must not take down a run that would
    otherwise have succeeded; it's reported via "error" instead, same
    spirit as the atom-parse-failure fallback a few hundred lines up in
    _raw_formalize_preprocess.
    """
    from app.llm.schemas import AtomEnvelope, AtomListEnvelope, PolicyUnitEnvelope  # noqa: PLC0415
    from app.llm.services import CAR_LIST_PROMPT, atom_to_answer_dict  # noqa: PLC0415
    from app.policy_builder.relation_rules import compose_envelope_from_atoms  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    user_payload = {
        "text": node_surface,
        "known_labels": {"conditions": [], "actions": []},
    }
    compose_kwargs: dict[str, Any] = {}
    if canonical_condition_id is not None:
        compose_kwargs["canonical_condition_id"] = canonical_condition_id
    if canonical_action_id is not None:
        compose_kwargs["canonical_action_id"] = canonical_action_id

    repaired = False
    atoms_dropped = 0
    try:
        content = _raw_call(
            raw_client,
            model=model,
            system_prompt=CAR_LIST_PROMPT,
            user_payload=user_payload,
            timeout=timeout,
            trace_label=f"validate_composition_{node_path or 'root'}",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=AtomListEnvelope,
        )
        try:
            atom_list = AtomListEnvelope.model_validate_json(content)
        except ValidationError as first_exc:
            # candidate_atoms falls back to the raw string when content
            # wasn't even valid JSON, so whichever path below needs it
            # (coerce or repair) still sees exactly what the model
            # actually said rather than nothing.
            try:
                candidate_atoms = json.loads(content)
            except json.JSONDecodeError:
                candidate_atoms = content

            # Deterministic coerce FIRST -- free, and per
            # build_atom_list_repair_prompt's docstring the vast majority
            # of these failures are the same well-characterized shape
            # mistake every time (see _coerce_atom_list_envelope). Only
            # fall through to a second LLM call (a full generation, not a
            # local fix) when coerce genuinely can't make sense of it.
            atom_list = None
            dropped = 0
            if isinstance(candidate_atoms, (dict, list)):
                coerced = _coerce_atom_list_envelope(candidate_atoms)
                try:
                    atom_list = AtomListEnvelope.model_validate(coerced)
                except ValidationError:
                    # Coercion reshaped every atom it could, but the WHOLE
                    # list still doesn't validate -- see
                    # _partial_validate_atoms's docstring for why
                    # pydantic's own per-atom error, not another
                    # whole-list attempt, is what should decide each
                    # atom's fate from here. Only atoms that STILL don't
                    # validate individually are lost; if any survive,
                    # that's a real (if partial) recovery -- no repair
                    # call needed.
                    kept, dropped = _partial_validate_atoms(coerced, AtomEnvelope, ValidationError)
                    if kept:
                        atom_list = AtomListEnvelope(atoms=kept)

            if atom_list is not None:
                repaired = False
                atoms_dropped = dropped
                if dropped:
                    print(
                        f"    → recovered via deterministic coerce, {dropped} "
                        "atom(s) individually dropped (see _coerce_atom_list_envelope "
                        "/ _partial_validate_atoms)"
                    )
            else:
                # Single repair retry -- mirrors the Phase 2a
                # scenario-encoding repair fallback (see
                # build_phase2_repair_prompt's call site) in shape, but
                # with a purpose-built prompt: see
                # build_atom_list_repair_prompt's docstring for why (this
                # is a narrow, well-characterized shape mistake, not
                # open-ended content repair).
                repair_payload = {
                    "original_text": node_surface,
                    "candidate_atoms": candidate_atoms,
                    # first_exc.json() (pydantic's own JSON-safe error
                    # serialization), NOT first_exc.errors() directly -- the
                    # latter can embed a non-JSON-serializable ValueError in
                    # ctx.error for a custom-validator-raised error, which
                    # would crash THIS repair pass before the repair LLM call
                    # ever went out (see the identical comment at the Phase
                    # 2a repair call site).
                    "validation_error": json.loads(first_exc.json()),
                }
                repair_content = _raw_call(
                    raw_client,
                    model=model,
                    system_prompt=build_atom_list_repair_prompt(),
                    user_payload=repair_payload,
                    timeout=timeout,
                    trace_label=f"validate_composition_repair_{node_path or 'root'}",
                    run_dir=run_dir,
                    call_counter=call_counter,
                    replay_dir=replay_dir,
                    response_schema=AtomListEnvelope,
                )
                atom_list = AtomListEnvelope.model_validate_json(repair_content)
                repaired = True
        atoms = [atom_to_answer_dict(atom) for atom in atom_list.atoms]
        composed = compose_envelope_from_atoms(
            atoms,
            proposal_id=proposal_id,
            document_id=document_id,
            span_id=span_id,
            proposer_id="arc_bench_validator",
            **compose_kwargs,
        )
        PolicyUnitEnvelope.model_validate(composed)  # sanity check only; result unused
    except (MemoryError, RecursionError):
        raise
    except Exception as exc:  # noqa: BLE001 -- diagnostic pass, must never take the run down
        return {
            "ok": False, "assertions": [], "error": f"{type(exc).__name__}: {exc}",
            "repaired": repaired, "atoms_dropped": atoms_dropped,
        }

    assertions = [
        r["assertion"] for r in composed.get("rules", [])
        if isinstance(r, dict) and r.get("assertion")
    ]
    return {
        "ok": True, "assertions": assertions, "error": None,
        "repaired": repaired, "atoms_dropped": atoms_dropped,
    }


def _should_validate_composition_node(leaf_count: int, max_leaves: int) -> bool:
    """Whether a node is simple enough for --validate-composition to call
    the LLM on at all (see --validate-composition-max-leaves).

    A node combining more than max_leaves atomic per-clause answers has
    its surface text span several loosely-related facts (a long run-on
    policy sentence bundling a decision, a procedural step, and a
    conditional aside is a real example, not a hypothetical -- see
    _raw_validate_composition_node's docstring), and the CAR-atom-list
    model the validator re-formalizes through naturally wants to emit one
    atom per distinct fact there, which reliably diverges in SHAPE (not
    necessarily content) from the tree's single combined Expr. Skipping
    the LLM call for these nodes entirely -- rather than calling it and
    reporting a disagreement neither side is actually wrong about -- both
    cuts real cost and keeps agree/disagree meaning what it says.
    """
    return leaf_count <= max_leaves


def _composition_node_status(
    *, validator_ok: bool, not_comparable: bool, agrees: bool,
) -> str:
    """Classify a validated (non-skipped) node: 'validator_error',
    'not_comparable', 'agree', or 'disagree'. Pure and separate from
    _should_validate_composition_node (the skip gate, checked earlier and
    before ever calling the LLM) so each decision is independently
    testable rather than tangled into one branchy block inline in
    _raw_formalize_preprocess's validation loop.
    """
    if not validator_ok:
        return "validator_error"
    if not_comparable:
        return "not_comparable"
    return "agree" if agrees else "disagree"


def _clean_composition_surface(surface: str, *, list_item_break: str) -> str:
    """Replace the discourse parser's internal LIST_ITEM_BREAK marker
    (U+E000, a genuine list-item boundary awaiting proper list-splitting
    elsewhere in discourse.py) with a plain space.

    node.surface retains this marker -- every OTHER place that sends a
    node's text to an LLM (trees_to_llm_jobs's own per-leaf job/prompt
    construction) already does this replacement before using the text;
    --validate-composition's validator call was, for a while, the one path
    that didn't, so it was sending the model raw, unrendered private-use
    codepoints sitting where a paragraph or list break should be.
    Confirmed live: several real disagreements' surface text had a literal
    "\\ue000" mid-sentence, which very plausibly confused both the
    validator's own reading of the text and, more subtly, this function's
    caller (leaf_count reflects the discourse tree's boundaries, not
    whatever an LLM reading the marker as a stray token might infer).
    Extracted as its own function -- despite being a single .replace()
    call -- specifically so it has a name and is unit-testable on its own,
    rather than an inline call buried in _raw_formalize_preprocess's
    validation loop where a regression could only be caught by a full,
    heavily-mocked end-to-end run.
    """
    return surface.replace(list_item_break, " ")


def _fold_assertions_to_expr(assertions: list[dict]) -> dict | None:
    """AND together zero or more rule assertions into one comparable Expr.

    Every rule's real content lives in "assertion" (guard is always the
    trivial True in both compose_envelope_from_trees's emit_rule_for and
    compose_envelope_from_atoms -- see either function), so this is the
    correct fold: no rules -> None (nothing asserted), one rule -> that
    assertion as-is, several -> their conjunction, matching how a single
    discourse-tree node's surface text is "one or more things jointly
    asserted by this span."
    """
    clean = [a for a in assertions if isinstance(a, dict)]
    if not clean:
        return None
    if len(clean) == 1:
        return clean[0]
    return {"op": "and", "args": clean}


def _compare_composition_exprs(composed: dict | None, validated: dict | None) -> bool:
    """True if two raw Expr dicts are equivalent up to canonicalize_expr.

    Structural equivalence (commutative reordering, double-negation
    elimination, comparison-direction normalization, EQ/NE ordering) via
    the SAME canonicalize_expr/semantic_hash already used elsewhere in this
    codebase -- not full logical/semantic equivalence (e.g. this will not
    recognize p_or_q as equivalent to not(not_p_and_not_q)). Two Nones
    (neither side asserted anything for this node) count as agreeing.
    """
    from app.dsl.ast import Expr  # noqa: PLC0415
    from app.dsl.canonicalize import canonicalize_expr, semantic_hash  # noqa: PLC0415

    if composed is None and validated is None:
        return True
    if composed is None or validated is None:
        return False
    try:
        a = canonicalize_expr(Expr.model_validate(composed))
        b = canonicalize_expr(Expr.model_validate(validated))
    except Exception:  # noqa: BLE001 -- malformed Expr shape counts as a mismatch, not a crash
        return False
    return semantic_hash(a) == semantic_hash(b)


def build_atom_prompt() -> str:
    """Prompt: English clause → Condition / Action / Relation (NOT full Expr rules).

    The LLM only names the *what*. The preprocessor tree already encodes the
    discourse relation (if / before / unless / …). A later deterministic pass
    turns Condition + Action + Relation into PolicyUnit rules and symbol_ids,
    which eliminates synonym loops (got_consent vs has_consent) and nested
    implies on antecedent leaves.
    """
    return "\n".join([
        "You extract structured POLICY ATOMS from ONE English clause.",
        "Do NOT write rules, Expr trees, or symbol_id values.",
        "Do NOT invent implications — the discourse relation is supplied by INPUT.",
        "",
        "Return exactly this JSON shape:",
        "{",
        '  "kind": "condition" | "action" | "procedure" | "mixed",',
        '  "condition": null | {',
        '    "label": "<short English fact, positive form>",',
        '    "polarity": "positive" | "negative",',
        '    "group": null | {',
        '      "role_label": "<e.g. \'people named on the expedition permit\', \'crew leads\'>",',
        '      "attribute_label": "<short Bool fact per member, e.g. \'has consented\'>"',
        "    }",
        "  },",
        '  "action": null | {',
        '    "label": "<short English action/outcome>",',
        '    "modality": "may" | "must" | "must_not",',
        '    "group": null | { ...same shape as above... }',
        "  },",
        '  "relation": null | "necessary" | "enables" | "prohibits"',
        '            | "alternative" | "exception" | "obligation",',
        '  "unsupported": null | {"text": "<clause>", "reason": "<why>"}',
        "}",
        "",
        "Definitions:",
        "  condition — a yes/no fact the policy tests (consent obtained, age ≥ 18, …).",
        "    Always positive label, negation goes in polarity.",
        '    "you cannot obtain a sponsor" → {"label": "sponsor obtained", "polarity": "negative"}',
        "  action — the governed permission/obligation/decision/status outcome.",
        "    Label is always positive; put prohibition in modality=must_not, never in the label.",
        '    "you can reclaim travel costs" → {"label": "reclaim travel costs", "modality": "may"}',
        '    "no stipend is payable to you" → {"label": "receive a stipend", "modality": "must_not"}',
        '    "you will be issued a kit" → {"label": "receive a kit", "modality": "must"}',
        "  group — ONLY for an UNFIXED NUMBER of people by role (\"everyone named on",
        "    the permit\", \"any co-signer\"), not a single fixed party (\"the applicant\"",
        "    stays plain). label/polarity/modality still describe the AGGREGATE fact",
        "    (\"everyone named on the permit has signed\"); group is attached",
        "    structure, not a replacement. Set on whichever side the quantified role appears.",
        "  relation — ONLY when role=root AND the clause states a full conditional (if X",
        "    then Y) or a bare universal categorical (All X are Y, Every X is Y, All",
        "    employees must …). Otherwise null. necessary = X required for Y but maybe not",
        "    sufficient (need X before Y, Y only if X). enables = X sufficient for Y (if X",
        "    then Y, Y provided/because X, All X are Y). A bare \"All X are Y\" is enables,",
        "    not necessary, even though X is loosely \"required\" — necessary needs its own",
        "    cue (\"X only if Y\", \"need Y before X\"). \"No exceptions to All X are Y\" stays",
        "    null (the categorical already covers it), not necessary.",
        "",
        "  Three mistakes seen in practice, worth contrasting directly:",
        "",
        "  (1) WRONG TYPE on an otherwise-correct root atom — same sentence shape,",
        "    sampling variance flips enables and necessary:",
        '    "All men are mortal." (role=root)',
        '    WRONG:   relation: "necessary"   ← composes to NOT man IMPLIES NOT mortal —',
        "             affirms the converse (i.e. implies only men are mortal), a",
        "             fallacy the source never states.",
        '    CORRECT: relation: "enables"      ← man IMPLIES mortal, the actual claim.',
        "    Cue: a bare All X are Y is sufficiency, not necessity, even though X is",
        "    loosely \"required\" for Y. Necessity needs its OWN cue in the text.",
        "",
        "  (2) WRONG ROLE — filling relation on a non-root atom because the clause still",
        "    sounds conditional, ignoring what INPUT.role says:",
        '    "you satisfy the entry requirements" (role=antecedent)',
        '    WRONG:   relation: "necessary"   ← role is antecedent, not root; not yours',
        "             to fill here no matter how the clause reads.",
        "    CORRECT: relation: null           ← the parent already carries the",
        "             conditional; your job here is kind=condition only.",
        "",
        "  (3) SCOPE ATOM MISSING HALF ITS CONTENT — role=scope categorical (see Role →",
        "    scope (a) below) extracted as only a condition or only an action, silently",
        "    dropping the entire rule — the single most common of these three:",
        '    "reptiles have fur." (role=scope, parent_connectors=["No"])',
        '    WRONG:   {"condition": {"label": "has fur", "polarity": "negative"},',
        '              "action": null, "relation": null}',
        '             ← loses "is a reptile" completely; nothing links "has fur" to',
        "             reptiles at all, so this composes to zero rules.",
        '    CORRECT: {"condition": {"label": "is a reptile", "polarity": "positive"},',
        '              "action": {"label": "have fur", "modality": "must"},',
        '              "relation": "enables"}',
        '             ← composes to "is a reptile IMPLIES NOT have fur"; the point is',
        "             that BOTH sides must be present, not the exact polarity placement.",
        "",
        "  (4) PURPOSE CLAUSE MISREAD AS AN UNCONDITIONAL RULE — a clause that explains WHY",
        "    a requirement exists, or what a thing already established elsewhere",
        "    accomplishes, extracted as if it were itself a fresh, unconditional",
        "    obligation. A document's actual mandate can sit in one sentence while a",
        "    later sentence only explains that mandate's purpose (synthetic example,",
        "    not from any real policy):",
        '    "The induction session helps new keepers settle an animal safely during',
        '    the first fortnight." (role=root)',
        '    WRONG:   {"kind": "action", "condition": null,',
        '              "action": {"label": "attend induction session", "modality": "must"},',
        '              "relation": "enables"}',
        '             ← composes to "TRUE IMPLIES must attend induction session": an',
        "             obligation true for EVERY reader regardless of any exemption stated",
        "             elsewhere in the same document, because nothing about THIS sentence",
        "             was ever conditional to begin with — the antecedent was invented,",
        "             not read.",
        '    CORRECT: {"kind": "procedure", "condition": null, "action": null,',
        '              "relation": null,',
        '              "unsupported": {"text": "The induction session helps new keepers',
        '             settle an animal safely during the first fortnight.",',
        '              "reason": "explains what the session accomplishes; states no',
        '             obligation of its own"}}',
        '             ← the real "you must attend an induction session" mandate, if it',
        "             appears as its own clause elsewhere in the document, still gets its",
        "             own atom from that clause — this fix is about not ALSO minting a",
        "             second, spurious, unconditional copy of it from a sentence that",
        "             was only ever describing the first one.",
        "    Cue: does the clause itself tell the reader what they must/may/must not do,",
        "    or does it describe what an already-established requirement is FOR, or",
        "    ensures, or is designed to do? \"Makes sure\", \"ensures\", \"is designed to\",",
        "    \"is there so that\" introduce purpose, not obligation.",
        "",
        "  procedure — forms, URLs, filing steps, OR a clause that only explains why a",
        "    rule exists / what it accomplishes rather than stating one itself (see mistake",
        "    4 above) → kind=procedure, condition/action/relation all null, unsupported set.",
        "",
        "Role (from INPUT) — honour strictly; treat an unfamiliar role like \"root\" (judge",
        "from the clause) rather than guessing condition/action:",
        "  antecedent / exception → condition only.",
        "  consequent / example → action only.",
        "  general → for-example/list heads: emit NOTHING (the example leaf carries the",
        "    real action — don\'t turn \"make important decisions\" into must_*).",
        "  scope → the BODY a quantifier ranges over (parent started with all/every/",
        "    any/no(body) …). Two shapes hide behind this one role — default to (a) unless",
        "    the clause is clearly a role-group\'s own stated action/status:",
        "    (a) CATEGORICAL IMPLICATION — quantified target is a plain category (men,",
        "    reptiles, snakes, …); the clause states what\'s true of every member — really",
        "    \"if [category] then [predicate]\" with the category itself omitted because",
        "    the quantifier word already named it (see mistake 3 above for the full",
        "    worked example). Extract a FULL condition+action PAIR: condition = the",
        "    category itself, action = the predicate, relation = enables for a bare",
        "    All/No (negate the condition\'s polarity for \"No\"). NEVER return only one",
        "    side — confirmed: half these clauses compose to zero rules today from",
        "    single-side extraction.",
        "    (b) GROUP-QUANTIFIED FACT — quantified target is a per-scenario role, not a",
        "    category (\"everyone named on the expedition permit\", \"any co-signer\"), and",
        "    the clause states something members DO or HOLD, not what membership entails",
        "    (\"everyone named on the permit has signed\") — single",
        "    condition/action WITH group set (see Definitions → group), same as before.",
        "    If unsure which shape applies, prefer (a) — an omitted rule is worse than an",
        "    unnecessary group attribute.",
        "  list_item / conjunct / disjunct / child / root → judge from the clause itself,",
        "    like root; relation only applies to root if self-contained.",
        "",
        "Hard constraints:",
        "  • Complete policy units only: every atom must be a full, source-grounded",
        "    normative unit. NEVER emit truncated sentence fragments or mid-phrase",
        "    cutoffs (bad: \"take rule\", \"have happened on or after 6 April\",",
        "    \"applicant child dies before they turn 18,\"). Skip or mark",
        "    kind=procedure+unsupported instead of inventing a broken atom.",
        "  • Labels are SHORT (2–7 words), stable English — NOT snake_case ids. A",
        "    condition label MAY be longer only when encoding a Boolean combination",
        "    (disjunction/conjunction) that belongs in one atom. Labels must be",
        "    grammatical and self-contained.",
        "  • Action labels always positive; never put \"not\" in a label.",
        "  • CRITICAL label reuse: reuse INPUT.known_labels wording exactly",
        "    (conditions/actions/groups). Do NOT invent a synonym for the same",
        "    fact or permission (e.g. do not emit both \"take Parental Bereavement",
        "    Leave\" and \"take Parental Bereavement time off work\"). Eligibility",
        "    and the corresponding leave/pay permission must share consistent",
        "    action wording so they can be related downstream.",
        "  • Boolean combinations: when one action is governed by OR/AND of",
        "    conditions (\"if A or B\", \"if A and B\"), prefer ONE atom whose",
        "    condition label states the combination. Alternatively, multiple atoms",
        "    sharing the EXACT same action label are correct ONLY for OR combined",
        "    with relation enables/obligation, or AND combined with relation",
        "    necessary (each atom independently sufficient/required matches the",
        "    connective there). NEVER split AND+enables or OR+necessary into",
        "    separate same-action atoms — that silently swaps AND for OR (or OR",
        "    for AND) in the compiled logic; use ONE compound-label atom instead.",
        "    Never invent independent near-synonym action labels for the same",
        "    underlying permission.",
        "  • No domain jargon; paraphrase tightly while keeping full normative meaning.",
        "  • After drafting, prune repeated placeholders, malformed fragments, and",
        "    atoms not supported by the source; keep only complete conditional,",
        "    mandatory, permission, or prohibition atoms.",
        "  • NEVER emit action-only must/may/must_not unless the source is",
        "    explicitly unconditional. Conditional source → condition MUST be on",
        "    the same atom. Bare unconditional grants are forbidden.",
        "  • No Expr, no declarations, no symbol_id, no implies nodes.",
        "  • Return ONLY the JSON object.",
    ])
def build_atom_list_repair_prompt() -> str:
    """Repair pass for a malformed AtomListEnvelope response.

    Purpose-built rather than reusing build_repair_prompt() /
    build_phase2_repair_prompt(): those are about PolicyUnitEnvelope /
    premise-envelope *content* (missing rules, inverted polarities, dropped
    exceptions -- symbol_ids and Rule/Expr concepts that don't exist at the
    atom-list stage). What actually goes wrong here is narrower and, per
    two independent live runs (19/19 and 27/27 atom-list
    calls all failed schema validation this way), remarkably consistent:
    the model flattens each atom's condition/action into top-level keys
    (observed shapes include {"label", "modality", "type": "action"} and
    {"label", "polarity", "type": "condition", "relation": {"verb":...,
    "action_label":...}}) instead of nesting them under "condition"/
    "action" as AtomEnvelope requires. So this prompt shows the exact
    wrong-vs-right shape rather than describing the fix abstractly.

    A second pass at real repair-retry output (still the same two runs, the 14
    of 19 nodes where even the repair attempt failed) showed the top-level
    nesting fix above works reliably -- every one of those 14 correctly
    nested condition/action on the retry -- but a distinct, narrower
    problem took its place: the model gets the OUTER shape right and then
    guesses wrong on the CONSTRAINED fields inside it. Four observed
    variants, all below, all now covered: polarity/modality set to null
    (neither accepts it -- and both have a default, so omitting the key
    entirely would have validated fine), unsupported.reason set to a
    boolean instead of a string, and new fields invented on "action" to
    hold content (e.g. a fee amount) that doesn't fit AtomAction's schema
    at all.
    """
    return "\n".join([
        "You are a JSON-shape repairer for one CAR (condition/action/relation)",
        "atom list. You receive:",
        "  1. original_text — the source policy text this list was extracted from",
        "  2. candidate_atoms — a JSON value that FAILED to validate as an",
        "     AtomListEnvelope (a JSON object: {\"atoms\": [...]})",
        "  3. validation_error — exactly what's wrong with candidate_atoms",
        "",
        "MISTAKE 1 (top-level shape) — putting a condition's or action's own",
        "fields directly on the atom instead of nesting them under \"condition\" /",
        "\"action\". WRONG:",
        '  {"label": "18 or over", "modality": "may", "type": "action"}',
        "CORRECT:",
        '  {"kind": "action", "condition": null,',
        '   "action": {"label": "18 or over", "modality": "may", "group": null},',
        '   "relation": null, "unsupported": null}',
        "",
        "MISTAKE 2 (null instead of a real value, or instead of omitting the key)",
        "  — condition.polarity only accepts the literal string \"positive\" or",
        "  \"negative\", never null. action.modality only accepts \"may\", \"must\", or",
        "  \"must_not\", never null. Both fields default to a sensible value",
        "  (polarity to \"positive\", modality to \"may\") if you leave the key out",
        "  entirely — so if you are not sure, OMIT the key, never write null.",
        '  WRONG:   "condition": {"label": "court excuses", "polarity": null}',
        '  CORRECT: "condition": {"label": "court excuses", "polarity": "positive"}',
        "",
        "MISTAKE 3 (wrong type inside unsupported) — unsupported.reason is always",
        "a short STRING explaining why the atom couldn't be formalized, never a",
        "boolean. WRONG:",
        '  "unsupported": {"text": "apply using form C2", "reason": true}',
        "CORRECT:",
        '  "unsupported": {"text": "apply using form C2", "reason": "procedural step, no relation to formalize"}',
        "",
        "MISTAKE 4 (inventing new fields for content that doesn't fit) — action",
        "only has \"label\", \"modality\", \"group\". If the source text has content",
        "with nowhere to go (a fee amount, a date, a form number), do NOT invent",
        "new keys to hold it — fold a short mention into the label, or drop it,",
        "but never add a key that isn't label/modality/group. WRONG:",
        '  "action": {"label": "court application cost", "value": "215", "unit": "GBP"}',
        "CORRECT:",
        '  "action": {"label": "pay the £215 court application fee", "modality": "must", "group": null}',
        "",
        "Every atom in the repaired list needs exactly these five top-level keys:",
        '  "kind" ("condition"|"action"|"procedure"|"mixed"),',
        '  "condition" (null, or {"label", "polarity", "group"}),',
        '  "action" (null, or {"label", "modality", "group"}),',
        '  "relation" (null, or one of "necessary"|"enables"|"prohibits"|',
        '    "alternative"|"exception"|"obligation"),',
        '  "unsupported" (null, or {"text", "reason"}).',
        "No other keys are permitted anywhere in an atom, or inside condition /",
        "action / unsupported (extra=\"forbid\" everywhere) — delete any stray",
        "field once its value has been moved into the right slot, or folded into",
        "a label, per MISTAKE 4 above.",
        "",
        "Shape repair first: fix field placement and types so the envelope validates.",
        "",
        "Then content prune (allowed and expected):",
        "  • Drop repeated placeholder atoms, near-duplicates that only change",
        "    wording trivially, and truncated/malformed fragments (e.g. labels",
        "    cut mid-phrase, empty meaning, or not grounded in original_text).",
        "  • Keep or restore only source-supported normative atoms from",
        "    original_text: conditionals, mandatory requirements, permissions,",
        "    and prohibitions. Prefer complete policy units over fragments.",
        "  • Merge near-synonym action labels into one shared wording.",
        "  • Do not invent requirements absent from original_text.",
        "",
        "Return ONLY a valid AtomListEnvelope JSON object — no prose, no markdown.",
        "",
        "INPUT is a JSON object with keys original_text, candidate_atoms, and",
        "validation_error.",
    ])


def build_repair_prompt() -> str:
    """Optional Phase-1 repair: original paragraph + candidate PolicyUnitEnvelope → fixed envelope."""
    return "\n".join([
        "You are a policy formalization repairer. You receive:",
        "  1. original_text — the source policy paragraph",
        "  2. candidate_envelope — a PolicyUnitEnvelope JSON produced by a prior formalizer",
        "",
        "Your job is to VALIDATE and, if needed, REPAIR the candidate so that it faithfully",
        "and completely captures the normative content of original_text.",
        "",
        "Rules:",
        "  • Preserve identity fields (proposal_id, proposer_id, document_id, span_ids,",
        "    schema_version) unless they are clearly wrong.",
        "  • Keep symbol_ids and labels stable when the meaning is unchanged; only rename",
        "    or add symbols when the candidate missed or distorted a requirement.",
        "  • Fix missing rules, inverted polarities, dropped exceptions, or unsupported",
        "    fragments that should be rules (or vice-versa).",
        "  • Do not invent requirements that are absent from original_text.",
        "  • Return ONLY a valid PolicyUnitEnvelope JSON object — no prose, no markdown.",
        "",
        "INPUT is a JSON object with keys original_text and candidate_envelope.",
    ])


# ── Condition / Action / Relation IR → deterministic PolicyUnit ───────────────

# ---------------------------------------------------------------------------
# Vocabulary ontology + deterministic normalization
# ---------------------------------------------------------------------------

_VOCAB_ONTOLOGY_PATHS = (
    Path(__file__).resolve().parent / "policy_vocab.json",
    Path(__file__).resolve().parent.parent / "policy_vocab.json",
    Path.cwd() / "policy_vocab.json",
    Path.cwd() / "bench" / "policy_vocab.json",
)

_VOCAB_CACHE: dict | None = None


def _load_vocab_ontology(path: Path | None = None) -> dict:
    """Load domain concept inventory (labels → symbol_id) from JSON."""
    global _VOCAB_CACHE
    if path is None and _VOCAB_CACHE is not None:
        return _VOCAB_CACHE
    candidates = [path] if path is not None else list(_VOCAB_ONTOLOGY_PATHS)
    data: dict = {"concepts": {}, "keyword_buckets": {}}
    for cand in candidates:
        if cand is None:
            continue
        try:
            if cand.is_file():
                data = json.loads(cand.read_text(encoding="utf-8"))
                break
        except Exception:
            continue
    if path is None:
        _VOCAB_CACHE = data
    return data


def _ontology_label_index(
    ontology: dict,
) -> tuple[dict[str, str], dict[str, str], dict, dict[tuple[str, str], str]]:
    """Build lowercase-label → symbol_id maps split by role + keyword buckets.

    Also returns ``act_mod_index`` mapping ``(label, modality) → symbol_id``
    so action lookups can prefer a same-modality concept when both
    ``may_X`` and ``must_not_X`` share English labels.
    """
    from app.dsl.deontic import deontic_split

    cond: dict[str, str] = {}
    act: dict[str, str] = {}
    act_mod: dict[tuple[str, str], str] = {}
    for sid, meta in (ontology.get("concepts") or {}).items():
        role = (meta.get("role") or "").lower()
        target = cond if role == "condition" else act if role == "action" else None
        if target is None:
            continue
        parts = deontic_split(sid) if role == "action" else None
        mod = parts[0] if parts else "may"
        for lab in meta.get("labels") or []:
            key = re.sub(r"\s+", " ", str(lab).lower().strip())
            if key:
                target[key] = sid
                if role == "action":
                    act_mod[(key, mod)] = sid
        target[sid.lower()] = sid
        if role == "action":
            act_mod[(sid.lower(), mod)] = sid
        disp = (meta.get("display") or "").lower().strip()
        if disp:
            target[disp] = sid
            if role == "action":
                act_mod[(disp, mod)] = sid
    buckets = ontology.get("keyword_buckets") or {}
    return cond, act, buckets, act_mod


def _slug_label(label: str) -> str:
    s = (label or "").lower().strip()
    s = s.replace("'", "").replace("'", "")
    s = re.sub(r"[^a-z0-9]+", "_", s)
    return s.strip("_")


def _match_label_to_concept(
    label: str,
    *,
    role: str,
    cond_index: dict[str, str],
    act_index: dict[str, str],
    buckets: dict | None = None,  # unused — kept for call-site compat; never keyword-maps
    modality: str = "may",
    act_mod_index: dict | None = None,
) -> str:
    """Map label → symbol_id.

    Only uses the *learned/loaded ontology* (exact + soft substring on listed
    labels). Does **not** apply domain keyword heuristics. Unknown labels get
    a deterministic slug from the text itself.

    For actions, modality is part of the identity: a hit on a permission
    symbol is never reused for a prohibition (or vice versa). Prefer an
    exact (label, modality) ontology entry when available; otherwise align
    any hit's deontic prefix to the requested modality.
    """
    from app.dsl.deontic import apply_deontic_prefix, deontic_split, normalize_modality

    key = re.sub(r"\s+", " ", (label or "").lower().strip())
    key = key.replace("'", "'").replace("'", "'")
    index = cond_index if role == "condition" else act_index

    if role == "action":
        mod = normalize_modality(modality)
        if act_mod_index:
            if (key, mod) in act_mod_index:
                return act_mod_index[(key, mod)]
            for (alias, alias_mod), sid in act_mod_index.items():
                if alias_mod != mod or len(alias) < 4:
                    continue
                if alias in key or key in alias:
                    return sid
        # Fall back to label index, but never keep a conflicting modality.
        if key in index:
            return apply_deontic_prefix(index[key], mod)[:64]
        for alias, sid in index.items():
            if len(alias) < 4:
                continue
            if alias in key or key in alias:
                return apply_deontic_prefix(sid, mod)[:64]
        slug = _slug_label(label)
        return apply_deontic_prefix(slug, mod)[:64]

    if key in index:
        return index[key]
    for alias, sid in index.items():
        if len(alias) < 4:
            continue
        if alias in key or key in alias:
            return sid

    slug = _slug_label(label)
    if not slug.startswith(("has_", "is_")):
        slug = f"has_{slug}" if slug else "has_condition"
    return slug[:64]


def _canonical_group_id(label: str) -> str:
    """Deterministic group_id from a role phrase (e.g. 'people named on the
    permit' -> 'people_named_on_the_permit'). No domain table."""
    slug = _slug_label(label)
    return (slug or "group")[:64]


def _canonical_attribute_id(label: str) -> str:
    """Deterministic Bool attribute name scoped to a group (e.g. 'has consented'
    -> 'has_consented'). No domain table."""
    slug = _slug_label(label)
    if not slug.startswith(("has_", "is_")):
        slug = f"has_{slug}" if slug else "has_attribute"
    return slug[:64]


# Back-compat wrappers used elsewhere in the file
def _canonical_condition_id(label: str) -> str:
    ont = _load_vocab_ontology()
    cond, act, buckets, act_mod = _ontology_label_index(ont)
    return _match_label_to_concept(
        label, role="condition", cond_index=cond, act_index=act, buckets=buckets
    )


def _canonical_action_id(label: str, modality: str = "may") -> str:
    ont = _load_vocab_ontology()
    cond, act, buckets, act_mod = _ontology_label_index(ont)
    return _match_label_to_concept(
        label,
        role="action",
        cond_index=cond,
        act_index=act,
        buckets=buckets,
        modality=modality,
        act_mod_index=act_mod,
    )


_STOPWORDS = frozenset({
    "a", "an", "the", "of", "to", "for", "in", "on", "and", "or", "you",
    "your", "his", "her", "their", "from", "with", "some", "any", "be",
    "is", "are", "was", "were", "get", "got", "has", "have", "had",
})

# Words that flag a label as being about a SPECIFIC OTHER PERSON rather than
# the implicit default subject (the claimant/applicant themself). "you"/
# "your"/"his"/"her"/"their" are stripped as stopwords above, so two labels
# that differ only in WHOSE fact they state -- e.g. "has reached state
# pension age" (the claimant) vs "partner is under state pension age" (a
# different person) -- can still hit a high token-Jaccard score on the
# shared predicate ("state pension age") with nothing left to tell them
# apart. Exactly this kind of pair has scored 0.5 Jaccard, the
# in-batch clustering threshold, and merged two different people's facts
# into one symbol. _cluster() below refuses to merge two items whose
# labels mention different sets of these markers.
_DISTINCT_SUBJECT_MARKERS = frozenset({
    "partner", "spouse", "husband", "wife", "civil partner",
    "child", "children", "son", "daughter", "stepchild",
    "parent", "parents", "guardian", "carer",
    "employer", "landlord", "sponsor", "appointee",
    "donor", "attorney", "dependant", "dependent",
    "joint applicant", "co-applicant", "coapplicant",
    "other person", "another person", "someone else",
})


def _subject_markers(label: str) -> frozenset:
    """Which _DISTINCT_SUBJECT_MARKERS phrases appear in this raw label."""
    low = f" {(label or '').lower()} "
    return frozenset(m for m in _DISTINCT_SUBJECT_MARKERS if f" {m} " in low or low.startswith(f"{m} ") or low.rstrip().endswith(f" {m}"))


# NOTE: degree/amount used to have its own phrase-list guard here
# (_DISTINCT_DEGREE_MARKERS / _degree_markers, added because "pay
# VAT" and "pay reduced VAT" share every other token, scoring 0.667
# token-Jaccard -- above the 0.5 merge threshold -- and _cluster() below
# collapsed them onto one symbol, asserting a full VAT exemption for what
# was actually only a partial discount, a genuine soundness bug since the
# wrong symbol_id reaches Z3). That list has been retired and folded into
# the general _DISTINGUISHING_MODIFIER_TOKENS / _token_diff_distinguishes
# mechanism below: every degree word it named ("reduced", "partial",
# "full", "half", "double", "increased", "decreased", "lower", "higher",
# "additional", "extra", "minimum", "maximum", "discounted", "part") is
# now a plain member of that token set, and its temporal cousins
# ("backdated", "advance", "interim", "temporary", "provisional") already
# lived there too. Its two multi-word entries ("standard rate", "zero
# rate"/"zero-rated") aren't literal single tokens, but their meaningful
# component words ("standard", "zero") are members, and the tokenizer
# below splits the hyphen in "zero-rated" into "zero" + "rated" anyway --
# so a label pair differing only on "standard rate" vs "zero rate" still
# has a distinguishing token in the symmetric diff. Confirmed this
# subsumption doesn't regress the degree regression tests before
# retiring the list (see test_arc_bench_vocab.py). Kept separate:
# _DISTINCT_SUBJECT_MARKERS above, and the action-modality/
# condition-polarity guard further down -- neither is a "modifier word"
# in this sense (one names WHO the fact is about, the other is a
# structured field, not a token), so folding them into this list would be
# a bad unification rather than a clean one.


def _label_tokens(label: str) -> frozenset:
    s = re.sub(r"[^a-z0-9\s]+", " ", (label or "").lower())
    return frozenset(tok for tok in s.split() if tok and tok not in _STOPWORDS)


def _token_jaccard(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


# Tokens that, when present in one label but not the other (token-level
# symmetric difference), mean the two labels assert different facts even
# if Jaccard is high. This is the general rule O recommended in place of
# enumerating a new phrase list per crash: covers temporal qualifiers and
# degree/amount words (this set is the superset that _DISTINCT_DEGREE_
# MARKERS was folded into -- see the note above _label_tokens) as a
# single "modifier" word class, checked by symmetric token-diff rather
# than by phrase-matching each label separately. Numbers are handled
# separately via digit detection (not a list at all) so "at least 50
# employees" never merges with "at least 5 employees" regardless of
# whether the specific numbers involved were ever seen before.
# _DISTINCT_SUBJECT_MARKERS remains a separate phrase-level guard --
# multi-word referent phrases ("civil partner", "joint applicant") don't
# decompose safely into single tokens (e.g. "other"/"another"/"co" alone
# are too generic to be reliable signals), and WHO a fact is about is a
# different phenomenon from WHAT/WHEN it asserts, so unifying it here
# would be a forced, not a clean, consolidation.
_DISTINGUISHING_MODIFIER_TOKENS = frozenset({
    # Temporal / ordering
    "before", "after", "during", "prior", "subsequent", "backdated",
    "advance", "interim", "temporary", "provisional", "previous",
    "former", "current", "future", "past", "ongoing", "retrospective",
    "retroactive", "ahead", "earlier", "later", "already", "yet",
    # Negation / modal / exclusivity scope in the label TEXT itself (the
    # structured modality/polarity FIELDS are guarded separately, below
    # in _cluster -- this only catches negation words an LLM left inline
    # in a label instead of moving into the modality/polarity field).
    "not", "never", "no", "none", "without", "except", "unless",
    "only", "solely", "exclusively", "cannot", "must", "shall",
    # Degree / amount (subsumes the retired _DISTINCT_DEGREE_MARKERS)
    "reduced", "partial", "part", "full", "half", "double", "increased",
    "decreased", "lower", "higher", "additional", "extra", "minimum",
    "maximum", "discounted", "zero", "standard",
})


def _is_number_token(tok: str) -> bool:
    """True if the token contains a digit (thresholds, counts, rates)."""
    return any(c.isdigit() for c in tok)


def _token_diff_distinguishes(a: frozenset, b: frozenset) -> bool:
    """True when the symmetric token diff contains a number or modifier.

    Blocks high-Jaccard false merges such as:
      - "claim backdated" vs "claim"  (temporal)
      - "at least 50 employees" vs "at least 5 employees"  (numeric)
      - residual single-token degree/negation differences not already
        caught by the phrase-level subject/degree marker sets.
    """
    diff = a ^ b
    if not diff:
        return False
    for tok in diff:
        if _is_number_token(tok) or tok in _DISTINGUISHING_MODIFIER_TOKENS:
            return True
    return False


# Negation/modal scope, structured-field version -- ACTIONS ONLY. A prior
# downstream fix already addressed one specific must/must_not symbol-id collision
# (in atom_to_expr, relation_rules.py -- see the comment there), but that
# downstream correction only handles the case where the *merged* id
# happens to land on the must_not-prefixed form; a merge that lands on
# the plain form instead has no equivalent correction and silently
# reasserts the wrong obligation. The robust fix is not to let the merge
# happen in the first place when the action's STRUCTURED modality field
# differs -- this is the same failure shape as subject/degree (two
# genuinely different facts share enough wording to score high
# token-Jaccard), just on an axis that lives in a field rather than the
# label text, so raw label wording can be identical on both sides:
#   {"label": "pay VAT", "modality": "must_not"}
#   {"label": "pay the VAT", "modality": "must"}
# This pair scores 1.0 token-Jaccard on labels differing only by a
# stopword, and neither the subject phrase guard nor the token-diff guard
# above can see a field. must/must_not/may are three genuinely different
# deontic facts here (_match_label_to_concept bakes modality into the
# symbol_id prefix for any novel action label -- "not obligated to pay"
# and "obligated to not pay" are not each other's negation), so
# _cluster() refuses to merge two ACTION items whose modality differs,
# same mechanism as the other guards.
#
# Deliberately NOT extended to conditions/polarity: unlike modality,
# polarity never participates in a condition's symbol_id at all --
# _match_label_to_concept(role="condition") doesn't even look at it, and
# the atom-extraction contract requires the SAME positive-form label for
# a fact and its negation ("Always write label in POSITIVE form; put
# negation in polarity"), with atom_to_expr() wrapping not_ref(sid)
# purely from the per-atom polarity field downstream, independent of
# whatever symbol_id ended up assigned. Sharing one symbol_id between
# "has reached state pension age" (positive) and the same label
# (negative) is therefore correct by design, not a collision -- adding a
# polarity guard here would force the SAME predicate into two
# symbol_ids, i.e. manufacture exactly the recall-damaging duplicate
# other agents are separately investigating (see Task 2 write-up), not
# fix a soundness bug.
def _negation_scope(item: dict, role: str) -> str:
    """Normalized modality for action items; conditions are unguarded."""
    if role != "action":
        return ""
    mod = str(item.get("modality") or "may").lower()
    return mod if mod in ("may", "must", "must_not") else "may"


def _normalize_vocabulary(
    answers: dict,
    *,
    ontology_path: Path | None = None,
    use_embeddings: bool = False,
) -> dict:
    """Collapse synonym English labels → one symbol_id *within this run*.

    Order (no domain keyword leakage):
      1. Provisional id per label = ontology exact/soft hit, else content slug.
      2. Optional embedding NN only against *ontology* seeds (if any exist).
      3. In-batch Jaccard clustering within role — merge paraphrases seen together.
      4. Cluster representative = ontology id if any member has one, else slug of
         the shortest label in the cluster.

    Returns label→symbol_id; metrics under key "_metrics".
    """
    ontology = _load_vocab_ontology(ontology_path)
    cond_index, act_index, buckets, act_mod_index = _ontology_label_index(ontology)
    known = set(cond_index.values()) | set(act_index.values()) | set(act_mod_index.values())

    cond_items: list = []
    act_items: list = []
    for _jid, ans in answers.items():
        if not isinstance(ans, dict):
            continue
        c = ans.get("condition")
        if isinstance(c, dict) and (c.get("label") or "").strip():
            cond_items.append(c)
        a = ans.get("action")
        if isinstance(a, dict) and (a.get("label") or "").strip():
            act_items.append(a)

    label_to_sid: dict = {}
    metrics = {
        "conditions": 0,
        "actions": 0,
        "ontology_hits": 0,
        "novel_slugs": 0,
        "batch_merges": 0,
        "embed_hits": 0,
    }

    def _provisional(label: str, role: str, modality: str = "may") -> str:
        return _match_label_to_concept(
            label,
            role=role,
            cond_index=cond_index,
            act_index=act_index,
            buckets=buckets,
            modality=modality,
            act_mod_index=act_mod_index,
        )

    for c in cond_items:
        lab = (c.get("label") or "").strip()
        sid = _provisional(lab, "condition")
        metrics["conditions"] += 1
        if sid in known:
            metrics["ontology_hits"] += 1
        else:
            metrics["novel_slugs"] += 1
        c["symbol_id"] = sid
        label_to_sid[lab.lower()] = sid

    for a in act_items:
        lab = (a.get("label") or "").strip()
        mod = a.get("modality") or "may"
        sid = _provisional(lab, "action", mod)
        metrics["actions"] += 1
        if sid in known:
            metrics["ontology_hits"] += 1
        else:
            metrics["novel_slugs"] += 1
        a["symbol_id"] = sid
        label_to_sid[lab.lower()] = sid

    if use_embeddings and (cond_index or act_index):
        try:
            metrics["embed_hits"] = _embedding_link_novel(
                cond_items, act_items, ontology, label_to_sid
            )
        except Exception as exc:
            warn(f"vocab embedding link skipped: {exc}")

    def _cluster(items: list, role: str) -> int:
        """Merge items whose labels share Jaccard ≥ 0.5; pick stable rep id."""
        if len(items) < 2:
            return 0
        parent = list(range(len(items)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i: int, j: int) -> None:
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[rj] = ri

        toks = [_label_tokens(it.get("label") or "") for it in items]
        subjects = [_subject_markers(it.get("label") or "") for it in items]
        scopes = [_negation_scope(it, role) for it in items]
        merges = 0
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if subjects[i] != subjects[j]:
                    # Different (or differently-absent) distinct-subject
                    # markers -- e.g. one label is about "partner", the
                    # other mentions no other person at all. Never merge
                    # regardless of Jaccard score: these are facts about
                    # different people even when the predicate wording
                    # overlaps heavily.
                    continue
                if scopes[i] != scopes[j]:
                    # Structured-field guard, actions only: modality
                    # (may/must/must_not) differs -- e.g. one item is
                    # "must_not pay VAT", the other "must pay VAT". Labels
                    # can be near-identical or even byte-identical here, so
                    # no label-token check could ever catch this. Never
                    # merge regardless of Jaccard score: these are three
                    # distinct deontic facts, not negations of one another.
                    # (Always false for conditions -- see _negation_scope.)
                    continue
                # General token-diff guard: numbers or modifier-class tokens
                # present in only one label (temporal, degree, or negation
                # words left inline in the label text) block the merge even
                # when Jaccard ≥ 0.5. Layers on top of the phrase-level
                # subject guard and the structured-field scope guard above.
                if _token_diff_distinguishes(toks[i], toks[j]):
                    continue
                if _token_jaccard(toks[i], toks[j]) >= 0.5:
                    if find(i) != find(j):
                        merges += 1
                    union(i, j)

        groups: dict[int, list[int]] = {}
        for i in range(len(items)):
            groups.setdefault(find(i), []).append(i)

        for members in groups.values():
            if len(members) < 2 and items[members[0]].get("symbol_id") in known:
                continue
            # Representative: prefer ontology id; else slug of shortest label
            rep = None
            for mi in members:
                sid = items[mi].get("symbol_id") or ""
                if sid in known:
                    rep = sid
                    break
            if rep is None:
                best = min(members, key=lambda mi: len(items[mi].get("label") or ""))
                lab = (items[best].get("label") or "").strip()
                mod = items[best].get("modality") or "may"
                rep = _provisional(lab, role, mod)
            for mi in members:
                items[mi]["symbol_id"] = rep
                lab = (items[mi].get("label") or "").strip().lower()
                if lab:
                    label_to_sid[lab] = rep
        return merges

    metrics["batch_merges"] += _cluster(cond_items, "condition")
    metrics["batch_merges"] += _cluster(act_items, "action")

    label_to_sid["_metrics"] = metrics  # type: ignore[assignment]
    return label_to_sid


def _embedding_link_novel(
    cond_items: list,
    act_items: list,
    ontology: dict,
    label_to_sid: dict,
) -> int:
    """Optional local embedding nearest-neighbor for residual novel labels.

    Requires sentence-transformers; no-op if missing. Deterministic given a
    frozen model: highest cosine above threshold wins.
    """
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "sentence-transformers not installed; pass without --vocab-embed"
        ) from exc

    model = SentenceTransformer("all-MiniLM-L6-v2")
    concepts = ontology.get("concepts") or {}
    # Seed one text per concept: display + first labels
    seed_ids: list[str] = []
    seed_texts: list[str] = []
    for sid, meta in concepts.items():
        parts = [meta.get("display") or sid]
        parts.extend((meta.get("labels") or [])[:4])
        seed_ids.append(sid)
        seed_texts.append(" ; ".join(parts))
    if not seed_ids:
        return 0
    seed_vecs = model.encode(seed_texts, normalize_embeddings=True)

    hits = 0
    threshold = 0.55

    def _link(items: list, role: str) -> None:
        nonlocal hits
        for it in items:
            sid = it.get("symbol_id") or ""
            # only relink novel slugs
            if sid in concepts:
                continue
            lab = (it.get("label") or "").strip()
            if not lab:
                continue
            if (concepts.get(sid) or {}).get("role") and (concepts[sid]["role"] != role):
                continue
            vec = model.encode([lab], normalize_embeddings=True)[0]
            scores = seed_vecs @ vec
            # role filter on candidates
            best_i, best_s = -1, -1.0
            for i, cand in enumerate(seed_ids):
                if (concepts.get(cand) or {}).get("role") != role:
                    continue
                if role == "action":
                    from app.dsl.deontic import deontic_split, normalize_modality
                    item_mod = normalize_modality(it.get("modality") or "may")
                    cand_parts = deontic_split(cand)
                    if cand_parts is not None and cand_parts[0] != item_mod:
                        continue
                if float(scores[i]) > best_s:
                    best_s = float(scores[i])
                    best_i = i
            if best_i >= 0 and best_s >= threshold:
                new_sid = seed_ids[best_i]
                it["symbol_id"] = new_sid
                label_to_sid[lab.lower()] = new_sid
                hits += 1

    _link(cond_items, "condition")
    _link(act_items, "action")
    return hits



def _resolve_vocab_write_path(ontology_path: Path | None) -> Path:
    """Prefer explicit path, else first existing search hit, else create next to script."""
    if ontology_path is not None:
        return ontology_path
    for cand in _VOCAB_ONTOLOGY_PATHS:
        try:
            if cand.is_file():
                return cand
        except Exception:
            continue
    return Path(__file__).resolve().parent / "policy_vocab.json"


def _role_from_symbol_id(symbol_id: str) -> str:
    sid = (symbol_id or "").lower()
    if sid.startswith(("has_", "is_")):
        return "condition"
    if sid.startswith(("may_", "must_", "can_")):
        return "action"
    return "action"


def _learn_vocab_from_answers(
    answers: dict,
    *,
    ontology_path: Path | None = None,
    dry_run: bool = False,
) -> dict:
    """Lazy-update policy_vocab.json from this run's CAR labels + resolved ids.

    Policy (safe, monotonic):
      • Never delete concepts or labels.
      • If symbol_id already exists → append any new English labels seen.
      • If symbol_id is novel → create a concept with role inferred from prefix
        (has_/is_ → condition, may_/must_ → action).
      • Skip empty labels.

    Returns report: path, added_labels count, new_concepts, details.
    """
    global _VOCAB_CACHE
    path = _resolve_vocab_write_path(ontology_path)
    ontology = _load_vocab_ontology(path if path.is_file() else None)
    if ontology_path is not None and path.is_file():
        ontology = _load_vocab_ontology(path)
    concepts = dict(ontology.get("concepts") or {})
    ontology.setdefault(
        "keyword_buckets",
        ontology.get("keyword_buckets")
        or {"condition": {}, "action": {}},
    )

    added_labels: list = []
    new_concepts: list = []

    def _ingest(label: str, sid: str, role_hint: str | None) -> None:
        lab = re.sub(r"\s+", " ", (label or "").strip())
        if not lab or not sid:
            return
        lab_key = lab.lower()
        role = role_hint or _role_from_symbol_id(sid)
        if sid not in concepts:
            concepts[sid] = {
                "role": role,
                "display": (lab[:1].upper() + lab[1:]) if lab else sid,
                "labels": [lab_key],
                "learned": True,
            }
            new_concepts.append(sid)
            added_labels.append((sid, lab_key))
            return
        meta = concepts[sid]
        labels = [str(x).lower() for x in (meta.get("labels") or [])]
        if lab_key not in labels and lab_key != sid.lower():
            labels.append(lab_key)
            meta["labels"] = labels
            if not meta.get("role"):
                meta["role"] = role
            added_labels.append((sid, lab_key))
            concepts[sid] = meta

    for _jid, ans in answers.items():
        if not isinstance(ans, dict):
            continue
        c = ans.get("condition")
        if isinstance(c, dict):
            _ingest(c.get("label") or "", c.get("symbol_id") or "", "condition")
        a = ans.get("action")
        if isinstance(a, dict):
            _ingest(a.get("label") or "", a.get("symbol_id") or "", "action")

    ontology["concepts"] = concepts
    ontology.setdefault("version", ontology.get("version") or "0.1")
    ontology.setdefault(
        "description",
        ontology.get("description")
        or "Lexicon grown from preprocess CAR runs (--vocab-learn).",
    )

    report = {
        "path": str(path),
        "added_labels": len(added_labels),
        "new_concepts": len(new_concepts),
        "details_labels": added_labels,
        "details_concepts": new_concepts,
        "dry_run": dry_run,
    }
    if dry_run or (not added_labels and not new_concepts):
        return report

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(ontology, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    _VOCAB_CACHE = None
    return report


# NOTE: relation classification and deterministic rule construction
# (formerly _relation_from_discourse / _bool_symbol_decl / _ref / _implies /
# _necessity_implies / _compose_envelope_from_trees, defined inline here)
# now live in app.policy_builder.relation_rules, shared with production.
# _clean_symbol_id_field / _parse_group_field moved there too since
# _parse_atom_response (below) needs them; imported lazily to match this
# file's existing app.* import convention.


def _parse_atom_response(content: str, role: str | None = None) -> dict[str, Any]:
    """Parse Condition/Action/Relation atom JSON (legacy Expr shape still accepted).

    `role` is the discourse role this atom was extracted for (e.g. "root",
    "antecedent", "consequent", "scope") -- the same value already sent to
    the model in the request payload's "role" field. Passing it here lets
    this function enforce, deterministically, the instruction the prompt
    already states but cannot force on its own: "relation -- ONLY fill when
    role=root". Composition (gather_expr / atom_to_expr in relation_rules.py)
    never reads `relation` for a non-root leaf today, so a model that fills
    it anyway is currently harmless by accident, not by design -- confirmed
    live on 6 syllo-corpus atoms with role="scope" carrying relation=
    "necessary" despite the prompt saying not to. That's exactly the kind of
    fragility that turns into a live bug the moment anything downstream
    starts trusting the field more broadly. Nulling it out here, at parse
    time, removes the dependency on every future consumer remembering not
    to read it.
    """
    from app.policy_builder.relation_rules import (  # noqa: PLC0415
        clean_symbol_id_field as _clean_symbol_id_field,
    )
    from app.policy_builder.relation_rules import (
        parse_group_field as _parse_group_field,
    )

    raw = json.loads(content)
    if not isinstance(raw, dict):
        raise ValueError("atom response is not a JSON object")
    _normalize_raw(raw)

    # Legacy path: old expr+declarations answers still compose via expr bridge
    if "expr" in raw and "kind" not in raw and "condition" not in raw and "action" not in raw:
        decls = raw.get("declarations") or []
        if not isinstance(decls, list):
            decls = []
        expr = raw.get("expr")
        if isinstance(expr, dict):
            _normalize_expr_dict(expr)
        unsupported = raw.get("unsupported")
        if isinstance(unsupported, dict) and "fragment" in unsupported and "text" not in unsupported:
            unsupported["text"] = unsupported.pop("fragment")
        return {
            "kind": "legacy",
            "condition": None,
            "action": None,
            "relation": None,
            "declarations": decls,
            "expr": expr if isinstance(expr, dict) else None,
            "unsupported": unsupported if isinstance(unsupported, dict) else None,
        }

    unsupported = raw.get("unsupported")
    if isinstance(unsupported, dict) and "fragment" in unsupported and "text" not in unsupported:
        unsupported["text"] = unsupported.pop("fragment")

    condition = raw.get("condition")
    if not isinstance(condition, dict):
        condition = None
    elif not (condition.get("label") or "").strip():
        condition = None
    else:
        pol = (condition.get("polarity") or "positive").lower()
        if pol not in ("positive", "negative"):
            pol = "positive"
        condition = {
            "label": condition["label"].strip(),
            "polarity": pol,
            "symbol_id": _clean_symbol_id_field(condition.get("symbol_id")),
            "group": _parse_group_field(condition.get("group")),
        }

    action = raw.get("action")
    if not isinstance(action, dict):
        action = None
    elif not (action.get("label") or "").strip():
        action = None
    else:
        mod = (action.get("modality") or "may").lower()
        if mod not in ("may", "must", "must_not"):
            mod = "may"
        action = {
            "label": action["label"].strip(),
            "modality": mod,
            "symbol_id": _clean_symbol_id_field(action.get("symbol_id")),
            "group": _parse_group_field(action.get("group")),
        }

    relation = raw.get("relation")
    if relation is not None:
        relation = str(relation).lower().strip()
        if relation not in (
            "necessary", "enables", "prohibits", "alternative",
            "exception", "obligation",
        ):
            warn(f"Atom response: invalid relation value {relation!r} dropped (not in the documented enum)")
            relation = None
    # "relation -- ONLY fill when role=root" is a rule the prompt states but
    # cannot enforce; the model does not reliably follow
    # it (see docstring above). Composition already ignores this field for
    # non-root roles, but don't leave that as the only thing stopping a
    # stray value from being trusted -- null it out at the source instead
    # of relying on every future reader of this dict to remember not to.
    if relation is not None and role and role != "root":
        relation = None

    kind = (raw.get("kind") or "").lower()
    if kind not in ("condition", "action", "procedure", "mixed", "legacy"):
        if condition and action:
            kind = "mixed"
        elif condition:
            kind = "condition"
        elif action:
            kind = "action"
        elif unsupported:
            kind = "procedure"
        else:
            kind = "mixed"

    return {
        "kind": kind,
        "condition": condition,
        "action": action,
        "relation": relation,
        "declarations": [],
        "expr": None,
        "unsupported": unsupported if isinstance(unsupported, dict) else None,
    }


# NOTE: _looks_like_outcome_symbol moved to app.policy_builder.relation_rules.


# NOTE: _merge_declarations moved to app.policy_builder.relation_rules
# (merge_declarations) — production's multi-span propose_via_discourse
# needs it now; this was unused dead code in bench itself.


def _symbol_display_name(symbol_id: str) -> str | None:
    ont = _load_vocab_ontology()
    meta = (ont.get("concepts") or {}).get(symbol_id) or {}
    if meta.get("display"):
        return str(meta["display"])
    return None


# NOTE: _bool_symbol_decl / _group_decl / _ref / _not_ref / _implies /
# _negate_expr / _necessity_implies / _compose_envelope_from_trees moved to
# app.policy_builder.relation_rules (shared with production). Imported
# lazily in _raw_formalize_preprocess, the only caller.


def _import_preprocessor():
    """Import the discourse-structure preprocessor.

    Canonical home is app.policy_builder.discourse (shared with production);
    falls back to a standalone nl2logic_preprocessor.py on sys.path for
    anyone still working from an old checkout that hasn't picked up the
    thin bench/nl2logic_preprocessor.py compatibility shim.
    """
    try:
        from app.policy_builder.discourse import (  # noqa: PLC0415
            Node,
            process_text,
            reconstruct,
            trees_to_llm_jobs,
        )
        return process_text, trees_to_llm_jobs, reconstruct, Node
    except ImportError:
        pass
    try:
        from nl2logic_preprocessor import (  # type: ignore
            Node,
            process_text,
            reconstruct,
            trees_to_llm_jobs,
        )
        return process_text, trees_to_llm_jobs, reconstruct, Node
    except ImportError as exc:
        raise ImportError(
            "Could not import the discourse preprocessor from "
            "app.policy_builder.discourse or nl2logic_preprocessor.py. "
            "Make sure you ran: pip install -e '.[llm]' from the repo root."
        ) from exc


def _raw_formalize_preprocess(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    evidence_text: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
    vocab_path: Path | None = None,
    vocab_embed: bool = False,
    vocab_learn: bool = False,
    validate_composition: bool = False,
    validate_composition_max_leaves: int = 2,
) -> Any:
    """Phase 1 preprocess mode: split → per-clause LLM → compose envelope.

    Returns (PolicyUnitEnvelope, witness_premise_facts) -- the second
    element is a list of Expr-fragment dicts Skolemized from any "Some X
    are Y" atoms in this evidence span (see compose_envelope_from_trees),
    for the caller to fold into Phase 2a's premise. Empty for evidence with
    no existential ("some") clauses.

    validate_composition (see --validate-composition): after the normal
    bottom-up compose, independently reformalize every internal
    discourse-tree node's own surface text with a separate LLM call and
    compare against what bottom-up composition produced there. Purely
    diagnostic -- printed and written to
    preprocess_composition_validation.json, never changes the returned
    envelope or the run's verdict. A node whose own surface span carries no
    action (most conjunction nodes that only build up an antecedent, e.g.
    "A and B" before a later "then C") reports as not-comparable rather
    than agree/disagree: the CAR-atom-list path this reuses can only emit a
    rule from a condition+action pair, so it structurally cannot produce a
    bare conjunction-of-facts to compare against, regardless of whether the
    bottom-up composition was right.

    validate_composition_max_leaves: a node combining more than this many
    atomic per-clause answers (see count_leaf_nodes) is skipped entirely --
    no LLM call made -- rather than scored agree/disagree. Confirmed live
    on two real items: a long, multi-fact policy sentence gets reliably
    decomposed differently by the two paths (several independent CAR atoms
    vs. one combined Expr) for reasons that are about decomposition
    granularity, not content correctness, which was swamping the
    agree/disagree signal with structural noise neither side is actually
    wrong about. Default 2 -- the simplest possible combination (e.g. one
    antecedent leaf + one consequent leaf) -- based on that evidence; raise
    it to score more (noisier) nodes, or to 1 to disable comparison
    entirely while still seeing the discourse-tree structure itself.
    """
    from app.llm.schemas import PolicyUnitEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415
    try:
        from app.policy_builder.discourse import LIST_ITEM_BREAK  # noqa: PLC0415
    except ImportError:
        LIST_ITEM_BREAK = "\ue000"  # matches discourse.py's own definition

    process_text, trees_to_llm_jobs, _reconstruct, _Node = _import_preprocessor()

    trees = process_text(evidence_text)
    jobs = trees_to_llm_jobs(trees)

    print()
    field("Preprocess trees", str(len(trees)))
    field("Atomic LLM jobs", str(len(jobs)))
    for i, t in enumerate(trees):
        print(f"    [{i}] {t.type:12s}  {t.surface[:90]}")
    print()

    if run_dir is not None:
        (run_dir / "preprocess_trees.json").write_text(
            json.dumps([t.to_dict() for t in trees], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        (run_dir / "preprocess_jobs.json").write_text(
            json.dumps(jobs, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    answers: dict[str, dict[str, Any]] = {}
    atom_prompt = build_atom_prompt()
    known_condition_labels: list[str] = []
    known_action_labels: list[str] = []
    known_group_labels: list[str] = []

    skipped_ids: list[str] = []
    for job in jobs:
        role = job.get("role") or "root"
        # Elaboration / pure colon-list heads never contribute rules — skip
        # the LLM. Substantive dangling-colon clauses are now role=root
        # (see discourse._is_pure_list_intro) so they reach the formalizer.
        if role in ("general", "list_head"):
            answers[job["id"]] = {
                "kind": "procedure",
                "condition": None,
                "action": None,
                "relation": None,
                "declarations": [],
                "expr": None,
                "unsupported": None,
            }
            skipped_ids.append(job["id"])
            print(f"    skip LLM [{job['id']}] role={role} (elaboration/list head)")
            continue

        payload = {
            "clause": job["clause"],
            "parent_type": job.get("parent_type") or "",
            "parent_connectors": job.get("parent_connectors") or [],
            "discourse": job.get("discourse") or "",
            "role": role,
            "pattern": job.get("pattern") or "",
            "sentence_index": job.get("sentence_index"),
            "path": job.get("path"),
            "known_labels": {
                "conditions": list(known_condition_labels),
                "actions": list(known_action_labels),
                "groups": list(known_group_labels),
            },
        }
        from app.llm.schemas import AtomEnvelope  # noqa: PLC0415

        content = _raw_call(
            raw_client,
            model=model,
            system_prompt=atom_prompt,
            user_payload=payload,
            timeout=timeout,
            trace_label=f"atom_{job['id']}",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=AtomEnvelope,
        )
        try:
            parsed = _parse_atom_response(content, role=role)
        except Exception as exc:
            warn(f"Atom {job['id']} parse failed ({exc}); treating as unsupported")
            parsed = {
                "kind": "procedure",
                "condition": None,
                "action": None,
                "relation": None,
                "declarations": [],
                "expr": None,
                "unsupported": {
                    "text": job["clause"],
                    "reason": f"atom formalization failed: {exc}",
                },
            }
        answers[job["id"]] = parsed
        if isinstance(parsed.get("condition"), dict):
            lab = (parsed["condition"].get("label") or "").strip()
            if lab and lab not in known_condition_labels:
                known_condition_labels.append(lab)
            grp = parsed["condition"].get("group")
            if isinstance(grp, dict):
                rlab = (grp.get("role_label") or "").strip()
                if rlab and rlab not in known_group_labels:
                    known_group_labels.append(rlab)
        if isinstance(parsed.get("action"), dict):
            lab = (parsed["action"].get("label") or "").strip()
            if lab and lab not in known_action_labels:
                known_action_labels.append(lab)
            grp = parsed["action"].get("group")
            if isinstance(grp, dict):
                rlab = (grp.get("role_label") or "").strip()
                if rlab and rlab not in known_group_labels:
                    known_group_labels.append(rlab)

    # Deterministic vocabulary normalization: synonym labels → one symbol_id
    # Safety net: if every job was skipped (list_head/general), composition
    # would yield an empty PolicyUnitEnvelope and fail schema validation with
    # zero LLM calls — a silent DEFERRED that hides recoverable content
    # (e.g. "Within 10 days ... to set out:" truncated evidence). Re-run
    # the single longest clause as role=root so the atom formalizer still sees it.
    if jobs and len(skipped_ids) == len(jobs):
        fallback = max(jobs, key=lambda j: len((j.get("clause") or "").split()))
        fid = fallback["id"]
        print(
            f"    ⚠ all {len(jobs)} job(s) skipped — forcing LLM on [{fid}] "
            f"as role=root (substantive fallback)"
        )
        role = "root"
        payload = {
            "clause": fallback.get("clause") or "",
            "parent_type": fallback.get("parent_type") or "",
            "parent_connectors": fallback.get("parent_connectors") or [],
            "discourse": fallback.get("discourse") or "",
            "role": role,
            "pattern": fallback.get("pattern") or "",
            "sentence_index": fallback.get("sentence_index"),
            "path": fallback.get("path"),
            "known_labels": {
                "conditions": list(known_condition_labels),
                "actions": list(known_action_labels),
                "groups": list(known_group_labels),
            },
        }
        from app.llm.schemas import AtomEnvelope  # noqa: PLC0415

        content = _raw_call(
            raw_client,
            model=model,
            system_prompt=atom_prompt,
            user_payload=payload,
            timeout=timeout,
            trace_label=f"atom_{fid}_fallback",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=AtomEnvelope,
        )
        try:
            parsed = _parse_atom_response(content, role=role)
        except Exception as exc:
            warn(f"Fallback atom {fid} parse failed ({exc}); treating as unsupported")
            parsed = {
                "kind": "procedure",
                "condition": None,
                "action": None,
                "relation": None,
                "declarations": [],
                "expr": None,
                "unsupported": {
                    "text": fallback.get("clause") or "",
                    "reason": f"fallback atom formalization failed: {exc}",
                },
            }
        answers[fid] = parsed
        skipped_ids.clear()

    vocab_map = _normalize_vocabulary(
        answers,
        ontology_path=vocab_path,
        use_embeddings=vocab_embed,
    )
    metrics = {}
    if isinstance(vocab_map, dict) and "_metrics" in vocab_map:
        metrics = vocab_map.pop("_metrics") or {}
    if vocab_map:
        field(
            "Vocab normalize",
            f"{len(vocab_map)} label(s) → symbol_id"
            + (
                f"  (ontology={metrics.get('ontology_hits', 0)} "
                f"novel={metrics.get('novel_slugs', 0)} "
                f"merge={metrics.get('batch_merges', 0)} "
                f"embed={metrics.get('embed_hits', 0)})"
                if metrics else ""
            ),
        )
        for lab, sid in sorted(vocab_map.items()):
            print(f"      {lab!r:40s} → {sid}")

    if run_dir is not None:
        (run_dir / "preprocess_car_atoms.json").write_text(
            json.dumps(answers, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        (run_dir / "preprocess_vocab.json").write_text(
            json.dumps({"labels": vocab_map, "metrics": metrics}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    if vocab_learn:
        learn_report = _learn_vocab_from_answers(
            answers, ontology_path=vocab_path, dry_run=False
        )
        field(
            "Vocab learn",
            f"+{learn_report['added_labels']} label(s), "
            f"+{learn_report['new_concepts']} concept(s) → {learn_report['path']}",
        )
        for sid, lab in learn_report.get("details_labels") or []:
            print(f"      learn {lab!r:40s} → {sid}")
        if run_dir is not None:
            (run_dir / "preprocess_vocab_learn.json").write_text(
                json.dumps(learn_report, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

    from app.policy_builder.relation_rules import (  # noqa: PLC0415
        compose_envelope_from_trees,
    )

    witness_premise_facts: list[dict] = []
    node_expr_trace: dict[str, dict] = {}
    composed = compose_envelope_from_trees(
        trees=trees,
        answers=answers,
        jobs=jobs,
        proposal_id=proposal_id,
        document_id=document_id,
        span_id=span_id,
        proposer_id="arc_bench",
        canonical_condition_id=_canonical_condition_id,
        canonical_action_id=_canonical_action_id,
        canonical_group_id=_canonical_group_id,
        canonical_attribute_id=_canonical_attribute_id,
        display_name_lookup=_symbol_display_name,
        witness_premise_facts_out=witness_premise_facts,
        node_expr_trace_out=node_expr_trace if validate_composition else None,
    )
    _normalize_raw(composed)

    if run_dir is not None:
        (run_dir / "preprocess_composed.json").write_text(
            json.dumps(composed, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    if validate_composition and node_expr_trace:
        header("Composition validation (bottom-up compose vs. direct re-formalize)")
        validation_report: list[dict] = []
        agree_n = 0
        not_comparable_n = 0
        error_n = 0
        repaired_n = 0
        dropped_atoms_n = 0
        compound_skipped_n = 0
        for node_id, entry in node_expr_trace.items():
            leaf_count = entry["leaf_count"]
            # node.surface retains internal discourse-parser markers --
            # LIST_ITEM_BREAK (U+E000) marks a genuine list-item boundary
            # ahead of proper list-splitting elsewhere in discourse.py.
            # Every OTHER place that sends a node's text to an LLM (see
            # trees_to_llm_jobs's own per-leaf job/prompt construction)
            # replaces it with a space first; --validate-composition's
            # validator call was the one path that didn't, so it was
            # sending the model raw, unrendered private-use codepoints
            # sitting where a paragraph or list break should be (confirmed
            # live: several real disagreements' surface text had literal
            # "\ue000" mid-sentence). Cleaned once here so the LLM payload,
            # the printed preview, and the JSON trace file's "surface"
            # field are all consistent and all readable.
            surface = _clean_composition_surface(entry["surface"], list_item_break=LIST_ITEM_BREAK)
            surface_preview = surface[:70] + ("…" if len(surface) > 70 else "")

            if not _should_validate_composition_node(leaf_count, validate_composition_max_leaves):
                compound_skipped_n += 1
                print(
                    f"    [{node_id}] ({entry['type']:12s}) ⊘ compound span skipped "
                    f"({leaf_count} leaves > --validate-composition-max-leaves="
                    f"{validate_composition_max_leaves})  — {surface_preview!r}"
                )
                validation_report.append({
                    "node_id": node_id,
                    "type": entry["type"],
                    "surface": surface,
                    "leaf_count": leaf_count,
                    "composed_expr": entry["expr"],
                    "status": "compound_skipped",
                })
                continue

            result = _raw_validate_composition_node(
                raw_client=raw_client,
                model=model,
                timeout=timeout,
                node_path=node_id,
                node_surface=surface,
                proposal_id=proposal_id,
                document_id=document_id,
                span_id=span_id,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                canonical_condition_id=_canonical_condition_id,
                canonical_action_id=_canonical_action_id,
            )
            validated_expr = (
                _fold_assertions_to_expr(result["assertions"]) if result["ok"] else None
            )
            # A validator call that succeeded but returned zero rules is NOT
            # a disagreement -- it's expected and structural, not a defect.
            # compose_envelope_from_atoms (see its own docstring/body) can
            # only emit a rule from a condition+action pair; a span like
            # "aged 18 or over and lived in the UK for 12 months" has no
            # action of its own (the action lives in a sibling node, e.g.
            # the outer implication's consequent), so the CAR-atom model
            # this validator reuses has no way to express "just a
            # conjunction of facts" as a rule at all. That's a limitation
            # of the atom-list representation, not evidence the bottom-up
            # composition got anything wrong -- so it's reported as its own
            # "not comparable" status rather than folded into agree/disagree.
            not_comparable = (
                result["ok"] and not result["assertions"] and entry["expr"] is not None
            )
            agrees = (
                _compare_composition_exprs(entry["expr"], validated_expr)
                if result["ok"] and not not_comparable else False
            )
            status_kind = _composition_node_status(
                validator_ok=result["ok"], not_comparable=not_comparable, agrees=agrees,
            )
            agree_n += int(status_kind == "agree")
            not_comparable_n += int(status_kind == "not_comparable")
            error_n += int(status_kind == "validator_error")
            repaired_n += int(result.get("repaired", False))
            dropped_atoms_n += result.get("atoms_dropped", 0)
            repaired_tag = " [repaired]" if result.get("repaired") else ""
            dropped_tag = (
                f" [{result['atoms_dropped']} atom(s) dropped]" if result.get("atoms_dropped") else ""
            )
            status_text = {
                "validator_error": f"⚠ validator error{repaired_tag}{dropped_tag}: {result['error']}",
                "not_comparable": f"○ not comparable{repaired_tag}{dropped_tag} (no action in this span)",
                "agree": f"✓ agree{repaired_tag}{dropped_tag}",
                "disagree": f"✗ DISAGREE{repaired_tag}{dropped_tag}",
            }[status_kind]
            print(f"    [{node_id}] ({entry['type']:12s}) {status_text}  — {surface_preview!r}")
            validation_report.append({
                "node_id": node_id,
                "type": entry["type"],
                "surface": surface,
                "leaf_count": leaf_count,
                "composed_expr": entry["expr"],
                "validator_ok": result["ok"],
                "validator_error": result["error"],
                "validator_repaired": result.get("repaired", False),
                "validator_atoms_dropped": result.get("atoms_dropped", 0),
                "validator_expr": validated_expr,
                "status": status_kind,
            })
        print()
        scored_n = len(node_expr_trace) - compound_skipped_n
        # comparable_n counts only nodes where an actual apples-to-apples
        # comparison happened -- agree_n + disagree_n. Both not_comparable
        # (validator ran fine, structurally nothing to compare -- see
        # --validate-composition's own caveat) and validator_error (the
        # call never produced anything to compare at all, even after the
        # repair retry) must be excluded from this denominator, not just
        # not_comparable -- an earlier version of this line only subtracted
        # not_comparable_n, which silently counted error nodes as failed
        # comparisons and inflated the apparent disagreement rate.
        comparable_n = scored_n - not_comparable_n - error_n
        field(
            "Composition agreement",
            (f"{agree_n}/{comparable_n} comparable node(s)" if comparable_n else "0/0 comparable node(s)")
            + f" ({not_comparable_n} not comparable, no action in span;"
            f" {error_n} validator error even after repair;"
            f" {compound_skipped_n} compound span skipped, >{validate_composition_max_leaves} leaves)",
        )
        field(
            "Validator repair retries",
            f"{repaired_n}/{scored_n} scored node(s) needed the schema-repair retry to parse at all",
        )
        if dropped_atoms_n:
            field(
                "Validator atoms dropped",
                f"{dropped_atoms_n} atom(s) across {scored_n} scored node(s) individually "
                "failed validation post-coerce and were dropped rather than costing "
                "their whole node's response (see _partial_validate_atoms)",
            )
        if run_dir is not None:
            (run_dir / "preprocess_composition_validation.json").write_text(
                json.dumps(validation_report, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

    content = json.dumps(composed, ensure_ascii=False)
    try:
        return PolicyUnitEnvelope.model_validate_json(content), witness_premise_facts
    except ValidationError as exc:
        err("Composed formalization failed schema validation:")
        for e in exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        raise


def _raw_formalize_repair(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    evidence_text: str,
    envelope: Any,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
) -> Any:
    """Optional Phase 1 repair: original paragraph + candidate envelope → fixed envelope."""
    from app.llm.schemas import PolicyUnitEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    candidate = json.loads(envelope.model_dump_json())
    payload = {
        "original_text": evidence_text,
        "candidate_envelope": candidate,
    }
    content = _raw_call(
        raw_client,
        model=model,
        system_prompt=build_repair_prompt(),
        user_payload=payload,
        timeout=timeout,
        trace_label="formalize_repair",
        run_dir=run_dir,
        call_counter=call_counter,
        replay_dir=replay_dir,
        response_schema=PolicyUnitEnvelope,
    )
    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        err(f"Repair response is not valid JSON: {exc}")
        raise
    # Preserve identity fields from the candidate if the model dropped them
    for k in ("proposal_id", "proposer_id", "document_id", "span_ids", "schema_version"):
        if k not in raw_dict or raw_dict[k] in (None, "", []):
            raw_dict[k] = candidate.get(k)
    _normalize_raw(raw_dict)
    content = json.dumps(raw_dict, ensure_ascii=False)
    try:
        return PolicyUnitEnvelope.model_validate_json(content)
    except ValidationError as exc:
        err("Repair response failed schema validation:")
        for e in exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        raise


def _strip_symbols_from_expr(expr: dict[str, Any], symbol_ids: list[str]) -> dict[str, Any]:
    """Return a copy of `expr` with every bare ref to any of `symbol_ids`
    -- `ref(X)` unwrapped, or `not(ref(X))` -- replaced by
    `{"op":"bool","bool_value":true}` (vacuously true -- unconstrained, the
    same fallback Phase 2a already uses when it can't ground a fact at
    all). Used for the Issue 1b confirmatory re-verify: does the original
    finding (VALID for a PASS, or INVALID for a FAIL) still hold with the
    unwarranted sink fact's contribution removed, or was it actually
    load-bearing? No tree simplification is done (e.g. an `and` left with
    a tautological TRUE conjunct isn't collapsed) -- Z3 handles that
    equivalence itself at verify time, so there's no need to hand-simplify
    here.

    Mirrors `_bare_outcome_sink_refs`: a flagged symbol_id is neutralized
    regardless of which polarity it was actually asserted in, since the
    detection side flags on presence, not on a specific polarity. Known
    scope limit, same as the detection side: a doubly-negated occurrence
    (`not(not(ref(X)))`) only has its inner `not(ref(X))` replaced, leaving
    a stray outer `not(true)` -- i.e. a hard FALSE -- rather than a fully
    neutralized TRUE. Premises are flat fact conjunctions in every real
    example seen so far, so this doesn't arise in practice; revisit if
    that stops being true.
    """
    def walk(node: Any) -> Any:
        if not isinstance(node, dict):
            return node
        op = node.get("op")
        if op == "ref":
            sid = node.get("symbol_id") or ""
            if sid in symbol_ids:
                return {"op": "bool", "bool_value": True}
            return node
        if op == "not":
            arg = node.get("arg")
            if isinstance(arg, dict) and arg.get("op") == "ref" and (arg.get("symbol_id") or "") in symbol_ids:
                return {"op": "bool", "bool_value": True}
            return {**node, "arg": walk(arg)}
        out = dict(node)
        if out.get("args"):
            out["args"] = [walk(c) for c in out["args"]]
        for key in ("left", "right", "antecedent", "consequent", "arg"):
            if out.get(key) is not None:
                out[key] = walk(out[key])
        return out

    return walk(expr)


def _bare_ref_symbols(expr: dict[str, Any]) -> set[str]:
    """All symbol_ids referenced as a bare ref (any polarity, any depth of
    `not` wrapping) anywhere in `expr` -- no outcome-symbol filtering, no
    ordering, just the set. Generalizes the same walk `_bare_outcome_sink_
    refs` does, minus its `looks_like_outcome_symbol` filter.

    Exists for one specific use: catching the soundness-fix-plan.md Issue
    1 failure (a premise trivially predetermining the very conclusion
    being tested) on a symbol that ISN'T shaped like a deontic permission
    sink at all -- e.g. a premise directly asserting `is_a_passenger_ship
    = TRUE` where `is_a_passenger_ship` is a plain condition symbol, not a
    may_*/must_* one, so `_bare_outcome_sink_refs`'s filter never looks at
    it -- when the conclusion being verified is that exact same symbol.
    `Rules ∧ Premise` trivially "entails" a conclusion the premise already
    states outright, a false PASS with nothing to do with the rules at
    all -- the danger here is the self-reference between premise and
    conclusion, not the symbol's naming convention. See the call site
    (main(), right after conclusion_expr is known) for how this feeds the
    same `unwarranted_sink_symbols` list and the same strip +
    confirmatory-reverify machinery `_bare_outcome_sink_refs` already
    feeds, regardless of which detector flagged the symbol.
    """
    found: set[str] = set()

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        op = node.get("op")
        if op == "ref":
            sid = node.get("symbol_id") or ""
            if sid:
                found.add(sid)
            return
        if op == "not":
            walk(node.get("arg"))
            return
        for child in node.get("args") or []:
            walk(child)
        for key in ("left", "right", "antecedent", "consequent", "arg"):
            if node.get(key) is not None:
                walk(node[key])

    walk(expr)
    return found


def _bare_negative_modality_ref(conclusion: dict[str, Any]) -> str | None:
    """If `conclusion` is a bare positive ref to a symbol declared with
    `must_not` modality, return its symbol_id; otherwise None.

    Why this check is correct, as a general property of the DSL rather
    than a pattern match against observed failures: `default_action_id`
    (relation_rules.py) declares `must_not_X` as its own first-class
    symbol, distinct from `must_X` and `may_X` -- "you may X" and "you
    must not X" are different facts, each with their own symbol_id, never
    represented as `not(ref(must_X))`. It follows structurally that a bare
    `{"op": "ref", "symbol_id": "must_not_be_a_human"}` conclusion found
    `VALID` proves a NEGATIVE fact ("must not be a human" holds) --
    reporting that as "yes" misrepresents it for a plainly-phrased
    affirmative question ("Is granite a human?"), independent of which
    specific item first surfaced the shape.

    `default_action_id` guarantees every action symbol_id starts with
    exactly one of "must_not_", "must_", or "may_" -- there is no
    "may_not_" prefix path in that function -- so checking the literal
    "must_not_" prefix is a reliable, by-construction signal, not a
    fragile guess at naming convention. Only fires on a *bare* ref (not
    `not(ref(...))`, and not nested inside `and`/`or`) -- extending the
    match to those shapes would require the same kind of structural
    argument made here, which doesn't automatically transfer; scope stays
    at exactly what's structurally justified rather than guessing wider.

    Distinct from `_bare_outcome_sink_refs` above: that function flags a
    symbol appearing in the PREMISE with no scenario grounding (Issue 1 --
    the premise is hallucinating a fact). This one looks at the CONCLUSION
    after a sound derivation, and asks whether the derived fact's own
    polarity was correctly translated into the reported yes/no word -- a
    completely different failure mode from a different bug class, that
    happens to share this file's general "check the Expr shape before
    trusting it" approach.
    """
    if not isinstance(conclusion, dict) or conclusion.get("op") != "ref":
        return None
    sid = conclusion.get("symbol_id") or ""
    return sid if sid.startswith("must_not_") else None


def _negated_positive_modality_ref(conclusion: dict[str, Any]) -> str | None:
    """If `conclusion` is a bare `not(ref(X))` where X is a must_*/may_*
    symbol (i.e. X is NOT itself a `must_not_*` symbol), return X's
    symbol_id; otherwise None.

    This is an ambiguity detector, not a polarity-flip detector -- it does
    not try to guess whether the plain yes/no word should be corrected.
    General reason the shape is underdetermined, not specific to any one
    item: a conclusive finding on `not(ref(X))` establishes only whether
    `X` itself holds (INVALID => X holds; VALID => X does not). Whether
    that fact answers the plainly-asked question "yes" or "no" depends on
    how Phase 2b arrived at the `not` wrapper -- whether it's a literal
    transcription of a negation already present in the question text (in
    which case the plain, unflipped mapping already answers correctly),
    or some other translation choice entirely -- and the compiled Expr
    alone carries no trace of which. That reasoning is symmetric in the
    finding, so the caller abstains on BOTH Finding.VALID and
    Finding.INVALID for this shape. Unlike `_bare_negative_modality_ref`'s
    must_not_* case, where the DSL's own symbol-declaration rules make the
    direction structurally derivable, no comparably reliable discriminator
    exists here: not the must_*/may_* prefix, not a question-text negation
    cue, nothing found in the Expr shape itself. So this function doesn't
    try to guess a direction -- it only flags that the shape occurred;
    main() abstains rather than picking a side.

    Empirically confirmed in both finding directions, not just argued
    from first principles:

      * INVALID side: two items compiled to this identical shape and
        needed opposite answers -- one asked in substance "is it ok to
        skip an obligation" (question contained an explicit negation; the
        correct answer required reading the `not` wrapper as canceling to
        a positive "yes"), the other asked "will I be forced to comply"
        (no negation in the question at all; the `not` wrapper was a
        direct, correct translation, and the plain unflipped "no" was
        already right). An earlier version of this function tried flipping
        INVALID -> PASS/yes for this shape, which fixed the first item and
        turned the second's correct TRUE NEGATIVE into a confident FALSE
        POSITIVE -- strictly worse than the false negative it was meant to
        fix.
      * VALID side: an item asking whether an employer had acted fairly
        compiled to `not(ref(may_treat_unfairly_or_dismiss))` and was
        found VALID (the policy does prohibit unfair treatment). The naive
        VALID -> PASS/yes mapping reported "yes, the employer acted
        fairly" against gold "no" -- a FALSE POSITIVE, and the first
        unsound commit observed after the abstain-over-guess work landed.
        Note the deeper problem it exposes, which abstaining here
        contains but does not solve: "the policy forbids X" is a claim
        about the RULES, while "did this person do X" is a claim about the
        SCENARIO, and nothing downstream of Phase 2b re-checks that the
        matched conclusion is answering the question actually asked.

    Deliberately narrow, matching `_bare_negative_modality_ref`'s scope
    discipline: only a bare `not(ref(X))`, one level deep -- not nested
    inside `and`/`or`, and not a double negation of an already-negative
    `must_not_*` symbol (`not(ref(must_not_X))` is a distinct shape with
    no evidence base to draw on yet, so -- same policy as the sibling
    function -- it's left alone here rather than guessed at).

    Unlike `_bare_negative_modality_ref`, this is deliberately NOT gated
    on the absence of a question-negation cue: the whole reason Phase 2b
    reaches for this `not(ref(...))` shape in the first place is typically
    that the question itself is phrased negatively, so requiring the
    opposite would make this check dead on arrival on precisely the shape
    it needs to catch -- `_question_text_has_negation_cue` would have
    blocked the flip this function's earlier version performed on exactly
    the item that motivated it.
    """
    if not isinstance(conclusion, dict) or conclusion.get("op") != "not":
        return None
    arg = conclusion.get("arg")
    if not isinstance(arg, dict) or arg.get("op") != "ref":
        return None
    sid = arg.get("symbol_id") or ""
    if not sid or sid.startswith("must_not_"):
        return None
    # Docstring contract: only positive-modality action sinks, not arbitrary
    # condition symbols (not(ref(is_disabled)) + INVALID is a different shape).
    if not (sid.startswith("must_") or sid.startswith("may_")):
        return None
    return sid



def _conclusion_symbol_ids(conclusion: Any) -> list[str]:
    """Unique symbol_ids referenced in a conclusion Expr (dict or model)."""
    if conclusion is None:
        return []
    if not isinstance(conclusion, dict):
        try:
            return sorted(_collect_symbol_ids(conclusion))
        except Exception:
            try:
                conclusion = conclusion.model_dump()
            except Exception:
                return []
    out: list[str] = []
    seen: set[str] = set()

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if node.get("op") == "ref" and node.get("symbol_id"):
            sid = str(node["symbol_id"])
            if sid not in seen:
                seen.add(sid)
                out.append(sid)
        for v in node.values():
            if isinstance(v, dict):
                walk(v)
            elif isinstance(v, list):
                for x in v:
                    walk(x)

    walk(conclusion)
    return out




def _should_abstain_invalid_narrow_permission(
    sids: list[str] | set[str] | None,
    outcome_candidates: list[str] | None,
) -> bool:
    """True if the conclusion names exactly one candidate that looks like
    an overly NARROW variant of a broader sibling permission also present
    in `outcome_candidates` -- e.g. `may_apply_directly` picked when
    `may_apply` (or `may_apply_to_court`) is also a declared candidate.

    Weaker epistemic grounding than `_bare_negative_modality_ref` (a
    structural guarantee from the DSL's own symbol-naming rules) or
    `_negated_positive_modality_ref` (an ambiguity established by two
    conflicting confirmed examples): this heuristic was found already
    implemented, disabled, with no accompanying record of which item (if
    any) originally motivated it, and was reconnected on the inference
    that its structure indicated deliberate intent rather than an
    abandoned experiment. Treat the specific threshold below (the
    "directly" substring, the >=4-letter stem-overlap cutoff, the
    trivial-word stopword list) as inherited engineering judgment, not a
    derived or independently re-validated rule -- if it starts producing
    visibly wrong abstentions, that's grounds to narrow, retune, or drop
    it, not to defend it as principled.

    What it's reaching for: Phase 2b mapping to a "_directly_"-qualified
    permission symbol when a plainer, broader sibling exists is
    circumstantial evidence the model grabbed the more specific-sounding
    candidate without checking whether the question was actually asking
    about the narrower path in particular -- not proof either way. Rather
    than guess which of the two was meant, this treats the presence of a
    same-stem sibling as reason enough to abstain, consistent with this
    file's broader policy: an unresolved ambiguity in candidate selection
    should abstain the same way an unresolved ambiguity in conclusion
    polarity does (see `_negated_positive_modality_ref` above) rather than
    being guessed at either way.

    Deliberately narrow: only fires when the conclusion names EXACTLY one
    symbol (a multi-symbol conclusion isn't this shape at all -- indexing
    a single element out of `sids` would be arbitrary), that symbol is
    `may_*` and contains "directly", and at least one OTHER declared
    `may_*` candidate shares a >=4-letter stem word with it once trivial
    words (the, a, an, to, may, direct(ly)) are stripped. Any other shape
    returns False rather than guessing.
    """
    if not sids or len(sids) != 1:
        return False
    sid = next(iter(sids)).lower()
    if not sid.startswith("may_"):
        return False
    if "directly" not in sid:
        return False
    cands = [c.lower() for c in (outcome_candidates or []) if c]
    if not cands:
        return False
    drop = {"may", "directly", "direct", "to", "the", "a", "an"}
    stem_parts = [p for p in sid.split("_") if p and p not in drop and len(p) >= 4]
    if not stem_parts:
        return False
    for c in cands:
        if c == sid:
            continue
        if not (c.startswith("may_") or "_may_" in c):
            continue
        if any(p in c for p in stem_parts):
            return True
    return False


def _compute_force_abstain(
    *,
    finding_already_conclusive: bool,
    formalization_uncertain: bool,
    scenario_unsupported: bool,
    question_unsupported: bool,
    sink_load_bearing: bool,
    audit_ok: bool,
    question_matched: bool,
    is_bool_true: bool,
    has_ambiguity: bool,
    primary_polarity_abstain: bool,
    narrow_permission_abstain: bool,
) -> tuple[bool, list[str]]:
    """The single force_abstain decision main() commits to, extracted into
    its own pure, dependency-free function so it can be unit tested
    directly rather than only via full-pipeline trace replay.

    Returns (force_abstain, strict_translation_reasons) -- the reasons
    list is empty exactly when neither formalization_uncertain nor a
    still-relevant scenario_unsupported/question_unsupported fired, and is
    used verbatim for the "Strict benchmark gate: ..." trace message.

    scenario_unsupported / question_unsupported mean the compiler flagged
    SOME leftover text it didn't map into the premise/conclusion --
    normal and near-universal for a realistic, under-specified scenario (a
    vocabulary symbol simply not mentioned is not a translation failure;
    it's exactly what a partial scenario looks like, and verify_claim
    already handles that correctly via free variables). Confirmed live:
    an earlier, unconditional version of this check ("any unsupported
    fragment at all => abstain") discarded literally every one of the 46
    items that reached Phase 3 in a 285-item run -- including 4 sound
    Finding.VALID and 4 sound Finding.INVALID proofs. That's provably
    needless: a VALID/INVALID finding means Z3 checked every possible
    assignment of whatever facts weren't captured in the premise and the
    entailment held (or failed) regardless, so unmapped leftover
    narrative cannot have been decision-relevant to that specific proof --
    abstaining on it costs a sound result for no soundness benefit. So
    these two only count when `finding_already_conclusive` is False,
    where abstaining costs nothing since the result was inconclusive
    anyway. `formalization_uncertain` (Phase 1 module-level ERROR
    diagnostics -- WARNING-severity ones, e.g. a redundant duplicate
    rule, are visible in the trace but deliberately excluded from this
    flag by the caller, matching how backend/app/policy_builder/intake.py
    already treats that same severity split) is NOT given this carve-out
    either way -- a malformed rule can silently corrupt a verification
    regardless of which Finding it happens to produce, unlike unmapped
    narrative.

    Confirmed live, separately: an earlier version of this logic had
    `question_unsupported` ALSO appearing a second time, unscoped, further
    down in the force_abstain expression -- entirely defeating the
    scoping above whenever it mattered, since force_abstain would still
    fire on the raw flag regardless of finding_already_conclusive. Fully
    inlining the decision into one function like this, with one
    parameter per input signal used exactly once, makes that specific
    class of bug structurally harder to reintroduce.

    `has_ambiguity` gets the same finding_already_conclusive carve-out as
    scenario_unsupported/question_unsupported, on the same reasoning (an
    ambiguity note is the encoder parking an unresolved observation, not
    asserting a specific guessed value -- if that's right, it's the same
    "couldn't have been decision-relevant to an already-conclusive proof"
    argument). Weaker evidence base than the other two, flagged
    honestly: neither build_premise_prompt nor build_question_prompt
    currently instructs the model to populate `ambiguities` at all (unlike
    `unsupported_fragments`, which both prompts explicitly define), so
    this field was never observed non-empty in the batch data this fix
    was validated against -- there's no confirmed live case pinning
    "ambiguity" to "left unconstrained" the way there is for the other
    two. Low risk either way while that's true (an unexercised carve-out
    can't cause harm), but worth re-examining if a future prompt revision
    starts asking the model to populate this field.
    """
    reasons: list[str] = []
    if formalization_uncertain:
        reasons.append("formalization diagnostics")
    if scenario_unsupported and not finding_already_conclusive:
        reasons.append("unsupported scenario fragment")
    if question_unsupported and not finding_already_conclusive:
        reasons.append("unsupported question fragment")
    strict_translation_abstain = bool(reasons)
    force_abstain = (
        strict_translation_abstain
        or sink_load_bearing
        or not audit_ok
        or not question_matched
        or is_bool_true
        or (has_ambiguity and not finding_already_conclusive)
        or primary_polarity_abstain
        or narrow_permission_abstain
    )
    return force_abstain, reasons


def _finding_value(finding: Any) -> str:
    return str(getattr(finding, "value", finding) or "")


def _verdict_from_primary_finding(
    *,
    finding_value: str,
    force_abstain: bool,
    sink_load_bearing: bool,
    dual_check_refuted: bool = False,
) -> tuple[str, str, str]:
    """Map the primary solver finding to (verdict_str, color, yes/no/abstain).

    SATISFIABLE_BUT_NOT_ENTAILED is a *non-proof*, not a refutation.
    Blind closed-world FAIL on SAT is wrong (mass FNs). Only commit FAIL
    for SAT when ``dual_check_refuted`` is True: a second verify showed
    Rules ∧ Premise ⊨ ¬Conclusion (true refutation, equivalent to INVALID).

    INVALID always maps to FAIL when not force-abstained / sink-load-bearing.
    """
    if force_abstain or sink_load_bearing:
        return "DEFERRED", "33", "abstain"
    if finding_value == "VALID":
        return "PASS", "32", "yes"
    if finding_value == "INVALID":
        return "FAIL", "31", "no"
    if dual_check_refuted and finding_value == "SATISFIABLE_BUT_NOT_ENTAILED":
        return "FAIL", "31", "no"
    return "DEFERRED", "33", "abstain"


# ── Fragmented-conjunction sensitivity gate (audit finding #3) ─────────────
#
# Two rules  A -> O  and  B -> O  are model-theoretically identical to
# (A or B) -> O, and ALSO to what a mis-fragmented "A and B jointly grant O"
# compiles to. relation_rules.detect_ambiguous_same_outcome_sufficiency sees
# this and files a NON-blocking ambiguity, and the bench only abstains on ERROR
# diagnostics -- so with scenario "A" alone the bench says VALID / "yes".
#
# Gate: a VALID that depends on such a group must survive the *conjunctive
# reading*. For every flagged group we build M' in which each fragment rule
# keeps its id/guard/exceptions but its antecedent becomes (A1 and ... and Ak).
# Each rewritten rule is ENTAILED by the original (Ai -> O  implies
# (A1 and ... and Ak) -> O), so M |= M' and therefore
#         M' and P |= C   ==>   M and P |= C   under EVERY reading of the group
# (all-or, all-and, or any mix). VALID under M' is thus a sound, reading-
# independent yes; VALID only under the disjunctive reading abstains.
#
# Known cost: a GENUINE disjunction ("over 65 OR disabled") with a scenario that
# states only one branch also abstains -- nothing in the compiled rules tells the
# two cases apart (that is the detector's own point). `--fragmentation-gate off`
# restores the old behaviour so the recall cost can be measured. Only VALID
# ("yes") is gated: the false-grant direction this ambiguity produces.


def find_fragmented_sufficiency_groups(module: Any) -> dict[str, list[tuple[str, str, bool]]]:
    """outcome_sid -> [(rule_id, cond_sid, cond_negated), ...] for every outcome
    granted by 2+ rules from DIFFERENT single-symbol conditions. Same predicate
    as relation_rules.detect_ambiguous_same_outcome_sufficiency, but computed
    structurally on the compiled module (so it also covers monolithic/freeform
    Phase 1, which never runs that detector) and returning rule ids."""

    def _opv(e: Any) -> str | None:
        op = getattr(e, "op", None)
        return getattr(op, "value", op)

    by_outcome: dict[str, list[tuple[str, str, bool]]] = {}
    for rule in getattr(module, "rules", ()) or ():
        a = getattr(rule, "assertion", None)
        if a is None or _opv(a) != "implies":
            continue
        ant, cons = a.antecedent, a.consequent
        if ant is None or cons is None or _opv(cons) != "ref" or not cons.symbol_id:
            continue
        if _opv(ant) == "ref" and ant.symbol_id:
            cond = (str(ant.symbol_id), False)
        elif _opv(ant) == "not" and ant.arg is not None and _opv(ant.arg) == "ref" and ant.arg.symbol_id:
            cond = (str(ant.arg.symbol_id), True)
        else:
            continue  # compound condition: already one atom, no fragmentation risk
        by_outcome.setdefault(str(cons.symbol_id), []).append(
            (str(getattr(rule, "rule_id", "") or ""), cond[0], cond[1])
        )
    return {
        o: entries for o, entries in by_outcome.items()
        if len({c for _rid, c, _n in entries}) >= 2
    }


def check_fragmented_conjunction_sensitivity(
    *,
    verify_module: Any,
    groups: dict[str, list[tuple[str, str, bool]]],
    core_rule_ids: Any,
    expr_cls: Any,
    finding_fn: Any,
) -> tuple[bool, list[str], tuple[str, ...]]:
    """Returns (ok, reasons, fragment_rule_ids).

    ok=True  -> the VALID stands (no group involved in the proof, or it also
                holds under the conjunctive reading).
    ok=False -> abstain; `reasons` say why. Fails CLOSED: any solver result
                other than VALID under M' (including unknown/timeout) is a fail.

    `finding_fn(alt_module) -> str` runs the SAME claim against alt_module and
    returns the finding value (injected so this is testable without Z3)."""
    fragment_ids = tuple(
        rid for entries in groups.values() for rid, _c, _n in entries if rid
    )
    if not fragment_ids:
        return True, [], ()
    # A proof whose unsat core avoids every fragment rule survives the rewrite
    # unchanged (the core rules are all still present in M'), so skip the call.
    if not (set(fragment_ids) & {str(r) for r in (core_rule_ids or ())}):
        return True, [], fragment_ids

    def _lit(cond_sid: str, negated: bool) -> dict[str, Any]:
        node: dict[str, Any] = {"op": "ref", "symbol_id": cond_sid}
        return {"op": "not", "arg": node} if negated else node

    new_ant: dict[str, dict[str, Any]] = {}   # rule_id -> conjunction dict
    outcome_of: dict[str, str] = {}
    for outcome, entries in groups.items():
        lits: list[dict[str, Any]] = []
        seen_lit: set[tuple[str, bool]] = set()
        for _rid, cond, neg in entries:
            if (cond, neg) not in seen_lit:
                seen_lit.add((cond, neg))
                lits.append(_lit(cond, neg))
        conj = {"op": "and", "args": lits}
        for rid, _cond, _neg in entries:
            new_ant[rid] = conj
            outcome_of[rid] = outcome

    rewritten = []
    for rule in verify_module.rules:
        rid = str(getattr(rule, "rule_id", "") or "")
        if rid in new_ant:
            assertion = expr_cls.model_validate({
                "op": "implies",
                "antecedent": new_ant[rid],
                "consequent": {"op": "ref", "symbol_id": outcome_of[rid]},
            })
            rule = rule.model_copy(update={"assertion": assertion})
        rewritten.append(rule)
    alt = verify_module.model_copy(update={"rules": tuple(rewritten)})

    try:
        alt_finding = str(finding_fn(alt))
    except Exception as exc:  # noqa: BLE001 -- fail closed
        return False, [f"conjunctive-reading re-verify failed ({type(exc).__name__}: {exc})"], fragment_ids
    if alt_finding == "VALID":
        return True, [], fragment_ids
    outs = ", ".join(sorted(groups))
    return False, [
        f"proof relies on rules that independently grant {outs} from different "
        "conditions; under the conjunctive reading (all conditions required) the "
        f"conclusion is {alt_finding}, so the 'yes' holds only if the source meant OR"
    ], fragment_ids


# ── Deontic exclusion axioms (audit finding #2) ────────────────────────────
#
# Phase 1 mints ``may_X``, ``must_X`` and ``must_not_X`` as three unrelated
# Boolean symbols (relation_rules.default_action_id). Nothing in the solver
# says "banned" excludes "permitted", so with
#     A -> must_not_apply      B -> may_apply      scenario: A and B
# Z3 happily derives may_apply (VALID -> "yes") while the same model also
# derives the ban. These axioms add the missing background theory:
#
#     must_not_X -> not may_X        a prohibition excludes the permission
#     must_not_X -> not must_X       no contradictory obligations
#
# They are deliberately EXCLUSION-ONLY: they remove models, they never
# license a positive conclusion. In particular ``must_X -> may_X`` ("ought
# implies may") is NOT added, because it would manufacture new "yes" answers.
#
# Effects on verdicts: a scenario that triggers both a ban and a permission
# for the same action now yields IMPOSSIBLE_PREMISES (-> abstain) instead of a
# confident VALID; and a triggered ban now makes ``may_X`` INVALID (-> "no")
# where it used to be an unresolved SATISFIABLE_BUT_NOT_ENTAILED.
#
# IMPORTANT: verification-time only. These rules must never be added to the
# module that infer_outcome_symbols / the semantic audit / the report see: they
# use must_not_X as an antecedent, which would demote every ban from a "sink"
# to an "input" and silently delete it from the outcome candidates.
# Scope limit: pairs are matched on the EXACT stem after the modality prefix
# (may_apply <-> must_not_apply). A ban of a differently-worded action
# (must_not_apply_directly vs may_apply) is not linked.

# Re-export shared deontic helpers (implementation lives in app.dsl.deontic).
# Lazy import so this module remains importable without pydantic for the
# pure truth-table tests in tests/test_deontic_axioms.py when backend is
# on PYTHONPATH.

def _deontic_split(symbol_id: str):
    from app.dsl.deontic import deontic_split
    return deontic_split(symbol_id)


def build_deontic_axiom_rules(module, *, rule_cls, expr_cls):
    from app.dsl.deontic import build_deontic_axiom_rules as _build
    return _build(module, rule_cls=rule_cls, expr_cls=expr_cls)


def with_deontic_axioms(module, *, rule_cls, expr_cls):
    from app.dsl.deontic import with_deontic_axioms as _with
    return _with(module, rule_cls=rule_cls, expr_cls=expr_cls)


_DEONTIC_AXIOM_PREFIX = "deontic_axiom_"


def _negate_expr_dict(expr: dict[str, Any]) -> dict[str, Any]:
    """Build ¬E for dual-check denial. Double-negation cancels."""
    if not isinstance(expr, dict):
        return {"op": "not", "arg": expr}
    op = expr.get("op")
    if op == "not" and isinstance(expr.get("arg"), dict):
        return dict(expr["arg"])
    return {"op": "not", "arg": expr}


# Max distinct atoms for the exhaustive propositional check below. 2**14 = 16k
# assignments of a small tree: microseconds-to-milliseconds, so this is a
# per-item cost nobody will notice, and a conclusion with more than 14 distinct
# atoms is not a realistic question encoding.
_TAUTOLOGY_MAX_ATOMS = 14


def _prop_tree(expr: Any, _depth: int = 0) -> tuple:
    """Reduce an Expr (pydantic model or plain dict) to a nested tuple over the
    propositional connectives only:

        ("bool", v) | ("ref", sid) | ("not", t) | ("and", [t..]) |
        ("or", [t..]) | ("implies", a, c) | ("opaque", key)

    Anything else (comparisons, arithmetic, forall/exists, enum literals) is an
    *opaque atom* keyed by its canonical JSON. Treating an opaque subterm as a
    free Boolean is sound for tautology detection: if the formula is valid for
    every value of the opaque atoms it is valid for the values they can really
    take. It is incomplete (``gt(x,5) or le(x,5)`` is not caught) but never
    wrong in the unsafe direction."""

    def _get(e: Any, name: str) -> Any:
        return e.get(name) if isinstance(e, dict) else getattr(e, name, None)

    def _opaque(e: Any) -> tuple:
        dump = getattr(e, "model_dump", None)
        raw = dump() if callable(dump) else e
        return ("opaque", json.dumps(raw, sort_keys=True, default=str))

    if expr is None or _depth > 200:
        return ("opaque", "<none-or-too-deep>")
    op = _get(expr, "op")
    op = getattr(op, "value", op)
    if op == "bool":
        return ("bool", bool(_get(expr, "bool_value")))
    if op == "ref":
        return ("ref", str(_get(expr, "symbol_id") or ""))
    if op == "not":
        return ("not", _prop_tree(_get(expr, "arg"), _depth + 1))
    if op in ("and", "or"):
        return (op, [_prop_tree(a, _depth + 1) for a in (_get(expr, "args") or [])])
    if op == "implies":
        return (
            "implies",
            _prop_tree(_get(expr, "antecedent"), _depth + 1),
            _prop_tree(_get(expr, "consequent"), _depth + 1),
        )
    return _opaque(expr)


def _prop_atoms(tree: tuple, acc: set[tuple]) -> set[tuple]:
    kind = tree[0]
    if kind in ("ref", "opaque"):
        acc.add(tree)
    elif kind == "not":
        _prop_atoms(tree[1], acc)
    elif kind in ("and", "or"):
        for t in tree[1]:
            _prop_atoms(t, acc)
    elif kind == "implies":
        _prop_atoms(tree[1], acc)
        _prop_atoms(tree[2], acc)
    return acc


def _prop_eval(tree: tuple, env: dict[tuple, bool]) -> bool:
    kind = tree[0]
    if kind == "bool":
        return tree[1]
    if kind in ("ref", "opaque"):
        return env[tree]
    if kind == "not":
        return not _prop_eval(tree[1], env)
    if kind == "and":
        return all(_prop_eval(t, env) for t in tree[1])  # and() == True, as in Z3
    if kind == "or":
        return any(_prop_eval(t, env) for t in tree[1])  # or() == False, as in Z3
    return (not _prop_eval(tree[1], env)) or _prop_eval(tree[2], env)


def _is_tautology_structural(expr: Any, _depth: int = 0) -> bool:
    """Legacy shape-matching fallback (bare true / implies(_,true) /
    or(...,true,...) / not(false)). Only used when the exhaustive check in
    ``_is_tautology_true`` is skipped for having too many atoms."""
    if expr is None or _depth > 6:
        return False

    def _get(e: Any, name: str) -> Any:
        return e.get(name) if isinstance(e, dict) else getattr(e, name, None)

    op_val = getattr(_get(expr, "op"), "value", _get(expr, "op"))
    if op_val == "bool":
        return _get(expr, "bool_value") is True
    if op_val == "implies":
        return _is_tautology_structural(_get(expr, "consequent"), _depth + 1)
    if op_val == "or":
        return any(
            _is_tautology_structural(a, _depth + 1) for a in (_get(expr, "args") or [])
        )
    if op_val == "not":
        arg = _get(expr, "arg")
        arg_op = getattr(_get(arg, "op"), "value", _get(arg, "op"))
        return arg_op == "bool" and _get(arg, "bool_value") is False
    return False


def _is_tautology_true(expr: Any) -> bool:
    """True iff `expr` is a propositional tautology, i.e. entailed by ANY
    premise under ANY rule set (Rules ∧ Premise ⊨ expr holds vacuously).

    Such a conclusion is a guaranteed false PASS with zero discriminating
    power, so main() routes it to abstain before it reaches the solver.

    This used to be a shape matcher that recognised four syntactic forms
    (true, implies(_,true), or(..,true,..), not(false)). It missed
    ``or(a, not a)``, ``implies(a, a)``, ``and(true, true)``,
    ``not(not(true))`` and every other tautology that does not literally
    contain a ``true`` node -- and ``_compile_conclusion_atoms`` can emit
    ``or(may_X, not(may_X))`` from a two-polarity selection of one symbol.

    It is now a semantic check: exhaustive truth-table over the distinct
    atoms (refs, plus opaque non-propositional subterms -- see _prop_tree),
    which is complete for propositional structure. It is exact for the
    Boolean-only rule fragment this bench compiles; for a formula with
    more than _TAUTOLOGY_MAX_ATOMS atoms it falls back to the legacy shape
    matcher rather than spending 2**n evaluations.

    Handles both pydantic Expr objects and plain dicts."""
    if expr is None:
        return False
    tree = _prop_tree(expr)
    atoms = sorted(_prop_atoms(tree, set()))
    if len(atoms) > _TAUTOLOGY_MAX_ATOMS:
        return _is_tautology_structural(expr)
    for mask in range(1 << len(atoms)):
        env = {a: bool((mask >> i) & 1) for i, a in enumerate(atoms)}
        if not _prop_eval(tree, env):
            return False
    return True


# Negation cues checked against the RAW question text (not the matched
# symbol) before flipping a verdict -- a question can legitimately be
# phrased negatively itself ("Must the tenant NOT sublet?"), in which case
# a VALID must_not_* match is already answering "yes" correctly and must
# not be flipped. This list is seeded from observed cases requiring the
# flip, none of which contained any of these cues -- not a guess at
# exhaustive coverage of every way a question can be phrased negatively.
_QUESTION_NEGATION_CUES = (
    " not ", "n't", "never", "cannot", "can't", "won't", "without",
)


def _question_text_has_negation_cue(question_text: str) -> bool:
    q = f" {(question_text or '').lower()} "
    return any(cue in q for cue in _QUESTION_NEGATION_CUES)


def _bare_outcome_sink_refs(expr: dict[str, Any]) -> list[str]:
    """Collect every symbol_id referenced as a bare ref (positive OR
    negative -- `ref(X)` unwrapped, or `not(ref(X))`) whose id looks like a
    permission/obligation sink (`looks_like_outcome_symbol`). Operates on a
    plain dict -- e.g. `premise.model_dump()` at the real call site, or a
    literal dict in tests -- so this is testable without a pydantic import.

    This is the structural half of the soundness-fix-plan.md Issue 1
    guard: a premise that asserts a may_*/must_* sink directly, with
    nothing in the scenario grounding it, predetermines the very
    conclusion being tested rather than deriving it. That failure is
    polarity-symmetric by construction -- a bare `ref(may_claim_back_25p)`
    with no grounding forces a trivial, unearned VALID exactly as readily
    as a bare `not(ref(may_claim_back_25p))` forces a trivial, unearned
    INVALID (the premise directly containing the negated conclusion is no
    more justified than it directly containing the conclusion). Both
    directions are equally capable of predetermining the outcome, so a
    bare ref is flagged regardless of how many `not`s wrap it -- polarity
    doesn't change whether the premise is doing something it shouldn't
    (hard-coding an outcome symbol's value with no textual basis), only
    which verdict direction it corrupts, and only checking one polarity
    would leave the other as an active false-negative source with no
    guard at all. Scope note: premises in this DSL are flat fact
    conjunctions, not general logical formulas -- rules (implies) live in
    the policy module, not the scenario -- so this only looks for a ref
    reached through zero or more direct `not` wrappers, not full De Morgan
    scope through every connective. If a premise Expr ever legitimately
    needs `implies`/`eq` at the top level, this will need revisiting.
    """
    from app.policy_builder.relation_rules import looks_like_outcome_symbol  # noqa: PLC0415

    found: list[str] = []

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        op = node.get("op")
        if op == "ref":
            sid = node.get("symbol_id") or ""
            if looks_like_outcome_symbol(sid):
                found.append(sid)
            return
        if op == "not":
            walk(node.get("arg"))
            return
        for child in node.get("args") or []:
            walk(child)
        for key in ("left", "right", "antecedent", "consequent", "arg"):
            if node.get(key) is not None:
                walk(node[key])

    walk(expr)
    seen: set[str] = set()
    ordered: list[str] = []
    for sid in found:
        if sid not in seen:
            seen.add(sid)
            ordered.append(sid)
    return ordered


def _premise_sink_grounded_in_scenario(
    symbol_id: str, scenario_text: str, vocab: dict[str, Any],
) -> bool:
    """Does the scenario text actually corroborate this outcome-sink
    symbol, or does the guard have only the bare symbol_id to go on?

    Reuses the same token-overlap heuristic Phase 2b's own "conclusion
    shares no content tokens with the question" check already relies on,
    rather than inventing a second matcher. This matters for calibration,
    not just code reuse: a `may_*`/`must_*` prefix isn't unique to genuine
    deontic permissions/obligations -- the same prefix convention is used
    for plain factual properties too (e.g. a scenario literally stating
    "X is mortal" legitimately grounds a symbol like `must_be_mortal`). A
    guard keyed only on the symbol_id's prefix shape, with no real
    corroboration check, would false-flag that whole class of legitimately
    grounded premises. Checking token overlap against the symbol's own
    label/description (not just presence of the symbol_id) is what tells
    a genuinely ungrounded case ("I care for her" against
    `may_help_make_decisions` -- no real overlap) apart from a grounded
    one ("X is mortal" against `must_be_mortal` -- real overlap).

    Plain token overlap alone isn't quite enough either, though -- it
    catches "topically unrelated" but not "topically related yet still
    unsettled". Example of why: the scenario "...I was approached by a
    charity asking permission to claim back my tax" genuinely shares
    tokens ("claim", "back") with `may_claim_back_25p`'s label, so plain
    overlap alone would call this grounded -- but "asking permission to"
    describes a pending request, not a fact the scenario has settled
    either way, and a premise hard-coding that symbol's value from this
    sentence alone would be exactly as ungrounded as a zero-overlap case.
    So: overlap is checked per-sentence (via discourse.py's own sentence
    splitter, not a naive regex split -- handles abbreviations/decimals
    the same way the real evidence-span parsing does), and a sentence only
    counts as grounding if it has the overlap AND isn't itself framed as a
    pending request. This is deliberately a per-sentence check, not a
    whole-scenario veto: a scenario mixing a genuine settled fact in one
    sentence with an unrelated pending request in another must still
    trust the settled one. Only when EVERY sentence containing the
    overlap is request-framed does this return False.
    """
    label = ""
    for sym in vocab.get("symbols", []):
        if sym.get("symbol_id") == symbol_id:
            label = sym.get("name") or sym.get("description") or ""
            break
    if not label:
        return False
    label_toks = _symbol_tokens(symbol_id, label)

    from app.policy_builder.discourse import split_sentences  # noqa: PLC0415

    for sentence in split_sentences(scenario_text):
        sentence_toks = _expand_question_tokens(sentence)
        if not (sentence_toks & label_toks):
            continue
        sentence_l = sentence.lower()
        if not any(cue in sentence_l for cue in _PENDING_REQUEST_CUES):
            return True
    # Either no overlap anywhere or every overlapping sentence was
    # request-framed -- not grounded either way.
    return False


# Phrases that frame a clause as a pending request, application, or desire
# rather than a settled fact -- "asking permission to X" or "wants to X" is
# not the same claim as "X is true". Deliberately narrow and request-verb-
# specific (not e.g. a bare "if ", which is both far too broad -- most
# scenarios legitimately use "if" for real conditions -- and already
# handled on the composition side by relation_rules.py's own hedge cues;
# this list is about a DIFFERENT thing, whether a fact has been settled at
# all, not whether a rule's antecedent is conditional).
_PENDING_REQUEST_CUES = (
    "asking", "asked for", "ask for", "asking for",
    "requesting", "requested", "request for",
    "wants to", "wanted to", "wants me to", "wanted me to",
    "would like to", "would like me to",
    "applying for", "applied for",
    "hoping to", "hopes to", "hoped to", "hope to",
)


def _finalize_premise_envelope(
    envelope: Any,
    *,
    scenario_text: str,
    vocab: dict[str, Any],
    raw_client: Any,
    model: str,
    timeout: float,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None,
) -> Any:
    """soundness-fix-plan.md Issue 1b: the deterministic backstop behind
    the prompt rule in build_premise_prompt() ("never use outcome/
    permission sinks as premise facts unless the scenario explicitly
    states the permission already holds"). The prompt rule alone was
    confirmed insufficient -- the model violates it on surface patterns
    (caregiving language, etc.) the one prompt example doesn't cover, and
    a violation here can flip a real "no" into a false "yes" -- or, in
    the opposite direction (a premise directly asserting `NOT
    may_claim_back_25p` with no textual basis), flip a real "yes" into a
    false "no". Either direction is a strictly
    worse failure than anything else Phase 2 guards against today
    (everything else fails safe, into an abstain) -- an active wrong
    answer, not a missed one -- so both polarities are covered.

    One targeted repair round-trip on first offense, naming the specific
    symbol_id and quoting the broken rule -- the same kind of specific,
    item-grounded feedback that's already worked better than a generic
    retry elsewhere in this pipeline. If the premise still asserts an
    unwarranted sink after that (or the repair call itself fails), this
    does NOT raise or abort the item -- a scenario can state other, real
    facts alongside an ungrounded one, and throwing the whole premise away
    would lose those too. Instead it flags the envelope
    (`unwarranted_sink_symbols`) so the Phase 3 verdict logic downstream
    can downgrade a PASS or FAIL that turns out to actually depend on the
    unwarranted fact, while leaving an unaffected result alone.
    """
    premise_dict = envelope.premise.model_dump()
    suspects = [
        sid for sid in _bare_outcome_sink_refs(premise_dict)
        if not _premise_sink_grounded_in_scenario(sid, scenario_text, vocab)
    ]
    if not suspects:
        return envelope

    warn(
        "Premise asserts outcome/permission sink(s) as a raw fact with no "
        f"scenario grounding found: {', '.join(suspects)}. Attempting a "
        "targeted repair pass …"
    )
    rule_text = (
        "Never use outcome / permission sinks (may_*, must_*) as premise "
        "facts -- in either polarity -- unless the scenario explicitly "
        "states that the permission already holds (positive) or has been "
        "denied/does not hold (negative)."
    )
    repair_payload = {
        "original_text": scenario_text,
        "candidate_envelope": json.loads(envelope.model_dump_json()),
        "validation_error": [
            {
                "loc": ["premise"],
                "msg": (
                    f"symbol_id '{sid}' is asserted as a bare fact (true or "
                    f"false) with no textual basis, but the rule it must "
                    f"follow is: {rule_text!r} Point to the exact scenario "
                    "text that states this permission or obligation already "
                    "holds or has been denied, or remove it from the premise."
                ),
            }
            for sid in suspects
        ],
    }
    try:
        repair_content = _raw_call(
            raw_client,
            model=model,
            system_prompt=build_phase2_repair_prompt(kind="premise"),
            user_payload=repair_payload,
            timeout=timeout,
            trace_label="scenario_sink_repair",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=type(envelope),
        )
        repair_dict = json.loads(repair_content)
        if not isinstance(repair_dict, dict):
            raise ValueError("repair response is not a JSON object")
        for k in ("schema_version", "translator_id", "policy_model_id", "policy_semantic_hash"):
            if k not in repair_dict or repair_dict[k] in (None, "", []):
                repair_dict[k] = getattr(envelope, k)
        _normalize_raw(repair_dict)
        repair_dict = _coerce_phase2_envelope(repair_dict, kind="premise")
        new_envelope = type(envelope).model_validate(repair_dict)
    except Exception as repair_exc:
        # consume-bundle has no live LLM — repair hop is intentionally skipped.
        # To avoid hiding valid FAIL ("no") answers behind sink_load_bearing downgrade,
        # deterministically strip the unwarranted sink facts instead of flagging them.
        if _CONSUME_BUNDLE_MODE:
            try:
                cleaned_dict = _strip_symbols_from_expr(premise_dict, suspects)
                from app.dsl.ast import Expr as _RepairExpr  # noqa: PLC0415
                cleaned_premise = _RepairExpr.model_validate(cleaned_dict)
                new_env = envelope.model_copy(update={"premise": cleaned_premise, "unwarranted_sink_symbols": []})
                warn(
                    f"consume-bundle: sink repair unavailable ({repair_exc}); "
                    f"deterministically stripped unwarranted sink(s) {', '.join(suspects)} "
                    "to avoid load-bearing downgrade — FAIL/no can still appear."
                )
                return new_env
            except Exception as strip_exc:
                warn(f"consume-bundle deterministic strip failed ({strip_exc}); falling back to flagged envelope")
        err(f"Premise sink repair pass failed: {repair_exc}")
        envelope.unwarranted_sink_symbols = suspects
        return envelope

    new_premise_dict = new_envelope.premise.model_dump()
    still_suspect = [
        sid for sid in _bare_outcome_sink_refs(new_premise_dict)
        if not _premise_sink_grounded_in_scenario(sid, scenario_text, vocab)
    ]
    if still_suspect:
        warn(
            "Premise still asserts unwarranted sink fact(s) after repair: "
            f"{', '.join(still_suspect)}. A PASS depending on this will be "
            "downgraded to abstain rather than accepted."
        )
        new_envelope.unwarranted_sink_symbols = still_suspect
    else:
        ok("Premise sink repair pass resolved the unwarranted fact(s).")
    return new_envelope


def _raw_translate_scenario_atoms(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    scenario_text: str,
    vocab: dict[str, Any],
    user_payload: dict[str, Any],
    envelope_cls: type,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None,
) -> Any:
    """Phase 2a, CAR-atom path (local models, has_groups=False only -- see
    the call site in _raw_translate_scenario). Asks for a flat list of
    (symbol_id, polarity) facts instead of a premise Expr, deterministically
    compiles it into one via _compile_premise_atoms, and returns an
    `envelope_cls` instance -- the exact same type the full-Expr path
    returns, so callers (Phase 3 verification, the sink-repair pass in
    _finalize_premise_envelope) never need to know which path produced it.
    """
    from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: PLC0415

    class _Atom(BaseModel):
        model_config = ConfigDict(extra="forbid")
        symbol_id: str = Field(min_length=1, max_length=64)
        polarity: str = "positive"

    class _AtomEnvelope(BaseModel):
        model_config = ConfigDict(extra="forbid")
        schema_version: str
        translator_id: str
        policy_model_id: str
        policy_semantic_hash: str
        facts: list[_Atom] = Field(default_factory=list)
        ambiguities: list[dict[str, Any]] = Field(default_factory=list)
        unsupported_fragments: list[dict[str, Any]] = Field(default_factory=list)

    def _once() -> str:
        return _raw_call(
            raw_client,
            model=model,
            system_prompt=build_premise_atom_prompt(),
            user_payload=user_payload,
            timeout=timeout,
            trace_label="scenario_atoms",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=_AtomEnvelope,
        )

    try:
        content = _once()
    except (TimeoutError, OSError, ConnectionError) as exc:
        err(f"Scenario atom encoding timed out or failed transport ({exc}); retrying once …")
        content = _once()

    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        err(f"Scenario atom encoding response is not valid JSON: {exc}")
        raise

    if isinstance(raw_dict, dict):
        raw_dict = _coerce_phase2_atom_envelope(raw_dict, kind="premise_atoms")
    else:
        err(
            "Scenario atom encoding response is not a JSON object "
            f"(got {type(raw_dict).__name__}); will attempt repair"
        )
        raw_dict = _wrap_non_dict_phase2_response(raw_dict)

    def _build_envelope(atom_dict: dict[str, Any]) -> Any:
        premise, dropped = _compile_premise_atoms(
            [f for f in (atom_dict.get("facts") or []) if isinstance(f, dict)],
            vocab=vocab,
        )
        unsupported = list(atom_dict.get("unsupported_fragments") or [])
        for sid in dropped:
            unsupported.append({
                "text": sid,
                "reason": "symbol_id did not match this item's policy vocabulary",
            })
        return envelope_cls.model_validate({
            "schema_version": atom_dict.get("schema_version") or "0.2",
            "translator_id": atom_dict.get("translator_id") or user_payload["translator_id"],
            "policy_model_id": atom_dict.get("policy_model_id") or user_payload["policy_model_id"],
            "policy_semantic_hash": (
                atom_dict.get("policy_semantic_hash") or user_payload["policy_semantic_hash"]
            ),
            "premise": premise,
            "group_instantiations": [],
            "ambiguities": atom_dict.get("ambiguities") or [],
            "unsupported_fragments": unsupported,
        })

    try:
        atoms = _AtomEnvelope.model_validate(raw_dict)
        return _build_envelope(atoms.model_dump())
    except ValidationError as first_exc:
        err("Scenario atom encoding failed schema validation:")
        for e in first_exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        err("Attempting Phase 2a atom repair pass …")
        repair_payload = {
            "original_text": scenario_text,
            "candidate_envelope": raw_dict,
            "validation_error": json.loads(first_exc.json()),
        }
        try:
            repair_content = _raw_call(
                raw_client,
                model=model,
                system_prompt=build_phase2_atom_repair_prompt(kind="premise_atoms"),
                user_payload=repair_payload,
                timeout=timeout,
                trace_label="scenario_atoms_repair",
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                response_schema=_AtomEnvelope,
            )
            repair_dict = json.loads(repair_content)
            if not isinstance(repair_dict, dict):
                raise ValueError("repair response is not a JSON object")
            repair_dict = _coerce_phase2_atom_envelope(repair_dict, kind="premise_atoms")
            atoms = _AtomEnvelope.model_validate(repair_dict)
            return _build_envelope(atoms.model_dump())
        except Exception as repair_exc:
            err(f"Scenario atom repair also failed: {repair_exc}")
            raise first_exc from repair_exc


def _raw_translate_scenario(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    scenario_text: str,
    module: Any,
    translator_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
) -> Any:
    """Phase 2a: scenario → premise Expr (Scenario factor of the entailment)."""
    from app.dsl.ast import Expr  # noqa: PLC0415
    from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
    from app.llm.services import policy_vocabulary  # noqa: PLC0415
    from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: PLC0415

    class _BenchPremiseEnvelope(BaseModel):
        model_config = ConfigDict(extra="forbid")
        schema_version: str
        translator_id: str
        policy_model_id: str
        policy_semantic_hash: str
        premise: Expr
        group_instantiations: list[dict[str, Any]] = Field(default_factory=list)
        ambiguities: list[dict[str, Any]] = Field(default_factory=list)
        unsupported_fragments: list[dict[str, Any]] = Field(default_factory=list)
        # Populated by _finalize_premise_envelope, never by the model's own
        # JSON -- soundness-fix-plan.md Issue 1b. Empty unless a bare
        # positive may_*/must_* premise fact survived a targeted repair
        # pass with no scenario grounding found for it.
        unwarranted_sink_symbols: list[str] = Field(default_factory=list)

    full_vocab = policy_vocabulary(module)
    # Scenario encoding uses the FULL vocabulary, never filtered -- see
    # _filter_vocabulary_for_text's docstring for why. No phase may use
    # lexical filtering to delete semantic candidates before translation.
    filtered_vocab = full_vocab
    has_groups = bool(filtered_vocab.get("groups"))

    user_payload = {
        "translator_id":        translator_id,
        "policy_model_id":      module.module_id,
        "policy_semantic_hash": module_semantic_hash(module),
        "scenario":              scenario_text,
        "policy_vocabulary":     filtered_vocab,
    }

    # The atom shortcut cannot carry the required semantic audit, so the
    # benchmark always uses the full envelope path regardless of provider.
    use_atom_shortcut = False
    if use_atom_shortcut and _LLM_PROVIDER_NAME == "ollama" and not has_groups:
        # See the "Phase 2 CAR-atom path" comment above _resolve_atom_symbol_id
        # for why: this item has no groups, so its premise is guaranteed to
        # reduce to the flat bool-true/ref-or-not/and(args) shape
        # _compile_premise_atoms builds deterministically -- no reason to
        # ask a local model to author that Expr JSON by hand.
        envelope = _raw_translate_scenario_atoms(
            raw_client=raw_client,
            model=model,
            timeout=timeout,
            scenario_text=scenario_text,
            vocab=filtered_vocab,
            user_payload=user_payload,
            envelope_cls=_BenchPremiseEnvelope,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )
        return _finalize_premise_envelope(
            envelope,
            scenario_text=scenario_text,
            vocab=filtered_vocab,
            raw_client=raw_client,
            model=model,
            timeout=timeout,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )

    def _once() -> str:
        return _raw_call(
            raw_client,
            model=model,
            system_prompt=build_premise_prompt(has_groups=bool(filtered_vocab.get("groups"))),
            user_payload=user_payload,
            timeout=timeout,
            trace_label="scenario",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=_BenchPremiseEnvelope,
        )

    try:
        content = _once()
    except (TimeoutError, OSError, ConnectionError) as exc:
        # One automatic retry on timeout / transport failure only.
        err(f"Scenario encoding timed out or failed transport ({exc}); retrying once …")
        content = _once()

    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        err(f"Scenario encoding response is not valid JSON: {exc}")
        raise

    if isinstance(raw_dict, dict):
        _normalize_raw(raw_dict)
        raw_dict = _coerce_phase2_envelope(raw_dict, kind="premise")
    else:
        # e.g. the whole response was a bare `true`/`false` rather than an
        # envelope object. Don't give up here --
        # wrap it so it flows into the normal validate/repair path below
        # instead of a hard, unrepaired abort. The raw value is preserved
        # under a marker key so the repair prompt still sees what the model
        # actually said, not just "everything was missing".
        err(f"Scenario encoding response is not a JSON object (got {type(raw_dict).__name__}); will attempt repair")
        raw_dict = _wrap_non_dict_phase2_response(raw_dict)
    bare_fragment = _bare_unsupported_fragment_shape(raw_dict)
    if bare_fragment is not None:
        err(
            "Scenario encoding could not match the text to the policy "
            f"vocabulary: {bare_fragment['reason'] or '(no reason given)'}"
        )
        raise ValueError(
            f"Scenario encoding returned no matchable premise: {bare_fragment['text'][:200]}"
        )
    content = json.dumps(raw_dict, ensure_ascii=False)

    class _ScenarioSemanticAudit(BaseModel):
        model_config = ConfigDict(extra="forbid")
        supported: bool
        reason: str

    def _finalize(envelope: Any) -> Any:
        finalized = _finalize_premise_envelope(
            envelope,
            scenario_text=scenario_text,
            vocab=filtered_vocab,
            raw_client=raw_client,
            model=model,
            timeout=timeout,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )
        audit_payload = {
            "scenario": scenario_text,
            "candidate_premise": finalized.premise.model_dump(),
            "policy_vocabulary": filtered_vocab,
        }
        audit_prompt = "\n".join([
            "You are a strict scenario-grounding auditor.",
            "Decide whether candidate_premise contains only facts explicitly",
            "stated in scenario using the supplied policy_vocabulary.",
            "Do not accept lexical similarity, intent, relationship, request,",
            "plausible inference, or an unstated complement as support.",
            "If any asserted fact is unsupported or mapping is ambiguous, set",
            "supported=false. Return only {\"supported\":true|false,\"reason\":\"...\"}.",
        ])
        try:
            audit_content = _raw_call(
                raw_client, model=model, system_prompt=audit_prompt,
                user_payload=audit_payload, timeout=timeout,
                trace_label="scenario_semantic_audit", run_dir=run_dir,
                call_counter=call_counter, replay_dir=replay_dir,
                response_schema=_ScenarioSemanticAudit,
            )
            audit = _ScenarioSemanticAudit.model_validate_json(audit_content)
        except OfflineSecondarySkip as exc:
            # Three-step offline protocol: drop the LLM audit, keep the
            # compiled premise, tag llm_audit=skipped. Do NOT treat skip as
            # supported=false (that would inject an unsupported fragment)
            # and do NOT stub supported=true.
            warn(
                f"scenario semantic audit skipped ({exc}) — "
                "llm_audit=skipped; keeping the compiled premise."
            )
            return finalized
        except Exception as exc:
            if _CONSUME_BUNDLE_MODE:
                warn(
                    f"scenario semantic audit unavailable ({type(exc).__name__}: {exc}) — "
                    "llm_audit=skipped; keeping the compiled premise."
                )
                return finalized
            audit = _ScenarioSemanticAudit(
                supported=False, reason=f"semantic audit unavailable: {type(exc).__name__}",
            )
        if audit.supported:
            return finalized
        return finalized.model_copy(update={
            "unsupported_fragments": [*finalized.unsupported_fragments, {
                "text": scenario_text,
                "reason": f"scenario-grounding audit abstained: {audit.reason}",
            }],
        })

    try:
        return _finalize(_BenchPremiseEnvelope.model_validate_json(content))
    except ValidationError as first_exc:
        err("Scenario encoding failed schema validation:")
        for e in first_exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        # LLM repair fallback (mirrors _raw_formalize_repair).
        err("Attempting Phase 2a repair pass …")
        repair_payload = {
            "original_text": scenario_text,
            "candidate_envelope": raw_dict,
            # Not first_exc.errors() directly -- Pydantic embeds the raw
            # exception object in ctx.error for any error raised from a
            # custom validator's `raise ValueError(...)` (exactly what
            # "enum requires enum_id and enum_member" is), and that's not
            # JSON-serializable. json.loads(first_exc.json()) is Pydantic's
            # own JSON-safe serialization of the same error detail -- the
            # raw .errors() call here crashed
            # the repair pass itself with "Object of type ValueError is
            # not JSON serializable", before the repair LLM call ever went
            # out, masking whatever the repair might otherwise have fixed.
            "validation_error": json.loads(first_exc.json()),
        }
        try:
            repair_content = _raw_call(
                raw_client,
                model=model,
                system_prompt=build_phase2_repair_prompt(kind="premise"),
                user_payload=repair_payload,
                timeout=timeout,
                trace_label="scenario_repair",
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                response_schema=_BenchPremiseEnvelope,
            )
            repair_dict = json.loads(repair_content)
            if not isinstance(repair_dict, dict):
                raise ValueError("repair response is not a JSON object")
            for k in (
                "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
            ):
                if k not in repair_dict or repair_dict[k] in (None, "", []):
                    repair_dict[k] = raw_dict.get(k) or user_payload.get(k)
            _normalize_raw(repair_dict)
            repair_dict = _coerce_phase2_envelope(repair_dict, kind="premise")
            return _finalize(_BenchPremiseEnvelope.model_validate_json(
                json.dumps(repair_dict, ensure_ascii=False)
            ))
        except Exception as repair_exc:
            err(f"Scenario repair also failed: {repair_exc}")
            raise first_exc from repair_exc


def _raw_encode_question_atoms(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    question_text: str,
    outcome_candidates: list[str],
    user_payload: dict[str, Any],
    envelope_cls: type,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None,
) -> Any:
    """Phase 2b, CAR-atom path (local models, has_groups=False only -- see
    the call site in _raw_encode_question). Asks for a flat selection from
    `outcome_candidates` instead of a conclusion Expr, deterministically
    compiles it into one via _compile_conclusion_atoms, and returns an
    `envelope_cls` instance -- the exact same type the full-Expr path
    returns.
    """
    from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: PLC0415

    class _AtomEnvelope(BaseModel):
        model_config = ConfigDict(extra="forbid")
        schema_version: str
        translator_id: str
        policy_model_id: str
        policy_semantic_hash: str
        question_kind: str = "OTHER"
        matched_outcome_candidates: list[Any] = Field(default_factory=list)
        ambiguities: list[dict[str, Any]] = Field(default_factory=list)
        unsupported_fragments: list[dict[str, Any]] = Field(default_factory=list)

    def _once() -> str:
        return _raw_call(
            raw_client,
            model=model,
            system_prompt=build_question_atom_prompt(),
            user_payload=user_payload,
            timeout=timeout,
            trace_label="question_atoms",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=_AtomEnvelope,
        )

    try:
        content = _once()
    except (TimeoutError, OSError, ConnectionError) as exc:
        err(f"Question atom encoding timed out or failed transport ({exc}); retrying once …")
        content = _once()

    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        err(f"Question atom encoding response is not valid JSON: {exc}")
        raise

    if isinstance(raw_dict, dict):
        raw_dict = _coerce_phase2_atom_envelope(raw_dict, kind="question_atoms")
    else:
        err(
            "Question atom encoding response is not a JSON object "
            f"(got {type(raw_dict).__name__}); will attempt repair"
        )
        raw_dict = _wrap_non_dict_phase2_response(raw_dict)

    def _build_envelope(atom_dict: dict[str, Any]) -> Any:
        conclusion, matched, dropped = _compile_conclusion_atoms(
            list(atom_dict.get("matched_outcome_candidates") or []),
            outcome_candidates=outcome_candidates,
            question_kind=str(atom_dict.get("question_kind") or ""),
            question_text=question_text,
        )
        unsupported = list(atom_dict.get("unsupported_fragments") or [])
        for entry in dropped:
            if _CONCLUSION_REJECT_MARK in entry:
                text, reason = entry.split(_CONCLUSION_REJECT_MARK, 1)
                unsupported.append({"text": text, "reason": f"selection rejected: {reason}"})
            else:
                unsupported.append({
                    "text": entry,
                    "reason": "symbol_id was not one of the given outcome_candidates",
                })
        return envelope_cls.model_validate({
            "schema_version": atom_dict.get("schema_version") or "0.2",
            "translator_id": atom_dict.get("translator_id") or user_payload["translator_id"],
            "policy_model_id": atom_dict.get("policy_model_id") or user_payload["policy_model_id"],
            "policy_semantic_hash": (
                atom_dict.get("policy_semantic_hash") or user_payload["policy_semantic_hash"]
            ),
            "question_kind": atom_dict.get("question_kind") or "OTHER",
            "matched": matched,
            "conclusion": conclusion,
            "ambiguities": atom_dict.get("ambiguities") or [],
            "unsupported_fragments": unsupported,
        })

    try:
        atoms = _AtomEnvelope.model_validate(raw_dict)
        return _build_envelope(atoms.model_dump())
    except ValidationError as first_exc:
        err("Question atom encoding failed schema validation:")
        for e in first_exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        err("Attempting Phase 2b atom repair pass …")
        repair_payload = {
            "original_text": question_text,
            "candidate_envelope": raw_dict,
            "validation_error": json.loads(first_exc.json()),
        }
        try:
            repair_content = _raw_call(
                raw_client,
                model=model,
                system_prompt=build_phase2_atom_repair_prompt(kind="question_atoms"),
                user_payload=repair_payload,
                timeout=timeout,
                trace_label="question_atoms_repair",
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                response_schema=_AtomEnvelope,
            )
            repair_dict = json.loads(repair_content)
            if not isinstance(repair_dict, dict):
                raise ValueError("repair response is not a JSON object")
            repair_dict = _coerce_phase2_atom_envelope(repair_dict, kind="question_atoms")
            atoms = _AtomEnvelope.model_validate(repair_dict)
            return _build_envelope(atoms.model_dump())
        except Exception as repair_exc:
            err(f"Question atom repair also failed: {repair_exc}")
            raise first_exc from repair_exc


def _raw_encode_question(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    question_text: str,
    module: Any,
    outcome_candidates: list[str],
    translator_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
) -> Any:
    """Phase 2b: question → conclusion Expr (Answer(Question) factor)."""
    from app.dsl.ast import Expr  # noqa: PLC0415
    from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
    from app.llm.services import policy_vocabulary  # noqa: PLC0415
    from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: PLC0415

    class _BenchQuestionEnvelope(BaseModel):
        model_config = ConfigDict(extra="forbid")
        schema_version: str
        translator_id: str
        policy_model_id: str
        policy_semantic_hash: str
        question_kind: str = "OTHER"
        matched: bool = True
        conclusion: Expr
        ambiguities: list[dict[str, Any]] = Field(default_factory=list)
        unsupported_fragments: list[dict[str, Any]] = Field(default_factory=list)

    full_vocab = policy_vocabulary(module)
    # Do not condition the vocabulary or outcome-rule context on question
    # tokens before the model makes its mapping. That would be a hidden,
    # unvalidated semantic classifier in the benchmark harness.
    filtered_vocab = full_vocab
    has_groups = bool(full_vocab.get("groups"))
    rules_ctx = outcome_candidate_context(module, outcome_candidates)

    user_payload = {
        "translator_id":        translator_id,
        "policy_model_id":      module.module_id,
        "policy_semantic_hash": module_semantic_hash(module),
        "question":              question_text,
        "outcome_candidates":    outcome_candidates,
        "outcome_candidate_rules": rules_ctx,
        "policy_vocabulary":     filtered_vocab,
    }

    # Keep provider behavior uniform: the shortcut lacks semantic-link audit.
    use_atom_shortcut = False
    if use_atom_shortcut and _LLM_PROVIDER_NAME == "ollama" and not has_groups:
        # See the "Phase 2 CAR-atom path" comment above _resolve_atom_symbol_id
        # for why: with no groups this item's conclusion is guaranteed to
        # reduce to the flat bool-false/ref/not(ref)/or(args) shape
        # _compile_conclusion_atoms builds deterministically from a
        # selection out of outcome_candidates (polarity=negative -> not(ref))
        # selection out of outcome_candidates -- no reason to ask a local
        # model to author that Expr JSON by hand.
        return _raw_encode_question_atoms(
            raw_client=raw_client,
            model=model,
            timeout=timeout,
            question_text=question_text,
            outcome_candidates=outcome_candidates,
            user_payload=user_payload,
            envelope_cls=_BenchQuestionEnvelope,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )

    def _once() -> str:
        return _raw_call(
            raw_client,
            model=model,
            system_prompt=build_question_prompt(has_groups=bool(filtered_vocab.get("groups"))),
            user_payload=user_payload,
            timeout=timeout,
            trace_label="question",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=_BenchQuestionEnvelope,
        )

    class _QuestionSemanticAudit(BaseModel):
        model_config = ConfigDict(extra="forbid")
        supported: bool
        reason: str

    def _require_semantic_link(envelope: Any) -> Any:
        """Hard gate: deterministic audit first, then LLM link judgment.

        The two checks are deliberately distinct, and NOT symmetric in how
        fail-closed they are:
          * ``_deterministic_semantic_audit`` -- no LLM; every conclusion
            symbol must be a declared Phase-1 sink with a governing rule.
            Structural, and reliable in the same way a type check is
            reliable -- stays a hard gate.
          * ``_QuestionSemanticAudit`` (trace_label
            ``question_semantic_audit``) -- LLM judgment of whether that
            conclusion actually answers the asked question. Genuinely
            necessary: the deterministic check above verifies the
            conclusion is SOME real, governed symbol, not that it's the
            RIGHT one -- a wrong-but-declared candidate (e.g. matching a
            childcare-cost question to a general business-expenses sink)
            passes the deterministic check and needs this second,
            semantic check to catch. Still a hard gate on a genuine
            negative judgment (`supported=False`), for that reason.

        Two things this function does NOT do, both confirmed live as real
        bugs in the prior version:
          1. Treat an audit-call INFRASTRUCTURE failure (a timeout, a
             malformed response, any exception from the `_raw_call` below)
             as if it were a genuine negative judgment. Those are
             different situations -- one is the auditor saying "no", the
             other is the auditor not answering at all -- and conflating
             them let a transient failure of the *audit itself* discard an
             already-validated deterministic match. An infrastructure
             failure here now just warns and keeps the deterministic
             result, the same as if the audit had said "supported".
          2. Auto-reject a match for being "narrow", "broad", or
             "ambiguous" via the audit prompt's own instruction to do so.
             Confirmed live: a conclusion correctly matching a reduce-payments
             question to `may_apply_to_reduce_payments` -- already passing
             the deterministic check, gold "yes" -- was vetoed by the LLM
             auditor as merely "narrower" than the question, not because
             it expressed a different claim. Being more specific than the
             question's own wording is not the same failure mode as
             expressing a different claim, and conflating them in the
             audit's own instructions was rejecting correct matches for
             the wrong reason. The audit prompt below still asks whether
             the conclusion expresses the SAME asserted claim -- that
             instruction, and the "don't infer equivalence from lexical
             overlap alone" guard against the opposite mistake, are
             unchanged; only the auto-reject-on-breadth clause is gone.
        """
        det_ok, det_reason = _deterministic_semantic_audit(
            question_text, envelope.conclusion, outcome_candidates, module,
        )
        if not det_ok:
            warn(f"deterministic semantic audit: {det_reason}")
            return envelope.model_copy(update={
                "matched": False,
                "unsupported_fragments": [*envelope.unsupported_fragments, {
                    "text": question_text,
                    "reason": f"deterministic semantic audit abstained: {det_reason}",
                }],
            })
        ok(f"deterministic semantic audit: {det_reason}")
        rewritten = apply_permission_ban_encoding(question_text, envelope.conclusion)
        if rewritten is not envelope.conclusion:
            envelope = envelope.model_copy(update={"conclusion": rewritten})
            ok("permission-vs-ban encoding: wrapped bare must_not ref as not(ref(...))")
        audit_payload = {
            "question": question_text,
            "candidate_conclusion": envelope.conclusion.model_dump(),
            "outcome_candidates": outcome_candidates,
            "outcome_candidate_rules": rules_ctx,
        }
        audit_prompt = "\n".join([
            "You are a semantic-link auditor.",
            "Decide whether candidate_conclusion expresses exactly the claim",
            "asked in question, and whether every referenced outcome candidate",
            "has governing source rules in outcome_candidate_rules.",
            "Do not infer equivalence from topical similarity, token overlap,",
            "or a plausible policy result. A topical neighbor -- same subject,",
            "different asserted action or status -- is not the same claim. Being",
            "more specific or more general than the question's own wording is",
            "not by itself a mismatch -- judge whether it's the SAME asserted",
            "action, not how broadly the question happened to phrase it.",
            "A permission question encoded as not(ref(must_not_X)) against a ban",
            "of that same action X is the SAME claim (polarity encoding), not a",
            "mismatch. A ban of a different action is a topical neighbor.",
            "Claim-restricting qualifiers in the question (time bound, unpaid vs",
            "paid, only/solely, legal form, means, named rate/amount) must appear",
            "in the conclusion symbol or its governing rule; a generic sink that",
            "drops them is not the asked claim.",
            "Do not treat proving must_X as a yes to 'is X not required?', proving",
            "must_Z as a yes to 'may they refuse Z?', or proving must_two_Y as a",
            "yes to 'is only one Y OK?'. Those are inverted speech acts.",
            "When uncertain whether sink ≡ question claim, return supported=false.",
            'Return only {"supported": true|false, "reason": "..."}.',
        ])
        try:
            content = _raw_call(
                raw_client, model=model, system_prompt=audit_prompt,
                user_payload=audit_payload, timeout=timeout,
                trace_label="question_semantic_audit", run_dir=run_dir,
                call_counter=call_counter, replay_dir=replay_dir,
                response_schema=_QuestionSemanticAudit,
            )
            audit = _QuestionSemanticAudit.model_validate_json(content)
        except Exception as exc:
            warn(
                f"question semantic audit unavailable ({type(exc).__name__}: {exc}) -- "
                "an infrastructure failure of the audit call itself is not a negative "
                "judgment; keeping the deterministically-validated match."
            )
            return envelope
        if audit.supported:
            return envelope
        return envelope.model_copy(update={
            "matched": False,
            "unsupported_fragments": [*envelope.unsupported_fragments, {
                "text": question_text,
                "reason": f"semantic-link audit abstained: {audit.reason}",
            }],
        })

    try:
        content = _once()
    except (TimeoutError, OSError, ConnectionError) as exc:
        err(f"Question encoding timed out or failed transport ({exc}); retrying once …")
        content = _once()

    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        err(f"Question encoding response is not valid JSON: {exc}")
        raise

    if isinstance(raw_dict, dict):
        _normalize_raw(raw_dict)
        raw_dict = _coerce_phase2_envelope(raw_dict, kind="question")
    else:
        # Same rationale as the premise path above --
        # wrap and let it flow into validate/repair rather than aborting
        # unrepaired.
        err(f"Question encoding response is not a JSON object (got {type(raw_dict).__name__}); will attempt repair")
        raw_dict = _wrap_non_dict_phase2_response(raw_dict)
    content = json.dumps(raw_dict, ensure_ascii=False)

    try:
        return _require_semantic_link(_BenchQuestionEnvelope.model_validate_json(content))
    except ValidationError as first_exc:
        err("Question encoding failed schema validation:")
        for e in first_exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        err("Attempting Phase 2b repair pass …")
        repair_payload = {
            "original_text": question_text,
            "candidate_envelope": raw_dict,
            # See the identical fix + comment in _raw_translate_scenario's
            # scenario-repair path above -- same bug, same fix.
            "validation_error": json.loads(first_exc.json()),
        }
        try:
            repair_content = _raw_call(
                raw_client,
                model=model,
                system_prompt=build_phase2_repair_prompt(kind="question"),
                user_payload=repair_payload,
                timeout=timeout,
                trace_label="question_repair",
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                response_schema=_BenchQuestionEnvelope,
            )
            repair_dict = json.loads(repair_content)
            if not isinstance(repair_dict, dict):
                raise ValueError("repair response is not a JSON object")
            for k in (
                "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
            ):
                if k not in repair_dict or repair_dict[k] in (None, "", []):
                    repair_dict[k] = raw_dict.get(k) or user_payload.get(k)
            _normalize_raw(repair_dict)
            repair_dict = _coerce_phase2_envelope(repair_dict, kind="question")
            return _require_semantic_link(_BenchQuestionEnvelope.model_validate_json(
                json.dumps(repair_dict, ensure_ascii=False)
            ))
        except Exception as repair_exc:
            err(f"Question repair also failed: {repair_exc}")
            raise first_exc from repair_exc


# ── env checks ────────────────────────────────────────────────────────────────

def _check_env() -> None:
    provider = os.environ.get("POLICYPROOF_LLM_PROVIDER", "disabled").strip().casefold()
    if provider not in {"gemini", "ollama", "openai"}:
        print()
        if provider == "disabled":
            err("POLICYPROOF_LLM_PROVIDER is 'disabled' or not set.")
        else:
            err(
                f"POLICYPROOF_LLM_PROVIDER is '{provider}'; "
                "expected one of: gemini, ollama, openai."
            )
        print("  Gemini (lightweight, no openai package):\n")
        print("    POLICYPROOF_LLM_PROVIDER=gemini")
        print("    GEMINI_API_KEY=...              # Gemini API mode")
        print("    # or Vertex AI with Application Default Credentials:")
        print("    #   GOOGLE_GENAI_USE_VERTEXAI=1")
        print("    #   GOOGLE_CLOUD_PROJECT=your-project")
        print("    #   GOOGLE_CLOUD_LOCATION=global")
        print("    GEMINI_MODEL=gemini-2.5-flash")
        print("    OPENAI_TIMEOUT_SECONDS=180")
        print("    OPENAI_MAX_ATTEMPTS=1")
        print("    POLICYPROOF_LLM_CACHE_ENABLED=false\n")
        print("  Or Ollama (local; needs policyproof[llm]):\n")
        print("    POLICYPROOF_LLM_PROVIDER=ollama")
        print("    OLLAMA_MODEL=llama3.1:latest")
        print("    OLLAMA_BASE_URL=http://localhost:11434/v1")
        print("    OPENAI_API_MODE=chat_completions")
        print("    OPENAI_TIMEOUT_SECONDS=180\n")
        raise BenchConfigError("LLM provider not configured")
    if provider == "gemini":
        # Vertex AI mode uses Application Default Credentials instead of a key
        # (gcloud auth application-default login), so the key check below does
        # not apply -- only the project does.
        if os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").strip().casefold() in {
            "1", "true", "yes", "on"
        }:
            if not (
                os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get("GCLOUD_PROJECT")
            ):
                print()
                err(
                    "GOOGLE_CLOUD_PROJECT (or GCLOUD_PROJECT) is not set; it is required "
                    "when GOOGLE_GENAI_USE_VERTEXAI=1."
                )
                raise BenchConfigError("LLM provider not configured")
        elif not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            print()
            err(
                "GEMINI_API_KEY (or GOOGLE_API_KEY) is not set "
                "(or set GOOGLE_GENAI_USE_VERTEXAI=1 to use Vertex AI with ADC)."
            )
            raise BenchConfigError("LLM provider not configured")
    if provider == "openai" and not os.environ.get("OPENAI_API_KEY"):
        print()
        err("OPENAI_API_KEY is not set.")
        raise BenchConfigError("LLM provider not configured")


# ── main ──────────────────────────────────────────────────────────────────────

def _wh_value_plausibility_hint(ground_truth: str, outcome_candidates: list[str]) -> str | None:
    """Best-effort, non-authoritative hint for a WH_VALUE gold answer.

    _score_against_ground_truth() only handles plain yes/no gold -- a
    WH_VALUE item ("How much...", "Who do I contact...") gets a committed
    PASS/FAIL verdict from the exact same Boolean-entailment kernel, but
    that verdict can't be checked against free-text gold the way yes/no
    can: Finding.VALID on a Bool sink doesn't semantically CONTAIN the
    gold string's content, it just says the sink holds. On one batch run,
    3 of 118 items got a committed verdict against
    non-boolean gold with no automated check on them at all -- silently
    unaudited either way, not even flagged as worth a second look.

    This does not decide correct/incorrect. It does simple case-insensitive
    word overlap between the gold string and the available outcome_
    candidates' symbol_ids (not just whichever one the conclusion actually
    matched -- module internals aren't safe to introspect generically here,
    and the full candidate set is already informative: zero overlap against
    *any* of them is a real signal, some overlap against one is a much
    weaker one). A human still has to look at the report to actually judge
    it; this only prioritizes which committed WH_VALUE verdicts are worth
    that look first.
    """
    _STOPWORDS = {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
        "how", "in", "into", "is", "it", "of", "on", "or", "that", "the",
        "to", "was", "were", "what", "when", "where", "which", "who",
        "will", "with", "you", "your",
    }

    def _words(s: str) -> set[str]:
        raw = (w for w in re.findall(r"[a-z]+", s.lower()) if w not in _STOPWORDS and len(w) > 2)
        # Cheap suffix stripping only, not real stemming -- just enough to
        # stop "fund" (gold) / "funding" (symbol_id) from missing each
        # other as a plain string mismatch.
        # Deliberately crude: this is a triage hint, over-matching two
        # unrelated words that happen to share a stem costs a human a
        # glance; under-matching two real synonyms costs a real check
        # never happening. The asymmetry is why this errs toward matching.
        def _stem(w: str) -> str:
            for suffix in ("ations", "ation", "ing", "ies", "ed", "es", "s"):
                if w.endswith(suffix) and len(w) - len(suffix) > 2:
                    return w[: -len(suffix)]
            return w
        return {_stem(w) for w in raw}

    gold_words = _words(ground_truth)
    if not gold_words or not outcome_candidates:
        return None

    best_symbol, best_overlap = None, 0
    for symbol_id in outcome_candidates:
        symbol_words = _words(symbol_id.replace("_", " "))
        overlap = len(gold_words & symbol_words)
        if overlap > best_overlap:
            best_symbol, best_overlap = symbol_id, overlap

    if best_overlap == 0:
        return "no word overlap with any outcome_candidate — worth a closer look"
    return f"closest candidate word-overlap: {best_symbol} ({best_overlap} word(s)) — not a correctness check, just a triage hint"


def _score_against_ground_truth(verdict_str: str, ground_truth: str) -> tuple[str, str] | None:
    """Score a PASS/FAIL/DEFERRED verdict against a yes/no ground truth.

    Mirrors BENCH_SPEC.md's scoring table exactly:
      PASS (yes) + yes      → True positive
      PASS (yes) + no       → False positive  (soundness violation)
      FAIL (no)  + no       → True negative
      FAIL (no)  + yes      → False negative  (soundness violation — an
                               active wrong commitment, not a safe abstain)
      DEFERRED   + yes/no   → Abstention (reported separately; not a correct
                               negative and not part of committed accuracy)

    Returns (label, ansi_color) or None if ground_truth isn't plain yes/no.
    """
    gt = ground_truth.strip().lower()
    if gt not in ("yes", "no"):
        return None
    table: dict[tuple[str, str], tuple[str, str]] = {
        ("PASS", "yes"):     ("TRUE POSITIVE — correct approval", "32"),
        ("PASS", "no"):      ("FALSE POSITIVE — incorrect approval (unsound!)", "31"),
        ("FAIL", "no"):      ("TRUE NEGATIVE — correct denial", "32"),
        ("FAIL", "yes"):     ("FALSE NEGATIVE — incorrect denial (unsound!)", "31"),
        ("DEFERRED", "yes"): ("ABSTENTION — no committed answer (excluded from committed accuracy)", "33"),
        ("DEFERRED", "no"):  ("ABSTENTION — no committed answer (excluded from committed accuracy)", "33"),
    }
    return table.get((verdict_str, gt))


def _undeclared_group_reference(conclusion_expr: Any, module: Any) -> str | None:
    """If `conclusion_expr` is a forall/exists over a group_id that isn't in
    `module`'s declared GroupDecls, return that group_id; else None.

    Confirmed live (syllo-8): the question compiler encoded "Do all
    athletes in this study need water?" as {"op": "forall", "group_id":
    "_all_athletes_study", "attribute": "must_need_water"} against a
    policy_vocabulary with "groups": [] -- the group_id was invented
    outright. Z3 already catches this downstream as POLICY_MODEL_INVALID,
    so this was already a safe failure (costs recall, not soundness), but
    there's no reason to make the solver do the work of telling us the
    same thing a direct vocabulary lookup can tell us here, for a clearer
    diagnostic and one fewer round trip.
    """
    from app.llm.services import policy_vocabulary  # noqa: PLC0415

    op = getattr(getattr(conclusion_expr, "op", None), "value", getattr(conclusion_expr, "op", None))
    if op not in ("forall", "exists"):
        return None
    declared_group_ids = {g["group_id"] for g in policy_vocabulary(module).get("groups", [])}
    referenced_group_id = getattr(conclusion_expr, "group_id", None)
    if referenced_group_id not in declared_group_ids:
        return referenced_group_id
    return None


def _emit_deferred_and_exit(
    item_id: str,
    reason: str,
    ground_truth: str,
    formalize_mode: str = "",
    model_label: str = "",
) -> None:
    """Print a DEFERRED/abstain verdict for this item and exit cleanly (0).

    Used whenever the pipeline cannot reach Phase 3 verification at all --
    Phase 1 formalization raised, produced no valid module, produced a
    module with no inferable outcome symbol, or Phase 2a/2b scenario or
    question encoding exhausted the repair pass (including a malformed
    group_instantiations payload) without producing a valid envelope. These
    are legitimate "cannot verify this evidence span" outcomes (most often:
    the span was a single procedural/non-normative clause, a condition with
    nothing in the span that ever governs it, or a Phase 2 response the
    repair pass still couldn't coerce into schema), not script bugs -- and
    should be scored the same way an LLM-reported Phase 2 abstain already is
    (see the question-encoding abstain branch below), not surfaced as a
    crash with no verdict at all. Exiting 0 rather than 1 lets a batch
    runner tell "this item could not be formalized" apart from "the script
    broke".

    Also best-effort logs this run to experiments/runs.jsonl before exiting.
    Regression fix: a batch run once showed roughly half of all completed
    items abstaining via this exact function, and NONE of them were in
    runs.jsonl -- every logged entry came from the run reaching the
    unrelated log_run() call at the bottom of main(), which sys.exit(0)
    here always skipped. Any report/aggregation built on runs.jsonl was
    silently blind to that whole slice of completed runs, systematically
    undercounting abstentions. No HTML report or policy-hash is produced
    here (there is often no valid PolicyModule yet at this point) -- only
    the run manifest, with "finding": "NOT_REACHED" to distinguish these
    from a real Z3 Finding so downstream consumers can't confuse the two.
    """
    err(reason)
    print()
    print(_c(SEPARATOR, "90"))
    print(_c(f"  DEFERRED  verdict: abstain  —  item {item_id}", "33"))
    if ground_truth:
        scored = _score_against_ground_truth("DEFERRED", ground_truth)
        print(f"  Ground truth: {ground_truth}", end="   →   ")
        if scored:
            label, color = scored
            print(_c(label, color))
        else:
            print(f"ground truth '{ground_truth}' — not a simple yes/no")
    print(_c(SEPARATOR, "90"))
    # This abstain path used to exit before printing LLM timing/token
    # stats, which were only ever printed from the main PASS/FAIL/DEFERRED
    # summary path below -- a run that abstained here simply had no timing
    # line in its trace. Printed here too now, so an
    # abstain gets the same diagnostics as every other verdict.
    try:
        if _LLM_CALL_TIMINGS:
            total = sum(_LLM_CALL_TIMINGS)
            slowest = max(_LLM_CALL_TIMINGS)
            print(f"  LLM time        : {total:.1f}s total across {len(_LLM_CALL_TIMINGS)} call(s), slowest {slowest:.1f}s")
        if _LLM_TOKEN_STATS:
            pt = sum(int(s.get("prompt_tokens",0)) for s in _LLM_TOKEN_STATS)
            ct = sum(int(s.get("completion_tokens",0)) for s in _LLM_TOKEN_STATS)
            tt = sum(int(s.get("total_tokens",0)) for s in _LLM_TOKEN_STATS)
            print(f"  LLM tokens      : prompt={pt}  completion={ct}  total={tt}  across {len(_LLM_TOKEN_STATS)} call(s)")
    except Exception:
        pass
    print(_c(SEPARATOR, "90"))
    try:
        try:
            from experiment_store import LocalExperimentStore  # noqa: PLC0415
        except ImportError:
            import sys as _sys
            _bench_dir = Path(__file__).resolve().parent
            if str(_bench_dir) not in _sys.path:
                _sys.path.insert(0, str(_bench_dir))
            from experiment_store import LocalExperimentStore  # noqa: PLC0415

        store = LocalExperimentStore(_REPO_ROOT / "experiments")
        run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{item_id}"
        store.log_run({
            "item_id": item_id,
            "run_id": run_id,
            "policy_semantic_hash": None,
            "finding": "NOT_REACHED",
            "verdict": "DEFERRED",
            "gold": ground_truth,
            "formalize_mode": formalize_mode,
            "model": model_label,
            "abort_reason": reason,
            "report_path": None,
            "trace_dir": None,
            "llm_call_count": len(_LLM_CALL_TIMINGS),
            "llm_time_seconds": round(sum(_LLM_CALL_TIMINGS), 3) if _LLM_CALL_TIMINGS else 0.0,
            "llm_slowest_call_seconds": round(max(_LLM_CALL_TIMINGS), 3) if _LLM_CALL_TIMINGS else 0.0,
            "llm_prompt_tokens": sum(int(s["prompt_tokens"]) for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else 0,
            "llm_completion_tokens": sum(int(s["completion_tokens"]) for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else 0,
            "llm_total_tokens": sum(int(s["total_tokens"]) for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else 0,
            "llm_token_stats_estimated": any(s.get("estimated") for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else False,
            **_RUN_LEAK_META,
        })
    except Exception as log_exc:  # pragma: no cover - best-effort logging
        warn(f"Failed to log early-abstain run: {log_exc}")
    sys.exit(0)


def main() -> None:
    # Declare once at the top. A second `global _WORK_DIR` later in this
    # function (after any assignment) is a SyntaxError in CPython.
    global _WORK_DIR, _CONSUME_BUNDLE_MODE, _LLM_PROVIDER_NAME, _SMART_DENIAL_DUAL_CHECK, _REFINE_BUNDLE_MODE

    _load_env_file(_REPO_ROOT / ".env")

    parser = argparse.ArgumentParser(
        description="Run one ConditionalQA item through PolicyProof end-to-end.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--base", default=DEFAULT_BASE,
                        help="Path to ConditionalQA v1_0/ directory")
    parser.add_argument("--split", choices=["dev", "train"], default="dev")
    parser.add_argument("--item", required=True,
                        help="Item ID to run, e.g. dev-2")
    parser.add_argument(
        "--fragmentation-gate", choices=("abstain", "off"), default="abstain",
        help="abstain (default): a 'yes' that depends on 2+ rules granting the same "
             "outcome from different single conditions must also hold under the "
             "conjunctive (AND) reading, else abstain -- the compiled rules cannot "
             "tell a genuine 'A or B' from a mis-fragmented 'A and B'. off: old "
             "behaviour (non-blocking review flag only); use it to measure the "
             "recall cost of the gate.",
    )
    parser.add_argument(
        "--allow-heuristic", action="store_true",
        help="Deprecated no-op. The heuristic sufficiency second pass is permanently "
             "disabled (build_heuristic_sufficiency_rules always returns []) because "
             "even a labelled PASS_HEURISTIC is an unsupported affirmative guess. "
             "This flag no longer changes runner behavior; retained for CLI compatibility.",
    )
    parser.add_argument("--answer-index", type=int, default=0,
                        help="Which answer branch to use for multi-answer items (default: 0)")
    parser.add_argument("--max-chars", type=int, default=MAX_CHARS_DEFAULT,
                        help="Safety ceiling for the complete source document; oversized documents are refused, never truncated")
    parser.add_argument(
        "--evidence-source",
        choices=list(EVIDENCE_SOURCE_CHOICES),
        default=EVIDENCE_SOURCE_DOCUMENT,
        help=(
            "Phase 1 policy text. Only 'document' is accepted: the complete "
            "source document, with no annotator gold spans."
        ),
    )
    parser.add_argument("--solver-timeout-ms", type=int, default=3_000,
                        help="Z3 solver timeout per claim in milliseconds")
    parser.add_argument("--model", default=None,
                        help="Override model from .env (GEMINI_MODEL / OLLAMA_MODEL / OPENAI_MODEL)")
    parser.add_argument("--llm-timeout", type=int, default=None,
                        help="Override OPENAI_TIMEOUT_SECONDS from .env (seconds)")
    parser.add_argument("--trace-dir", default=DEFAULT_TRACE_DIR,
                        help=f"Directory for trace files (default: {DEFAULT_TRACE_DIR})")
    parser.add_argument(
        "--smt-dump-dir",
        default=None,
        help=(
            "Dump every Phase-3 Z3 query made during verification as a separate "
            "numbered <item>-NNN-*.smt2 file under this directory."
        ),
    )
    parser.add_argument("--no-trace", action="store_true",
                        help="Disable file tracing (terminal output still shown)")
    parser.add_argument(
        "--formalize-mode",
        choices=["monolithic", "car_monolithic", "preprocess"],
        default="monolithic",
        help=(
            "Phase 1 strategy: 'monolithic' = one LLM call on the whole evidence "
            "block, freeform PolicyDSL (default); 'car_monolithic' = one LLM call "
            "on the whole evidence block, but asking for self-contained CAR atoms "
            "(condition/action/relation) instead of freeform PolicyDSL, composed "
            "deterministically like preprocess mode; 'preprocess' = NL→logic tree "
            "split, one LLM call per atomic clause, then deterministic composition."
        ),
    )
    parser.add_argument(
        "--formalize-repair",
        action="store_true",
        help=(
            "After Phase 1 formalization (either mode), send the original paragraph "
            "plus the composed PolicyUnit JSON back to the LLM for validate/repair."
        ),
    )
    parser.add_argument(
        "--validate-composition",
        action="store_true",
        help=(
            "preprocess mode only. For every internal discourse-tree node (every "
            "point where two or more per-clause LLM answers were combined into a "
            "bigger Expr — a conjunction, an if/then, an exception, ...), ALSO "
            "independently reformalize that node's full surface text with a "
            "separate LLM call and compare the two. Diagnostic only: disagreements "
            "are printed and written to preprocess_composition_validation.json in "
            "the trace dir, but do NOT change the run's verdict. A malformed first "
            "response gets ONE schema-repair retry (see "
            "build_atom_list_repair_prompt) before being reported as a validator "
            "error — so budget one extra LLM call per internal node in the common "
            "case, up to two per node if repairs are needed; "
            "preprocess_composition_validation.json and the printed summary both "
            "report how many nodes actually needed the repair retry to parse at "
            "all. Note: a node whose own span has no "
            "action (most antecedent-building conjunctions, e.g. 'A and B' before "
            "the 'then C') reports as not-comparable, not agree/disagree — the "
            "CAR-atom model this reuses can't express a bare fact-conjunction as "
            "a rule, so there's nothing there to actually compare. Also note a "
            "multi-condition, single-action span may legitimately disagree even "
            "when both sides are defensible — see _raw_validate_composition_node."
        ),
    )
    parser.add_argument(
        "--validate-composition-max-leaves",
        type=int,
        default=2,
        help=(
            "With --validate-composition: skip (no LLM call) any node combining "
            "more than this many atomic per-clause answers — a long, multi-fact "
            "policy sentence gets reliably decomposed differently by the two "
            "paths for reasons that are about decomposition granularity, not "
            "content correctness -- unrestricted, this swamps the "
            "agree/disagree signal with structural noise neither side is "
            "actually wrong about. Default 2 — the simplest possible "
            "combination. Raise to score more (noisier) nodes; set to 1 to see "
            "the discourse-tree structure without ever scoring agree/disagree."
        ),
    )
    parser.add_argument(
        "--vocab",
        default=None,
        help=(
            "Path to policy_vocab.json (domain ontology for label→symbol_id). "
            "Default: search next to arc_bench.py / cwd / bench/."
        ),
    )
    parser.add_argument(
        "--vocab-embed",
        action="store_true",
        help=(
            "Optional: use local sentence-transformers (all-MiniLM-L6-v2) to link "
            "novel labels to ontology concepts. Requires the package installed; "
            "deterministic given a frozen model."
        ),
    )
    parser.add_argument(
        "--vocab-learn",
        action="store_true",
        help=(
            "Deprecated and refused. Evaluation runs require a frozen vocabulary; "
            "this option is retained only to give old invocations a clear error."
        ),
    )
    parser.add_argument(
        "--allow-eval-vocab-learn",
        action="store_true",
        help=(
            "Deprecated compatibility flag. It cannot override the frozen-"
            "vocabulary requirement."
        ),
    )
    parser.add_argument(
        "--emit-bundle",
        default=None,
        metavar="DIR",
        help=(
            "Wave 1 alias for --emit-phase formalize_car --bundle-dir DIR. "
            "Write ONLY formalize_car.prompt.txt + placeholder "
            "formalize_car.json and an isolated zip (no scenario/question "
            "files in the zip). Fill formalize_car.json, then --advance-bundle DIR. "
            "Requires --formalize-mode car_monolithic. No live LLM."
        ),
    )
    parser.add_argument(
        "--emit-phase",
        choices=["formalize_car"],
        default=None,
        help=(
            "Wave 1 of the isolated frontier protocol. Currently only "
            "formalize_car is valid at emit time; scenario/question packs "
            "are written by --advance-bundle after composition. Requires "
            "--bundle-dir DIR."
        ),
    )
    parser.add_argument(
        "--bundle-dir",
        default=None,
        metavar="DIR",
        help="Directory for --emit-phase (isolated pack + manifest + OPERATOR.md).",
    )
    parser.add_argument(
        "--advance-bundle",
        default=None,
        metavar="DIR",
        help=(
            "Wave 2: compose filled DIR/formalize_car.json into a PolicyModule, "
            "then write isolated scenario and question packs (separate zips) "
            "using the live premise/question prompts and the compiled "
            "vocabulary / outcome sinks. Fill those JSON files in isolated "
            "model sessions, then --consume-bundle DIR."
        ),
    )
    parser.add_argument(
        "--consume-bundle",
        default=None,
        metavar="DIR",
        help=(
            "Wave 3: load filled formalize_car.json + scenario.json + "
            "question.json from DIR, run parse/gates/SMT. No live LLM. "
            "LLM semantic audits are skipped (deterministic audit still runs; "
            "llm_audit=skipped). Repair hops abstain rather than inventing a fourth fill."
        ),
    )
    parser.add_argument(
        "--refine-bundle",
        default=None,
        metavar="DIR",
        help=(
            "Wave 4 (optional): everything --consume-bundle DIR does, PLUS: "
            "if the run found a suspect rule (Evidence.suspect_rule_ids) or "
            "a necessary-guard discharge failure (an over-broad rule masking "
            "a missing precondition -- the beer example), write "
            "refine_car.prompt.txt + a placeholder refine_car.json + an "
            "isolated dev-*_refine_car.zip. The prompt carries the EXISTING "
            "formalize_car.json atoms plus the specific rule_id(s)/reason(s) "
            "flagged, and asks the model to revise only those atom(s) while "
            "leaving everything else unchanged (unless it finds another "
            "clear error). Also, when the solver reached a definite yes/no, "
            "writes a core_check pack auditing the rules behind it (see "
            "--no-core-check). A no-op — prints a message, writes nothing — "
            "when the run found nothing to refine."
        ),
    )
    parser.add_argument(
        "--apply-refine",
        default=None,
        metavar="DIR",
        help=(
            "Run once refine_car.json (from --refine-bundle) has been "
            "filled. Rules are checked first: if the filled atoms differ "
            "from formalize_car.json, applies them (backing up the "
            "previous file to formalize_car.prev.json) and UNCONDITIONALLY "
            "resets + regenerates scenario.json/question.json (vocabulary "
            "may have changed) -- refill those, then re-run "
            "--consume-bundle/--refine-bundle. If the atoms are identical "
            "(rules were not the problem), instead writes symmetric "
            "refine_scenario.prompt.txt + refine_question.prompt.txt "
            "carrying the same diagnostic, so scenario/question can each "
            "be reconsidered as the actual source of the problem."
        ),
    )
    parser.add_argument(
        "--work-dir",
        default=None,
        help=(
            "Staged offline mode (frontier models outside the process). "
            "For each LLM phase: if <phase>.json is filled under this "
            "directory, use it; otherwise write <phase>.prompt.txt + a "
            "placeholder <phase>.json and stop (EmitPending). Fill the "
            "placeholder with the model JSON, re-run the same command. "
            "Repeat until SMT/scoring finishes. No live LLM calls. "
            "Incompatible with a live provider run; use instead of calling "
            "Ollama/Gemini from this process."
        ),
    )
    parser.add_argument(
        "--replay-dir",
        default=None,
        help=(
            "Replay prerecorded responses instead of calling a live LLM — no "
            "Ollama/network required. Point this at either a prior run's "
            "--trace-dir output directory (used as-is, zero conversion) or a "
            "hand-authored directory of '<phase>.json' files, one per phase "
            "this run needs (e.g. 'formalize.json' for monolithic mode, or "
            "'atom_s0_0.json', 'atom_s0_1.0.json', ... for preprocess mode, "
            "plus 'scenario.json' and 'question.json' for Phase 2). A missing "
            "phase is a hard error — replay never silently falls back to a "
            "live call."
        ),
    )
    parser.add_argument(
        "--no-core-check",
        action="store_true",
        help=(
            "With --refine-bundle: skip the core-check audit. By default, when "
            "the solver reaches a definite yes/no (an UNSAT query), the rules in "
            "its unsat core are mapped back to their CAR atoms and "
            "core_check.prompt.txt + core_check.json + dev-*_core_check.zip are "
            "written, asking a model to audit those atoms against the policy "
            "text and fix any that are unfaithful. Fill core_check.json, then "
            "--apply-refine."
        ),
    )
    args = parser.parse_args()

    apply_cli_overrides(args)
    vocab_block = vocab_learn_block_reason(
        vocab_learn=bool(args.vocab_learn),
        split=args.split,
        allow_eval_vocab_learn=bool(args.allow_eval_vocab_learn),
    )
    if vocab_block:
        sys.exit(f"ERROR: {vocab_block}")
    if args.allow_heuristic:
        warn(
            "--allow-heuristic has no effect: the heuristic sufficiency second "
            "pass is permanently disabled (build_heuristic_sufficiency_rules "
            "always returns []). Continuing without it."
        )
    if args.validate_composition and args.formalize_mode != "preprocess":
        warn(
            "--validate-composition only applies to --formalize-mode preprocess "
            "(nothing to bottom-up-validate against in monolithic/car_monolithic, "
            "which never build a discourse tree) — ignoring it for this run."
        )
    work_dir: Path | None = Path(args.work_dir) if getattr(args, "work_dir", None) else None
    replay_dir: Path | None = Path(args.replay_dir) if args.replay_dir else None
    try:
        bundle_action, bundle_dir = _resolve_frontier_bundle_args(args)
    except BenchConfigError as exc:
        sys.exit(str(exc) if str(exc).startswith("ERROR:") else f"ERROR: {exc}")
    emit_bundle = bundle_dir if bundle_action == "emit" else None
    advance_bundle = bundle_dir if bundle_action == "advance" else None
    consume_bundle = bundle_dir if bundle_action == "consume" else None
    apply_refine_bundle_arg = bundle_dir if bundle_action == "apply_refine" else None
    _REFINE_BUNDLE_MODE = bool(getattr(args, "refine_bundle", None))
    if work_dir is not None and replay_dir is not None:
        sys.exit("ERROR: use either --work-dir (staged emit/fill) or --replay-dir, not both")
    if work_dir is not None and bundle_action is not None:
        sys.exit(
            "ERROR: --work-dir is sequential staged mode; "
            "do not mix it with --emit-bundle / --advance-bundle / --consume-bundle"
        )
    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
        _WORK_DIR = work_dir
        # Offline staged mode — no provider credentials required.
        # Do NOT set replay_dir=work_dir: empty placeholders must go through
        # emit path, not strict replay.
    elif bundle_action is not None:
        # Offline pack modes — no provider credentials required.
        pass
    elif replay_dir is None:
        _check_env()
    elif not replay_dir.is_dir():
        sys.exit(f"ERROR: --replay-dir {replay_dir} is not a directory")

    # Smart denial dual-check (consume-bundle + live only): if primary is
    # SAT, re-verify ¬conclusion; FAIL only when the negation is entailed.
    # Never map plain "not entailed" → no.
    _SMART_DENIAL_DUAL_CHECK = bool(consume_bundle) or (
        work_dir is None and replay_dir is None and bundle_action is None
    )

    # ── lazy imports ───────────────────────────────────────────────────────────
    try:
        from app.documents.normalization import normalize_document
        from app.dsl.ast import (
            Claim,
            EnumDecl,
            Expr,
            GroupDecl,
            GroupInstantiation,
            Rule,
            SymbolDecl,
        )
        from app.dsl.renderer import render_expr, render_rule
        from app.llm.config import LLMConfigurationError, LLMSettings
        from app.llm.gemini_provider import create_gemini_raw_client
        from app.llm.ollama_provider import create_ollama_provider
        from app.llm.openai_provider import create_openai_provider
        from app.policy_builder.intake import DiagnosticSeverity, diagnose_policy_unit
        from app.verifier.models import Finding
        from app.verifier.verification import SmtDumpSession, verify_claim
    except ImportError as exc:
        sys.exit(
            f"ERROR: cannot import app modules: {exc}\n"
            "Install extras from the repo root: pip install -e '.[gemini]' "
            "(Gemini) or pip install -e '.[llm]' (OpenAI / Ollama)."
        )

    # ── load dataset ───────────────────────────────────────────────────────────
    items = load_split(args.base, args.split)
    docs  = load_docs(args.base)
    item  = find_item(items, args.item)
    doc_meta = docs.get(item["url"], {})

    # ── PHASE 0 ───────────────────────────────────────────────────────────────
    header("PHASE 0 — ConditionalQA item")
    print()
    field("ID",       item["id"])
    field("Document", doc_meta.get("title", "(unknown)"))
    field("URL",      item["url"])

    print()
    print("  SCENARIO")
    wrap_print(item["scenario"])
    print()
    print("  QUESTION")
    wrap_print(item["question"])

    answers   = item.get("answers", [])
    evidences = item.get("evidences", [])

    print()
    print("  GOLD       : held out until scoring (never sent to the LLM)")
    if item.get("not_answerable"):
        print("  ANSWERABLE : no (flag held out of the pipeline)")

    # ── build provider ─────────────────────────────────────────────────────────
    raw_client: Any = None
    model_label: str
    timeout_value: float
    if work_dir is not None or emit_bundle or advance_bundle or consume_bundle or apply_refine_bundle_arg:
        if emit_bundle:
            header("EMIT BUNDLE — wave 1: formalize_car only (no LLM call)")
            field("Emit dir", str(emit_bundle))
        elif advance_bundle:
            header("ADVANCE BUNDLE — compose + isolated scenario/question packs")
            field("Bundle dir", str(advance_bundle))
        elif consume_bundle:
            header("CONSUME BUNDLE — offline verify from isolated phase JSON")
            field("Bundle dir", str(consume_bundle))
        elif apply_refine_bundle_arg:
            header("APPLY REFINE — apply refine_car.json, or advance scenario/question refine")
            field("Bundle dir", str(apply_refine_bundle_arg))
        else:
            header("STAGED WORK-DIR — no live LLM; emit prompts / load filled responses")
            field("Work dir", str(work_dir))
        print()
        model_label = args.model or "(frontier offline)"
        timeout_value = 0.0
    elif replay_dir is not None:
        header("REPLAY MODE — no LLM provider, reading prerecorded responses")
        field("Replay dir", str(replay_dir))
        print()
        model_label = "(replayed)"
        timeout_value = 0.0  # unused — _raw_call never reaches the network branch
    else:
        try:
            settings = LLMSettings.from_env()
            _LLM_PROVIDER_NAME = settings.provider
            if settings.provider == "gemini":
                raw_client = create_gemini_raw_client(settings)
            elif settings.provider == "openai":
                provider = create_openai_provider(settings)
                raw_client = _extract_raw_client(provider)
            else:
                provider = create_ollama_provider(settings)
                raw_client = _extract_raw_client(provider)
        except (LLMConfigurationError, ValueError) as exc:
            print()
            err(f"LLM configuration error: {exc}")
            sys.exit(1)

        print_config(settings)
        if _SMART_DENIAL_DUAL_CHECK:
            field(
                "Smart denial",
                "yes (SAT → dual-check ¬C; FAIL only if ¬C entailed)",
            )
        _warn_if_weak_model(settings.model)
        model_label = settings.model
        timeout_value = settings.timeout_seconds

    run_dir: Path | None = None
    if not args.no_trace:
        # Reject path traversal outright rather than silently sanitizing it
        # away -- an --item containing '/', '\\', or '..' is far more likely
        # to be a mistake (or worth surfacing) than something to paper over.
        if "/" in args.item or "\\" in args.item or ".." in args.item:
            raise BenchConfigError(f"Invalid --item {args.item!r}: path traversal not allowed")
        safe_item = re.sub(r"[^A-Za-z0-9._-]+", "_", args.item)[:100]
        stamp   = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        run_dir = Path(args.trace_dir) / f"{stamp}_{safe_item}"
        run_dir.mkdir(parents=True, exist_ok=True)
        field("Trace dir", str(run_dir))

    # Shared state for call numbering across phases
    call_counter: list[int] = [0]
    # Fresh per-item run; batch_run.py gives each item its own subprocess so
    # this is never contaminated across items, but clear explicitly anyway
    # since arc_bench.py's own module state would otherwise persist across a
    # hypothetical multi-item in-process call.
    _LLM_CALL_TIMINGS.clear()
    _LLM_TOKEN_STATS.clear()
    _HELD_OUT_LEAK_STRINGS.clear()
    _HELD_OUT_LEAK_STRINGS.extend(
        collect_held_out_leak_strings(item, args.answer_index)
    )

    # ── PHASE 1 — Formalize policy text → PolicyModule ────────────────────────
    header("PHASE 1 — Formalize policy text → PolicyModule")

    raw_contents = doc_meta.get("contents", [])
    document_text = doc_plain_text(raw_contents)
    evidence_text, source_label, oracle_evidence = resolve_evidence_source(
        evidence_source=args.evidence_source,
        evidences=evidences,
        document_text=document_text,
        max_chars=args.max_chars,
    )
    _RUN_LEAK_META.clear()
    _RUN_LEAK_META.update({
        "evidence_source": args.evidence_source,
        "oracle_evidence": oracle_evidence,
        "gold_shown_to_llm": False,
        "split": args.split,
        "vocab_learn": bool(args.vocab_learn),
    })

    if oracle_evidence:
        warn(
            "ORACLE EVIDENCE: Phase 1 is using annotator spans that support "
            "the gold answer. Results are not comparable to full-document "
            "ConditionalQA. Tag: oracle_evidence=true"
        )
        print()
        print("  EVIDENCE SPANS (oracle — sent to Phase 1)")
        for ev in evidences:
            wrap_print(strip_html(ev), indent="  • ")

    if not evidence_text.strip():
        err(
            "Evidence text is empty — cannot formalize. "
            "With --evidence-source document this means the source document "
            "was missing; the harness will not fall back to gold spans."
        )
        sys.exit(1)

    # Build a NormalizedDocument from the evidence text so diagnose_policy_unit
    # has a span map to validate against.
    norm_doc   = normalize_document(evidence_text, source_name=item["url"])
    bench_span = norm_doc.spans[0]         # single span for the evidence block
    span_id    = bench_span.span_id

    print()
    field("Source", source_label)
    field("Oracle evidence", "yes" if oracle_evidence else "no")
    field("Chars",  str(len(evidence_text)))
    field("Formalize mode", args.formalize_mode)
    field("Formalize repair", "yes" if args.formalize_repair else "no")
    print()

    # ── isolated frontier protocol: emit / advance / consume ──────────────────
    if emit_bundle is not None:
        proposal_id = str(uuid.uuid4())
        emit_formalize_bundle(
            Path(emit_bundle),
            item_id=args.item,
            document_title=str(doc_meta.get("title", "")),
            document_url=str(item.get("url", "")),
            evidence_text=evidence_text,
            formalize_mode=args.formalize_mode,
            proposal_id=proposal_id,
        )
        print()
        ok(
            "Wave 1 done. Upload the formalize_car zip only, fill "
            f"formalize_car.json, then --advance-bundle {emit_bundle}"
        )
        raise SystemExit(0)

    if advance_bundle is not None:
        proposal_id = str(uuid.uuid4())
        try:
            prev_man = _load_manifest(Path(advance_bundle))
            if prev_man.get("proposal_id"):
                proposal_id = str(prev_man["proposal_id"])
        except BenchConfigError:
            pass
        advance_frontier_bundle(
            Path(advance_bundle),
            item_id=args.item,
            formalize_mode=args.formalize_mode,
            scenario_text=item["scenario"],
            question_text=item["question"],
            proposal_id=proposal_id,
            document_id=norm_doc.document_id,
            span_id=span_id,
            norm_doc=norm_doc,
        )
        print()
        ok(
            "Wave 2 done. Fill scenario.json and question.json in isolated "
            f"sessions, then --consume-bundle {advance_bundle}"
        )
        raise SystemExit(0)

    if apply_refine_bundle_arg is not None:
        proposal_id = str(uuid.uuid4())
        try:
            prev_man = _load_manifest(Path(apply_refine_bundle_arg))
            if prev_man.get("proposal_id"):
                proposal_id = str(prev_man["proposal_id"])
        except BenchConfigError:
            pass
        apply_refine_bundle(
            Path(apply_refine_bundle_arg),
            item_id=args.item,
            formalize_mode=args.formalize_mode,
            scenario_text=item["scenario"],
            question_text=item["question"],
            proposal_id=proposal_id,
            document_id=norm_doc.document_id,
            span_id=span_id,
            norm_doc=norm_doc,
        )
        raise SystemExit(0)

    consume_manifest: dict[str, Any] = {}
    if consume_bundle is not None:
        consume_manifest = prepare_consume_bundle(
            Path(consume_bundle), formalize_mode=args.formalize_mode,
        )
        _WORK_DIR = Path(consume_bundle)
        _CONSUME_BUNDLE_MODE = True
        work_dir = Path(consume_bundle)
        model_label = args.model or "(consume-bundle)"
        timeout_value = 0.0
        _RUN_LEAK_META["llm_audit"] = "skipped"
        field("llm_audit", "skipped (deterministic semantic audit still runs)")
        field(
            "Smart denial",
            "yes (SAT → dual-check ¬C; FAIL only if ¬C entailed)",
        )
        print()


    proposal_id = str(uuid.uuid4())
    if consume_manifest.get("proposal_id"):
        proposal_id = str(consume_manifest["proposal_id"])
    from pydantic import ValidationError  # noqa: PLC0415
    # Only ever populated by the preprocess formalize-mode path (Skolemized
    # from "Some X are Y" evidence atoms -- see compose_envelope_from_trees
    # and _raw_formalize_preprocess). car_monolithic/monolithic don't run
    # the discourse-tree parser at all, so they never produce these; folded
    # into Phase 2a's premise below regardless of mode.
    witness_premise_facts: list[dict] = []
    try:
        if args.formalize_mode == "preprocess":
            print("  Preprocess mode: split → per-clause LLM → compose …")
            envelope, witness_premise_facts = _raw_formalize_preprocess(
                raw_client=raw_client,
                model=model_label,
                timeout=timeout_value,
                evidence_text=evidence_text,
                proposal_id=proposal_id,
                document_id=norm_doc.document_id,
                span_id=span_id,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                vocab_path=Path(args.vocab) if args.vocab else None,
                vocab_embed=bool(args.vocab_embed),
                vocab_learn=bool(args.vocab_learn),
                validate_composition=bool(args.validate_composition),
                validate_composition_max_leaves=int(args.validate_composition_max_leaves),
            )
        elif args.formalize_mode == "car_monolithic":
            print("  CAR-monolithic mode: whole evidence text → one LLM call for CAR atoms → compose …")
            envelope = _raw_formalize_car_monolithic(
                raw_client=raw_client,
                model=model_label,
                timeout=timeout_value,
                evidence_text=evidence_text,
                proposal_id=proposal_id,
                document_id=norm_doc.document_id,
                span_id=span_id,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
            )
        else:
            print("  Monolithic mode: sending whole evidence text to LLM …")
            envelope = _raw_formalize(
                raw_client=raw_client,
                model=model_label,
                timeout=timeout_value,
                evidence_text=evidence_text,
                proposal_id=proposal_id,
                document_id=norm_doc.document_id,
                span_id=span_id,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
            )

        if args.formalize_repair and _CONSUME_BUNDLE_MODE:
            warn(
                "consume-bundle: skipping --formalize-repair "
                "(no live LLM; schema failure abstains rather than a fourth hop)"
            )
        elif args.formalize_repair:
            print()
            print("  Repair pass: original paragraph + candidate envelope …")
            envelope = _raw_formalize_repair(
                raw_client=raw_client,
                model=model_label,
                timeout=timeout_value,
                evidence_text=evidence_text,
                envelope=envelope,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
            )
    except (ValidationError, TimeoutError, OSError, ConnectionError, ValueError, json.JSONDecodeError, OfflineSecondarySkip) as exc:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        _emit_deferred_and_exit(
            args.item,
            f"Formalization failed: {exc}",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    # Validate through diagnose_policy_unit
    raw_unit_json = envelope.model_dump_json()
    envelope_out, diagnostics, provisional_module = diagnose_policy_unit(
        raw_unit_json, norm_doc
    )

    errors   = [d for d in diagnostics if d.severity == DiagnosticSeverity.ERROR]
    warnings = [d for d in diagnostics if d.severity == DiagnosticSeverity.WARNING]
    # ERROR diagnostics mean the compiled policy is not a sound basis for a
    # committed answer. Warnings stay visible in the trace but must not veto
    # a later VALID/INVALID finding -- this matches how backend/app/
    # policy_builder/intake.py's own parse_policy_unit_output already treats
    # this exact distinction (`if envelope is None or provisional is None or
    # errors: raise ...` -- warnings alone never raise there either). The one
    # concrete WARNING code in that module, SEMANTIC_DUPLICATE_RULE, is
    # redundancy noise, not a correctness problem -- treating it as equally
    # disqualifying as an ERROR was inconsistent with how the rest of the
    # codebase already defines the severity split.
    formalization_uncertain = bool(errors)

    for d in errors:
        err(f"[{d.code}] {d.message}")
    for d in warnings:
        warn(f"[{d.code}] {d.message}")

    if provisional_module is None:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        _emit_deferred_and_exit(
            args.item,
            "Formalization produced no valid module — cannot continue.",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    module = provisional_module
    ok(f"PolicyModule: {len(module.declarations)} declaration(s), "
       f"{len(module.rules)} rule(s), {len(diagnostics)} diagnostic(s)")

    from app.policy_builder.relation_rules import find_unconditional_overrides  # noqa: PLC0415
    overrides = find_unconditional_overrides(
        [rule.model_dump(mode="json") for rule in module.rules]
    )
    for override in overrides:
        # NOTE: was `for item in overrides:` -- `item` is the benchmark
        # item dict used for the rest of main() (scenario_text = item[...]
        # right after Phase 1 finishes), so reusing that name here silently
        # shadowed it for every subsequent line once this loop ran even
        # once, crashing with KeyError('scenario') on any item that has an
        # UNCONDITIONAL_OVERRIDE warning. Renamed; no other behavior change.
        cond_ids = ", ".join(override["conditional_rule_ids"])
        uncond_ids = ", ".join(override["unconditional_rule_ids"])
        if override["shape"] == "redundant":
            detail = (
                f"already forced by {uncond_ids} regardless — {cond_ids}'s "
                f"condition never actually matters"
            )
        else:
            detail = (
                f"contradicts {uncond_ids} whenever {cond_ids}'s condition "
                f"would apply — {cond_ids}'s condition is being silently "
                f"pinned rather than left to the scenario"
            )
        warn(f"[UNCONDITIONAL_OVERRIDE] {override['symbol_id']}: {detail}")

    for ambiguity in getattr(envelope_out, "ambiguities", ()) or ():
        marker = "blocking" if getattr(ambiguity, "blocking", True) else "review"
        warn(f"[AMBIGUITY:{marker}] {ambiguity.ambiguity_id}: {ambiguity.message}")

    if module.declarations:
        subheader("Declarations")
        for decl in module.declarations:
            if isinstance(decl, SymbolDecl):
                sort_label = decl.sort.kind.value
                if decl.sort.enum_id:
                    sort_label += f"({decl.sort.enum_id})"
                print(f"  {decl.name:<30} : {sort_label:<10}  {decl.description or ''}")
            elif isinstance(decl, EnumDecl):
                members = ", ".join(decl.members)
                print(f"  {decl.name:<30} : Enum        {{{members}}}")
            elif isinstance(decl, GroupDecl):
                attrs = ", ".join(decl.attributes)
                print(f"  {decl.name:<30} : Group       attributes=[{attrs}]  {decl.description or ''}")
            else:
                print(f"  {getattr(decl, 'name', '?'):<30} : {type(decl).__name__}")

    name_map = {
        d.symbol_id: d.name
        for d in module.declarations
        if isinstance(d, SymbolDecl)
    }

    if module.rules:
        subheader("Rules (structured English)")
        for rule in module.rules:
            print(f"  [{rule.rule_id}] {render_rule(rule, name_map)}")

    # Outcome candidates: structural sinks from the rule graph. Used as hints
    # for the question compiler (not auto-selected as the conclusion anymore).
    outcome_candidates = infer_outcome_symbols(module)
    if not outcome_candidates:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        _emit_deferred_and_exit(
            args.item,
            "No outcome symbol found — no declared symbol is a pure sink "
            "(used as a rule consequent but never as a guard/antecedent). "
            "This usually means Phase 1 did not name the action the "
            "conditions govern.",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )
    print()
    field("Outcome candidates", ", ".join(outcome_candidates))

    # Target entailment:
    #   Rules  ∧  Scenario  ⊨  Answer(Question)
    # Gold answer is never shown to any LLM stage.

    # ── PHASE 2a — Encode scenario → Premise ─────────────────────────────────
    header("PHASE 2a — Encode scenario → Premise")

    scenario_text = item["scenario"]
    question_text = item["question"]

    print()
    print("  Target check:  Rules ∧ Scenario ⊨ Answer(Question)")
    print()
    print("  Scenario:")
    wrap_print(scenario_text)
    print()
    print("  Encoding scenario …")

    translator_id = "arc_bench_t0"
    try:
        premise_envelope = _raw_translate_scenario(
            raw_client=raw_client,
            model=model_label,
            timeout=timeout_value,
            scenario_text=scenario_text,
            module=module,
            translator_id=translator_id,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )
    except (ValidationError, TimeoutError, OSError, ConnectionError, ValueError, json.JSONDecodeError, OfflineSecondarySkip) as exc:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        _emit_deferred_and_exit(
            args.item,
            f"Scenario encoding failed: {exc}",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    scenario_unsupported = bool(premise_envelope.unsupported_fragments)
    for uf in premise_envelope.unsupported_fragments:
        warn(f"Unsupported: {uf.get('text', '')} — {uf.get('reason', '')}")

    # soundness-fix-plan.md Issue 1b: symbol_ids _finalize_premise_envelope
    # flagged as asserted-but-ungrounded even after a targeted repair pass.
    # Checked again once we know whether the final verdict would be a PASS
    # (below) -- only downgrades if the fact turns out to actually be
    # load-bearing for the entailment, not just present.
    unwarranted_sink_symbols = list(getattr(premise_envelope, "unwarranted_sink_symbols", []))

    premise_expr = premise_envelope.premise

    if witness_premise_facts:
        from app.dsl.ast import Expr, ExprOp  # noqa: PLC0415

        witness_exprs = [Expr.model_validate(f) for f in witness_premise_facts]
        # Flatten into the existing top-level AND rather than nesting one
        # more level -- purely cosmetic (render_expr/Z3 don't care either
        # way), keeps the printed Premise field from growing a redundant
        # AND(AND(...), ...) wrapper every time this runs.
        if premise_expr.op == ExprOp.AND:
            premise_expr = Expr(op=ExprOp.AND, args=(*premise_expr.args, *witness_exprs))
        else:
            premise_expr = Expr(op=ExprOp.AND, args=(premise_expr, *witness_exprs))
        ok(f"premise encoded ({len(witness_premise_facts)} Skolem witness fact(s) folded in "
           "from \"some\" premises in the evidence -- see PHASE 1)")
    else:
        ok("premise encoded")
    field("Premise", render_expr(premise_expr, name_map=name_map))

    group_instantiations: tuple[Any, ...] = ()
    if premise_envelope.group_instantiations:
        from pydantic import ValidationError  # noqa: PLC0415
        try:
            group_instantiations = tuple(
                GroupInstantiation.model_validate(gi)
                for gi in premise_envelope.group_instantiations
            )
        except ValidationError as exc:
            err("Scenario group_instantiations failed schema validation:")
            for e in exc.errors():
                loc = " → ".join(str(x) for x in e["loc"])
                print(f"    [{loc}]  {e['msg']}")
            gt = ""
            if answers and not item.get("not_answerable"):
                gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
            _emit_deferred_and_exit(
                args.item,
                f"Scenario group_instantiations failed schema validation: {exc}",
                gt,
                formalize_mode=args.formalize_mode, model_label=model_label,
            )
        for gi in group_instantiations:
            if gi.members:
                detail = f"{len(gi.members)} member(s): " + ", ".join(
                    m.member_id for m in gi.members
                )
            else:
                detail = "0 members (explicit empty group)"
            field(f"Group '{gi.group_id}'", detail)

    # ── PHASE 2b — Encode question → Conclusion ──────────────────────────────
    header("PHASE 2b — Encode question → Conclusion")

    print()
    print("  Question:")
    wrap_print(question_text)
    print()
    print("  Encoding question …")

    try:
        question_envelope = _raw_encode_question(
            raw_client=raw_client,
            model=model_label,
            timeout=timeout_value,
            question_text=question_text,
            module=module,
            outcome_candidates=outcome_candidates,
            translator_id=translator_id,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )
    except (ValidationError, TimeoutError, OSError, ConnectionError, ValueError, json.JSONDecodeError, OfflineSecondarySkip) as exc:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        _emit_deferred_and_exit(
            args.item,
            f"Question encoding failed: {exc}",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    question_unsupported = bool(question_envelope.unsupported_fragments)
    for uf in question_envelope.unsupported_fragments:
        warn(f"Unsupported: {uf.get('text', '')} — {uf.get('reason', '')}")

    conclusion_expr = question_envelope.conclusion
    ok("conclusion encoded")
    # Independent of the LLM ``question_semantic_audit`` that already ran
    # inside ``_raw_encode_question``. This is the missing deterministic
    # half of the semantic gate: no LLM, fail-closed, must pass before Z3.
    _audit_ok, _audit_reason = _deterministic_semantic_audit(
        question_text, conclusion_expr, outcome_candidates, module,
    )
    field("Deterministic semantic audit", _audit_reason)
    if not _audit_ok:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        _emit_deferred_and_exit(
            args.item,
            f"Question→conclusion mapping not provably supported (audit: {_audit_reason}). ABSTAIN.",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )
    field("Question kind", getattr(question_envelope, "question_kind", "?"))
    field("Matched", str(getattr(question_envelope, "matched", True)))
    field("Conclusion", render_expr(conclusion_expr, name_map=name_map))

    # Guard: a forall/exists conclusion referencing a group_id that was never
    # declared in this module (see _undeclared_group_reference).
    undeclared_gid = _undeclared_group_reference(conclusion_expr, module)
    if undeclared_gid is not None:
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        _emit_deferred_and_exit(
            args.item,
            f"Question conclusion references undeclared group {undeclared_gid!r} "
            f"(forall/exists over a group_id absent from policy_vocabulary.groups)",
            gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    # Guard: soundness-fix-plan.md Issue 1, generalized past outcome-sink
    # symbols specifically (see _bare_ref_symbols). A symbol referenced as
    # a bare ref in BOTH the premise and the conclusion makes the claim
    # self-referential regardless of what the symbol is named -- flag it
    # the same way _bare_outcome_sink_refs's matches already get flagged,
    # feeding the same confirmatory-reverify below.
    conclusion_self_ref_symbols = _bare_ref_symbols(premise_expr.model_dump()) & _bare_ref_symbols(
        conclusion_expr.model_dump()
    )
    for sid in sorted(conclusion_self_ref_symbols):
        if sid not in unwarranted_sink_symbols:
            unwarranted_sink_symbols.append(sid)
            warn(
                f"Premise and conclusion both directly reference {sid!r} as a "
                "bare fact: the premise may be trivially predetermining the "
                "very conclusion being tested, regardless of whether that "
                "symbol looks like a permission/obligation sink. Flagging for "
                "confirmatory re-verify."
            )

    # P0 guard: never verify a tautological / unmatched conclusion.
    # bool true is always entailed → false PASS; unmatched means the vocabulary
    # has no symbol for the asked action (usually a broken Phase 1).
    #
    # Also reject conclusions whose symbols share no content tokens with the
    # question (Phase 2b FP pattern: LLM ORs every outcome_candidate even when
    # none of them answers e.g. a costs/eligibility question).
    is_bool_true = _is_tautology_true(conclusion_expr)
    question_matched = bool(getattr(question_envelope, "matched", True))
    relevance_ok, irrelevant_sids = conclusion_relevant_to_question(
        question_text, conclusion_expr, name_map=name_map,
    )
    if question_matched and not is_bool_true and not relevance_ok:
        # NOTE: intentionally advisory only -- do NOT set question_matched
        # here. conclusion_relevant_to_question is a lexical token-overlap
        # heuristic and produces a high false-reject rate on genuine
        # matches: validated against a held-out sample of 13 confirmed
        # true positives, it wrongly flagged 6 of them as "irrelevant"
        # purely because the compiled symbol's wording doesn't literally
        # share a token with the question (e.g. may_get_tax_free_payment
        # for a compensation question, or may_take_time_off_work for a
        # leave entitlement question). Forcing matched=false on that
        # signal would have traded one fixed false positive for six newly
        # broken true positives -- a net regression. Surface it as a
        # warning so a human reviewing the trace can see the candidate
        # sinks looked topically unrelated, without silently overriding
        # a verdict the heuristic isn't reliable enough to override.
        warn(
            "Conclusion symbols share no content tokens with the question "
            f"(irrelevant: {', '.join(irrelevant_sids)}). This is often a "
            "genuine mismatch (Phase 2b ORed an unrelated outcome "
            "candidate in) but can also be a false alarm from this "
            "heuristic's limited vocabulary — verdict is NOT overridden; "
            "review the conclusion above."
        )
    # A conclusion that cannot be connected to the question's terminology is
    # not a sufficiently auditable target.  The prior runner left this as an
    # advisory heuristic after tuning it on development examples; the strict
    # benchmark policy chooses abstention rather than a potentially unrelated
    # yes/no commitment.
    if not question_matched or is_bool_true:  # P0: lexical relevance diagnostic only
        ground_truth = ""
        if answers and not item.get("not_answerable"):
            ground_truth = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        # Routed through _emit_deferred_and_exit (rather than the
        # print-and-sys.exit(0) this used to duplicate inline) so this
        # abstain path is also logged to experiments/runs.jsonl. This used
        # to be the single most common way an abstaining item went
        # unlogged (matched=False here, never reaching log_run()).
        _emit_deferred_and_exit(
            args.item,
            "Question encoding produced no usable conclusion "
            f"(matched={question_matched}, tautology_true={is_bool_true}, "
            f"lexically_relevant={relevance_ok}). "
            "Abstaining — will not treat Rules ⊨ TRUE as a PASS.",
            ground_truth,
            formalize_mode=args.formalize_mode, model_label=model_label,
        )

    claim = Claim(
        claim_id    = "c-001",
        premise     = premise_expr,
        conclusion  = conclusion_expr,
        source_text = f"Q: {question_text}\nS: {scenario_text}",
        group_instantiations = group_instantiations,
    )

    print()
    ok("claim = Rules ∧ Premise ⊨ Conclusion")
    field("Claim", claim.claim_id)

    # ── PHASE 3 — Verify  Rules ∧ Scenario ⊨ Answer(Question) ────────────────
    header("PHASE 3 — Verify  Rules ∧ Scenario ⊨ Answer(Question)")
    print()

    smt_dump_session = None
    if args.smt_dump_dir:
        smt_dump_session = SmtDumpSession(
            directory=Path(args.smt_dump_dir),
            stem=args.item,
        )

    # Verification-only module: the policy plus deontic exclusion axioms
    # (may/must/must_not of the same action). `module` itself stays untouched
    # for sink inference, the semantic audit and the report -- see the block
    # comment above build_deontic_axiom_rules.
    verify_module, deontic_axiom_ids = with_deontic_axioms(
        module, rule_cls=Rule, expr_cls=Expr,
    )
    if deontic_axiom_ids:
        field("Deontic axioms", f"{len(deontic_axiom_ids)} added for verification "
              "(ban excludes permission/obligation of the same action)")

    result = verify_claim(
        claim=claim,
        module=verify_module,
        timeout_ms=args.solver_timeout_ms,
        smt_dump_session=smt_dump_session,
    )

    if result.finding == Finding.IMPOSSIBLE_PREMISES:
        axiom_hits = [
            rid for rid in (getattr(result.evidence, "sufficient_rule_ids", ()) or ())
            if str(rid).startswith(_DEONTIC_AXIOM_PREFIX)
        ]
        if axiom_hits:
            warn(
                "The scenario triggers both a ban and a permission/obligation for "
                f"the same action (via {', '.join(axiom_hits)}). The policy as "
                "formalized contradicts itself on this scenario (typically a "
                "general ban plus an exception encoded as a separate rule with no "
                "priority). Abstaining rather than picking a side."
            )

    field("  Claim",   claim.claim_id)
    field("Finding",  result.finding.value)

    if result.evidence:
        ev = result.evidence
        if ev.sufficient_rule_ids:
            field("Rules", ", ".join(ev.sufficient_rule_ids))
        if ev.supports_conclusion:
            field("Satisfying", "")
            for k, v in ev.supports_conclusion.items():
                print(f"    {k} = {v}")
        if ev.refutes_conclusion:
            field("Counter-ex", "")
            for k, v in ev.refutes_conclusion.items():
                print(f"    {k} = {v}")
        if ev.suspect_rule_ids:
            print()
            warn("Possibly wrong rule encodings suggested by the SAT counterexample model:")
            rules_by_id = {rule.rule_id: rule for rule in verify_module.rules}
            for rule_id in ev.suspect_rule_ids:
                rule = rules_by_id.get(rule_id)
                if rule is None:
                    print(f"    {rule_id}")
                    continue
                antecedent = rule.assertion.antecedent if rule.assertion.op.value == "implies" else None
                antecedent_text = render_expr(antecedent, name_map=name_map) if antecedent is not None else "<no explicit premise>"
                print(f"    {rule_id}: {rule.name}")
                print(f"      premise = {antecedent_text}  [FALSE in SAT model]")

    # ── soundness-fix-plan.md Issue 1b: confirmatory re-verify ────────────────
    # Only fires when there's actually something to downgrade (a PASS or a
    # FAIL) and a reason to distrust it (an unwarranted sink survived Phase
    # 2a's repair pass). Checks whether the fact was actually load-bearing
    # rather than downgrading on presence alone -- a scenario can state
    # other, real facts alongside an ungrounded one, and those should still
    # earn whichever result they honestly support. Covers both directions:
    # a bare positive sink ref can force a false VALID (premise directly
    # contains the conclusion), and a bare negative sink ref can just as
    # easily force a false INVALID (premise directly contains the negated
    # conclusion). Same mechanism, opposite polarity,
    # equally an active wrong answer rather than a missed one -- so this
    # checks "did the finding change at all when the unwarranted fact(s)
    # are removed", not "is it still VALID specifically".
    sink_load_bearing = False
    if result.finding in (Finding.VALID, Finding.INVALID) and unwarranted_sink_symbols:
        stripped_premise = Expr.model_validate(
            _strip_symbols_from_expr(premise_expr.model_dump(), unwarranted_sink_symbols)
        )
        confirmatory_claim = claim.model_copy(update={"premise": stripped_premise})
        confirmatory_result = verify_claim(
            claim=confirmatory_claim,
            module=verify_module,
            timeout_ms=args.solver_timeout_ms,
            smt_dump_session=smt_dump_session,
        )
        if confirmatory_result.finding != result.finding:
            sink_load_bearing = True
            warn(
                f"{result.finding.value} depends on the unwarranted sink "
                f"fact(s) flagged during Phase 2a ({', '.join(unwarranted_sink_symbols)}): "
                "a confirmatory re-verify with those fact(s) removed found "
                f"{confirmatory_result.finding.value} instead. Downgrading "
                f"to abstain rather than accepting this {result.finding.value}."
            )
        else:
            ok(
                "Unwarranted sink fact(s) flagged during Phase 2a "
                f"({', '.join(unwarranted_sink_symbols)}) were not actually "
                f"load-bearing for this {result.finding.value} -- a "
                f"confirmatory re-verify without them still found "
                f"{result.finding.value}."
            )

    # ── Heuristic (Option 3) second pass ────────────────────────────────────
    # Only attempted when the PRIMARY (sound) pass was inconclusive, and only
    # ever used to potentially add a "yes" -- never to change a VALID or
    # INVALID primary finding, and never silently merged into a plain PASS.
    # See build_heuristic_sufficiency_rules for what's being added and why.
    heuristic_result = None
    heuristic_rule_ids: list[str] = []
    if args.allow_heuristic and result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED:  # P1 quarantined
        heuristic_rules = build_heuristic_sufficiency_rules(module)
        if heuristic_rules:
            heuristic_module = module.model_copy(
                update={"rules": [*module.rules, *heuristic_rules]},
            )
            candidate_result = verify_claim(
                claim=claim,
                module=heuristic_module,
                timeout_ms=args.solver_timeout_ms,
                smt_dump_session=smt_dump_session,
            )
            if candidate_result.finding == Finding.VALID:
                heuristic_result = candidate_result
                heuristic_rule_ids = [r.rule_id for r in heuristic_rules]
                print()
                warn(
                    "Primary (sound) verification was inconclusive. Retrying "
                    f"with {len(heuristic_rules)} heuristic sufficiency rule(s) "
                    "that treat a stated 'must:' criteria list as complete -- "
                    "NOT a sound proof. Reported as a separate verdict tier, "
                    "never merged into a plain PASS."
                )
                field("Heuristic Finding", heuristic_result.finding.value)
                field("Heuristic rules", ", ".join(heuristic_rule_ids))
            # else: inconclusive or contradictory even with the heuristic
            # rules added -- discard silently and keep the primary finding.
            # The heuristic pass must never be able to turn an abstain into
            # a "no", only ever into a clearly-labeled "yes".

    # ── Summary ───────────────────────────────────────────────────────────────
    print()
    print(_c(SEPARATOR, "90"))

    ground_truth = ""
    if answers and not item.get("not_answerable"):
        ground_truth = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()

    # Two conclusion shapes make the VALID/INVALID finding's surface
    # polarity an unreliable guide to the plain yes/no word, and a third
    # makes the choice of *which* candidate symbol was mapped unreliable.
    # All three used to have their own dev-specific "detect the shape,
    # guess the correction" branch; per this file's strict-benchmark
    # policy (abstain over an unsupported affirmative OR negative), all
    # three now feed the same single invariant -- primary_polarity_abstain
    # / narrow_permission_abstain below -- rather than each guessing its
    # own fix:
    #
    #   1. Finding.VALID on a bare ref to a must_not_* symbol proves a
    #      NEGATIVE fact -- reported as "yes" by the branches below unless
    #      caught here. See _bare_negative_modality_ref's docstring for
    #      why this match is reliable rather than a guess, and why it's
    #      gated on the question text having no negation cue of its own
    #      (a legitimately negatively-phrased question matching a
    #      must_not_* symbol is already answering "yes" correctly and
    #      must not be touched). Distinct from the sink_load_bearing guard
    #      above: that one catches a PREMISE hallucinating a fact; this
    #      one catches a CONCLUSION that was soundly derived (
    #      sink_load_bearing is false, the derivation itself is trusted)
    #      but whose own negative polarity makes the plain yes/no word
    #      unreliable.
    #   2. Finding.INVALID on an *explicit* `not(ref(must_X/may_X))` --  a
    #      literal `not` wrapped around a plain positive-modality symbol,
    #      as opposed to a bare ref to an inherently-negative symbol name
    #      -- is the mirror image of (1), and is provably ambiguous: two
    #      confirmed live items shared this exact shape and needed
    #      OPPOSITE yes/no answers (one asked "is it ok to skip an
    #      obligation", the other asked "will I be forced to comply" --
    #      both compile to `not(ref(<positive-modality-symbol>))`, and no
    #      discriminator based on the Expr shape, the must_*/may_* prefix,
    #      or a question-text negation cue was found that separates them
    #      without curve-fitting to those two examples). See
    #      _negated_positive_modality_ref's docstring. Not gated on an
    #      absent negation cue like (1) -- that cue is usually *why*
    #      Phase 2b reached for this shape in the first place, so
    #      requiring its absence would make the check dead on arrival.
    #   3. A conclusion naming exactly one narrowly-qualified `may_*_
    #      directly_*`-style symbol when a broader same-stem sibling is
    #      also a declared candidate -- see
    #      _should_abstain_invalid_narrow_permission's docstring.
    #
    # Bare ref to a must_not_* symbol found INVALID (case (1)'s mirror on
    # the other finding) still has no confirmed real instance to seed a
    # check from, so it's deliberately left unhandled rather than guessed
    # at -- same discipline as everything above.
    #
    # Primary (sound) and heuristic findings are deliberately handled
    # differently here, not just checked once and treated the same way:
    # a primary VALID/INVALID is a sound proof, so a detected polarity or
    # narrow-permission mismatch can be confidently reclassified to
    # abstain. A heuristic VALID is explicitly NOT a sound proof to begin
    # with (see the heuristic pass above -- "never merged into a plain
    # PASS, never turns abstain into a no") -- it is already excluded from
    # force_abstain's PASS/FAIL branches below (those only fire on the
    # PRIMARY result), so no separate heuristic-side check is needed here.
    primary_polarity_abstain = False
    if result.finding in (Finding.VALID, Finding.INVALID) and not sink_load_bearing:
        negated_positive_sid = _negated_positive_modality_ref(conclusion_expr.model_dump())
        if negated_positive_sid:
            primary_polarity_abstain = True
            warn(
                f"Conclusion 'not(ref({negated_positive_sid}))' -- an "
                "explicit negation of a plain must/may fact, not a bare "
                f"must_not_* symbol -- found {result.finding.value}. This "
                "Expr shape has been confirmed to need OPPOSITE yes/no "
                "answers on different live items, in BOTH finding "
                "directions, with no reliable way to tell them apart, so "
                "this abstains rather than guessing a direction."
            )
    if (
        not primary_polarity_abstain
        and result.finding == Finding.VALID
        and not sink_load_bearing
    ):
        negative_sid = _bare_negative_modality_ref(conclusion_expr.model_dump())
        if negative_sid and not _question_text_has_negation_cue(question_text):
            primary_polarity_abstain = True
            warn(
                f"Conclusion '{negative_sid}' is a negative-modality fact "
                "(must_not_*) proven VALID -- that means the negative holds, "
                "not the affirmative, and the question is not itself phrased "
                "negatively. Abstaining rather than reporting the naive "
                "PASS/yes a bare VALID finding would otherwise give."
            )

    narrow_permission_abstain = _should_abstain_invalid_narrow_permission(
        sids=_conclusion_symbol_ids(conclusion_expr),
        outcome_candidates=outcome_candidates,
    )
    if narrow_permission_abstain:
        warn(
            "Conclusion maps to a narrowly-qualified 'may_..._directly_...' "
            "permission while a broader same-stem candidate is also "
            "declared -- see _should_abstain_invalid_narrow_permission's "
            "docstring. Abstaining rather than guessing which one the "
            "question meant."
        )

    # See _compute_force_abstain's docstring for the full rationale,
    # including why scenario_unsupported/question_unsupported only count
    # against a Finding that isn't already conclusive (confirmed live:
    # the unscoped version of this gate discarded all 46 Phase-3-reaching
    # items, including 8 sound VALID/INVALID proofs, in a 285-item run).
    finding_already_conclusive = result.finding in (Finding.VALID, Finding.INVALID)
    dual_check_refuted = False
    # Unsat core of the dual-check's ¬C proof (a "no" reached via smart
    # denial); consumed by the core-check audit under --refine-bundle.
    dual_core_rule_ids: tuple[str, ...] = ()
    # Smart denial (consume-bundle / live only): primary SAT means "not
    # proved", not "false". Re-verify ¬C; FAIL only if ¬C is entailed
    # (true refutation). Blind SAT→FAIL caused 31 FN vs 10 TN.
    # "Must I Y?" with conclusion=ref(must_Y) is obligation polarity, not
    # PERMISSION vs BAN. SAT on both C and ¬C is open-world → DEFERRED.
    # Dual-check cannot invent a refutation (exception, "need not", or
    # necessity half ¬cond → ¬must_Y) that Phase 1 never asserted.
    # A ban encoding is "Can I X?" → not(ref(must_not_X)); that path
    # consumes a must_not_* sink, it does not map SAT(must_Y) to no.
    if (
        _SMART_DENIAL_DUAL_CHECK
        and result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED
        and not sink_load_bearing
        and question_matched
        and _audit_ok
        and not is_bool_true
        and not primary_polarity_abstain
        and not narrow_permission_abstain
        and not formalization_uncertain
    ):
        try:
            neg_dict = _negate_expr_dict(conclusion_expr.model_dump())
            neg_conclusion = Expr.model_validate(neg_dict)
            dual_claim = claim.model_copy(update={"conclusion": neg_conclusion})
            dual_result = verify_claim(
                claim=dual_claim,
                module=verify_module,
                timeout_ms=args.solver_timeout_ms,
                smt_dump_session=smt_dump_session,
            )
            if dual_result.finding == Finding.VALID:
                dual_check_refuted = True
                finding_already_conclusive = True
                dual_core_rule_ids = tuple(dual_result.evidence.sufficient_rule_ids)
                warn(
                    "Smart denial dual-check: primary was "
                    "SATISFIABLE_BUT_NOT_ENTAILED, but Rules ∧ Premise ⊨ ¬Conclusion "
                    "(VALID). Treating as refutation → FAIL/no."
                )
                field("Dual-check (¬C)", dual_result.finding.value)
            else:
                field(
                    "Dual-check (¬C)",
                    f"{dual_result.finding.value} — not a refutation; keep DEFERRED",
                )
        except Exception as dual_exc:  # noqa: BLE001 — never fail the run on dual-check
            warn(f"Smart denial dual-check skipped ({dual_exc})")

    # SAT decision procedure for permission C (consume / smart-denial only):
    #   F ∧ ¬C  UNSAT  →  primary VALID  (Rules ∧ Scenario ⊨ C)
    #   F ∧  C  UNSAT  →  dual VALID     (Rules ∧ Scenario ⊨ ¬C) → no
    #   both SAT       →  abstain
    # Plus necessary-guard discharge when primary is VALID: each guard G
    # with C → G must satisfy F' ∧ Scenario ⊨ G where F' drops C→G rules
    # (beer: m alone must not prove buy when buy requires age).
    necessary_guard_abstain = False
    guard_failures: list[str] = []
    necessary_guard_rule_ids: tuple[str, ...] = ()
    # Discharge target: primary C when VALID, or dual ¬C when smart denial
    # refuted. Both sides are soundness gates — only applying the gate to
    # yes/PASS left no-side answers unprotected (#2 asymmetry).
    _discharge_conclusion = None
    if (
        _SMART_DENIAL_DUAL_CHECK
        and not sink_load_bearing
        and question_matched
        and _audit_ok
        and not is_bool_true
    ):
        if result.finding == Finding.VALID:
            _discharge_conclusion = conclusion_expr
        elif dual_check_refuted:
            try:
                _discharge_conclusion = Expr.model_validate(
                    _negate_expr_dict(conclusion_expr.model_dump())
                )
            except Exception:  # noqa: BLE001
                _discharge_conclusion = None
                necessary_guard_abstain = True
                guard_failures = ["dual ¬C reconstruction failed"]
                warn(
                    "Necessary-guard discharge: could not rebuild ¬C for "
                    "dual-side gate; abstaining rather than FAIL/no."
                )
    if _discharge_conclusion is not None:
        try:
            guard_pairs = collect_necessary_guards_for_conclusion(
                module, _discharge_conclusion
            )
            necessary_guard_rule_ids = tuple(rid for _g, rid in guard_pairs if rid)
            guards_ok, guard_failures = discharge_necessary_guards_with_scenario(
                module=verify_module,
                premise_expr=premise_expr,
                conclusion_expr=_discharge_conclusion,
                group_instantiations=group_instantiations,
                verify_claim_fn=verify_claim,
                finding_cls=Finding,
                claim_cls=Claim,
                expr_cls=Expr,
                timeout_ms=args.solver_timeout_ms,
                smt_dump_session=smt_dump_session,
            )
            if not guards_ok:
                necessary_guard_abstain = True
                side = "¬C" if dual_check_refuted else "C"
                warn(
                    f"Necessary-guard discharge failed on {side} — scenario does not "
                    "establish required condition(s) without using conclusion→G: "
                    + "; ".join(guard_failures)
                    + ". Abstaining rather than a definitive answer."
                )
                field("Guard discharge", "FAIL: " + "; ".join(guard_failures))
            else:
                if guard_pairs:
                    field(
                        "Guard discharge",
                        f"OK ({len(guard_pairs)} necessary guard(s) entailed by scenario)",
                    )
        except Exception as guard_exc:  # noqa: BLE001
            # Fail-closed: inability to run a soundness gate must not
            # preserve PASS/yes or FAIL/no (#4).
            necessary_guard_abstain = True
            guard_failures = [f"discharge error: {guard_exc}"]
            warn(
                f"Necessary-guard discharge failed open-prevented ({guard_exc}); "
                "abstaining rather than a definitive answer."
            )
            field("Guard discharge", f"ERROR → abstain ({guard_exc})")

    # Fragmented-conjunction sensitivity gate (see block comment above
    # find_fragmented_sufficiency_groups). Only ever downgrades a VALID.
    fragmentation_abstain = False
    fragment_rule_ids: tuple[str, ...] = ()
    if (
        args.fragmentation_gate == "abstain"
        and result.finding == Finding.VALID
        and not sink_load_bearing
    ):
        try:
            frag_groups = find_fragmented_sufficiency_groups(module)
            if frag_groups:
                def _conj_reading_finding(alt_module: Any) -> str:
                    alt_result = verify_claim(
                        claim=claim,
                        module=alt_module,
                        timeout_ms=args.solver_timeout_ms,
                        smt_dump_session=smt_dump_session,
                    )
                    return _finding_value(alt_result.finding)

                frag_ok, frag_reasons, fragment_rule_ids = check_fragmented_conjunction_sensitivity(
                    verify_module=verify_module,
                    groups=frag_groups,
                    core_rule_ids=result.evidence.sufficient_rule_ids,
                    expr_cls=Expr,
                    finding_fn=_conj_reading_finding,
                )
                if not frag_ok:
                    fragmentation_abstain = True
                    warn("Fragmented-conjunction gate: " + "; ".join(frag_reasons)
                         + ". Abstaining rather than PASS/yes.")
                    field("Fragmentation gate", "FAIL: " + "; ".join(frag_reasons))
                else:
                    field("Fragmentation gate",
                          f"OK ({len(frag_groups)} outcome(s) with alternative grants; "
                          "VALID holds under the conjunctive reading too)")
        except Exception as frag_exc:  # noqa: BLE001
            # Unlike guard discharge (which fails open), a 'yes' we could not
            # check for this known false-grant shape is not a 'yes' we report.
            fragmentation_abstain = True
            warn(f"Fragmented-conjunction gate errored ({frag_exc}); abstaining.")

    has_ambiguity = bool(getattr(question_envelope, "ambiguities", ())) or bool(getattr(premise_envelope, "ambiguities", ()))
    force_abstain, strict_translation_reasons = _compute_force_abstain(
        finding_already_conclusive=finding_already_conclusive,
        formalization_uncertain=formalization_uncertain,
        scenario_unsupported=scenario_unsupported,
        question_unsupported=question_unsupported,
        sink_load_bearing=sink_load_bearing,
        audit_ok=_audit_ok,
        question_matched=question_matched,
        is_bool_true=is_bool_true,
        has_ambiguity=has_ambiguity,
        primary_polarity_abstain=primary_polarity_abstain,
        narrow_permission_abstain=narrow_permission_abstain,
    )
    if necessary_guard_abstain or fragmentation_abstain:
        force_abstain = True
    if _REFINE_BUNDLE_MODE and consume_bundle is not None:
        refine_car_pack = maybe_write_refine_bundle(
            consume_bundle,
            module=module,
            conclusion_expr=conclusion_expr,
            proposal_id=proposal_id,
            suspect_rule_ids=tuple(dict.fromkeys((
                *(rid for rid in result.evidence.suspect_rule_ids
                  if not str(rid).startswith(_DEONTIC_AXIOM_PREFIX)),
                *(fragment_rule_ids if fragmentation_abstain else ()),
            ))),
            suspect_rule_reasons={
                **({rid: "possible fragmented conjunction: if the source requires ALL "
                         "of these conditions, encode them as ONE atom with a compound "
                         "condition instead of separate atoms"
                    for rid in fragment_rule_ids} if fragmentation_abstain else {}),
                **dict(result.evidence.suspect_rule_reasons),
            },
            necessary_guard_abstain=necessary_guard_abstain,
            guard_failures=guard_failures,
            necessary_guard_rule_ids=necessary_guard_rule_ids,
        )
        core_check_pack: dict[str, Any] | None = None
        if not getattr(args, "no_core_check", False):
            # Never let the audit take the verdict down with it (e.g. a leak
            # check or IO failure): warn and carry on.
            try:
                core_check_pack = maybe_write_core_check_bundle(
                    consume_bundle,
                    module=module,
                    verify_module=verify_module,
                    conclusion_expr=conclusion_expr,
                    name_map=name_map,
                    evidence_text=evidence_text,
                    proposal_id=proposal_id,
                    finding_value=_finding_value(result.finding),
                    core_rule_ids=tuple(result.evidence.sufficient_rule_ids),
                    dual_check_refuted=dual_check_refuted,
                    dual_core_rule_ids=dual_core_rule_ids,
                    refine_car_written=refine_car_pack is not None,
                )
            except Exception as core_exc:  # noqa: BLE001
                warn(f"Core check skipped ({type(core_exc).__name__}: {core_exc})")
        _retire_unwritten_refine_fills(
            Path(consume_bundle),
            {
                phase
                for phase, pack in (
                    ("refine_car", refine_car_pack),
                    (CORE_CHECK_PHASE, core_check_pack),
                )
                if pack is not None
            },
        )
    if strict_translation_reasons:
        warn(
            "Strict benchmark gate: " + ", ".join(strict_translation_reasons) +
            "; abstaining rather than treating an incomplete translation as proof."
        )

    verdict_str, verdict_color, verdict_word = _verdict_from_primary_finding(
        finding_value=_finding_value(result.finding),
        force_abstain=force_abstain,
        sink_load_bearing=sink_load_bearing,
        dual_check_refuted=dual_check_refuted,
    )

    print(_c(f"  {verdict_str}  verdict: {verdict_word}  —  item {args.item}", verdict_color))

    if ground_truth:
        scored = _score_against_ground_truth(verdict_str, ground_truth)
        print(f"  Ground truth: {ground_truth}", end="   →   ")
        if scored:
            label, color = scored
            print(_c(label, color))
        else:
            print(f"ground truth '{ground_truth}' — not a simple yes/no")
            if verdict_str in ("PASS", "FAIL"):
                # Committed verdict against non-boolean gold: the yes/no
                # table above has nothing to say about it either way, so
                # without this it's silently unaudited. Best-effort only —
                # never let a hint we can't compute block the real verdict
                # that was already printed above.
                try:
                    hint = _wh_value_plausibility_hint(ground_truth, outcome_candidates)
                except Exception:  # pragma: no cover - triage hint, not load-bearing
                    hint = None
                if hint:
                    print(_c(f"  ⚠ committed verdict, unscored gold — {hint}", "33"))

    if _LLM_CALL_TIMINGS:
        total_llm_s = sum(_LLM_CALL_TIMINGS)
        slowest_s = max(_LLM_CALL_TIMINGS)
        llm_time_str = (
            f"{total_llm_s:.1f}s total across {len(_LLM_CALL_TIMINGS)} call(s), "
            f"slowest {slowest_s:.1f}s"
        )
        if slowest_s > _SLOW_CALL_WARN_SECONDS:
            llm_time_str += "  ⚠ see the slow-call marker(s) above"
        field("LLM time", llm_time_str)
    if _LLM_TOKEN_STATS:
        sum_prompt = sum(int(s["prompt_tokens"]) for s in _LLM_TOKEN_STATS)
        sum_comp = sum(int(s["completion_tokens"]) for s in _LLM_TOKEN_STATS)
        sum_total = sum(int(s["total_tokens"]) for s in _LLM_TOKEN_STATS)
        n_est = sum(1 for s in _LLM_TOKEN_STATS if s.get("estimated"))
        tok_str = (
            f"prompt={sum_prompt}  completion={sum_comp}  total={sum_total}  "
            f"across {len(_LLM_TOKEN_STATS)} call(s)"
        )
        if n_est:
            tok_str += f"  ({n_est} estimated)"
        field("LLM tokens", tok_str)

    print(_c(SEPARATOR, "90"))


    # ── Offline artifacts (HTML report + content-addressed policy + run log) ──
    try:
        from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
        from report import generate_html_report  # type: ignore  # noqa: PLC0415
        from experiment_store import LocalExperimentStore  # type: ignore  # noqa: PLC0415
    except ImportError:
        import sys as _sys
        _bench_dir = Path(__file__).resolve().parent
        if str(_bench_dir) not in _sys.path:
            _sys.path.insert(0, str(_bench_dir))
        from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
        from report import generate_html_report  # noqa: PLC0415
        from experiment_store import LocalExperimentStore  # noqa: PLC0415

    try:
        policy_hash = module_semantic_hash(module)
        store = LocalExperimentStore(_REPO_ROOT / "experiments")
        store.save_policy(module, semantic_hash=policy_hash)
        artifact_dir = run_dir if run_dir is not None else (_REPO_ROOT / "bench" / "traces" / f"local_{args.item}")
        artifact_dir = Path(artifact_dir)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        report_path = generate_html_report(
            run_id=artifact_dir.name,
            item_id=args.item,
            source_evidence=evidence_text,
            policy_module=module,
            scenario_text=scenario_text,
            premise_expr=premise_expr,
            conclusion_expr=conclusion_expr,
            finding=result.finding,
            gold_answer=ground_truth,
            verdict_str=verdict_str,
            trace_dir=artifact_dir,
            extra={
                "formalize_mode": args.formalize_mode,
                "model": model_label,
                "policy_semantic_hash": policy_hash,
                "llm_call_count": len(_LLM_CALL_TIMINGS),
                "llm_time_seconds": round(sum(_LLM_CALL_TIMINGS), 3),
                **_RUN_LEAK_META,
            },
        )
        store.log_run(
            {
                "item_id": args.item,
                "run_id": artifact_dir.name,
                "policy_semantic_hash": policy_hash,
                "finding": result.finding.value,
                "verdict": verdict_str,
                "gold": ground_truth,
                "formalize_mode": args.formalize_mode,
                "model": model_label,
                "report_path": str(report_path),
                "trace_dir": str(artifact_dir),
                "llm_call_count": len(_LLM_CALL_TIMINGS),
                "llm_time_seconds": round(sum(_LLM_CALL_TIMINGS), 3),
                "llm_slowest_call_seconds": round(max(_LLM_CALL_TIMINGS), 3) if _LLM_CALL_TIMINGS else 0.0,
                "llm_prompt_tokens": sum(int(s["prompt_tokens"]) for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else 0,
                "llm_completion_tokens": sum(int(s["completion_tokens"]) for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else 0,
                "llm_total_tokens": sum(int(s["total_tokens"]) for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else 0,
                "llm_token_stats_estimated": any(s.get("estimated") for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else False,
                **_RUN_LEAK_META,
            }
        )
        field("Report", str(report_path))
        field("Policy hash", policy_hash)
        field("Experiment log", str(store.runs_path))
    except Exception as artifact_exc:  # pragma: no cover - best-effort artifacts
        warn(f"Failed to write offline artifacts: {artifact_exc}")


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
                raise BenchConfigError(f"sealed task contains forbidden field {path}.{key}")
            _strict_assert_public(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _strict_assert_public(child, f"{path}[{index}]")



def _deterministic_semantic_audit(
    question_text: str,
    conclusion_expr: Any,
    outcome_candidates: list[str] | None,
    module: Any,
) -> tuple[bool, str]:
    """Deterministic (non-LLM) support check for question→conclusion mapping.

    This is the function the Phase 2b hard gate calls. It is *not* the
    LLM ``question_semantic_audit`` / ``_QuestionSemanticAudit`` hop, and
    it is *not* the lexical-overlap diagnostic
    (``conclusion_relevant_to_question``).

    A mapping is deterministically supported iff:
      1. the conclusion names at least one symbol,
      2. every named symbol is a declared Phase-1 outcome sink
         (``outcome_candidates``), and
      3. every named symbol is actually asserted by at least one compiled
         rule in ``module``.

    Fail-closed: any exception, empty mapping, undeclared sink, or
    missing governing rule returns ``(False, reason)``. Reasons are
    prefixed ``deterministic_semantic_audit:`` so traces cannot be
    confused with LLM-audit output.

    ``question_text`` is part of the public call contract (callers pass
    the asked question for tracing) but is not a decision input —
    guessing the mapping from question tokens is the LLM audit's job.
    """
    _ = question_text  # call-contract only; not used in the decision
    try:
        try:
            sids = set(_collect_symbol_ids(conclusion_expr))
        except Exception:
            sids = set(_conclusion_symbol_ids(conclusion_expr))
        if not sids:
            return False, "deterministic_semantic_audit:no_symbol_in_conclusion"
        candidate_set = set(outcome_candidates or ())
        not_sinks = sorted(sid for sid in sids if sid not in candidate_set)
        if not_sinks:
            return False, (
                "deterministic_semantic_audit:not_declared_sink:"
                + ",".join(not_sinks)
            )
        ungoverned = sorted(
            sid for sid in sids
            if not _symbol_has_governing_rule(module, sid)
        )
        if ungoverned:
            return False, (
                "deterministic_semantic_audit:no_governing_rule:"
                + ",".join(ungoverned)
            )
        return True, (
            "deterministic_semantic_audit:pass:"
            + ",".join(sorted(sids))
        )
    except Exception as exc:
        return False, (
            f"deterministic_semantic_audit:error:{type(exc).__name__}:{exc}"
        )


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
            asserted = _collect_symbol_ids(consequent)
        except Exception:
            asserted = set(_conclusion_symbol_ids(consequent))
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
    source = doc_plain_text(document.get("contents") or [])
    scenario = strip_html(str(item.get("scenario") or ""))
    question = strip_html(str(item.get("question") or ""))
    if not source or not scenario or not question:
        raise BenchConfigError("item lacks a complete source document, scenario, or question")
    if len(source) > max_chars:
        raise BenchConfigError(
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
        raise BenchConfigError("--participant must contain exactly one '{input}' placeholder")
    with tempfile.TemporaryDirectory(prefix="conditionalqa-sealed-") as temp_dir:
        input_path = Path(temp_dir) / "task.json"
        input_path.write_text(json.dumps(task, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        try:
            argv = shlex.split(command.replace("{input}", str(input_path)))
        except ValueError as exc:
            raise BenchConfigError(f"invalid --participant command: {exc}") from exc
        if not argv:
            raise BenchConfigError("--participant command is empty")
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
    label = strip_html(str(raw or "")).strip().lower()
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
    parser.add_argument("--base", default=DEFAULT_BASE, help="ConditionalQA v1_0 directory")
    parser.add_argument("--split", choices=["dev", "train"], default="dev")
    parser.add_argument("--item", required=True, help="Item ID; never disclosed to the participant")
    parser.add_argument("--participant", help="Adapter command with one {input} placeholder")
    parser.add_argument("--emit-input", type=Path, help="Write sealed input JSON (may be combined with --participant)")
    parser.add_argument("--trace-dir", type=Path, help="Write public task, adapter stdout, and trace-safe outcome")
    parser.add_argument("--timeout-seconds", type=float, default=180.0)
    parser.add_argument("--max-chars", type=int, default=MAX_CHARS_DEFAULT)
    args = parser.parse_args()
    if args.timeout_seconds <= 0 or args.max_chars <= 0:
        raise BenchConfigError("--timeout-seconds and --max-chars must be positive")

    item = find_item(load_split(args.base, args.split), args.item)
    documents = load_docs(args.base)
    document = documents.get(item.get("url"))
    if not document:
        raise BenchConfigError("source document missing for selected item")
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


if __name__ == "__main__":
    try:
        # The maintained benchmark path is the PolicyProof runner above.  Its
        # question stage now uses full candidate context plus an independent
        # semantic-link audit; the sealed helper remains available for external
        # adapter experiments but is not a substitute for this runner.
        main()
    except EmitPending as exc:
        # Staged --work-dir: prompt pack written, waiting on a fill.
        print()
        print(str(exc))
        sys.exit(0)
    except BenchConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
    except BenchmarkLeakError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
