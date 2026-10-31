"""Deterministic coercion of model-supplied atom lists."""

from __future__ import annotations

import json
from typing import Any

from . import question_match, vocab_ontology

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
    q_toks = question_match._expand_question_tokens(text)
    if not q_toks:
        return vocab

    symbols = list(vocab.get("symbols") or [])
    kept_symbols = []
    for sym in symbols:
        sid = sym.get("symbol_id") or ""
        name = sym.get("name") or ""
        desc = sym.get("description") or ""
        stoks = question_match._symbol_tokens(sid, name) | vocab_ontology._label_tokens(desc)
        for alias in sym.get("aliases") or []:
            stoks |= vocab_ontology._label_tokens(str(alias))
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
