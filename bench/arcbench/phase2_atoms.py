"""Phase 2 CAR-atom path for scenario and question translation."""

from __future__ import annotations

import re
from typing import Any

from . import deontic_axioms, vocab_ontology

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
    slug = vocab_ontology._slug_label(candidate)
    if slug:
        for sid, sym in by_id.items():
            if vocab_ontology._slug_label(sid) == slug or vocab_ontology._slug_label(sym.get("name") or "") == slug:
                return sid
            if any(vocab_ontology._slug_label(str(alias)) == slug for alias in sym.get("aliases") or []):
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
        if deontic_axioms._is_tautology_true(concl):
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
