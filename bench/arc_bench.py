"""
bench/arc_bench.py
==================
ConditionalQA × PolicyProof — single-item terminal experiment runner.

Pipeline (no server, no database):
  1. Load one QA item from ConditionalQA dev/train split.
  2. Fetch the source document; build a NormalizedDocument from its text.
  3. FORMALIZE — call the LLM once to produce a typed PolicyModule
     (auto-accepted: schema errors are printed but do not stop the run).
  4. TRANSLATE — call the LLM once to translate the QA text into typed Claims.
  5. VERIFY    — run the Z3 solver against each claim; print finding + evidence.
  6. Print a one-line summary.

Configuration
-------------
All LLM settings are read from the repo root .env file (the same file used
by the web app — see .env.example, Option B). This script requires
POLICYPROOF_LLM_PROVIDER=ollama; it does not call out to a paid API. Two CLI
flags act as overrides on top of whatever .env contains:

  --model NAME        sets OLLAMA_MODEL  (e.g. llama3.1:latest)
  --llm-timeout N     sets OPENAI_TIMEOUT_SECONDS  (seconds, int; shared
                      with the openai provider, so the name is unchanged)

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
      --model llama3.1:latest --llm-timeout 300

  # Train split:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item train-10 \\
      --split train

  # Different answer branch for a multi-answer item:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-88 \\
      --answer-index 1

Install:
  cd policyproof && pip install -e ".[llm]"
  ollama serve                    # in a separate terminal
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import textwrap
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from app.llm.config import LLMSettings

# ── path bootstrap ────────────────────────────────────────────────────────────
_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

# ── constants ─────────────────────────────────────────────────────────────────
SEPARATOR = "─" * 72
DEFAULT_BASE = "./ConditionalQA-master/v1_0"
MAX_CHARS_DEFAULT = 10_000
INDENT = "  "
DEFAULT_TRACE_DIR = "./bench/traces"

# Models known to handle the DSL's nested schema reliably.
# Both 8B general-purpose models (llama3.1, mistral) and all coder variants
# fail on the TranslationEnvelope because they:
#   - produce camelCase field names (proposalId) instead of snake_case (proposal_id)
#   - invent operators like 'len', 'list', 'iff-then' not in ExprOp
#   - emit raw bool/int literals where typed Expr objects are required
RECOMMENDED_MODELS = ["qwen2.5:14b", "qwen2.5:32b"]
WEAK_MODEL_PATTERNS = ["coder"]
WEAK_SIZE_THRESHOLD_B = 10  # models smaller than ~10B are unreliable on this schema

# ── bench-local system prompt ─────────────────────────────────────────────────
# This replaces the terse 5-line POLICY_UNIT_PROMPT from services.py.
# It explicitly shows every valid Expr op and two concrete examples so that
# models which lack schema-following instincts can still pattern-match correctly.
#
# IMPORTANT: this prompt is used for a RAW API call (no output_schema injection).
# The provider's _chat_generate() appends a full 8,000-char Pydantic JSON schema
# to the user payload as "output_schema", which contradicts this human-readable
# prompt and confuses local models. We bypass that entirely — see _raw_formalize().
BENCH_POLICY_UNIT_PROMPT = """\
You translate policy text into a PolicyUnitEnvelope JSON object.

TOP-LEVEL STRUCTURE — return exactly this shape (copy proposal_id, proposer_id,
document_id, span_ids verbatim from the input; fill declarations and rules):

{
  "schema_version": "0.2",
  "proposal_id":   "<copy from input>",
  "proposer_id":   "<copy from input>",
  "document_id":   "<copy from input>",
  "span_ids":      ["<copy from input>"],
  "declarations":  [ ... ],
  "rules":         [ ... ],
  "ambiguities":   [],
  "unsupported_fragments": []
}

