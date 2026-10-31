"""Conclusion/sink helpers, force-abstain computation and gate controls."""

from __future__ import annotations

import re
from typing import Any

from . import question_match, translate, trust_reviews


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
            return sorted(question_match._collect_symbol_ids(conclusion))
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
        window = trust_reviews._policy_materiality_source_context(source, text_value, radius=radius)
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
            and not translate._question_text_has_negation_cue(question_text)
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
