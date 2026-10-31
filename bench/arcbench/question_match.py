"""Structural (no-LLM) outcome-symbol inference and question relevance."""

from __future__ import annotations

import re
from typing import Any

from . import answer_gates, vocab_ontology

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
    base = set(vocab_ontology._label_tokens(question_text))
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
    return vocab_ontology._label_tokens(raw)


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
        fragment_base = set(vocab_ontology._label_tokens(text_value))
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
        fragments, answer_gates._conclusion_symbol_ids(conclusion_expr), name_map=name_map,
    )
    if overlap_mode == "lexical":
        return matches
    if overlap_mode == "defeater":
        return answer_gates._policy_overlap_defeater_filter(matches, policy_text)
    raise ValueError(f"unknown policy-overlap mode: {overlap_mode!r}")