DECLARATIONS — one object per boolean variable or enum you need:
  {"symbol_id": "has_consent",  "name": "Has consent",  "sort": {"kind": "Bool"}, "description": "..."}
  {"symbol_id": "age_class",    "name": "Age class",    "sort": {"kind": "Enum", "enum_id": "AgeClass"}, "description": "..."}

CRITICAL — use snake_case for ALL field names, never camelCase:
  ✓  proposal_id  rule_id  span_id  symbol_id  bool_value  enum_id  enum_member
  ✗  proposalId   ruleId   spanId   symbolId   boolValue   enumId   enumMember

EXPR NODES — every value in rules.guard and rules.assertion must be an Expr
object with an "op" field.  Never place raw JSON values (true, false, 0, 42)
directly in rule fields — wrap them in an Expr instead.

Each Expr uses exactly the fields shown for its op and no others:

  {"op": "ref",     "symbol_id": "<id>"}
  {"op": "bool",    "bool_value": true}
  {"op": "bool",    "bool_value": false}
  {"op": "int",     "int_value": 42}
  {"op": "real",    "real_value": {"numerator": 3, "denominator": 4}}
  {"op": "enum",    "enum_id": "<eid>", "enum_member": "<member>"}
  {"op": "not",     "arg": <Expr>}
  {"op": "and",     "args": [<Expr>, <Expr>, ...]}
  {"op": "or",      "args": [<Expr>, <Expr>, ...]}
  {"op": "implies", "antecedent": <Expr>, "consequent": <Expr>}
  {"op": "eq",      "left": <Expr>, "right": <Expr>}
  {"op": "ne",      "left": <Expr>, "right": <Expr>}
  {"op": "lt",      "left": <Expr>, "right": <Expr>}
  {"op": "le",      "left": <Expr>, "right": <Expr>}
  {"op": "gt",      "left": <Expr>, "right": <Expr>}
  {"op": "ge",      "left": <Expr>, "right": <Expr>}
  {"op": "add",     "args": [<Expr>, <Expr>, ...]}
  {"op": "sub",     "left": <Expr>, "right": <Expr>}
  {"op": "mul",     "args": [<Expr>, <Expr>, ...]}
  {"op": "div",     "left": <Expr>, "right": <Expr>}

FORBIDDEN (do not use): len, list, in, iff-then, if-true, if, contains, all, any, exists

EXAMPLE — rule "IF consent_given OR court_approved THEN can_change_surname":
{
  "rule_id": "r-001",
  "name": "Surname change authorisation",
  "guard": {"op": "bool", "bool_value": true},
  "assertion": {
    "op": "implies",
    "antecedent": {
      "op": "or",
      "args": [
        {"op": "ref", "symbol_id": "consent_given"},
        {"op": "ref", "symbol_id": "court_approved"}
      ]
    },
    "consequent": {"op": "ref", "symbol_id": "can_change_surname"}
  },
  "provenance": [{"span_id": "<span_id>", "start": 0, "end": 100}]
}

EXAMPLE — rule "IF age >= 18 THEN is_adult":
{
  "rule_id": "r-002",
  "name": "Adult age requirement",
  "guard": {"op": "bool", "bool_value": true},
  "assertion": {
    "op": "implies",
    "antecedent": {
      "op": "ge",
      "left": {"op": "ref", "symbol_id": "age"},
      "right": {"op": "int", "int_value": 18}
    },
    "consequent": {"op": "ref", "symbol_id": "is_adult"}
  },
  "provenance": [{"span_id": "<span_id>", "start": 0, "end": 50}]
}

unsupported_fragments items use this shape — "text" not "fragment":
  {"text": "<verbatim text that could not be expressed>", "reason": "<why>"}

