"""
bench/arc_bench.py
==================
ConditionalQA × PolicyProof — single-item terminal experiment runner.

PAPER-CONFORMANCE REVISION
-------------------------
The default CAR path preserves explicit Boolean conditions and relation direction.
Queries may use any declared Boolean fact/action, including input facts and constants.
The solver finding describes the accepted formal theory. Incomplete policy, scenario,
or question translation blocks a committed natural-language answer, even after a
conclusive solver result. Live semantic-audit failure is incomplete translation;
explicit offline skipping is distinct and visible.
Necessity discharge and conjunction sensitivity are optional advisory diagnostics,
not extra logical premises or verdict gates. See docs/paper_conformance_audit.md.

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
                            PolicyDSL (legacy opt-in)
         car_monolithic  — one LLM call on the whole evidence block, but asking
                            for self-contained CAR atoms (default; condition/action/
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

  --model NAME        sets GEMINI_MODEL / OLLAMA_MODEL / OPENAI_MODEL; in
                      offline bundle mode records the external model id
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
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N

  # Override model and timeout on top of .env:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N \\
      --model gemini-2.5-flash --llm-timeout 300

  # Train split:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item train-N \\
      --split train

  # Different answer branch for a multi-answer item:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N \\
      --answer-index 1

  # Honest full-document formalization (default):
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N \\
      --evidence-source document

  # `oracle-spans` is intentionally rejected by this revision.
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N \\
      --evidence-source document

Isolated frontier protocol (car_monolithic only — never one zip of three prompts)
---------------------------------------------------------------------------------
  # Wave 1: emit formalize_car pack ONLY (no scenario/question files in the zip)
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \\
      --emit-phase formalize_car --bundle-dir work/dev-N
  #   equivalent: --emit-bundle work/dev-N
  #   send ONLY work/dev-N_formalize_car.zip  →  fill formalize_car.json

  # Compose atoms → write isolated scenario + question packs with REAL vocab
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \\
      --advance-bundle work/dev-N
  #   two isolated sessions (no shared context):
  #     work/dev-N_scenario.zip  →  scenario.json
  #     work/dev-N_question.zip  →  question.json

  # Wave 3: parse + deterministic gates + SMT (no live LLM; llm_audit=skipped)
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \\
      --consume-bundle work/dev-N
  #   SATISFIABLE_BUT_NOT_ENTAILED stays DEFERRED (no closed-world).
  #   A definite "no" is the primary INVALID finding.

  # Query-guided refinement: preview CAR first, then commit the filled batch.
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \
      --apply-refine-car work/dev-N
  #   fill refine_scenario.json + refine_question.json
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \
      --apply-refine-all work/dev-N
  #   apply-refine-all archives the old generation and immediately emits any
  #   refinement packs justified by the fresh verifier round.

  # Evidence-validated scenario-grounding commit (after a filled dry-run review):
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \
      --apply-scenario-grounding work/dev-N
  #   commits reviewed explicit literals, archives the prior generation, then
  #   runs an ordinary verifier pass without automatically emitting new packs.

Install (Gemini path — no OpenAI, no CUDA):
  cd policyproof && pip install -e ".[gemini]"
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import shlex
import subprocess
import sys
import tempfile
import textwrap
import time
import uuid
from collections import Counter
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

from refinement_runtime import RefinementRuntime  # noqa: E402
from app.refinement.controller import RefinementStopped  # noqa: E402

_ACTIVE_REFINEMENT_RUNTIME: Any = None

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

# Per-item structured-CAR extraction quality metrics. Populated by
# _report_unsupported_atom_rate for car_monolithic/frontier paths and persisted
# in experiments/runs.jsonl so prompt variants can be compared without scraping
# terminal output.
_CAR_EXTRACTION_STATS: dict[str, int | float] = {}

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
        "  • PROCEDURE    — submit through a portal / file a form / send to / steps",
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
        "  • Procedural residue (form names, URLs, portal submission, filing steps)",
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
    """Initial scenario compiler: simple, explicit facts only."""
    group_lines: list[str] = []
    if has_groups:
        group_lines = [
            "For a declared group, instantiate only members/attributes explicitly described",
            "by the scenario. Omit groups the scenario does not describe.",
        ]
    return chr(10).join([
        "You compile SCENARIO facts into a premise over INPUT policy_vocabulary.",
        "Use only facts explicitly stated in the scenario; do not infer eligibility,",
        "permission, obligation, intent, causation, or an unstated opposite.",
        "Match stable real-world facts to declared symbols and combine multiple facts with AND.",
        "Keep who did what to whom, which event each date belongs to, and all negations distinct.",
        "A date for event A NEVER proves the same date for event B (e.g. an administrative",
        "decision date is not the date of alleged professional misconduct).",
        "Do not infer adoption placement from an adoption order, suspension from an appeal,",
        "or an active refusal from a merely pending payment. Preserve stated qualifiers.",
        "A negative explicit fact becomes not(ref(symbol)). Zero matched facts gives bool true.",
        "Do not assert may_*/must_*/must_not_* merely because the scenario requests an outcome.",
        "Clearly irrelevant narrative may be ignored. Put text in unsupported_fragments only",
        "when it appears policy-relevant but the supplied vocabulary cannot represent it faithfully.",
        *group_lines,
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
    """Initial question compiler with a small source-backed candidate set."""
    group_lines: list[str] = []
    if has_groups:
        group_lines = [
            "If the question itself quantifies over a declared group and no symbol expresses",
            "the claim, you may build forall/exists over the supplied group and attribute.",
        ]
    return chr(10).join([
        "You compile QUESTION into the proposition it asks about.",
        "First identify ALL requested answer components, independently of available targets.",
        "A question requesting both a Boolean decision and a procedure/explanation/value",
        "is not completely answered by its Boolean part. Classify the whole request as OTHER,",
        "matched=false, with a specific unsupported fragment; never silently drop a component.",
        "For a single Boolean request, identify its speech act before choosing a target.",
        "A yes/no question keeps its YES_NO kind even if no candidate matches; OTHER",
        "is for requests for a value, explanation or procedure, not for a difficult match.",
        "Review the actual candidates and their governing rules before rejecting a target.",
        "Active/passive wording and faithful paraphrases can express the same claim.",
        "Exact words are unnecessary; actor, object, modality and outcome restrictions",
        "still have to agree. A rule's quoted source is evidence to inspect, not a",
        "certificate of complete scope. Do not silently broaden a restricted outcome.",
        "Matching a target does not assert eligibility or satisfaction of its conditions.",
        "Choose ONE asked proposition from INPUT outcome_candidates (plus declared groups when applicable).",
        "outcome_candidates contains only source-backed rule outputs; do not search unrelated condition facts.",
        "For ordinary yes/no questions, never combine distinct outcome sinks with top-level OR or AND.",
        "If the wording genuinely appears to ask an explicit disjunction/conjunction of different outcomes,",
        "set matched=false and retain that ambiguity for question-local refinement instead of weakening or strengthening the query.",
        "For a modal action, INPUT outcome_modal_families gives the declared query symbol for",
        "permission / obligation / prohibition of that SAME action. It does not add a policy rule.",
        "Match meaning, actor, governed action/status, and speech act — not token overlap.",
        "Also match agent/actor, patient/recipient, beneficiary and governed object.",
        "Who nominates whom matters: agent A nominating B differs from B nominating A.",
        "A generic 'someone' is not automatically a particular applicant without a",
        "source-backed instantiation; if roles cannot be grounded, set matched=false.",
        "For permission use the family's permission symbol; obligation uses obligation;",
        "prohibition uses prohibition. For a factual question use the factual source candidate.",
        "The solver, not this stage, decides whether scenario facts satisfy a rule's conditions.",
        "Therefore applicant circumstances introduced by because/if/even-though/etc. usually",
        "belong in the scenario, not in the conclusion. But restrictions ON the requested",
        "outcome itself (amount, duration, paid/unpaid form, object/type, only/solely) must",
        "be preserved by the chosen proposition/rule.",
        "Never substitute a related actor's duty/permission for the actor asked about.",
        "Never answer a permission question with a ban literal or with absence of a duty.",
        "Never encode a permission question with a ban literal: for example,",
        "Can I camp after dark? means conclusion=ref(may_camp_after_dark),",
        "not a negation of must_not_camp_after_dark.",
        "May they refuse Z? targets may_refuse_Z. The absence of a duty to Z",
        "is NOT a sound encoding of it either; never substitute not(must_Z).",
        "ambiguities MUST be JSON objects, never strings; each has text, reason and",
        "blocking (boolean). If an ambiguity affects which action is asked, set",
        "matched=false and conclusion to the Boolean false protocol placeholder.",
        "If no candidate faithfully expresses the asked proposition, set matched=false and",
        'use {"op":"bool","bool_value":false} only as the protocol placeholder.',
        "Do not encode scenario facts here and do not invent symbols.",
        *group_lines,
        "Return only this JSON object, copying identity fields from INPUT:",
        '{"schema_version":"0.2","translator_id":"<copy>",',
        '"policy_model_id":"<copy>","policy_semantic_hash":"<copy>",',
        '"question_kind":"YES_NO_PERMISSION|YES_NO_OBLIGATION|YES_NO_FACT|OTHER",',
        '"matched":true,"conclusion":<Expr>,"ambiguities":[],',
        '"unsupported_fragments":[]}',
        render_expr_nodes_card(symbol_id_placeholder="<id from outcome_candidates or outcome_modal_families.query_symbols>",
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
# Set for --refine-bundle. The runner always executes the normal consume path
# as far as a typed claim permits, even when translation audits already imply
# the final answer must abstain. Solver evidence is then used to localize
# refinement: SAT countermodels -> suspect policy rules; UNSAT -> core policy
# rules. Only when the verifier yields no policy target do phase-2 translation
# diagnostics directly emit refine_scenario/refine_question packs.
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
    blob = json.dumps(_blob_for_leak_scan(payload, trace_label=trace_label), ensure_ascii=False).lower()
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


def _sha256_file(path: Path) -> str:
    """Return a stable SHA-256 for one on-disk artifact."""
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _car_contract_metadata() -> dict[str, str]:
    """Fingerprints that separate prompt/schema changes from model changes."""
    from app.llm.services import CAR_LIST_PROMPT, render_car_atom_list_json_schema  # noqa: PLC0415
    return {
        "car_prompt_sha256": _sha256_text(CAR_LIST_PROMPT),
        "car_schema_sha256": _sha256_text(render_car_atom_list_json_schema()),
    }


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
    if (_ACTIVE_REFINEMENT_RUNTIME is not None
            and Path(bundle_dir).resolve() == _ACTIVE_REFINEMENT_RUNTIME.bundle):
        _ACTIVE_REFINEMENT_RUNTIME.issue(phase, user_payload)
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


def _note_query_guided_refinement(
    *,
    refine_bundle: Any = None,
    apply_refine_car: Any = None,
    apply_refine_all: Any = None,
    apply_scenario_grounding: Any = None,
    apply_refine: Any = None,
) -> None:
    """Warn, but do not block, the optional query-guided refinement workflow.

    ``--refine-bundle`` is intentionally a strict superset of ``--consume-bundle``:
    it computes the ordinary verdict first and only then emits refinement packs
    derived from verifier/question signals.  That does not change the verdict of
    the current run.  Once a refinement is *applied*, however, later scores are
    adaptive to that benchmark item and must be reported separately from the
    leak-free one-pass score.
    """
    # Backward-compatible keyword for older tests/tools that still name the
    # pre-split application flag. It has the semantics of the final commit.
    if apply_refine and not apply_refine_all:
        apply_refine_all = apply_refine

    if refine_bundle:
        warn(
            "--refine-bundle runs the full --consume-bundle pipeline and then emits "
            "query-guided refinement prompts. The verdict printed in this run is the "
            "ordinary pre-refinement verdict; scores obtained after committed refinement are "
            "adaptive to this benchmark item and are not one-pass comparable."
        )
    if apply_refine_car:
        warn(
            "--apply-refine-car previews query-guided CAR feedback and emits fresh "
            "refine_scenario/refine_question rebuild packs. Live base JSONs are not "
            "committed yet; the eventual refined score is adaptive to this item."
        )
    if apply_refine_all:
        warn(
            "--apply-refine-all commits query-guided refinement feedback and immediately "
            "runs a fresh verifier/refinement round. Subsequent benchmark scores are "
            "adaptive to this item; report them separately from the one-pass score."
        )
    if apply_scenario_grounding:
        warn(
            "--apply-scenario-grounding commits only evidence-validated explicit scenario "
            "literals from the current grounding review, archives the prior generation, "
            "and immediately runs a fresh ordinary verifier pass. The refined score is "
            "adaptive to this item and must be reported separately from the one-pass score."
        )


def _resolve_frontier_bundle_args(
    args: argparse.Namespace,
) -> tuple[str | None, Path | None]:
    """Map CLI flags onto exactly one isolated-frontier bundle action."""
    emit_bundle = getattr(args, "emit_bundle", None)
    emit_phase = getattr(args, "emit_phase", None)
    bundle_dir = getattr(args, "bundle_dir", None)
    advance_bundle = getattr(args, "advance_bundle", None)
    consume_bundle = getattr(args, "consume_bundle", None)
    refine_bundle = getattr(args, "refine_bundle", None)
    apply_refine_car = getattr(args, "apply_refine_car", None)
    apply_refine_all = getattr(args, "apply_refine_all", None)
    apply_scenario_grounding = getattr(args, "apply_scenario_grounding", None)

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
    if apply_refine_car:
        actions.append(("apply_refine_car", Path(apply_refine_car)))
    if apply_refine_all:
        actions.append(("apply_refine_all", Path(apply_refine_all)))
    if apply_scenario_grounding:
        actions.append(("apply_scenario_grounding", Path(apply_scenario_grounding)))

    if len(actions) > 1:
        labels = [a[0] for a in actions]
        if labels == ["emit", "emit"] and actions[0][1].resolve() == actions[1][1].resolve():
            return "emit", actions[0][1]
        if labels == ["consume", "consume"] and actions[0][1].resolve() == actions[1][1].resolve():
            return "consume", actions[0][1]
        raise BenchConfigError(
            "ERROR: use only one of --emit-bundle / --emit-phase, --advance-bundle, "
            "--consume-bundle, --refine-bundle, --apply-refine-car, --apply-refine-all, "
            "--apply-scenario-grounding"
        )
    if not actions:
        return None, None
    return actions[0]


def prepare_consume_bundle(bundle_dir: Path, *, formalize_mode: str) -> dict[str, Any]:
    """Hard-gate consume: filled JSON, CAR prompt integrity, car_monolithic only.

    Scenario/question prompt-byte drift is checked semantically later, once the
    current composed module and Phase-2 payloads are available.
    """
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
    external_model: str | None = None,
    known_labels: dict[str, list[str]] | None = None,
) -> Path:
    """Wave 1: write formalize_car pack only. No scenario/question prompts."""
    from app.llm.services import CAR_LIST_PROMPT, render_car_atom_list_json_schema  # noqa: PLC0415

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
    from app.documents.normalization import normalize_text
    payload = {"text": normalize_text(evidence_text), "known_labels": known_labels or {"conditions": [], "actions": []}}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase="formalize_car",
        system_prompt=CAR_LIST_PROMPT + "\n\n" + render_car_atom_list_json_schema(),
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
        "car_contract": _car_contract_metadata(),
        "external_model": external_model,
        "external_model_recorded": bool(external_model),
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
            "- The prompt contains the exact live AtomListEnvelope JSON Schema; follow it exactly.\n"
            "- For comparable experiments, pass `--model <external-model-id>` when emitting the bundle; the manifest records it separately from prompt/schema hashes.\n"
            "- Atoms must be self-contained CAR atoms: condition/action/relation grounded in policy text. Do not emit symbol_id fields.\n"
            "- A prohibition ('must not', 'may not', 'cannot', 'is not allowed') is an ACTION atom with `modality=must_not` as a first-class sink. Do not drop it as procedure/unsupported and do not rewrite it as NOT may_*. Phase 2b cannot invent a ban symbol Wave 1 never emitted.\n"
            "- Reuse supplied known_labels for the same policy fact/action; labels do not assert facts.\n"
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


def _car_reply_source(bundle: Path | None, active_source: str) -> str:
    from app.documents.normalization import normalize_text
    if bundle is None or not (Path(bundle) / "formalize_car.prompt.txt").exists():
        return active_source
    _, payload = _split_phase_prompt_file(Path(bundle), "formalize_car")
    supplied = payload.get("text")
    if not isinstance(supplied, str) or normalize_text(supplied) != normalize_text(active_source):
        raise ValueError("saved CAR prompt source differs from the active policy")
    return supplied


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


def _parse_refinement_car_payload(raw: Any) -> Any:
    """A submitted CAR repair must validate whole; compatibility salvage is unsafe.

    Coercing a malformed supported record into unsupported can lose a governing
    condition or restriction while retaining its grants. Keep legacy first-pass
    parsing separate from acceptance of a newly submitted policy refinement.
    """
    from app.llm.schemas import AtomListEnvelope
    from pydantic import ValidationError

    try:
        return AtomListEnvelope.model_validate(raw)
    except ValidationError as exc:
        details = "; ".join(
            ".".join(map(str, error["loc"])) + ": " + error["msg"]
            for error in exc.errors()
        )
        raise BenchConfigError(
            "refine_car.json failed raw CAR schema validation; no compatibility "
            "coercion or partial atom salvage is allowed for policy repairs. " + details
        ) from exc


def _report_unsupported_atom_rate(atom_list: Any) -> tuple[int, int, float]:
    """Print, persist, and return the CAR extraction unsupported rate."""
    atoms = list(getattr(atom_list, "atoms", ()) or ())
    total = len(atoms)
    unsupported = sum(1 for atom in atoms if getattr(atom, "unsupported", None) is not None)
    rate = (unsupported / total) if total else 0.0
    _CAR_EXTRACTION_STATS.clear()
    _CAR_EXTRACTION_STATS.update({
        "car_atom_count": total,
        "car_unsupported_atom_count": unsupported,
        "car_unsupported_atom_rate": rate,
    })
    field("Unsupported CAR atoms", f"{unsupported}/{total} ({rate:.1%})")
    return unsupported, total, rate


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
    source_text = None
    try:
        source_text = norm_doc.span_map()[span_id].text
    except Exception:
        source_text = None
    composed = compose_envelope_from_atoms(
        atoms,
        scope_definitions=[d.model_dump(exclude_none=True) for d in atom_list.scope_definitions],
        proposal_id=proposal_id,
        document_id=document_id,
        span_id=span_id,
        proposer_id="arc_bench",
        source_text=source_text,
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
    car_preflight: str = "report",
) -> Path:
    """Wave 2: preflight CAR, compose, then emit isolated Phase 2 packs."""
    from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
    from app.llm.services import (  # noqa: PLC0415
        apply_initial_car_safeguards, policy_vocabulary,
        retain_quantitative_coverage_gaps,
    )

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
    source_span = norm_doc.span_map().get(span_id)
    source_text = getattr(source_span, "text", "")
    from app.llm.source_alignment import align_car_source
    atom_list, alignment = align_car_source(
        atom_list, supplied_source=_car_reply_source(bundle_dir, source_text),
        canonical_source=source_text,
    )
    (bundle_dir / "car_source_alignment.json").write_text(
        json.dumps(alignment, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if car_preflight not in {"off", "report", "strict"}:
        raise BenchConfigError("invalid CAR preflight mode")
    if car_preflight != "off":
        from app.llm.frontend_review import audit_car
        if car_preflight == "strict":
            from app.llm.schemas import AtomListEnvelope
            AtomListEnvelope.model_validate(raw)
        review = audit_car(source_text, [a.model_dump(exclude_none=True) for a in atom_list.atoms],
                           scope_definitions=[d.model_dump(exclude_none=True) for d in atom_list.scope_definitions])
        (bundle_dir / "car_preflight.json").write_text(
            json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        field("CAR citation preflight", f"{review['citation_errors']} citation error(s); "
              "scope/meaning still require source review")
        if car_preflight == "strict" and review["citation_errors"]:
            raise BenchConfigError("CAR citation preflight failed; inspect car_preflight.json "
                                   "and repair source coverage before Phase 2")
    atom_list, quantitative_gaps = retain_quantitative_coverage_gaps(
        atom_list, source_text
    )
    atom_list, safeguard_diagnostics = apply_initial_car_safeguards(
        atom_list, source_text
    )
    _report_unsupported_atom_rate(atom_list)
    _CAR_EXTRACTION_STATS["car_quantitative_gap_count"] = len(quantitative_gaps)
    _CAR_EXTRACTION_STATS["car_safeguard_gap_count"] = len(safeguard_diagnostics)
    if quantitative_gaps:
        warn(
            f"Retained {len(quantitative_gaps)} omitted quantitative source unit(s) "
            "as unsupported diagnostics before composition."
        )
    if safeguard_diagnostics:
        warn(
            f"CAR safeguards retained/downgraded {len(safeguard_diagnostics)} source "
            "unit(s) as unsupported diagnostics before composition."
        )
    stored_pid = str(manifest.get("proposal_id") or proposal_id)
    envelope, module = _compose_module_from_atoms(
        atom_list,
        proposal_id=stored_pid,
        document_id=document_id,
        span_id=span_id,
        norm_doc=norm_doc,
    )
    _ = envelope
    outcome_candidates = infer_initial_outcome_symbols(module)
    if not outcome_candidates:
        raise BenchConfigError(
            "ERROR: composed module has no outcome sink symbols. "
            "The question pack cannot be built. Re-fill formalize_car.json "
            "so at least one atom names a governed action."
        )
    vocab = policy_vocabulary(module)
    scenario_vocab = initial_scenario_vocabulary(module, vocab)
    question_vocab = initial_question_vocabulary(vocab, outcome_candidates)
    modal_families = initial_modal_families(module, outcome_candidates)
    policy_hash = module_semantic_hash(module)
    translator_id = "arc_bench_t0"
    rules_ctx = outcome_candidate_context(module, outcome_candidates)

    scenario_payload = {
        "translator_id": translator_id,
        "policy_model_id": module.module_id,
        "policy_semantic_hash": policy_hash,
        "scenario": scenario_text,
        "policy_vocabulary": scenario_vocab,
    }
    question_payload = {
        "translator_id": translator_id,
        "policy_model_id": module.module_id,
        "policy_semantic_hash": policy_hash,
        "question": question_text,
        "outcome_candidates": outcome_candidates,
        "outcome_modal_families": modal_families,
        "outcome_candidate_rules": rules_ctx,
        "policy_vocabulary": question_vocab,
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
    manifest["initial_translation"] = {
        "strategy": "progressive_source_backed",
        "scenario_symbol_count": len(scenario_vocab.get("symbols", [])),
        "question_candidate_count": len(outcome_candidates),
        "question_modal_family_count": len(modal_families),
        "question_symbol_count": len(question_vocab.get("symbols", [])),
    }
    manifest["car_extraction"] = {
        **_CAR_EXTRACTION_STATS,
        "policy_unsupported_fragment_count": len(getattr(envelope, "unsupported_fragments", ()) or ()),
    }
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
            "- Open `question.prompt.txt` — system prompt + INPUT (translator_id, policy_model_id, policy_semantic_hash, question, outcome_candidates, outcome_modal_families, outcome_candidate_rules, policy_vocabulary).\n"
            "- Write **JSON only** (no markdown fences) into `question.json`.\n"
            "- Copy identity fields from INPUT.\n"
            "- Expected shape: `{\"question_kind\": ..., \"matched\": bool, \"conclusion\": Expr, \"ambiguities\": [], \"unsupported_fragments\": []}` (+ identity).\n"
            "- If no declared candidate is about the asked action or status, set `matched=false` and conclusion to `bool false` placeholder — harness abstains. Match is same *claim* (action AND speech act), not whether a YES would affirm the ASSERT's polarity.\n"
            "- A topical neighbor (same subject, different asserted action/status) is not a match; do not take the closest sink. A more general/specific name of the same asserted claim still matches.\n"
            "- Claim-restricting qualifiers (time bound, rate/amount, unpaid vs paid, only/solely, legal form, means/eligibility) ARE the asked claim: if the sink's symbol/ASSERT/WHEN omits them, unmatched. Who the applicant is, and \"in this case\", stay scenario conditions.\n"
            "- Do not invert speech acts: proving must_X is not a yes to \"is X not required?\"; proving must_Z is not a yes to \"may they refuse Z?\"; proving must_two_Y is not a yes to \"is only one Y OK?\". When uncertain, unmatched.\n"
            "- Permission vs ban: \"Can I / May I X?\" is YES_NO_PERMISSION and asks `may_X`. Use the permission query symbol from `outcome_modal_families` for that SAME source-backed action when present. The exclusion axiom (must_not_X excludes may_X) can then make a fired ban answer NO. Never use a ban literal for a permission question -- neither bare `ref(must_not_X)` nor `not(ref(must_not_X))` -- and never `not(ref(may_*))`.\n"
            "- Never invent symbol_id, never use `bool true`, never put scenario facts in conclusion. A ref must be either a direct outcome_candidate or a query symbol listed in outcome_modal_families for that same action.\n"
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
        if phase in {"scenario", "question"}:
            warn(
                f"{path.name} differs from the manifest hash. This is not by itself "
                "proof that the filled JSON is stale: Phase-2 prompts may change when "
                "prompt wording or non-load-bearing policy vocabulary changes. Consume "
                "will validate the saved fill against the current semantic phase input."
            )
            return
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
            if _CONSUME_BUNDLE_MODE and trace_label in {"scenario", "question"}:
                content = _assert_phase2_fill_compatible(
                    Path(work_dir),
                    phase=trace_label,
                    current_payload=user_payload,
                    response_content=content,
                )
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
                # A sustained provider rate limit can outlive the short retry
                # budget used for generic transient failures. A rate limit is
                # qualitatively different from a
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


def _normalize_question_ambiguity_shape(raw: dict[str, Any]) -> dict[str, Any]:
    """Preserve legacy text ambiguities without manufacturing a question match.

    A bare string has no schema-validated blocking/scope information. Convert
    it into a *blocking* diagnostic and explicitly unmatch the candidate; an
    offline replay must not need an additional LLM repair file merely to
    report this loss of certainty. Unknown types remain schema errors.
    """
    if not isinstance(raw, dict) or not isinstance(raw.get("ambiguities"), list):
        return raw
    old = raw["ambiguities"]
    if not any(isinstance(item, str) for item in old):
        return raw
    result = dict(raw)
    result["ambiguities"] = [
        {"text": item, "reason": "legacy unstructured ambiguity", "blocking": True}
        if isinstance(item, str) else item for item in old
    ]
    result["matched"] = False
    result["conclusion"] = {"op": "bool", "bool_value": False}
    fragments = list(result.get("unsupported_fragments") or [])
    fragments.append({
        "text": " | ".join(item for item in old if isinstance(item, str))[:2000],
        "reason": "question ambiguity schema normalized; original match discarded",
    })
    result["unsupported_fragments"] = fragments
    return result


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
        raw_dict = _normalize_question_ambiguity_shape(raw_dict)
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


# A permission question asks whether X is permitted -- the proposition may_X.
# Detection is only used to *reject* ban-shaped conclusions (must_not_X, bare or
# negated), never to rewrite them, so an over-match costs at most an abstain,
# while an under-match lets a bare ban be proved and reported as a "yes" to
# "can I X?".  It therefore errs wide: a modal ANYWHERE in the question counts
# ("Under what circumstances can I ...", "Which items may be claimed?"), plus the
# "allowed / permitted / entitled ..." family.  The month "May 2019" is skipped.
_PERMISSION_QUESTION_RE = re.compile(
    r"\b(?:can|could|may|might)\b(?!\s+\d)"
    r"|\b(?:am|is|are)\s+(?:i|we|you|he|she|they|it|[\w'-]+(?:\s+[\w'-]+){0,3}?)\s+"
    r"(?:allowed|permitted|entitled|able|eligible|authori[sz]ed|free)\b"
    r"|\b(?:is|would|will)\s+it\s+(?:be\s+)?(?:ok(?:ay)?|allowed|permitted|legal|lawful|acceptable|possible)\b"
    r"|\bdo(?:es)?\s+(?:i|we|you|he|she|they|[\w'-]+)\s+have\s+(?:the\s+right|a\s+right|permission)\b",
    re.IGNORECASE,
)


def _question_is_permission(question_text: str) -> bool:
    """True iff the question asks whether something is permitted (may_X)."""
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


def _permission_framed(question_text: str, question_kind: str = "") -> bool:
    """True when the question asks for permission (or permission to refuse)."""
    return (
        str(question_kind or "").upper() == "YES_NO_PERMISSION"
        or _question_is_permission(question_text)
        or _question_is_refusal(question_text)
    )


def _ban_symbol_ids(expr: Any) -> set[str]:
    """Every must_not_* symbol referenced anywhere in ``expr``, at any polarity.

    Accepts a dict or an Expr model.  Deliberately self-contained and NOT
    exception-swallowing: this backs a guard that rejects a wrong-speech-act
    conclusion, so a traversal error must surface (the deterministic audit then
    fails closed) rather than quietly report "no bans" and let the ban through.
    """
    found: set[str] = set()

    def child(node: Any, name: str) -> Any:
        return node.get(name) if isinstance(node, dict) else getattr(node, name, None)

    def walk(node: Any) -> None:
        if node is None:
            return
        sid = child(node, "symbol_id")
        if sid and _sid_is_must_not(str(sid)):
            found.add(str(sid))
        for name in ("arg", "left", "right", "antecedent", "consequent", "body"):
            walk(child(node, name))
        for sub in child(node, "args") or ():
            walk(sub)

    walk(expr)
    return found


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
    a conclusion Expr. Initial question translation must resolve ONE queried
    proposition: none selected -> matched=false + bool false (abstain sentinel);
    one -> ref or not(ref); several distinct selections -> matched=false + bool
    false so a question-local refinement can resolve the ambiguity. Combining
    distinct sinks with OR would answer a weaker question than any one selected
    sink and can create false VALID/"yes" results.

    Polarity: a dict item with polarity="negative" compiles to not(ref(id)).
    A bare string stays a positive ref, so historical fills keep working.
    Selections not present in `outcome_candidates` are dropped (never
    invented) and returned as `dropped` for the caller to report.

    Permission vs ban: "can I X?" asks for the proposition may_X. A ban
    literal about X -- bare ref(must_not_X) or not(ref(must_not_X)) -- is a
    different proposition ("X is prohibited" / "no ban applies"; nothing
    derives permission from the absence of a ban), so on a permission- or
    refusal-framed question it is REJECTED (fail closed to abstain), never
    rewritten. Composition declares may_X for every action (modal closure), so
    the right symbol is always selectable; if the policy only bans X, the
    exclusion axiom must_not_X -> not may_X still lets a fired ban answer NO.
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
        if _sid_is_must_not(sid) and _permission_framed(question_text, question_kind):
            stem = sid[len("must_not_"):]
            hint = f"; select may_{stem}" if f"may_{stem}" in allowed else ""
            rejected.append(
                f"{sid}{_CONCLUSION_REJECT_MARK}a ban literal ({'negated' if pol == 'negative' else 'bare'}) "
                f"cannot express a permission/refusal question{hint}"
            )
            continue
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
            and (_question_is_refusal(question_text)
                 or _question_is_permission(question_text)
                 or str(question_kind or "").upper() == "YES_NO_PERMISSION")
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
    # Multiple distinct outcome propositions are not interchangeable paths to
    # one proposition.  OR-ing them weakens the query (proving Y would answer
    # a question about X); AND-ing them would strengthen it.  Preserve the
    # initial artifact as ambiguous and let refine_question resolve the target.
    selected_ids = ", ".join(sorted({s for s, _p in seen}))
    return (
        {"op": "bool", "bool_value": False},
        False,
        dropped + [
            f"(selection){_CONCLUSION_REJECT_MARK}multiple distinct outcome candidates "
            f"selected ({selected_ids}); resolve one queried proposition in question refinement"
        ],
    )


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
    _compile_conclusion_atoms builds a single ref / not(ref), or the
    bool-false abstention sentinel when none/multiple distinct sinks are selected;
    it rejects (abstains on) a
    ban literal chosen for a permission question rather than rewriting it.
    Includes the same synthetic camping MATCH as build_question_prompt so
    the atom shortcut does not silently drop that calibration (the shortcut
    is currently off; isolated frontier packs use the Expr prompt).
    Only used when this item's policy_vocabulary has no groups;
    build_question_prompt is still used, for every provider, whenever it does.
    """
    return "\n".join([
        "You are a question compiler.",
        "Select an outcome candidate when its rule ASSERTS the asked claim —",
        "preserving the question's speech act (permission vs ban vs",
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
        "Select AT MOST ONE distinct outcome proposition. Multiple selections are ambiguous and",
        "are deterministically converted to matched=false for question-local refinement; they are never ORed.",
        "Never invent a symbol.",
        "Each matched_outcome_candidates item is a symbol_id string (positive",
        "ref) or {\"symbol_id\": \"<id>\", \"polarity\": \"positive\"|\"negative\"}.",
        "\"Can I / May I / Am I allowed to X?\" is YES_NO_PERMISSION and asks the",
        "proposition may_X: select the string may_X (every action is declared with",
        "all three modalities; a fired ban answers NO through the exclusion axiom).",
        "Never select a ban literal for a permission question -- not the bare string",
        "must_not_X (asserts the ban) and not {\"symbol_id\": \"must_not_X\",",
        "\"polarity\": \"negative\"} (\"no ban applies\" is not \"permitted\"); the",
        "compiler rejects both. A ban of a different action is not a match. Never select",
        "polarity=negative on a may_* symbol. polarity=negative on a must_*",
        "(not a must_not_*) symbol is allowed ONLY when the question itself asks",
        "whether the obligation holds or not (\"is X required?\", \"is X still",
        "mandatory?\") -- there {must_X, polarity=negative} is the direct",
        "encoding of the asked proposition. It is NOT allowed as a stand-in for",
        "a permission/refusal question: \"not obligated to X\" and \"permitted to",
        "refuse X\" are different propositions here, and no axiom connects them",
        "(must_X -> may_X is deliberately not assumed).",
        "Match YES means \"this sink is about the asked action and modality\".",
        "Do not invert via a different speech act:",
        "  \"Is X not required?\" — do not select must_X as a positive ref;",
        "    encode {must_X, polarity=negative} only if the rule names the",
        "    exemption condition, else select none.",
        "  \"May they refuse Z?\" — do not select must_Z as a positive ref, and",
        "    do not select {must_Z, polarity=negative} either (that encodes",
        "    \"not obligated\", not \"permitted to refuse\"). Select may_refuse_Z",
        "    only if that exact sink exists; else select none.",
        "  \"Is only one Y OK?\" — do not select must_two_Y as a positive ref.",
        "Synthetic (not from any real policy -- modality, not a template):",
        '  QUESTION: "Can I camp on the ridge after dark?"',
        "  outcome_candidates includes may_camp_after_dark and",
        "    must_not_camp_after_dark; the only rule is",
        "    WHEN after_dark ASSERT must_not_camp_after_dark",
        "  MATCH: the asked action is camping after dark, the asked modality is",
        '  permission. Select "may_camp_after_dark".',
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
    attribute_label) shape. Anything else -- e.g. an invented multi-role
    object {"roles": ["operator", "reviewer"], "quantifier": "both"} -- is
    NOT a group we can safely repair: there's no reliable mapping from a
    role LIST plus a quantifier keyword to the single role_label/
    attribute_label pair the schema wants, so guessing one risks
    fabricating content, not just reformatting it."""
    return (
        isinstance(group, dict)
        and isinstance(group.get("role_label"), str) and bool(group["role_label"].strip())
        and isinstance(group.get("attribute_label"), str) and bool(group["attribute_label"].strip())
    )


# Live CAR condition/action normalization is in app.llm.services.
# Do not duplicate its actor-aware coercion here.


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


def _coerce_atom_dict(raw: Any) -> dict[str, Any]:
    from app.llm.services import _coerce_single_atom_dict
    return _coerce_single_atom_dict(raw)


def _coerce_atom_list_envelope(raw: Any) -> Any:
    from app.llm.services import coerce_atom_list_envelope
    return coerce_atom_list_envelope(raw)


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
    if coerced.get("scope_definitions") or any(
        isinstance(a, dict) and a.get("scope_refs") for a in coerced["atoms"]
    ):
        raise ValueError("source-bound condition scopes cannot be partially salvaged")
    kept: list[Any] = []
    failed = 0
    for item in coerced["atoms"]:
        try:
            kept.append(atom_schema.model_validate(item))
        except validation_error as exc:
            failed += 1
            kept.append(atom_schema.model_validate({
                "kind": "procedure", "unsupported": {
                    "text": json.dumps(item, ensure_ascii=False, default=str)[:2000],
                    "reason": ("CAR validation failed: " + str(exc))[:500],
                },
            }))
    return kept, failed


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

    The initial pipeline now constructs a small candidate set structurally from
    source-backed rule consequents. A separate compact modal-family map exposes
    declared siblings for the same action without duplicating them here. This
    helper still performs no question-dependent pruning. In particular,
    it never ranks or truncates candidates using question tokens, because that
    would hide a semantic retrieval decision inside the benchmark harness.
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
_QUESTION_TOKEN_ALIASES: dict[str, frozenset[str]] = {}

# Keep default lexical diagnostics deliberately domain-agnostic. Semantic
# synonym resolution belongs to the LLM translation/audit stages; a hand-built
# benchmark vocabulary here can silently turn development examples into runtime
# behavior.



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


_UNSUPPORTED_OVERLAP_GENERIC_TOKENS = frozenset({
    # Generic administrative/topic nouns are too weak on their own to establish
    # semantic relevance. Keep this list domain-agnostic.
    "person", "people", "applicant", "applicants",
    "form", "forms", "application", "applications",
    "claim", "claims", "request", "requests",
})


def _expand_overlap_aliases(tokens: set[str]) -> set[str]:
    expanded = set(tokens)
    for token in list(tokens):
        expanded.update(_QUESTION_TOKEN_ALIASES.get(token, frozenset()))
    return expanded


def _deontic_action_anchor(symbol_id: str, display_name: str | None = None) -> str | None:
    """Return the governed-action head for a deontic symbol when recoverable.

    This intentionally preserves common verbs such as ``get`` that the broader
    label tokenizer drops as stopwords.  For ``may_submit_request`` the
    anchor is ``submit``; for ``must_not_disclose_records`` it is ``disclose``.
    Non-deontic symbols return ``None`` because their first token is not
    necessarily an action head.
    """
    sid = (symbol_id or "").lower()
    if sid.startswith("must_not_"):
        raw = sid[len("must_not_"):]
    elif sid.startswith("must_"):
        raw = sid[len("must_"):]
    elif sid.startswith("may_"):
        raw = sid[len("may_"):]
    else:
        return None

    words = re.findall(r"[a-z0-9]+", raw.replace("_", " "))
    if not words and display_name:
        words = re.findall(r"[a-z0-9]+", display_name.lower())
        while words and words[0] in {"may", "must", "not", "can", "shall", "should"}:
            words.pop(0)
    return words[0] if words else None


def _unsupported_fragments_overlapping_symbol_ids(
    fragments: Any,
    symbol_ids: Any,
    *,
    name_map: dict[str, str] | None = None,
) -> list[str]:
    """Return unsupported texts strongly overlapping declared symbol meanings.

    This is the common lexical kernel used for both policy-query relevance and
    verifier-localized scenario relevance. It never decides semantic truth; it
    only identifies fragments worth treating as load-bearing/refinement input.
    """
    name_map = name_map or {}
    targets: list[tuple[set[str], set[str], str | None]] = []
    for sid_value in symbol_ids or ():
        sid = str(sid_value or "")
        base = set(_symbol_tokens(sid, name_map.get(sid)))
        if base:
            targets.append((
                base,
                _expand_overlap_aliases(base),
                _deontic_action_anchor(sid, name_map.get(sid)),
            ))
    if not targets:
        return []

    matches: list[str] = []
    for fragment in fragments or ():
        if isinstance(fragment, dict):
            text_value = fragment.get("text", "")
        else:
            text_value = getattr(fragment, "text", "")
        text_value = str(text_value or "").strip()
        if not text_value:
            continue
        fragment_base = set(_label_tokens(text_value))
        fragment_expanded = _expand_overlap_aliases(fragment_base)
        fragment_words = set(re.findall(r"[a-z0-9]+", text_value.lower()))

        for target_base, _target_expanded, action_anchor in targets:
            fragment_vocab = fragment_expanded | fragment_words
            matched_concepts = {
                token
                for token in target_base
                if _expand_overlap_aliases({token}) & fragment_vocab
            }
            distinctive_concepts = {
                token
                for token in matched_concepts
                if token not in _UNSUPPORTED_OVERLAP_GENERIC_TOKENS
                and len(token) > 1
            }

            anchor_match = False
            if action_anchor:
                anchor_match = bool(
                    _expand_overlap_aliases({action_anchor}) & fragment_vocab
                )
            informative_other = set(distinctive_concepts)
            informative_other.discard(action_anchor or "")
            action_plus_object = anchor_match and len(informative_other) >= 1
            multi_distinctive = len(distinctive_concepts) >= 2
            full_target = len(target_base) >= 2 and matched_concepts >= target_base
            strong_match = (
                (action_plus_object or full_target)
                if action_anchor
                else (multi_distinctive or full_target)
            )
            if strong_match:
                matches.append(text_value)
                break
    return matches


_HARD_POLICY_CUE_RE = re.compile(
    r"\b(?:must(?:\s+not)?|may(?:\s+not)?|can(?:not|'t)?|cannot|"
    r"required|requirement|required\s+to|need\s+to|needs\s+to|"
    r"have\s+to|has\s+to|only\s+if|unless|except(?:ion)?|"
    r"eligible|eligibility|entitled|allowed|prohibited|forbidden|"
    r"right\s+to)\b",
    re.I,
)

def unsupported_fragments_overlapping_query(
    fragments: Any,
    question_text: str,
    conclusion_expr: Any,
    *,
    name_map: dict[str, str] | None = None,
    overlap_mode: str = "lexical",
    policy_text: str = "",
) -> list[str]:
    """Collect lexical candidates, independently of free-form CAR reasons.

    Candidate collection does not certify materiality. Ordinary release uses
    the separate source-bound classification after this inventory is recorded.
    The experimental ``defeater`` ablation retains its existing behavior.
    """
    _ = question_text
    matches = _unsupported_fragments_overlapping_symbol_ids(
        fragments, _conclusion_symbol_ids(conclusion_expr), name_map=name_map,
    )
    if overlap_mode == "lexical":
        return matches
    if overlap_mode == "defeater":
        return _policy_overlap_defeater_filter(matches, policy_text)
    raise ValueError(f"unknown policy-overlap mode: {overlap_mode!r}")


def _policy_materiality_source_context(
    policy_text: str, fragment_text: str, *, radius: int = 420,
) -> str:
    """Return a bounded exact source window around one unsupported fragment.

    The materiality reviewer needs enough neighboring source wording to tell
    whether a lexical overlap concerns the queried action or merely another
    stage/object with the same topic noun.  This helper is diagnostic only and
    never changes policy semantics.
    """
    source = str(policy_text or "")
    fragment = str(fragment_text or "").strip()
    if not source or not fragment:
        return fragment
    idx = source.find(fragment)
    if idx < 0:
        return fragment
    start = max(0, idx - radius)
    end = min(len(source), idx + len(fragment) + radius)
    return source[start:end].strip()


def policy_materiality_review_candidates(
    fragments: Any,
    overlapping_texts: Any,
    *,
    policy_text: str,
    query_proposition: str,
    conclusion_expr: Any,
) -> list[dict[str, Any]]:
    """Build the exact unsupported-fragment frontier for query materiality review.

    Only fragments already selected by the existing fail-closed overlap gate are
    eligible.  Duplicate text is collapsed.  The reviewer receives the resolved
    proposition, never the benchmark gold answer or desired verdict.
    """
    wanted = {str(x or "").strip() for x in (overlapping_texts or ()) if str(x or "").strip()}
    if not wanted:
        return []
    by_text: dict[str, dict[str, Any]] = {}
    for fragment in fragments or ():
        if isinstance(fragment, dict):
            text_value = str(fragment.get("text", "") or "").strip()
            reason = str(fragment.get("reason", "") or "").strip()
        else:
            text_value = str(getattr(fragment, "text", "") or "").strip()
            reason = str(getattr(fragment, "reason", "") or "").strip()
        if not text_value or text_value not in wanted or text_value in by_text:
            continue
        by_text[text_value] = {
            "candidate_id": "pm-" + _sha256_text(text_value)[:16],
            "fragment_text": text_value,
            "fragment_reason": reason,
            "source_context": _policy_materiality_source_context(policy_text, text_value),
            "query_proposition": str(query_proposition or ""),
            "query_symbol_ids": sorted(_conclusion_symbol_ids(conclusion_expr)),
        }
    return list(by_text.values())


def build_refine_policy_materiality_prompt() -> str:
    return """You review whether retained UNSUPPORTED policy source text is material to one already-resolved query proposition.

This is a query-local source-faithfulness review, not an answer-generation task. You are not given the benchmark gold answer or desired verdict. The current solver result must not influence your classification. INPUT.candidates were selected mechanically because their unsupported source text has strong lexical overlap with the resolved proposition and therefore currently triggers a fail-closed answer gate.

For every candidate classify relation as exactly one of:
  - affects_query: the fragment governs, restricts, enables, prohibits, qualifies, excepts, or supplies a necessary condition for the same queried action/outcome, so omitting it could change the query answer.
  - unrelated: despite lexical/topic overlap, the fragment clearly governs a different action, object, actor, procedural stage, document/certificate, timing event, or other outcome and cannot change the queried proposition.
  - representable_missing_rule: the fragment is material to the query and contains policy content that should be representable in the CAR schema but was retained unsupported; it should be routed to targeted CAR repair rather than ignored.
  - uncertain: the source does not justify a safe materiality decision.

Be fail-closed. Shared nouns such as registration, application, payment, claim, account, or permit do not establish materiality by themselves. Conversely, do not call a restriction unrelated merely because its wording differs from the query. Preserve actor, object, modality, threshold, date/duration, exception, eligibility, and procedural-stage distinctions.

For affects_query, unrelated, or representable_missing_rule, evidence MUST be copied exactly from INPUT candidate.source_context (normally the unsupported fragment itself or a neighboring sentence). For uncertain, evidence may be empty.

Return JSON only with this exact shape:
{"schema_version":"0.1","decisions":[{"candidate_id":"<copy>","relation":"affects_query|unrelated|representable_missing_rule|uncertain","evidence":"<exact source substring or empty>","reason":"<brief source-based explanation>"}]}

Requirements:
- Return exactly one decision for every INPUT candidate and no extras.
- Copy candidate_id exactly.
- Judge materiality only to candidate.query_proposition.
- unrelated is query-local only: it never means the source fragment should be deleted from the policy.
- representable_missing_rule remains fail-closed and is a repair-routing signal, not permission to ignore the source.
- Never use or infer a benchmark answer; none is supplied.
"""


def write_refine_policy_materiality_bundle(
    bundle_dir: Path,
    *,
    candidates: list[dict[str, Any]],
    proposal_id: str,
) -> dict[str, Any]:
    """Write one isolated query-local unsupported-policy materiality review."""
    if not candidates:
        raise BenchConfigError("ERROR: policy-materiality pack requested with no candidates")
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase=POLICY_MATERIALITY_PHASE,
        system_prompt=build_refine_policy_materiality_prompt(),
        user_payload={
            "proposal_id": proposal_id,
            "candidates": candidates,
        },
        previous_prompt_sha256=(prev_phases.get(POLICY_MATERIALITY_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, POLICY_MATERIALITY_PHASE: pack}
    _save_manifest(bundle_dir, manifest)
    return pack


def _validate_policy_materiality_review(
    payload: Any,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate one materiality review against the exact current fragment set.

    Evidence mistakes are downgraded to ``uncertain``. Candidate-set mismatch is
    a hard freshness error.
    """
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        raise BenchConfigError(
            "ERROR: refine_policy_materiality.json must have schema_version='0.1'."
        )
    raw = payload.get("decisions")
    if not isinstance(raw, list):
        raise BenchConfigError(
            "ERROR: refine_policy_materiality.json must contain a decisions array."
        )
    by_id = {str(c.get("candidate_id") or ""): c for c in candidates}
    expected = set(by_id)
    if len(expected) != len(candidates):
        raise BenchConfigError("ERROR: duplicate internal policy-materiality candidate ids.")
    allowed = {"affects_query", "unrelated", "representable_missing_rule", "uncertain"}
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BenchConfigError(
                f"ERROR: policy-materiality decision #{index + 1} must be an object."
            )
        cid = str(item.get("candidate_id") or "")
        if cid not in expected:
            raise BenchConfigError(f"ERROR: stale/unknown policy-materiality candidate_id {cid!r}.")
        if cid in seen:
            raise BenchConfigError(f"ERROR: duplicate policy-materiality decision for {cid!r}.")
        seen.add(cid)
        relation = str(item.get("relation") or "")
        if relation not in allowed:
            raise BenchConfigError(f"ERROR: invalid policy-materiality relation {relation!r} for {cid}.")
        evidence = str(item.get("evidence") or "").strip()
        candidate = by_id[cid]
        context = str(candidate.get("source_context") or "")
        warning = ""
        if relation != "uncertain":
            if not evidence:
                warning = f"{relation} requires exact source evidence"
            elif evidence not in context:
                warning = f"{relation} evidence is not an exact substring of source context"
        if warning:
            relation = "uncertain"
        out.append({
            "candidate_id": cid,
            "fragment_text": str(candidate.get("fragment_text") or ""),
            "relation": relation,
            "evidence": evidence,
            "reason": str(item.get("reason") or "").strip(),
            "validation_warning": warning,
        })
    missing = sorted(expected - seen)
    if missing:
        raise BenchConfigError(
            "ERROR: policy-materiality review omitted candidate(s): " + ", ".join(missing)
        )
    return out


def build_policy_materiality_preview(
    overlapping_texts: Any,
    decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Preview query-local gate suppression without changing policy or solver state."""
    original = [str(x or "").strip() for x in (overlapping_texts or ()) if str(x or "").strip()]
    unrelated = {
        str(d.get("fragment_text") or "")
        for d in decisions if d.get("relation") == "unrelated"
    }
    remaining = [text for text in original if text not in unrelated]
    missing_rule = [
        str(d.get("fragment_text") or "")
        for d in decisions if d.get("relation") == "representable_missing_rule"
    ]
    affects = [
        str(d.get("fragment_text") or "")
        for d in decisions if d.get("relation") == "affects_query"
    ]
    uncertain = [
        str(d.get("fragment_text") or "")
        for d in decisions if d.get("relation") == "uncertain"
    ]
    return {
        "ignored_unrelated": sorted(unrelated),
        "remaining_matches": remaining,
        "representable_missing_rule": missing_rule,
        "affects_query": affects,
        "uncertain": uncertain,
        "gate_released": bool(original) and not remaining,
        "changed": len(remaining) != len(original),
    }




def _proof_trust_target_support(
    conclusion_expr: Any,
    *,
    source_candidates: Any,
    name_map: dict[str, str] | None,
) -> list[dict[str, Any]]:
    """Describe whether each query symbol is direct source output or a modal sibling.

    This is diagnostic context for Step 22.  A modal sibling is not rejected
    automatically: permission questions can legitimately query ``may_X`` when
    the source-backed sink is ``must_not_X`` and deontic coherence decides the
    answer.  The semantic reviewer, not this helper, judges fidelity.
    """
    source_set = {str(x) for x in (source_candidates or ()) if x}
    out: list[dict[str, Any]] = []
    for sid in _conclusion_symbol_ids(conclusion_expr):
        split = _deontic_split(sid)
        family: list[str] = []
        if split is not None:
            _modality, stem = split
            family = sorted(
                candidate
                for candidate in source_set
                if (candidate_split := _deontic_split(candidate)) is not None
                and candidate_split[1] == stem
            )
        out.append({
            "symbol_id": sid,
            "display": (name_map or {}).get(sid, sid),
            "source_status": (
                "direct_source_sink" if sid in source_set
                else "modal_sibling" if family
                else "not_source_backed"
            ),
            "source_family": [
                {"symbol_id": candidate, "display": (name_map or {}).get(candidate, candidate)}
                for candidate in family
            ],
        })
    return out


def build_proof_trust_input(
    *,
    module: Any,
    conclusion_expr: Any,
    question_text: str,
    scenario_text: str,
    policy_text: str,
    question_kind: str,
    name_map: dict[str, str] | None,
    source_candidates: Any,
    core_rule_ids: Any,
    lexical_relevance_ok: bool,
    lexical_irrelevant_sids: Any,
) -> dict[str, Any]:
    """Build the exact source/target/core packet for Step-22 trust review."""
    from app.dsl.renderer import render_expr  # noqa: PLC0415

    # Split policy rules from verification-only deontic axioms directly so the
    # review payload never needs the solver's yes/no verdict.
    ids = [str(rid) for rid in dict.fromkeys(core_rule_ids or ()) if rid]
    policy_rule_ids = [rid for rid in ids if not rid.startswith(_DEONTIC_AXIOM_PREFIX)]
    axiom_ids = [rid for rid in ids if rid.startswith(_DEONTIC_AXIOM_PREFIX)]

    # The caller fills core_rules from the live bundle so rule-to-CAR mapping
    # uses the exact current formalize_car.json.
    core_rules: list[dict[str, Any]] = []
    return {
        "question_text": str(question_text or ""),
        "scenario_text": str(scenario_text or ""),
        "policy_text": str(policy_text or ""),
        "question_kind": str(question_kind or ""),
        "target": {
            "proposition": render_expr(conclusion_expr, name_map=name_map),
            "symbol_ids": list(_conclusion_symbol_ids(conclusion_expr)),
            "source_support": _proof_trust_target_support(
                conclusion_expr, source_candidates=source_candidates, name_map=name_map,
            ),
            "lexical_relevance_ok": bool(lexical_relevance_ok),
            "lexically_irrelevant_symbol_ids": [str(x) for x in (lexical_irrelevant_sids or ())],
        },
        "policy_rule_ids": policy_rule_ids,
        "background_axiom_ids": axiom_ids,
        "core_rules": core_rules,
    }


def _proof_trust_core_entries_from_bundle(
    bundle_dir: Path,
    *,
    module: Any,
    core_rule_ids: Any,
    name_map: dict[str, str] | None,
) -> list[dict[str, Any]]:
    """Resolve load-bearing policy rules back to exact CAR atoms when possible."""
    raw_payload = _read_json_maybe_fenced(Path(bundle_dir) / "formalize_car.json")
    raw_atoms = raw_payload.get("atoms") if isinstance(raw_payload, dict) else None
    if not isinstance(raw_atoms, list):
        raw_atoms = []
    ids = [
        str(rid) for rid in dict.fromkeys(core_rule_ids or ())
        if rid and not str(rid).startswith(_DEONTIC_AXIOM_PREFIX)
    ]
    rules_by_id = {rule.rule_id: rule for rule in getattr(module, "rules", ()) or ()}
    return build_core_rule_entries(
        core_rule_ids=ids,
        rules_by_id=rules_by_id,
        raw_atoms=raw_atoms,
        name_map=name_map,
    )


def build_refine_proof_trust_prompt() -> str:
    return """You independently audit whether one definite formal policy answer is trustworthy enough to expose after a separate source-completeness gate was reviewed.

This is NOT an answer-generation task. You are not given the benchmark gold answer or desired verdict. Do not infer whether the benchmark answer should be yes or no. Judge only two source-faithfulness questions:

1. TARGET FIDELITY: Does INPUT.question_text, interpreted in the supplied scenario context when necessary, actually ask the proposition in INPUT.target? Preserve actor, object, action identity, modality, temporal/amount/eligibility qualifiers, and explicit alternatives. A modal sibling may be faithful (for example a permission query about an action whose source rule is a prohibition), but only if it denotes the same governed action. Lexical mismatch alone is not failure; genuine paraphrases are allowed.

2. CORE FAITHFULNESS: For every INPUT.core_rules entry, does the compiled rule faithfully encode INPUT.policy_text? Check relation direction, complete conditions, polarity, modality, guards/exceptions, actor/object, thresholds/dates, and scope. If atom is null, use compiled_rule plus policy_text and be conservative.

Classifications:
- target.verdict: faithful | mismatch | uncertain
- each core rule verdict: faithful | unfaithful | uncertain

Evidence requirements:
- For target faithful/mismatch, copy an exact substring from question_text or scenario_text that bears on the mapping.
- For a core faithful/unfaithful verdict, copy an exact substring from policy_text that bears on that rule.
- uncertain may use empty evidence.

Return exactly:
{"schema_version":"0.1","target":{"verdict":"faithful|mismatch|uncertain","evidence":"<exact substring or empty>","reason":"<brief>"},"core_reviews":[{"rule_id":"<copy>","verdict":"faithful|unfaithful|uncertain","evidence":"<exact policy substring or empty>","reason":"<brief>"}]}

Return one core review for every INPUT.core_rules entry and no extras. Never change the policy, target, or rules. Never use the materiality classification to infer trust: source completeness and proof trust are independent."""


def write_refine_proof_trust_bundle(
    bundle_dir: Path,
    *,
    review_input: dict[str, Any],
    proposal_id: str,
) -> dict[str, Any]:
    """Write one isolated Step-22 target/core trust audit pack."""
    if not review_input.get("core_rules"):
        raise BenchConfigError("ERROR: proof-trust pack requested with no load-bearing policy rules")
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase=PROOF_TRUST_PHASE,
        system_prompt=build_refine_proof_trust_prompt(),
        user_payload={"proposal_id": proposal_id, **review_input},
        previous_prompt_sha256=(prev_phases.get(PROOF_TRUST_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, PROOF_TRUST_PHASE: pack}
    _save_manifest(bundle_dir, manifest)
    return pack


def _validate_proof_trust_review(
    payload: Any,
    *,
    review_input: dict[str, Any],
) -> dict[str, Any]:
    """Validate target/core trust review; bad evidence downgrades to uncertain."""
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        raise BenchConfigError("ERROR: refine_proof_trust.json must have schema_version='0.1'.")
    target = payload.get("target")
    if not isinstance(target, dict):
        raise BenchConfigError("ERROR: refine_proof_trust.json must contain target object.")
    target_verdict = str(target.get("verdict") or "")
    if target_verdict not in {"faithful", "mismatch", "uncertain"}:
        raise BenchConfigError(f"ERROR: invalid proof-trust target verdict {target_verdict!r}.")
    target_evidence = str(target.get("evidence") or "").strip()
    target_warning = ""
    target_context = str(review_input.get("question_text") or "") + "\n" + str(review_input.get("scenario_text") or "")
    if target_verdict != "uncertain":
        if not target_evidence:
            target_warning = f"{target_verdict} target verdict requires exact question/scenario evidence"
        elif target_evidence not in target_context:
            target_warning = f"{target_verdict} target evidence is not an exact question/scenario substring"
    if target_warning:
        target_verdict = "uncertain"

    expected_rules = {str(x.get("rule_id") or ""): x for x in review_input.get("core_rules") or []}
    raw_reviews = payload.get("core_reviews")
    if not isinstance(raw_reviews, list):
        raise BenchConfigError("ERROR: refine_proof_trust.json must contain core_reviews array.")
    seen: set[str] = set()
    rules: list[dict[str, Any]] = []
    policy_text = str(review_input.get("policy_text") or "")
    for index, item in enumerate(raw_reviews):
        if not isinstance(item, dict):
            raise BenchConfigError(f"ERROR: proof-trust core review #{index + 1} must be an object.")
        rid = str(item.get("rule_id") or "")
        if rid not in expected_rules:
            raise BenchConfigError(f"ERROR: stale/unknown proof-trust rule_id {rid!r}.")
        if rid in seen:
            raise BenchConfigError(f"ERROR: duplicate proof-trust review for {rid!r}.")
        seen.add(rid)
        verdict = str(item.get("verdict") or "")
        if verdict not in {"faithful", "unfaithful", "uncertain"}:
            raise BenchConfigError(f"ERROR: invalid proof-trust core verdict {verdict!r} for {rid}.")
        evidence = str(item.get("evidence") or "").strip()
        warning = ""
        if verdict != "uncertain":
            if not evidence:
                warning = f"{verdict} core verdict requires exact policy evidence"
            elif evidence not in policy_text:
                warning = f"{verdict} core evidence is not an exact policy substring"
        if warning:
            verdict = "uncertain"
        rules.append({
            "rule_id": rid,
            "verdict": verdict,
            "evidence": evidence,
            "reason": str(item.get("reason") or "").strip(),
            "validation_warning": warning,
        })
    missing = sorted(set(expected_rules) - seen)
    if missing:
        raise BenchConfigError("ERROR: proof-trust review omitted rule(s): " + ", ".join(missing))
    return {
        "target": {
            "verdict": target_verdict,
            "evidence": target_evidence,
            "reason": str(target.get("reason") or "").strip(),
            "validation_warning": target_warning,
        },
        "core_reviews": rules,
    }


def build_proof_trust_preview(review: dict[str, Any]) -> dict[str, Any]:
    target = review.get("target") or {}
    core = list(review.get("core_reviews") or [])
    counts = Counter(str(x.get("verdict") or "") for x in core)
    trusted = (
        target.get("verdict") == "faithful"
        and bool(core)
        and all(x.get("verdict") == "faithful" for x in core)
    )
    downgraded = int(bool(target.get("validation_warning"))) + sum(
        1 for x in core if x.get("validation_warning")
    )
    return {
        "target_verdict": str(target.get("verdict") or "uncertain"),
        "core_faithful": counts.get("faithful", 0),
        "core_unfaithful": counts.get("unfaithful", 0),
        "core_uncertain": counts.get("uncertain", 0),
        "downgraded": downgraded,
        "trusted": bool(trusted),
    }


def _normalize_lineage_relation(relation: Any) -> str:
    """Return the relation class the CAR compiler records on Rule.source_relation."""
    return "necessary" if str(relation or "") == "necessary" else "enables"


def _model_dump_jsonable(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=True)
    return value


def build_core_provenance_lineage(
    *,
    core_rules: list[dict[str, Any]],
    rules_by_id: dict[str, Any],
    name_map: dict[str, str] | None,
    policy_text: str = "",
) -> dict[str, Any]:
    """Deterministically audit verifier-core lineage back to the CAR atoms.

    This is a compiler-lineage check, not a semantic faithfulness judgment.
    A rule is lineage-trusted only when the compiler records the exact CAR atom,
    exact source quote/span, and deterministic transformation, and those records
    agree with the current bundle/source. Semantic faithfulness is checked
    separately by core_check.
    """
    from app.dsl.renderer import render_expr  # noqa: PLC0415

    rows: list[dict[str, Any]] = []
    for entry in core_rules:
        rid = str(entry.get("rule_id") or "")
        rule = rules_by_id.get(rid)
        atom = entry.get("atom")
        atom_index = entry.get("atom_index")
        failures: list[str] = []

        if rule is None:
            failures.append("compiled rule is missing")
        if not isinstance(atom, dict) or atom_index is None:
            failures.append("raw CAR atom is not deterministically mapped")

        expected_name = _expected_rule_name(atom) if isinstance(atom, dict) else None
        actual_name = str(getattr(rule, "name", "") or "") if rule is not None else ""
        name_match = bool(expected_name) and expected_name == actual_name
        if rule is not None and isinstance(atom, dict) and not name_match:
            failures.append("CAR atom name does not match compiled rule name")

        atom_relation = _normalize_lineage_relation(atom.get("relation")) if isinstance(atom, dict) else ""
        compiled_relation = str(getattr(rule, "source_relation", "") or "") if rule is not None else ""
        relation_match = bool(atom_relation) and atom_relation == compiled_relation
        if rule is not None and isinstance(atom, dict) and not relation_match:
            failures.append("CAR relation does not match compiler source_relation")

        outcome_ids = sorted(_collect_symbol_ids(getattr(rule, "source_outcome", None))) if rule is not None else []
        outcome_modalities = sorted({
            split[0]
            for sid in outcome_ids
            if (split := _deontic_split(sid)) is not None
        })
        atom_action = atom.get("action") if isinstance(atom, dict) else None
        atom_modality = str((atom_action or {}).get("modality") or "") if isinstance(atom_action, dict) else ""
        modality_match = bool(atom_modality) and outcome_modalities == [atom_modality]
        if rule is not None and isinstance(atom, dict) and not modality_match:
            failures.append("CAR action modality does not match compiler source_outcome")

        provenance = [
            _model_dump_jsonable(ref)
            for ref in (getattr(rule, "provenance", ()) or ())
        ] if rule is not None else []
        if rule is not None and not provenance:
            failures.append("compiled rule has no source provenance")

        compiler_atom_index = getattr(rule, "source_atom_index", None) if rule is not None else None
        if compiler_atom_index is None or atom_index is None or compiler_atom_index != atom_index:
            failures.append("compiler source_atom_index does not match current CAR atom")
        source_quote = str(getattr(rule, "source_quote", "") or "") if rule is not None else ""
        source_transform = str(getattr(rule, "source_transform", "") or "") if rule is not None else ""
        if not source_quote:
            failures.append("compiled rule has no exact source quote")
        elif policy_text and source_quote not in policy_text:
            failures.append("compiled source quote is not an exact substring of current policy text")
        if not source_transform:
            failures.append("compiled rule has no source transformation lineage")
        if provenance and source_quote and policy_text:
            ref0 = provenance[0] if isinstance(provenance[0], dict) else {}
            start, end = ref0.get("start"), ref0.get("end")
            if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < start:
                failures.append("compiled source span is invalid")
            elif end >= len(policy_text) or policy_text[start:end + 1] != source_quote:
                failures.append("compiled source span does not reproduce source quote")

        rows.append({
            "rule_id": rid,
            "atom_index": atom_index,
            "mapping_status": "exact" if not failures else "untrusted",
            "expected_rule_name": expected_name,
            "compiled_rule_name": actual_name,
            "name_match": name_match,
            "atom_relation": atom_relation,
            "compiled_source_relation": compiled_relation,
            "relation_match": relation_match,
            "atom_action": atom_action,
            "source_outcome_symbol_ids": outcome_ids,
            "source_outcome": (
                render_expr(getattr(rule, "source_outcome", None), name_map=name_map)
                if rule is not None and getattr(rule, "source_outcome", None) is not None else ""
            ),
            "source_condition": (
                render_expr(getattr(rule, "source_condition", None), name_map=name_map)
                if rule is not None and getattr(rule, "source_condition", None) is not None else ""
            ),
            "atom_modality": atom_modality,
            "source_outcome_modalities": outcome_modalities,
            "modality_match": modality_match,
            "source_provenance": provenance,
            "compiler_source_atom_index": compiler_atom_index,
            "source_quote": source_quote,
            "source_transform": source_transform,
            "failures": failures,
            "trusted": not failures,
        })

    return {
        "core_rules": rows,
        "mapped": sum(1 for row in rows if row["atom_index"] is not None),
        "trusted_rules": sum(1 for row in rows if row["trusted"]),
        "failures": sum(len(row["failures"]) for row in rows),
        "trusted": bool(rows) and all(row["trusted"] for row in rows),
    }


_TARGET_SCOPE_CUE_RE = re.compile(
    r"(?:\s[-–—:;]\s|\b(?:only|unless|except|provided\s+that|subject\s+to|"
    r"because|if|when|until|before|after|where|who)\b)",
    re.I,
)


def _strip_modal_display(display: str) -> str:
    text = re.sub(r"\s+", " ", str(display or "")).strip()
    return re.sub(r"^(?:may|must\s+not|must_not|must)\s+", "", text, flags=re.I).strip()


def _target_scope_cues(action_text: str) -> list[str]:
    text = str(action_text or "")
    cues: list[str] = []
    for match in _TARGET_SCOPE_CUE_RE.finditer(text):
        cue = match.group(0).strip()
        if cue and cue not in cues:
            cues.append(cue)
    return cues


def build_target_fidelity_input(
    *,
    module: Any,
    conclusion_expr: Any,
    question_text: str,
    scenario_text: str,
    policy_text: str,
    question_kind: str,
    name_map: dict[str, str] | None,
    source_candidates: Any,
    lexical_relevance_ok: bool,
    lexical_irrelevant_sids: Any,
) -> dict[str, Any]:
    """Build Step-23 target-only semantic review input.

    Unlike Step 22, this packet contains no proof verdict and asks no model to
    judge compiler provenance.  It exposes the base action and source-backed
    modal family explicitly so actor/object/scope drift can be audited.
    """
    from app.dsl.renderer import render_expr  # noqa: PLC0415

    support = _proof_trust_target_support(
        conclusion_expr, source_candidates=source_candidates, name_map=name_map,
    )
    source_family_ids = list(dict.fromkeys(
        family["symbol_id"]
        for item in support
        for family in (item.get("source_family") or [])
        if family.get("symbol_id")
    ))
    direct_ids = [
        item["symbol_id"] for item in support
        if item.get("source_status") == "direct_source_sink"
    ]
    context_ids = list(dict.fromkeys(direct_ids + source_family_ids))
    rule_context = outcome_candidate_context(module, context_ids) if context_ids else {}

    target_symbols: list[dict[str, Any]] = []
    for item in support:
        display = str(item.get("display") or item.get("symbol_id") or "")
        base_action = _strip_modal_display(display)
        families = []
        for family in item.get("source_family") or []:
            family_display = str(family.get("display") or family.get("symbol_id") or "")
            families.append({
                **family,
                "base_action": _strip_modal_display(family_display),
                "scope_cues": _target_scope_cues(_strip_modal_display(family_display)),
                "governing_rules": rule_context.get(str(family.get("symbol_id") or ""), []),
            })
        if item.get("source_status") == "direct_source_sink":
            families.append({
                "symbol_id": item.get("symbol_id"),
                "display": display,
                "base_action": base_action,
                "scope_cues": _target_scope_cues(base_action),
                "governing_rules": rule_context.get(str(item.get("symbol_id") or ""), []),
            })
        target_symbols.append({
            **item,
            "base_action": base_action,
            "scope_cues": _target_scope_cues(base_action),
            "source_family_details": families,
        })

    return {
        "question_text": str(question_text or ""),
        "scenario_text": str(scenario_text or ""),
        "policy_text": str(policy_text or ""),
        "question_kind": str(question_kind or ""),
        "target": {
            "proposition": render_expr(conclusion_expr, name_map=name_map),
            "symbols": target_symbols,
            "lexical_relevance_ok": bool(lexical_relevance_ok),
            "lexically_irrelevant_symbol_ids": [str(x) for x in (lexical_irrelevant_sids or ())],
        },
    }


def build_refine_target_fidelity_prompt() -> str:
    return """You independently audit whether INPUT.question_text asks exactly INPUT.target.

This is a TARGET-FIDELITY task only. You are not given the benchmark gold answer or desired verdict. Do not judge whether the solver's answer is correct. Do not judge whether unsupported policy fragments are material. Do not audit compiler provenance.

Compare these dimensions explicitly:
- actor / decision-maker;
- governed action predicate;
- object, recipient, beneficiary, or counterparty;
- temporal, amount, eligibility, procedural-stage, and other qualifiers;
- exception / restriction scope;
- modality or speech act actually asked by the question.

For a generated modal sibling, compare the BASE ACTION to its source-backed modal family. A permission question may legitimately target may_X when the source-backed rule is must_not_X, but only when X is exactly the same governed action. Do not let a prohibition or obligation about a narrower, broader, differently scoped, or differently acted-on proposition answer the question merely because the words overlap.

Pay special attention to INPUT.target.symbols[*].scope_cues and source_family_details. Clauses introduced by punctuation or words such as only, unless, except, because, if, when, before, after, subject to, or provided that can be conditions, explanations, actor restrictions, or other scope that should not be swallowed into the base action. A scope cue is diagnostic, not an automatic mismatch: decide whether the question actually asks that same qualified action.

Return exactly:
{"schema_version":"0.1","verdict":"faithful|mismatch|uncertain","question_evidence":"<exact substring or empty>","policy_evidence":"<exact substring or empty>","reason":"<brief>","dimensions":{"actor":"<brief>","action":"<brief>","object":"<brief>","qualifiers":"<brief>","modality":"<brief>"}}

For faithful or mismatch, both evidence fields must be exact substrings of the corresponding INPUT text. If the mapping cannot be established source-faithfully, return uncertain. Return JSON only."""


def write_refine_target_fidelity_bundle(
    bundle_dir: Path,
    *,
    review_input: dict[str, Any],
    proposal_id: str,
) -> dict[str, Any]:
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase=TARGET_FIDELITY_PHASE,
        system_prompt=build_refine_target_fidelity_prompt(),
        user_payload={"proposal_id": proposal_id, **review_input},
        previous_prompt_sha256=(prev_phases.get(TARGET_FIDELITY_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, TARGET_FIDELITY_PHASE: pack}
    _save_manifest(bundle_dir, manifest)
    return pack


def _validate_target_fidelity_review(
    payload: Any,
    *,
    review_input: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        raise BenchConfigError("ERROR: refine_target_fidelity.json must have schema_version='0.1'.")
    verdict = str(payload.get("verdict") or "")
    if verdict not in {"faithful", "mismatch", "uncertain"}:
        raise BenchConfigError(f"ERROR: invalid target-fidelity verdict {verdict!r}.")
    question_evidence = str(payload.get("question_evidence") or "").strip()
    policy_evidence = str(payload.get("policy_evidence") or "").strip()
    warnings: list[str] = []
    if verdict != "uncertain":
        if not question_evidence or question_evidence not in str(review_input.get("question_text") or ""):
            warnings.append("question_evidence is not an exact question substring")
        if not policy_evidence or policy_evidence not in str(review_input.get("policy_text") or ""):
            warnings.append("policy_evidence is not an exact policy substring")
    if warnings:
        verdict = "uncertain"
    dimensions = payload.get("dimensions") if isinstance(payload.get("dimensions"), dict) else {}
    return {
        "verdict": verdict,
        "question_evidence": question_evidence,
        "policy_evidence": policy_evidence,
        "reason": str(payload.get("reason") or "").strip(),
        "dimensions": {
            key: str(dimensions.get(key) or "").strip()
            for key in ("actor", "action", "object", "qualifiers", "modality")
        },
        "validation_warnings": warnings,
    }


def build_step23_release_preview(
    *,
    materiality_gate_released: bool,
    provenance: dict[str, Any],
    target_review: dict[str, Any] | None = None,
    target_structural_trusted: bool | None = None,
    core_semantic_trusted: bool | None = None,
) -> dict[str, Any]:
    """Consolidated Step-24 release preview.

    ``target_review`` remains accepted for archived Step-23 tests/artifacts, but
    current runtime uses the deterministic structural target gate.  Source
    semantic core faithfulness is load-bearing again.
    """
    target_verdict = str((target_review or {}).get("verdict") or "uncertain")
    provenance_trusted = bool(provenance.get("trusted"))
    if target_structural_trusted is None:
        target_trusted = target_verdict == "faithful"
    else:
        target_trusted = bool(target_structural_trusted)
        target_verdict = "faithful" if target_trusted else "mismatch"
    core_trusted = (True if core_semantic_trusted is None else bool(core_semantic_trusted))
    release_allowed = bool(
        materiality_gate_released
        and provenance_trusted
        and target_trusted
        and core_trusted
    )
    return {
        "provenance_trusted": provenance_trusted,
        "target_verdict": target_verdict,
        "target_structural_trusted": target_trusted,
        "core_semantic_trusted": core_trusted,
        "release_allowed": release_allowed,
    }


def deterministic_target_structure_audit(
    *, module: Any, conclusion_expr: Any, source_candidates: Any, name_map: dict[str, str] | None,
) -> dict[str, Any]:
    """Fail closed on malformed action identities before query-local release.

    This does not compare benchmark labels and does not attempt general NL
    equivalence. It rejects action identities that still contain condition,
    exception, explanation, or restriction syntax that belongs outside the
    action atom. Such symbols should be repaired upstream rather than trusted
    via a modal sibling.
    """
    support = _proof_trust_target_support(
        conclusion_expr, source_candidates=source_candidates, name_map=name_map,
    )
    bad: list[str] = []
    restrictive = re.compile(
        r"\b(?:apart\s+from|other\s+than|only|unless|except|because|if|when|"
        r"before|after|provided\s+that|subject\s+to)\b|\s[-–—:;]\s", re.I
    )
    for item in support:
        display = _strip_modal_display(str(item.get("display") or item.get("symbol_id") or ""))
        if restrictive.search(display):
            bad.append(f"{item.get('symbol_id')}: action identity contains embedded scope/restriction text")
        if item.get("source_status") not in {"direct_source_sink", "modal_sibling"}:
            bad.append(f"{item.get('symbol_id')}: target is not tied to a source-backed action family")
    return {"trusted": bool(support) and not bad, "reasons": bad, "symbols": support}


def core_semantic_faithfulness_from_bundle(
    bundle_dir: Path, *, required_rule_ids: list[str] | tuple[str, ...], policy_text: str,
) -> dict[str, Any]:
    """Read the existing core_check artifact as a source-semantic trust gate.

    A core is trusted only when every current load-bearing rule has a faithful
    review with exact source evidence and the reviewer returned the current CAR
    atoms unchanged. Missing/uncertain/revise reviews fail closed.
    """
    path = Path(bundle_dir) / f"{CORE_CHECK_PHASE}.json"
    if not _phase_filled(path):
        return {"trusted": False, "reason": "core_check review missing", "reviewed": 0}
    raw = _read_json_maybe_fenced(path)
    reviews = raw.get("reviews") if isinstance(raw, dict) else None
    atoms = raw.get("atoms") if isinstance(raw, dict) else None
    current = _read_json_maybe_fenced(Path(bundle_dir) / "formalize_car.json")
    current_atoms = current.get("atoms") if isinstance(current, dict) else None
    if (not isinstance(reviews, list) or not isinstance(atoms, list) or atoms != current_atoms
            or raw.get("scope_definitions", []) != current.get("scope_definitions", [])):
        return {"trusted": False, "reason": "core_check changed/malformed CAR atoms", "reviewed": 0}
    by_rule = {str(r.get("rule_id") or ""): r for r in reviews if isinstance(r, dict)}
    failures: list[str] = []
    for rid in dict.fromkeys(str(x) for x in required_rule_ids if x and not str(x).startswith(_DEONTIC_AXIOM_PREFIX)):
        review = by_rule.get(rid)
        if review is None:
            failures.append(f"{rid}: no semantic review")
            continue
        verdict = str(review.get("verdict") or "")
        evidence = str(review.get("evidence") or "").strip()
        if verdict != "faithful":
            failures.append(f"{rid}: semantic verdict {verdict or 'missing'}")
        if not evidence or evidence not in policy_text:
            failures.append(f"{rid}: evidence is not an exact policy substring")
    return {"trusted": not failures, "reason": "; ".join(failures), "reviewed": len(by_rule)}


_UNMATCHED_QUESTION_WEAK_EVIDENCE_TOKENS = frozenset({
    # Very common policy actions / nouns.  Sharing only these establishes a
    # topic, not the proposition the question asks about.
    "pay", "paid", "payed", "tax", "duty", "duties", "need", "needs", "needed",
    "right", "rights", "account", "company", "contract", "support", "course",
    "land", "registration", "eligible", "eligibility", "make", "use", "give",
    "take", "choose", "allow", "allowed", "required", "require", "rule", "rules",
    "information", "decision", "decisions", "work", "claim", "request",
})


def _unmatched_question_stem(token: str) -> str:
    """Cheap morphology normalisation used only for refinement routing.

    This is deliberately not used for policy identity or verification.  Its job is
    merely to recognise pairs such as ``planned/planning`` or ``agreed/agree``
    when deciding whether another question-translation call has positive evidence.
    """
    word = (token or "").lower()
    if len(word) > 5 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]
    if len(word) > 4 and word.endswith("es"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s"):
        return word[:-1]
    return word


def _stem_routing_tokens(tokens: Any) -> set[str]:
    return {_unmatched_question_stem(str(token)) for token in (tokens or ()) if str(token)}


def _unmatched_question_predicate_tokens(question_text: str) -> set[str]:
    """Return light-weight predicate cues from common question constructions.

    No semantic decision depends on this helper.  It only prevents a retry from
    being justified by topic nouns alone.  We inspect verbs following ``to`` and a
    small window after modal auxiliaries, plus predicates after a copula.  Keeping
    a couple of candidates is preferable to pretending this is a full parser.
    """
    words = [_unmatched_question_stem(w) for w in re.findall(r"[a-z0-9]+", (question_text or "").lower())]
    if not words:
        return set()
    predicates: set[str] = set()
    skip = {
        "i", "we", "you", "he", "she", "they", "it", "my", "our", "your",
        "his", "her", "their", "the", "a", "an", "this", "that", "not", "still",
        "be", "do", "does", "did",
    }
    subject_words = _stem_routing_tokens(
        token for marker in _DISTINCT_SUBJECT_MARKERS
        for token in re.findall(r"[a-z0-9]+", marker.lower())
    ) | {"sister", "brother", "sibling", "mother", "father"}

    # Infinitives are the cleanest cue: "need to pay", "choose not to negotiate".
    for i, word in enumerate(words[:-1]):
        if word != "to":
            continue
        j = i + 1
        while j < len(words) and words[j] in skip:
            j += 1
        if j < len(words):
            predicates.add(words[j])

    # Modal questions: keep one nearby predicate cue.  Skip known role markers
    # ("can the employer choose ...") but do not walk farther into the object
    # phrase: doing so made "British" look like the predicate of "can I have my
    # British passport back?" and recreated the topic-only false positive.
    modals = {"can", "could", "may", "might", "must", "should", "would", "will", "shall"}
    for i, word in enumerate(words):
        if word not in modals:
            continue
        for candidate in words[i + 1:i + 7]:
            if candidate in skip or candidate in {"and", "or", "but"} or candidate in subject_words:
                continue
            predicates.add(candidate)
            break

    # Passive/copular questions: "account be closed", "job was verbally agreed".
    for i, word in enumerate(words[:-1]):
        if word not in {"be", "is", "are", "was", "were"}:
            continue
        kept = 0
        for candidate in words[i + 1:i + 5]:
            if candidate in skip or candidate in subject_words or candidate in {"only", "never", "already"}:
                continue
            predicates.add(candidate)
            kept += 1
            if kept >= 2:
                break
    return predicates


def plausible_outcome_candidates_for_unmatched_question(
    question_text: str,
    outcome_candidates: Any,
    *,
    name_map: dict[str, str] | None = None,
    max_targets: int = 5,
) -> list[str]:
    """Return source-backed sinks with strong evidence for question-only retry.

    ``matched=false`` alone is not evidence that asking the same translator again
    can help.  A candidate must now share the requested predicate/action together
    with a distinctive argument/modifier, *or* cover several distinctive concepts
    from the question.  This rejects topic-only similarities such as
    ``passport``→``citizenship``, ``CBT``→``driving licence`` and
    ``close account``→``view account`` while preserving concrete alternatives such
    as ``claim Gift Aid``, ``pay ... maths and English``, ``planned leaving date``
    and ``negotiate``.

    This is routing only.  It never changes the verifier conclusion or declares a
    candidate to be correct. Query-relevant unsupported policy is handled
    separately and has higher priority because it can create a genuinely missing
    sink.
    """
    if max_targets <= 0:
        return []

    subject_tokens: set[str] = set()
    for marker in _DISTINCT_SUBJECT_MARKERS:
        subject_tokens.update(re.findall(r"[a-z0-9]+", marker.lower()))
    routing_generic = (
        set(_UNSUPPORTED_OVERLAP_GENERIC_TOKENS)
        | set(_DISTINGUISHING_MODIFIER_TOKENS)
        | subject_tokens
        | {
            "i", "me", "my", "we", "us", "our", "he", "him",
            "she", "them", "they", "it", "its", "as",
        }
    )

    q_tokens = _stem_routing_tokens(
        set(_expand_question_tokens(question_text or "")) - routing_generic
    )
    if not q_tokens:
        return []
    weak = _stem_routing_tokens(_UNMATCHED_QUESTION_WEAK_EVIDENCE_TOKENS)
    q_distinctive = {token for token in (q_tokens - weak) if not _is_number_token(token)}
    predicates = _unmatched_question_predicate_tokens(question_text)

    name_map = name_map or {}
    ranked: list[tuple[float, str]] = []
    for raw_sid in outcome_candidates or ():
        sid = str(raw_sid or "")
        if not sid:
            continue
        raw_symbol_tokens = set(_symbol_tokens(sid, name_map.get(sid)))
        s_all_tokens = _stem_routing_tokens(raw_symbol_tokens)
        s_tokens = _stem_routing_tokens(raw_symbol_tokens - routing_generic)
        if not s_tokens:
            continue
        overlap = q_tokens & s_tokens
        distinctive = {token for token in (q_distinctive & s_tokens) if not _is_number_token(token)}
        if not overlap:
            continue

        predicate_overlap = predicates & s_all_tokens
        strong_predicate_overlap = predicate_overlap - weak
        weak_predicate_overlap = predicate_overlap & weak
        distinctive_coverage = len(distinctive) / max(1, len(q_distinctive))

        # Strong paraphrase evidence: several independent concepts agree even if
        # the surface verb differs (e.g. interest + personal + income).
        strong_multi_concept = len(distinctive) >= 3

        # Two distinctive concepts can suffice only when they explain most of the
        # question's non-generic proposition (e.g. "open register").  This drops
        # broad context pairs such as "British citizenship" in a passport-return
        # question or "driving licence" in a CBT-requirement question.
        strong_coverage = len(distinctive) >= 2 and distinctive_coverage >= 0.60

        # A directly shared non-generic predicate is strong evidence.  For tiny
        # questions ("choose not to negotiate") the predicate itself can be the
        # only distinctive content; otherwise require a distinctive argument too.
        strong_predicate = bool(strong_predicate_overlap) and (
            len(strong_predicate_overlap) >= 2
            or bool(distinctive - strong_predicate_overlap)
            or len(q_distinctive) <= 2
        )

        # Light verbs such as pay/make/use are ubiquitous.  They count only when
        # tied to a distinctive object such as gambling, maths, customs or a
        # changed registration field.
        qualified_light_predicate = bool(weak_predicate_overlap) and bool(distinctive)

        if not (strong_multi_concept or strong_coverage or strong_predicate or qualified_light_predicate):
            continue

        score = (
            4.0 * len(strong_predicate_overlap)
            + 2.0 * len(distinctive)
            + distinctive_coverage
            + 0.25 * len(weak_predicate_overlap)
        )
        ranked.append((score, sid))

    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [sid for _score, sid in ranked[:max_targets]]


_OBLIGATION_QUESTION_RE = re.compile(
    r"\b(?:must|need\s+to|needs\s+to|have\s+to|has\s+to|required\s+to|"
    r"supposed\s+to|obliged\s+to)\b",
    re.I,
)


def _unmatched_policy_routing_tokens(text: str) -> set[str]:
    """Content tokens suitable for unmatched-policy refinement routing.

    Subject/role words and generic administrative nouns establish topic, not the
    asked predicate.  Removing them prevents e.g. ``attorney`` or ``application``
    alone from turning any nearby unsupported sentence into a policy target.
    """
    subject_tokens: set[str] = set()
    for marker in _DISTINCT_SUBJECT_MARKERS:
        subject_tokens.update(re.findall(r"[a-z0-9]+", marker.lower()))
    return (
        set(_expand_question_tokens(text or ""))
        - set(_UNSUPPORTED_OVERLAP_GENERIC_TOKENS)
        - set(_DISTINGUISHING_MODIFIER_TOKENS)
        - subject_tokens
        - {
            "i", "me", "my", "we", "us", "our", "you", "your",
            "he", "him", "his", "she", "her", "they", "them", "their",
            "it", "its", "also", "still", "anything", "something",
        }
    )


def unsupported_fragments_relevant_to_unmatched_question(
    fragments: Any,
    question_text: str,
    *,
    max_targets: int = 3,
) -> list[str]:
    """Return unsupported policy units with positive missing-sink evidence.

    For an unmatched question there is no resolved sink to anchor relevance, so
    ordinary lexical overlap is too weak: role/topic words can make almost any
    nearby source unit look relevant.  Refinement is worthwhile only when the
    retained source itself looks policy-bearing *and* shares at least two
    predicate-level concepts with the question.  Non-deontic questions use the
    same two-concept floor but do not require a modal/policy cue.

    This is deliberately conservative routing.  It never changes the verdict;
    when evidence is insufficient we terminate the unmatched first pass rather
    than asking a stronger policy translator to guess a missing sink.
    """
    if max_targets <= 0:
        return []
    q_tokens = _unmatched_policy_routing_tokens(question_text or "")
    if not q_tokens:
        return []

    deontic_question = bool(
        _question_is_permission(question_text)
        or _OBLIGATION_QUESTION_RE.search(question_text or "")
        or re.search(r"\b(?:eligible|eligibility|entitled|right\s+to)\b", question_text or "", re.I)
    )

    ranked: list[tuple[float, int, str]] = []
    for fragment in fragments or ():
        text_value = (
            fragment.get("text", "") if isinstance(fragment, dict)
            else getattr(fragment, "text", "")
        )
        text_value = str(text_value or "").strip()
        if not text_value:
            continue
        if deontic_question and not _HARD_POLICY_CUE_RE.search(text_value):
            continue

        f_tokens = _unmatched_policy_routing_tokens(text_value)
        distinctive = q_tokens & f_tokens
        if len(distinctive) < 2:
            continue

        coverage = len(distinctive) / max(1, len(q_tokens))
        # Two exact predicate concepts are the minimum.  More overlap is ranked
        # higher, but topic-only role/admin words have already been removed.
        score = float(len(distinctive)) + coverage
        ranked.append((score, len(text_value), text_value))

    if not ranked:
        return []
    ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
    best = ranked[0][0]
    selected = [text for score, _length, text in ranked if score >= best - 0.5]
    return list(dict.fromkeys(selected))[:max_targets]



def _sat_rule_atom_by_id(module: Any, raw_atoms: Any) -> dict[str, dict[str, Any]]:
    """Best-effort map from composed ``r-NNN`` ids back to submitted CAR atoms.

    Refinement routing uses this only for deterministic risk evidence.  If the
    mapping cannot be verified against the composed rule name, the rule is left
    unmapped rather than guessing.
    """
    if not isinstance(raw_atoms, list):
        return {}
    mapping = map_rule_ids_to_atom_indices(raw_atoms)
    by_rule = {
        str(getattr(rule, "rule_id", "")): rule
        for rule in (getattr(module, "rules", ()) or ())
    }
    out: dict[str, dict[str, Any]] = {}
    for rid, index in mapping.items():
        if not (0 <= index < len(raw_atoms)):
            continue
        atom = raw_atoms[index]
        if not isinstance(atom, dict):
            continue
        rule = by_rule.get(rid)
        if rule is None:
            continue
        if _expected_rule_name(atom) != getattr(rule, "name", None):
            continue
        out[rid] = atom
    return out


def _sat_rule_structural_risk_reason(rule: Any, atom: dict[str, Any] | None) -> str:
    """Return positive deterministic evidence that a CAR rule deserves review.

    A SAT countermodel saying a rule did not fire is *not* such evidence.  Keep
    this deliberately narrow: only representation shapes that are suspicious on
    their own are considered CAR faults here.  Ordinary guards, exceptions, and
    unmet conditions are policy semantics, not extraction bugs.
    """
    relation = None
    action_label = ""
    condition_expr: Any = None
    if isinstance(atom, dict):
        relation = atom.get("relation")
        action = atom.get("action")
        if isinstance(action, dict):
            action_label = str(action.get("label") or "")
        condition = atom.get("condition")
        if isinstance(condition, dict):
            condition_expr = condition.get("expression")
    if relation is None:
        relation = getattr(rule, "source_relation", None)

    # Necessary-direction composition has a different logical orientation and
    # has historically been a high-risk shape.  This is a risk signal, not a
    # claim that every necessary rule is wrong.
    if relation == "necessary":
        return "necessary-relation rule is a high-risk CAR shape"

    if action_label and re.search(
        r"\b(?:if|when|unless|only\s+if|provided\s+that|because)\b",
        action_label,
        re.I,
    ):
        return "action text still contains condition/exception language"

    if isinstance(condition_expr, dict) and condition_expr.get("op") == "implies":
        return "CAR condition is itself an implication"

    return ""


def _sat_suspect_refinement_route(
    module: Any,
    premise_expr: Any,
    scenario_text: str,
    suspect_rule_ids: Any,
    *,
    name_map: dict[str, str] | None = None,
    raw_atoms: Any = None,
) -> tuple[tuple[str, ...], dict[str, str], list[dict[str, str]], dict[str, str]]:
    """Route SAT near-misses to CAR, scenario, or ordinary information gaps.

    The verifier's SAT witness only establishes that a supporting rule *can fail*.
    Under open-world benchmark semantics that is usually expected: a prerequisite
    can simply be unstated.  Refinement therefore needs positive evidence and an
    owner:

      * ``refine_car`` only for a rule (or one-hop producer) with an independent
        deterministic structural-risk signal;
      * ``refine_scenario`` when an otherwise-open input is absent from the typed
        premise but strongly present in the original scenario text;
      * no refinement for ordinary silence / explicit scenario disagreement / an
        unresolved but otherwise low-risk policy chain.

    Returns ``(car_rule_ids, car_reasons, scenario_diagnostics, suppressed)``.
    This changes refinement targeting only; solver findings and existing JSONs are
    untouched.
    """
    name_map = name_map or {}
    wanted = tuple(dict.fromkeys(str(rid) for rid in (suspect_rule_ids or ()) if rid))
    if not wanted:
        return (), {}, [], {}

    premise_symbols = set(_collect_symbol_ids(premise_expr))
    rules = tuple(getattr(module, "rules", ()) or ())
    by_id = {str(getattr(rule, "rule_id", "")): rule for rule in rules}
    atom_by_id = _sat_rule_atom_by_id(module, raw_atoms)

    # Which rules can produce each symbol?  We inspect one upstream hop so a
    # suspicious producer is targeted rather than blaming the downstream rule
    # that merely consumes its output.
    producers: dict[str, list[Any]] = {}
    produced_symbols: set[str] = set()
    for rule in rules:
        assertion = getattr(rule, "assertion", None)
        if assertion is None:
            continue
        op_value = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
        consequent = getattr(assertion, "consequent", None) if op_value == "implies" else assertion
        if consequent is None:
            continue
        for sid in _collect_symbol_ids(consequent):
            produced_symbols.add(sid)
            producers.setdefault(sid, []).append(rule)

    car_targets: dict[str, str] = {}
    scenario_diags: list[dict[str, str]] = []
    suppressed: dict[str, str] = {}

    for rid in wanted:
        rule = by_id.get(rid)
        if rule is None:
            suppressed[rid] = "suspect rule could not be resolved; no positive CAR-fault evidence"
            continue

        own_risk = _sat_rule_structural_risk_reason(rule, atom_by_id.get(rid))
        if own_risk:
            car_targets[rid] = own_risk
            continue

        dependency_symbols: set[str] = set()
        guard = getattr(rule, "guard", None)
        if guard is not None:
            dependency_symbols.update(_collect_symbol_ids(guard))
        for exc in getattr(rule, "exceptions", ()) or ():
            dependency_symbols.update(_collect_symbol_ids(exc))
        assertion = getattr(rule, "assertion", None)
        if assertion is not None:
            op_value = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
            if op_value == "implies":
                antecedent = getattr(assertion, "antecedent", None)
                if antecedent is not None:
                    dependency_symbols.update(_collect_symbol_ids(antecedent))

        # Positive CAR evidence can also live one hop upstream.  If an
        # intermediate is produced by a structurally risky CAR rule, target that
        # producer rather than the innocent downstream consumer.
        upstream_risks: list[tuple[str, str, str]] = []
        for sid in sorted(dependency_symbols & produced_symbols):
            for producer in producers.get(sid, ()):  # one hop is intentional
                prid = str(getattr(producer, "rule_id", ""))
                risk = _sat_rule_structural_risk_reason(producer, atom_by_id.get(prid))
                if risk:
                    upstream_risks.append((prid, sid, risk))
        if upstream_risks:
            for prid, sid, risk in upstream_risks:
                car_targets.setdefault(
                    prid,
                    f"upstream producer for {sid} has deterministic structural risk: {risk}",
                )
            suppressed[rid] = (
                "downstream non-firing is not itself a CAR fault; structurally risky "
                "upstream producer(s) were targeted instead"
            )
            continue

        open_inputs = sorted(
            sid for sid in dependency_symbols
            if sid not in premise_symbols and sid not in produced_symbols
        )
        if open_inputs:
            near_miss_texts = _unsupported_fragments_overlapping_symbol_ids(
                ({"text": scenario_text},),
                open_inputs,
                name_map=name_map,
            )
            if near_miss_texts:
                scenario_diags.append({
                    "source": "sat_near_miss",
                    "reason": (
                        f"SAT supporting rule {rid} depends on scenario input(s) "
                        f"{', '.join(open_inputs)} that are absent from scenario.json but "
                        "strongly overlap the original scenario text"
                    ),
                })
                suppressed[rid] = (
                    "likely scenario-mapping near miss, routed to refine_scenario: "
                    + ", ".join(open_inputs)
                )
                continue

            suppressed[rid] = (
                "ordinary information gap: scenario does not establish open input(s) "
                + ", ".join(open_inputs)
            )
            continue

        # All dependencies are either explicit scenario symbols or policy-derived
        # intermediates, but no independent structural fault was found.  A SAT
        # countermodel alone still cannot distinguish a genuine missing/negative
        # fact from bad CAR, so do not emit policy refinement on that basis.
        suppressed[rid] = (
            "non-firing supporting rule has no independent CAR-fault signal; "
            "treating it as an unresolved information/policy-chain gap"
        )

    # De-duplicate identical scenario diagnostics while preserving order.
    seen_diag: set[tuple[str, str]] = set()
    unique_diags: list[dict[str, str]] = []
    for diag in scenario_diags:
        key = (diag.get("source", ""), diag.get("reason", ""))
        if key in seen_diag:
            continue
        seen_diag.add(key)
        unique_diags.append(diag)

    return tuple(car_targets), car_targets, unique_diags, suppressed


def _sat_suspect_refinement_filter(
    module: Any,
    premise_expr: Any,
    scenario_text: str,
    suspect_rule_ids: Any,
    *,
    name_map: dict[str, str] | None = None,
    raw_atoms: Any = None,
) -> tuple[tuple[str, ...], dict[str, str]]:
    """Backward-compatible CAR-only view of SAT refinement routing."""
    car_ids, _car_reasons, _scenario_diags, suppressed = _sat_suspect_refinement_route(
        module,
        premise_expr,
        scenario_text,
        suspect_rule_ids,
        name_map=name_map,
        raw_atoms=raw_atoms,
    )
    return car_ids, suppressed


# ── Progressive-frontier diagnostics (diagnostic only; never gate verdicts) ──


def _literal_requirements(expr: Any, *, desired: bool = True) -> tuple[list[tuple[str, bool]], int]:
    """Return simple Boolean literal requirements plus a count of complex terms.

    This is deliberately conservative and diagnostic-only.  It understands ref,
    not(ref), and conjunctions exactly.  OR/comparisons/implications are counted
    as complex rather than guessed into a literal requirement.
    """
    if expr is None:
        return [], 0
    if not isinstance(expr, dict):
        try:
            expr = expr.model_dump()
        except Exception:
            return [], 1
    op = expr.get("op")
    if op == "bool":
        value = bool(expr.get("bool_value"))
        return ([], 0) if value == desired else ([], 1)
    if op == "ref":
        sid = str(expr.get("symbol_id") or "")
        return ([(sid, desired)] if sid else []), 0
    if op == "not":
        return _literal_requirements(expr.get("arg"), desired=not desired)
    if op == "and" and desired:
        out: list[tuple[str, bool]] = []
        complex_n = 0
        for child in expr.get("args") or []:
            reqs, c = _literal_requirements(child, desired=True)
            out.extend(reqs)
            complex_n += c
        return out, complex_n
    # De Morgan expansion for !(A or B) is safe and useful for exception
    # conditions, which are required false for a rule to fire.
    if op == "or" and not desired:
        out = []
        complex_n = 0
        for child in expr.get("args") or []:
            reqs, c = _literal_requirements(child, desired=False)
            out.extend(reqs)
            complex_n += c
        return out, complex_n
    return [], 1


def _premise_literal_assignments(premise_expr: Any) -> dict[str, set[bool]]:
    """Explicit ref/not(ref) assignments stated by the typed scenario premise."""
    reqs, _complex = _literal_requirements(premise_expr, desired=True)
    out: dict[str, set[bool]] = {}
    for sid, value in reqs:
        if sid:
            out.setdefault(sid, set()).add(value)
    return out


def _rule_consequent(rule: Any) -> Any:
    assertion = getattr(rule, "assertion", None)
    if assertion is None:
        return None
    op_value = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
    return getattr(assertion, "consequent", None) if op_value == "implies" else assertion


def _rule_dependency_requirements(rule: Any) -> tuple[list[tuple[str, bool, str]], int]:
    """Simple literal requirements for a policy rule to fire.

    Each result is ``(symbol_id, desired_value, source)`` where source is one of
    antecedent / guard / exception.  Exception conditions are inverted because
    ``guard AND NOT(exception)`` is the verifier semantics.
    """
    out: list[tuple[str, bool, str]] = []
    complex_n = 0
    assertion = getattr(rule, "assertion", None)
    if assertion is not None:
        op_value = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
        if op_value == "implies":
            reqs, c = _literal_requirements(getattr(assertion, "antecedent", None), desired=True)
            out.extend((sid, val, "antecedent") for sid, val in reqs)
            complex_n += c
    guard = getattr(rule, "guard", None)
    if guard is not None:
        reqs, c = _literal_requirements(guard, desired=True)
        out.extend((sid, val, "guard") for sid, val in reqs)
        complex_n += c
    for exc in getattr(rule, "exceptions", ()) or ():
        reqs, c = _literal_requirements(exc, desired=False)
        out.extend((sid, val, "exception") for sid, val in reqs)
        complex_n += c
    return out, complex_n


def sat_antecedent_blocker_diagnostics(
    module: Any,
    premise_expr: Any,
    scenario_text: str,
    conclusion_expr: Any,
    *,
    name_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Explain why direct rules for a SAT/non-entailed target do not fire.

    This does not use the benchmark gold and never changes a solver result.  It
    distinguishes explicit contradiction, open input silence, likely scenario
    mapping near-misses, and unresolved policy-derived intermediates.
    """
    name_map = name_map or {}
    target_symbols = set(_collect_symbol_ids(conclusion_expr))
    premise_values = _premise_literal_assignments(premise_expr)
    rules = tuple(getattr(module, "rules", ()) or ())

    produced_symbols: set[str] = set()
    for rule in rules:
        produced_symbols.update(_collect_symbol_ids(_rule_consequent(rule)))

    counts: dict[str, int] = {
        "satisfied": 0,
        "contradicted": 0,
        "open_input": 0,
        "scenario_near_miss": 0,
        "policy_derived": 0,
        "complex": 0,
    }
    rule_records: list[dict[str, Any]] = []
    for rule in rules:
        consequence = set(_collect_symbol_ids(_rule_consequent(rule)))
        if not (consequence & target_symbols):
            continue
        reqs, complex_n = _rule_dependency_requirements(rule)
        counts["complex"] += complex_n
        local: list[dict[str, Any]] = []
        for sid, desired, source in reqs:
            values = premise_values.get(sid, set())
            if desired in values:
                kind = "satisfied"
            elif (not desired) in values:
                kind = "contradicted"
            elif sid in produced_symbols:
                kind = "policy_derived"
            else:
                overlaps = _unsupported_fragments_overlapping_symbol_ids(
                    ({"text": scenario_text},), (sid,), name_map=name_map,
                )
                kind = "scenario_near_miss" if overlaps else "open_input"
            counts[kind] += 1
            local.append({
                "symbol_id": sid,
                "desired": desired,
                "source": source,
                "kind": kind,
            })
        rule_records.append({
            "rule_id": str(getattr(rule, "rule_id", "")),
            "dependencies": local,
            "complex_terms": complex_n,
        })

    return {
        "target_symbols": sorted(target_symbols),
        "target_rule_count": len(rule_records),
        "counts": counts,
        "rules": rule_records,
    }


def _scenario_grounding_evidence_sentences(
    scenario_text: str,
    symbol_id: str,
    *,
    name_map: dict[str, str] | None = None,
) -> list[str]:
    """Return scenario sentences with strong lexical evidence for one symbol.

    This is candidate generation only. A sentence appearing here does *not* mean
    the proposition is true: thresholds, dates, eligibility, causation and other
    qualifiers still require semantic review.
    """
    from app.policy_builder.discourse import split_sentences  # noqa: PLC0415

    out: list[str] = []
    for sentence in split_sentences(scenario_text or ""):
        text = str(sentence or "").strip()
        if not text:
            continue
        if _unsupported_fragments_overlapping_symbol_ids(
            ({"text": text},), (symbol_id,), name_map=name_map or {},
        ):
            out.append(text)
    return out


def scenario_grounding_review_candidates(
    blocker_diag: dict[str, Any],
    scenario_text: str,
    *,
    name_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Build the narrow SAT-frontier scenario-grounding review set.

    Only dependencies already classified as ``scenario_near_miss`` are reviewed.
    Plain ``open_input`` silence is intentionally excluded: the next LLM call is
    justified only when the source scenario itself contains positive lexical
    evidence for the missing antecedent. Duplicate dependencies shared by several
    target rules are collapsed into one candidate.
    """
    name_map = name_map or {}
    grouped: dict[tuple[str, bool], dict[str, Any]] = {}
    for row in blocker_diag.get("rules") or []:
        rid = str(row.get("rule_id") or "")
        for dep in row.get("dependencies") or []:
            if dep.get("kind") != "scenario_near_miss":
                continue
            sid = str(dep.get("symbol_id") or "")
            if not sid:
                continue
            desired = bool(dep.get("desired"))
            key = (sid, desired)
            rec = grouped.setdefault(key, {
                "candidate_id": f"{sid}:{'true' if desired else 'false'}",
                "symbol_id": sid,
                "desired": desired,
                "proposition": str(name_map.get(sid) or sid),
                "rule_ids": [],
                "dependency_sources": [],
                "evidence_sentences": _scenario_grounding_evidence_sentences(
                    scenario_text, sid, name_map=name_map,
                ),
            })
            if rid and rid not in rec["rule_ids"]:
                rec["rule_ids"].append(rid)
            source = str(dep.get("source") or "")
            if source and source not in rec["dependency_sources"]:
                rec["dependency_sources"].append(source)
    return list(grouped.values())


def build_refine_scenario_grounding_prompt() -> str:
    return """You review whether a scenario explicitly grounds a small set of missing Boolean policy antecedents.

This is a grounding task only. Do not answer the policy question, do not rewrite policy rules, and do not infer facts merely because they would make a rule fire. INPUT.scenario is the only authority for the factual situation. INPUT.grounding_candidates were selected mechanically because a target rule needs that literal, scenario.json did not contain it, and the scenario text has lexical overlap with the proposition. Lexical overlap is only a reason to review; it is NOT evidence that the proposition is true.

For every candidate classify relation as exactly one of:
  - entailed: the scenario explicitly states the requested literal, or states a clear paraphrase with every material qualifier preserved.
  - contradicted: the scenario explicitly states the opposite of the requested literal, again with every material qualifier preserved.
  - not_stated: the scenario is topically related but does not establish either polarity. Use this when a required threshold, date, duration, actor, object, eligibility status, causal relation, prior step, or other qualifier is missing.
  - uncertain: the wording itself is genuinely ambiguous about whether the requested literal follows.

Be conservative. Do not infer legal eligibility/status from descriptive facts. Do not infer a threshold from a merely related quantity. Do not infer a duration-qualified proposition from an event with no qualifying duration. Do not infer causation from co-occurrence. Do not infer that a prior procedural step happened merely because a later problem exists. Do not invent an unstated negative complement.

For entailed or contradicted, evidence MUST be copied exactly from INPUT.scenario (prefer one complete sentence). For not_stated or uncertain, evidence may be empty.

Return JSON only with this exact shape:
{\"schema_version\":\"0.1\",\"decisions\":[{\"candidate_id\":\"<copy>\",\"relation\":\"entailed|contradicted|not_stated|uncertain\",\"evidence\":\"<exact scenario substring or empty>\",\"reason\":\"<brief source-based explanation>\"}]}

Requirements:
- Return exactly one decision for every INPUT grounding candidate and no extras.
- Copy candidate_id exactly.
- Judge the requested polarity in candidate.desired, not just the unsigned proposition.
- Preserve all qualifiers in candidate.proposition. A partial lexical match is not enough.
- Never use the policy question or a desired solver verdict; neither is supplied.
"""


def write_refine_scenario_grounding_bundle(
    bundle_dir: Path,
    *,
    scenario_text: str,
    candidates: list[dict[str, Any]],
    proposal_id: str,
) -> dict[str, Any]:
    """Write one isolated SAT-frontier scenario-grounding review pack."""
    if not candidates:
        raise BenchConfigError("ERROR: scenario-grounding pack requested with no candidates")
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase=SCENARIO_GROUNDING_PHASE,
        system_prompt=build_refine_scenario_grounding_prompt(),
        user_payload={
            "proposal_id": proposal_id,
            "scenario": scenario_text,
            "grounding_candidates": candidates,
        },
        previous_prompt_sha256=(prev_phases.get(SCENARIO_GROUNDING_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, SCENARIO_GROUNDING_PHASE: pack}
    _save_manifest(bundle_dir, manifest)
    return pack


def _validate_scenario_grounding_review(
    payload: Any,
    candidates: list[dict[str, Any]],
    *,
    scenario_text: str,
) -> list[dict[str, Any]]:
    """Validate grounding review against the exact current blocker frontier.

    Semantic/evidence mistakes are fail-soft: the affected decision is downgraded
    to ``uncertain`` so one bad review row cannot discard the benchmark item.
    Candidate-set mismatches remain hard errors because they indicate stale work.
    """
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        raise BenchConfigError(
            "ERROR: refine_scenario_grounding.json must have schema_version='0.1'."
        )
    raw = payload.get("decisions")
    if not isinstance(raw, list):
        raise BenchConfigError(
            "ERROR: refine_scenario_grounding.json must contain a decisions array."
        )
    expected = {str(c.get("candidate_id") or "") for c in candidates}
    if len(expected) != len(candidates):
        raise BenchConfigError("ERROR: duplicate internal scenario-grounding candidate ids.")
    by_id = {str(c.get("candidate_id") or ""): c for c in candidates}
    allowed = {"entailed", "contradicted", "not_stated", "uncertain"}
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BenchConfigError(
                f"ERROR: scenario-grounding decision #{index + 1} must be an object."
            )
        cid = str(item.get("candidate_id") or "")
        if cid not in expected:
            raise BenchConfigError(
                f"ERROR: stale/unknown scenario-grounding candidate_id {cid!r}."
            )
        if cid in seen:
            raise BenchConfigError(
                f"ERROR: duplicate scenario-grounding decision for {cid!r}."
            )
        seen.add(cid)
        relation = str(item.get("relation") or "")
        if relation not in allowed:
            raise BenchConfigError(
                f"ERROR: invalid scenario-grounding relation {relation!r} for {cid}."
            )
        evidence = str(item.get("evidence") or "").strip()
        warning = ""
        if relation in {"entailed", "contradicted"}:
            if not evidence:
                warning = f"{relation} requires exact scenario evidence"
            elif evidence not in scenario_text:
                warning = f"{relation} evidence is not an exact substring of scenario"
        if warning:
            relation = "uncertain"
        candidate = by_id[cid]
        out.append({
            "candidate_id": cid,
            "symbol_id": candidate["symbol_id"],
            "desired": bool(candidate["desired"]),
            "relation": relation,
            "evidence": evidence,
            "reason": str(item.get("reason") or "").strip(),
            "validation_warning": warning,
        })
    missing = sorted(expected - seen)
    if missing:
        raise BenchConfigError(
            "ERROR: scenario-grounding review omitted candidate(s): " + ", ".join(missing)
        )
    return out


def build_scenario_grounding_preview(
    premise_expr: Any,
    decisions: list[dict[str, Any]],
    *,
    expr_cls: Any,
) -> dict[str, Any]:
    """Add reviewed explicit literals to a temporary premise for dry-run only."""
    premise_dict = premise_expr.model_dump() if hasattr(premise_expr, "model_dump") else dict(premise_expr)
    existing = _premise_literal_assignments(premise_dict)
    requested: dict[str, set[bool]] = {}
    accepted: list[dict[str, Any]] = []
    for decision in decisions:
        relation = decision.get("relation")
        if relation not in {"entailed", "contradicted"}:
            continue
        sid = str(decision.get("symbol_id") or "")
        if not sid:
            continue
        desired = bool(decision.get("desired"))
        value = desired if relation == "entailed" else not desired
        requested.setdefault(sid, set()).add(value)
        accepted.append({**decision, "assignment": value})

    conflicts = sorted(
        sid for sid, values in requested.items()
        if len(values) > 1 or any((not value) in existing.get(sid, set()) for value in values)
    )
    terms = [
        term for term in _top_level_premise_terms(premise_dict)
        if not (term.get("op") == "bool" and term.get("bool_value") is True)
    ]
    added: list[dict[str, Any]] = []
    for sid, values in requested.items():
        if sid in conflicts:
            continue
        value = next(iter(values))
        if value in existing.get(sid, set()):
            continue
        literal = {"op": "ref", "symbol_id": sid}
        if not value:
            literal = {"op": "not", "arg": literal}
        terms.append(literal)
        added.append({"symbol_id": sid, "value": value})
    if not terms:
        new_dict = {"op": "bool", "bool_value": True}
    elif len(terms) == 1:
        new_dict = terms[0]
    else:
        new_dict = {"op": "and", "args": terms}
    return {
        "premise": expr_cls.model_validate(new_dict),
        "added": added,
        "accepted": accepted,
        "conflicts": conflicts,
        "changed": bool(added),
    }


def _top_level_premise_terms(premise_expr: Any) -> list[dict[str, Any]]:
    if not isinstance(premise_expr, dict):
        try:
            premise_expr = premise_expr.model_dump()
        except Exception:
            return []
    if premise_expr.get("op") == "and":
        return [x for x in (premise_expr.get("args") or []) if isinstance(x, dict)]
    return [premise_expr] if premise_expr else []


def _premise_without_term(terms: list[dict[str, Any]], index: int) -> dict[str, Any]:
    kept = [term for i, term in enumerate(terms) if i != index]
    if not kept:
        return {"op": "bool", "bool_value": True}
    if len(kept) == 1:
        return kept[0]
    return {"op": "and", "args": kept}


def premise_core_grounding_diagnostics(
    *,
    claim: Any,
    premise_expr: Any,
    scenario_text: str,
    module: Any,
    verify_module: Any,
    verify_claim_fn: Any,
    original_finding: Any,
    expr_cls: Any,
    timeout_ms: int,
) -> dict[str, Any]:
    """Counterfactually identify load-bearing scenario terms and grounding risk.

    Removing one top-level premise term and re-verifying approximates a premise
    core without changing the real verdict.  Grounding is a conservative lexical
    diagnostic only; a weak mark is a review signal, never a rejection.
    """
    terms = _top_level_premise_terms(premise_expr)
    vocab = {
        "symbols": [
            {
                "symbol_id": getattr(d, "symbol_id", ""),
                "name": getattr(d, "name", ""),
                "description": getattr(d, "description", ""),
            }
            for d in getattr(module, "declarations", ()) or ()
            if getattr(d, "symbol_id", None)
        ]
    }
    original_value = _finding_value(original_finding)
    records: list[dict[str, Any]] = []
    for index, term in enumerate(terms):
        # A literal TRUE carries no scenario information and cannot be useful to
        # audit as a premise fact.
        if term.get("op") == "bool" and term.get("bool_value") is True:
            continue
        symbols = sorted(_conclusion_symbol_ids(term))
        grounded_symbols = [
            sid for sid in symbols
            if _premise_sink_grounded_in_scenario(sid, scenario_text, vocab)
        ]
        try:
            reduced = expr_cls.model_validate(_premise_without_term(terms, index))
            candidate_claim = claim.model_copy(update={"premise": reduced})
            candidate = verify_claim_fn(
                claim=candidate_claim,
                module=verify_module,
                timeout_ms=timeout_ms,
                smt_dump_session=None,
            )
            changed = _finding_value(candidate.finding) != original_value
            candidate_value = _finding_value(candidate.finding)
        except Exception as exc:  # diagnostic only
            changed = False
            candidate_value = f"ERROR:{type(exc).__name__}"
        records.append({
            "index": index,
            "symbols": symbols,
            "grounded_symbols": grounded_symbols,
            "grounded": bool(symbols) and len(grounded_symbols) == len(symbols),
            "load_bearing": changed,
            "finding_without": candidate_value,
        })
    return {
        "terms": records,
        "load_bearing": sum(1 for r in records if r["load_bearing"]),
        "load_bearing_weak_grounding": sum(
            1 for r in records if r["load_bearing"] and not r["grounded"]
        ),
    }


_ACTION_NEIGHBOR_DROP = frozenset({
    "you", "your", "their", "the", "a", "an", "to", "of", "for", "with",
    "usually", "normally", "generally", "typically", "something", "someone",
    "more", "less", "than", "ago", "before", "after", "only", "if", "when",
    "unless", "provided", "that", "about", "may", "must", "not", "can", "cannot",
})


def _action_neighbor_tokens(label: str) -> list[str]:
    return [tok for tok in _label_tokens(label) if tok not in _ACTION_NEIGHBOR_DROP and not _is_number_token(tok)]


def _token_fuzzy_equal(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) < 5 or len(b) < 5:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.82


def _fuzzy_token_overlap(a: list[str], b: list[str]) -> tuple[int, float]:
    if not a or not b:
        return 0, 0.0
    used: set[int] = set()
    matches = 0
    for left in a:
        for index, right in enumerate(b):
            if index in used:
                continue
            if _token_fuzzy_equal(left, right):
                used.add(index)
                matches += 1
                break
    return matches, matches / max(1, min(len(a), len(b)))


def action_neighbor_diagnostics(module: Any, conclusion_expr: Any) -> list[dict[str, Any]]:
    """Find possible restrictions/prohibitions detached onto another action stem.

    This is intentionally a detector, not a rewrite.  It requires a different
    action_id plus lexical predicate evidence and a restriction-like modality or
    relation.  False positives only create a log warning; they never affect Z3.
    """
    decl_by_sid = {
        str(getattr(d, "symbol_id", "")): d
        for d in getattr(module, "declarations", ()) or ()
        if getattr(d, "symbol_id", None)
    }
    queried = [sid for sid in _collect_symbol_ids(conclusion_expr) if sid in decl_by_sid]
    if not queried:
        return []

    rule_rows: list[tuple[Any, str, Any]] = []
    for rule in getattr(module, "rules", ()) or ():
        for sid in _collect_symbol_ids(_rule_consequent(rule)):
            decl = decl_by_sid.get(sid)
            if decl is not None:
                rule_rows.append((rule, sid, decl))

    warnings_out: list[dict[str, Any]] = []
    for qsid in queried:
        qdecl = decl_by_sid[qsid]
        q_action_id = str(getattr(qdecl, "action_id", "") or "")
        qlabel = str(getattr(qdecl, "name", "") or qsid)
        qtoks = _action_neighbor_tokens(qlabel)
        for rule, sid, decl in rule_rows:
            if sid == qsid:
                continue
            action_id = str(getattr(decl, "action_id", "") or "")
            if q_action_id and action_id and q_action_id == action_id:
                continue  # already linked; not detached
            modality = str(getattr(decl, "modality", "") or "")
            relation = str(getattr(rule, "source_relation", "") or "")
            restriction_like = (
                modality == "must_not"
                or relation in {"prohibits", "necessary"}
                or bool(getattr(rule, "exceptions", ()) or ())
            )
            if not restriction_like:
                continue
            label = str(getattr(decl, "name", "") or sid)
            ntoks = _action_neighbor_tokens(label)
            matches, coverage = _fuzzy_token_overlap(qtoks, ntoks)
            # One strong predicate-family match is enough to surface a detached
            # restriction candidate; two matches are required when coverage is
            # otherwise weak.  Diagnostic only, so this errs toward recall.
            if matches < 1 or (matches == 1 and coverage < 0.34):
                continue
            warnings_out.append({
                "query_symbol": qsid,
                "query_action_id": q_action_id,
                "neighbor_symbol": sid,
                "neighbor_action_id": action_id,
                "rule_id": str(getattr(rule, "rule_id", "")),
                "relation": relation,
                "modality": modality,
                "matched_tokens": matches,
                "coverage": round(coverage, 3),
            })
    # Stable de-duplication in case several rule shapes expose the same neighbor.
    seen: set[tuple[str, str, str]] = set()
    unique: list[dict[str, Any]] = []
    for row in warnings_out:
        key = (row["query_symbol"], row["neighbor_symbol"], row["rule_id"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique



_ACTION_IDENTITY_LIGHT_VERBS = frozenset({
    "be", "become", "able", "make", "do", "get", "have", "take",
})
_ACTION_IDENTITY_EXTRA_DROP = frozenset({"as"})
_ACTION_IDENTITY_CONTRAST_PREFIXES = ("de", "dis", "un", "non", "re")


def _ordered_action_tokens(label: str) -> list[str]:
    raw = re.sub(r"[^a-z0-9\\s]+", " ", (label or "").lower()).split()
    return [
        tok for tok in raw
        if tok
        and tok not in _STOPWORDS
        and tok not in _ACTION_NEIGHBOR_DROP
        and tok not in _ACTION_IDENTITY_EXTRA_DROP
        and not _is_number_token(tok)
    ]


def _action_identity_core_tokens(label: str) -> list[str]:
    """Ordered content tokens for proposing semantic action-identity pairs."""
    return [tok for tok in _ordered_action_tokens(label) if tok not in _ACTION_IDENTITY_LIGHT_VERBS]


def _action_identity_predicate_token(label: str) -> str | None:
    toks = _ordered_action_tokens(label)
    for tok in toks:
        if tok not in _ACTION_IDENTITY_LIGHT_VERBS:
            return tok
    return toks[0] if toks else None


def _identity_token_equal(a: str, b: str) -> bool:
    if a == b:
        return True
    # Fuzzy spelling must not collapse morphologically opposed/directional acts
    # such as register/deregister, approve/disapprove, connect/disconnect, or
    # apply/reapply. These are precisely the dangerous action-identity errors.
    for prefix in _ACTION_IDENTITY_CONTRAST_PREFIXES:
        if len(a) >= len(prefix) + 3 and a == prefix + b:
            return False
        if len(b) >= len(prefix) + 3 and b == prefix + a:
            return False
    return _token_fuzzy_equal(a, b)


def _identity_token_overlap(a: list[str], b: list[str]) -> tuple[int, float]:
    if not a or not b:
        return 0, 0.0
    used: set[int] = set()
    matches = 0
    for left in a:
        for index, right in enumerate(b):
            if index in used:
                continue
            if _identity_token_equal(left, right):
                used.add(index)
                matches += 1
                break
    return matches, matches / max(1, min(len(a), len(b)))


def _provenance_gap(left: Any, right: Any) -> int | None:
    """Smallest same-span character gap between two provenance-bearing objects."""
    left_refs = tuple(getattr(left, "provenance", ()) or ())
    right_refs = tuple(getattr(right, "provenance", ()) or ())
    gaps: list[int] = []
    for a in left_refs:
        for b in right_refs:
            if str(getattr(a, "span_id", "")) != str(getattr(b, "span_id", "")):
                continue
            a0, a1 = int(getattr(a, "start", 0)), int(getattr(a, "end", 0))
            b0, b1 = int(getattr(b, "start", 0)), int(getattr(b, "end", 0))
            if a1 < b0:
                gaps.append(b0 - a1)
            elif b1 < a0:
                gaps.append(a0 - b1)
            else:
                gaps.append(0)
    return min(gaps) if gaps else None


def _source_excerpts(obj: Any, policy_text: str, *, max_chars: int = 700) -> list[str]:
    """Recover exact source slices for a declaration/rule when offsets are available."""
    out: list[str] = []
    for ref in tuple(getattr(obj, "provenance", ()) or ()):
        try:
            start = max(0, int(getattr(ref, "start", 0)))
            end = min(len(policy_text), int(getattr(ref, "end", 0)))
        except Exception:
            continue
        if end <= start:
            continue
        text = policy_text[start:end].strip()
        if not text:
            continue
        if len(text) > max_chars:
            text = text[: max_chars - 1].rstrip() + "…"
        if text not in out:
            out.append(text)
    return out


def action_identity_refinement_candidates(
    module: Any,
    conclusion_expr: Any,
    *,
    finding_value: str,
    policy_text: str = "",
) -> list[dict[str, Any]]:
    """Propose small, verifier-local action-identity pairs for LLM review.

    This is a *candidate generator only*.  It never rewrites declarations or
    rules and never changes a verdict.  A pair is proposed only when the current
    queried action has a different action_id and either:

    * a restriction-like neighbor has predicate/object evidence (with a narrow
      source-proximity escape hatch for lexical nominalizations), or
    * a SAT/non-entailed query has a close alternate outcome with strong shared
      action content.

    The thresholds are intentionally stricter than ``action_neighbor_diagnostics``
    because these rows will be sent to an LLM in the next refinement phase.
    """
    decl_by_sid = {
        str(getattr(d, "symbol_id", "")): d
        for d in getattr(module, "declarations", ()) or ()
        if getattr(d, "symbol_id", None)
    }
    queried = [
        sid for sid in _collect_symbol_ids(conclusion_expr)
        if sid in decl_by_sid and getattr(decl_by_sid[sid], "action_id", None)
    ]
    if not queried:
        return []

    rules = tuple(getattr(module, "rules", ()) or ())
    from app.dsl.renderer import render_rule  # noqa: PLC0415
    name_map = {
        str(getattr(d, "symbol_id", "")): str(getattr(d, "name", "") or getattr(d, "symbol_id", ""))
        for d in getattr(module, "declarations", ()) or ()
        if getattr(d, "symbol_id", None)
    }

    def render_identity_rule(rule: Any) -> str:
        try:
            return render_rule(rule, name_map)
        except Exception:
            return f"RULE {getattr(rule, 'rule_id', '?')} {getattr(rule, 'name', '')}: {getattr(rule, 'assertion', '')}"

    rules_by_sid: dict[str, list[Any]] = {}
    for rule in rules:
        for sid in _collect_symbol_ids(_rule_consequent(rule)):
            if sid in decl_by_sid:
                rules_by_sid.setdefault(sid, []).append(rule)

    sat = str(finding_value) == "SATISFIABLE_BUT_NOT_ENTAILED"
    rows: list[dict[str, Any]] = []
    for qsid in queried:
        qdecl = decl_by_sid[qsid]
        q_action_id = str(getattr(qdecl, "action_id", "") or "")
        qlabel = str(getattr(qdecl, "name", "") or qsid)
        qcore = _action_identity_core_tokens(qlabel)
        qpred = _action_identity_predicate_token(qlabel)
        qrules = rules_by_sid.get(qsid, [])

        for nsid, ndecl in decl_by_sid.items():
            if nsid == qsid or not getattr(ndecl, "action_id", None):
                continue
            n_action_id = str(getattr(ndecl, "action_id", "") or "")
            if q_action_id and n_action_id == q_action_id:
                continue
            nrules = rules_by_sid.get(nsid, [])
            if not nrules:
                continue

            nlabel = str(getattr(ndecl, "name", "") or nsid)
            ncore = _action_identity_core_tokens(nlabel)
            npred = _action_identity_predicate_token(nlabel)
            shared, coverage = _identity_token_overlap(qcore, ncore)
            predicate_match = bool(qpred and npred and _identity_token_equal(qpred, npred))

            # Evaluate each neighbor rule because a single symbol can be emitted
            # by both an ordinary grant and a restriction-shaped rule.
            for rule in nrules:
                modality = str(getattr(ndecl, "modality", "") or "")
                relation = str(getattr(rule, "source_relation", "") or "")
                restriction_like = (
                    modality == "must_not"
                    or relation == "necessary"
                    or bool(getattr(rule, "exceptions", ()) or ())
                )
                gaps = [g for qr in qrules if (g := _provenance_gap(qr, rule)) is not None]
                source_gap = min(gaps) if gaps else _provenance_gap(qdecl, rule)

                trigger: str | None = None
                # Strong shared content is enough.  The source-proximity branch
                # exists for nominalizations such as complain/complaint where
                # temporal wording can swamp the object tokens.
                if restriction_like:
                    if shared >= 2 and coverage >= 0.50:
                        trigger = "detached_restriction"
                    elif predicate_match and shared >= 1 and source_gap is not None and source_gap <= 600:
                        trigger = "detached_restriction"
                if trigger is None and sat and not restriction_like:
                    if shared >= 2 and coverage >= 0.55:
                        trigger = "alternate_sink"

                if trigger is None:
                    continue

                rows.append({
                    "trigger": trigger,
                    "query_symbol": qsid,
                    "query_action_id": q_action_id,
                    "query_label": qlabel,
                    "query_modality": str(getattr(qdecl, "modality", "") or ""),
                    "neighbor_symbol": nsid,
                    "neighbor_action_id": n_action_id,
                    "neighbor_label": nlabel,
                    "neighbor_rule_id": str(getattr(rule, "rule_id", "")),
                    "neighbor_relation": relation,
                    "neighbor_modality": modality,
                    "shared_tokens": shared,
                    "coverage": round(coverage, 3),
                    "predicate_match": predicate_match,
                    "source_gap": source_gap,
                    "query_source": list(dict.fromkeys(
                        text for qr in qrules for text in _source_excerpts(qr, policy_text)
                    )),
                    "neighbor_source": _source_excerpts(rule, policy_text),
                    "query_rules": [render_identity_rule(qr) for qr in qrules],
                    "neighbor_rule": render_identity_rule(rule),
                })

    # One semantic review decision per symbol pair. A pair can qualify through
    # both paths (for example a close SAT alternate that is also restriction-
    # shaped); prefer detached_restriction because it is the safety-critical
    # reason for reviewing identity, then strongest lexical evidence.
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["query_symbol"], row["neighbor_symbol"])
        rank = (
            int(row["trigger"] == "detached_restriction"),
            int(row["shared_tokens"]),
            float(row["coverage"]),
            -(row["source_gap"] if row["source_gap"] is not None else 10**9),
        )
        old = best.get(key)
        if old is None:
            best[key] = row
            continue
        old_rank = (
            int(old["trigger"] == "detached_restriction"),
            int(old["shared_tokens"]),
            float(old["coverage"]),
            -(old["source_gap"] if old["source_gap"] is not None else 10**9),
        )
        if rank > old_rank:
            best[key] = row
    return sorted(best.values(), key=lambda r: (r["query_symbol"], r["trigger"], r["neighbor_symbol"]))


def annotate_action_identity_effect_relevance(
    candidates: list[dict[str, Any]],
    *,
    claim: Any,
    verify_module: Any,
    verify_claim_fn: Any,
    expr_cls: Any,
    timeout_ms: int,
) -> list[dict[str, Any]]:
    """Annotate whether the current premise entails each neighboring proposition.

    This is a deterministic *effect* gate, not a semantic-identity test.  For an
    alternate sink, aliasing a neighbor that is not already entailed cannot turn
    the current SAT result into VALID.  Likewise, a detached restriction that is
    merely possible but not forced by the current premise cannot constrain the
    current verdict.  We therefore allow only premise-entailed neighbors to
    affect the action-identity dry-run or to trigger constrained-action CAR
    repair.  Candidate generation itself remains unchanged so existing filled
    v0.2 reviews stay applicable to current bundles.
    """
    out: list[dict[str, Any]] = []
    for row in candidates:
        enriched = dict(row)
        sid = str(row.get("neighbor_symbol") or "")
        finding = "ERROR"
        error = ""
        try:
            neighbor_expr = expr_cls.model_validate({"op": "ref", "symbol_id": sid})
            neighbor_claim = claim.model_copy(update={"conclusion": neighbor_expr})
            result = verify_claim_fn(
                claim=neighbor_claim,
                module=verify_module,
                timeout_ms=timeout_ms,
                smt_dump_session=None,
            )
            finding = _finding_value(result.finding)
        except Exception as exc:  # diagnostic/refinement gating only
            error = f"{type(exc).__name__}: {exc}"
        enriched["neighbor_entailment_finding"] = finding
        enriched["effect_relevant"] = finding == "VALID"
        if error:
            enriched["neighbor_entailment_error"] = error
        out.append(enriched)
    return out


def select_action_identity_review_candidates(
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return the small, effect-relevant frontier worth semantic identity review.

    The two triggers have asymmetric risk:

    * detached_restriction is safety-oriented, so any premise-entailed
      restriction candidate survives for semantic review;
    * alternate_sink can create a new positive proof, so require the neighbor to
      be premise-entailed *and* to have the same modality and a compatible
      predicate before spending an LLM decision on it.

    This is only a review/frontier filter.  It does not change solver semantics.
    """
    out: list[dict[str, Any]] = []
    for row in candidates:
        if row.get("effect_relevant") is not True:
            continue
        trigger = str(row.get("trigger") or "")
        if trigger == "detached_restriction":
            out.append(row)
            continue
        if trigger != "alternate_sink":
            continue
        qmod = str(row.get("query_modality") or "")
        nmod = str(row.get("neighbor_modality") or "")
        if qmod and nmod and qmod != nmod:
            continue
        if not bool(row.get("predicate_match")):
            continue
        out.append(row)
    return out


def verification_relevant_symbol_ids(
    module: Any,
    result: Any,
    conclusion_expr: Any,
) -> set[str]:
    """Symbols on the conclusion and verifier-localized policy rules.

    Used only to decide which scenario leftovers are worth refinement. It does
    not affect solver semantics or select a benchmark answer.
    """
    out = set(_collect_symbol_ids(conclusion_expr))
    evidence = getattr(result, "evidence", None)
    rule_ids = set()
    if evidence is not None:
        rule_ids.update(str(x) for x in (getattr(evidence, "suspect_rule_ids", ()) or ()))
        rule_ids.update(str(x) for x in (getattr(evidence, "sufficient_rule_ids", ()) or ()))
    if not rule_ids:
        return out
    for rule in getattr(module, "rules", ()) or ():
        if str(getattr(rule, "rule_id", "") or "") not in rule_ids:
            continue
        for attr in ("guard", "assertion"):
            expr = getattr(rule, attr, None)
            if expr is not None:
                out.update(_collect_symbol_ids(expr))
        for expr in getattr(rule, "exceptions", ()) or ():
            out.update(_collect_symbol_ids(expr))
    return out


def infer_outcome_symbols(module: Any) -> list[str]:
    """Compatibility name: every declared Boolean atom is queryable.

    Being a rule input, a member of a cycle, or an unasserted fact does not
    remove a symbol from the paper's closed query vocabulary.
    """
    out = []
    for declaration in module.declarations:
        sid = getattr(declaration, "symbol_id", None)
        sort = getattr(getattr(declaration, "sort", None), "kind", "Bool")
        if sid and str(getattr(sort, "value", sort)) == "Bool":
            out.append(sid)
    return out



def infer_initial_outcome_symbols(module: Any) -> list[str]:
    """Initial question candidates: only source-backed rule outputs.

    This deliberately mirrors the smaller candidate shape used by the older,
    higher-precision experiments. Generated modal closure siblings are declared
    in the module but are NOT duplicated into this list. A compact modal-family
    map (``initial_modal_families``) exposes those sibling ids only for the same
    source-backed action, so deontic queries still work without turning every
    source action into three full candidates.

    Candidate construction is structural and question-blind.
    """
    declared_order: list[str] = []
    declared: set[str] = set()
    for declaration in getattr(module, "declarations", ()) or ():
        sid = getattr(declaration, "symbol_id", None)
        sort = getattr(getattr(declaration, "sort", None), "kind", "Bool")
        if sid and str(getattr(sort, "value", sort)) == "Bool":
            declared_order.append(str(sid))
            declared.add(str(sid))

    source_backed: set[str] = set()
    for rule in getattr(module, "rules", ()) or ():
        assertion = getattr(rule, "assertion", None)
        if assertion is None:
            continue
        op = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
        consequent = getattr(assertion, "consequent", None) if op == "implies" else assertion
        if consequent is not None:
            source_backed.update(_collect_symbol_ids(consequent))

    return [sid for sid in declared_order if sid in source_backed and sid in declared]


def initial_modal_families(module: Any, source_candidates: list[str]) -> list[dict[str, Any]]:
    """Compact modal-family metadata for source-backed action candidates.

    One entry per deontic action stem. ``source_symbols`` identifies which
    modalities were actually asserted by policy rules. ``query_symbols`` lists
    the declared sibling proposition ids the question compiler may use for the
    *same action* according to the question's speech act. No new policy rule is
    implied by this map; solver axioms determine relationships between modalities.
    """
    declared: dict[str, Any] = {
        str(getattr(d, "symbol_id")): d
        for d in getattr(module, "declarations", ()) or ()
        if getattr(d, "symbol_id", None)
    }
    by_stem: dict[str, list[str]] = {}
    stem_order: list[str] = []
    for sid in source_candidates:
        split = _deontic_split(sid)
        if split is None:
            continue
        _modality, stem = split
        if stem not in by_stem:
            by_stem[stem] = []
            stem_order.append(stem)
        by_stem[stem].append(sid)

    out: list[dict[str, Any]] = []
    for stem in stem_order:
        query_symbols: dict[str, str] = {}
        for modality, prefix in (
            ("permission", "may_"),
            ("obligation", "must_"),
            ("prohibition", "must_not_"),
        ):
            sid = f"{prefix}{stem}"
            if sid in declared:
                query_symbols[modality] = sid
        first_decl = declared.get(by_stem[stem][0])
        raw_name = str(getattr(first_decl, "name", "") or stem.replace("_", " ")).strip()
        neutral_name = re.sub(r"^(?:must\s+not|must|may)\s+", "", raw_name, flags=re.I).strip()
        out.append({
            "action_stem": stem,
            "action_name": neutral_name or stem.replace("_", " "),
            "source_symbols": list(by_stem[stem]),
            "query_symbols": query_symbols,
        })
    return out

def _filter_policy_vocabulary(
    vocabulary: dict[str, Any],
    symbol_ids: set[str] | list[str] | tuple[str, ...],
    *,
    keep_groups: bool = True,
) -> dict[str, Any]:
    """Return a schema-preserving vocabulary restricted to selected symbols."""
    wanted = set(symbol_ids)
    symbols = [s for s in vocabulary.get("symbols", []) if s.get("symbol_id") in wanted]
    enum_ids = {
        ((s.get("sort") or {}).get("enum_id"))
        for s in symbols
        if (s.get("sort") or {}).get("enum_id")
    }
    aliases = [
        a for a in vocabulary.get("aliases", [])
        if a.get("target_symbol_id") in wanted
    ]
    return {
        "enums": [e for e in vocabulary.get("enums", []) if e.get("enum_id") in enum_ids],
        "symbols": symbols,
        "aliases": aliases,
        "groups": list(vocabulary.get("groups", [])) if keep_groups else [],
    }


def initial_scenario_vocabulary(module: Any, vocabulary: dict[str, Any]) -> dict[str, Any]:
    """Question-blind factual vocabulary for the initial scenario pass.

    Keep non-modal facts and any symbol that actually occurs in a rule premise,
    guard, or exception.  Drop unrelated generated modal closure siblings.  A
    later refinement pass may deliberately widen this if a verifier-localized
    issue requires it.
    """
    wanted: set[str] = set()
    for symbol in vocabulary.get("symbols", []):
        sid = str(symbol.get("symbol_id") or "")
        if sid and _deontic_split(sid) is None:
            wanted.add(sid)
    for rule in getattr(module, "rules", ()) or ():
        assertion = getattr(rule, "assertion", None)
        if assertion is not None:
            op = str(getattr(getattr(assertion, "op", None), "value", getattr(assertion, "op", "")))
            if op == "implies" and getattr(assertion, "antecedent", None) is not None:
                wanted.update(_collect_symbol_ids(assertion.antecedent))
        guard = getattr(rule, "guard", None)
        if guard is not None:
            wanted.update(_collect_symbol_ids(guard))
        for exc in getattr(rule, "exceptions", ()) or ():
            wanted.update(_collect_symbol_ids(exc))
    return _filter_policy_vocabulary(vocabulary, wanted, keep_groups=True)


def initial_question_vocabulary(
    vocabulary: dict[str, Any], outcome_candidates: list[str]
) -> dict[str, Any]:
    """Vocabulary shown to the initial question compiler."""
    return _filter_policy_vocabulary(vocabulary, set(outcome_candidates), keep_groups=True)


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

    This prevents a generic bug class where a candidate's symbol name looks
    close to the question while the governing rule has a materially narrower
    actor, condition, object, or exception. The question compiler therefore
    sees the structured rule context rather than matching on a bare id alone.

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
                rendered = render_rule(rule, name_map)
                quote = getattr(rule, "source_quote", None)
                if quote:
                    rendered += "\nCAR SOURCE QUOTE (translation evidence): " + json.dumps(quote, ensure_ascii=False)
                context[sid].append(rendered)

    return _dedupe_repeated_rule_text({sid: rules for sid, rules in context.items() if rules})


def _necessity_components(assertion: Any) -> tuple[Any, Any] | None:
    """Legacy structural helper for tests/diagnostics only.

    ``necessity_implies(X, Y)`` normally emits ``¬X → ¬Y`` and this helper
    recovers ``(X, Y)`` from that exact shape.  The pipeline does *not* use
    shape to decide relation identity: a Rule is treated as necessity only
    when its explicit ``source_relation/source_condition/source_outcome``
    provenance says so.  That is required for negative-polarity necessity,
    whose assertion can be ``X → ¬Y`` and is not safely identifiable by shape.
    """
    if getattr(assertion, "op", None) is None or assertion.op.value != "implies":
        return None
    ant, cons = assertion.antecedent, assertion.consequent
    if ant is None or cons is None:
        return None
    if ant.op.value != "not" or cons.op.value != "not":
        return None
    return ant.arg, cons.arg


def _necessity_components_for_rule(rule: Any) -> tuple[Any, Any] | None:
    """Return explicit necessity provenance as ``(guard, outcome)``.

    Relation identity is metadata, not a logical-shape heuristic and not a
    ``rule_id`` naming convention.  Missing provenance therefore means the
    rule is not eligible for necessity-specific diagnostics.
    """
    if getattr(rule, "source_relation", None) != "necessary":
        return None
    condition = getattr(rule, "source_condition", None)
    outcome = getattr(rule, "source_outcome", None)
    if condition is None or outcome is None:
        return None
    return condition, outcome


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

    Only explicit source relation/condition/outcome provenance is recognized.
    Rules without that provenance are skipped; assertion shape and rule IDs
    are intentionally not used to infer relation identity.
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
# uses verifier-attributed Evidence.suspect_rule_ids / suspect_rule_reasons
# (SAT-counterexample analysis in app.verifier.verification._find_suspect_rules)
# to identify rules worth re-checking. Necessity remains advisory. A failed
# load-bearing fragmentation check in --fragmentation-gate abstain mode creates
# policy-local refine_car targets for exactly the implicated rule group.


def build_refine_car_prompt() -> str:
    """System prompt for targeted CAR refinement.

    Targets are policy-local only. The selector may have been informed by a
    verifier run, but this prompt never receives benchmark gold, scenario text,
    or question text.
    """
    from app.llm.services import (
        CONDITION_SCOPE_GUIDANCE, _STRUCTURED_CAR_CONTRACT,
        render_car_atom_list_json_schema,
    )
    return (
        "You are revising an ALREADY-FORMALIZED policy encoding (CAR atoms) "
        "in response to a small set of policy-local refinement targets.\n\n"
        "INPUT contains:\n"
        "  - policy_text: the original policy source text used for formalization.\n"
        "  - existing_atoms: the exact full {\"atoms\":[...]} object previously "
        "submitted for policy formalization.\n"
        "  - refine_targets. A target is either:\n"
        "      {\"target_type\":\"rule\",\"rule_id\":...,\"reason\":...}\n"
        "    or\n"
        "      {\"target_type\":\"unsupported_fragment\",\"text\":...,\"reason\":...}.\n"
        "No scenario, question, gold answer, or desired verdict is supplied. "
        "Use policy_text as the semantic authority; existing_atoms show the current "
        "encoding and refine_targets identify where to inspect first.\n\n"
        "For a rule target, find the atom(s) responsible for that deterministic "
        "rule_id and inspect condition, guard, exceptions, relation direction, "
        "actor, and modality. SAT-countermodel targets often mean a condition was "
        "encoded too narrowly or a prerequisite was attached to the wrong outcome. "
        "A fragmentation target means several single-condition rules share one "
        "outcome and a load-bearing proof changes if those conditions are read "
        "conjunctively. Re-read the shared source/list scope and canonicalize the "
        "group into ONE compound-condition CAR atom for that outcome: use OR when "
        "the source gives genuine alternatives/independent routes, and AND when all "
        "conditions are jointly required. This removes the structural ambiguity "
        "instead of leaving several indistinguishable single-condition grants.\n\n"
        "For an unsupported_fragment target, find the exact unsupported atom. "
        "Re-read its source wording represented by text. If the CAR schema CAN "
        "faithfully express it, replace that unsupported atom with supported CAR "
        "atom(s). If it truly cannot be represented without changing meaning, "
        "leave it unsupported. Unsupported is not a convenience escape hatch.\n\n"
        "Eligibility guidance:\n"
        "  - Use the same eligibility-force contract as initial CAR extraction. "
        "Tentative language such as 'may be eligible', 'may be able to', or "
        "'could get' is not itself a definite grant. Preserve it as unsupported "
        "unless another source-backed definite clause establishes the permission "
        "and ALL its source-backed conditions are represented. A benefit section "
        "or a list of necessary eligibility criteria alone does not establish "
        "a sufficient grant.\n"
        "  - Pure speculation with no governed policy outcome remains unsupported.\n"
        "  - 'To qualify for X, C must hold' normally makes C a necessary condition "
        "for X; it is not automatically an obligation to make C true.\n"
        "  - Conditional syntax belongs in condition/guard/exceptions, never inside "
        "the action label. If a targeted action still contains if/when/unless/only-if, "
        "recover that qualifier from its retained source wording and encode the logical "
        "relation explicitly.\n"
        "  - Restore inherited list scope. For a synthetic policy sentence 'A "
        "resident may obtain a tool rebate if: trained; or supervised', the two "
        "list items are alternatives enabling the SAME outcome. When an introduction "
        "states that all listed prerequisites are required, preserve an AND condition. Do not mark a list "
        "unsupported merely because its modal force appears in the introduction.\n\n"
        "Keep the governed outcome stable across eligibility paragraphs and the "
        "permission they support. Avoid opaque actions such as 'be eligible' when "
        "the source clearly names the concrete outcome; also do not collapse "
        "genuinely different outcomes into one label.\n\n"
        "Revise ONLY targeted atom(s). Leave every other atom unchanged, except for "
        "an additional clear source-faithful error discovered while checking the target. "
        "Do not make stylistic rewrites. "
        "Return the FULL corrected atom list, not a diff. Write JSON only into "
        "refine_car.json — no markdown or commentary. "
        "Preserve/revise the full scope_definitions when present; never discard them.\n"
        + _STRUCTURED_CAR_CONTRACT
        + CONDITION_SCOPE_GUIDANCE.replace("INPUT.text", "INPUT.policy_text")
        + "\n" + render_car_atom_list_json_schema()
    )


def identify_refine_targets(
    *,
    suspect_rule_ids: tuple[str, ...] = (),
    suspect_rule_reasons: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """Turn verifier-attributed suspect rules into policy-local targets."""
    suspect_rule_reasons = suspect_rule_reasons or {}
    targets: dict[str, str] = {}
    for rid in suspect_rule_ids:
        reason = suspect_rule_reasons.get(rid, "")
        targets[rid] = (
            "Suspect (SAT counterexample): shares a symbol with the "
            "candidate conclusion but did not fire in a witness where the "
            "conclusion was false"
            + (f" — {reason}." if reason else ".")
        )
    return [
        {"target_type": "rule", "rule_id": rid, "reason": reason}
        for rid, reason in targets.items()
    ]


def identify_action_identity_constraint_refine_targets(
    decisions: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Turn constrained same-action reviews into localized CAR rule targets.

    These relations are deliberately not canonicalized directly: one symbol
    carries a qualifier/subtype/temporal or other scope restriction that must
    remain explicit.  The targeted CAR pass is asked to externalize that
    qualifier into condition/guard/exception structure while preserving the
    shared core action where source-faithful.
    """
    by_pair = {
        (str(c.get("query_symbol") or ""), str(c.get("neighbor_symbol") or "")): c
        for c in candidates
    }
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for decision in decisions:
        if decision.get("relation") != "same_action_constrained":
            continue
        pair = (str(decision.get("query_symbol") or ""), str(decision.get("neighbor_symbol") or ""))
        candidate = by_pair.get(pair) or {}
        if candidate.get("effect_relevant") is False:
            continue
        rid = str(candidate.get("neighbor_rule_id") or "")
        if not rid or rid in seen:
            continue
        seen.add(rid)
        query_label = str(candidate.get("query_label") or pair[0])
        neighbor_label = str(candidate.get("neighbor_label") or pair[1])
        out.append({
            "target_type": "rule",
            "rule_id": rid,
            "reason": (
                "Action-identity review classified these source-backed outcomes as sharing a core "
                "action but not as interchangeable propositions: "
                f"query={query_label!r}; neighbor={neighbor_label!r}. Re-read the exact source "
                "for this rule and preserve every time limit, subtype, actor/object restriction, "
                "eligibility condition, exception, and other qualifier explicitly in "
                "condition/guard/exceptions/necessary structure when the schema permits. "
                "Do not broaden the rule by dropping a qualifier and do not collapse distinct "
                "modalities into one Boolean."
            ),
        })
    return out


def identify_unsupported_fragment_refine_targets(
    fragment_texts: Any,
) -> list[dict[str, str]]:
    """Exact unsupported policy texts selected for a policy-only re-check."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for value in fragment_texts or ():
        text_value = str(value or "").strip()
        if not text_value or text_value in seen:
            continue
        seen.add(text_value)
        out.append({
            "target_type": "unsupported_fragment",
            "text": text_value,
            "reason": (
                "No verifier-localized policy rule was available, but this retained "
                "unsupported policy unit is strongly relevant to the unresolved "
                "query intent. Re-check whether the CAR schema can represent it "
                "faithfully; do not force it into a modality if it cannot."
            ),
        })
    return out


def identify_fragmentation_refine_targets(
    rule_ids: tuple[str, ...] | list[str],
    reasons: list[str] | tuple[str, ...] = (),
) -> list[dict[str, str]]:
    """Policy-only targets for a load-bearing fragmented-sufficiency group."""
    detail = " | ".join(str(r) for r in reasons if r)
    suffix = f" Diagnostic: {detail}" if detail else ""
    return [
        {
            "target_type": "rule",
            "rule_id": str(rid),
            "reason": (
                "Load-bearing VALID proof is sensitive to whether multiple "
                "single-condition rules for the same outcome are genuine "
                "alternatives or a conjunction fragmented during CAR extraction. "
                "Re-read their shared source scope and preserve AND versus OR "
                "faithfully." + suffix
            ),
        }
        for rid in dict.fromkeys(rule_ids)
        if rid
    ]


def write_refine_bundle(
    bundle_dir: Path,
    *,
    existing_atoms_payload: Any,
    targets: list[dict[str, str]],
    proposal_id: str,
    policy_text: str | None = None,
) -> dict[str, Any]:
    """Write an isolated policy-only refine_car pack."""
    bundle_dir = Path(bundle_dir)
    manifest = _load_manifest(bundle_dir)
    payload = {
        "translator_id": "arc_bench_t0",
        "proposal_id": proposal_id,
        "policy_text": str(policy_text or ""),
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
    target_types = sorted({str(t.get("target_type") or "rule") for t in targets})
    manifest["query_guided_refinement"] = {
        "enabled": True,
        "source": "+".join(target_types),
        "current_verdict_pre_refinement": True,
        "scores_after_apply_are_adaptive": True,
        "policy_prompt_contains_question_or_scenario": False,
    }
    _save_manifest(bundle_dir, manifest)
    return pack


def maybe_write_refine_bundle(
    bundle_dir: Path,
    *,
    proposal_id: str,
    suspect_rule_ids: tuple[str, ...] = (),
    suspect_rule_reasons: dict[str, str] | None = None,
    unsupported_fragment_texts: Any = (),
    policy_text: str | None = None,
) -> dict[str, Any] | None:
    """Emit targeted policy refinement from solver rules or retained fragments."""
    targets = identify_refine_targets(
        suspect_rule_ids=suspect_rule_ids,
        suspect_rule_reasons=suspect_rule_reasons,
    )
    if not targets:
        targets = identify_unsupported_fragment_refine_targets(
            unsupported_fragment_texts
        )
    if not targets:
        print("  Refine bundle: nothing to refine (no policy target).")
        return None
    bundle_dir = Path(bundle_dir)
    fc_path = bundle_dir / "formalize_car.json"
    existing_atoms_payload = _read_json_maybe_fenced(fc_path)
    pack = write_refine_bundle(
        bundle_dir,
        existing_atoms_payload=existing_atoms_payload,
        targets=targets,
        proposal_id=proposal_id,
        policy_text=policy_text,
    )
    print(f"  Refine bundle: {len(targets)} policy target(s) flagged")
    for target in targets:
        if target.get("target_type") == "unsupported_fragment":
            text_value = str(target.get("text") or "")
            print(f"    - unsupported fragment: {text_value[:180]}")
        else:
            print(f"    - {target.get('rule_id')}: {target.get('reason')}")
    print(f"  Refine zip:      {pack['zip']}")
    print("  Fill:            refine_car.json (then --apply-refine-car)")
    return pack


def refine_unmatched_target(
    bundle_dir: Path, *, proposal_id: str, target_status: Any,
    policy_text: str, policy_fragments: Any, question_text: str,
    candidate_ids: Any, blocking_ambiguity: bool,
) -> set[str]:
    """Use the existing bounded policy-first planner before a no-target exit.

    Lexical candidates justify review only. They never create a target, a rule,
    a solver claim or a release certificate. CAR evidence must bind verbatim to
    the current policy; the CAR prompt receives no question or scenario.
    """
    from app.refinement.planner import (
        Fallback, Owner, RoutingEvidence, StopReason, plan_refinement,
    )
    from app.translation.targets import TargetStatus

    if target_status != TargetStatus.NO_TARGET:
        return set()
    policy_targets = [text for text in unsupported_fragments_relevant_to_unmatched_question(
        policy_fragments, question_text
    ) if text in policy_text]
    evidence = RoutingEvidence(
        core_check_enabled=False, unsupported_policy_targets=bool(policy_targets),
        phase2_owners=(Owner.QUESTION,) if candidate_ids or blocking_ambiguity else (),
        terminal_reason=StopReason.NO_TARGET,
    )
    plan = plan_refinement(evidence)
    manifest = _load_manifest(Path(bundle_dir))
    manifest["unmatched_target_refinement"] = {
        "policy_candidate_texts": policy_targets,
        "question_candidate_ids": list(candidate_ids),
        "blocking_question_ambiguity": blocking_ambiguity,
        "policy_fallback": plan.policy_fallback.value,
        "verifier_ran": False,
        "candidates_are_review_signals_only": True,
    }
    _save_manifest(Path(bundle_dir), manifest)
    written: set[str] = set()
    with RefinementRuntime.emission_guard():
        if plan.policy_fallback == Fallback.EMIT:
            pack = maybe_write_refine_bundle(
                bundle_dir, proposal_id=proposal_id,
                unsupported_fragment_texts=policy_targets, policy_text=policy_text,
            )
            if pack is not None:
                written.add("refine_car")
        elif Owner.QUESTION in plan.phase2_owners:
            write_direct_phase2_refine_bundle(
                bundle_dir, phase="question", proposal_id=proposal_id,
                diagnostics=[{"source": "target_resolution", "reason":
                    "No solver target; review the existing source-backed candidate or blocking ambiguity."}],
                verifier_ran=False,
            )
            written.add("refine_question")
    return written


def _has_explicit_blocking_ambiguity(envelope: Any) -> bool:
    """Return True only for Phase-2 ambiguities explicitly marked blocking.

    Scenario/question ``ambiguities`` are intentionally loose dictionaries so
    older filled bundles remain consumable.  Historically any non-empty list
    was treated as a veto/refinement trigger, which promoted explanatory review
    notes to correctness failures.  For Phase 2, absence of ``blocking`` is
    therefore non-blocking; only a literal boolean ``True`` is authoritative.
    """
    for ambiguity in getattr(envelope, "ambiguities", ()) or ():
        if isinstance(ambiguity, dict):
            if ambiguity.get("blocking") is True:
                return True
            continue
        if getattr(ambiguity, "blocking", None) is True:
            return True
    return False


def collect_phase2_refinement_diagnostics(
    *,
    scenario_unsupported: bool = False,
    scenario_unsupported_relevant: bool = False,
    scenario_has_ambiguity: bool = False,
    scenario_structural_reasons: list[str] | tuple[str, ...] = (),
    question_unsupported: bool = False,
    question_unsupported_relevant: bool = True,
    question_has_ambiguity: bool = False,
    question_structural_reasons: list[str] | tuple[str, ...] = (),
    audit_ok: bool = True,
    audit_reason: str = "",
    question_matched: bool = True,
    unmatched_question_actionable: bool = True,
    conclusion_is_false_placeholder: bool = False,
) -> dict[str, list[dict[str, str]]]:
    """Return phase-local translation diagnostics suitable for refinement.

    These diagnostics never decide whether Phase 3 runs. They are fallback
    refinement targets used only when the verifier did not identify a policy
    rule via a SAT countermodel or UNSAT core. This keeps refinement local:
    policy evidence wins when available; otherwise only the translation phase
    already known to be problematic is revisited.
    """
    out: dict[str, list[dict[str, str]]] = {"scenario": [], "question": []}
    if scenario_unsupported and scenario_unsupported_relevant:
        out["scenario"].append({
            "source": "translation",
            "reason": "scenario translation contains verifier-relevant unsupported fragment(s)",
        })
    if scenario_has_ambiguity:
        out["scenario"].append({
            "source": "translation",
            "reason": "scenario translation contains unresolved ambiguity",
        })
    for reason in scenario_structural_reasons:
        out["scenario"].append({"source": "structural_validation", "reason": str(reason)})

    if question_unsupported and question_unsupported_relevant:
        out["question"].append({
            "source": "translation",
            "reason": "question translation contains query-relevant unsupported fragment(s)",
        })
    if question_has_ambiguity:
        out["question"].append({
            "source": "translation",
            "reason": "question translation contains unresolved ambiguity",
        })
    if not audit_ok:
        out["question"].append({
            "source": "deterministic_semantic_audit",
            "reason": audit_reason or "question conclusion failed deterministic semantic audit",
        })
    if not question_matched and unmatched_question_actionable:
        reason = "question translator returned matched=false but a plausibly related source-backed outcome candidate exists"
        if conclusion_is_false_placeholder:
            reason += " (protocol bool-false placeholder)"
        out["question"].append({"source": "translation", "reason": reason})
    for reason in question_structural_reasons:
        out["question"].append({"source": "structural_validation", "reason": str(reason)})

    return {phase: entries for phase, entries in out.items() if entries}


def build_direct_phase2_refine_addendum(phase: str, *, verifier_ran: bool = True) -> str:
    """Addendum for verifier-first fallback refinement of scenario/question.

    Used only when Phase 3 ran but yielded no policy-rule target. It therefore
    does not claim that the policy rules were already audited or that they are
    correct; it merely says the solver could not localize a policy atom and the
    phase-local diagnostics are the narrowest actionable signal available.
    """
    if phase not in ("scenario", "question"):
        raise BenchConfigError(f"ERROR: unknown phase {phase!r}")
    phase_hint = (
        "Check asserted facts, polarity, group instantiations, and whether an action/outcome "
        "was incorrectly asserted as a scenario fact."
        if phase == "scenario"
        else
        "Check matched, the selected outcome, polarity/speech act, qualifiers, and whether "
        "the policy vocabulary can represent the asked claim at all."
    )
    return (
        f"\n\n{'=' * 72}\n\n"
        f"ADDENDUM — verifier-first refine {phase}\n\n" +
        (("The benchmark runner DID execute Phase 3 on the typed candidate translation, "
          "even though translation diagnostics required the final answer to abstain. "
          "That solver run did not identify a policy rule to revise via a SAT "
          "countermodel or UNSAT core. ") if verifier_ran else
         "The verifier was skipped because the unmatched constant is a protocol placeholder, "
         "not a question target. There is no solver evidence. ") +
        "Therefore refine only this translation phase, "
        "using INPUT.refine_diagnostics as the reason for review. Do not rewrite the "
        "policy and do not try to force a particular solver answer.\n\n"
        f"{phase_hint}\n\n"
        f"INPUT.existing_{phase} is the exact previous JSON. Return the FULL corrected "
        f"{phase} object in exactly the schema defined above. If it is already the most "
        "faithful representable translation, return it unchanged. Do not invent symbols "
        "or fields. Write JSON only into "
        f"refine_{phase}.json — no markdown or commentary.\n"
    )


def write_direct_phase2_refine_bundle(
    bundle_dir: Path,
    *,
    phase: str,
    diagnostics: list[dict[str, str]],
    proposal_id: str,
    verifier_ran: bool = True,
) -> dict[str, Any]:
    """Emit a direct refine_scenario/refine_question pack, with truthful solver context.

    The original phase prompt is reused verbatim, then the verifier-first
    addendum above is appended. No scenario is exposed to question refinement
    and no question is exposed to scenario refinement beyond what the original
    isolated phase prompt already contained.
    """
    if phase not in ("scenario", "question"):
        raise BenchConfigError(f"ERROR: unknown phase {phase!r}")
    bundle_dir = Path(bundle_dir)
    content_path = bundle_dir / f"{phase}.json"
    if not _phase_filled(content_path):
        raise BenchConfigError(f"ERROR: {content_path} is missing or still a placeholder.")
    original_system_prompt, original_payload = _split_phase_prompt_file(bundle_dir, phase)
    existing_content = _read_json_maybe_fenced(content_path)
    refine_phase = f"refine_{phase}"
    manifest = _load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase=refine_phase,
        system_prompt=original_system_prompt + build_direct_phase2_refine_addendum(phase, verifier_ran=verifier_ran),
        user_payload={
            **original_payload,
            "translator_id": original_payload.get("translator_id") or "arc_bench_t0",
            "proposal_id": proposal_id,
            f"existing_{phase}": existing_content,
            "refine_diagnostics": diagnostics,
        },
        previous_prompt_sha256=(prev_phases.get(refine_phase) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, refine_phase: pack}
    _save_manifest(bundle_dir, manifest)
    return pack


def _store_pending_phase2_refinement(
    bundle_dir: Path, diagnostics: dict[str, list[dict[str, str]]]
) -> None:
    manifest = _load_manifest(Path(bundle_dir))
    if diagnostics:
        manifest["pending_phase2_refinement"] = diagnostics
    else:
        manifest.pop("pending_phase2_refinement", None)
    _save_manifest(Path(bundle_dir), manifest)


def _load_pending_phase2_refinement(
    bundle_dir: Path,
) -> dict[str, list[dict[str, str]]]:
    manifest = _load_manifest(Path(bundle_dir))
    raw = manifest.get("pending_phase2_refinement") or {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[dict[str, str]]] = {}
    for phase in ("scenario", "question"):
        entries = raw.get(phase)
        if isinstance(entries, list) and entries:
            out[phase] = [e for e in entries if isinstance(e, dict)]
    return out


def _clear_pending_phase2_refinement(bundle_dir: Path) -> None:
    manifest = _load_manifest(Path(bundle_dir))
    if "pending_phase2_refinement" in manifest:
        manifest.pop("pending_phase2_refinement", None)
        _save_manifest(Path(bundle_dir), manifest)


def _store_pending_policy_refinement(bundle_dir: Path, fragment_texts: Any) -> None:
    """Persist policy-only unsupported targets behind a higher-priority audit.

    SAT-suspect refinement and UNSAT-core audit run first. If they keep the
    current atoms unchanged, these retained policy source units are the next
    refinement stage before scenario/question translation is revisited.
    """
    texts = list(dict.fromkeys(
        str(value or "").strip() for value in (fragment_texts or ())
        if str(value or "").strip()
    ))
    manifest = _load_manifest(Path(bundle_dir))
    if texts:
        manifest["pending_policy_refinement"] = {
            "target_type": "unsupported_fragment",
            "texts": texts,
        }
    else:
        manifest.pop("pending_policy_refinement", None)
    _save_manifest(Path(bundle_dir), manifest)


def _load_pending_policy_refinement(bundle_dir: Path) -> list[str]:
    manifest = _load_manifest(Path(bundle_dir))
    raw = manifest.get("pending_policy_refinement") or {}
    if not isinstance(raw, dict):
        return []
    texts = raw.get("texts") or []
    if not isinstance(texts, list):
        return []
    return list(dict.fromkeys(
        str(value or "").strip() for value in texts if str(value or "").strip()
    ))


def _clear_pending_policy_refinement(bundle_dir: Path) -> None:
    manifest = _load_manifest(Path(bundle_dir))
    if "pending_policy_refinement" in manifest:
        manifest.pop("pending_policy_refinement", None)
        _save_manifest(Path(bundle_dir), manifest)


def _policy_text_from_formalize_pack(bundle_dir: Path) -> str:
    """Recover only the original policy source from the isolated Phase-1 pack."""
    try:
        _system, payload = _split_phase_prompt_file(Path(bundle_dir), "formalize_car")
    except Exception:
        return ""
    return str(payload.get("text") or "") if isinstance(payload, dict) else ""


# ── Core check: re-validate the encoding of the rules behind a yes/no ──────
#
# Extension of refine mode. The refine_car signals (suspect rules, guard
# discharge) look for encodings that are probably wrong *because the verdict
# looks wrong*. This one runs when the solver reached a DEFINITE answer, i.e.
# found an UNSAT query:
#
#   Finding.VALID      Rules ∧ P ∧ ¬C  UNSAT  -> "yes"   (core: rules entailing C)
#   Finding.INVALID    Rules ∧ P ∧  C  UNSAT  -> "no"    (core: rules excluding C)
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
ACTION_IDENTITY_PHASE = "refine_action_identity"
SCENARIO_GROUNDING_PHASE = "refine_scenario_grounding"
POLICY_MATERIALITY_PHASE = "refine_policy_materiality"
PROOF_TRUST_PHASE = "refine_proof_trust"
TARGET_FIDELITY_PHASE = "refine_target_fidelity"
# Step 23 supersedes the combined Step-22 LLM proof-trust runtime.  Keep the
# old helpers/schema for history compatibility and archived reviews, but do not
# emit or consume new Step-22 packs in current refinement rounds.
_LEGACY_STEP22_PROOF_TRUST_RUNTIME = False
# Step 24 also retires the separate Step-23 target-fidelity prompt. Keep the
# archived schema/helpers readable for history compatibility, but current
# rounds use deterministic target-structure checks plus core_check instead.
_LEGACY_STEP23_TARGET_FIDELITY_RUNTIME = False
# Step 24 retires action-identity as an active refinement phase. Historical
# reviews remain readable under refinement_history, but a stale top-level fill
# must never abort a current benchmark run or influence the consolidated trust
# decision. Current runs may still print diagnostic action-neighbor candidates.
_LEGACY_ACTION_IDENTITY_RUNTIME = False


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
        "  - existing_atoms: the full CAR object. If it includes scope_definitions, "
        "return the complete scope_definitions alongside atoms; never omit governing conditions.\n\n"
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
        "atom list, not a diff. Include the complete scope_definitions alongside atoms "
        "when present in existing_atoms; preserve or explicitly source-revise them. "
        "Write JSON only into core_check.json."
    )


def identify_core_rules(
    *,
    finding_value: str,
    core_rule_ids: tuple[str, ...] | list[str] = (),
) -> dict[str, Any] | None:
    """Decide whether an UNSAT-based yes/no was reached and, if so, which
    rules it rests on. Pure function -- no I/O.

    Returns None when the solver reached no definite answer. Otherwise
    {"decision": "yes"|"no", "rule_ids": [...], "axiom_ids": [...]}, where
    rule_ids are the unsat-core policy rules in core order and axiom_ids the
    verification-only deontic axioms that were also in the core (they are not
    atoms and cannot be mis-encoded by the formalizer).
    """
    if finding_value == "VALID":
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
    """The Rule.name compose_envelope_from_atoms gives a condition+action atom.

    Boolean-tree CAR conditions intentionally have no ``label`` field; the
    compiler names those rules with the literal ``Boolean condition``.  The
    old mapper returned ``None`` for exactly those atoms, which made many
    perfectly traceable core rules look unmappable and weakened downstream
    proof audits.
    """
    if not isinstance(atom, dict):
        return None
    cond, act = atom.get("condition"), atom.get("action")
    if not isinstance(cond, dict) or not isinstance(act, dict):
        return None
    label_a = act.get("label")
    if not isinstance(label_a, str):
        return None
    label_c = cond.get("label") or "Boolean condition"
    if not isinstance(label_c, str):
        return None
    # Keep this byte-for-byte aligned with compose_envelope_from_atoms().
    # The compiler stores the full rule name.  Truncating here made long but
    # otherwise perfectly traceable rules appear unmappable in proof audits.
    return label_c + " / " + label_a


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
    <item>_core_check.zip and record it in manifest.json."""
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
    manifest["query_guided_refinement"] = {
        "enabled": True,
        "source": "verifier_unsat_core",
        "current_verdict_pre_refinement": True,
        "scores_after_apply_are_adaptive": True,
    }
    _save_manifest(bundle_dir, manifest)
    return pack


def core_check_risk_reasons(
    *,
    core_rules: list[dict[str, Any]],
    conclusion_expr: Any,
    source_candidates: Any = (),
) -> list[str]:
    """Return deterministic reasons a definite-answer core deserves LLM audit.

    Refinement is intentionally selective: a plain, mapped ``enables`` CAR
    rule with one ordinary condition and a directly source-backed query target
    is treated as low risk.  We audit shapes that have historically been more
    error-prone (necessity/other relation force, guards/exceptions, missing
    atom mapping, condition text leaking into the action, or a question that
    reached the action through a generated modal sibling).  This changes only
    whether a core-check *pack* is emitted; it never changes the solver result.
    """
    reasons: list[str] = []

    source_set = {str(x) for x in (source_candidates or ()) if x}
    for sid in _conclusion_symbol_ids(conclusion_expr):
        if sid in source_set:
            continue
        split = _deontic_split(sid)
        if split is None:
            continue
        _modality, stem = split
        if any(
            (candidate_split := _deontic_split(candidate)) is not None
            and candidate_split[1] == stem
            for candidate in source_set
        ):
            reasons.append(f"query target {sid} is a modal sibling, not a source-backed sink")

    suspicious_action = re.compile(
        r"\b(?:if|when|unless|only\s+if|provided\s+that|because|"
        r"usually|normally|generally|typically)\b",
        re.I,
    )
    for entry in core_rules:
        rid = str(entry.get("rule_id") or "?")
        atom = entry.get("atom")
        if not isinstance(atom, dict):
            reasons.append(f"{rid}: core rule cannot be mapped back to its CAR atom")
            continue

        relation = atom.get("relation")
        if relation != "enables":
            reasons.append(f"{rid}: relation {relation!r} is not a plain enables rule")

        if atom.get("guard"):
            reasons.append(f"{rid}: rule has an explicit guard")
        if atom.get("exceptions"):
            reasons.append(f"{rid}: rule has explicit exception(s)")

        action = atom.get("action") or {}
        label = str(action.get("label") or "") if isinstance(action, dict) else ""
        if label and suspicious_action.search(label):
            reasons.append(f"{rid}: action text still contains condition/default language")

        condition = atom.get("condition") or {}
        if isinstance(condition, dict):
            expr = condition.get("expression")
            if isinstance(expr, dict) and expr.get("op") == "implies":
                reasons.append(f"{rid}: condition itself is an implication")

    return list(dict.fromkeys(reasons))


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
    refine_car_written: bool = False,
    source_candidates: Any = (),
    audit_all: bool = False,
) -> dict[str, Any] | None:
    """Entry point main() calls under --refine-bundle, after the verdict's
    solver work is done. Writes the core_check pack when the solver reached a
    definite yes/no; otherwise prints why not and returns None.

    refine_car_written: a refine_car pack found a concrete problem this run,
    and both packs are edits of the same formalize_car.json, so it goes first
    (rules-first ordering); after committing refinement, a fresh refine round can
    audit the core of the revised encoding.
    """
    from app.dsl.renderer import render_expr, render_rule  # noqa: PLC0415

    found = identify_core_rules(
        finding_value=finding_value,
        core_rule_ids=core_rule_ids,
    )
    if found is None:
        print("  Core check: no definite yes/no from the solver — nothing to audit.")
        return None
    if refine_car_written:
        print(
            "  Core check: deferred — refine_car already flagged rule(s) this run. "
            "Apply policy refinement with --apply-refine-car, fill the rebuilt Phase-2 packs, then --apply-refine-all."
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

    risk_reasons = core_check_risk_reasons(
        core_rules=core_rules,
        conclusion_expr=conclusion_expr,
        source_candidates=source_candidates,
    )
    if not audit_all and not risk_reasons:
        print(
            "  Core check: skipped — definite answer rests only on low-risk, "
            "direct source-backed enables rule(s)."
        )
        return None
    if risk_reasons:
        print("  Core-check risk:")
        for reason in risk_reasons:
            print(f"    - {reason}")
    elif audit_all:
        print("  Core-check risk: none; auditing because --core-check-all was requested.")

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
    print("  Fill:            core_check.json (core-check application remains a separate audit path)")
    return pack


def _retire_unwritten_refine_fills(bundle_dir: Path, written: set[str]) -> None:
    """--refine-bundle is a fresh diagnostic round. A Stage-1 pack (refine_car
    or core_check) that this round did NOT regenerate belongs to an earlier
    round, so a fill sitting in it must not be applied against today's
    atoms/verdict: reset it to a placeholder."""
    for phase in ("refine_car", CORE_CHECK_PHASE, ACTION_IDENTITY_PHASE, SCENARIO_GROUNDING_PHASE, POLICY_MATERIALITY_PHASE, PROOF_TRUST_PHASE, TARGET_FIDELITY_PHASE, "refine_scenario", "refine_question"):
        path = Path(bundle_dir) / f"{phase}.json"
        if phase in written:
            continue
        if phase == ACTION_IDENTITY_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "action_identity_preview.json"
            zip_path = _isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                warn(
                    "Retiring stale top-level action-identity generation; any remaining "
                    "refine_action_identity artifacts after this run are current."
                )
                _archive_action_identity_generation(
                    Path(bundle_dir), bucket="stale-action-identity"
                )
            continue
        if phase == SCENARIO_GROUNDING_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "scenario_grounding_preview.json"
            zip_path = _isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                warn(
                    "Retiring stale top-level scenario-grounding generation; any remaining "
                    "refine_scenario_grounding artifacts after this run are current."
                )
                _archive_scenario_grounding_generation(
                    Path(bundle_dir), bucket="stale-scenario-grounding"
                )
            continue
        if phase == POLICY_MATERIALITY_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "policy_materiality_preview.json"
            zip_path = _isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                warn(
                    "Retiring stale top-level policy-materiality generation; any remaining "
                    "refine_policy_materiality artifacts after this run are current."
                )
                _archive_policy_materiality_generation(
                    Path(bundle_dir), bucket="stale-policy-materiality"
                )
            continue
        if phase == PROOF_TRUST_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "proof_trust_preview.json"
            zip_path = _isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                warn(
                    "Retiring stale top-level proof-trust generation; any remaining "
                    "refine_proof_trust artifacts after this run are current."
                )
                _archive_proof_trust_generation(
                    Path(bundle_dir), bucket="stale-proof-trust"
                )
            continue
        if phase == TARGET_FIDELITY_PHASE:
            prompt = Path(bundle_dir) / f"{phase}.prompt.txt"
            preview = Path(bundle_dir) / "target_fidelity_preview.json"
            zip_path = _isolated_zip_path(Path(bundle_dir), phase)
            if path.exists() or prompt.exists() or preview.exists() or zip_path.exists():
                warn(
                    "Retiring stale top-level target-fidelity generation; any remaining "
                    "refine_target_fidelity artifacts after this run are current."
                )
                _archive_target_fidelity_generation(
                    Path(bundle_dir), bucket="stale-target-fidelity"
                )
            continue
        if _phase_filled(path):
            warn(
                f"{path.name} holds a fill from an earlier round that this run did "
                "not regenerate; resetting it so a later refinement application cannot apply it."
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

    Unchanged atoms: the audit confirmed the core encoding. The caller may then
    emit phase-2 refinement packs if the verifier-first run stored question or
    scenario translation diagnostics. Changed atoms: same as refine_car Branch A
    (apply_changed callback).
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

    current_car = _read_json_maybe_fenced(bundle_dir / "formalize_car.json")
    if atoms == existing_atoms and raw.get("scope_definitions", []) == current_car.get("scope_definitions", []):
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


# ── Legacy Stage-2 helper (public CLI is split apply-refine-car/all) ──────
#
# maybe_write_refine_bundle above is Stage 1: it always writes refine_car
# first (never scenario/question directly), because the rules are checked
# first. The legacy helper below predates the split public apply workflow,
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


_PHASE2_IDENTITY_KEYS = frozenset({
    "translator_id", "policy_model_id", "policy_semantic_hash",
})


def _phase2_vocab_is_narrowing(
    previous: dict[str, Any], current: dict[str, Any],
) -> bool:
    """True when ``current`` only removes unchanged vocabulary entries.

    Reusing an old Phase-2 translation is sound under a pure narrowing: every
    option the current translator could choose already existed with identical
    semantics in the old prompt. Adding or changing an entry is different --
    the old model may have made another mapping had that option been present.
    """

    def _indexed_subset(key: str, id_key: str) -> bool:
        old_items = previous.get(key) or []
        new_items = current.get(key) or []
        old_by_id = {
            str(item.get(id_key)): item
            for item in old_items
            if isinstance(item, dict) and item.get(id_key) is not None
        }
        for item in new_items:
            if not isinstance(item, dict) or item.get(id_key) is None:
                return False
            if old_by_id.get(str(item[id_key])) != item:
                return False
        return True

    if not _indexed_subset("symbols", "symbol_id"):
        return False
    if not _indexed_subset("enums", "enum_id"):
        return False
    if not _indexed_subset("groups", "group_id"):
        return False

    old_aliases = {
        json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for item in (previous.get("aliases") or [])
    }
    new_aliases = {
        json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for item in (current.get("aliases") or [])
    }
    return new_aliases <= old_aliases


def _phase2_list_entries_are_narrowing(
    previous: list[Any], current: list[Any], *, id_key: str,
) -> bool:
    old_by_id = {
        str(item.get(id_key)): item
        for item in previous
        if isinstance(item, dict) and item.get(id_key) is not None
    }
    for item in current:
        if not isinstance(item, dict) or item.get(id_key) is None:
            return False
        if old_by_id.get(str(item[id_key])) != item:
            return False
    return True


def _collect_named_values(value: Any, field: str) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        raw = value.get(field)
        if isinstance(raw, str):
            found.add(raw)
        for child in value.values():
            found.update(_collect_named_values(child, field))
    elif isinstance(value, list):
        for child in value:
            found.update(_collect_named_values(child, field))
    return found


def _assert_phase2_fill_compatible(
    bundle_dir: Path,
    *,
    phase: str,
    current_payload: dict[str, Any],
    response_content: str,
) -> str:
    """Validate a saved scenario/question fill against the current phase input.

    Phase-2 prompt files are regenerated by ``--advance-bundle``.  They are
    therefore *not* reliable provenance for an older filled JSON that the user
    intentionally kept across implementation changes.  In particular, using
    the current prompt's whole vocabulary as a proxy for the vocabulary seen by
    that old fill can spuriously force re-translation when unrelated symbols are
    added, removed, or reordered.

    Scenario fills are consequently validated by their actual dependencies:
    the scenario text must still identify the same item, and every symbol,
    enum, and group referenced by the saved response must still be available in
    the current scenario vocabulary.  Unused vocabulary changes do not make an
    already-valid premise stale.

    Question fills retain the stricter semantic-input comparison because adding
    or changing a candidate can change which target the question should map to.

    On success identity fields are rebound in-memory to the current module; the
    user's saved JSON file is left untouched.
    """
    if phase not in {"scenario", "question"}:
        return response_content

    try:
        raw_response = json.loads(response_content)
    except json.JSONDecodeError as exc:
        raise BenchConfigError(
            f"ERROR: filled {phase}.json is not valid JSON: {exc}"
        ) from exc
    if not isinstance(raw_response, dict):
        # Let the normal schema/repair path report the shape problem.
        return response_content

    _old_system, previous_payload = _split_phase_prompt_file(bundle_dir, phase)
    current_vocab = current_payload.get("policy_vocabulary") or {}

    allowed_symbols = {
        str(item.get("symbol_id"))
        for item in (current_vocab.get("symbols") or [])
        if isinstance(item, dict) and item.get("symbol_id")
    }
    if phase == "question":
        allowed_symbols.update(str(x) for x in (current_payload.get("outcome_candidates") or []))
        for family in current_payload.get("outcome_modal_families") or []:
            if not isinstance(family, dict):
                continue
            allowed_symbols.update(
                str(value)
                for value in (family.get("query_symbols") or {}).values()
                if isinstance(value, str) and value
            )
    used_symbols = _collect_named_values(raw_response, "symbol_id")
    missing_symbols = sorted(used_symbols - allowed_symbols)
    if missing_symbols:
        raise BenchConfigError(
            f"ERROR: filled {phase}.json references symbol(s) no longer available in "
            f"the current phase input: {', '.join(missing_symbols)}. Refill only {phase}.json."
        )

    allowed_groups = {
        str(item.get("group_id"))
        for item in (current_vocab.get("groups") or [])
        if isinstance(item, dict) and item.get("group_id")
    }
    used_groups = _collect_named_values(raw_response, "group_id")
    missing_groups = sorted(used_groups - allowed_groups)
    if missing_groups:
        raise BenchConfigError(
            f"ERROR: filled {phase}.json references group(s) no longer available in "
            f"the current phase input: {', '.join(missing_groups)}. Refill only {phase}.json."
        )

    allowed_enums = {
        str(item.get("enum_id"))
        for item in (current_vocab.get("enums") or [])
        if isinstance(item, dict) and item.get("enum_id")
    }
    used_enums = _collect_named_values(raw_response, "enum_id")
    missing_enums = sorted(used_enums - allowed_enums)
    if missing_enums:
        raise BenchConfigError(
            f"ERROR: filled {phase}.json references enum(s) no longer available in "
            f"the current phase input: {', '.join(missing_enums)}. Refill only {phase}.json."
        )

    if phase == "scenario":
        # The prompt file may already have been regenerated, so do not use its
        # complete vocabulary as provenance for the saved JSON.  The stable item
        # text plus the response's live dependencies are the relevant contract.
        if previous_payload.get("scenario") != current_payload.get("scenario"):
            raise BenchConfigError(
                "ERROR: filled scenario.json belongs to different scenario text. "
                "Refill only scenario.json."
            )
        compatible = True
        reason = "all saved scenario dependencies remain available in the current phase input"
    else:
        # As with scenario fills, question.prompt.txt may have been regenerated
        # after the saved JSON was produced.  The question translation itself is
        # a mapping from stable natural-language question text to one or more
        # policy proposition identifiers.  Unrelated changes to the candidate
        # universe (including newly retained CAR rules, pruning, ordering, or
        # rule-body changes) do not invalidate an already matched mapping as long
        # as every proposition/group/enum it actually references is still live.
        #
        # The exception is an unmatched/no-dependency translation: whether there
        # is *no* suitable target depends on the whole candidate universe, so it
        # cannot safely be reused across a policy-identity change.
        if previous_payload.get("question") != current_payload.get("question"):
            compatible = False
            reason = "question text changed"
        else:
            matched = bool(raw_response.get("matched"))
            has_live_dependencies = bool(used_symbols or used_groups or used_enums)
            saved_policy_hash = raw_response.get("policy_semantic_hash")
            current_policy_hash = current_payload.get("policy_semantic_hash")

            if matched and has_live_dependencies:
                compatible = True
                reason = (
                    "all saved question target dependencies remain available "
                    "in the current phase input"
                )
            elif saved_policy_hash == current_policy_hash:
                compatible = True
                reason = "question has no target dependency, but policy identity is unchanged"
            else:
                compatible = False
                reason = (
                    "unmatched/dependency-free question translation cannot be reused "
                    "across a policy-identity change"
                )

    if not compatible:
        raise BenchConfigError(
            f"ERROR: filled {phase}.json was produced from a semantically different "
            f"{phase} INPUT. Prompt text/hash differences alone are allowed, but the "
            "question or its available candidate semantics changed. "
            f"Refill only {phase}.json."
        )

    for key in _PHASE2_IDENTITY_KEYS:
        if key in current_payload:
            raw_response[key] = current_payload[key]
    warn(f"Reusing filled {phase}.json: {reason}; rebound to current policy identity.")
    return json.dumps(raw_response, ensure_ascii=False)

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

    Reached after a policy-rule refinement/audit returned the atoms
    unchanged. That is the specific claim this addendum tells the model:
    a rules-side edit was already considered and not applied, so it should
    seriously consider revising {phase}.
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
        "policy found the problem(s) given below as INPUT.refine_targets. "
        "A prior policy-rule audit/refinement returned the policy atoms "
        f"unchanged, so the remaining problem may instead stem from how {phase} "
        "was translated. Entries in refine_targets carry a reason and may also "
        "carry a rule_id/source when one was available.\n\n"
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
    original_system_prompt, original_payload = _split_phase_prompt_file(bundle_dir, phase)
    existing_content = _read_json_maybe_fenced(existing_content_path)

    system_prompt = original_system_prompt + build_refine_addendum(phase)
    payload = {
        **original_payload,
        "translator_id": original_payload.get("translator_id") or "arc_bench_t0",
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




def build_refine_action_identity_prompt() -> str:
    return """You review semantic relations between pairs of already-formalized policy outcomes.

This is an identity/decomposition task only. Do not add, remove, or rewrite policy rules. Do not decide whether the policy answer should be yes or no. INPUT.candidates contains pairs selected mechanically because their current action_ids differ but their source-backed meanings may be related.

For every candidate, classify relation as exactly one of:
  - equivalent_proposition: the two symbols are interchangeable propositions: same actor, SAME modality, same governed act/object, and materially the same scope/qualifiers. Replacing one symbol with the other in a rule would preserve meaning.
  - same_action_family: same actor and governed act/object and materially the same scope, but the symbols differ in modality (for example permission versus prohibition). No extra time limit, subtype, actor restriction, object restriction, eligibility condition, or exception is embedded in only one symbol.
  - same_action_constrained: same core governed action, but at least one symbol is narrower or qualified by a time limit, subtype, actor/object restriction, eligibility condition, exception, or other condition. These are NOT interchangeable; the qualifier must remain explicit outside the core action identity.
  - distinct_action: related topic but a different governed act, direction, object, or role.
  - uncertain: source text is insufficient to decide safely.

Examples of distinctions to preserve conceptually: registering is not deregistering; applying is not appealing; viewing an account is not closing it; receiving a payment is not taking leave; paying is not claiming reimbursement. Surface paraphrases such as taking/getting time off can be equivalent_proposition only when their full scope is the same. A narrow subtype is not equivalent to its broader action (for example, appealing a parking fine is not interchangeable with appealing any decision). A phrase such as 'must not take time off after the birth' is same_action_constrained relative to a general 'may take time off', not equivalent_proposition. Before choosing equivalent_proposition, ask whether there is any source-consistent situation where one proposition could hold while the other does not; if yes, use same_action_constrained, distinct_action, or uncertain instead.

Return JSON only with this exact shape:
{"schema_version":"0.2","decisions":[{"query_symbol":"<copy>","neighbor_symbol":"<copy>","relation":"equivalent_proposition|same_action_family|same_action_constrained|distinct_action|uncertain","canonical":{"actor":"<short phrase or empty>","predicate":"<short phrase or empty>","object":"<short phrase or empty>"},"constraint_summary":"<brief qualifier difference, or empty>","reason":"<brief source-based explanation>"}]}

Requirements:
- Return exactly one decision for every INPUT candidate and no extra pairs.
- Copy query_symbol and neighbor_symbol exactly.
- canonical describes the shared core action for equivalent_proposition, same_action_family, and same_action_constrained; otherwise use empty strings.
- equivalent_proposition requires the SAME modality and no material qualifier/scope difference.
- same_action_family is for a modality difference only; if one side is narrower/qualified, use same_action_constrained.
- same_action_constrained must preserve the differing qualifier in constraint_summary.
- Conditions/restrictions belong outside canonical action identity.
- Use INPUT source excerpts when present; otherwise use the rendered query_rules / neighbor_rule text. Do not classify from symbol-name similarity alone.
- Before equivalent_proposition, actively try to construct a source-consistent case where one proposition holds and the other does not. If such a case exists, they are not equivalent.
- Do not infer a desired solver verdict.
"""


def write_refine_action_identity_bundle(
    bundle_dir: Path,
    *,
    candidates: list[dict[str, Any]],
    proposal_id: str,
) -> dict[str, Any]:
    """Write an isolated semantic action-identity review pack."""
    if not candidates:
        raise BenchConfigError("ERROR: action-identity pack requested with no candidates")
    bundle_dir = Path(bundle_dir)
    payload = {
        "proposal_id": proposal_id,
        "candidates": candidates,
    }
    manifest = _load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    pack = _write_isolated_phase_pack(
        bundle_dir,
        phase=ACTION_IDENTITY_PHASE,
        system_prompt=build_refine_action_identity_prompt(),
        user_payload=payload,
        previous_prompt_sha256=(prev_phases.get(ACTION_IDENTITY_PHASE) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, ACTION_IDENTITY_PHASE: pack}
    _save_manifest(bundle_dir, manifest)
    return pack


def _validate_action_identity_review(
    payload: Any,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate a v0.2 action-identity review against the current candidate set.

    v0.2 deliberately separates exact proposition equivalence from sharing a
    core action with modality/constraint differences.  Only exact equivalence
    is safe for Boolean reference substitution; same-action relations are kept
    distinct for the dry-run compiler.
    """
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.2":
        raise BenchConfigError(
            "ERROR: refine_action_identity.json must be an object with schema_version='0.2'."
        )
    raw = payload.get("decisions")
    if not isinstance(raw, list):
        raise BenchConfigError(
            "ERROR: refine_action_identity.json must contain a decisions array."
        )

    expected = {
        (str(row.get("query_symbol") or ""), str(row.get("neighbor_symbol") or ""))
        for row in candidates
    }
    candidate_by_pair = {
        (str(row.get("query_symbol") or ""), str(row.get("neighbor_symbol") or "")): row
        for row in candidates
    }
    if len(expected) != len(candidates):
        raise BenchConfigError(
            "ERROR: internal action-identity candidate set contains duplicate symbol pairs; "
            "re-run --refine-bundle with the current runner."
        )

    allowed = {
        "equivalent_proposition",
        "same_action_family",
        "same_action_constrained",
        "distinct_action",
        "uncertain",
    }
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BenchConfigError(
                f"ERROR: refine_action_identity decision #{index + 1} must be an object."
            )
        pair = (
            str(item.get("query_symbol") or ""),
            str(item.get("neighbor_symbol") or ""),
        )
        if pair not in expected:
            raise BenchConfigError(
                "ERROR: stale/unknown action-identity decision pair: "
                f"{pair[0]!r} vs {pair[1]!r}. Re-run --refine-bundle and refill the pack."
            )
        if pair in seen:
            raise BenchConfigError(
                "ERROR: duplicate action-identity decision pair: "
                f"{pair[0]!r} vs {pair[1]!r}."
            )
        seen.add(pair)
        relation = str(item.get("relation") or "")
        if relation not in allowed:
            raise BenchConfigError(
                f"ERROR: invalid action-identity relation {relation!r} for {pair[0]} vs {pair[1]}."
            )
        canonical = item.get("canonical")
        if not isinstance(canonical, dict):
            raise BenchConfigError(
                f"ERROR: canonical must be an object for {pair[0]} vs {pair[1]}."
            )
        canon = {
            "actor": str(canonical.get("actor") or "").strip(),
            "predicate": str(canonical.get("predicate") or "").strip(),
            "object": str(canonical.get("object") or "").strip(),
        }
        semantic_relation = relation in {
            "equivalent_proposition", "same_action_family", "same_action_constrained"
        }
        constraint_summary = str(item.get("constraint_summary") or "").strip()
        candidate = candidate_by_pair[pair]
        qmod = str(candidate.get("query_modality") or "")
        nmod = str(candidate.get("neighbor_modality") or "")
        validation_warning = ""

        # Pair identity/protocol mismatches above remain hard errors.  Semantic
        # self-inconsistency inside an otherwise current review is fail-soft:
        # one bad LLM label must not drop the entire benchmark item.
        if semantic_relation and not canon["predicate"]:
            validation_warning = f"{relation} missing canonical.predicate"
        elif relation == "same_action_constrained" and not constraint_summary:
            validation_warning = "same_action_constrained missing constraint_summary"
        elif relation in {"equivalent_proposition", "same_action_family"} and constraint_summary:
            validation_warning = f"{relation} carried a scope/constraint summary"
        elif relation == "equivalent_proposition" and qmod and nmod and qmod != nmod:
            validation_warning = f"equivalent_proposition modality mismatch ({qmod} vs {nmod})"
        elif relation == "same_action_family" and qmod and nmod and qmod == nmod:
            validation_warning = "same_action_family used with identical modalities"

        if validation_warning:
            relation = "uncertain"
            canon = {"actor": "", "predicate": "", "object": ""}
            constraint_summary = ""
        elif not semantic_relation:
            # Non-semantic answers cannot carry canonicalization metadata.
            # Normalize harmless schema noise rather than aborting the item.
            canon = {"actor": "", "predicate": "", "object": ""}
            constraint_summary = ""
        elif relation != "same_action_constrained":
            # Only constrained relations may carry a scope-difference summary.
            constraint_summary = ""

        out.append({
            "query_symbol": pair[0],
            "neighbor_symbol": pair[1],
            "relation": relation,
            "canonical": canon,
            "constraint_summary": constraint_summary,
            "reason": str(item.get("reason") or "").strip(),
            "validation_warning": validation_warning,
        })

    missing = sorted(expected - seen)
    if missing:
        preview = ", ".join(f"{a} vs {b}" for a, b in missing[:3])
        suffix = " ..." if len(missing) > 3 else ""
        raise BenchConfigError(
            "ERROR: refine_action_identity.json is incomplete; missing decision(s): "
            + preview + suffix
        )
    return out


def _archive_action_identity_generation(
    bundle_dir: Path, *, bucket: str = "stale-action-identity"
) -> None:
    """Move one top-level action-identity generation out of the live bundle.

    ``--refine-bundle`` is intended to be runnable from any prior state.  When
    candidate semantics change, stale identity prompts/answers/previews/zips
    must not remain at top level and masquerade as current work.
    """
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / _REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{ACTION_IDENTITY_PHASE}.json",
        f"{ACTION_IDENTITY_PHASE}.prompt.txt",
        "action_identity_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = _isolated_zip_path(bundle_dir, ACTION_IDENTITY_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()


def _archive_scenario_grounding_generation(
    bundle_dir: Path, *, bucket: str = "stale-scenario-grounding"
) -> None:
    """Move one top-level scenario-grounding review generation into history."""
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / _REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{SCENARIO_GROUNDING_PHASE}.json",
        f"{SCENARIO_GROUNDING_PHASE}.prompt.txt",
        "scenario_grounding_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = _isolated_zip_path(bundle_dir, SCENARIO_GROUNDING_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()


def _archive_policy_materiality_generation(
    bundle_dir: Path, *, bucket: str = "stale-policy-materiality"
) -> None:
    """Move one top-level policy-materiality review generation into history."""
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / _REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{POLICY_MATERIALITY_PHASE}.json",
        f"{POLICY_MATERIALITY_PHASE}.prompt.txt",
        "policy_materiality_preview.json",
        "proof_trust_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = _isolated_zip_path(bundle_dir, POLICY_MATERIALITY_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()




def _archive_proof_trust_generation(
    bundle_dir: Path, *, bucket: str = "stale-proof-trust"
) -> None:
    """Move one top-level Step-22 proof-trust review generation into history."""
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / _REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{PROOF_TRUST_PHASE}.json",
        f"{PROOF_TRUST_PHASE}.prompt.txt",
        "proof_trust_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = _isolated_zip_path(bundle_dir, PROOF_TRUST_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()


def _archive_target_fidelity_generation(
    bundle_dir: Path, *, bucket: str = "stale-target-fidelity"
) -> None:
    """Move one top-level Step-23 target-fidelity review generation into history."""
    bundle_dir = Path(bundle_dir)
    root = bundle_dir / _REFINEMENT_HISTORY_DIR / bucket
    root.mkdir(parents=True, exist_ok=True)
    used = {p.name for p in root.iterdir() if p.is_dir()}
    n = 1
    while f"generation-{n:04d}" in used:
        n += 1
    dst = root / f"generation-{n:04d}"
    dst.mkdir(parents=True, exist_ok=False)
    moved = False
    for name in (
        f"{TARGET_FIDELITY_PHASE}.json",
        f"{TARGET_FIDELITY_PHASE}.prompt.txt",
        "target_fidelity_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst / path.name))
            moved = True
    zip_path = _isolated_zip_path(bundle_dir, TARGET_FIDELITY_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst / zip_path.name))
        moved = True
    if not moved:
        dst.rmdir()


def _archive_legacy_action_identity_review(bundle_dir: Path) -> None:
    """Retire a pre-v0.2 identity review so a fresh v0.2 pack can be emitted."""
    _archive_action_identity_generation(
        bundle_dir, bucket="legacy-action-identity"
    )


def _rewrite_expr_symbol_refs(expr: Any, mapping: dict[str, str]) -> Any:
    """Return Expr with only REF symbol ids rewritten by ``mapping``."""
    if expr is None or not mapping:
        return expr
    from app.dsl.ast import Expr  # noqa: PLC0415

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            out = {k: walk(v) for k, v in value.items()}
            if out.get("op") == "ref":
                sid = str(out.get("symbol_id") or "")
                if sid in mapping:
                    out["symbol_id"] = mapping[sid]
            return out
        if isinstance(value, list):
            return [walk(v) for v in value]
        return value

    raw = expr.model_dump(mode="json") if hasattr(expr, "model_dump") else expr
    return Expr.model_validate(walk(raw))


def build_action_identity_preview(
    module: Any,
    premise_expr: Any,
    conclusion_expr: Any,
    decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a reversible relation-aware action-identity theory preview.

    ``equivalent_proposition`` is the only relation allowed to collapse Boolean
    symbol references. ``same_action_family`` may align action_id metadata across
    modalities but never aliases propositions. ``same_action_constrained`` is
    deliberately *not* applied to the theory: its qualifier must first be moved
    into a guard/condition/exception by a localized CAR repair.
    """
    from app.dsl.ast import SymbolDecl  # noqa: PLC0415
    from app.dsl.typecheck import validate_module  # noqa: PLC0415

    decl_by_sid = {
        str(getattr(d, "symbol_id", "")): d
        for d in getattr(module, "declarations", ()) or ()
        if isinstance(d, SymbolDecl)
    }
    equivalent = [d for d in decisions if d.get("relation") == "equivalent_proposition"]
    family = [d for d in decisions if d.get("relation") == "same_action_family"]
    constrained = [d for d in decisions if d.get("relation") == "same_action_constrained"]
    merge_pairs = [*equivalent, *family]
    if not merge_pairs:
        return {
            "module": module,
            "premise": premise_expr,
            "conclusion": conclusion_expr,
            "equivalent_pairs": 0,
            "family_pairs": 0,
            "constrained_pairs": constrained,
            "components": [],
            "ref_mapping": {},
            "rewritten_refs": 0,
            "changed": False,
        }

    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for row in merge_pairs:
        a, b = row["query_symbol"], row["neighbor_symbol"]
        if a not in decl_by_sid or b not in decl_by_sid:
            raise BenchConfigError(
                f"ERROR: action-identity preview references undeclared symbol(s): {a}, {b}."
            )
        union(a, b)

    groups: dict[str, set[str]] = {}
    for sid in parent:
        groups.setdefault(find(sid), set()).add(sid)

    # A merge component may not contain a pair explicitly classified as
    # constrained/distinct/uncertain.  If it does, transitivity would silently
    # erase exactly the distinction that the semantic review preserved.
    non_merge = {
        frozenset((d["query_symbol"], d["neighbor_symbol"])): d["relation"]
        for d in decisions if d.get("relation") not in {
            "equivalent_proposition", "same_action_family"
        }
    }
    for members in groups.values():
        for pair, relation in non_merge.items():
            if pair.issubset(members):
                raise BenchConfigError(
                    "ERROR: inconsistent action-identity review: transitive merge component "
                    f"also contains an explicit {relation} pair {sorted(pair)}."
                )

    query_symbols = set(_collect_symbol_ids(conclusion_expr))
    canonical_action_by_sid: dict[str, str] = {}
    component_rows: list[dict[str, Any]] = []

    for members in groups.values():
        symbols = sorted(members)
        query_members = [sid for sid in symbols if sid in query_symbols]
        action_candidates = [
            (0 if sid in query_members else 1,
             len(str(getattr(decl_by_sid[sid], "action_id", "") or "")),
             str(getattr(decl_by_sid[sid], "action_id", "") or ""), sid)
            for sid in symbols
        ]
        _, _, canonical_action_id, _ = min(action_candidates)
        if not canonical_action_id:
            raise BenchConfigError(
                "ERROR: action-family preview requires existing action_id metadata for "
                + ", ".join(symbols)
            )
        for sid in symbols:
            canonical_action_by_sid[sid] = canonical_action_id
        component_rows.append({
            "members": symbols,
            "query_members": sorted(query_members),
            "canonical_action_id": canonical_action_id,
        })

    # Only exact proposition equivalence can rewrite references.  Build a
    # separate equivalence relation so family-only links never collapse Bools.
    eq_parent: dict[str, str] = {}

    def eq_find(x: str) -> str:
        eq_parent.setdefault(x, x)
        while eq_parent[x] != x:
            eq_parent[x] = eq_parent[eq_parent[x]]
            x = eq_parent[x]
        return x

    def eq_union(a: str, b: str) -> None:
        ra, rb = eq_find(a), eq_find(b)
        if ra != rb:
            eq_parent[max(ra, rb)] = min(ra, rb)

    for row in equivalent:
        eq_union(row["query_symbol"], row["neighbor_symbol"])

    eq_groups: dict[str, set[str]] = {}
    for sid in eq_parent:
        eq_groups.setdefault(eq_find(sid), set()).add(sid)

    ref_mapping: dict[str, str] = {}
    for members in eq_groups.values():
        symbols = sorted(members)
        modalities = {str(getattr(decl_by_sid[sid], "modality", "") or "") for sid in symbols}
        if len(modalities) != 1:
            raise BenchConfigError(
                "ERROR: equivalent_proposition component spans multiple modalities: "
                + ", ".join(symbols)
            )
        qsame = sorted(sid for sid in symbols if sid in query_symbols)
        rep = qsame[0] if qsame else symbols[0]
        for sid in symbols:
            if sid != rep:
                ref_mapping[sid] = rep

    new_decls = []
    for decl in module.declarations:
        sid = str(getattr(decl, "symbol_id", "") or "")
        if sid in canonical_action_by_sid:
            decl = decl.model_copy(update={"action_id": canonical_action_by_sid[sid]})
        new_decls.append(decl)

    new_rules = []
    rewritten_refs = 0
    for rule in module.rules:
        updates: dict[str, Any] = {}
        for attr in ("guard", "assertion", "source_condition", "source_outcome"):
            old = getattr(rule, attr, None)
            if old is None:
                continue
            new = _rewrite_expr_symbol_refs(old, ref_mapping)
            if new != old:
                rewritten_refs += 1
                updates[attr] = new
        old_ex = tuple(getattr(rule, "exceptions", ()) or ())
        if old_ex:
            new_ex = tuple(_rewrite_expr_symbol_refs(x, ref_mapping) for x in old_ex)
            if new_ex != old_ex:
                rewritten_refs += 1
                updates["exceptions"] = new_ex
        new_rules.append(rule.model_copy(update=updates) if updates else rule)

    preview_module = module.model_copy(update={
        "declarations": tuple(new_decls),
        "rules": tuple(new_rules),
    })
    validate_module(preview_module)
    preview_premise = _rewrite_expr_symbol_refs(premise_expr, ref_mapping)
    preview_conclusion = _rewrite_expr_symbol_refs(conclusion_expr, ref_mapping)
    return {
        "module": preview_module,
        "premise": preview_premise,
        "conclusion": preview_conclusion,
        "equivalent_pairs": len(equivalent),
        "family_pairs": len(family),
        "constrained_pairs": constrained,
        "components": component_rows,
        "ref_mapping": ref_mapping,
        "rewritten_refs": rewritten_refs,
        "changed": True,
    }


_REFINEMENT_HISTORY_DIR = "refinement_history"
_REFINEMENT_PREVIEW_DIR = ".refinement_preview"
_REFINEMENT_IDENTITY_KEYS = {
    "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
}


def _canonical_json_value(value: Any) -> Any:
    """Return a deterministic JSON-compatible value for semantic comparisons."""
    if isinstance(value, dict):
        return {k: _canonical_json_value(value[k]) for k in sorted(value)}
    if isinstance(value, list):
        return [_canonical_json_value(v) for v in value]
    return value


def _refinement_semantic_view(phase: str, payload: Any) -> Any:
    """Project a refinement/base payload onto the fields that affect meaning.

    Phase-2 identity/provenance fields change whenever the policy is rebuilt and
    therefore are deliberately excluded.  CAR atom order is not logical order,
    so compare the atom list as a multiset of canonical JSON values.  Other
    phase lists are kept in their emitted order because they may carry ordered
    group/diagnostic content even when the solver formula is equivalent.
    """
    if not isinstance(payload, dict):
        return _canonical_json_value(payload)
    if phase == "car":
        atoms = payload.get("atoms")
        if not isinstance(atoms, list):
            return _canonical_json_value(payload)
        encoded = [
            json.dumps(
                _canonical_json_value(atom),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            for atom in atoms
        ]
        atom_view = tuple(sorted(encoded))
        if payload.get("scope_definitions"):
            scope_view = tuple(sorted(json.dumps(d, sort_keys=True, separators=(",", ":"))
                                      for d in payload["scope_definitions"]))
            return {"atoms": atom_view, "scope_definitions": scope_view}
        return atom_view
    if phase in {"scenario", "question"}:
        return _canonical_json_value({
            k: v for k, v in payload.items() if k not in _REFINEMENT_IDENTITY_KEYS
        })
    return _canonical_json_value(payload)


def _refinement_semantically_equal(phase: str, refined: Any, original: Any) -> bool:
    return _refinement_semantic_view(phase, refined) == _refinement_semantic_view(phase, original)


def _refinement_preview_dir(bundle_dir: Path) -> Path:
    return Path(bundle_dir) / _REFINEMENT_PREVIEW_DIR


def _next_refinement_history_dir(bundle_dir: Path) -> Path:
    root = Path(bundle_dir) / _REFINEMENT_HISTORY_DIR
    root.mkdir(parents=True, exist_ok=True)
    used: set[int] = set()
    for child in root.iterdir():
        m = re.fullmatch(r"round-(\d{4})", child.name)
        if m:
            used.add(int(m.group(1)))
    n = 1
    while n in used:
        n += 1
    out = root / f"round-{n:04d}"
    out.mkdir(parents=True, exist_ok=False)
    return out


def _archive_file_if_present(src: Path, dst_dir: Path) -> None:
    if not src.exists() or not src.is_file():
        return
    dst_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst_dir / src.name)


def _move_top_level_refinement_artifacts(bundle_dir: Path, dst_dir: Path) -> None:
    """Retire every currently visible refine_* artifact into nested history.

    This is what gives --apply-refine-all its freshness guarantee: after this
    helper returns there are no old top-level refine_* prompt/JSON files that a
    subsequent --refine-bundle pass could be mistaken for.  History is nested
    and no refinement discovery code recurses into it.
    """
    dst_dir.mkdir(parents=True, exist_ok=True)
    for path in sorted(Path(bundle_dir).glob("refine_*")):
        if path.is_file():
            shutil.move(str(path), str(dst_dir / path.name))
    # Isolated zips are written next to the bundle rather than inside it.
    # Retire the known refinement zips as part of the same generation so an
    # old upload pack cannot masquerade as output from the fresh round.
    for phase in ("refine_car", ACTION_IDENTITY_PHASE, SCENARIO_GROUNDING_PHASE, POLICY_MATERIALITY_PHASE, PROOF_TRUST_PHASE, TARGET_FIDELITY_PHASE, "refine_scenario", "refine_question"):
        zip_path = _isolated_zip_path(Path(bundle_dir), phase)
        if zip_path.exists() and zip_path.is_file():
            shutil.move(str(zip_path), str(dst_dir / zip_path.name))
    for preview_name in (
        "action_identity_preview.json",
        "scenario_grounding_preview.json",
        "policy_materiality_preview.json",
        "proof_trust_preview.json",
        "target_fidelity_preview.json",
    ):
        preview_path = Path(bundle_dir) / preview_name
        if preview_path.exists() and preview_path.is_file():
            shutil.move(str(preview_path), str(dst_dir / preview_path.name))


def _move_scenario_grounding_commit_artifacts(bundle_dir: Path, dst_dir: Path) -> None:
    """Retire exactly the auxiliary grounding generation used by one commit."""
    bundle_dir = Path(bundle_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    for name in (
        f"{SCENARIO_GROUNDING_PHASE}.json",
        f"{SCENARIO_GROUNDING_PHASE}.prompt.txt",
        "scenario_grounding_preview.json",
    ):
        path = bundle_dir / name
        if path.exists() and path.is_file():
            shutil.move(str(path), str(dst_dir / path.name))
    zip_path = _isolated_zip_path(bundle_dir, SCENARIO_GROUNDING_PHASE)
    if zip_path.exists() and zip_path.is_file():
        shutil.move(str(zip_path), str(dst_dir / zip_path.name))


def apply_scenario_grounding_bundle(
    bundle_dir: Path,
    *,
    scenario_text: str,
) -> dict[str, Any]:
    """Commit one reviewed scenario-grounding generation transactionally.

    The commit criterion is source evidence only. Every current review decision
    classified as ``entailed`` or ``contradicted`` and backed by an exact
    scenario substring contributes its explicit literal. ``not_stated`` and
    ``uncertain`` are reviewed no-ops. The dry-run verifier transition is
    recorded for analysis but is deliberately *not* an acceptance criterion.

    A Step-20 preview binds the review to the exact CAR/scenario/question base
    files. Any phase drift, changed review, stale candidate set, or premise
    conflict aborts before mutation. The full live base generation is archived
    so ``bench/restore_refinement_round.py`` can restore it.
    """
    bundle_dir = Path(bundle_dir)
    grounding_json = bundle_dir / f"{SCENARIO_GROUNDING_PHASE}.json"
    preview_json = bundle_dir / "scenario_grounding_preview.json"

    if not _phase_filled(grounding_json):
        print("  No filled refine_scenario_grounding.json; nothing to commit.")
        return {"stage": "no_scenario_grounding", "reason": "no_filled_review"}
    if not preview_json.exists():
        raise BenchConfigError(
            "ERROR: --apply-scenario-grounding requires a fresh "
            "scenario_grounding_preview.json. Re-run --refine-bundle with the filled "
            "review before applying it."
        )

    preview = _read_json_maybe_fenced(preview_json)
    if not isinstance(preview, dict) or preview.get("schema_version") != "0.2":
        raise BenchConfigError(
            "ERROR: scenario grounding preview predates the controlled Step-20 commit "
            "contract. Re-run --refine-bundle with the filled grounding review first."
        )
    if preview.get("committed") is True:
        raise BenchConfigError(
            "ERROR: scenario grounding preview is already marked committed; refusing "
            "to apply the same review twice."
        )
    if _sha256_text(scenario_text) != str(preview.get("scenario_text_sha256") or ""):
        raise BenchConfigError(
            "ERROR: source scenario changed after the grounding review; re-run "
            "--refine-bundle before applying it."
        )

    expected_phase_hashes = preview.get("base_phase_sha256")
    if not isinstance(expected_phase_hashes, dict):
        raise BenchConfigError("ERROR: grounding preview is missing base phase fingerprints.")
    for phase, filename in (
        ("car", "formalize_car.json"),
        ("scenario", "scenario.json"),
        ("question", "question.json"),
    ):
        path = bundle_dir / filename
        if not _phase_filled(path):
            raise BenchConfigError(
                f"ERROR: live {filename} is missing or a placeholder; grounding commit aborted."
            )
        current = _sha256_file(path)
        if current != str(expected_phase_hashes.get(phase) or ""):
            raise BenchConfigError(
                f"ERROR: {filename} changed after the grounding dry-run; no files were "
                "modified. Re-run --refine-bundle to rebuild the grounding frontier."
            )
    if _sha256_file(grounding_json) != str(preview.get("review_sha256") or ""):
        raise BenchConfigError(
            "ERROR: refine_scenario_grounding.json changed after the dry-run; re-run "
            "--refine-bundle before applying it."
        )

    candidates = preview.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise BenchConfigError("ERROR: grounding preview contains no candidate frontier.")
    candidate_sha = _sha256_text(json.dumps(
        _canonical_json_value(candidates),
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ))
    if candidate_sha != str(preview.get("candidate_sha256") or ""):
        raise BenchConfigError("ERROR: grounding preview candidate fingerprint is corrupt.")

    review = _read_json_maybe_fenced(grounding_json)
    decisions = _validate_scenario_grounding_review(
        review, candidates, scenario_text=scenario_text,
    )
    # Evidence failures are fail-soft during review, but an application must not
    # silently commit a downgraded row.
    if any(d.get("validation_warning") for d in decisions):
        raise BenchConfigError(
            "ERROR: grounding review contains evidence-validation downgrades; re-review "
            "the affected candidates before committing."
        )

    scenario_path = bundle_dir / "scenario.json"
    scenario_payload = _read_json_maybe_fenced(scenario_path)
    if not isinstance(scenario_payload, dict) or "premise" not in scenario_payload:
        raise BenchConfigError("ERROR: scenario.json is not a valid premise envelope.")
    from app.dsl.ast import Expr  # noqa: PLC0415
    premise_expr = Expr.model_validate(scenario_payload["premise"])
    rebuilt = build_scenario_grounding_preview(
        premise_expr, decisions, expr_cls=Expr,
    )
    if rebuilt["conflicts"]:
        raise BenchConfigError(
            "ERROR: reviewed scenario grounding conflicts with the current explicit "
            "premise for symbol(s): " + ", ".join(rebuilt["conflicts"])
        )
    if _canonical_json_value(rebuilt["added"]) != _canonical_json_value(
        preview.get("added_literals") or []
    ):
        raise BenchConfigError(
            "ERROR: grounding application no longer reproduces the reviewed dry-run; "
            "no files were modified. Re-run --refine-bundle."
        )

    accepted = [
        d for d in decisions if d.get("relation") in {"entailed", "contradicted"}
    ]
    history = _next_refinement_history_dir(bundle_dir)
    originals_dir = history / "originals"
    submitted_dir = history / "submitted_refinements"
    for name in (
        "formalize_car.json", "formalize_car.prompt.txt",
        "scenario.json", "scenario.prompt.txt",
        "question.json", "question.prompt.txt",
        "manifest.json", "OPERATOR.md",
    ):
        _archive_file_if_present(bundle_dir / name, originals_dir)

    changed = bool(rebuilt["added"])
    if changed:
        scenario_payload["premise"] = rebuilt["premise"].model_dump(
            mode="json", exclude_none=True, exclude_defaults=True,
        )
        scenario_path.write_text(
            json.dumps(scenario_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    _move_scenario_grounding_commit_artifacts(bundle_dir, submitted_dir)
    if changed:
        # Every top-level refinement pack was selected against the old premise.
        # Do not allow a later command to consume that query-guided generation
        # as though it were fresh after a semantic scenario change.
        _move_top_level_refinement_artifacts(
            bundle_dir, history / "invalidated_refinements",
        )

    manifest = _load_manifest(bundle_dir)
    phases = dict(manifest.get("phases") or {})
    phases.pop(SCENARIO_GROUNDING_PHASE, None)
    if changed:
        for phase in (
            "refine_car", CORE_CHECK_PHASE, ACTION_IDENTITY_PHASE,
            POLICY_MATERIALITY_PHASE, PROOF_TRUST_PHASE, TARGET_FIDELITY_PHASE, "refine_scenario", "refine_question",
        ):
            phases.pop(phase, None)
        manifest.pop("pending_phase2_refinement", None)
        manifest.pop("pending_policy_refinement", None)
    manifest["phases"] = phases
    manifest["last_scenario_grounding_commit"] = {
        "history_round": history.name,
        "accepted_decisions": len(accepted),
        "added_literals": rebuilt["added"],
        "source_only_acceptance": True,
    }
    _save_manifest(bundle_dir, manifest)

    commit = {
        "commit_type": "scenario_grounding",
        "schema_version": "0.1",
        "source_only_acceptance": True,
        "accepted_decisions": accepted,
        "added_literals": rebuilt["added"],
        "changed": changed,
        "dry_run_transition": str(preview.get("transition") or ""),
        "dry_run_old_finding": str(preview.get("old_finding") or ""),
        "dry_run_preview_finding": str(preview.get("preview_finding") or ""),
        "base_phase_sha256": expected_phase_hashes,
        "review_sha256": str(preview.get("review_sha256") or ""),
    }
    (history / "commit.json").write_text(
        json.dumps(commit, ensure_ascii=False, indent=2), encoding="utf-8",
    )

    if changed:
        print(
            "  Scenario grounding committed: "
            f"accepted={len(accepted)}; added_literals={len(rebuilt['added'])}."
        )
    else:
        print(
            "  Scenario grounding reviewed with no new explicit literals: "
            f"accepted={len(accepted)}; added_literals=0."
        )
    print(f"  Archived grounding generation and prior base state: {history}")
    print("  Acceptance used source evidence only; dry-run verifier transition was not a gate.")
    return {
        "stage": "scenario_grounding_committed" if changed else "scenario_grounding_noop",
        "history_dir": str(history),
        "accepted_decisions": len(accepted),
        "added_literals": len(rebuilt["added"]),
        "changed": changed,
    }


def _write_refine_phase_from_preview(
    bundle_dir: Path,
    preview_bundle: Path,
    *,
    phase: str,
) -> dict[str, Any]:
    system_prompt, payload = _split_phase_prompt_file(preview_bundle, phase)
    return _write_isolated_phase_pack(
        Path(bundle_dir),
        phase=f"refine_{phase}",
        system_prompt=system_prompt,
        user_payload=payload,
        previous_prompt_sha256=None,
    )


def apply_refine_car_only(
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
    """Preview a filled refine_car.json and emit fresh Phase-2 rebuild packs.

    This command intentionally does *not* modify formalize_car.json,
    scenario.json, question.json, or refine_car.json.  The refined CAR is
    composed in a disposable copy of the bundle; its resulting scenario and
    question prompts are exposed as top-level refine_scenario/refine_question
    packs.  The provisional base prompts/manifest are retained only in the
    nested .refinement_preview directory for a later transactional
    --apply-refine-all commit.
    """
    _require_car_monolithic(formalize_mode, "--apply-refine-car")
    bundle_dir = Path(bundle_dir)
    refine_car_path = bundle_dir / "refine_car.json"
    if not _phase_filled(refine_car_path):
        # Batch-safe no-op: callers intentionally run --apply-refine-car over an
        # entire work tree, including items that never emitted a CAR refinement.
        # Absence/a placeholder is not a failed refinement and, critically, must
        # not invalidate the live Phase-2 translations.
        print("  No filled refine_car.json; nothing to preview. Live bundle left unchanged.")
        return {"stage": "no_refinement", "reason": "no_filled_refine_car"}
    # Parse now so malformed JSON fails before we touch preview state.
    refined_raw = _read_json_maybe_fenced(refine_car_path)
    _parse_refinement_car_payload(refined_raw)

    live_car_path = bundle_dir / "formalize_car.json"
    if _phase_filled(live_car_path):
        live_car = _read_json_maybe_fenced(live_car_path)
        if _refinement_semantically_equal("car", refined_raw, live_car):
            # A semantic CAR no-op does not require rebuilt scenario/question
            # translations. Do not manufacture refine_scenario/refine_question
            # placeholders for it; leave every live and pending artifact intact.
            print(
                "  refine_car.json is semantically identical to formalize_car.json; "
                "nothing to preview. Live bundle left unchanged."
            )
            return {"stage": "no_refinement", "reason": "semantic_car_noop"}

    preview_dir = _refinement_preview_dir(bundle_dir)
    if preview_dir.exists():
        shutil.rmtree(preview_dir)
    preview_dir.mkdir(parents=True, exist_ok=True)

    # Retire any older top-level phase-2 refine artifacts before writing the new
    # generation.  They are not inspected or applied by this CAR-only command.
    retired = preview_dir / "retired_before_preview"
    for phase_name in ("refine_scenario", "refine_question", ACTION_IDENTITY_PHASE, SCENARIO_GROUNDING_PHASE, POLICY_MATERIALITY_PHASE, PROOF_TRUST_PHASE, TARGET_FIDELITY_PHASE):
        for suffix in (".json", ".prompt.txt"):
            path = bundle_dir / f"{phase_name}{suffix}"
            if path.exists() and path.is_file():
                retired.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(retired / path.name))
    for phase_name in (ACTION_IDENTITY_PHASE, SCENARIO_GROUNDING_PHASE, POLICY_MATERIALITY_PHASE, PROOF_TRUST_PHASE, TARGET_FIDELITY_PHASE):
        zip_path = _isolated_zip_path(bundle_dir, phase_name)
        if zip_path.exists() and zip_path.is_file():
            retired.mkdir(parents=True, exist_ok=True)
            shutil.move(str(zip_path), str(retired / zip_path.name))
    for preview_name in ("action_identity_preview.json", "scenario_grounding_preview.json", "policy_materiality_preview.json", "proof_trust_preview.json", "target_fidelity_preview.json"):
        preview_path = bundle_dir / preview_name
        if preview_path.exists() and preview_path.is_file():
            retired.mkdir(parents=True, exist_ok=True)
            shutil.move(str(preview_path), str(retired / preview_path.name))

    with tempfile.TemporaryDirectory(prefix="policyproof-refine-car-") as tmp:
        preview_bundle = Path(tmp) / "bundle"
        shutil.copytree(
            bundle_dir,
            preview_bundle,
            ignore=shutil.ignore_patterns(_REFINEMENT_HISTORY_DIR, _REFINEMENT_PREVIEW_DIR),
        )
        (preview_bundle / "formalize_car.json").write_text(
            json.dumps(refined_raw, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        advance_frontier_bundle(
            preview_bundle,
            item_id=item_id,
            formalize_mode=formalize_mode,
            scenario_text=scenario_text,
            question_text=question_text,
            proposal_id=proposal_id,
            document_id=document_id,
            span_id=span_id,
            norm_doc=norm_doc,
        )

        # Preserve the provisional *base* state needed for the later atomic
        # commit.  It is nested and therefore never discovered as a live phase.
        for name in (
            "formalize_car.json", "scenario.prompt.txt", "question.prompt.txt", "manifest.json"
        ):
            shutil.copy2(preview_bundle / name, preview_dir / name)

        packs = {
            phase: _write_refine_phase_from_preview(bundle_dir, preview_bundle, phase=phase)
            for phase in ("scenario", "question")
        }

        # The temporary advance_frontier_bundle call above also prints its own
        # bundle_scenario.zip / bundle_question.zip paths inside the temporary
        # directory. Those files disappear when this context exits. The real
        # operator artifacts are the persistent isolated refine_* packs written
        # next to the live bundle by _write_refine_phase_from_preview. Validate
        # both phases before reporting preview success so a half-written preview
        # cannot later fail mysteriously in --apply-refine-all.
        missing_artifacts: list[str] = []
        for phase in ("scenario", "question"):
            pack = packs.get(phase) or {}
            prompt_path = bundle_dir / f"refine_{phase}.prompt.txt"
            json_path = bundle_dir / f"refine_{phase}.json"
            zip_path = Path(str(pack.get("zip") or _isolated_zip_path(bundle_dir, f"refine_{phase}")))
            for label, path in (
                (f"refine_{phase}.prompt.txt", prompt_path),
                (f"refine_{phase}.json", json_path),
                (f"{bundle_dir.name}_refine_{phase}.zip", zip_path),
            ):
                if not path.exists() or not path.is_file():
                    missing_artifacts.append(f"{label} ({path})")
        if missing_artifacts:
            raise BenchConfigError(
                "ERROR: --apply-refine-car failed to persist the complete Phase-2 "
                "preview; missing: " + ", ".join(missing_artifacts)
            )

    car_bytes = json.dumps(refined_raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    (preview_dir / "preview_meta.json").write_text(
        json.dumps({
            "refine_car_sha256": _sha256_text(car_bytes),
            "created_from": "refine_car.json",
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("  CAR refinement previewed; live base files were not changed.")
    print("  refine_car.json was left intact.")
    for phase in ("scenario", "question"):
        print(f"  Refine-{phase} zip: {packs[phase]['zip']}")
        print(f"  Fill:             refine_{phase}.json")
    print("  Then run --apply-refine-all to commit the batch and start a fresh refine round.")
    return {"stage": "car_preview", "packs": packs, "preview_dir": str(preview_dir)}


def _load_refinement_preview_meta(bundle_dir: Path) -> dict[str, Any]:
    path = _refinement_preview_dir(bundle_dir) / "preview_meta.json"
    if not path.exists():
        return {}
    raw = _read_json_maybe_fenced(path)
    return raw if isinstance(raw, dict) else {}


def apply_refine_all_bundle(bundle_dir: Path) -> dict[str, Any]:
    """Transactionally promote the current top-level filled refine_*.json batch.

    Every filled CAR/scenario/question refinement is compared to its live
    original while ignoring only Phase-2 identity metadata. Auxiliary
    action-identity reviews are verifier diagnostics, not promotable base phases;
    any top-level generation left from the preceding dry-run is archived before
    batch validation. Semantic no-op submissions are also successful outcomes:
    they are archived as reviewed-but-unchanged and the caller may continue with
    a fresh verifier round. If at least one promotable phase differs, every
    filled promotable refinement in the batch is promoted atomically.
    """
    bundle_dir = Path(bundle_dir)
    submitted_car = bundle_dir / "refine_car.json"
    if _phase_filled(submitted_car):
        _parse_refinement_car_payload(_read_json_maybe_fenced(submitted_car))

    # Action-identity review is consumed by its own verifier dry-run and must not
    # block the later CAR/scenario/question commit merely because its filled JSON
    # remains visible at top level. Retire the complete generation first.
    identity_artifacts = [
        bundle_dir / f"{ACTION_IDENTITY_PHASE}.json",
        bundle_dir / f"{ACTION_IDENTITY_PHASE}.prompt.txt",
        bundle_dir / "action_identity_preview.json",
        _isolated_zip_path(bundle_dir, ACTION_IDENTITY_PHASE),
    ]
    if any(path.exists() for path in identity_artifacts):
        print("  Retiring auxiliary action-identity review before refinement commit.")
        _archive_action_identity_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    grounding_artifacts = [
        bundle_dir / f"{SCENARIO_GROUNDING_PHASE}.json",
        bundle_dir / f"{SCENARIO_GROUNDING_PHASE}.prompt.txt",
        bundle_dir / "scenario_grounding_preview.json",
        _isolated_zip_path(bundle_dir, SCENARIO_GROUNDING_PHASE),
    ]
    if any(path.exists() for path in grounding_artifacts):
        print("  Retiring auxiliary scenario-grounding review before refinement commit.")
        _archive_scenario_grounding_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    materiality_artifacts = [
        bundle_dir / f"{POLICY_MATERIALITY_PHASE}.json",
        bundle_dir / f"{POLICY_MATERIALITY_PHASE}.prompt.txt",
        bundle_dir / "policy_materiality_preview.json",
        _isolated_zip_path(bundle_dir, POLICY_MATERIALITY_PHASE),
    ]
    if any(path.exists() for path in materiality_artifacts):
        print("  Retiring auxiliary policy-materiality review before refinement commit.")
        _archive_policy_materiality_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    proof_trust_artifacts = [
        bundle_dir / f"{PROOF_TRUST_PHASE}.json",
        bundle_dir / f"{PROOF_TRUST_PHASE}.prompt.txt",
        bundle_dir / "proof_trust_preview.json",
        _isolated_zip_path(bundle_dir, PROOF_TRUST_PHASE),
    ]
    if any(path.exists() for path in proof_trust_artifacts):
        print("  Retiring auxiliary proof-trust review before refinement commit.")
        _archive_proof_trust_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    target_fidelity_artifacts = [
        bundle_dir / f"{TARGET_FIDELITY_PHASE}.json",
        bundle_dir / f"{TARGET_FIDELITY_PHASE}.prompt.txt",
        bundle_dir / "target_fidelity_preview.json",
        _isolated_zip_path(bundle_dir, TARGET_FIDELITY_PHASE),
    ]
    if any(path.exists() for path in target_fidelity_artifacts):
        print("  Retiring auxiliary target-fidelity review before refinement commit.")
        _archive_target_fidelity_generation(
            bundle_dir, bucket="consumed-before-apply-refine-all"
        )

    known = {
        "car": (bundle_dir / "refine_car.json", bundle_dir / "formalize_car.json"),
        "scenario": (bundle_dir / "refine_scenario.json", bundle_dir / "scenario.json"),
        "question": (bundle_dir / "refine_question.json", bundle_dir / "question.json"),
    }
    unknown_filled = []
    for path in bundle_dir.glob("refine_*.json"):
        stem = path.stem.removeprefix("refine_")
        if stem not in known and _phase_filled(path):
            unknown_filled.append(path.name)
    if unknown_filled:
        raise BenchConfigError(
            "ERROR: --apply-refine-all found unsupported filled refinement file(s): "
            + ", ".join(sorted(unknown_filled))
        )

    filled: dict[str, tuple[Path, Path, Any, Any]] = {}
    comparisons: dict[str, bool] = {}
    for phase, (refined_path, original_path) in known.items():
        if not _phase_filled(refined_path):
            continue
        if not _phase_filled(original_path):
            raise BenchConfigError(
                f"ERROR: cannot compare {refined_path.name}: original {original_path.name} "
                "is missing or still a placeholder."
            )
        refined = _read_json_maybe_fenced(refined_path)
        original = _read_json_maybe_fenced(original_path)
        same = _refinement_semantically_equal(phase, refined, original)
        filled[phase] = (refined_path, original_path, refined, original)
        comparisons[phase] = same

    if not filled:
        # Batch-safe no-op. --apply-refine-all is expected to be runnable over
        # every bundle after any refinement generation; most bundles may have
        # no refinement at all. In that case it must not touch the base JSONs,
        # manifests, preview state, or refinement namespace, and it must not
        # fall through into an automatic fresh --refine-bundle run.
        print("  No filled top-level refine_*.json files; nothing to commit. Live bundle left unchanged.")
        return {"stage": "no_refinement", "reason": "no_filled_refinement"}
    if all(comparisons.values()):
        # A reviewer deciding that the current encoding is already faithful is a
        # valid refinement result, not a pipeline failure. Preserve that result
        # in history, retire the submitted top-level generation, and let the CLI
        # continue with an ordinary fresh verifier/refinement round.
        history = _next_refinement_history_dir(bundle_dir)
        originals_dir = history / "originals"
        submitted_dir = history / "submitted_refinements"
        for name in (
            "formalize_car.json", "formalize_car.prompt.txt",
            "scenario.json", "scenario.prompt.txt",
            "question.json", "question.prompt.txt",
            "manifest.json", "OPERATOR.md",
        ):
            _archive_file_if_present(bundle_dir / name, originals_dir)
        _move_top_level_refinement_artifacts(bundle_dir, submitted_dir)
        preview_dir = _refinement_preview_dir(bundle_dir)
        if preview_dir.exists():
            shutil.move(str(preview_dir), str(history / "preview_state"))
        (history / "commit.json").write_text(
            json.dumps({
                "semantic_equal": comparisons,
                "promoted_phases": [],
                "car_changed": False,
                "noop": True,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        detail = ", ".join(f"refine_{p}.json" for p in filled)
        print(f"  Refinement reviewed with no semantic changes: {detail}.")
        print(f"  Archived no-op refinement batch: {history}")
        return {
            "stage": "refinement_noop",
            "history_dir": str(history),
            "semantic_equal": comparisons,
            "car_changed": False,
        }

    # A commit may only start from a complete live generation. In particular,
    # never let a question-only refinement commit on top of scenario/question
    # placeholders left by an interrupted or legacy workflow and then discover
    # the damage only when the automatic fresh verifier round starts. This is a
    # pure preflight check: no files have been changed yet.
    live_required = {
        "car": bundle_dir / "formalize_car.json",
        "scenario": bundle_dir / "scenario.json",
        "question": bundle_dir / "question.json",
    }
    incomplete_live = [name for name, path in live_required.items() if not _phase_filled(path)]
    if incomplete_live:
        raise BenchConfigError(
            "ERROR: live bundle is incomplete before refinement commit; no files were changed. "
            "Missing/placeholder base phase(s): " + ", ".join(incomplete_live)
        )

    car_changed = "car" in filled and not comparisons["car"]
    preview_dir = _refinement_preview_dir(bundle_dir)
    if car_changed:
        missing_phase2 = [p for p in ("scenario", "question") if p not in filled]
        if missing_phase2:
            raise BenchConfigError(
                "ERROR: refined CAR changes policy semantics, so --apply-refine-all requires "
                "both filled refine_scenario.json and refine_question.json generated by "
                "--apply-refine-car; missing: " + ", ".join(missing_phase2)
            )
        meta = _load_refinement_preview_meta(bundle_dir)
        car_bytes = json.dumps(
            filled["car"][2], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        if meta.get("refine_car_sha256") != _sha256_text(car_bytes):
            raise BenchConfigError(
                "ERROR: refine_car.json changed after --apply-refine-car (or preview state is "
                "missing). Re-run --apply-refine-car before --apply-refine-all."
            )
        required_preview = [
            preview_dir / "scenario.prompt.txt",
            preview_dir / "question.prompt.txt",
            preview_dir / "manifest.json",
        ]
        if any(not p.exists() for p in required_preview):
            raise BenchConfigError(
                "ERROR: incomplete CAR preview state. Re-run --apply-refine-car before "
                "--apply-refine-all."
            )

    history = _next_refinement_history_dir(bundle_dir)
    originals_dir = history / "originals"
    submitted_dir = history / "submitted_refinements"
    # Snapshot the whole live base generation that can affect reuse/debugging.
    for name in (
        "formalize_car.json", "formalize_car.prompt.txt",
        "scenario.json", "scenario.prompt.txt",
        "question.json", "question.prompt.txt",
        "manifest.json", "OPERATOR.md",
    ):
        _archive_file_if_present(bundle_dir / name, originals_dir)

    # Install the provisional base prompts/manifest first when the CAR changed;
    # the submitted Phase-2 JSONs were generated against exactly this state.
    if car_changed:
        shutil.copy2(preview_dir / "scenario.prompt.txt", bundle_dir / "scenario.prompt.txt")
        shutil.copy2(preview_dir / "question.prompt.txt", bundle_dir / "question.prompt.txt")
        shutil.copy2(preview_dir / "manifest.json", bundle_dir / "manifest.json")

    target_names = {
        "car": "formalize_car.json",
        "scenario": "scenario.json",
        "question": "question.json",
    }
    for phase, (_refined_path, _original_path, refined, _original) in filled.items():
        (bundle_dir / target_names[phase]).write_text(
            json.dumps(refined, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        state = "unchanged" if comparisons[phase] else "changed"
        print(f"  Promoted refine_{phase}.json -> {target_names[phase]} ({state} semantically).")

    # Archive every old top-level refine_* artifact, including placeholders and
    # prompts for phases that were not filled.  Fresh refinement generation that
    # follows this commit starts from a clean namespace.
    _move_top_level_refinement_artifacts(bundle_dir, submitted_dir)
    if preview_dir.exists():
        shutil.move(str(preview_dir), str(history / "preview_state"))

    (history / "commit.json").write_text(
        json.dumps({
            "semantic_equal": comparisons,
            "promoted_phases": list(filled),
            "car_changed": car_changed,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"  Archived previous generation: {history}")
    print("  Consumed top-level refine_* artifacts were retired; fresh refinement starts clean.")
    return {
        "stage": "refinement_committed",
        "history_dir": str(history),
        "semantic_equal": comparisons,
        "car_changed": car_changed,
    }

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
    """Legacy internal helper for the pre-split sequential refine workflow.

    The public CLI now uses --apply-refine-car / --apply-refine-all.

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

    core_check.json: changed atoms take branch 2a above. If the audited core
    is unchanged and the verifier-first run stored phase-2 diagnostics, only
    those implicated scenario/question translations are emitted next.

    refine_scenario.json / refine_question.json: copied over their corresponding
    phase JSON (with a .prev.json backup), then consumed on the next
    --refine-bundle run.

    Branch 2a consumes the fill it applied (reset to a placeholder), so
    running the legacy helper again cannot re-apply it or, worse, compare it
    against the already-updated atoms and misread that as "rules unchanged".
    """
    bundle_dir = Path(bundle_dir)
    fc_path = bundle_dir / "formalize_car.json"
    refine_path = bundle_dir / "refine_car.json"
    core_path = bundle_dir / f"{CORE_CHECK_PHASE}.json"
    refine_scenario_path = bundle_dir / "refine_scenario.json"
    refine_question_path = bundle_dir / "refine_question.json"
    car_filled = _phase_filled(refine_path)
    core_filled = _phase_filled(core_path)
    scenario_refine_filled = _phase_filled(refine_scenario_path)
    question_refine_filled = _phase_filled(refine_question_path)
    phase2_filled = scenario_refine_filled or question_refine_filled

    if car_filled and core_filled:
        raise BenchConfigError(
            f"ERROR: both {refine_path.name} and {core_path.name} are filled. They are "
            "alternative edits of the same formalize_car.json. Reset the one you do not "
            "want to apply (or re-run --refine-bundle, which retires the stale one)."
        )
    if phase2_filled and (car_filled or core_filled):
        raise BenchConfigError(
            "ERROR: a policy refinement fill and a phase-2 refinement fill are both "
            "present. Apply one refinement stage at a time; re-run --refine-bundle to "
            "retire stale packs if needed."
        )

    if phase2_filled:
        changed_phases: list[str] = []
        for phase, refined_path in (("scenario", refine_scenario_path), ("question", refine_question_path)):
            if not _phase_filled(refined_path):
                continue
            target_path = bundle_dir / f"{phase}.json"
            backup_path = bundle_dir / f"{phase}.prev.json"
            if target_path.exists():
                backup_path.write_text(target_path.read_text(encoding="utf-8"), encoding="utf-8")
            # Parse once so malformed/missing JSON is caught here; semantic/schema
            # validation still belongs to the next consume/refine run.
            refined_payload = _read_json_maybe_fenced(refined_path)
            target_path.write_text(
                json.dumps(refined_payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            _write_phase_placeholder(refined_path, force=True)
            changed_phases.append(phase)
            print(f"  Applied refine_{phase}.json -> {phase}.json (backup: {backup_path.name}).")
        _clear_pending_phase2_refinement(bundle_dir)
        _clear_pending_policy_refinement(bundle_dir)
        print(
            "  Phase-2 refinement applied. Re-run --refine-bundle so the revised typed "
            "claim reaches the verifier and yields fresh solver evidence."
        )
        return {"stage": "phase2_changed", "phases": changed_phases}

    if not car_filled and not core_filled:
        raise BenchConfigError(
            "ERROR: no filled refinement result found. Fill refine_car.json, "
            f"{CORE_CHECK_PHASE}.json, refine_scenario.json, or refine_question.json "
            "from the prompt pack emitted by --refine-bundle."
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
        candidate = _read_json_maybe_fenced(bundle_dir / f"{source_phase}.json")
        if existing_raw.get("scope_definitions") and "scope_definitions" not in candidate:
            raise BenchConfigError("refined CAR must explicitly preserve/revise scope_definitions")
        full_car = {"atoms": refined_atoms}
        if "scope_definitions" in candidate:
            full_car["scope_definitions"] = candidate["scope_definitions"]
        fc_path.write_text(
            json.dumps(full_car, ensure_ascii=False, indent=2), encoding="utf-8",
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
        _clear_pending_phase2_refinement(bundle_dir)
        _clear_pending_policy_refinement(bundle_dir)
        print("  Rules were refined — vocabulary may have changed.")
        print("  scenario.json and question.json have been reset; refill them from")
        print("  the newly-written scenario.prompt.txt / question.prompt.txt, then")
        print(f"  re-run --consume-bundle {bundle_dir} (or --refine-bundle).")
        return {"stage": "rules_changed", "backup": str(backup_path)}

    if core_filled:
        core_result = _apply_core_check(
            bundle_dir, existing_atoms=existing_atoms, apply_changed=apply_changed,
        )
        if core_result.get("stage") == "core_confirmed":
            pending_policy = _load_pending_policy_refinement(bundle_dir)
            if pending_policy:
                pack = maybe_write_refine_bundle(
                    bundle_dir,
                    proposal_id=proposal_id,
                    unsupported_fragment_texts=pending_policy,
                    policy_text=_policy_text_from_formalize_pack(bundle_dir),
                )
                _clear_pending_policy_refinement(bundle_dir)
                if pack is not None:
                    print(
                        "  Core rules were kept unchanged; advancing to the pending "
                        "query-relevant unsupported policy fragment(s) before Phase 2."
                    )
                    return {
                        **core_result,
                        "stage": "policy_unsupported",
                        "source": CORE_CHECK_PHASE,
                        "refine_car_pack": pack,
                    }
            pending = _load_pending_phase2_refinement(bundle_dir)
            if pending:
                packs: dict[str, Any] = {}
                print(
                    "  Core rules were kept unchanged; moving only to the phase-2 "
                    "translations that already carried diagnostics."
                )
                for phase, diagnostics in pending.items():
                    packs[phase] = write_refine_bundle_for_phase(
                        bundle_dir, phase=phase, targets=diagnostics, proposal_id=proposal_id,
                    )
                    print(f"  Refine-{phase} zip:  {packs[phase]['zip']}")
                _clear_pending_phase2_refinement(bundle_dir)
                return {
                    **core_result,
                    "stage": "scenario_question",
                    "source": CORE_CHECK_PHASE,
                    "phase2_packs": packs,
                }
        return core_result

    refined_raw = _read_json_maybe_fenced(refine_path)
    _parse_refinement_car_payload(refined_raw)
    refined_atoms = refined_raw.get("atoms") if isinstance(refined_raw, dict) else None
    if refined_atoms is None:
        raise BenchConfigError(f"ERROR: {refine_path} has no 'atoms' list.")

    if _refinement_semantically_equal("car", refined_raw, existing_raw):
        print(
            "  Rules were NOT changed by refine_car.json (identical to "
            "formalize_car.json's atoms)."
        )
        pending_policy = _load_pending_policy_refinement(bundle_dir)
        if pending_policy:
            pack = maybe_write_refine_bundle(
                bundle_dir,
                proposal_id=proposal_id,
                unsupported_fragment_texts=pending_policy,
                policy_text=_policy_text_from_formalize_pack(bundle_dir),
            )
            _clear_pending_policy_refinement(bundle_dir)
            if pack is not None:
                print(
                    "  Stage 2 policy fallback: solver-targeted atoms were unchanged; "
                    "advancing to pending query-relevant unsupported policy text."
                )
                return {
                    "stage": "policy_unsupported",
                    "source": "refine_car",
                    "refine_car_pack": pack,
                }
        pending = _load_pending_phase2_refinement(bundle_dir)
        if pending:
            phase_targets = pending
            print(
                "  Stage 2: writing only the phase-2 refinement prompt(s) that "
                "already carried translation diagnostics."
            )
        else:
            _, refine_car_input = _split_phase_prompt_file(bundle_dir, "refine_car")
            inherited = refine_car_input.get("refine_targets") or []
            phase_targets = {"scenario": inherited, "question": inherited}
            print(
                "  Stage 2: no phase-local diagnostics were stored; falling back to "
                "symmetric refine_scenario / refine_question prompts."
            )
        packs: dict[str, Any] = {}
        for phase, targets in phase_targets.items():
            packs[phase] = write_refine_bundle_for_phase(
                bundle_dir, phase=phase, targets=targets, proposal_id=proposal_id,
            )
            print(f"  Refine-{phase} zip:  {packs[phase]['zip']}")
        _clear_pending_phase2_refinement(bundle_dir)
        print(
            "  Fill:                 "
            + ", ".join(f"refine_{phase}.json" for phase in packs)
        )
        return {
            "stage": "scenario_question",
            "phase2_packs": packs,
            **({"scenario_pack": packs["scenario"]} if "scenario" in packs else {}),
            **({"question_pack": packs["question"]} if "question" in packs else {}),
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
    -- eligibility criteria routinely get split across several "must:"
    sentences that Phase 1 composes as separate rules. Requiring exactly one governing rule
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
    from app.llm.services import (  # noqa: PLC0415
        CAR_LIST_PROMPT, apply_initial_car_safeguards, atom_to_answer_dict,
        retain_quantitative_coverage_gaps,
    )
    from app.policy_builder.relation_rules import compose_envelope_from_atoms  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    from app.documents.normalization import normalize_text
    from app.llm.source_alignment import align_car_source
    canonical_source = normalize_text(evidence_text)
    reply_source = _car_reply_source(replay_dir, canonical_source) if replay_dir else canonical_source
    user_payload = {
        "text": reply_source,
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

    atom_list, alignment = align_car_source(
        atom_list, supplied_source=reply_source, canonical_source=canonical_source,
    )
    if run_dir is not None:
        (run_dir / "car_source_alignment.json").write_text(
            json.dumps(alignment, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    evidence_text = canonical_source
    atom_list, quantitative_gaps = retain_quantitative_coverage_gaps(
        atom_list, evidence_text
    )
    atom_list, safeguard_diagnostics = apply_initial_car_safeguards(
        atom_list, evidence_text
    )
    print(f"    → {len(atom_list.atoms)} atom(s) extracted/retained in one call")
    _report_unsupported_atom_rate(atom_list)
    _CAR_EXTRACTION_STATS["car_quantitative_gap_count"] = len(quantitative_gaps)
    _CAR_EXTRACTION_STATS["car_safeguard_gap_count"] = len(safeguard_diagnostics)
    if quantitative_gaps:
        warn(
            f"CAR extraction omitted {len(quantitative_gaps)} quantitative source "
            "unit(s); retaining them as unsupported diagnostics."
        )
    if safeguard_diagnostics:
        warn(
            f"CAR safeguards retained/downgraded {len(safeguard_diagnostics)} source "
            "unit(s) as unsupported diagnostics."
        )
    atoms = [atom_to_answer_dict(atom) for atom in atom_list.atoms]
    composed = compose_envelope_from_atoms(
        atoms, proposal_id=proposal_id, document_id=document_id,
        scope_definitions=[d.model_dump(exclude_none=True) for d in atom_list.scope_definitions],
        span_id=span_id, proposer_id="arc_bench", source_text=evidence_text,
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
                    "validation_error": _safe_validation_error_details(first_exc),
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
            scope_definitions=[d.model_dump(exclude_none=True) for d in atom_list.scope_definitions],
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
        "ok": not bool(composed["unsupported_fragments"]), "assertions": assertions,
        "error": "incomplete CAR translation" if composed["unsupported_fragments"] else None,
        "unsupported_fragments": composed["unsupported_fragments"],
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
    """Use the detailed single-clause CAR prompt shared with the service."""
    from app.llm.services import ATOM_PROMPT
    return ATOM_PROMPT
def build_atom_list_repair_prompt() -> str:
    """Repair against the same closed CAR contract used for extraction."""
    from app.llm.services import CAR_LIST_REPAIR_PROMPT
    return CAR_LIST_REPAIR_PROMPT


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
    # Keep benchmark/vocabulary fallback identity identical to the production
    # composer: ignore orthographic punctuation, but hash characters whose
    # removal could change meaning (>=, >, %, currency, /, &, non-ASCII, ...).
    from app.policy_builder.relation_rules import slug_label  # noqa: PLC0415

    return slug_label(label)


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
            return apply_deontic_prefix(index[key], mod)
        for alias, sid in index.items():
            if len(alias) < 4:
                continue
            if alias in key or key in alias:
                return apply_deontic_prefix(sid, mod)
        slug = _slug_label(label)
        return apply_deontic_prefix(slug, mod)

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
    return slug


def _canonical_group_id(label: str) -> str:
    """Deterministic group_id from a role phrase (e.g. 'people named on the
    permit' -> 'people_named_on_the_permit'). No domain table."""
    slug = _slug_label(label)
    return (slug or "group")


def _canonical_attribute_id(label: str) -> str:
    """Deterministic Bool attribute name scoped to a group (e.g. 'has consented'
    -> 'has_consented'). No domain table."""
    slug = _slug_label(label)
    if not slug.startswith(("has_", "is_")):
        slug = f"has_{slug}" if slug else "has_attribute"
    return slug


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
# that differ only in WHOSE fact they state -- e.g. "has reached the
# eligibility age" (the applicant) vs "partner is under the eligibility
# age" (a different person) -- can still hit a high token-Jaccard score on
# the shared age predicate with nothing left to tell them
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
# "has reached the eligibility age" (positive) and the same label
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
    # zero LLM calls — a silent DEFERRED that hides recoverable content. Re-run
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


def _multi_sink_question_conclusion_issue(
    conclusion: Any,
    outcome_candidates: list[str] | tuple[str, ...] | None,
) -> str | None:
    """Return a deterministic diagnostic for an ambiguous compound target.

    The initial question pass is supposed to identify one queried proposition.
    A top-level OR/AND over two or more distinct source-backed outcome sinks is
    not a safe approximation: OR is weaker than each sink and AND is stronger.
    Keep quantified/other compound expressions untouched; those require their
    own explicit semantics rather than this yes/no sink guard.
    """
    if conclusion is None:
        return None
    if not isinstance(conclusion, dict):
        try:
            conclusion = conclusion.model_dump()
        except Exception:
            return None
    op = conclusion.get("op")
    op = getattr(op, "value", op)
    if op not in {"or", "and"}:
        return None
    allowed = {str(s) for s in (outcome_candidates or ()) if s}
    sids = [sid for sid in _conclusion_symbol_ids(conclusion) if sid in allowed]
    distinct = list(dict.fromkeys(sids))
    if len(distinct) < 2:
        return None
    return (
        f"top-level {str(op).upper()} combines {len(distinct)} distinct outcome sinks "
        f"({', '.join(distinct)}); initial question translation must resolve one "
        "queried proposition before verification can authorize a yes/no answer"
    )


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
    policy_unsupported: bool = False,
    policy_unsupported_query_overlap: bool = False,
    scenario_structural_issue: bool = False,
    question_structural_issue: bool = False,
    fragmentation_abstain: bool = False,
    ablate: Any = frozenset(),
    legacy_answer_gates: bool = False,
    fired_out: list[str] | None = None,
) -> tuple[bool, list[str]]:
    """Source-answer validity is independent of a model-relative SAT proof.

    Only explicit translation failures block the answer. Formula shapes and
    alternative-policy robustness diagnostics never change the logical result.

    Diagnostic hooks (all default to the behavior described above):

    * ``ablate`` -- names of *ablatable* answer-layer gates to switch off for a
      diagnostic run (see ``--ablate-gate``). Names outside the ablatable set
      are ignored, so the hard gates (``formalization``, ``sink_load_bearing``,
      ``audit``, ``question_matched``) can never be disabled through it. In
      particular ``question_matched`` is what keeps a vacuous INVALID (an
      unmatched question compiled to the placeholder conclusion ``false``) from
      being committed as a "no".
    * ``legacy_answer_gates`` -- precision probe only: additionally lets the
      older tautology / polarity / narrow-permission checks veto.
    * ``fired_out`` -- optional out-list; when given, it receives the names of
      every *ablatable-or-not* reason-producing gate that fired, **before**
      ablation, in the same order as ``reasons``. This is how the runner logs
      which gate blocked a conclusive answer without a second code path that
      could drift from this one.

    This function is deliberately self-contained (no module-level names) so
    the AST-extraction test harness can load it on its own.
    """
    reason_text = {
        "formalization": "formalization diagnostics",
        "policy_overlap": "unsupported policy fragment overlaps queried action",
        "scenario_unsupported": "unsupported scenario fragment",
        "scenario_structural": "scenario structural validation issue",
        "question_unsupported": "unsupported question fragment",
        "question_structural": "question structural validation issue",
        "fragmentation": "load-bearing fragmented-sufficiency ambiguity",
        "ambiguity": "ambiguous translation",
    }
    ablatable = frozenset({
        "policy_overlap", "scenario_structural", "question_unsupported",
        "question_structural", "fragmentation", "ambiguity",
    })
    off = frozenset(ablate or ()) & ablatable
    # Non-overlapping unsupported policy text remains visible in metrics/traces
    # but does not by itself veto a committed answer. Lexical non-overlap is not
    # a proof of independence; this is an answer-layer coverage policy, not a
    # change to the solver's model-relative logical finding.
    _ = policy_unsupported
    # Unsupported scenario text means some source words were not mapped to a
    # declared policy symbol. For a conclusive VALID/INVALID result, merely
    # adding omitted scenario facts cannot reverse the classical entailment or
    # refutation; at worst it can make the premises inconsistent. Therefore an
    # unsupported scenario remainder is a refinement diagnostic, not a veto on
    # an already-conclusive solver result. For an inconclusive result it remains
    # visible as an abstention reason (the verdict would defer anyway).
    # Ordered exactly like the historical ``reasons`` list (tests assert it).
    ordered = (
        ("formalization", formalization_uncertain),
        ("policy_overlap", policy_unsupported_query_overlap),
        ("scenario_unsupported", scenario_unsupported and not finding_already_conclusive),
        ("scenario_structural", scenario_structural_issue),
        ("question_unsupported", question_unsupported),
        ("question_structural", question_structural_issue),
        ("fragmentation", fragmentation_abstain),
        ("ambiguity", has_ambiguity),
    )
    fired = [name for name, on in ordered if on]
    if fired_out is not None:
        fired_out.extend(fired)
    reasons: list[str] = [reason_text[name] for name in fired if name not in off]
    legacy_veto = False
    if legacy_answer_gates:
        legacy_reasons = (
            (is_bool_true, "legacy gate: tautological conclusion"),
            (primary_polarity_abstain, "legacy gate: ambiguous conclusion polarity"),
            (narrow_permission_abstain, "legacy gate: narrow permission variant"),
        )
        for on, text in legacy_reasons:
            if on:
                legacy_veto = True
                reasons.append(text)
    return (
        bool(reasons) or legacy_veto or sink_load_bearing or not audit_ok or not question_matched,
        reasons,
    )


# ── Answer-layer gate controls (flag-gated; every default == prior behavior) ──
#
# These are *diagnostic/experimental* switches for studying which answer-layer
# gate blocks a conclusive solver result. None of them changes the solver's
# logical finding, and none is enabled by default. Runs that use any of them
# are labelled in the log and run manifest and must not be reported as
# ordinary benchmark results.

ABLATABLE_GATES = frozenset({
    "policy_overlap", "scenario_structural", "question_unsupported",
    "question_structural", "fragmentation", "ambiguity",
})
# Hard gates: reported in the "Gate reasons" log line but never ablatable.
HARD_GATES = ("sink_load_bearing", "audit", "question_matched")

QUESTION_UNSUPPORTED_GATE_MODES = ("strict", "relevant", "invalid-ok")
AMBIGUITY_GATE_MODES = ("always", "non-conclusive")
POLICY_OVERLAP_GATE_MODES = ("lexical", "defeater")


def _question_unsupported_gate(
    mode: str,
    *,
    question_unsupported: bool,
    relevant_matches: Any,
    finding_value: str,
    conclusion_is_bool_literal: bool,
) -> bool:
    """Decide whether leftover question text vetoes the answer.

    ``strict`` (default) vetoes on any leftover. ``relevant`` vetoes only when a
    leftover overlaps the queried symbol; note it also releases VALID, so measure
    rather than assume. ``invalid-ok`` releases only an INVALID finding whose
    leftovers do not overlap the queried symbol: an unmodeled *restricting*
    qualifier cannot rescue a refuted conclusion (``C and F`` is UNSAT whenever
    ``C`` is), but for VALID a dropped qualifier can mean the proved claim is
    weaker than the one asked. A bare Boolean-literal conclusion is never
    released: an unmatched question compiles to the placeholder ``false``, whose
    INVALID is vacuous.
    """
    if not question_unsupported:
        return False
    if mode == "strict":
        return True
    if mode == "relevant":
        return bool(relevant_matches)
    if mode == "invalid-ok":
        return not (
            finding_value == "INVALID"
            and not conclusion_is_bool_literal
            and not relevant_matches
        )
    raise ValueError(f"unknown question-unsupported gate mode: {mode!r}")


def _ambiguity_gate(mode: str, *, has_ambiguity: bool, finding_already_conclusive: bool) -> bool:
    """``always`` (default): ambiguity always vetoes. ``non-conclusive``: a
    conclusive VALID/INVALID finding is not vetoed by ambiguity (earlier
    behavior); it still vetoes when the finding is inconclusive."""
    if mode == "always":
        return bool(has_ambiguity)
    if mode == "non-conclusive":
        return bool(has_ambiguity) and not finding_already_conclusive
    raise ValueError(f"unknown ambiguity gate mode: {mode!r}")


def _expression_op_value(expr: Any) -> str:
    op = getattr(expr, "op", None)
    if op is None and isinstance(expr, dict):
        op = expr.get("op")
    return str(getattr(op, "value", op) or "")


_DEFEATER_CUE_RE = re.compile(
    r"\b(?:unless|except(?:ion|ions)?|apart\s+from|other\s+than|but\s+not|only\s+if|"
    r"only\s+when|provided\s+that|as\s+long\s+as|cannot|can[\'\u2019]t|must\s+not|"
    r"not\s+allowed|not\s+eligible|ineligible|does\s+not\s+apply|"
    r"doesn[\'\u2019]t\s+apply)\b",
    re.I,
)


def _collapse_ws(text: str) -> str:
    return " ".join(str(text or "").split())


def _rule_local_overlap_audit(
    matches: Any, module: Any, conclusion_expr: Any, policy_text: str,
) -> dict[str, Any]:
    """Trace rules for the query, including *potential* deontic-negative witnesses.

    A source-backed ``must_not_X`` can justify a negative finding for a
    ``may_X`` query via deontic coherence, even though its source_outcome is
    not literally the target. Older diagnostics missed those rules entirely.

    This is an evidence inventory, **not** a source-fidelity certificate: an
    unmodeled exception can defeat even a verbatim prohibition. An unrelated
    source quotation cannot be certified by positional distance alone.
    """
    from app.dsl.deontic import deontic_split

    source = str(policy_text or "")
    targets = set(_conclusion_symbol_ids(conclusion_expr))
    negative_siblings = set()
    for sid in targets:
        split = deontic_split(sid)
        if split is not None and split[0] == "may":
            negative_siblings.add("must_not_" + split[1])
    rules = []
    for rule in getattr(module, "rules", ()) or ():
        sink = getattr(rule, "source_outcome", None)
        if sink is None:
            continue
        sink_ids = set(_conclusion_symbol_ids(sink))
        direct = bool(sink_ids & targets)
        negative_witness = bool(sink_ids & negative_siblings)
        if not (direct or negative_witness):
            continue
        quote = str(getattr(rule, "source_quote", None) or "")
        idx = source.find(quote) if quote else -1
        antecedent = getattr(getattr(rule, "assertion", None), "antecedent", None)
        guard = getattr(rule, "guard", None)
        conditions = getattr(rule, "source_condition", None)
        # An asserted prohibition may be conditional even when its quotation
        # includes the words "cannot" or "must not". Record that structure.
        rules.append({
            "rule_id": str(getattr(rule, "rule_id", "")),
            "source_quote": quote,
            "quote_verified": idx >= 0,
            "source_offsets": {"start": idx, "end": idx + len(quote)} if idx >= 0 else None,
            "source_outcome_ids": sorted(sink_ids),
            "relationship": "direct" if direct else "potential_negative_modal_witness",
            "source_relation": str(getattr(rule, "source_relation", "") or ""),
            "source_atom_index": getattr(rule, "source_atom_index", None),
            "source_condition": conditions.model_dump(mode="json", exclude_none=True) if conditions is not None else None,
            "assertion_antecedent": antecedent.model_dump(mode="json", exclude_none=True) if antecedent is not None else None,
            "guard": guard.model_dump(mode="json", exclude_none=True) if guard is not None else None,
            "exceptions": [e.model_dump(mode="json", exclude_none=True) for e in getattr(rule, "exceptions", ())],
        })
    return {
        "target_symbols": sorted(targets),
        "candidate_rules": rules,
        "unresolved_fragments": [str(x) for x in (matches or ())],
        "release_certified": False,
        "reason": "a verbatim rule, including a deontic-negative sibling, does not prove source-level applicability or exception completeness",
    }


def _policy_overlap_defeater_filter(
    matches: Any, policy_text: str, *, radius: int = 200,
) -> list[str]:
    """Keep only lexical policy-overlap matches that could be a defeater.

    A match survives (keeps vetoing) when a defeater cue (unless / except /
    cannot / only if ...) appears in the fragment itself or in a bounded source
    window around it. Fail-closed: a fragment that cannot be located in
    ``policy_text`` (after whitespace normalisation) cannot be checked, so it is
    kept. This is deliberately conservative: a cue in a *neighbouring* clause
    keeps the veto, and a defeater cue outside the window releases it.
    """
    source = _collapse_ws(policy_text)
    kept: list[str] = []
    for match in matches or ():
        text_value = _collapse_ws(match)
        if not text_value:
            continue
        if _DEFEATER_CUE_RE.search(text_value):
            kept.append(match)
            continue
        if not source or text_value not in source:
            kept.append(match)  # cannot verify -> stay fail-closed
            continue
        window = _policy_materiality_source_context(source, text_value, radius=radius)
        if _DEFEATER_CUE_RE.search(window):
            kept.append(match)
    return kept


def _legacy_answer_gate_flags(
    *,
    conclusion: Any,
    finding_value: str,
    question_text: str,
    outcome_candidates: Any,
    is_bool_true: bool,
) -> dict[str, bool]:
    """Compute the older answer-layer vetoes without enforcing them.

    Reconstructed from the helpers' own documented contracts (the earlier
    main() wiring is not in this tree), so it is a *probe*, not a restored
    reference implementation:

    * polarity: a VALID bare ``ref(must_not_X)`` for a question with no
      negation cue, or any conclusive finding on a bare ``not(ref(must_X/may_X))``;
    * narrow permission: INVALID on a single ``may_*directly*`` symbol that has a
      broader ``may_*`` sibling among the candidates.
    """
    plain: Any = conclusion
    if not isinstance(plain, dict):
        try:
            plain = conclusion.model_dump()
        except Exception:
            plain = None
    polarity = False
    narrow = False
    conclusive = finding_value in ("VALID", "INVALID")
    if isinstance(plain, dict):
        if (
            finding_value == "VALID"
            and _bare_negative_modality_ref(plain)
            and not _question_text_has_negation_cue(question_text)
        ):
            polarity = True
        if conclusive and _negated_positive_modality_ref(plain):
            polarity = True
    if finding_value == "INVALID":
        narrow = _should_abstain_invalid_narrow_permission(
            _conclusion_symbol_ids(conclusion), list(outcome_candidates or [])
        )
    return {
        "tautology": bool(is_bool_true),
        "polarity": bool(polarity),
        "narrow_permission": bool(narrow),
    }


def _gate_log_lines(
    *,
    fired: Any,
    hard: Any,
    finding_value: str,
    question_matched: bool,
    conclusion_kind: str,
    legacy: dict[str, bool] | None = None,
) -> list[tuple[str, str]]:
    """(label, value) pairs for the machine-readable gate lines that
    ``bench/gate_ablation_table.py`` parses. Values are single-line."""
    lines = [
        ("Gate reasons", ",".join([*fired, *hard]) or "none"),
        (
            "Gate context",
            f"finding={finding_value} matched={str(bool(question_matched)).lower()} "
            f"conclusion_kind={conclusion_kind}",
        ),
    ]
    if legacy is not None:
        lines.append((
            "Legacy gates",
            " ".join(f"{k}={str(bool(v)).lower()}" for k, v in sorted(legacy.items())),
        ))
    return lines


def _gate_config_manifest(args: Any) -> dict[str, Any]:
    """Non-default answer-gate settings for the run manifest ({} when all default),
    so diagnostic runs can never be mistaken for ordinary measurements."""
    out: dict[str, Any] = {}
    if getattr(args, "ablate_gate", None):
        out["ablated_gates"] = sorted(set(args.ablate_gate))
    if getattr(args, "question_unsupported_gate", "strict") != "strict":
        out["question_unsupported_gate"] = args.question_unsupported_gate
    if getattr(args, "ambiguity_gate", "always") != "always":
        out["ambiguity_gate"] = args.ambiguity_gate
    if getattr(args, "policy_overlap_gate", "lexical") != "lexical":
        out["policy_overlap_gate"] = args.policy_overlap_gate
    if getattr(args, "legacy_answer_gates", False):
        out["legacy_answer_gates"] = True
    return out


def _finding_value(finding: Any) -> str:
    return str(getattr(finding, "value", finding) or "")


def _verdict_from_primary_finding(
    *,
    finding_value: str,
    force_abstain: bool,
    sink_load_bearing: bool,
) -> tuple[str, str, str]:
    """Map the primary solver finding to (verdict_str, color, yes/no/abstain).

    SATISFIABLE_BUT_NOT_ENTAILED is a *non-proof*, not a refutation, and
    therefore remains DEFERRED.  Definite negative answers come from the
    primary INVALID finding (Rules ∧ Premise ∧ Conclusion is UNSAT).
    """
    if force_abstain or sink_load_bearing:
        return "DEFERRED", "33", "abstain"
    if finding_value == "VALID":
        return "PASS", "32", "yes"
    if finding_value == "INVALID":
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
    ok=False -> advisory review warning; `reasons` say why. Any solver result
                other than VALID under M' (including unknown/timeout) is a fail.

    `finding_fn(alt_module) -> str` runs the SAME claim against alt_module and
    returns the finding value (injected so this is testable without Z3)."""
    all_fragment_ids = tuple(
        rid for entries in groups.values() for rid, _c, _n in entries if rid
    )
    if not all_fragment_ids:
        return True, [], ()
    core_ids = {str(r) for r in (core_rule_ids or ())}
    # Only groups touched by the actual VALID proof are actionable.  Unrelated
    # same-outcome groups must not trigger broad CAR refinement.
    active_groups = {
        outcome: entries
        for outcome, entries in groups.items()
        if any(rid and rid in core_ids for rid, _c, _n in entries)
    }
    fragment_ids = tuple(
        rid for entries in active_groups.values() for rid, _c, _n in entries if rid
    )
    if not fragment_ids:
        return True, [], ()

    def _lit(cond_sid: str, negated: bool) -> dict[str, Any]:
        node: dict[str, Any] = {"op": "ref", "symbol_id": cond_sid}
        return {"op": "not", "arg": node} if negated else node

    new_ant: dict[str, dict[str, Any]] = {}   # rule_id -> conjunction dict
    outcome_of: dict[str, str] = {}
    for outcome, entries in active_groups.items():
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

    Such a conclusion has zero discriminating power for the natural-language
    question. main() still lets a typed candidate reach the verifier so the
    solver can produce diagnostic evidence, but the answer layer forces
    DEFERRED when translation diagnostics say the candidate is unusable.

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


def _is_literal_bool(expr: Any, value: bool) -> bool:
    """Return True only for the literal Bool constant ``value``.

    Unlike :func:`_is_tautology_true`, this is deliberately syntactic. The
    question protocol uses literal ``bool false`` as its unmatched placeholder;
    we still send that typed candidate through Phase 3 for diagnostics, but we
    record that the solver result is about a placeholder rather than a trusted
    translation.
    """
    if expr is None:
        return False
    if isinstance(expr, dict):
        op = expr.get("op")
        bool_value = expr.get("bool_value")
    else:
        op = getattr(getattr(expr, "op", None), "value", getattr(expr, "op", None))
        bool_value = getattr(expr, "bool_value", None)
    return op == "bool" and bool_value is value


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
        # A failed repair must retain the original scenario and uncertainty.
        # Removing a fact can hide inconsistency or change the asked case.
        envelope.unsupported_fragments.append({
            "text": scenario_text,
            "reason": f"scenario grounding audit unavailable: {type(repair_exc).__name__}",
        })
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
        new_envelope.unsupported_fragments.append({
            "text": scenario_text, "reason": "unresolved scenario grounding: " + ", ".join(still_suspect),
        })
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
            "validation_error": _safe_validation_error_details(first_exc),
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
    # Progressive initial pass: retain policy facts/premise symbols, but do not
    # expose unrelated generated modal closure siblings to scenario translation.
    # This filtering is structural and question-blind.
    filtered_vocab = initial_scenario_vocabulary(module, full_vocab)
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
            "validation_error": _safe_validation_error_details(first_exc),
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
            "validation_error": _safe_validation_error_details(first_exc),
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
    unsupported_fragments: Any = None,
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
    # Structural, question-blind narrowing: Phase 2b sees only source-backed
    # outcome families chosen before looking at the question text.
    filtered_vocab = initial_question_vocabulary(full_vocab, outcome_candidates)
    modal_families = initial_modal_families(module, outcome_candidates)
    has_groups = bool(filtered_vocab.get("groups"))
    rules_ctx = outcome_candidate_context(module, outcome_candidates)

    user_payload = {
        "translator_id":        translator_id,
        "policy_model_id":      module.module_id,
        "policy_semantic_hash": module_semantic_hash(module),
        "question":              question_text,
        "outcome_candidates":    outcome_candidates,
        "outcome_modal_families": modal_families,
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
        """Annotate semantic-link problems without preventing Phase 3.

        Deterministic and LLM semantic audits still set ``matched=false`` and
        retain an unsupported diagnostic when they reject the mapping. That
        forces the final answer layer to abstain, but verifier-first benchmark
        flow deliberately keeps the typed candidate so SAT/UNSAT evidence can
        localize refinement. Structural/schema failure to obtain a typed Expr is
        still a hard stop elsewhere.

        Explicit offline omission is recorded as a skipped secondary audit.
        Neither audit proves correspondence to the natural-language source.
        """
        det_ok, det_reason = _deterministic_semantic_audit(
            question_text, envelope.conclusion, outcome_candidates, module,
            unsupported_fragments=unsupported_fragments,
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
        audit_payload = {
            "question": question_text,
            "candidate_conclusion": envelope.conclusion.model_dump(),
            "outcome_candidates": outcome_candidates,
            "outcome_modal_families": modal_families,
            "outcome_candidate_rules": rules_ctx,
        }
        audit_prompt = "\n".join([
            "You are a semantic-link auditor.",
            "Decide whether candidate_conclusion expresses exactly the claim",
            "asked in question using the declared policy vocabulary. A factual",
            "symbol need not have a governing rule to be a valid query.",
            "Do not infer equivalence from topical similarity, token overlap,",
            "or a plausible policy result. A topical neighbor -- same subject,",
            "different asserted action or status -- is not the same claim. Being",
            "more specific or more general than the question's own wording is",
            "not by itself a mismatch -- judge whether it's the SAME asserted",
            "action, not how broadly the question happened to phrase it.",
            "outcome_candidates are source-backed rule outputs. outcome_modal_families",
            "may additionally authorize the declared may/must/must_not query symbol for",
            "the SAME source-backed action; using such a sibling is not by itself a mismatch.",
            "A permission question (\"can I X?\") asks may_X. A conclusion built from",
            "a ban of X -- ref(must_not_X) or not(ref(must_not_X)) -- is NOT the same",
            "claim: it asserts, or denies, the ban rather than the permission.",
            "Return supported=false for it. A ban of a different action is a",
            "topical neighbor.",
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
        except OfflineSecondarySkip as exc:
            warn(f"question semantic audit skipped in offline mode: {exc}")
            return envelope
        except Exception as exc:
            return envelope.model_copy(update={
                "matched": False,
                "unsupported_fragments": [*envelope.unsupported_fragments, {
                    "text": question_text,
                    "reason": f"question semantic audit unavailable: {type(exc).__name__}",
                }],
            })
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
            "validation_error": _safe_validation_error_details(first_exc),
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


def _confusion_matrix_code(verdict_str: str, ground_truth: str) -> str | None:
    """Return TP/FP/TN/FN for committed binary benchmark decisions.

    Abstentions are intentionally *not* placed in the confusion matrix, and
    non-binary gold answers are unscored.  This keeps experiment logs from
    silently treating DEFERRED as a negative prediction.
    """
    gt = ground_truth.strip().lower()
    if gt not in ("yes", "no"):
        return None
    verdict = "PASS" if verdict_str == "PASS_HEURISTIC" else verdict_str
    return {
        ("PASS", "yes"): "TP",
        ("PASS", "no"): "FP",
        ("FAIL", "no"): "TN",
        ("FAIL", "yes"): "FN",
    }.get((verdict, gt))


def _evaluation_code(verdict_str: str, ground_truth: str) -> str:
    """Stable evaluation code written to traces and runs.jsonl.

    Binary gold uses TP/FP/TN/FN. DEFERRED is always an abstention, including
    on non-binary questions. A committed yes/no against non-binary gold is a
    type-level mismatch rather than silently "unscored".
    """
    cm = _confusion_matrix_code(verdict_str, ground_truth)
    if cm is not None:
        return cm
    if verdict_str == "DEFERRED":
        return "ABSTAIN"
    if ground_truth.strip():
        return "MISMATCH"
    return "UNSCORED"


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
    target_status: str | None = None,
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
            print(
                f"non-binary gold; prediction='abstain' is compared as "
                f"{_evaluation_code('DEFERRED', ground_truth)}"
            )
        field("Score", _evaluation_code("DEFERRED", ground_truth))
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
            "score_code": _evaluation_code("DEFERRED", ground_truth),
            "confusion_matrix": _confusion_matrix_code("DEFERRED", ground_truth),
            "formalize_mode": formalize_mode,
            "model": model_label,
            **_car_contract_metadata(),
            **_CAR_EXTRACTION_STATS,
            "abort_reason": reason,
            **({"target_status": target_status, "solver_reached": False} if target_status else {}),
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
    if _ACTIVE_REFINEMENT_RUNTIME is not None and _REFINE_BUNDLE_MODE:
        _ACTIVE_REFINEMENT_RUNTIME.terminal("no_target" if "question" in reason.lower() else "unsupported_fragment")
    sys.exit(0)


def _validate_refinement_candidate(
    bundle: Path, car_only: bool, *, norm_doc: Any, span_id: str,
    proposal_id: str, document_id: str, source_text: str,
) -> None:
    from app.dsl.ast import Claim, GroupInstantiation, Expr
    from app.dsl.typecheck import validate_claim
    from app.compiler.z3_compiler import compile_policy, compile_expr
    from app.llm.services import retain_quantitative_coverage_gaps, apply_initial_car_safeguards
    import z3

    raw = _read_json_maybe_fenced(bundle / "formalize_car.json")
    old = _read_json_maybe_fenced(_ACTIVE_REFINEMENT_RUNTIME.bundle / "formalize_car.json")
    atoms = (_parse_refinement_car_payload(raw) if car_only or raw != old
             else _parse_formalize_car_payload(raw))
    old_parsed = _parse_formalize_car_payload(old)
    supplied_source = _car_reply_source(bundle, source_text)
    old_atoms = Counter(json.dumps(a.model_dump(mode="json"), sort_keys=True) for a in old_parsed.atoms)
    # Newly changed supported CAR records must cite original source bytes. Exact
    # quotation is provenance, not a source-semantic completeness certificate.
    for parsed_atom in atoms.atoms:
        atom = parsed_atom.model_dump(mode="json")
        encoded = json.dumps(atom, sort_keys=True)
        if old_atoms[encoded]:
            old_atoms[encoded] -= 1
            continue
        if not atom.get("unsupported"):
            quote = atom.get("source_quote")
            if not isinstance(quote, str) or not quote.strip() or quote not in supplied_source:
                raise ValueError("changed supported CAR atom requires an exact source_quote")
            if atom.get("scope_conditions"):
                scope_quote = atom.get("scope_quote")
                if not isinstance(scope_quote, str) or not scope_quote.strip() or scope_quote not in supplied_source:
                    raise ValueError("changed inherited scope requires an exact scope_quote")
    from app.documents.normalization import normalize_text
    from app.llm.source_alignment import align_car_source
    atoms, _ = align_car_source(atoms, supplied_source=supplied_source,
                                canonical_source=normalize_text(source_text))
    source_text = normalize_text(source_text)
    atoms, _ = retain_quantitative_coverage_gaps(atoms, source_text)
    atoms, _ = apply_initial_car_safeguards(atoms, source_text)
    _, module = _compose_module_from_atoms(atoms, proposal_id=proposal_id,
        document_id=document_id, span_id=span_id, norm_doc=norm_doc)
    compiled = compile_policy(module)
    solver = z3.Solver()
    solver.set(timeout=2000)
    solver.add(*compiled.all_constraints)
    if not car_only:
        scenario = _coerce_phase2_envelope(_read_json_maybe_fenced(bundle / "scenario.json"), kind="premise")
        question = _coerce_phase2_envelope(_read_json_maybe_fenced(bundle / "question.json"), kind="question")
        for phase, payload, expression in (("scenario", scenario, "premise"), ("question", question, "conclusion")):
            for key in ("schema_version", "translator_id", "policy_model_id", "policy_semantic_hash"):
                if not isinstance(payload.get(key), str):
                    raise ValueError(f"{phase} envelope requires string {key}")
            for key in ("ambiguities", "unsupported_fragments"):
                values = payload.get(key, [])
                if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
                    raise ValueError(f"{phase}.{key} must be a list of objects")
            if expression not in payload:
                raise ValueError(f"{phase} envelope missing {expression}")
        if not isinstance(question.get("matched", True), bool):
            raise ValueError("question.matched must be Boolean")

        claim = Claim(claim_id="refinement-preflight", source_text="source-bound translation review",
            premise=Expr.model_validate(scenario["premise"]),
            conclusion=Expr.model_validate(question["conclusion"]),
            group_instantiations=tuple(GroupInstantiation.model_validate(g) for g in scenario.get("group_instantiations", [])))
        validate_claim(module, claim.premise, claim.conclusion, claim.group_instantiations)
        solver.add(compile_expr(claim.premise, compiled.context,
            group_instantiations={g.group_id: g for g in claim.group_instantiations}))
    if solver.check(*compiled.activations.values()) != z3.sat:
        raise ValueError("candidate policy/premise consistency was not established")


def main() -> None:
    # Declare once at the top. A second `global _WORK_DIR` later in this
    # function (after any assignment) is a SyntaxError in CPython.
    global _WORK_DIR, _CONSUME_BUNDLE_MODE, _LLM_PROVIDER_NAME, _REFINE_BUNDLE_MODE
    global _ACTIVE_REFINEMENT_RUNTIME
    _ACTIVE_REFINEMENT_RUNTIME = None

    _load_env_file(_REPO_ROOT / ".env")

    parser = argparse.ArgumentParser(
        description="Run one ConditionalQA item through PolicyProof end-to-end.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--base", default=DEFAULT_BASE,
                        help="Path to ConditionalQA v1_0/ directory")
    parser.add_argument("--split", choices=["dev", "train"], default="dev")
    parser.add_argument("--item", required=True,
                        help="Item ID to run, e.g. dev-N")
    parser.add_argument(
        "--fragmentation-gate", choices=("warn", "abstain", "off"), default="abstain",
        help=("On VALID results, re-check load-bearing same-outcome single-condition groups "
              "under a conjunctive reading. Default 'abstain' defers/refines when the proof "
              "is sensitive; 'warn' is diagnostic-only; 'off' disables the check."),
    )
    parser.add_argument(
        "--ablate-gate", action="append", default=[], choices=sorted(ABLATABLE_GATES),
        metavar="GATE",
        help=("DIAGNOSTIC: disable one answer-layer gate (repeatable; one of "
              + ", ".join(sorted(ABLATABLE_GATES))
              + "). Hard gates (formalization, sink_load_bearing, audit, question_matched) "
              "cannot be ablated. Output is NOT an ordinary benchmark result."),
    )
    parser.add_argument(
        "--question-unsupported-gate", choices=QUESTION_UNSUPPORTED_GATE_MODES, default="strict",
        help=("How leftover question text vetoes the answer. 'strict' (default): any leftover. "
              "'relevant': only leftovers overlapping the queried symbol (also releases VALID). "
              "'invalid-ok': release INVALID findings whose leftovers do not overlap the "
              "queried symbol and whose conclusion is not a bare Boolean literal. EXPERIMENTAL."),
    )
    parser.add_argument(
        "--ambiguity-gate", choices=AMBIGUITY_GATE_MODES, default="always",
        help=("'always' (default): translation ambiguity always vetoes. 'non-conclusive': "
              "it vetoes only when the solver finding is not VALID/INVALID. EXPERIMENTAL."),
    )
    parser.add_argument(
        "--policy-overlap-gate", choices=POLICY_OVERLAP_GATE_MODES, default="lexical",
        help=("'lexical' (default): unsupported policy text overlapping the queried symbol vetoes. "
              "'defeater': additionally require a defeater cue (unless/except/cannot/...) in the "
              "fragment or a +-200 char source window, fail-closed when the fragment cannot be "
              "located. Affects only the answer gate, not materiality review or refine routing. "
              "EXPERIMENTAL."),
    )
    parser.add_argument(
        "--legacy-answer-gates", action="store_true",
        help=("PRECISION PROBE: also let the older tautology / polarity / narrow-permission "
              "vetoes block conclusive answers. Their verdict is always logged on a 'Legacy "
              "gates' line whether or not this flag is set. EXPERIMENTAL."),
    )
    parser.add_argument("--necessity-diagnostic", action="store_true",
                        help="Report independent necessity discharge without changing the logical finding.")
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
    parser.add_argument(
        "--exception-default", choices=("classical", "normal-case"), default="classical",
        help=("How unmentioned exception symbols are treated at premise construction. "
              "'classical' (default, sound): leave them free, so a silent scenario does "
              "not entail the grant. 'normal-case': assume each unmentioned exception is "
              "absent. Every committed answer is tagged with its assumption set."),
    )
    parser.add_argument(
        "--model", default=None,
        help=(
            "Override model from .env (GEMINI_MODEL / OLLAMA_MODEL / OPENAI_MODEL); "
            "in offline bundle mode, record the external model identifier in the manifest"
        ),
    )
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
        default="car_monolithic",
        help=(
            "Phase 1 strategy: 'monolithic' = one LLM call on the whole evidence "
            "block, freeform PolicyDSL (legacy); 'car_monolithic' = default, one LLM call "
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
            "Run the complete --consume-bundle pipeline and push a typed candidate "
            "through Phase 3 even when semantic/audit diagnostics already require "
            "DEFERRED. Then emit the narrowest refinement pack: SAT-model suspect "
            "rules -> refine_car, UNSAT-core rules -> core_check, otherwise only the "
            "scenario/question phase(s) carrying translation diagnostics. The current "
            "run's verdict is pre-refinement; scores after applying feedback are adaptive."
        ),
    )
    parser.add_argument(
        "--apply-refine-car",
        default=None,
        metavar="DIR",
        help=(
            "Preview only DIR/refine_car.json against the current bundle. Do not "
            "modify/remove refine_car.json or any live base JSON. Missing/placeholder "
            "or semantically unchanged refine_car.json is a clean no-op. For a real "
            "CAR change, compose it in isolation and emit fresh "
            "refine_scenario/refine_question packs against that provisional policy."
        ),
    )
    parser.add_argument(
        "--apply-refine-all",
        default=None,
        metavar="DIR",
        help=(
            "Transactionally apply the current filled top-level CAR/scenario/question "
            "refinement batch. Auxiliary action-identity reviews are archived rather "
            "than treated as unsupported. Empty and all-semantic-no-op batches are "
            "successful outcomes; submitted no-ops are archived without changing the "
            "live theory. Every path then runs a fresh verifier/refinement round so "
            "bulk logs remain complete. Changed batches are promoted atomically and "
            "the prior generation is archived under refinement_history/."
        ),
    )
    parser.add_argument(
        "--apply-scenario-grounding",
        default=None,
        metavar="DIR",
        help=(
            "Commit the current filled refine_scenario_grounding review only when its "
            "Step-20 preview is fresh. Every entailed/contradicted decision with exact "
            "scenario evidence is applied as an explicit premise literal; not_stated "
            "and uncertain decisions remain no-ops. No verifier-transition filtering "
            "is used. The previous base generation and review are archived, then a "
            "fresh ordinary verifier pass runs immediately."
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
            "With --refine-bundle: skip all core-check audits. By default, a "
            "definite yes/no emits core_check only when deterministic risk features "
            "mark its load-bearing CAR core as worth review."
        ),
    )
    parser.add_argument(
        "--core-check-all",
        action="store_true",
        help=(
            "With --refine-bundle: restore the legacy behavior and audit every "
            "definite yes/no with a non-empty policy-rule core, even when the "
            "deterministic core-risk screen is empty."
        ),
    )
    parser.add_argument("--car-preflight", choices=("off", "report", "strict"), default="report",
                        help="Before --advance-bundle: report citation gaps; strict stops before Phase 2.")
    parser.add_argument("--refinement-max-attempts", type=int, default=None,
                        help="Total review-request budget for a new refinement session (default 6).")
    parser.add_argument("--refinement-max-per-owner", type=int, default=None,
                        help="Review-request budget per CAR/scenario/question owner (default 2).")
    args = parser.parse_args()
    for limit in (args.refinement_max_attempts, args.refinement_max_per_owner):
        if limit is not None and not 0 <= limit <= 10000:
            parser.error("refinement limits must be between 0 and 10000")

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
    apply_refine_car_arg = bundle_dir if bundle_action == "apply_refine_car" else None
    apply_refine_all_arg = bundle_dir if bundle_action == "apply_refine_all" else None
    apply_scenario_grounding_arg = (
        bundle_dir if bundle_action == "apply_scenario_grounding" else None
    )
    _REFINE_BUNDLE_MODE = bool(getattr(args, "refine_bundle", None))
    _note_query_guided_refinement(
        refine_bundle=getattr(args, "refine_bundle", None),
        apply_refine_car=apply_refine_car_arg,
        apply_refine_all=apply_refine_all_arg,
        apply_scenario_grounding=apply_scenario_grounding_arg,
    )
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
    if (
        work_dir is not None or emit_bundle or advance_bundle or consume_bundle
        or apply_refine_car_arg or apply_refine_all_arg or apply_scenario_grounding_arg
    ):
        if emit_bundle:
            header("EMIT BUNDLE — wave 1: formalize_car only (no LLM call)")
            field("Emit dir", str(emit_bundle))
        elif advance_bundle:
            header("ADVANCE BUNDLE — compose + isolated scenario/question packs")
            field("Bundle dir", str(advance_bundle))
        elif consume_bundle:
            header("CONSUME BUNDLE — offline verify from isolated phase JSON")
            field("Bundle dir", str(consume_bundle))
        elif apply_refine_car_arg:
            header("APPLY REFINE CAR — preview refined CAR and rebuild Phase-2 packs")
            field("Bundle dir", str(apply_refine_car_arg))
        elif apply_refine_all_arg:
            header("APPLY REFINE ALL — commit refinement batch + fresh refine round")
            field("Bundle dir", str(apply_refine_all_arg))
        elif apply_scenario_grounding_arg:
            header("APPLY SCENARIO GROUNDING — commit reviewed explicit facts + verify")
            field("Bundle dir", str(apply_scenario_grounding_arg))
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
    _CAR_EXTRACTION_STATS.clear()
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
    if args.formalize_mode == "car_monolithic":
        from app.llm.car_document import whole_policy_document
        norm_doc = whole_policy_document(norm_doc)
    bench_span = norm_doc.spans[0]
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
            external_model=args.model,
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
            car_preflight=args.car_preflight,
        )
        print()
        ok(
            "Wave 2 done. Fill scenario.json and question.json in isolated "
            f"sessions, then --consume-bundle {advance_bundle}"
        )
        raise SystemExit(0)

    controller_bundle = (apply_refine_car_arg or apply_refine_all_arg
                         or apply_scenario_grounding_arg or getattr(args, "refine_bundle", None))
    if controller_bundle is not None:
        from functools import partial
        validator = partial(_validate_refinement_candidate, norm_doc=norm_doc,
            span_id=span_id, document_id=norm_doc.document_id,
            proposal_id=str(_load_manifest(Path(controller_bundle)).get("proposal_id") or "refinement"),
            source_text=evidence_text)
        try:
            _ACTIVE_REFINEMENT_RUNTIME = RefinementRuntime(Path(controller_bundle),
                policy=evidence_text, scenario=item["scenario"], question=item["question"],
                semantic_view=_refinement_semantic_view, split_prompt=_split_phase_prompt_file,
                validate_generation=validator, total=args.refinement_max_attempts,
                per_owner=args.refinement_max_per_owner)
        except (ValueError, OSError) as exc:
            raise BenchConfigError(f"refinement controller: {exc}") from exc

    if apply_refine_car_arg is not None:
        proposal_id = str(uuid.uuid4())
        try:
            prev_man = _load_manifest(Path(apply_refine_car_arg))
            if prev_man.get("proposal_id"):
                proposal_id = str(prev_man["proposal_id"])
        except BenchConfigError:
            pass
        def preview_operation(destination):
            return apply_refine_car_only(
                destination, item_id=args.item, formalize_mode=args.formalize_mode,
                scenario_text=item["scenario"], question_text=item["question"],
                proposal_id=proposal_id, document_id=norm_doc.document_id,
                span_id=span_id, norm_doc=norm_doc,
            )
        _ACTIVE_REFINEMENT_RUNTIME.preview(preview_operation)
        raise SystemExit(0)

    if apply_refine_all_arg is not None:
        apply_folder = Path(apply_refine_all_arg)
        filled_phases = tuple(p for p in ("car", "scenario", "question")
                              if _phase_filled(apply_folder / f"refine_{p}.json"))
        apply_result = _ACTIVE_REFINEMENT_RUNTIME.apply(apply_refine_all_bundle, filled_phases)
        # Whether the submitted batch changed the theory, was reviewed as a
        # semantic no-op, or there was simply nothing to apply, finish this bulk
        # invocation with a normal verifier/refinement pass. This keeps per-item
        # logs complete and prevents summarizers from interpreting expected
        # application-stage skips as crashed/incomplete benchmark runs.
        consume_bundle = Path(apply_refine_all_arg)
        _REFINE_BUNDLE_MODE = True

    if apply_scenario_grounding_arg is not None:
        apply_result = _ACTIVE_REFINEMENT_RUNTIME.apply(
            lambda destination: apply_scenario_grounding_bundle(destination, scenario_text=item["scenario"]),
            ("scenario",), grounding=True)
        # Controlled grounding application is followed by an ordinary consume
        # pass, not automatic refinement emission. This gives a clean post-commit
        # measurement and avoids immediately regenerating reviewed not_stated
        # candidates in the same invocation.
        consume_bundle = Path(apply_scenario_grounding_arg)
        _REFINE_BUNDLE_MODE = False

    consume_manifest: dict[str, Any] = {}
    if consume_bundle is not None:
        consume_manifest = prepare_consume_bundle(
            Path(consume_bundle), formalize_mode=args.formalize_mode,
        )
        _WORK_DIR = Path(consume_bundle)
        _CONSUME_BUNDLE_MODE = True
        work_dir = Path(consume_bundle)
        model_label = args.model or str(consume_manifest.get("external_model") or "(consume-bundle)")
        timeout_value = 0.0
        _RUN_LEAK_META["llm_audit"] = "skipped"
        field("llm_audit", "skipped (deterministic semantic audit still runs)")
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
    policy_unsupported_fragments = tuple(getattr(envelope_out, "unsupported_fragments", ()) or ())
    formalization_uncertain = bool(errors) or any(
        getattr(a, "blocking", True) for a in getattr(envelope_out, "ambiguities", ())
    )
    if policy_unsupported_fragments:
        field(
            "Unsupported policy fragments",
            f"{len(policy_unsupported_fragments)} (diagnostic; query-relevant verdict gate)",
        )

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

    # Initial question candidates are source-backed rule outputs only. A compact
    # modal-family map exposes declared siblings for the same action without
    # tripling the candidate list or reintroducing all-Bool vocabulary noise.
    outcome_candidates = infer_initial_outcome_symbols(module)
    modal_families = initial_modal_families(module, outcome_candidates)
    print()
    field("Initial translation", "progressive_source_backed")
    field("Outcome candidates", f"{len(outcome_candidates)} source-backed")
    field("Modal families", str(len(modal_families)))
    field("Outcome candidate IDs", ", ".join(outcome_candidates))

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
    scenario_structural_reasons: list[str] = []
    if premise_envelope.group_instantiations:
        from pydantic import ValidationError  # noqa: PLC0415
        valid_group_instantiations: list[Any] = []
        for index, raw_group in enumerate(premise_envelope.group_instantiations):
            try:
                valid_group_instantiations.append(GroupInstantiation.model_validate(raw_group))
            except ValidationError as exc:
                reason = (
                    f"group_instantiations[{index}] failed schema validation; omitted from the "
                    "provisional verifier claim: " + "; ".join(
                        f"{' → '.join(str(x) for x in e['loc'])}: {e['msg']}"
                        for e in exc.errors()
                    )
                )
                scenario_structural_reasons.append(reason)
                warn(reason)
        group_instantiations = tuple(valid_group_instantiations)
        for gi in group_instantiations:
            if gi.members:
                detail = f"{len(gi.members)} member(s): " + ", ".join(
                    m.member_id for m in gi.members
                )
            else:
                detail = "0 members (explicit empty group)"
            field(f"Group '{gi.group_id}'", detail)
        if scenario_structural_reasons:
            warn(
                "Verifier-first mode: continuing to Phase 3 with the valid subset of "
                "scenario group instantiations. The final answer will remain DEFERRED; "
                "the solver result is diagnostic for refinement."
            )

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
            unsupported_fragments=policy_unsupported_fragments,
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
    question_unsupported_relevant_matches = _unsupported_fragments_overlapping_symbol_ids(
        getattr(question_envelope, "unsupported_fragments", ()) or (),
        _conclusion_symbol_ids(conclusion_expr),
        name_map=name_map,
    )
    if question_unsupported and not question_unsupported_relevant_matches:
        field(
            "Question leftovers",
            "unsupported text is not query-target relevant (refinement-routing signal; whether it "
            f"vetoes the answer is decided by --question-unsupported-gate={args.question_unsupported_gate})",
        )
    ok("conclusion encoded")
    # Independent of the LLM ``question_semantic_audit`` that already ran
    # inside ``_raw_encode_question``. This is the missing deterministic
    # half of the semantic gate: no LLM, fail-closed, must pass before Z3.
    _audit_ok, _audit_reason = _deterministic_semantic_audit(
        question_text, conclusion_expr, outcome_candidates, module,
        unsupported_fragments=policy_unsupported_fragments,
    )
    field("Deterministic semantic audit", _audit_reason)
    if not _audit_ok:
        warn(
            "Question→conclusion mapping is not provably supported by the deterministic "
            f"audit ({_audit_reason}). Verifier-first mode still runs Phase 3 on the "
            "typed candidate; the final answer remains DEFERRED and the solver evidence "
            "is used only to localize refinement."
        )
    field("Question kind", getattr(question_envelope, "question_kind", "?"))
    field("Matched", str(getattr(question_envelope, "matched", True)))
    field("Conclusion", render_expr(conclusion_expr, name_map=name_map))

    policy_unsupported_query_matches = unsupported_fragments_overlapping_query(
        policy_unsupported_fragments, question_text, conclusion_expr, name_map=name_map
    )
    from app.translation.policy_overlap import classify_policy_overlap

    policy_overlap_audit = classify_policy_overlap(
        policy_unsupported_query_matches, policy_text=evidence_text,
        target_actions={
            str(sid): _expand_overlap_aliases({anchor}) if anchor else set()
            for sid in _conclusion_symbol_ids(conclusion_expr)
            for anchor in [_deontic_action_anchor(str(sid), name_map.get(str(sid)))]
        },
    )
    policy_overlap_unresolved_matches = policy_overlap_audit["blocking_fragments"]
    if args.policy_overlap_gate == "lexical":
        policy_gate_matches = list(policy_overlap_unresolved_matches)
    else:
        # Explicit experimental ablation; the default always keeps unresolved
        # classifications blocking, irrespective of the CAR explanation.
        policy_gate_matches = _policy_overlap_defeater_filter(
            policy_overlap_unresolved_matches, evidence_text,
        )
    field(
        "Policy overlap source audit",
        f"algorithm={policy_overlap_audit['algorithm']}; "
        f"lexical={len(policy_unsupported_query_matches)}; "
        f"nonblocking={len(policy_overlap_audit['nonblocking_fragments'])}; "
        f"unresolved={len(policy_overlap_unresolved_matches)}",
    )
    if consume_bundle is not None:
        (Path(consume_bundle) / "policy_overlap_audit.json").write_text(
            json.dumps(policy_overlap_audit, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if policy_unsupported_query_matches:
        rule_local = _rule_local_overlap_audit(
            policy_unsupported_query_matches, module, conclusion_expr, evidence_text,
        )
        field(
            "Rule-local overlap audit",
            "candidates=" + str(len(rule_local["candidate_rules"]))
            + " verified_quotes=" + str(sum(1 for r in rule_local["candidate_rules"] if r["quote_verified"]))
            + " unresolved=" + str(len(rule_local["unresolved_fragments"]))
            + " release_certified=false",
        )
        if policy_gate_matches:
            warn(
                "Unresolved unsupported policy text overlaps the queried action; "
                "otherwise conclusive findings remain blocked. Fragment(s): "
                + " | ".join(policy_gate_matches[:3])
            )
    if consume_bundle is not None and consume_manifest:
        consume_manifest["car_extraction"] = {
            **_CAR_EXTRACTION_STATS,
            "policy_unsupported_fragment_count": len(policy_unsupported_fragments),
            "policy_unsupported_query_overlap_count": len(policy_unsupported_query_matches),
            "policy_overlap_blocking_count": len(policy_overlap_unresolved_matches),
            "policy_overlap_audit_algorithm": policy_overlap_audit["algorithm"],
        }
        _save_manifest(Path(consume_bundle), consume_manifest)

    # Guard: a forall/exists conclusion referencing a group_id that was never
    # declared in this module (see _undeclared_group_reference).
    question_structural_reasons: list[str] = []
    multi_sink_question_issue = _multi_sink_question_conclusion_issue(
        conclusion_expr, outcome_candidates
    )
    if multi_sink_question_issue is not None:
        question_structural_reasons.append(multi_sink_question_issue)
        warn(
            multi_sink_question_issue
            + "; the existing question.json is retained, Phase 3 may run for "
              "diagnostics, but the verdict will DEFER and refinement will target "
              "the question translation rather than CAR."
        )
    undeclared_gid = _undeclared_group_reference(conclusion_expr, module)
    if undeclared_gid is not None:
        reason = (
            f"question conclusion references undeclared group {undeclared_gid!r} "
            "(forall/exists over a group_id absent from policy_vocabulary.groups)"
        )
        question_structural_reasons.append(reason)
        warn(
            reason + "; verifier-first mode still calls Phase 3. The verifier may return "
            "POLICY_MODEL_INVALID, which is itself a refinement diagnostic."
        )

    # Explicit matched Boolean constants are valid paper queries.
    # Lexical relevance is advisory; translation completeness is separate.
    is_bool_true = _is_tautology_true(conclusion_expr)
    question_matched = bool(getattr(question_envelope, "matched", True))
    relevance_ok, irrelevant_sids = conclusion_relevant_to_question(
        question_text, conclusion_expr, name_map=name_map,
    )
    if question_matched and not is_bool_true and not relevance_ok:
        # NOTE: intentionally advisory only -- do NOT set question_matched
        # here. conclusion_relevant_to_question is a lexical token-overlap
        # heuristic and can false-reject genuine paraphrases whenever the
        # compiled symbol and question use different vocabulary. Surface it as a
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
    conclusion_is_false_placeholder = (
        not question_matched and _is_literal_bool(conclusion_expr, False)
    )
    unmatched_question_candidate_ids: list[str] = []
    if not question_matched:
        unmatched_question_candidate_ids = plausible_outcome_candidates_for_unmatched_question(
            question_text, outcome_candidates, name_map=name_map
        )
        detail = (
            "Question translator returned matched=false"
            + (" with the protocol bool-false placeholder" if conclusion_is_false_placeholder else "")
            + f" (tautology_true={is_bool_true}, lexically_relevant={relevance_ok})."
        )
        warn(
            detail + " Target resolution will skip placeholders and retain meaningful candidates. "
            "This cannot authorize a committed answer; solver evidence is diagnostic only."
        )
        if unmatched_question_candidate_ids:
            field(
                "Unmatched candidate evidence",
                ", ".join(unmatched_question_candidate_ids),
            )
        else:
            field(
                "Unmatched candidate evidence",
                "none — question-local refinement requires another positive translation signal",
            )

    from app.translation.targets import TargetStatus, resolve_target
    target_resolution = resolve_target(
        conclusion=conclusion_expr, matched=question_matched,
        question_kind=getattr(question_envelope, "question_kind", "OTHER"), audit_ok=_audit_ok,
    )
    field("Target status", target_resolution.status.value)
    target_record = target_resolution.model_dump(mode="json")
    if consume_bundle is not None:
        current_manifest = _load_manifest(Path(consume_bundle))
        current_manifest["target_resolution"] = target_record
        _save_manifest(Path(consume_bundle), current_manifest)
    if run_dir is not None:
        (run_dir / "target_resolution.json").write_text(json.dumps(target_record, indent=2) + "\n")
    if not target_resolution.verifier_eligible:
        field("Verifier status", "NOT_REACHED")
        field("Gate reasons", "question_matched")
        # Resolve the review owner before returning: an absent CAR sink cannot
        # be repaired by repeatedly asking the question translator to select it.
        written = set()
        if consume_bundle is not None and _REFINE_BUNDLE_MODE:
            written = refine_unmatched_target(
                Path(consume_bundle), proposal_id=proposal_id,
                target_status=target_resolution.status,
                policy_text=evidence_text, policy_fragments=policy_unsupported_fragments,
                question_text=question_text, candidate_ids=unmatched_question_candidate_ids,
                blocking_ambiguity=_has_explicit_blocking_ambiguity(question_envelope),
            )
            field("Unmatched refinement owner", ",".join(sorted(written)) or "none")
            _retire_unwritten_refine_fills(Path(consume_bundle), written)
        gt = ""
        if answers and not item.get("not_answerable"):
            gt = answers[min(args.answer_index, len(answers) - 1)][0].strip().lower()
        _emit_deferred_and_exit(
            args.item, "Question target unresolved: " + target_resolution.reason, gt,
            formalize_mode=args.formalize_mode, model_label=model_label,
            target_status=target_resolution.status.value,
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

    from app.policy_builder.b0plus import apply_exception_default_to_claim, assumption_tag
    exception_default = getattr(args, "exception_default", "classical")
    claim, assumed_absent = apply_exception_default_to_claim(
        claim, verify_module, mode=exception_default,
    )
    assumption_line = assumption_tag(exception_default, assumed_absent)
    field("Assumptions", assumption_line)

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
    solver_statuses = dict(getattr(result.evidence, "solver_statuses", {}) or {})
    if solver_statuses:
        field(
            "Solver checks",
            "; ".join(f"{key}={value}" for key, value in solver_statuses.items()),
        )
        if result.finding == Finding.VALID:
            field("Proof query", "Rules ∧ Scenario ∧ ¬Conclusion = UNSAT")
        elif result.finding == Finding.INVALID:
            field("Proof query", "Rules ∧ Scenario ∧ Conclusion = UNSAT")
        elif result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED:
            field("Proof query", "both Conclusion and ¬Conclusion are SAT")
        elif result.finding == Finding.IMPOSSIBLE_PREMISES:
            field("Proof query", "Rules ∧ Scenario = UNSAT")

    actionable_sat_suspect_ids: tuple[str, ...] = ()
    actionable_sat_suspect_reasons: dict[str, str] = {}
    sat_scenario_near_miss_diagnostics: list[dict[str, str]] = []
    suppressed_sat_suspects: dict[str, str] = {}
    if result.evidence:
        ev = result.evidence
        sat_raw_atoms: Any = None
        if consume_bundle is not None:
            try:
                sat_fc_payload = _read_json_maybe_fenced(Path(consume_bundle) / "formalize_car.json")
                if isinstance(sat_fc_payload, dict):
                    sat_raw_atoms = sat_fc_payload.get("atoms")
            except Exception:
                # Refinement routing is diagnostic-only. Failure to recover raw CAR
                # provenance must never change the verifier result.
                sat_raw_atoms = None
        (
            actionable_sat_suspect_ids,
            actionable_sat_suspect_reasons,
            sat_scenario_near_miss_diagnostics,
            suppressed_sat_suspects,
        ) = _sat_suspect_refinement_route(
            module,
            premise_expr,
            scenario_text,
            tuple(
                rid for rid in (getattr(ev, "suspect_rule_ids", ()) or ())
                if not str(rid).startswith(_DEONTIC_AXIOM_PREFIX)
            ),
            name_map=name_map,
            raw_atoms=sat_raw_atoms,
        )
        if suppressed_sat_suspects:
            field(
                "SAT non-CAR suspects suppressed/rerouted",
                str(len(suppressed_sat_suspects)),
            )
        if sat_scenario_near_miss_diagnostics:
            field(
                "SAT scenario-mapping near misses",
                str(len(sat_scenario_near_miss_diagnostics)),
            )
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
        if actionable_sat_suspect_ids:
            print()
            warn("CAR rules with independent structural risk on the SAT frontier:")
            rules_by_id = {rule.rule_id: rule for rule in verify_module.rules}
            for rule_id in actionable_sat_suspect_ids:
                rule = rules_by_id.get(rule_id)
                if rule is None:
                    print(f"    {rule_id}")
                    continue
                antecedent = rule.assertion.antecedent if rule.assertion.op.value == "implies" else None
                antecedent_text = render_expr(antecedent, name_map=name_map) if antecedent is not None else "<no explicit premise>"
                print(f"    {rule_id}: {rule.name}")
                print(f"      premise = {antecedent_text}  [FALSE in SAT model]")

    # ── Progressive-frontier diagnostics (no verdict/refinement effect) ───────
    scenario_grounding_candidates: list[dict[str, Any]] = []
    scenario_grounding_decisions: list[dict[str, Any]] = []
    scenario_grounding_preview_report: dict[str, Any] | None = None
    scenario_grounding_review_current = False

    # These frontier analyses intentionally run only in --refine-bundle mode.
    # They never inspect gold answers/evidence and never change a verdict. The
    # stricter action-identity candidate subset may emit an isolated review pack;
    # the older SAT/premise/action-neighbor diagnostics remain logging-only.
    if _REFINE_BUNDLE_MODE:
        matched_for_diag = bool(getattr(question_envelope, "matched", True))
        if matched_for_diag and result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED:
            blocker_diag = sat_antecedent_blocker_diagnostics(
                module,
                premise_expr,
                scenario_text,
                conclusion_expr,
                name_map=name_map,
            )
            counts = blocker_diag["counts"]
            field(
                "Diagnostic SAT blockers",
                "target_rules={target_rule_count}; satisfied={satisfied}; "
                "contradicted={contradicted}; open_input={open_input}; "
                "scenario_near_miss={scenario_near_miss}; "
                "policy_derived={policy_derived}; complex={complex}".format(
                    target_rule_count=blocker_diag["target_rule_count"], **counts
                ),
            )
            for row in blocker_diag["rules"]:
                blockers = [
                    f"{dep['symbol_id']}:{dep['kind']}"
                    for dep in row["dependencies"]
                    if dep["kind"] != "satisfied"
                ]
                if blockers or row["complex_terms"]:
                    print(
                        f"    SAT blocker rule {row['rule_id']}: "
                        + (", ".join(blockers) if blockers else "")
                        + (f"; complex_terms={row['complex_terms']}" if row["complex_terms"] else "")
                    )

            scenario_grounding_candidates = scenario_grounding_review_candidates(
                blocker_diag, scenario_text, name_map=name_map,
            )
            field("Scenario grounding candidates", str(len(scenario_grounding_candidates)))
            for candidate in scenario_grounding_candidates:
                print(
                    "    SCENARIO_GROUNDING_CANDIDATE "
                    f"id={candidate['candidate_id']} symbol={candidate['symbol_id']} "
                    f"desired={int(bool(candidate['desired']))} "
                    f"rules={','.join(candidate['rule_ids']) or '?'} "
                    f"evidence_sentences={len(candidate['evidence_sentences'])}"
                )

            if consume_bundle is not None:
                grounding_json = Path(consume_bundle) / f"{SCENARIO_GROUNDING_PHASE}.json"
                grounding_preview_json = Path(consume_bundle) / "scenario_grounding_preview.json"
                if scenario_grounding_candidates and _phase_filled(grounding_json):
                    raw_grounding = _read_json_maybe_fenced(grounding_json)
                    scenario_grounding_decisions = _validate_scenario_grounding_review(
                        raw_grounding,
                        scenario_grounding_candidates,
                        scenario_text=scenario_text,
                    )
                    scenario_grounding_review_current = True
                    grounding_counts = Counter(
                        d["relation"] for d in scenario_grounding_decisions
                    )
                    grounding_downgraded = [
                        d for d in scenario_grounding_decisions if d.get("validation_warning")
                    ]
                    field(
                        "Scenario grounding review",
                        "; ".join([
                            *(
                                f"{kind}={grounding_counts.get(kind, 0)}"
                                for kind in ("entailed", "contradicted", "not_stated", "uncertain")
                            ),
                            f"downgraded={len(grounding_downgraded)}",
                        ]),
                    )
                    for decision in grounding_downgraded:
                        warn(
                            "[SCENARIO_GROUNDING_REVIEW_DOWNGRADE] "
                            f"{decision['candidate_id']}: {decision['validation_warning']}; "
                            "treating as uncertain."
                        )
                    grounding_preview = build_scenario_grounding_preview(
                        premise_expr, scenario_grounding_decisions, expr_cls=Expr,
                    )
                    grounding_preview_result = result
                    if grounding_preview["changed"]:
                        grounding_claim = claim.model_copy(
                            update={"premise": grounding_preview["premise"]}
                        )
                        grounding_preview_result = verify_claim(
                            claim=grounding_claim,
                            module=verify_module,
                            timeout_ms=args.solver_timeout_ms,
                            smt_dump_session=None,
                        )
                    old_grounding_finding = _finding_value(result.finding)
                    new_grounding_finding = _finding_value(grounding_preview_result.finding)
                    grounding_transition = f"{old_grounding_finding}->{new_grounding_finding}"
                    field(
                        "Scenario grounding dry-run",
                        f"added_literals={len(grounding_preview['added'])}; "
                        f"conflicts={len(grounding_preview['conflicts'])}; "
                        f"transition={grounding_transition}",
                    )
                    base_phase_hashes = {
                        phase: _sha256_file(Path(consume_bundle) / filename)
                        for phase, filename in (
                            ("car", "formalize_car.json"),
                            ("scenario", "scenario.json"),
                            ("question", "question.json"),
                        )
                    }
                    scenario_grounding_preview_report = {
                        "schema_version": "0.2",
                        "proposal_id": proposal_id,
                        "scenario_text_sha256": _sha256_text(scenario_text),
                        "base_phase_sha256": base_phase_hashes,
                        "review_sha256": _sha256_file(grounding_json),
                        "candidate_sha256": _sha256_text(json.dumps(
                            _canonical_json_value(scenario_grounding_candidates),
                            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                        )),
                        "candidates": scenario_grounding_candidates,
                        "validated_decisions": scenario_grounding_decisions,
                        "review_counts": {
                            kind: int(grounding_counts.get(kind, 0))
                            for kind in ("entailed", "contradicted", "not_stated", "uncertain")
                        },
                        "added_literals": grounding_preview["added"],
                        "conflicts": grounding_preview["conflicts"],
                        "old_finding": old_grounding_finding,
                        "preview_finding": new_grounding_finding,
                        "transition": grounding_transition,
                        "committed": False,
                    }
                    grounding_preview_json.write_text(
                        json.dumps(scenario_grounding_preview_report, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    print(
                        "  Scenario-grounding result was dry-run only; live scenario.json "
                        "and premise remain unchanged."
                    )
                elif grounding_preview_json.exists() and not _phase_filled(grounding_json):
                    grounding_preview_json.unlink()

        if matched_for_diag and result.finding in (Finding.VALID, Finding.INVALID):
            premise_diag = premise_core_grounding_diagnostics(
                claim=claim,
                premise_expr=premise_expr,
                scenario_text=scenario_text,
                module=module,
                verify_module=verify_module,
                verify_claim_fn=verify_claim,
                original_finding=result.finding,
                expr_cls=Expr,
                timeout_ms=args.solver_timeout_ms,
            )
            field(
                "Diagnostic premise core",
                f"load_bearing={premise_diag['load_bearing']}; "
                f"weak_grounding={premise_diag['load_bearing_weak_grounding']}; "
                f"terms_checked={len(premise_diag['terms'])}",
            )
            for term in premise_diag["terms"]:
                if term["load_bearing"]:
                    grounding = "grounded" if term["grounded"] else "WEAK_GROUNDING"
                    print(
                        "    Premise-core term "
                        f"#{term['index']} [{grounding}] "
                        f"symbols={','.join(term['symbols']) or '<complex/no-ref>'}; "
                        f"without={term['finding_without']}"
                    )

        if matched_for_diag:
            neighbor_rows = action_neighbor_diagnostics(module, conclusion_expr)
            field("Diagnostic action neighbors", str(len(neighbor_rows)))
            for row in neighbor_rows:
                warn(
                    "[ACTION_NEIGHBOR] queried "
                    f"{row['query_symbol']} ({row['query_action_id'] or 'no-action-id'}) "
                    f"has restriction-like neighbor {row['neighbor_symbol']} "
                    f"({row['neighbor_action_id'] or 'no-action-id'}) via {row['rule_id']} "
                    f"relation={row['relation'] or '?'} modality={row['modality'] or '?'} "
                    f"lexical_coverage={row['coverage']:.3f}. Diagnostic only; no rewrite."
                )

        identity_candidates = action_identity_refinement_candidates(
            module,
            conclusion_expr,
            finding_value=_finding_value(result.finding),
            policy_text=evidence_text,
        ) if matched_for_diag else []
        if identity_candidates:
            identity_candidates = annotate_action_identity_effect_relevance(
                identity_candidates,
                claim=claim,
                verify_module=verify_module,
                verify_claim_fn=verify_claim,
                expr_cls=Expr,
                timeout_ms=args.solver_timeout_ms,
            )
        field("Action identity candidates", str(len(identity_candidates)))
        identity_review_candidates = select_action_identity_review_candidates(identity_candidates)
        if identity_candidates:
            raw_trigger_counts = Counter(row["trigger"] for row in identity_candidates)
            review_trigger_counts = Counter(row["trigger"] for row in identity_review_candidates)
            field(
                "Action identity review candidates",
                f"{len(identity_review_candidates)}/{len(identity_candidates)}; "
                + ", ".join(
                    f"{kind}={review_trigger_counts.get(kind, 0)}/{raw_trigger_counts.get(kind, 0)}"
                    for kind in ("alternate_sink", "detached_restriction")
                ),
            )
        for row in identity_candidates:
            gap = "?" if row["source_gap"] is None else str(row["source_gap"])
            print(
                "    ACTION_IDENTITY_CANDIDATE "
                f"trigger={row['trigger']} query={row['query_symbol']} "
                f"neighbor={row['neighbor_symbol']} shared={row['shared_tokens']} "
                f"coverage={row['coverage']:.3f} predicate_match={int(row['predicate_match'])} "
                f"source_gap={gap} neighbor_entailment={row.get('neighbor_entailment_finding', '?')} "
                f"effect_relevant={int(bool(row.get('effect_relevant')))}"
            )

        # Chunk 2: when the isolated semantic review has been filled, validate
        # it against *this exact current candidate set* and preview the resulting
        # unified theory entirely in memory.  No live CAR/scenario/question or
        # action metadata is changed here.
        identity_review_decisions: list[dict[str, Any]] = []
        identity_preview_report: dict[str, Any] | None = None
        identity_review_current = False
        if consume_bundle is not None and not _LEGACY_ACTION_IDENTITY_RUNTIME:
            identity_bundle = Path(consume_bundle)
            identity_json = identity_bundle / f"{ACTION_IDENTITY_PHASE}.json"
            identity_prompt = identity_bundle / f"{ACTION_IDENTITY_PHASE}.prompt.txt"
            identity_preview = identity_bundle / "action_identity_preview.json"
            identity_zip = _isolated_zip_path(identity_bundle, ACTION_IDENTITY_PHASE)
            if any(path.exists() for path in (identity_json, identity_prompt, identity_preview, identity_zip)):
                warn(
                    "Retiring top-level action-identity artifacts: Step 24 no longer "
                    "consumes action-identity reviews."
                )
                _archive_action_identity_generation(
                    identity_bundle, bucket="retired-action-identity-step24"
                )
        if consume_bundle is not None and _LEGACY_ACTION_IDENTITY_RUNTIME:
            identity_json = Path(consume_bundle) / f"{ACTION_IDENTITY_PHASE}.json"
            preview_json = Path(consume_bundle) / "action_identity_preview.json"
            if _phase_filled(identity_json):
                identity_review_raw = _read_json_maybe_fenced(identity_json)
                if not isinstance(identity_review_raw, dict) or identity_review_raw.get("schema_version") != "0.2":
                    legacy_version = (
                        identity_review_raw.get("schema_version")
                        if isinstance(identity_review_raw, dict) else "unknown"
                    )
                    print(
                        "  Retiring legacy refine_action_identity review "
                        f"(schema_version={legacy_version!r}); generating a fresh v0.2 semantic pack."
                    )
                    _archive_legacy_action_identity_review(Path(consume_bundle))
                else:
                    identity_review_decisions = _validate_action_identity_review(
                        identity_review_raw, identity_review_candidates
                    )
                    identity_review_current = True
                    relation_counts = Counter(d["relation"] for d in identity_review_decisions)
                    downgraded = [d for d in identity_review_decisions if d.get("validation_warning")]
                    field(
                        "Action identity review",
                        "; ".join(
                            [
                                *(
                                    f"{kind}={relation_counts.get(kind, 0)}"
                                    for kind in (
                                        "equivalent_proposition", "same_action_family",
                                        "same_action_constrained", "distinct_action", "uncertain",
                                    )
                                ),
                                f"downgraded={len(downgraded)}",
                            ]
                        ),
                    )
                    for decision in downgraded:
                        warn(
                            "[ACTION_IDENTITY_REVIEW_DOWNGRADE] "
                            f"{decision['query_symbol']} vs {decision['neighbor_symbol']}: "
                            f"{decision['validation_warning']}; treating as uncertain."
                        )
                    candidate_by_pair = {
                        (str(c.get("query_symbol") or ""), str(c.get("neighbor_symbol") or "")): c
                        for c in identity_review_candidates
                    }
                    effect_decisions = [
                        d for d in identity_review_decisions
                        if (candidate_by_pair.get((d["query_symbol"], d["neighbor_symbol"])) or {}).get("effect_relevant")
                    ]
                    effect_filtered = len(identity_review_decisions) - len(effect_decisions)
                    field(
                        "Action identity effect gate",
                        f"eligible={len(effect_decisions)}; filtered={effect_filtered}",
                    )
                    identity_preview = build_action_identity_preview(
                        module, premise_expr, conclusion_expr, effect_decisions
                    )
                    preview_result = result
                    preview_axiom_ids: list[str] = []
                    if identity_preview["changed"]:
                        preview_verify_module, preview_axiom_ids = with_deontic_axioms(
                            identity_preview["module"], rule_cls=Rule, expr_cls=Expr
                        )
                        preview_claim = claim.model_copy(update={
                            "premise": identity_preview["premise"],
                            "conclusion": identity_preview["conclusion"],
                        })
                        preview_result = verify_claim(
                            claim=preview_claim,
                            module=preview_verify_module,
                            timeout_ms=args.solver_timeout_ms,
                            smt_dump_session=None,
                        )
                    old_finding = _finding_value(result.finding)
                    new_finding = _finding_value(preview_result.finding)
                    transition = f"{old_finding}->{new_finding}"
                    field(
                        "Action identity dry-run",
                        f"equivalent_pairs={identity_preview['equivalent_pairs']}; "
                        f"family_pairs={identity_preview['family_pairs']}; "
                        f"constrained_pairs={len(identity_preview['constrained_pairs'])}; "
                        f"components={len(identity_preview['components'])}; "
                        f"ref_rewrites={len(identity_preview['ref_mapping'])}; "
                        f"rule_expr_rewrites={identity_preview['rewritten_refs']}; "
                        f"transition={transition}",
                    )
                    identity_preview_report = {
                        "schema_version": "0.2",
                        "review_counts": {
                            kind: int(relation_counts.get(kind, 0))
                            for kind in (
                                "equivalent_proposition", "same_action_family",
                                "same_action_constrained", "distinct_action", "uncertain",
                            )
                        },
                        "equivalent_pairs": [
                            {
                                "query_symbol": d["query_symbol"],
                                "neighbor_symbol": d["neighbor_symbol"],
                                "canonical": d["canonical"],
                            }
                            for d in identity_review_decisions
                            if d["relation"] == "equivalent_proposition"
                        ],
                        "family_pairs": [
                            {
                                "query_symbol": d["query_symbol"],
                                "neighbor_symbol": d["neighbor_symbol"],
                                "canonical": d["canonical"],
                            }
                            for d in identity_review_decisions
                            if d["relation"] == "same_action_family"
                        ],
                        "constrained_pairs": [
                            {
                                "query_symbol": d["query_symbol"],
                                "neighbor_symbol": d["neighbor_symbol"],
                                "canonical": d["canonical"],
                                "constraint_summary": d["constraint_summary"],
                            }
                            for d in identity_review_decisions
                            if d["relation"] == "same_action_constrained"
                        ],
                        "components": identity_preview["components"],
                        "reference_mapping": identity_preview["ref_mapping"],
                        "old_finding": old_finding,
                        "preview_finding": new_finding,
                        "transition": transition,
                        "preview_deontic_axioms": list(preview_axiom_ids),
                        "effect_gate": {
                            "eligible_decisions": len(effect_decisions),
                            "filtered_decisions": effect_filtered,
                        },
                        "committed": False,
                    }
                    preview_json.write_text(
                        json.dumps(identity_preview_report, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    print(
                        "  Action-identity result was dry-run only; live policy and Phase-2 "
                        "JSONs remain unchanged."
                    )
            elif preview_json.exists():
                # A preview is derived from a particular filled review. Do not
                # leave a stale preview around after the fill has been cleared.
                preview_json.unlink()
    else:
        identity_candidates = []
        identity_review_candidates = []
        identity_review_decisions = []
        identity_preview_report = None
        identity_review_current = False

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


    # The accepted theory has exactly the paper's four-way logical finding.
    # Robustness checks are normally diagnostic; the explicit fragmentation
    # 'abstain' mode is a strict answer/refinement gate for load-bearing ambiguity.
    primary_polarity_abstain = False
    narrow_permission_abstain = False
    finding_already_conclusive = result.finding in (Finding.VALID, Finding.INVALID)
    fragmentation_abstain = False
    fragment_rule_ids: tuple[str, ...] = ()
    robustness_diagnostics: dict[str, Any] = {}
    if args.necessity_diagnostic:
        try:
            necessity_ok, reasons = discharge_necessary_guards_with_scenario(
                module=verify_module, premise_expr=premise_expr,
                conclusion_expr=conclusion_expr, group_instantiations=group_instantiations,
                verify_claim_fn=verify_claim, finding_cls=Finding, claim_cls=Claim,
                expr_cls=Expr, timeout_ms=args.solver_timeout_ms,
                smt_dump_session=smt_dump_session)
            robustness_diagnostics["necessity"] = {"passed": necessity_ok, "reasons": reasons}
        except Exception as error:
            robustness_diagnostics["necessity"] = {"error": str(error)}
    fragmentation_reasons: list[str] = []
    if args.fragmentation_gate != "off" and result.finding == Finding.VALID:
        try:
            fragmentation_ok, reasons, ids = check_fragmented_conjunction_sensitivity(
                verify_module=verify_module, groups=find_fragmented_sufficiency_groups(module),
                core_rule_ids=result.evidence.sufficient_rule_ids, expr_cls=Expr,
                finding_fn=lambda alternative: _finding_value(verify_claim(
                    claim=claim, module=alternative, timeout_ms=args.solver_timeout_ms).finding))
            fragment_rule_ids = tuple(ids)
            fragmentation_reasons = list(reasons)
            robustness_diagnostics["fragmentation"] = {
                "passed": fragmentation_ok, "reasons": reasons, "rule_ids": list(ids)}
            if not fragmentation_ok and args.fragmentation_gate == "abstain":
                fragmentation_abstain = True
        except Exception as error:
            robustness_diagnostics["fragmentation"] = {"error": str(error)}
            if args.fragmentation_gate == "abstain":
                fragmentation_abstain = True
                fragmentation_reasons = [
                    f"fragmentation sensitivity check failed closed: {type(error).__name__}: {error}"
                ]
    if robustness_diagnostics:
        field("Extraction diagnostics", json.dumps(robustness_diagnostics))

    relevant_scenario_symbol_ids = verification_relevant_symbol_ids(
        module, result, conclusion_expr
    )
    scenario_unsupported_relevant_matches = _unsupported_fragments_overlapping_symbol_ids(
        getattr(premise_envelope, "unsupported_fragments", ()) or (),
        relevant_scenario_symbol_ids,
        name_map=name_map,
    )
    if scenario_unsupported_relevant_matches:
        field(
            "Verifier-relevant scenario leftovers",
            str(len(scenario_unsupported_relevant_matches)),
        )

    # Phase-2 ambiguity notes are advisory unless the translator explicitly
    # marks one as blocking.  Older fills often carry explanatory ambiguity
    # comments without a blocking flag; those must not veto a valid translation
    # or force an otherwise unnecessary refinement pack.
    scenario_has_ambiguity = _has_explicit_blocking_ambiguity(premise_envelope)
    question_has_ambiguity = _has_explicit_blocking_ambiguity(question_envelope)
    has_ambiguity = scenario_has_ambiguity or question_has_ambiguity

    # Step 21: query-local unsupported-policy materiality. Restrict the first
    # experiment to cases where this gate is actually hiding a definite solver
    # answer; inconclusive SAT cases cannot become committed merely by releasing
    # the coverage gate and therefore are left for later policy repair.
    policy_materiality_candidates: list[dict[str, Any]] = []
    policy_materiality_decisions: list[dict[str, Any]] = []
    policy_materiality_preview: dict[str, Any] | None = None
    policy_materiality_review_current = False
    if (
        _REFINE_BUNDLE_MODE
        and consume_bundle is not None
        and question_matched
        and finding_already_conclusive
        and policy_overlap_unresolved_matches
    ):
        policy_materiality_candidates = policy_materiality_review_candidates(
            policy_unsupported_fragments,
            policy_overlap_unresolved_matches,
            policy_text=evidence_text,
            query_proposition=render_expr(conclusion_expr, name_map=name_map),
            conclusion_expr=conclusion_expr,
        )
        field("Policy materiality candidates", str(len(policy_materiality_candidates)))
        materiality_json = Path(consume_bundle) / f"{POLICY_MATERIALITY_PHASE}.json"
        materiality_preview_json = Path(consume_bundle) / "policy_materiality_preview.json"
        if policy_materiality_candidates and _phase_filled(materiality_json):
            raw_materiality = _read_json_maybe_fenced(materiality_json)
            try:
                policy_materiality_decisions = _validate_policy_materiality_review(
                    raw_materiality, policy_materiality_candidates
                )
            except BenchConfigError as materiality_exc:
                # Candidate-set changes are ordinary lifecycle churn after CAR/question
                # updates. A stale historical review must not abort the item; archive
                # the generation and let the pack emitter below create a fresh one.
                msg = str(materiality_exc)
                freshness_error = (
                    "stale/unknown policy-materiality candidate_id" in msg
                    or "policy-materiality review omitted candidate(s)" in msg
                )
                if not freshness_error:
                    raise
                warn(
                    "Retiring stale policy-materiality review after candidate-set "
                    f"change ({msg.removeprefix('ERROR: ').strip()})"
                )
                _archive_policy_materiality_generation(
                    Path(consume_bundle), bucket="stale-policy-materiality"
                )
                policy_materiality_decisions = []
                policy_materiality_review_current = False
                if materiality_preview_json.exists():
                    materiality_preview_json.unlink()
            else:
                policy_materiality_review_current = True
                relation_counts = Counter(d["relation"] for d in policy_materiality_decisions)
                downgraded = [d for d in policy_materiality_decisions if d.get("validation_warning")]
                field(
                    "Policy materiality review",
                    "; ".join([
                        *(
                            f"{kind}={relation_counts.get(kind, 0)}"
                            for kind in ("affects_query", "unrelated", "representable_missing_rule", "uncertain")
                        ),
                        f"downgraded={len(downgraded)}",
                    ]),
                )
                for decision in downgraded:
                    warn(
                        "[POLICY_MATERIALITY_REVIEW_DOWNGRADE] "
                        f"{decision['candidate_id']}: {decision['validation_warning']}; "
                        "treating as uncertain."
                    )
                policy_materiality_preview = build_policy_materiality_preview(
                    policy_overlap_unresolved_matches, policy_materiality_decisions
                )
        elif materiality_preview_json.exists() and not _phase_filled(materiality_json):
            materiality_preview_json.unlink()


    # Step 22: proof trust / question-target fidelity.  Materiality answers only
    # whether unsupported source text is relevant; it cannot establish that the
    # definite proof hidden behind that gate is itself faithful.  Audit only the
    # cases where Step 21 would fully release the overlap gate.
    proof_trust_review_input: dict[str, Any] | None = None
    proof_trust_review: dict[str, Any] | None = None
    proof_trust_preview: dict[str, Any] | None = None
    proof_trust_review_current = False
    if (
        _LEGACY_STEP22_PROOF_TRUST_RUNTIME
        and
        _REFINE_BUNDLE_MODE
        and consume_bundle is not None
        and policy_materiality_preview is not None
        and policy_materiality_preview.get("gate_released")
    ):
        core_ids = tuple(getattr(getattr(result, "evidence", None), "sufficient_rule_ids", ()) or ())
        core_entries = _proof_trust_core_entries_from_bundle(
            Path(consume_bundle), module=module, core_rule_ids=core_ids, name_map=name_map,
        )
        proof_trust_review_input = build_proof_trust_input(
            module=module,
            conclusion_expr=conclusion_expr,
            question_text=question_text,
            scenario_text=scenario_text,
            policy_text=evidence_text,
            question_kind=str(getattr(question_envelope, "question_kind", "") or ""),
            name_map=name_map,
            source_candidates=outcome_candidates,
            core_rule_ids=core_ids,
            lexical_relevance_ok=relevance_ok,
            lexical_irrelevant_sids=irrelevant_sids,
        )
        proof_trust_review_input["core_rules"] = core_entries
        proof_trust_review_input["deterministic_diagnostics"] = {
            "core_risk_reasons": core_check_risk_reasons(
                core_rules=core_entries,
                conclusion_expr=conclusion_expr,
                source_candidates=outcome_candidates,
            ),
            "lexical_relevance_ok": bool(relevance_ok),
            "lexically_irrelevant_symbol_ids": [str(x) for x in (irrelevant_sids or ())],
        }
        field(
            "Proof trust candidates",
            f"target=1; core_rules={len(core_entries)}; "
            f"risk_reasons={len(proof_trust_review_input['deterministic_diagnostics']['core_risk_reasons'])}",
        )
        trust_json = Path(consume_bundle) / f"{PROOF_TRUST_PHASE}.json"
        trust_preview_json = Path(consume_bundle) / "proof_trust_preview.json"
        if core_entries and _phase_filled(trust_json):
            raw_trust = _read_json_maybe_fenced(trust_json)
            proof_trust_review = _validate_proof_trust_review(
                raw_trust, review_input=proof_trust_review_input,
            )
            proof_trust_preview = build_proof_trust_preview(proof_trust_review)
            proof_trust_review_current = True
            field(
                "Proof trust review",
                f"target={proof_trust_preview['target_verdict']}; "
                f"core_faithful={proof_trust_preview['core_faithful']}; "
                f"core_unfaithful={proof_trust_preview['core_unfaithful']}; "
                f"core_uncertain={proof_trust_preview['core_uncertain']}; "
                f"downgraded={proof_trust_preview['downgraded']}; "
                f"trusted={str(proof_trust_preview['trusted']).lower()}",
            )
        elif trust_preview_json.exists() and not _phase_filled(trust_json):
            trust_preview_json.unlink()

    # Step 24 consolidation: unsupported-source materiality is independent of
    # whether the hidden proof is trustworthy.  Trust now has three explicit
    # owners: compiler-native source lineage, deterministic target structure,
    # and the existing source-semantic core_check review.  Step-22 proof-trust
    # and Step-23 target-fidelity prompts are historical only and are no longer
    # emitted by current rounds.
    proof_provenance: dict[str, Any] | None = None
    target_structure: dict[str, Any] | None = None
    core_semantic_status: dict[str, Any] | None = None
    step24_core_ids: tuple[str, ...] = ()
    target_fidelity_review_input = None
    target_fidelity_review = None
    target_fidelity_preview = None
    target_fidelity_review_current = False
    if (
        _REFINE_BUNDLE_MODE
        and consume_bundle is not None
        and policy_materiality_preview is not None
        and policy_materiality_preview.get("gate_released")
    ):
        step24_core_ids = tuple(
            getattr(getattr(result, "evidence", None), "sufficient_rule_ids", ()) or ()
        )
        step24_core_entries = _proof_trust_core_entries_from_bundle(
            Path(consume_bundle), module=module, core_rule_ids=step24_core_ids, name_map=name_map,
        )
        step24_rules_by_id = {rule.rule_id: rule for rule in getattr(module, "rules", ()) or ()}
        proof_provenance = build_core_provenance_lineage(
            core_rules=step24_core_entries,
            rules_by_id=step24_rules_by_id,
            name_map=name_map,
            policy_text=evidence_text,
        )
        target_structure = deterministic_target_structure_audit(
            module=module, conclusion_expr=conclusion_expr,
            source_candidates=outcome_candidates, name_map=name_map,
        )
        core_semantic_status = core_semantic_faithfulness_from_bundle(
            Path(consume_bundle), required_rule_ids=step24_core_ids, policy_text=evidence_text,
        )
        field(
            "Proof provenance",
            f"core_rules={len(step24_core_entries)}; mapped={proof_provenance['mapped']}; "
            f"trusted_rules={proof_provenance['trusted_rules']}; failures={proof_provenance['failures']}; "
            f"trusted={str(proof_provenance['trusted']).lower()}",
        )
        field(
            "Target structure",
            f"trusted={str(target_structure['trusted']).lower()}; "
            f"reasons={len(target_structure['reasons'])}",
        )
        field(
            "Core semantic faithfulness",
            f"trusted={str(core_semantic_status['trusted']).lower()}; "
            f"reviewed={core_semantic_status['reviewed']}; "
            f"reason={core_semantic_status['reason'] or 'all current core rules faithful'}",
        )

    # Effective gate inputs. With every gate flag at its default these equal the
    # raw values, i.e. prior behavior.
    _gate_finding_value = _finding_value(result.finding)
    gate_question_unsupported = _question_unsupported_gate(
        args.question_unsupported_gate,
        question_unsupported=question_unsupported,
        relevant_matches=question_unsupported_relevant_matches,
        finding_value=_gate_finding_value,
        conclusion_is_bool_literal=_expression_op_value(conclusion_expr) == "bool",
    )
    gate_has_ambiguity = _ambiguity_gate(
        args.ambiguity_gate,
        has_ambiguity=has_ambiguity,
        finding_already_conclusive=finding_already_conclusive,
    )
    if question_unsupported:
        field(
            "Question gate",
            f"mode={args.question_unsupported_gate}; "
            f"{'vetoes' if gate_question_unsupported else 'released'}",
        )
    # Legacy checks are computed and logged on every run (so one log set can
    # answer "what would they have caught") but only enforced with the flag.
    try:
        _legacy_flags = _legacy_answer_gate_flags(
            conclusion=conclusion_expr,
            finding_value=_gate_finding_value,
            question_text=question_text,
            outcome_candidates=outcome_candidates,
            is_bool_true=is_bool_true,
        )
    except Exception as legacy_exc:
        # Logging-only unless --legacy-answer-gates is set; never let the probe
        # change or break an ordinary run, but never silently skip enforcement.
        if args.legacy_answer_gates:
            raise
        warn(f"legacy answer-gate probe failed ({type(legacy_exc).__name__}: {legacy_exc}); not logged")
        _legacy_flags = {"tautology": False, "polarity": False, "narrow_permission": False}
    primary_polarity_abstain = _legacy_flags["polarity"]
    narrow_permission_abstain = _legacy_flags["narrow_permission"]
    _ablated_gates = frozenset(args.ablate_gate)
    _all_fired: list[str] = []
    force_abstain, strict_translation_reasons = _compute_force_abstain(
        finding_already_conclusive=finding_already_conclusive,
        formalization_uncertain=formalization_uncertain,
        scenario_unsupported=scenario_unsupported,
        question_unsupported=gate_question_unsupported,
        sink_load_bearing=sink_load_bearing,
        audit_ok=_audit_ok,
        question_matched=question_matched,
        is_bool_true=is_bool_true,
        has_ambiguity=gate_has_ambiguity,
        primary_polarity_abstain=primary_polarity_abstain,
        narrow_permission_abstain=narrow_permission_abstain,
        policy_unsupported=bool(policy_unsupported_fragments),
        policy_unsupported_query_overlap=bool(policy_gate_matches),
        scenario_structural_issue=bool(scenario_structural_reasons),
        question_structural_issue=bool(question_structural_reasons),
        fragmentation_abstain=fragmentation_abstain,
        ablate=_ablated_gates,
        legacy_answer_gates=args.legacy_answer_gates,
        fired_out=_all_fired,
    )
    _hard_fired = [
        name for name, on in (
            ("sink_load_bearing", sink_load_bearing),
            ("audit", not _audit_ok),
            ("question_matched", not question_matched),
        ) if on
    ]
    for _label, _value in _gate_log_lines(
        fired=_all_fired,
        hard=_hard_fired,
        finding_value=_gate_finding_value,
        question_matched=question_matched,
        conclusion_kind=_expression_op_value(conclusion_expr),
        legacy=_legacy_flags,
    ):
        field(_label, _value)
    _gate_config_meta = _gate_config_manifest(args)
    if _gate_config_meta:
        warn(
            "DIAGNOSTIC gate configuration in effect ("
            + json.dumps(_gate_config_meta, sort_keys=True)
            + "): this output is NOT an ordinary benchmark result."
        )

    if policy_materiality_preview is not None and consume_bundle is not None:
        preview_force_abstain, preview_reasons = _compute_force_abstain(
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
            policy_unsupported=bool(policy_unsupported_fragments),
            policy_unsupported_query_overlap=bool(policy_materiality_preview["remaining_matches"]),
            scenario_structural_issue=bool(scenario_structural_reasons),
            question_structural_issue=bool(question_structural_reasons),
            fragmentation_abstain=fragmentation_abstain,
        )
        preview_verdict, _preview_color, preview_word = _verdict_from_primary_finding(
            finding_value=_finding_value(result.finding),
            force_abstain=preview_force_abstain,
            sink_load_bearing=sink_load_bearing,
        )
        field(
            "Policy materiality dry-run",
            f"ignored={len(policy_materiality_preview['ignored_unrelated'])}; "
            f"remaining={len(policy_materiality_preview['remaining_matches'])}; "
            f"missing_rule={len(policy_materiality_preview['representable_missing_rule'])}; "
            f"gate_released={str(policy_materiality_preview['gate_released']).lower()}; "
            f"preview_verdict={preview_word}",
        )
        materiality_preview_report = {
            "schema_version": "0.1",
            "proposal_id": proposal_id,
            "base_phase_sha256": {
                phase: _sha256_file(Path(consume_bundle) / filename)
                for phase, filename in (
                    ("car", "formalize_car.json"),
                    ("scenario", "scenario.json"),
                    ("question", "question.json"),
                )
            },
            "review_sha256": _sha256_file(Path(consume_bundle) / f"{POLICY_MATERIALITY_PHASE}.json"),
            "candidate_sha256": _sha256_text(json.dumps(
                _canonical_json_value(policy_materiality_candidates),
                ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            )),
            "candidates": policy_materiality_candidates,
            "validated_decisions": policy_materiality_decisions,
            "ignored_unrelated": policy_materiality_preview["ignored_unrelated"],
            "remaining_matches": policy_materiality_preview["remaining_matches"],
            "representable_missing_rule": policy_materiality_preview["representable_missing_rule"],
            "gate_released": bool(policy_materiality_preview["gate_released"]),
            "old_verdict": _verdict_from_primary_finding(
                finding_value=_finding_value(result.finding),
                force_abstain=force_abstain,
                sink_load_bearing=sink_load_bearing,
            )[2],
            "preview_verdict": preview_word,
            "preview_tier": preview_verdict,
            "remaining_gate_reasons": preview_reasons,
        }
        (Path(consume_bundle) / "policy_materiality_preview.json").write_text(
            json.dumps(materiality_preview_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            "  Policy-materiality result was dry-run only; live unsupported policy "
            "diagnostics and answer gate remain unchanged."
        )


    if (
        proof_trust_preview is not None
        and policy_materiality_preview is not None
        and consume_bundle is not None
    ):
        release_allowed = bool(
            policy_materiality_preview.get("gate_released")
            and proof_trust_preview.get("trusted")
        )
        combined_force_abstain, combined_reasons = _compute_force_abstain(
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
            policy_unsupported=bool(policy_unsupported_fragments),
            policy_unsupported_query_overlap=(
                False if release_allowed else bool(policy_unsupported_query_matches)
            ),
            scenario_structural_issue=bool(scenario_structural_reasons),
            question_structural_issue=bool(question_structural_reasons),
            fragmentation_abstain=fragmentation_abstain,
        )
        combined_tier, _combined_color, combined_word = _verdict_from_primary_finding(
            finding_value=_finding_value(result.finding),
            force_abstain=combined_force_abstain,
            sink_load_bearing=sink_load_bearing,
        )
        field(
            "Materiality + proof-trust dry-run",
            f"trusted={str(bool(proof_trust_preview['trusted'])).lower()}; "
            f"release_allowed={str(release_allowed).lower()}; "
            f"preview_verdict={combined_word}",
        )
        proof_report = {
            "schema_version": "0.1",
            "proposal_id": proposal_id,
            "base_phase_sha256": {
                phase: _sha256_file(Path(consume_bundle) / filename)
                for phase, filename in (
                    ("car", "formalize_car.json"),
                    ("scenario", "scenario.json"),
                    ("question", "question.json"),
                )
            },
            "materiality_review_sha256": _sha256_file(
                Path(consume_bundle) / f"{POLICY_MATERIALITY_PHASE}.json"
            ),
            "proof_trust_review_sha256": _sha256_file(
                Path(consume_bundle) / f"{PROOF_TRUST_PHASE}.json"
            ),
            "review_input": proof_trust_review_input,
            "validated_review": proof_trust_review,
            "trust_preview": proof_trust_preview,
            "materiality_gate_released": bool(policy_materiality_preview.get("gate_released")),
            "release_allowed": release_allowed,
            "preview_verdict": combined_word,
            "preview_tier": combined_tier,
            "remaining_gate_reasons": combined_reasons,
        }
        (Path(consume_bundle) / "proof_trust_preview.json").write_text(
            json.dumps(proof_report, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(
            "  Step-22 proof-trust result was dry-run only; live policy-overlap gate remains unchanged."
        )

    if (
        target_fidelity_review is not None
        and proof_provenance is not None
        and policy_materiality_preview is not None
        and consume_bundle is not None
    ):
        step23_preview = build_step23_release_preview(
            materiality_gate_released=bool(policy_materiality_preview.get("gate_released")),
            provenance=proof_provenance,
            target_review=target_fidelity_review,
        )
        step23_force_abstain, step23_reasons = _compute_force_abstain(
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
            policy_unsupported=bool(policy_unsupported_fragments),
            policy_unsupported_query_overlap=(
                False if step23_preview["release_allowed"]
                else bool(policy_unsupported_query_matches)
            ),
            scenario_structural_issue=bool(scenario_structural_reasons),
            question_structural_issue=bool(question_structural_reasons),
            fragmentation_abstain=fragmentation_abstain,
        )
        step23_tier, _step23_color, step23_word = _verdict_from_primary_finding(
            finding_value=_finding_value(result.finding),
            force_abstain=step23_force_abstain,
            sink_load_bearing=sink_load_bearing,
        )
        field(
            "Materiality + Step-23 trust dry-run",
            f"provenance_trusted={str(step23_preview['provenance_trusted']).lower()}; "
            f"target={step23_preview['target_verdict']}; "
            f"release_allowed={str(step23_preview['release_allowed']).lower()}; "
            f"preview_verdict={step23_word}",
        )
        target_report = {
            "schema_version": "0.1",
            "proposal_id": proposal_id,
            "base_phase_sha256": {
                phase: _sha256_file(Path(consume_bundle) / filename)
                for phase, filename in (
                    ("car", "formalize_car.json"),
                    ("scenario", "scenario.json"),
                    ("question", "question.json"),
                )
            },
            "materiality_review_sha256": _sha256_file(
                Path(consume_bundle) / f"{POLICY_MATERIALITY_PHASE}.json"
            ),
            "target_fidelity_review_sha256": _sha256_file(
                Path(consume_bundle) / f"{TARGET_FIDELITY_PHASE}.json"
            ),
            "review_input": target_fidelity_review_input,
            "validated_review": target_fidelity_review,
            "proof_provenance": proof_provenance,
            "materiality_gate_released": bool(policy_materiality_preview.get("gate_released")),
            "release_allowed": bool(step23_preview["release_allowed"]),
            "preview_verdict": step23_word,
            "preview_tier": step23_tier,
            "remaining_gate_reasons": step23_reasons,
        }
        (Path(consume_bundle) / "target_fidelity_preview.json").write_text(
            json.dumps(target_report, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(
            "  Step-23 target-fidelity/provenance result was dry-run only; "
            "live policy-overlap gate remains unchanged."
        )

    if (
        proof_provenance is not None
        and target_structure is not None
        and core_semantic_status is not None
        and policy_materiality_preview is not None
        and consume_bundle is not None
    ):
        step24_preview = build_step23_release_preview(
            materiality_gate_released=bool(policy_materiality_preview.get("gate_released")),
            provenance=proof_provenance,
            target_structural_trusted=bool(target_structure.get("trusted")),
            core_semantic_trusted=bool(core_semantic_status.get("trusted")),
        )
        step24_force_abstain, step24_reasons = _compute_force_abstain(
            finding_already_conclusive=finding_already_conclusive,
            formalization_uncertain=formalization_uncertain,
            scenario_unsupported=scenario_unsupported,
            question_unsupported=question_unsupported,
            sink_load_bearing=sink_load_bearing,
            audit_ok=_audit_ok, question_matched=question_matched, is_bool_true=is_bool_true,
            has_ambiguity=has_ambiguity, primary_polarity_abstain=primary_polarity_abstain,
            narrow_permission_abstain=narrow_permission_abstain,
            policy_unsupported=bool(policy_unsupported_fragments),
            policy_unsupported_query_overlap=(
                False if step24_preview["release_allowed"] else bool(policy_unsupported_query_matches)
            ),
            scenario_structural_issue=bool(scenario_structural_reasons),
            question_structural_issue=bool(question_structural_reasons),
            fragmentation_abstain=fragmentation_abstain,
        )
        step24_tier, _step24_color, step24_word = _verdict_from_primary_finding(
            finding_value=_finding_value(result.finding), force_abstain=step24_force_abstain,
            sink_load_bearing=sink_load_bearing,
        )
        field(
            "Materiality + consolidated trust dry-run",
            f"lineage={str(step24_preview['provenance_trusted']).lower()}; "
            f"target_structure={str(step24_preview['target_structural_trusted']).lower()}; "
            f"core_semantic={str(step24_preview['core_semantic_trusted']).lower()}; "
            f"release_allowed={str(step24_preview['release_allowed']).lower()}; "
            f"preview_verdict={step24_word}",
        )
        (Path(consume_bundle) / "consolidated_trust_preview.json").write_text(
            json.dumps({
                "schema_version": "0.1",
                "proposal_id": proposal_id,
                "materiality_gate_released": bool(policy_materiality_preview.get("gate_released")),
                "proof_provenance": proof_provenance,
                "target_structure": target_structure,
                "core_semantic": core_semantic_status,
                "release_allowed": bool(step24_preview["release_allowed"]),
                "preview_verdict": step24_word,
                "preview_tier": step24_tier,
                "remaining_gate_reasons": step24_reasons,
            }, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(
            "  Consolidated trust result is dry-run only; no policy-overlap gate was changed."
        )

    phase2_refine_diagnostics = collect_phase2_refinement_diagnostics(
        scenario_unsupported=scenario_unsupported,
        scenario_unsupported_relevant=bool(scenario_unsupported_relevant_matches),
        scenario_has_ambiguity=scenario_has_ambiguity,
        scenario_structural_reasons=scenario_structural_reasons,
        question_unsupported=question_unsupported,
        question_unsupported_relevant=bool(question_unsupported_relevant_matches),
        question_has_ambiguity=question_has_ambiguity,
        question_structural_reasons=question_structural_reasons,
        audit_ok=_audit_ok,
        audit_reason=_audit_reason,
        question_matched=question_matched,
        unmatched_question_actionable=bool(unmatched_question_candidate_ids),
        conclusion_is_false_placeholder=conclusion_is_false_placeholder,
    )
    # SAT-frontier scenario near-misses now have their own blocker-local review.
    # Keep the legacy generic refine_scenario fallback only if the richer review
    # could not construct a current candidate set.
    if sat_scenario_near_miss_diagnostics and not scenario_grounding_candidates:
        phase2_refine_diagnostics.setdefault("scenario", []).extend(
            sat_scenario_near_miss_diagnostics
        )
    with RefinementRuntime.emission_guard():
        if _REFINE_BUNDLE_MODE and consume_bundle is not None:
            _store_pending_phase2_refinement(Path(consume_bundle), phase2_refine_diagnostics)
            scenario_grounding_pack: dict[str, Any] | None = None
            if scenario_grounding_candidates:
                try:
                    grounding_path = Path(consume_bundle) / f"{SCENARIO_GROUNDING_PHASE}.json"
                    if _phase_filled(grounding_path):
                        field(
                            "Scenario grounding refine pack",
                            f"filled review retained; {len(scenario_grounding_candidates)} current candidate(s)",
                        )
                        print("  Filled refine_scenario_grounding.json was retained after dry-run.")
                    else:
                        scenario_grounding_pack = write_refine_scenario_grounding_bundle(
                            Path(consume_bundle),
                            scenario_text=scenario_text,
                            candidates=scenario_grounding_candidates,
                            proposal_id=proposal_id,
                        )
                        field(
                            "Scenario grounding refine pack",
                            f"{len(scenario_grounding_candidates)} candidate(s)",
                        )
                        print(f"  Refine-scenario-grounding zip: {scenario_grounding_pack['zip']}")
                        print(
                            "  Fill this explicit-fact review, then rerun --refine-bundle for "
                            "an in-memory premise dry-run. Do not apply it yet."
                        )
                except RefinementStopped:
                    raise
                except Exception as grounding_exc:  # noqa: BLE001
                    warn(
                        "Scenario-grounding refinement pack skipped "
                        f"({type(grounding_exc).__name__}: {grounding_exc})"
                    )
                    scenario_grounding_pack = None

            policy_materiality_pack: dict[str, Any] | None = None
            if policy_materiality_candidates:
                try:
                    materiality_path = Path(consume_bundle) / f"{POLICY_MATERIALITY_PHASE}.json"
                    if _phase_filled(materiality_path):
                        field(
                            "Policy materiality refine pack",
                            f"filled review retained; {len(policy_materiality_candidates)} current candidate(s)",
                        )
                        print("  Filled refine_policy_materiality.json was retained after dry-run.")
                    else:
                        policy_materiality_pack = write_refine_policy_materiality_bundle(
                            Path(consume_bundle),
                            candidates=policy_materiality_candidates,
                            proposal_id=proposal_id,
                        )
                        field(
                            "Policy materiality refine pack",
                            f"{len(policy_materiality_candidates)} candidate(s)",
                        )
                        print(f"  Refine-policy-materiality zip: {policy_materiality_pack['zip']}")
                        print(
                            "  Fill this query-local source materiality review, then rerun "
                            "--refine-bundle for a gate-only dry-run. Do not apply it yet."
                        )
                except RefinementStopped:
                    raise
                except Exception as materiality_exc:  # noqa: BLE001
                    warn(
                        "Policy-materiality refinement pack skipped "
                        f"({type(materiality_exc).__name__}: {materiality_exc})"
                    )
                    policy_materiality_pack = None


            proof_trust_pack: dict[str, Any] | None = None
            if (
                target_fidelity_review_input is None
                and
                proof_trust_review_input is not None
                and policy_materiality_preview is not None
                and policy_materiality_preview.get("gate_released")
                and proof_trust_review_input.get("core_rules")
            ):
                try:
                    trust_path = Path(consume_bundle) / f"{PROOF_TRUST_PHASE}.json"
                    if _phase_filled(trust_path):
                        field(
                            "Proof trust refine pack",
                            f"filled review retained; {len(proof_trust_review_input.get('core_rules') or [])} core rule(s)",
                        )
                        print("  Filled refine_proof_trust.json was retained after dry-run.")
                    else:
                        proof_trust_pack = write_refine_proof_trust_bundle(
                            Path(consume_bundle),
                            review_input=proof_trust_review_input,
                            proposal_id=proposal_id,
                        )
                        field(
                            "Proof trust refine pack",
                            f"1 target + {len(proof_trust_review_input.get('core_rules') or [])} core rule(s)",
                        )
                        print(f"  Refine-proof-trust zip: {proof_trust_pack['zip']}")
                        print(
                            "  Fill this target/core source-faithfulness review, then rerun "
                            "--refine-bundle for the combined materiality + trust dry-run. Do not apply it yet."
                        )
                except RefinementStopped:
                    raise
                except Exception as trust_exc:  # noqa: BLE001
                    warn(
                        "Proof-trust refinement pack skipped "
                        f"({type(trust_exc).__name__}: {trust_exc})"
                    )
                    proof_trust_pack = None

            target_fidelity_pack: dict[str, Any] | None = None
            # Step 24 retires the separate target-fidelity prompt. Target structural
            # cleanliness is checked deterministically upstream; stale Step-23 fills
            # are retired by the normal lifecycle below.
            if (
                _LEGACY_STEP23_TARGET_FIDELITY_RUNTIME
                and target_fidelity_review_input is not None
                and policy_materiality_preview is not None
                and policy_materiality_preview.get("gate_released")
            ):
                try:
                    target_path = Path(consume_bundle) / f"{TARGET_FIDELITY_PHASE}.json"
                    if _phase_filled(target_path):
                        field(
                            "Target fidelity refine pack",
                            "filled review retained; Step-23 target-only review is current",
                        )
                        print("  Filled refine_target_fidelity.json was retained after dry-run.")
                    else:
                        target_fidelity_pack = write_refine_target_fidelity_bundle(
                            Path(consume_bundle),
                            review_input=target_fidelity_review_input,
                            proposal_id=proposal_id,
                        )
                        field("Target fidelity refine pack", "1 target")
                        print(f"  Refine-target-fidelity zip: {target_fidelity_pack['zip']}")
                        print(
                            "  Fill this question-to-target source-fidelity review, then rerun "
                            "--refine-bundle for the Step-23 materiality + provenance + target dry-run. "
                            "Do not apply it yet."
                        )
                except RefinementStopped:
                    raise
                except Exception as target_exc:  # noqa: BLE001
                    warn(
                        "Target-fidelity refinement pack skipped "
                        f"({type(target_exc).__name__}: {target_exc})"
                    )
                    target_fidelity_pack = None

            action_identity_pack: dict[str, Any] | None = None
            if _LEGACY_ACTION_IDENTITY_RUNTIME and identity_review_candidates:
                try:
                    identity_path = Path(consume_bundle) / f"{ACTION_IDENTITY_PHASE}.json"
                    trigger_counts = Counter(row["trigger"] for row in identity_review_candidates)
                    if _phase_filled(identity_path):
                        field(
                            "Action identity refine pack",
                            f"filled review retained; {len(identity_review_candidates)} current candidate(s); "
                            + ", ".join(f"{k}={v}" for k, v in sorted(trigger_counts.items())),
                        )
                        print("  Filled refine_action_identity.json was retained after dry-run.")
                    else:
                        action_identity_pack = write_refine_action_identity_bundle(
                            Path(consume_bundle),
                            candidates=identity_review_candidates,
                            proposal_id=proposal_id,
                        )
                        field(
                            "Action identity refine pack",
                            f"{len(identity_review_candidates)} candidate(s); "
                            + ", ".join(f"{k}={v}" for k, v in sorted(trigger_counts.items())),
                        )
                        print(f"  Refine-action-identity zip: {action_identity_pack['zip']}")
                        print(
                            "  Fill this semantic review, then rerun --refine-bundle for an "
                            "in-memory dry-run. Do not apply it yet."
                        )
                except RefinementStopped:
                    raise
                except Exception as identity_exc:  # noqa: BLE001
                    warn(
                        "Action-identity refinement pack skipped "
                        f"({type(identity_exc).__name__}: {identity_exc})"
                    )
                    action_identity_pack = None
            # Compute the policy-only fallback up front. It is lower priority than
            # solver-localized supported rules, but if a higher-priority stage keeps
            # the atoms unchanged we persist these source units as the next stage.
            unsupported_policy_refine_matches: list[str] = []
            if policy_materiality_candidates:
                # Step 21 owns conclusive query-overlap cases first. Do not also send
                # the same source fragment through generic CAR repair before the
                # materiality review distinguishes unrelated text from a real missing rule.
                unsupported_policy_refine_matches = []
            elif policy_overlap_unresolved_matches:
                unsupported_policy_refine_matches = list(policy_overlap_unresolved_matches)
            elif not question_matched:
                unsupported_policy_refine_matches = unsupported_fragments_relevant_to_unmatched_question(
                    policy_unsupported_fragments, question_text
                )

            # A constrained same-action classification is not safe to canonicalize
            # mechanically: one proposition carries a qualifier/subtype/temporal or
            # other scope restriction. Route it to a policy-local CAR repair before
            # generic SAT/unsupported-policy refinement so the qualifier can be made
            # explicit without broadening the action.
            identity_constraint_targets = identify_action_identity_constraint_refine_targets(
                identity_review_decisions, identity_review_candidates
            )

            # A malformed multi-sink question is a question-local problem.  Do not
            # let the solver result from that weaker/stronger formula spuriously
            # blame CAR; preserve the existing initial JSONs and refine question only.
            from app.refinement.planner import (
                EmissionState, Fallback, Owner, PolicyRoute, RoutingEvidence,
                StopReason, plan_refinement,
            )
            skip_policy_refinement_for_question_shape = multi_sink_question_issue is not None
            terminal = StopReason.UNKNOWN_INFORMATION
            if not question_matched:
                terminal = StopReason.NO_TARGET
            elif _finding_value(result.finding) == "IMPOSSIBLE_PREMISES":
                terminal = StopReason.INCONSISTENT
            elif _finding_value(result.finding) in {"VALID", "INVALID"}:
                primary_verdict, _, _ = _verdict_from_primary_finding(
                    finding_value=_finding_value(result.finding), force_abstain=force_abstain,
                    sink_load_bearing=sink_load_bearing)
                terminal = StopReason.VERIFIED if primary_verdict in {"PASS", "FAIL"} else StopReason.SOURCE_REVIEW
            routing_evidence = RoutingEvidence(
                question_shape_invalid=skip_policy_refinement_for_question_shape,
                identity_targets=bool(identity_constraint_targets),
                fragmentation_targets=bool(fragmentation_abstain and fragment_rule_ids),
                sat_policy_targets=bool(actionable_sat_suspect_ids),
                core_check_enabled=not getattr(args, "no_core_check", False),
                unsupported_policy_targets=bool(unsupported_policy_refine_matches),
                phase2_owners=tuple(Owner(p) for p, ds in phase2_refine_diagnostics.items() if ds),
                terminal_reason=terminal,
            )
            routing_plan = plan_refinement(routing_evidence)
            if routing_plan.primary_policy == PolicyRoute.NONE:
                refine_car_pack = None
            elif routing_plan.primary_policy == PolicyRoute.IDENTITY:
                fc_payload = _read_json_maybe_fenced(Path(consume_bundle) / "formalize_car.json")
                refine_car_pack = write_refine_bundle(
                    Path(consume_bundle),
                    existing_atoms_payload=fc_payload,
                    targets=identity_constraint_targets,
                    proposal_id=proposal_id,
                    policy_text=evidence_text,
                )
                print(
                    f"  Refine bundle: {len(identity_constraint_targets)} constrained "
                    "same-action target(s) require qualifier-preserving CAR repair"
                )
                for target in identity_constraint_targets:
                    print(f"    - {target.get('rule_id')}: {target.get('reason')}")
                print(f"  Refine zip:      {refine_car_pack['zip']}")
                print("  Fill:            refine_car.json (then --apply-refine-car)")
            elif routing_plan.primary_policy == PolicyRoute.FRAGMENTATION:
                frag_targets = identify_fragmentation_refine_targets(
                    fragment_rule_ids, fragmentation_reasons
                )
                fc_payload = _read_json_maybe_fenced(Path(consume_bundle) / "formalize_car.json")
                refine_car_pack = write_refine_bundle(
                    Path(consume_bundle),
                    existing_atoms_payload=fc_payload,
                    targets=frag_targets,
                    proposal_id=proposal_id,
                    policy_text=evidence_text,
                )
                print(
                    f"  Refine bundle: {len(frag_targets)} load-bearing fragmentation "
                    "target(s) flagged"
                )
                for target in frag_targets:
                    print(f"    - {target.get('rule_id')}: {target.get('reason')}")
                print(f"  Refine zip:      {refine_car_pack['zip']}")
                print("  Fill:            refine_car.json (then --apply-refine-car)")
            else:
                refine_car_pack = maybe_write_refine_bundle(
                    consume_bundle,
                    proposal_id=proposal_id,
                    suspect_rule_ids=actionable_sat_suspect_ids,
                    suspect_rule_reasons=actionable_sat_suspect_reasons,
                    policy_text=evidence_text,
                )
            solver_refine_car_pack = refine_car_pack
            core_check_pack: dict[str, Any] | None = None
            if routing_plan.allow_core_check:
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
                        refine_car_written=refine_car_pack is not None,
                        source_candidates=outcome_candidates,
                        audit_all=bool(
                            getattr(args, "core_check_all", False)
                            or (policy_materiality_preview is not None
                                and policy_materiality_preview.get("gate_released"))
                        ),
                    )
                except RefinementStopped:
                    raise
                except Exception as core_exc:  # noqa: BLE001
                    warn(f"Core check skipped ({type(core_exc).__name__}: {core_exc})")

            # Third policy-local stage: retained unsupported source that is strongly
            # relevant to the unresolved query. A SAT-suspect refine_car or UNSAT
            # core audit gets first look; when one exists, preserve this target in
            # the manifest so a later refinement round can advance here if that higher-priority
            # review keeps the atoms unchanged. Otherwise emit it immediately.
            routing_plan = plan_refinement(routing_evidence, EmissionState(
                car_written=solver_refine_car_pack is not None, core_written=core_check_pack is not None,
            ))
            if routing_plan.policy_fallback != Fallback.NONE:
                if routing_plan.policy_fallback == Fallback.DEFER:
                    _store_pending_policy_refinement(
                        Path(consume_bundle), unsupported_policy_refine_matches
                    )
                    print(
                        "  Pending policy fallback: query-relevant unsupported source "
                        "is queued behind the solver-localized policy stage."
                    )
                else:
                    refine_car_pack = maybe_write_refine_bundle(
                        consume_bundle,
                        proposal_id=proposal_id,
                        unsupported_fragment_texts=unsupported_policy_refine_matches,
                        policy_text=evidence_text,
                    )
                    _clear_pending_policy_refinement(Path(consume_bundle))
                    if refine_car_pack is not None:
                        print(
                            "  Refine policy fallback: retained unsupported policy text "
                            "was selected before any phase-local translator refinement."
                        )
            else:
                _clear_pending_policy_refinement(Path(consume_bundle))

            phase2_packs: dict[str, dict[str, Any]] = {}
            # Policy evidence has priority. Only when the verifier cannot localize
            # any policy rule do we directly revisit the translation phase(s) that
            # already reported a concrete problem. A known multi-sink question-shape
            # error is different: its solver formula is itself untrustworthy, so only
            # refine_question is actionable even if the scenario has other diagnostics.
            routing_plan = plan_refinement(routing_evidence, EmissionState(
                car_written=refine_car_pack is not None, core_written=core_check_pack is not None,
            ))
            phase2_diagnostics_to_emit = {
                owner.value: phase2_refine_diagnostics[owner.value]
                for owner in routing_plan.phase2_owners
            }
            if phase2_diagnostics_to_emit:
                for phase, diagnostics in phase2_diagnostics_to_emit.items():
                    try:
                        pack = write_direct_phase2_refine_bundle(
                            Path(consume_bundle), phase=phase, diagnostics=diagnostics,
                            proposal_id=proposal_id,
                        )
                    except RefinementStopped:
                        raise
                    except Exception as phase_exc:  # noqa: BLE001
                        warn(
                            f"Direct refine_{phase} pack skipped "
                            f"({type(phase_exc).__name__}: {phase_exc})"
                        )
                        continue
                    phase2_packs[phase] = pack
                    print(
                        f"  Refine-{phase}: no policy rule target from Phase 3; "
                        f"writing a phase-local refinement pack ({len(diagnostics)} diagnostic(s))"
                    )
                    print(f"  Refine-{phase} zip:  {pack['zip']}")
                    print(f"  Fill:               refine_{phase}.json (then --apply-refine-all)")
                if phase2_packs:
                    _clear_pending_phase2_refinement(Path(consume_bundle))

            written = {
                phase
                for phase, pack in (
                    ("refine_car", refine_car_pack),
                    (CORE_CHECK_PHASE, core_check_pack),
                    (ACTION_IDENTITY_PHASE, action_identity_pack),
                    (SCENARIO_GROUNDING_PHASE, scenario_grounding_pack),
                    (POLICY_MATERIALITY_PHASE, policy_materiality_pack),
                    (PROOF_TRUST_PHASE, proof_trust_pack),
                    (TARGET_FIDELITY_PHASE, target_fidelity_pack),
                    ("refine_scenario", phase2_packs.get("scenario")),
                    ("refine_question", phase2_packs.get("question")),
                )
                if pack is not None
            }
            if identity_review_current:
                # A successfully validated dry-run review is still the current
                # generation. Keep it available for repeat diagnostics / later
                # application instead of retiring it as an unwritten stale fill.
                written.add(ACTION_IDENTITY_PHASE)
            if scenario_grounding_review_current:
                written.add(SCENARIO_GROUNDING_PHASE)
            if policy_materiality_review_current:
                written.add(POLICY_MATERIALITY_PHASE)
            if proof_trust_review_current:
                written.add(PROOF_TRUST_PHASE)
            if target_fidelity_review_current:
                written.add(TARGET_FIDELITY_PHASE)
            if not written:
                print(
                    "  Refinement routing: no actionable policy/materiality/proof-trust/action-identity/scenario-grounding/scenario/question evidence; "
                    "emitting no refinement pack."
                )
            _retire_unwritten_refine_fills(Path(consume_bundle), written)
    if _ACTIVE_REFINEMENT_RUNTIME is not None and _REFINE_BUNDLE_MODE:
        if "routing_plan" in locals() and routing_plan.terminal_reason is not None:
            _ACTIVE_REFINEMENT_RUNTIME.terminal(routing_plan.terminal_reason.value)
    if strict_translation_reasons:
        warn(
            "Strict benchmark gate: " + ", ".join(strict_translation_reasons) +
            "; abstaining rather than treating an incomplete translation as proof."
        )

    verdict_str, verdict_color, verdict_word = _verdict_from_primary_finding(
        finding_value=_finding_value(result.finding),
        force_abstain=force_abstain,
        sink_load_bearing=sink_load_bearing,
    )

    print(_c(f"  {verdict_str}  verdict: {verdict_word}  —  item {args.item}", verdict_color))
    if verdict_str in ("PASS", "FAIL"):
        print(f"  Assumptions: {assumption_line}")

    if ground_truth:
        scored = _score_against_ground_truth(verdict_str, ground_truth)
        print(f"  Ground truth: {ground_truth}", end="   →   ")
        if scored:
            label, color = scored
            print(_c(label, color))
        else:
            prediction = {"PASS": "yes", "FAIL": "no", "DEFERRED": "abstain"}.get(
                verdict_str, verdict_str.lower()
            )
            print(
                f"non-binary gold; prediction={prediction!r} is compared as "
                f"{_evaluation_code(verdict_str, ground_truth)}"
            )
            if verdict_str in ("PASS", "FAIL"):
                try:
                    hint = _wh_value_plausibility_hint(ground_truth, outcome_candidates)
                except Exception:  # pragma: no cover - triage hint, not load-bearing
                    hint = None
                if hint:
                    print(_c(f"  ⚠ committed boolean answer on value question — {hint}", "33"))
        field("Score", _evaluation_code(verdict_str, ground_truth))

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
                "score_code": _evaluation_code(verdict_str, ground_truth),
                "confusion_matrix": _confusion_matrix_code(verdict_str, ground_truth),
                **_car_contract_metadata(),
                "policy_semantic_hash": policy_hash,
                "llm_call_count": len(_LLM_CALL_TIMINGS),
                "llm_time_seconds": round(sum(_LLM_CALL_TIMINGS), 3),
                **_CAR_EXTRACTION_STATS,
                "policy_unsupported_fragment_count": len(policy_unsupported_fragments),
                "policy_unsupported_query_overlap_count": len(policy_unsupported_query_matches),
                **_RUN_LEAK_META,
                **({"gate_config": _gate_config_meta} if _gate_config_meta else {}),
            },
        )
        store.log_run(
            {
                "item_id": args.item,
                "run_id": artifact_dir.name,
                "policy_semantic_hash": policy_hash,
                "finding": result.finding.value,
                "logical_finding": result.finding.value,
                "target_status": target_resolution.status.value,
            "robustness_diagnostics": robustness_diagnostics,
                "translation_status": "incomplete" if force_abstain else "accepted",
                "verdict": verdict_str,
                "gold": ground_truth,
                "score_code": _evaluation_code(verdict_str, ground_truth),
                "confusion_matrix": _confusion_matrix_code(verdict_str, ground_truth),
                "formalize_mode": args.formalize_mode,
                "model": model_label,
                **_car_contract_metadata(),
                "report_path": str(report_path),
                "trace_dir": str(artifact_dir),
                "llm_call_count": len(_LLM_CALL_TIMINGS),
                "llm_time_seconds": round(sum(_LLM_CALL_TIMINGS), 3),
                "llm_slowest_call_seconds": round(max(_LLM_CALL_TIMINGS), 3) if _LLM_CALL_TIMINGS else 0.0,
                "llm_prompt_tokens": sum(int(s["prompt_tokens"]) for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else 0,
                "llm_completion_tokens": sum(int(s["completion_tokens"]) for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else 0,
                "llm_total_tokens": sum(int(s["total_tokens"]) for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else 0,
                "llm_token_stats_estimated": any(s.get("estimated") for s in _LLM_TOKEN_STATS) if _LLM_TOKEN_STATS else False,
                **_CAR_EXTRACTION_STATS,
                "policy_unsupported_fragment_count": len(policy_unsupported_fragments),
                "policy_unsupported_query_overlap_count": len(policy_unsupported_query_matches),
                **_RUN_LEAK_META,
                **({"gate_config": _gate_config_meta} if _gate_config_meta else {}),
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



def _negative_obligation_refs(expr: Any, negative: bool = False) -> set[str]:
    """Find obligation atoms in negative Boolean polarity, including implications."""
    op = getattr(getattr(expr, "op", None), "value", None)
    if op == "ref":
        sid = str(expr.symbol_id)
        return {sid} if negative and sid.lower().startswith("must_") and not _sid_is_must_not(sid) else set()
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
        if _permission_framed(question_text):
            if _negative_obligation_refs(conclusion):
                return False, "negative obligation cannot express permission or refusal"
            bans = _ban_symbol_ids(conclusion)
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
        # question stage now uses a structurally narrowed source-backed candidate
        # set plus an independent semantic-link audit; the sealed helper remains available for external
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
    except (ValueError, RuntimeError) as exc:
        print(f"error: refinement/application: {exc}", file=sys.stderr)
        sys.exit(2)
    except BenchmarkLeakError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
