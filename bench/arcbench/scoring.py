"""Environment checks, wh-value hints and answer scoring."""

from __future__ import annotations

import os
import re
from typing import Any

from . import bench_errors, console

# ── env checks ────────────────────────────────────────────────────────────────

def _check_env() -> None:
    provider = os.environ.get("POLICYPROOF_LLM_PROVIDER", "disabled").strip().casefold()
    if provider not in {"gemini", "ollama", "openai"}:
        print()
        if provider == "disabled":
            console.err("POLICYPROOF_LLM_PROVIDER is 'disabled' or not set.")
        else:
            console.err(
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
        raise bench_errors.BenchConfigError("LLM provider not configured")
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
                console.err(
                    "GOOGLE_CLOUD_PROJECT (or GCLOUD_PROJECT) is not set; it is required "
                    "when GOOGLE_GENAI_USE_VERTEXAI=1."
                )
                raise bench_errors.BenchConfigError("LLM provider not configured")
        elif not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            print()
            console.err(
                "GEMINI_API_KEY (or GOOGLE_API_KEY) is not set "
                "(or set GOOGLE_GENAI_USE_VERTEXAI=1 to use Vertex AI with ADC)."
            )
            raise bench_errors.BenchConfigError("LLM provider not configured")
    if provider == "openai" and not os.environ.get("OPENAI_API_KEY"):
        print()
        console.err("OPENAI_API_KEY is not set.")
        raise bench_errors.BenchConfigError("LLM provider not configured")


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