If you cannot express something in this schema, put it in unsupported_fragments.
Return ONLY the JSON object — no prose, no markdown fences.\
"""

# ── bench-local translation prompt ───────────────────────────────────────────
# Replaces CLAIM_TRANSLATOR_PROMPT for the raw bypass call.
# Shows the model exactly which fields to echo back and how to structure claims.
BENCH_PREMISE_PROMPT = """\
You translate a natural-language scenario into a single Expr JSON object
representing the facts it establishes — the PREMISE side of an entailment
check. You are not asked what the scenario proves; a separate, already-
determined "outcome_symbol" in the input names what is being checked. Do
not reference outcome_symbol's value (true or false) anywhere in your
output — it is given only so you know which topic is relevant.

TOP-LEVEL STRUCTURE — return exactly this shape (copy translator_id,
policy_model_id, policy_semantic_hash verbatim from the input):

{
  "schema_version": "0.2",
  "translator_id":        "<copy from input>",
  "policy_model_id":      "<copy from input>",
  "policy_semantic_hash": "<copy from input>",
  "premise":               <Expr>,
  "ambiguities":           [],
  "unsupported_fragments": []
}

PREMISE — a single Expr using only symbols from policy_vocabulary in the
input (use their exact symbol_id values). It should assert whatever the
scenario states about those symbols, and nothing else — do not guess at
facts the scenario does not mention. Use {"op": "bool", "bool_value": true}
if the scenario establishes none of the vocabulary's symbols.

EXPR NODES:

  {"op": "ref",     "symbol_id": "<id from policy_vocabulary>"}
  {"op": "bool",    "bool_value": true}
  {"op": "bool",    "bool_value": false}
  {"op": "not",     "arg": <Expr>}
  {"op": "and",     "args": [<Expr>, <Expr>, ...]}
  {"op": "or",      "args": [<Expr>, <Expr>, ...]}
  {"op": "eq",      "left": <Expr>, "right": <Expr>}

CRITICAL — use snake_case for ALL field names, never camelCase.
Use only symbol_ids that appear in policy_vocabulary.symbols. Never use
outcome_symbol's name inside the premise itself — it is the thing being
checked, not a fact to assert.
If part of the scenario cannot be expressed in the policy vocabulary, put
it in unsupported_fragments — do NOT invent new symbol IDs.

unsupported_fragments items use this shape — "text" not "fragment":
  {"text": "<verbatim text>", "reason": "<why it cannot be expressed>"}

Return ONLY the JSON object — no prose, no markdown fences.\
"""


# ── .env loader ───────────────────────────────────────────────────────────────

def _load_env_file(path: Path) -> None:
    """Parse a .env file and populate os.environ.

    Rules:
    - Blank lines and lines starting with # are skipped.
    - Existing environment variables are NEVER overwritten (actual env wins).
    - Values may be optionally quoted with ' or "; quotes are stripped.
    - Inline comments (# after value) are not stripped — keep values clean.
    """
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, val = stripped.partition("=")
            key = key.strip()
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
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def doc_plain_text(contents: list[str]) -> str:
    return "\n".join(strip_html(c) for c in contents if strip_html(c))


# ── ConditionalQA loading ─────────────────────────────────────────────────────

def load_split(base: str, split: str) -> list[dict[str, Any]]:
    path = Path(base) / f"{split}.json"
    if not path.exists():
        sys.exit(f"ERROR: file not found: {path}")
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
        sys.exit(f"ERROR: no item with id '{item_id}'")
    return matches[0]


# ── CLI overrides ─────────────────────────────────────────────────────────────

def apply_cli_overrides(args: argparse.Namespace) -> None:
    if args.model is not None:
        os.environ["OLLAMA_MODEL"] = args.model
    if args.llm_timeout is not None:
        os.environ["OPENAI_TIMEOUT_SECONDS"] = str(args.llm_timeout)


# ── provider helpers ──────────────────────────────────────────────────────────

def _provider_display_name(settings: LLMSettings) -> str:
    if settings.provider == "ollama":
        return "Ollama (openai-compat)"
    if settings.base_url:
        return f"openai-compat ({settings.base_url})"
    return "openai"


def print_config(settings: LLMSettings) -> None:
    print()
    field("LLM provider", _provider_display_name(settings))
    field("Model", settings.model)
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
) -> str:
    """Make a raw chat completions call and return the response content string.

    Prints the request and response to the terminal (mirrors _TraceRecorder)
    and saves them to run_dir when provided.
    """
    call_counter[0] += 1
    n = call_counter[0]
    user_json = json.dumps(user_payload, ensure_ascii=False)

    # ── print request ──────────────────────────────────────────────────────
    subheader(f"LLM request #{n} — {trace_label} (raw, no output_schema)")
    field("Model", model)
    field("System prompt", f"{len(system_prompt)} chars")
    field("User payload", f"{len(user_json)} chars")
    print()
    print("  ── system prompt (exact) ──")
    wrap_print(system_prompt, width=76)
    print()
    print("  ── user payload (exact) ──")
    for line in user_json.splitlines():
        print(f"  {line}")

    if run_dir is not None:
        (run_dir / f"{n:02d}-{trace_label}-request.json").write_text(
            json.dumps({"call": n, "phase": trace_label, "model": model,
                        "system_prompt": system_prompt, "user_payload": user_payload},
                       indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # ── call ───────────────────────────────────────────────────────────────
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": user_json},
        ],
        response_format={"type": "json_object"},
        timeout=timeout,
    )
    content: str = response.choices[0].message.content or ""

    # ── print response ─────────────────────────────────────────────────────
    print()
    print(f"  ── raw response #{n} — {trace_label} (exact, before parsing) ──")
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
                        "response_id": getattr(response, "id", None),
                        "raw_content": content},
                       indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    return content


def _normalize_raw(raw: dict[str, Any], fallback_text: str = "") -> dict[str, Any]:
    """Patch known model quirks in-place before Pydantic validation.

    - unsupported_fragments: model sometimes uses "fragment" instead of "text"
    - claims: model sometimes omits the required "source_text" field
    """
    for uf in raw.get("unsupported_fragments", []):
        if "fragment" in uf and "text" not in uf:
            uf["text"] = uf.pop("fragment")
    for claim in raw.get("claims", []):
        if "source_text" not in claim or not claim["source_text"]:
            claim["source_text"] = fallback_text
    return raw


# ── outcome-symbol inference (structural, no LLM) ───────────────────────────────
#
# A rule's guard/exceptions/antecedent are inputs; its consequent is an output.
# Because these are distinct, typed fields on the Expr AST — not just positions
# in a free-form logic string — the "thing this policy governs" can be found by
# graph analysis alone: collect every symbol ever used as an output, drop any
# that are *also* used as an input somewhere, and what's left are sinks.

def _collect_symbol_ids(expr: Any) -> set[str]:
    """Recursively collect every symbol_id referenced anywhere in an Expr tree."""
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


def infer_outcome_symbols(module: Any) -> list[str]:
    """Find candidate outcome symbols: sinks in the rule dependency graph.

    A symbol is a sink if it is ever used as a rule's consequent (output) and
    never used as a guard, exception, or antecedent (input) anywhere in the
    module. No LLM call — pure structural analysis over the typed AST.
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
        system_prompt=BENCH_POLICY_UNIT_PROMPT,
        user_payload=user_payload,
        timeout=timeout,
        trace_label="formalize",
        run_dir=run_dir,
        call_counter=call_counter,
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


def _raw_translate(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    scenario_text: str,
    module: Any,
    outcome_symbol: str,
    translator_id: str,
    run_dir: Path | None,
    call_counter: list[int],
) -> Any:
    """Call LLM directly (no output_schema) for Phase 2 and parse the result.

    Returns an object with a validated `.premise: Expr` plus diagnostic
    `.ambiguities` / `.unsupported_fragments` lists. The model is told
    outcome_symbol as read-only context (so it knows which vocabulary is
    relevant) but is never asked to produce a conclusion — the script
    supplies that itself from Phase 1's structural outcome inference.
    """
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
        ambiguities: list[dict[str, Any]] = Field(default_factory=list)
        unsupported_fragments: list[dict[str, Any]] = Field(default_factory=list)

    user_payload = {
        "translator_id":        translator_id,
        "policy_model_id":      module.module_id,
        "policy_semantic_hash": module_semantic_hash(module),
        "scenario":              scenario_text,
        "outcome_symbol":        outcome_symbol,
        "policy_vocabulary":     policy_vocabulary(module),
    }

    content = _raw_call(
        raw_client,
        model=model,
        system_prompt=BENCH_PREMISE_PROMPT,
        user_payload=user_payload,
        timeout=timeout,
        trace_label="translate",
        run_dir=run_dir,
        call_counter=call_counter,
    )

    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        err(f"Translation response is not valid JSON: {exc}")
        raise

    for uf in raw_dict.get("unsupported_fragments", []):
        if "fragment" in uf and "text" not in uf:
            uf["text"] = uf.pop("fragment")
    content = json.dumps(raw_dict, ensure_ascii=False)

    try:
        return _BenchPremiseEnvelope.model_validate_json(content)
    except ValidationError as exc:
        err("Translation response failed schema validation:")
        for e in exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        raise


# ── env checks ────────────────────────────────────────────────────────────────

def _check_env() -> None:
    provider = os.environ.get("POLICYPROOF_LLM_PROVIDER", "disabled")
    if provider != "ollama":
        print()
        if provider == "disabled":
            err("POLICYPROOF_LLM_PROVIDER is 'disabled' or not set.")
        else:
            err(f"POLICYPROOF_LLM_PROVIDER is '{provider}'; this script requires 'ollama'.")
        print("  Add the following to your repo root .env (see .env.example, Option B):\n")
        print("    POLICYPROOF_LLM_PROVIDER=ollama")
        print("    OLLAMA_MODEL=llama3.1:latest")
        print("    OLLAMA_BASE_URL=http://localhost:11434/v1")
        print("    OPENAI_API_MODE=chat_completions")
        print("    OPENAI_TIMEOUT_SECONDS=180")
        print("    OPENAI_MAX_ATTEMPTS=1")
        print("    POLICYPROOF_LLM_CACHE_ENABLED=false\n")
        sys.exit(1)


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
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
    parser.add_argument("--answer-index", type=int, default=0,
                        help="Which answer branch to use for multi-answer items (default: 0)")
    parser.add_argument("--max-chars", type=int, default=MAX_CHARS_DEFAULT,
                        help="Max characters of source document sent to LLM")
    parser.add_argument("--solver-timeout-ms", type=int, default=3_000,
                        help="Z3 solver timeout per claim in milliseconds")
    parser.add_argument("--model", default=None,
                        help="Override OLLAMA_MODEL from .env")
    parser.add_argument("--llm-timeout", type=int, default=None,
                        help="Override OPENAI_TIMEOUT_SECONDS from .env (seconds)")
    parser.add_argument("--trace-dir", default=DEFAULT_TRACE_DIR,
                        help=f"Directory for trace files (default: {DEFAULT_TRACE_DIR})")
    parser.add_argument("--no-trace", action="store_true",
                        help="Disable file tracing (terminal output still shown)")
    args = parser.parse_args()

    apply_cli_overrides(args)
    _check_env()

    # ── lazy imports ───────────────────────────────────────────────────────────
    try:
        from app.documents.normalization import normalize_document
        from app.dsl.ast import Claim, Expr, ExprOp, SymbolDecl
        from app.dsl.renderer import render_expr, render_rule
        from app.llm.config import LLMConfigurationError, LLMSettings
        from app.llm.ollama_provider import create_ollama_provider
        from app.policy_builder.intake import DiagnosticSeverity, diagnose_policy_unit
        from app.verifier.models import Finding
        from app.verifier.verification import verify_claim
    except ImportError as exc:
        sys.exit(
            f"ERROR: cannot import app modules: {exc}\n"
            "Make sure you ran: pip install -e '.[llm]' from the repo root."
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

    if item.get("not_answerable"):
        print()
        print("  ANSWER    : [not answerable from source text]")
    elif answers:
        ans_text, conditions = answers[min(args.answer_index, len(answers) - 1)]
        print()
        print(f"  ANSWER   : {ans_text}")
        if conditions:
            print()
            print("  CONDITIONS")
            for cond in conditions:
                wrap_print(strip_html(cond), indent="    IF: ")

    if evidences:
        print()
        print("  EVIDENCE SPANS")
        for ev in evidences:
            wrap_print(strip_html(ev), indent="  • ")

    # ── build provider ─────────────────────────────────────────────────────────
    try:
        settings = LLMSettings.from_env()
        provider = create_ollama_provider(settings)
    except (LLMConfigurationError, ValueError) as exc:
        print()
        err(f"LLM configuration error: {exc}")
        sys.exit(1)

    print_config(settings)
    _warn_if_weak_model(settings.model)

    run_dir: Path | None = None
    if not args.no_trace:
        stamp   = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        run_dir = Path(args.trace_dir) / f"{stamp}_{args.item}"
        run_dir.mkdir(parents=True, exist_ok=True)
        field("Trace dir", str(run_dir))

    # Shared state for call numbering across phases
    call_counter: list[int] = [0]

    # Extract the raw SDK client for our bypass calls
    raw_client = _extract_raw_client(provider)

    # ── PHASE 1 — Formalize evidence spans → PolicyModule ─────────────────────
    header("PHASE 1 — Formalize evidence spans → PolicyModule")

    # Use evidence spans from the item — they are the annotator-identified
    # relevant excerpts, not the full document.  Fall back to the full doc
    # only when evidences is empty.
    if evidences:
        evidence_text = "\n".join(strip_html(ev) for ev in evidences)[: args.max_chars]
        source_label  = "evidence spans from item"
    else:
        raw_contents  = doc_meta.get("contents", [])
        evidence_text = doc_plain_text(raw_contents)[: args.max_chars]
        source_label  = "full source document (no evidence spans)"

    if not evidence_text.strip():
        err("Evidence text is empty — cannot formalize.")
        sys.exit(1)

    # Build a NormalizedDocument from the evidence text so diagnose_policy_unit
    # has a span map to validate against.
    norm_doc   = normalize_document(evidence_text, source_name=item["url"])
    bench_span = norm_doc.spans[0]         # single span for the evidence block
    span_id    = bench_span.span_id

    print()
    field("Source", source_label)
    field("Chars",  str(len(evidence_text)))
    print()
    print("  Sending evidence text to LLM …")

    try:
        envelope = _raw_formalize(
            raw_client=raw_client,
            model=settings.model,
            timeout=settings.timeout_seconds,
            evidence_text=evidence_text,
            proposal_id=str(uuid.uuid4()),
            document_id=norm_doc.document_id,
            span_id=span_id,
            run_dir=run_dir,
            call_counter=call_counter,
        )
    except Exception as exc:
        err(f"Formalization failed: {exc}")
        sys.exit(1)

    # Validate through diagnose_policy_unit
    raw_unit_json = envelope.model_dump_json()
    envelope_out, diagnostics, provisional_module = diagnose_policy_unit(
        raw_unit_json, norm_doc
    )

    errors   = [d for d in diagnostics if d.severity == DiagnosticSeverity.ERROR]
    warnings = [d for d in diagnostics if d.severity == DiagnosticSeverity.WARNING]

    for d in errors:
        err(f"[{d.code}] {d.message}")
    for d in warnings:
        warn(f"[{d.code}] {d.message}")

    if provisional_module is None:
        err("Formalization produced no valid module — cannot continue.")
        sys.exit(1)

    module = provisional_module
    ok(f"PolicyModule: {len(module.declarations)} declaration(s), "
       f"{len(module.rules)} rule(s), {len(diagnostics)} diagnostic(s)")

    if module.declarations:
        subheader("Declarations")
        for decl in module.declarations:
            if isinstance(decl, SymbolDecl):
                sort_label = decl.sort.kind.value
                if decl.sort.enum_id:
                    sort_label += f"({decl.sort.enum_id})"
                print(f"  {decl.name:<30} : {sort_label:<10}  {decl.description or ''}")

    if module.rules:
        subheader("Rules (structured English)")
        name_map = {
            d.symbol_id: d.name
            for d in module.declarations
            if isinstance(d, SymbolDecl)
        }
        for rule in module.rules:
            print(f"  [{rule.rule_id}] {render_rule(rule, name_map)}")

    # Outcome symbol: found by graph analysis, no LLM call, no question needed.
    outcome_candidates = infer_outcome_symbols(module)
    if not outcome_candidates:
        err("No outcome symbol found — no declared symbol is a pure sink "
            "(used as a rule consequent but never as a guard/antecedent).")
        print("  This usually means Phase 1 did not name the action the "
              "conditions govern. Aborting.")
        sys.exit(1)
    outcome_symbol = outcome_candidates[0]
    if len(outcome_candidates) > 1:
        warn(f"Multiple outcome candidates found: {', '.join(outcome_candidates)}")
        warn(f"Using the first by declaration order: {outcome_symbol}")
    print()
    field("Outcome symbol", outcome_symbol)

    # ── PHASE 2 — Translate scenario → Premise facts ─────────────────────────
    header("PHASE 2 — Translate scenario → Premise facts")

    # Scenario text ONLY. No question (it would bias the translator toward a
    # conclusion). No answer (it would trivially reveal the verdict). The
    # outcome symbol from Phase 1 is passed as read-only context, not a fact.
    scenario_text = item["scenario"]

    print()
    print("  Text sent to LLM:")
    wrap_print(f"Scenario: {scenario_text}")
    print()
    print("  Translating …")

    translator_id = "arc_bench_t0"

    try:
        premise_result = _raw_translate(
            raw_client=raw_client,
            model=settings.model,
            timeout=settings.timeout_seconds,
            scenario_text=scenario_text,
            module=module,
            outcome_symbol=outcome_symbol,
            translator_id=translator_id,
            run_dir=run_dir,
            call_counter=call_counter,
        )
    except Exception as exc:
        err(f"Translation failed: {exc}")
        sys.exit(1)

    for amb in premise_result.ambiguities:
        warn(f"Ambiguity: {amb}")
    for uf in premise_result.unsupported_fragments:
        warn(f"Unsupported: {uf.get('text', uf)} — {uf.get('reason', '')}")

    # The script — not the model — supplies the conclusion, using the
    # structurally-derived outcome symbol from Phase 1.
    claim = Claim(
        claim_id="c-001",
        premise=premise_result.premise,
        conclusion=Expr(op=ExprOp.REF, symbol_id=outcome_symbol),
        source_text=scenario_text,
    )
    claims = [claim]

    ok("1 claim produced")
    name_map = {
        d.symbol_id: d.name
        for d in module.declarations
        if isinstance(d, SymbolDecl)
    }
    print()
    field("  Claim",      claim.claim_id)
    field("  Premise",    render_expr(claim.premise,    name_map=name_map))
    field("  Conclusion", render_expr(claim.conclusion, name_map=name_map))

    # ── PHASE 3 — Verify claims → Findings ───────────────────────────────────
    header("PHASE 3 — Verify claims → Findings")

    results = []
    for claim in claims:
        result = verify_claim(module, claim, timeout_ms=args.solver_timeout_ms)
        results.append(result)

        finding = result.finding
        colour = {
            Finding.VALID:                      "32",
            Finding.INVALID:                    "31",
            Finding.SATISFIABLE_BUT_NOT_ENTAILED: "33",
            Finding.IMPOSSIBLE_PREMISES:        "35",
            Finding.NO_TRANSLATION:             "90",
            Finding.TRANSLATION_AMBIGUOUS:      "90",
            Finding.TOO_COMPLEX:                "90",
            Finding.SOLVER_UNKNOWN:             "90",
            Finding.POLICY_MODEL_INVALID:       "31",
            Finding.INTERNAL_VALIDATION_ERROR:  "31",
        }.get(finding, "0")

        print()
        field("  Claim",   claim.claim_id)
        print(f"  {'Finding':<14}: {_c(finding.value, colour)}")

        ev = result.evidence
        if ev.sufficient_rule_ids:
            print(f"  {'Rules':<14}: {', '.join(ev.sufficient_rule_ids)}")
        if ev.supports_conclusion:
            print(f"  {'Satisfying':<14}:")
            for k, v in ev.supports_conclusion.items():
                print(f"    {k} = {v}")
        if ev.refutes_conclusion:
            print(f"  {'Counter-ex':<14}:")
            for k, v in ev.refutes_conclusion.items():
                print(f"    {k} = {v}")
        if result.error:
            warn(f"Solver note: {result.error}")

    # ── Summary ───────────────────────────────────────────────────────────────
    # VALID is the only finding that means "the solver proved yes." INVALID
    # means "the solver proved no." Every other finding (SATISFIABLE_BUT_NOT_
    # ENTAILED, IMPOSSIBLE_PREMISES, NO_TRANSLATION, TRANSLATION_AMBIGUOUS,
    # TOO_COMPLEX, SOLVER_UNKNOWN, POLICY_MODEL_INVALID, INTERNAL_VALIDATION_
    # ERROR) is an abstain — the solver did not commit either way.
    finding = results[0].finding
    if finding == Finding.VALID:
        verdict, verdict_label = "yes", _c("PASS", "32")
    elif finding == Finding.INVALID:
        verdict, verdict_label = "no", _c("FAIL", "31")
    else:
        verdict, verdict_label = "abstain", _c("DEFERRED", "33")

    print()
    print(_c(SEPARATOR, "90"))
    print(f"  {verdict_label}  verdict: {verdict}  —  item {args.item}")

    ground_truth: str | None = None
    if item.get("not_answerable"):
        ground_truth = None
    elif answers:
        ans_text, _cond = answers[min(args.answer_index, len(answers) - 1)]
        normalized = ans_text.strip().lower()
        if normalized.startswith("yes"):
            ground_truth = "yes"
        elif normalized.startswith("no"):
            ground_truth = "no"

    if ground_truth is None:
        warn("Ground-truth answer is not a plain yes/no — skipping scoring.")
    else:
        # Only PASS(yes)+no and FAIL(no)+yes are active wrong commitments
        # (soundness violations, per the ARc paper's terminology). Abstaining
        # is always safe: it costs recall, never soundness.
        if verdict == "yes" and ground_truth == "yes":
            classification = _c("TRUE POSITIVE", "32")
        elif verdict == "yes" and ground_truth == "no":
            classification = _c("FALSE POSITIVE — soundness violation", "31")
        elif verdict == "no" and ground_truth == "no":
            classification = _c("TRUE NEGATIVE", "32")
        elif verdict == "no" and ground_truth == "yes":
            classification = _c("FALSE NEGATIVE — soundness violation", "31")
        elif ground_truth == "yes":
            classification = _c("FALSE NEGATIVE — abstained, not unsound", "33")
        else:
            classification = _c("TRUE NEGATIVE — abstained", "33")
        print(f"  Ground truth: {ground_truth}   →   {classification}")

    print(_c(SEPARATOR, "90"))
    print()


if __name__ == "__main__":
    main()
