"""
Deterministic relation classification and rule construction from CAR atoms.

Promoted from bench/arc_bench.py, where this logic previously lived
alongside the CLI/tracing/replay code and was invisible to production
formalization. Nothing here is bench-specific: every function is pure,
and the one piece of prior bench-only state (the learned vocab-ontology
lookup used for symbol-id canonicalization) is now an injected
dependency instead of a module-global cache, so this module has no
opinion about where symbol ids or display names come from.

Pipeline (see compose_envelope_from_trees):
  leaf answers  ->  Condition / Action labels               (caller's LLM step)
  tree edges    ->  Relation                                (app.policy_builder.discourse)
  this module   ->  canonical symbol_ids + Rules             (deterministic)

The necessity/sufficiency distinction below is the load-bearing part:
"need X before Y" / "Y only if X" states that X is NECESSARY for Y
(¬X -> ¬Y) but does not license the converse "X is SUFFICIENT for Y"
(X -> Y) — there may be other unstated requirements besides X. Treating
a necessity clause as if it were a biconditional silently overclaims
sufficiency that the source text never stated.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from app.dsl.deontic import (
    DEONTIC_MODALITIES,
    align_action_symbol_id,
    apply_deontic_prefix,
    coerce_action_modality_for_relation,
    deontic_split,
    normalize_modality,
)

# ---------------------------------------------------------------------------
# Default (ontology-free) symbol-id canonicalization
#
# These are deliberately pure text slugging with no domain keyword table —
# callers that maintain a learned vocabulary (label -> symbol_id) should
# pass their own canonicalizers into compose_envelope_from_trees instead of
# relying on these; these exist so this module works standalone and so
# behavior is well-defined before any vocabulary has been learned.
# ---------------------------------------------------------------------------


# Punctuation that changes typography but not action identity.  Strip it before
# deciding whether information was lost by ASCII slugging.  In particular,
# straight/curly quotes, sentence punctuation, brackets and hyphen variants
# must not split may_X from must_not_X.  Operators/currency/%/&/slashes and
# non-ASCII letters remain meaning-bearing and therefore trigger the hash.
_ORTHOGRAPHIC_APOSTROPHES = str.maketrans("", "", "'‘’")
_ORTHOGRAPHIC_SEPARATORS = str.maketrans({
    ch: " " for ch in '.,;:!?\"“”()[]{}-‐‑‒–—'
})


def slug_label(label: str) -> str:
    original = (label or "").lower().strip()
    # Apostrophes join a word (tenant's -> tenants); other orthographic
    # punctuation is a token boundary (file-the-return -> file the return).
    folded = original.translate(_ORTHOGRAPHIC_APOSTROPHES).translate(_ORTHOGRAPHIC_SEPARATORS)
    slug = re.sub(r"[^a-z0-9]+", "_", folded).strip("_")
    if re.search(r"[^a-z0-9_\s]", folded):
        import hashlib
        # Whitespace around an operator is orthographic too: ``age>=18`` and
        # ``age >= 18`` denote the same source label for identity purposes.
        hash_source = re.sub(r"\s+", "", folded)
        slug += "_" + hashlib.sha256(hash_source.encode()).hexdigest()[:16]
    return slug


def default_condition_id(label: str) -> str:
    slug = slug_label(label)
    if not slug.startswith(("has_", "is_")):
        slug = f"has_{slug}" if slug else "has_condition"
    return slug


def default_action_id(label: str, modality: str = "may") -> str:
    """Slug the label and apply the modality prefix, always.

    A label that already looks like ``must_vote`` is stripped back to the
    stem before the *intended* prefix is applied, so
    ``default_action_id("must vote", "may")`` is ``may_vote``.
    """
    slug = slug_label(label)
    return f"{normalize_modality(modality)}_{slug}"


_MODALITY_NAME_PREFIX = {"must": "must ", "must_not": "must not ", "may": "may "}


def action_display_name(label: str, modality: str) -> str:
    """Human-facing declaration name for an action, prefixed with its modality.

    default_action_id() already puts two actions that share a base label but
    differ in modality on different symbol_ids (may_X vs must_X vs
    must_not_X) -- correctly, since "you may X" and "you must X" are
    different facts. But validate_module additionally requires every
    declaration's *name* to be globally unique too (typecheck.py's
    TypeEnvironment.from_module: "duplicate declaration name"), and a bare,
    modality-free name collides across exactly this case. For example,
    may_submit_archive_request and must_submit_archive_request could otherwise
    render as the identical bare name "submit archive request" (label alone, no
    modality), which made the whole compiled PolicyModule invalid
    downstream (POLICY_MODEL_INVALID) purely from the naming collision --
    both rules were themselves correct.

    Prefixing the modality here disambiguates the name on exactly the axis
    the symbol_id already does, guaranteeing no future collision wherever
    the same base action recurs with a different modality (a common, valid
    pattern: one evidence span says "may", a stricter/later one says
    "must") -- not just within one compose call, but across every span and
    base-module declaration a later intake merge could bring together,
    since it's fixed at the point the name is minted rather than only
    detected-and-patched on local collision.

    known_labels_from_declarations() strips this prefix back off before
    feeding the name to the LLM as a wording-consistency hint, so the model
    still only ever sees the bare label -- it must never see the modality
    folded into label text, since the extraction schema keeps label and
    modality as separate fields (see normalize_action_label_modality) and
    the model is instructed to write labels with no modality/negation
    baked in.
    """
    prefix = _MODALITY_NAME_PREFIX.get((modality or "may").lower(), "")
    lab = label.strip()
    return f"{prefix}{lab}" if lab else ""


def _strip_action_display_prefix(name: str) -> str:
    """Inverse of action_display_name -- recover the bare label for hints."""
    for prefix in sorted(_MODALITY_NAME_PREFIX.values(), key=len, reverse=True):
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def normalize_action_label_modality(label: str, modality: str | None) -> tuple[str, str]:
    """Labels identify actions; negation in a label never changes modality."""
    return (label or "").strip(), normalize_modality(modality)


def resolved_action_identity(
    label: str,
    modality: str | None,
    *,
    relation: str | None = None,
    symbol_id: str | None = None,
    canonical_action_id: Callable[[str, str], str] = default_action_id,
) -> tuple[str, str, str]:
    """Return ``(positive_label, modality, symbol_id)`` with deontic identity agreed.

    Order: strip leading negation into ``must_not``, coerce ``prohibits`` to
    ``must_not``, then align any explicit/custom ``symbol_id`` prefix to that
    modality. The prefix on the returned id is the single source of truth.
    """
    label, modality = normalize_action_label_modality(label, modality)
    modality = coerce_action_modality_for_relation(modality, relation)
    requested = symbol_id or canonical_action_id(label, modality)
    sid = align_action_symbol_id(
        requested, modality, fallback_stem=slug_label(label) or "action"
    )
    return label, modality, sid


def default_group_id(label: str) -> str:
    slug = slug_label(label)
    return (slug or "group")


def default_attribute_id(label: str) -> str:
    slug = slug_label(label)
    if not slug.startswith(("has_", "is_")):
        slug = f"has_{slug}" if slug else "has_attribute"
    return slug


# ---------------------------------------------------------------------------
# Relation classification
# ---------------------------------------------------------------------------


def relation_from_discourse(discourse: str, pattern: str, parent_type: str) -> str | None:
    """Map preprocessor discourse markers -> abstract relation kind.

    IMPORTANT -- "necessary" and "enables" (sufficient) are NOT interchangeable
    and must not be merged into one bucket:
      "X before Y" / "Y only if X"  ->  X is NECESSARY for Y (¬X -> ¬Y).
        Does NOT license the converse "X is sufficient for Y" -- there may be
        other unstated requirements besides X.
      "Y provided that X" / "Y as long as X"  ->  standardly read as X being
        SUFFICIENT for Y -- treat the same as a plain "if" (single direction
        X -> Y), not as a necessity claim.
    """
    d = (discourse or "").lower()
    p = (pattern or "").lower()
    pt = (parent_type or "").lower()
    if pt == "exception" or "unless" in d or d.startswith("except"):
        return "exception"
    if "before" in d or p == "need_before":
        return "necessary"
    if "only if" in d or p in ("only if", "only_if", "modal_only_if"):
        return "necessary"
    # GOV.UK-style "must:" / "to be eligible… must:" lists — necessary conditions.
    if p == "must_list" or d == "must" or ("must" in d and "list" in p):
        return "necessary"
    if any(x in d for x in ("provided", "as long as")):
        return "enables"  # sufficiency-flavored -- see docstring; not a necessity claim
    if "because" in d:
        return "enables"
    if parent_type == "implication" or d in ("if", "when") or "if" in p:
        return "enables"
    return None


# ---------------------------------------------------------------------------
# Expr builders
# ---------------------------------------------------------------------------


def ref(sid: str) -> dict:
    return {"op": "ref", "symbol_id": sid}


def not_ref(sid: str) -> dict:
    return {"op": "not", "arg": ref(sid)}


def implies(ant: dict, cons: dict) -> dict:
    return {"op": "implies", "antecedent": ant, "consequent": cons}


def negate_expr(expr: dict) -> dict:
    """Logical negation of a simple CAR-built Expr (ref / not)."""
    if not isinstance(expr, dict):
        return {"op": "not", "arg": expr}
    if expr.get("op") == "not" and isinstance(expr.get("arg"), dict):
        return expr["arg"]
    return {"op": "not", "arg": expr}


def _prohibits_already_negative(action_modality: str | None) -> bool:
    """True when the *action's own* modality already encodes the prohibition.

    An action extracted with modality "must_not" (e.g. "will live forever"
    from "no philosopher will live forever") already means "must not do
    this" -- ensure_action's canonical_action_id bakes that into the
    symbol itself (must_not_<label>) and its declaration name ("must not
    <label>"). If a "prohibits" relation is layered on top of that same
    action, negating `cons` a second time flips the assertion to "this is
    NOT prohibited" -- the opposite of what the source clause states.

    Confirmed live (SylloQA bench trace, syllo-64, 2026-08-19): "no
    philosopher will live forever" (condition="is a philosopher",
    action="will live forever" modality="must_not", relation="prohibits")
    compiled to "is_a_philosopher IMPLIES NOT must_not_will_live_forever"
    ("philosophers are NOT prohibited from living forever"). Z3 then
    soundly proved that (wrong) rule's negated conclusion, producing a
    confident PASS/yes verdict against a gold answer of "no" -- the only
    unsound result in a 66-item run. Only "must_not" is a collision;
    "may"/"must" actions have no baked-in negation, so "prohibits" negating
    them is correct (e.g. "prohibits" + "may hold a licence" -> "may NOT
    hold a licence").
    """
    return (action_modality or "").strip().lower() == "must_not"




def necessity_implies(ant: dict, cons: dict) -> dict:
    """ant is a NECESSARY -- not necessarily SUFFICIENT -- condition for cons.

      ¬ant -> ¬cons        (without the condition, the outcome does not hold)

    Deliberately does NOT also assert ant -> cons (sufficiency). "You need X
    before Y" / "Y only if X" only license the necessity direction -- there
    may be other unstated requirements besides X, so X alone reaching Y
    would be an invented, unsupported claim. Equivalent by contrapositive to
    "cons -> ant" (the outcome being permitted implies the condition held).

    Guard against re-wrapping an already-necessity-shaped `ant`:
    when a nested "implication" node's antecedent slot is itself another
    necessity relation for this SAME cons -- e.g. gather_expr recursing
    into "need X before (Y only if Z)" -- `ant` arrives here as
    implies(P, ¬cons) instead of a plain ref/not. Naively negating it would
    give implies(¬(P → ¬cons), ¬cons), i.e. ¬(P → ¬cons) -> ¬cons, printed
    as a triple-negated wrapper. That is NOT just uglier: it re-buries
    `cons` inside a nested antecedent, which is exactly what defeats
    infer_outcome_symbols' purely structural "pure sink" heuristic
    downstream (bench/arc_bench.py:1820) even though nothing new is being
    asserted. It also happens to be a general tautology -- for ANY P,
    (P → ¬cons) is logically equivalent to ((P ∧ cons) → ¬cons), which is
    exactly what naively negating and re-wrapping produces (verified by
    truth table for every P/cons assignment) -- so collapsing back to the
    inner `ant` unchanged preserves the identical logical content while
    keeping the clean, single-negation shape the heuristic expects. Only
    valid when `ant`'s own consequent is this cons's negation; the
    symmetric case (cons already compound) is NOT a general tautology
    (checked -- it fails for some assignments) and is left untouched.
    """
    if (
        isinstance(ant, dict)
        and ant.get("op") == "implies"
        and ant.get("consequent") == negate_expr(cons)
    ):
        return ant
    return implies(negate_expr(ant), negate_expr(cons))


# ---------------------------------------------------------------------------
# Declaration builders
# ---------------------------------------------------------------------------


def _as_must_not_action_ref(cons: dict, action_modality: str | None) -> dict:
    """Model A: a prohibition's consequent is a first-class ``must_not_X`` ref.

    Never compiles to ``¬may_X`` or ``¬must_X``. A mismatched may_/must_ ref
    is rewritten in place to the must_not_ stem; callers that register
    declarations must have already coerced the action's modality so the
    rewritten id exists.
    """
    if _prohibits_already_negative(action_modality):
        return cons
    if isinstance(cons, dict) and cons.get("op") == "ref" and cons.get("symbol_id"):
        new_sid = apply_deontic_prefix(str(cons["symbol_id"]), "must_not")
        if new_sid != cons["symbol_id"]:
            return {**cons, "symbol_id": new_sid}
    return cons


def relation_expr(
    ant: dict,
    cons: dict,
    cid: str,
    relation: str | None,
    condition_polarity: str,
    action_modality: str | None = None,
) -> dict:
    """Compile one self-contained (condition, action, relation) atom into an Expr.

    Shared by compose_envelope_from_trees' self-contained-leaf special case
    and compose_envelope_from_atoms (the flat, no-discourse-tree path used
    for monolithic/single-call formalization) — this is the one place that
    decides what Expr shape a given relation label compiles to, so both
    paths get the same necessity-vs-sufficiency guarantees from one
    implementation instead of two that could drift apart.

    ant/cons are the already-built Exprs for the condition/action
    (respecting condition_polarity); cid is the RAW condition symbol_id,
    needed separately because "alternative" always negates the raw
    condition regardless of how the LLM phrased its polarity (see below).
    action_modality is the RAW action modality string ("may"/"must"/
    "must_not") behind `cons`, when the caller has it to hand -- needed
    separately because "prohibits" must not double-negate an action whose
    own modality already is must_not (see _prohibits_already_negative).
    """
    if relation == "exception":
        return implies({"op": "not", "arg": ant}, cons)
    if relation == "prohibits":
        # Model A: prohibition is a first-class must_not action.
        # Never compile as ¬may_X or ¬must_X.
        return implies(ant, _as_must_not_action_ref(cons, action_modality))
    if relation == "alternative":
        # "if NOT condition then action" -- always negates the raw fact,
        # regardless of stated polarity: an "alternative" path is offered
        # when the (positively-stated) fact does NOT hold, whether the atom
        # phrased that fact positively or negatively.
        return implies(ant if condition_polarity == "negative" else not_ref(cid), cons)
    if relation == "necessary":
        return necessity_implies(ant, cons)
    if relation not in ("enables", "obligation"):
        raise ValueError("supported CAR requires an explicit recognized relation")
    return implies(ant, cons)


def _bare_ref_symbol_id(expr: dict | None) -> str | None:
    """symbol_id if expr is exactly {"op": "ref", "symbol_id": ...}, else None."""
    if isinstance(expr, dict) and expr.get("op") == "ref" and expr.get("symbol_id"):
        return str(expr["symbol_id"])
    return None


def _negated_ref_symbol_id(expr: dict | None) -> str | None:
    """symbol_id if expr is exactly {"op": "not", "arg": {"op": "ref", ...}}, else None."""
    if isinstance(expr, dict) and expr.get("op") == "not":
        return _bare_ref_symbol_id(expr.get("arg"))
    return None


def detect_ambiguous_same_outcome_sufficiency(rules: list[dict]) -> list[dict]:
    """Deterministic, structural check: 2+ DISTINCT sufficiency (non-necessity)
    rules asserting the SAME bare outcome symbol from DIFFERENT single-symbol
    conditions. Called by both composers just before they return, over the
    final compiled `rules` list -- composer-agnostic.

    Why this exists (not just a prompt-compliance question): this shape is
    UNAVOIDABLY ambiguous from the compiled rules alone. It is the CORRECT
    encoding of a genuine source disjunction ("A or B grants X" -- see
    services.py's Boolean-combinations guidance, option 2 for
    OR+enables/obligation). It is ALSO EXACTLY what an incorrectly
    fragmented conjunction looks like once compiled ("A and B jointly
    grant X", mis-encoded as two independent atoms instead of one
    compound-condition atom -- option 2 misapplied to AND+enables/
    obligation, the case fixed in services.py's prompt this session).
    Nothing in the compiled Rule/Expr tree distinguishes the two cases:
    (A implies X) and (B implies X) together are model-theoretically
    identical to (A or B) implies X whether the source meant OR or a
    mis-encoded AND -- the natural-language distinction is lost once
    compiled. That loss can be caught two other ways: by getting the
    extraction right in the first place (the prompt fix), or, at
    verification time, if a companion NECESSARY rule for one of the
    fragmented conditions also exists (see
    discharge_necessary_guards_with_scenario in bench/arc_bench.py, which
    independently re-derives that guard and fails if the scenario alone
    can't establish it). Neither applies when the extraction fragmented
    the AND *and* never separately extracted either condition as
    `necessary` -- this structural check is the only signal that survives
    for that case, which is why it is reported here unconditionally rather
    than left entirely to prompt compliance or the necessity cross-check.

    Non-blocking: `blocking=False`. This must not force an abstain merely
    for correctly encoding a genuine disjunction, which is common and
    valid -- it is a review flag, not a verdict.
    """
    by_outcome: dict[str, list[tuple[str, str]]] = {}
    for rule in rules:
        assertion = rule.get("assertion") or {}
        if not isinstance(assertion, dict) or assertion.get("op") != "implies":
            continue
        ant, cons = assertion.get("antecedent"), assertion.get("consequent")
        # Necessity-shaped (implies(not(X), not(Y))) is a different check
        # (see collect_necessary_guards_for_conclusion); skip it here.
        if _negated_ref_symbol_id(ant) and _negated_ref_symbol_id(cons):
            continue
        outcome_sid = _bare_ref_symbol_id(cons)
        if not outcome_sid:
            continue  # compound/negated outcome -- not a plain sufficiency grant
        cond_sid = _bare_ref_symbol_id(ant) or _negated_ref_symbol_id(ant)
        if not cond_sid:
            continue  # compound condition (already one atom) -- no fragmentation risk
        by_outcome.setdefault(outcome_sid, []).append((str(rule.get("rule_id") or ""), cond_sid))

    flagged: list[dict] = []
    for outcome_sid, entries in by_outcome.items():
        distinct_conds = sorted({cond for _, cond in entries})
        if len(distinct_conds) < 2:
            continue
        rule_ids = sorted({rid for rid, _ in entries if rid})
        flagged.append({
            "ambiguity_id": f"ambiguous-sufficiency-{outcome_sid}",
            "message": (
                f"{len(distinct_conds)} independent conditions "
                f"({', '.join(distinct_conds)}) each separately grant "
                f"'{outcome_sid}' (rules {', '.join(rule_ids)}). Correct IF "
                "the source states these as alternatives (\"A or B\"). If the "
                "source instead requires them JOINTLY (\"A and B\"), this is "
                "a fragmentation bug -- as compiled, ANY ONE of these "
                "conditions alone currently grants the outcome. Re-check "
                "against the source text; if joint, encode as ONE atom with "
                "a compound condition instead."
            ),
            "blocking": False,
            "provenance": [],
        })
    return flagged


# ---------------------------------------------------------------------------
# Declaration builders
# ---------------------------------------------------------------------------


def bool_symbol_decl(
    symbol_id: str, name: str, description: str, span_id: str, display: str | None = None,
) -> dict:
    resolved_display = display or (name.strip() if name else symbol_id)
    desc = description
    if display:
        desc = f"Whether: {resolved_display.lower()}."
    return {
        "kind": "symbol",
        "symbol_id": symbol_id,
        "name": resolved_display,
        "sort": {"kind": "Bool"},
        "description": desc,
        "provenance": [{"span_id": span_id, "start": 0, "end": 0}],
    }


def _declaration_identifier(decl: dict) -> str:
    for key in ("symbol_id", "group_id", "enum_id", "alias_id"):
        value = decl.get(key)
        if value:
            return str(value)
    return "declaration"


def ensure_unique_declaration_names(declarations: list[dict]) -> list[dict]:
    """Return declarations with validator-safe, case-insensitively unique names.

    Explicit/custom symbol ids are allowed to distinguish two declarations
    whose human-facing labels happen to be identical.  ``validate_module``
    nevertheless requires names to be globally unique, so preserve both
    semantic ids and disambiguate only the display name.
    """
    seen: set[str] = set()
    out: list[dict] = []
    for raw in declarations:
        if not isinstance(raw, dict):
            out.append(raw)
            continue
        decl = raw
        base = str(decl.get("name") or "").strip()
        key = base.casefold()
        if base and key in seen:
            ident = _declaration_identifier(decl)
            candidate = f"{base} [{ident}]"
            n = 2
            while candidate.casefold() in seen:
                candidate = f"{base} [{ident} #{n}]"
                n += 1
            decl = dict(decl)
            decl["name"] = candidate
            key = candidate.casefold()
        if key:
            seen.add(key)
        out.append(decl)
    return out


def close_action_modalities(
    declarations: list[dict],
    *,
    span_id: str,
    action_ids: Iterable[str] | None = None,
    labels: dict[str, str] | None = None,
) -> list[dict]:
    """Modal closure: declare ``may_X``, ``must_X`` and ``must_not_X`` for every action X.

    The three modalities of one action are independent Bool atoms; the only
    theory linking them is the verification-time exclusion axiom
    ``must_not_X -> not may_X`` / ``not must_X`` (see ``app.dsl.deontic``).
    A source that states only a ban therefore used to leave *no* ``may_X``
    symbol to ask about, and the question layer compensated by encoding
    "can I X?" as ``not(must_not_X)`` -- "no ban applies", which is a different
    proposition from "X is permitted" (nothing derives permission from the
    absence of a ban).  Declaring the sibling modalities keeps every
    deontic query expressible as its own atom:

    * a fired ban still yields NO for ``may_X`` through the axiom;
    * a policy silent about X yields abstain, never a manufactured yes.

    Closure adds declarations only -- never rules, guards or facts -- so it
    cannot change what any existing rule entails.  A sibling whose id is
    already taken is skipped (nothing is overwritten); a colliding display
    name is deterministically disambiguated. A sibling whose prefixed id
    would parse back to a different action (stem
    ``not_x`` under ``must_`` reads as ``must_not_x``) is skipped as well.

    ``action_ids`` restricts closure to those symbol ids (kept for legacy
    callers). Both composers now attach explicit ``action_id`` / ``modality``
    metadata; when ``action_ids`` is omitted, only declarations carrying that
    metadata are treated as actions.
    """
    only = set(action_ids) if action_ids is not None else None
    taken_ids: set[str] = set()
    taken_names: set[str] = set()
    for decl in declarations:
        if not isinstance(decl, dict):
            continue
        for key in ("symbol_id", "group_id"):
            if decl.get(key):
                taken_ids.add(str(decl[key]))
        if decl.get("name"):
            taken_names.add(str(decl["name"]).casefold().strip())

    # stem -> {"modalities": set, "explicit": bool}, in first-seen order.
    actions: dict[str, dict[str, Any]] = {}
    for decl in declarations:
        if not isinstance(decl, dict) or decl.get("kind") != "symbol":
            continue
        if (decl.get("sort") or {}).get("kind") != "Bool":
            continue
        sid = str(decl.get("symbol_id") or "")
        if only is not None and sid not in only:
            continue
        stem, modality = decl.get("action_id"), decl.get("modality")
        explicit = bool(stem and modality)
        if not explicit:
            if only is None:
                continue
            split = deontic_split(sid)
            if split is None:
                continue
            modality, stem = split
        info = actions.setdefault(str(stem), {
            "modalities": set(), "explicit": False,
            "actor": None, "actor_label": None, "exclusive": None,
            "patient_label": None, "beneficiary_label": None,
        })
        info["modalities"].add(str(modality))
        info["explicit"] = info["explicit"] or explicit
        if decl.get("patient_label") and not info["patient_label"]:
            info["patient_label"] = decl["patient_label"]
        if decl.get("beneficiary_label") and not info["beneficiary_label"]:
            info["beneficiary_label"] = decl["beneficiary_label"]
        if decl.get("actor") and not info["actor"]:
            info["actor"] = decl.get("actor")
            info["actor_label"] = decl.get("actor_label")
            info["exclusive"] = decl.get("exclusive")

    prefixes = {"may": "may_", "must": "must_", "must_not": "must_not_"}
    labels = labels or {}
    out = list(declarations)
    for stem, info in actions.items():
        label = (labels.get(stem) or stem.replace("_", " ")).strip()
        for modality in DEONTIC_MODALITIES:
            if modality in info["modalities"]:
                continue
            sid = f"{prefixes[modality]}{stem}"
            if sid in taken_ids or deontic_split(sid) != (modality, stem):
                continue
            name = action_display_name(label, modality) or sid
            if name.casefold().strip() in taken_names:
                name = f"{name} [{sid}]"
            decl = bool_symbol_decl(
                sid, name=name, description=f"Whether {modality} {label}.", span_id=span_id,
            )
            if info["explicit"]:
                decl.update(action_id=stem, modality=modality)
            if info.get("actor"):
                decl["actor"] = info["actor"]
                if info.get("actor_label"):
                    decl["actor_label"] = info["actor_label"]
                if info.get("exclusive"):
                    decl["exclusive"] = True
            for field in ("patient_label", "beneficiary_label"):
                if info.get(field):
                    decl[field] = info[field]
            out.append(decl)
            taken_ids.add(sid)
            taken_names.add(name.casefold().strip())
    return ensure_unique_declaration_names(out)


def group_decl(group_id: str, name: str, attributes: list[str], description: str, span_id: str) -> dict:
    return {
        "kind": "group",
        "group_id": group_id,
        "name": name.strip() or group_id,
        "attributes": list(attributes),
        "description": description or name,
        "provenance": [{"span_id": span_id, "start": 0, "end": 0}],
    }


def looks_like_outcome_symbol(symbol_id: str) -> bool:
    """Heuristic: is this symbol a permission/obligation sink, not an input fact?"""
    sid = (symbol_id or "").lower()
    if not sid:
        return False
    prefixes = (
        "may_", "must_", "can_", "should_", "shall_",
        "is_eligible", "is_entitled", "is_permitted", "is_allowed",
        "permitted_", "allowed_", "eligible_", "entitled_",
        "benefit_", "discount_", "payable_", "application_accepted",
    )
    if any(sid.startswith(p) for p in prefixes):
        return True
    needles = ("_permitted", "_allowed", "_eligible", "_entitled", "may_", "must_")
    return any(n in sid for n in needles)


def known_labels_from_declarations(declaration_dicts: Iterable[dict]) -> dict[str, list[str]]:
    """Bucket prior declaration names into known-label hints for a later
    compose_envelope_from_trees call's atom-extraction payload.

    This is a *wording-consistency nudge* fed to the model before generation
    (see propose_via_discourse's known_labels payload) — a lighter-weight,
    earlier-stage complement to policy_builder.composition.propose_symbol_links'
    after-the-fact Jaccard/exact-name symbol linking. Reusing the exact same
    label text for the same concept across spans makes the two default
    canonicalizers land on the same symbol_id outright; composition's fuzzy
    matching is what remains to catch whatever this doesn't.
    """
    conditions: list[str] = []
    actions: list[str] = []
    groups: list[str] = []
    for decl in declaration_dicts:
        if not isinstance(decl, dict):
            continue
        kind = decl.get("kind")
        name = decl.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        name = name.strip()
        if kind == "group":
            if name not in groups:
                groups.append(name)
        elif kind == "symbol":
            symbol_id = str(decl.get("symbol_id") or "")
            if looks_like_outcome_symbol(symbol_id):
                # action names carry a modality prefix (see
                # action_display_name) so they stay globally unique in
                # validate_module -- strip it back off here so the LLM only
                # ever sees the bare label, never modality folded into
                # label text (label and modality are separate fields in
                # the extraction schema; leaking the prefix in would
                # confuse that separation and break the exact-label-reuse
                # matching this hint exists to support).
                bucket, bucket_name = actions, _strip_action_display_prefix(name)
            else:
                bucket, bucket_name = conditions, name
            if bucket_name not in bucket:
                bucket.append(bucket_name)
    return {"conditions": conditions, "actions": actions, "groups": groups}


def _is_trivial_true(expr: dict | None) -> bool:
    return isinstance(expr, dict) and expr.get("op") == "bool" and expr.get("bool_value") is True


def _simple_ref_target(expr: dict | None) -> tuple[str, bool] | None:
    """If expr is a plain ref or not(ref), return (symbol_id, is_positive).

    Returns None for anything else (or/and/forall/exists/... consequents) —
    those aren't the single-symbol-outcome shape this check is about.
    """
    if not isinstance(expr, dict):
        return None
    if expr.get("op") == "ref" and expr.get("symbol_id"):
        return (str(expr["symbol_id"]), True)
    if (
        expr.get("op") == "not"
        and isinstance(expr.get("arg"), dict)
        and expr["arg"].get("op") == "ref"
        and expr["arg"].get("symbol_id")
    ):
        return (str(expr["arg"]["symbol_id"]), False)
    return None


def find_unconditional_overrides(rules: list[dict]) -> list[dict]:
    """Flag a symbol that's asserted unconditionally by one rule while also
    being targeted, under some real condition, by another — the
    unconditional rule alone already forces the symbol's value in every
    model, so the other rule's guard can't behave the way its condition
    implies. Two shapes, both worth surfacing:
      - same polarity (both positive, or both negative): the conditional
        rule is redundant -- its target was already forced regardless.
      - opposite polarity (one positive, one negative): worse than
        redundant -- combined with the unconditional rule, the conditional
        one is only avoidable by implicitly pinning its own condition to
        never (or always) hold, silently erasing a variable's freedom
        rather than leaving it to the scenario.

    This is not hypothetical: it's the confirmed mechanism behind at least
    one real false positive -- a correctly-built necessity rule
    ("no X -> can't file", i.e. a NEGATIVE consequent gated by a real
    condition) silently overridden by an unrelated, unconditionally-true
    POSITIVE rule for the same outcome symbol, built from a later sentence
    in the same evidence span that never repeated its governing condition.
    Whether that later sentence genuinely lacks a condition, or is an
    elaboration that implicitly inherits an earlier sentence's condition, is
    a judgment call this function does not make -- it only surfaces the
    collision for review, the same way policy_builder.linting surfaces
    other structural risks without silently changing a verdict.

    Returns a list of {"symbol_id", "shape", "unconditional_rule_ids",
    "conditional_rule_ids"} dicts, one per affected symbol; empty if
    nothing was found. "shape" is "redundant" or "contradiction-avoiding".
    """
    # symbol_id -> {"unconditional": [(rule_id, is_positive), ...], "conditional": [...]}
    by_symbol: dict[str, dict[str, list[tuple[str, bool]]]] = {}
    for rule in rules:
        assertion = rule.get("assertion")
        if not isinstance(assertion, dict) or assertion.get("op") != "implies":
            continue
        target = _simple_ref_target(assertion.get("consequent"))
        if target is None:
            continue
        symbol_id, is_positive = target
        rule_id = str(rule.get("rule_id") or "?")
        bucket = by_symbol.setdefault(symbol_id, {"unconditional": [], "conditional": []})
        key = "unconditional" if _is_trivial_true(assertion.get("antecedent")) else "conditional"
        bucket[key].append((rule_id, is_positive))

    overrides = []
    for symbol_id, bucket in by_symbol.items():
        if not (bucket["unconditional"] and bucket["conditional"]):
            continue
        uncond_polarities = {is_positive for _, is_positive in bucket["unconditional"]}
        cond_polarities = {is_positive for _, is_positive in bucket["conditional"]}
        shape = "redundant" if (uncond_polarities & cond_polarities) else "contradiction-avoiding"
        overrides.append({
            "symbol_id": symbol_id,
            "shape": shape,
            "unconditional_rule_ids": [rid for rid, _ in bucket["unconditional"]],
            "conditional_rule_ids": [rid for rid, _ in bucket["conditional"]],
        })
    return overrides


def merge_declarations(decl_lists: list[list[dict]]) -> list[dict]:
    """Deduplicate declarations across multiple spans; GroupDecl attributes are unioned.

    Each span is composed independently (its own compose_envelope_from_trees
    call, its own fresh symbol_ids from the default canonicalizers), so a
    multi-span proposal needs this merge step to reconcile any GroupDecls two
    spans both declared under the same group_id before the combined envelope
    can validate.
    """
    import json as _json

    seen: set[str] = set()
    out: list[dict] = []
    groups_by_id: dict[str, dict] = {}
    for decls in decl_lists:
        for d in decls:
            if not isinstance(d, dict):
                continue
            if d.get("kind") == "group" and d.get("group_id"):
                gid = d["group_id"]
                if gid in groups_by_id:
                    existing_attrs = groups_by_id[gid].get("attributes") or []
                    for attr in d.get("attributes") or []:
                        if attr not in existing_attrs:
                            existing_attrs.append(attr)
                    groups_by_id[gid]["attributes"] = existing_attrs
                    continue
                groups_by_id[gid] = d
                out.append(d)
                continue
            key = d.get("symbol_id") or d.get("enum_id") or _json.dumps(d, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            out.append(d)
    enums = [d for d in out if d.get("kind") == "enum"]
    rest = [d for d in out if d.get("kind") != "enum"]
    return enums + rest


# ---------------------------------------------------------------------------
# Atom-response parsing helpers (shared with callers that parse raw LLM JSON
# into condition/action atoms before handing them to compose_envelope_from_trees)
# ---------------------------------------------------------------------------


def clean_symbol_id_field(value: Any) -> str | None:
    """Defensive pass-through for an optional model-supplied symbol_id override."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def parse_group_field(raw_group: Any) -> dict | None:
    """Validate/normalize an optional group sub-object on a condition/action.

    Expected shape: {"role_label": "<short English role phrase>",
                      "attribute_label": "<short English Bool attribute phrase>"}
    Both fields required (a group with no attribute, or an attribute with no
    role, is meaningless) -- anything else is dropped rather than guessed at.
    """
    if not isinstance(raw_group, dict):
        return None
    role_label = str(raw_group.get("role_label") or "").strip()
    attribute_label = str(raw_group.get("attribute_label") or "").strip()
    if not role_label or not attribute_label:
        return None
    return {
        "role_label": role_label,
        "attribute_label": attribute_label,
        "group_id": clean_symbol_id_field(raw_group.get("group_id")),
        "attribute_id": clean_symbol_id_field(raw_group.get("attribute_id")),
    }


# ---------------------------------------------------------------------------
# Envelope composition
# ---------------------------------------------------------------------------


def count_leaf_nodes(node: Any) -> int:
    """Number of atomic (leaf) discourse-tree nodes under node, inclusive.

    A leaf is a single per-clause LLM answer; an internal node's leaf count
    is how many independent per-clause answers were combined to reach it.
    Used by bench/arc_bench.py's --validate-composition to tell a "simple"
    node (e.g. one antecedent leaf + one consequent leaf) from a "compound"
    one (several loosely-bundled facts nested under one discourse-tree
    node) -- the CAR-atom-list model a composition validator re-formalizes
    through naturally wants to emit one atom per distinct fact, which lines
    up with a simple node's structure but tends to diverge in SHAPE (not
    necessarily content) from a compound node's single combined Expr, for
    reasons that are about decomposition granularity rather than either
    side being wrong. See _raw_validate_composition_node's docstring in
    arc_bench.py for the two live examples that motivated this.
    """
    if node.is_leaf():
        return 1
    return sum(count_leaf_nodes(child) for child in node.children)


def compose_envelope_from_trees(
    *,
    trees: list[Any],
    answers: dict[str, dict[str, Any]],
    jobs: list[dict] | None = None,
    proposal_id: str,
    document_id: str,
    span_id: str,
    proposer_id: str = "policyproof",
    canonical_condition_id: Callable[[str], str] = default_condition_id,
    canonical_action_id: Callable[[str, str], str] = default_action_id,
    canonical_group_id: Callable[[str], str] = default_group_id,
    canonical_attribute_id: Callable[[str], str] = default_attribute_id,
    display_name_lookup: Callable[[str], str | None] | None = None,
    witness_premise_facts_out: list[dict] | None = None,
    node_expr_trace_out: dict[str, dict] | None = None,
) -> dict[str, Any]:
    """Assemble PolicyUnitEnvelope from CAR atoms + discourse tree.

    Pipeline:
      leaf answers  ->  Condition / Action labels (LLM)
      tree edges    ->  Relation (preprocessor discourse)
      this function ->  canonical symbol_ids + Rules (deterministic)

    canonical_*_id and display_name_lookup default to pure, ontology-free
    behavior (see the "Default (ontology-free) symbol-id canonicalization"
    section above). Callers that maintain a learned vocabulary should pass
    their own lookups here instead.

    witness_premise_facts_out: optional output list. If provided, any
    Skolem-witness facts produced by a "Some X are Y" atom (see the
    quantifier branch below) are appended to it in place -- deliberately
    NOT part of the returned envelope dict, since that dict is commonly
    passed straight into PolicyUnitEnvelope(**env) (extra="forbid") by
    callers and tests that have no reason to know about this; an extra key
    there, even an empty list, breaks that pattern. Left None (the
    default), witness facts are silently discarded -- existing callers see
    no behavior change.

    node_expr_trace_out: optional output dict, same non-invasive pattern as
    witness_premise_facts_out. If provided, every INTERNAL (non-leaf) node
    gather_expr successfully composes a non-None Expr for gets recorded as
    node_expr_trace_out[f"s{t_idx}_{path}"] = {"surface", "type", "path",
    "expr", "leaf_count"} -- one entry per discourse-tree combination step
    (implication, exception, conjunction, disjunction, ...), keyed the
    same way as the "s{t_idx}_{path}" job ids used elsewhere so a caller
    can line a node up with its leaves' job ids. "leaf_count" (see
    count_leaf_nodes) is how many atomic per-clause answers were combined
    to reach this node -- 2 for e.g. a plain "if A then B", more for a
    node whose span bundles several loosely-related facts. Leaves are
    never recorded here (there is nothing to validate a leaf's own atom
    call against -- see bench/arc_bench.py's composition-validation pass,
    which is the consumer this exists for). Left None (the default), no
    extra work is done and existing callers see no behavior change.
    """
    witness_premise_facts: list[dict] = (
        witness_premise_facts_out if witness_premise_facts_out is not None else []
    )
    job_by_id = {j["id"]: j for j in (jobs or [])}
    if any(a.get("scope_refs") for a in answers.values() if isinstance(a, dict)):
        raise ValueError("condition scope references require the monolithic source-bound contract")
    decls_by_id: dict[str, dict] = {}
    rules: list[dict] = []
    unsupported: list[dict] = []
    rule_n = 0
    # Relation identity is provenance, not syntax and not an identifier convention.
    # Keep it attached to the exact composed Expr object until emit_rule_for turns
    # that Expr into a Rule.  This is essential for negative-polarity necessity:
    # "X only if NOT a" compiles to a -> ¬X, a shape that is intentionally
    # indistinguishable from an ordinary implication by syntax alone.
    relation_meta_by_expr_id: dict[int, tuple[str, dict, dict]] = {}

    def record_relation_meta(
        expr: dict, relation: str | None, condition: dict, outcome: dict,
    ) -> dict:
        source_relation = "necessary" if relation == "necessary" else "enables"
        # necessity_implies can intentionally return an existing inner Expr for
        # a redundant nested necessity. Preserve the metadata already attached
        # to that exact Expr rather than relabeling it from an outer wrapper.
        relation_meta_by_expr_id.setdefault(
            id(expr), (source_relation, condition, outcome)
        )
        return expr
    # Clauses whose only rule was suppressed by a hedge cue / mixed-
    # conjunction check below (see emit_rule_for's ref branch and
    # gather_expr's conjunction/list branch) -- kept separately from
    # `unsupported` (which is only ever populated from an atom's own
    # ans["unsupported"], i.e. the LLM explicitly saying it couldn't
    # translate something) so the common case (some other rule survives)
    # doesn't get cluttered with routine, working-as-intended suppressions.
    # Only folded into the returned unsupported_fragments if the envelope
    # would otherwise end up completely empty -- PolicyUnitEnvelope
    # requires a non-empty policy unit to explicitly report ambiguity or
    # unsupported content, and a suppression is exactly that: content that
    # existed but wasn't confident enough to assert. Once a false-positive-causing
    # unconditional grant is correctly suppressed and nothing else in the
    # (very short, single/few-sentence) evidence span survives, the item
    # hard-crashed at schema validation instead of composing to a safe,
    # legitimately-empty module.
    suppressed: list[dict] = []
    # symbol_ids that were built via ensure_action (a genuine kind="action"
    # CAR atom), as opposed to ensure_condition (a kind="condition" atom
    # whose *label* merely happens to contain outcome-flavored words like
    # "eligible"/"entitled"). looks_like_outcome_symbol() is a pure text
    # heuristic on the symbol_id and cannot tell these apart -- e.g. a root
    # topic sentence describing which records are eligible for an operation
    # can be extracted as kind=condition (no relation attached), while its
    # generated symbol still contains an outcome-flavored "_eligible" token.
    # Gating the unconditional TRUE->X fallback on
    # this set instead (see emit_rule_for's "ref" branch) means only atoms
    # the LLM actually tagged as an action/permission/obligation can ever
    # become an unconditional rule.
    action_symbol_ids: set[str] = set()
    action_labels: dict[str, str] = {}
    # Keep CAR trace for debugging
    car_trace: list[dict] = []
    # Skolem-witness facts from "Some X are Y" atoms -- see the quantifier
    # branch below and witness_premise_facts_out in the docstring above.

    def _display_for(symbol_id: str) -> str | None:
        return display_name_lookup(symbol_id) if display_name_lookup else None

    def ensure_group(group: dict | None) -> None:
        """Declare, or merge into, a GroupDecl for a quantified role.

        Attributes are UNIONED across calls sharing the same group_id (not
        first-wins) -- separate clauses commonly quantify the same role over
        different attributes (e.g. "has_consented" in one sentence,
        "has_objected" in another), and dropping one would later fail
        typecheck with "unknown attribute ... for group ...".
        """
        if not group:
            return
        role_label = (group.get("role_label") or "").strip()
        attribute_label = (group.get("attribute_label") or "").strip()
        if not role_label or not attribute_label:
            return
        gid = group.get("group_id") or canonical_group_id(role_label)
        attr = group.get("attribute_id") or canonical_attribute_id(attribute_label)
        existing = decls_by_id.get(gid)
        if existing and existing.get("kind") == "group":
            attrs = existing.get("attributes") or []
            if attr not in attrs:
                attrs.append(attr)
            existing["attributes"] = attrs
        else:
            decls_by_id[gid] = group_decl(
                gid,
                name=role_label,
                attributes=[attr],
                description=f"Everyone who: {role_label}.",
                span_id=span_id,
            )

    def ensure_condition(
        label: str, symbol_id: str | None = None, group: dict | None = None,
        actor: str | None = None, actor_label: str | None = None,
    ) -> str:
        ensure_group(group)
        from app.policy_builder.b0plus import normalize_actor, with_actor_in_condition_id

        actor, actor_label = normalize_actor(actor, actor_label)
        sid = symbol_id or canonical_condition_id(label)
        sid = with_actor_in_condition_id(sid, actor, actor_label)
        if sid not in decls_by_id:
            decl = bool_symbol_decl(
                sid,
                name=label.strip() or sid,
                description=f"Whether {label.strip()}." if label else sid,
                span_id=span_id,
                display=_display_for(sid),
            )
            if actor != "applicant":
                decl["actor"] = actor
                if actor_label:
                    decl["actor_label"] = actor_label
            decls_by_id[sid] = decl
        return sid

    def ensure_action(
        label: str,
        modality: str = "may",
        symbol_id: str | None = None,
        group: dict | None = None,
        relation: str | None = None,
        action_id: str | None = None,
    ) -> str:
        ensure_group(group)
        label, modality, sid = resolved_action_identity(
            label,
            modality,
            relation=relation,
            symbol_id=symbol_id,
            canonical_action_id=canonical_action_id,
        )
        action_symbol_ids.add(sid)
        split = deontic_split(sid)
        explicit_action_id = slug_label(str(action_id or "")) if action_id else ""
        semantic_action_id = (explicit_action_id
                              or (split[1] if split is not None else (slug_label(label) or "action")))
        action_labels[semantic_action_id] = label
        if sid not in decls_by_id:
            decl = bool_symbol_decl(
                sid,
                name=action_display_name(label, modality) or sid,
                description=f"Whether the agent may/must: {label.strip()}." if label else sid,
                span_id=span_id,
                display=_display_for(sid),
            )
            # Keep the tree path on the same explicit action-identity contract
            # as the flat CAR composer.  The compiler can then pair modalities
            # from metadata instead of relying on a symbol-id prefix fallback.
            decl.update(action_id=semantic_action_id, modality=modality)
            decls_by_id[sid] = decl
        return sid

    def leaf_answer(t_idx: int, path: str) -> dict[str, Any]:
        key = f"s{t_idx}_{path}"
        return answers.get(key) or {
            "kind": "mixed", "condition": None, "action": None,
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        }

    def atom_to_expr(ans: dict, role: str) -> dict | None:
        """Turn one CAR atom into a simple Expr (ref / not), registering decls."""
        if ans.get("kind") == "legacy" and isinstance(ans.get("expr"), dict):
            for d in ans.get("declarations") or []:
                if isinstance(d, dict):
                    key = d.get("symbol_id") or d.get("enum_id") or d.get("group_id")
                    if key and key not in decls_by_id:
                        decls_by_id[key] = d
            return ans["expr"]

        if ans.get("unsupported"):
            unsupported.append(ans["unsupported"])
            return None

        cond = ans.get("condition")
        act = ans.get("action")

        # Prefer role-appropriate side when both present.
        # role=general is the generic head of "…, for example …" / colon-list --
        # it must NOT become a must_* / may_* symbol (that produced
        # must_make_important_decisions from "make some important decisions").
        if role in ("general", "list_head"):
            return None
        if role in ("antecedent", "exception", "main") and cond:
            try:
                return compile_car_condition(cond, ensure_condition)
            except (ValueError, TypeError, KeyError) as error:
                unsupported.append({"text": str(cond)[:2000], "reason": str(error)[:500]})
                return None
        if role in ("consequent", "example") and act:
            sid = ensure_action(
                act["label"],
                act.get("modality") or "may",
                act.get("symbol_id"),
                act.get("group"),
                ans.get("relation"),
                act.get("action_id"),
            )
            return ref(sid)
        if cond and not act:
            try:
                return compile_car_condition(cond, ensure_condition)
            except (ValueError, TypeError, KeyError) as error:
                unsupported.append({"text": str(cond)[:2000], "reason": str(error)[:500]})
                return None
        if act and not cond:
            sid = ensure_action(
                act["label"],
                act.get("modality") or "may",
                act.get("symbol_id"),
                act.get("group"),
                ans.get("relation"),
                act.get("action_id"),
            )
            return ref(sid)
        if cond and act:
            # mixed root: prefer action as expression; relation handled above
            sid = ensure_action(
                act["label"],
                act.get("modality") or "may",
                act.get("symbol_id"),
                act.get("group"),
                ans.get("relation"),
                act.get("action_id"),
            )
            return ref(sid)
        return None

    def _plain_ref_symbol(e: dict) -> str | None:
        """symbol_id of a bare ref(...) or not_ref(...) Expr, else None.

        Used by the conjunction/list branch below to tell a plain fact
        reference apart from a compound sub-expression (implies/and/or) --
        only plain refs are candidates for the mixed condition+action
        check, since a compound child already carries its own structure.
        """
        if not isinstance(e, dict):
            return None
        if e.get("op") == "ref":
            return e.get("symbol_id")
        if e.get("op") == "not" and isinstance(e.get("arg"), dict) and e["arg"].get("op") == "ref":
            return e["arg"].get("symbol_id")
        return None

    def gather_expr(t_idx: int, node: Any, path: str, role_hint: str = "root") -> dict | None:
        """Thin recording wrapper around _gather_expr_compose.

        Kept separate from the actual composition logic so that logic stays
        exactly as it was (byte-for-byte, same recursive self-calls to this
        wrapper) and the only new behavior is: when node_expr_trace_out was
        passed in, remember what every internal node composed to, keyed the
        same way as job ids elsewhere ("s{t_idx}_{path}"). Leaves are
        skipped -- they're a single atom's own LLM answer, not a
        combination of anything, so there's nothing for a composition
        validator to check them against.
        """
        result = _gather_expr_compose(t_idx, node, path, role_hint)
        if node_expr_trace_out is not None and not node.is_leaf() and result is not None:
            node_expr_trace_out[f"s{t_idx}_{path}"] = {
                "surface": node.surface,
                "type": node.type,
                "path": path,
                "expr": result,
                "leaf_count": count_leaf_nodes(node),
            }
        return result

    def _gather_expr_compose(t_idx: int, node: Any, path: str, role_hint: str = "root") -> dict | None:
        if node.is_leaf():
            ans = leaf_answer(t_idx, path)
            jid = f"s{t_idx}_{path}"
            job = job_by_id.get(jid) or {}
            role = job.get("role") or role_hint
            car_trace.append({
                "id": jid,
                "role": role,
                "discourse": job.get("discourse"),
                "kind": ans.get("kind"),
                "condition": ans.get("condition"),
                "action": ans.get("action"),
                "relation": ans.get("relation"),
            })
            return atom_to_expr(ans, role)

        def child_path(i: int) -> str:
            return f"{path}.{i}" if path else str(i)

        if node.type == "implication" and len(node.children) >= 2:
            ant = gather_expr(t_idx, node.children[0], child_path(0), "antecedent")
            cons = gather_expr(t_idx, node.children[1], child_path(1), "consequent")
            if ant is None or cons is None:
                return None

            rel = relation_from_discourse(
                (node.meta or {}).get("discourse") or (node.connectors[0] if node.connectors else ""),
                (node.meta or {}).get("pattern") or "",
                node.type,
            )
            # necessary (need…before / only if): necessity only, ¬ant -> ¬cons.
            # enables (plain if / because / provided that / as long as): sufficiency only.
            if rel == "prohibits":
                # NOTE: currently unreachable -- relation_from_discourse()
                # (the only assigner of `rel` above) never returns
                # "prohibits" for any input (checked exhaustively; it only
                # yields "exception"/"necessary"/"enables"/None), so this
                # branch cannot fire via the normal discourse-driven path.
                # Fixed defensively anyway, matching relation_expr's
                # "prohibits" guard (see _prohibits_already_negative), in
                # case a future discourse marker (e.g. "is prohibited
                # from") starts mapping here -- but this is NOT confirmed
                # live the way the relation_expr fix (syllo-64) is; no
                # regression test added for it since there's no reachable
                # input to test against real behavior.
                cons_modality = None
                if node.children[1].is_leaf():
                    cons_action = leaf_answer(t_idx, child_path(1)).get("action") or {}
                    cons_modality = cons_action.get("modality")
                return implies(ant, _as_must_not_action_ref(cons, cons_modality))
            if rel == "necessary":
                return record_relation_meta(
                    necessity_implies(ant, cons), rel, ant, cons
                )
            return record_relation_meta(implies(ant, cons), rel, ant, cons)

        if node.type == "exception" and len(node.children) >= 2:
            main = gather_expr(t_idx, node.children[0], child_path(0), "main")
            exc = gather_expr(t_idx, node.children[1], child_path(1), "exception")
            if main is None or exc is None:
                return None
            return implies({"op": "not", "arg": exc}, main)

        child_exprs: list[dict] = []
        for i, ch in enumerate(node.children):
            # elaboration: child 0 is the general claim, 1+ are examples.
            # list: child 0 is the list head, 1+ are the enumerated items.
            child_role = role_hint
            if node.type == "elaboration":
                child_role = "general" if i == 0 else "example"
            elif node.type == "list":
                child_role = "list_head" if i == 0 else "example"
            e = gather_expr(t_idx, ch, child_path(i), child_role)
            if e is not None:
                child_exprs.append(e)
            elif node.type in ("conjunction", "disjunction"):
                unsupported.append({"text": node.surface, "reason": "Boolean operand was not translated"})
                return None
        if not child_exprs:
            return None
        if node.type == "disjunction":
            return {"op": "or", "args": child_exprs}
        if node.type in ("conjunction", "list"):
            # "list" (plain colon-enumeration, no "for example"/"e.g."/
            # "including" connector -- that case is "elaboration", below) is
            # far more often a checklist of jointly-required items
            # ("you must show/provide: A, and B") than a pick-one-example
            # list. Treat it as AND, same as "conjunction" -- dropping every
            # item but the last silently loses a required condition, which
            # is worse than occasionally being too strict on a genuinely
            # disjunctive colon-list (rarer, and usually phrased with an
            # explicit "or" instead, which routes to build_disjunction).
            #
            # But a flat AND that mixes a condition-shaped sibling with an
            # action/outcome-shaped sibling, *at the root* (role_hint ==
            # "root" -- i.e. this conjunction is not itself already sitting
            # inside a real antecedent/consequent pair), almost always
            # encodes an implicit "if X, you Y" that nothing upstream
            # marked as antecedent/consequent -- the clauses only share a
            # parent "and" (for example, an implicit prerequisite paired with
            # a separate obligation); flattening keeps the obligation ref in
            # the AND, and emit_rule_for's per-arg
            # recursion then treats it exactly like a bare, unconditional
            # standalone action leaf and grants it no matter what -- a
            # verified false positive). Restricting to role_hint == "root"
            # matters: the *same* mix of condition-shaped and action-
            # shaped refs is completely normal and correct inside an
            # already-guarded consequent (e.g. "NOT consulted -> unfair
            # dismissal AND may go to tribunal" -- both conjuncts are
            # correctly gated by the real antecedent already; dropping the
            # action ref there was a regression this restriction avoids --
            # this restriction preserves the common guarded-action shape).
            #
            # We don't have enough information to know the sibling
            # condition is really *this* action's guard (and a weak/near-
            # universal condition wouldn't buy real soundness even if we
            # guessed right), so -- consistent with the hedge-
            # cue policy in emit_rule_for below -- drop the action ref(s)
            # from the flat AND rather than either granting them
            # unconditionally or inventing a guard we can't stand behind.
            # The symbol stays a declaration only; Phase 3 abstains instead
            # of proving a grant the evidence didn't actually establish as
            # unconditional. Conjunctions of only conditions, or only
            # actions (genuine standalone multi-part grants), are
            # untouched.
            action_sids = {
                sid for e in child_exprs
                if (sid := _plain_ref_symbol(e)) and sid in action_symbol_ids
            }
            has_condition_sibling = any(
                _plain_ref_symbol(e) not in action_sids for e in child_exprs
            )
            if role_hint == "root" and action_sids and has_condition_sibling:
                suppressed.append({
                    "text": node.surface,
                    "reason": (
                        "action shares a bare 'and' with a condition-shaped "
                        "sibling but nothing marks them as antecedent/"
                        "consequent -- not asserted as an unconditional grant"
                    ),
                })
                child_exprs = [
                    e for e in child_exprs
                    if _plain_ref_symbol(e) not in action_sids
                ]
                if not child_exprs:
                    return None
            return {"op": "and", "args": child_exprs}
        if node.type == "elaboration":
            # Child 0 is the general claim; child 1+ are illustrative
            # examples (see discourse.py's build_for_example docstring).
            # The general claim is the primary FOL content -- an example
            # doesn't add or replace a requirement, so it must not be what
            # survives composition. Using [-1] here silently discarded the
            # real rule and kept only a trailing illustrative clause, which
            # can turn a valid conditional rule into an empty module if only
            # the example survives.
            # composed). [0] is correct.
            return child_exprs[0]
        if node.type == "quantified":
            return child_exprs[0]
        return child_exprs[0]

    def emit_rule_for(t: Any, expr: dict | None) -> None:
        nonlocal rule_n
        if not isinstance(expr, dict):
            return
        op = expr.get("op")
        if op == "implies":
            rule_n += 1
            source_meta = relation_meta_by_expr_id.get(id(expr))
            rule = {
                "rule_id": f"r-{rule_n:03d}",
                "name": t.surface[:80],
                "guard": {"op": "bool", "bool_value": True},
                "assertion": expr,
                "provenance": [{"span_id": span_id, "start": 0, "end": max(0, len(t.surface) - 1)}],
            }
            if source_meta is not None:
                source_relation, source_condition, source_outcome = source_meta
                rule.update({
                    "source_relation": source_relation,
                    "source_condition": source_condition,
                    "source_outcome": source_outcome,
                })
            rules.append(rule)
            return
        if op == "and" and isinstance(expr.get("args"), list):
            for arg in expr["args"]:
                emit_rule_for(t, arg)
            return
        if op == "or" and isinstance(expr.get("args"), list):
            # Top-level disjunction used to be silently dropped, which made
            # every condition vanish and produced either zero rules or a
            # later TRUE→outcome fallback.  Emit one rule per disjunct so
            # alternative eligibility paths remain visible to the verifier.
            for arg in expr["args"]:
                emit_rule_for(t, arg)
            return
        if op == "ref" or (
            op == "not"
            and isinstance(expr.get("arg"), dict)
            and expr["arg"].get("op") == "ref"
        ):
            # A bare top-level negation of a plain ref (not_ref(sid)) was
            # falling through every branch above -- silently dropped, no
            # rule, no error. atom_to_expr already deliberately produces
            # this shape (see the "must_not is already encoded in the
            # symbol_id prefix" comment above) specifically to correct a
            # vocab-normalize collision: when two atoms with the same
            # label text but opposite modality (must vs must_not) get
            # canonicalized to the *same* symbol_id, the must_not side is
            # wrapped in not_ref() instead of getting its own "must_not_"
            # id. That correction is right, but with nothing downstream
            # consuming it, the correcting fact vanished -- exactly the
            # kind of silent gap this whole function exists to avoid.
            # For example, a negative fact about one actor must not collapse
            # onto another actor's positive obligation symbol and then be dropped
            # entirely, leaving the module with zero rules (a hard
            # "empty policy unit" schema-validation crash) once the
            # operators' own unconditional grant was correctly suppressed
            # elsewhere. A negated ref needs exactly the same hedge
            # scrutiny as a plain one (it's still an unconditional claim
            # about the same kind of action/outcome symbol) -- only what
            # gets asserted as the consequent differs (the ref, or its
            # negation), so both shapes share the check below.
            sid = str(
                (expr.get("symbol_id") if op == "ref" else expr["arg"].get("symbol_id"))
                or ""
            )
            # Unconditional TRUE → outcome was a dominant source of
            # false-positive VALID findings when the surface is only a
            # *hedged* or *conditional* permission.  We still want to emit
            # a rule for clear standalone grants / facts (e.g. "You can
            # claim expenses.", "You'll be given all equipment.") so the
            # module is not incomplete.
            #
            # Policy:
            #   • Strong conditionality / soft-hedge cues → suppress
            #     (symbol stays as a declaration only; Phase 3 abstains
            #     instead of proving a free grant that isn't free).
            #   • Bare permission verbs ("you can", "you may") with no
            #     condition cues → emit.  These are real policy statements
            #     on root leaves; dropping them produced incomplete modules
            #     (missing may_claim_* etc.) and downstream false positives
            #     when the question compiler fell back to unrelated sinks.
            if sid in action_symbol_ids and looks_like_outcome_symbol(sid):
                surface_l = (t.surface or "").lower()
                strong_condition_cues = (
                    "if ", "when ", "unless ",
                    "only if", "provided ", "as long as", "provided that",
                    "need ", "need to", "before ",
                    "eligible", "to be eligible",
                    "in some cases", "in certain cases",
                    "it's possible", "it is possible",
                    "may be able", "might be able",
                    "you'll need", "you will need", "you need to",
                    "possible to", "sometimes",
                    "must:", "must;",  # obligation-list framing
                )
                looks_conditional = any(cue in surface_l for cue in strong_condition_cues)
                # " must" alone is too broad (matches factual "you must not
                # be paid" style statements we *do* want as rules).  Only
                # treat " must " as conditional when paired with other
                # condition words.
                if not looks_conditional and " must " in surface_l and any(
                    w in surface_l for w in ("if ", "when ", "unless ", "only ", "before ")
                ):
                    looks_conditional = True
                # "every time" alone is too broad too -- it's ordinary
                # per-occurrence phrasing ("you receive one token every time
                # a device passes inspection") far more often than it's a hedge ("every
                # time you submit, if you meet the criteria..."). Frequency
                # phrases such as "every time" can describe the governed event
                # itself, so treating them as hedges can silently suppress
                # dropping the one rule most directly relevant to the
                # question asked, cascading into a Phase 2b match failure
                # and an avoidable abstain. Same treatment as " must "
                # immediately above: only a hedge when paired with an
                # actual condition word.
                if not looks_conditional and "every time" in surface_l and any(
                    w in surface_l for w in ("if ", "when ", "unless ", "only ", "before ")
                ):
                    looks_conditional = True
                if not looks_conditional and re.search(
                    r"\b(must|should|shall|needs?\s+to|has\s+to|have\s+to|had\s+to)\b",
                    surface_l,
                ):
                    # Bare declarative "SUBJECT must/should/shall VERB." with
                    # no if/when/colon-list at all: the restrictive
                    # subject NP *is* the condition -- "IF a vessel is a
                    # passenger vessel operating on inland waters THEN it
                    # must follow standards" -- but nothing upstream
                    # extracted it as one, since there's no if/colon for
                    # discourse.py to split on and the LLM only reported an
                    # action). GOV.UK's genuine direct-address obligations
                    # are addressed to the reader ("You must ...", "We
                    # will ..."); a sentence whose own grammatical subject
                    # is a third-person category description instead is far
                    # more likely restrictive/definitional than a blanket
                    # grant, so treat it the same as an explicit hedge cue.
                    # "have to"/"has to"/"had to" are the same deontic
                    # obligation as "must"; otherwise "have to" can be missed
                    # by the must|should|shall|need-to alternation and slip
                    # through as an unconditional TRUE->must_pay_gambling_
                    # duties rule -- a verified false positive).
                    subject_is_reader = bool(
                        re.match(r"^\s*(you|your|we|i|there|it)\b", surface_l)
                    )
                    if not subject_is_reader:
                        looks_conditional = True
                if not looks_conditional:
                    rule_n += 1
                    rules.append({
                        "rule_id": f"r-{rule_n:03d}",
                        "name": t.surface[:80],
                        "guard": {"op": "bool", "bool_value": True},
                        "assertion": implies(
                            {"op": "bool", "bool_value": True},
                            expr,
                        ),
                        "provenance": [{"span_id": span_id, "start": 0, "end": max(0, len(t.surface) - 1)}],
                    })
                else:
                    suppressed.append({
                        "text": t.surface,
                        "reason": (
                            "hedged/restrictive obligation with no captured "
                            "guard -- not asserted as an unconditional grant"
                        ),
                    })
            return

        # Root mixed atom with explicit relation but no tree implication:
        # handled when gathering leaves only if parent supplied relation via job

    for t_idx, tree in enumerate(trees):
        # Root self-contained: if leaf with relation field, compile directly.
        # Also covers a quantified sentence ("All X must Y before Z") whose
        # single child is itself such a leaf -- the child carries role="scope"
        # and the same relation/condition/action shape as a root leaf, just
        # one level under the quantified wrapper. Without this, a self-
        # contained conditional inside a quantified sentence would silently
        # lose its condition half (gather_expr's generic "quantified" handling
        # has no visibility into ans["relation"]).
        leaf = tree
        leaf_path = ""
        if tree.type == "quantified" and len(tree.children) == 1 and tree.children[0].is_leaf():
            leaf = tree.children[0]
            leaf_path = "0"
        if leaf.is_leaf():
            ans = leaf_answer(t_idx, leaf_path)
            if ans.get("unsupported"):
                unsupported.append(ans["unsupported"])
                continue
            if tree.type != "quantified" and (ans.get("condition") is not None or ans.get("action") is not None):
                compiled = compose_envelope_from_atoms(
                    [ans], proposal_id=proposal_id, document_id=document_id,
                    span_id=span_id, proposer_id=proposer_id,
                    canonical_condition_id=canonical_condition_id,
                    canonical_action_id=canonical_action_id,
                    canonical_group_id=canonical_group_id,
                    canonical_attribute_id=canonical_attribute_id,
                    display_name_lookup=display_name_lookup)
                for declaration in compiled["declarations"]:
                    sid = declaration.get("symbol_id") or declaration.get("group_id")
                    existing = decls_by_id.get(sid)
                    if existing and existing.get("description") != declaration.get("description"):
                        raise ValueError(f"conflicting declarations for {sid}")
                    decls_by_id[sid] = declaration
                for rule in compiled["rules"]:
                    rule_n += 1
                    rules.append({**rule, "rule_id": f"r-{rule_n:03d}"})
                unsupported.extend(compiled["unsupported_fragments"])
                continue
            # Quantified discourse is a separate legacy extension: its explicit
            # quantifier supplies the relation, never a missing CAR field.
            if tree.type == "quantified" and not ans.get("relation"):
                ans = {**ans, "relation": "enables"}
            if ans.get("condition") and ans.get("action"):
                cid = ensure_condition(ans["condition"]["label"], ans["condition"].get("symbol_id"), ans["condition"].get("group"))
                aid = ensure_action(
                    ans["action"]["label"],
                    ans["action"].get("modality") or "may",
                    ans["action"].get("symbol_id"),
                    ans["action"].get("group"),
                    ans.get("relation"),
                )
                ant = not_ref(cid) if ans["condition"].get("polarity") == "negative" else ref(cid)
                cons = ref(aid)
                if tree.type == "quantified" and tree.meta.get("quantifier") == "some":
                    # "Some X are Y" is a particular (existential), not a
                    # universal, claim -- compiling it the same way as "All
                    # X are Y" (implies(ant, cons), i.e. a RULE that binds
                    # every X, not just the some the source text actually
                    # claimed) silently overclaims universality. Confirmed
                    # across a 66-item SylloQA batch (2026-08-19): every
                    # "Some X are Y" premise in that run compiled to an
                    # unconditional is_X -> must_Y rule. It happened not to
                    # produce a wrong verdict in that batch (the flattened
                    # universal was truth-preserving there), but it's a
                    # latent overclaim the same shape as the (fixed)
                    # prohibits/must_not bug, and it's *also* why recall was
                    # only 25%: 78% of the false negatives were "Some ...
                    # therefore some ..." syllogisms whose existential
                    # conclusion is unprovable from a universal-only module
                    # with no scenario-asserted witness.
                    #
                    # Standard first-order technique instead: Skolemize.
                    # "Some X are Y" licenses introducing one synthetic
                    # witness individual for whom X and Y both hold, as a
                    # PREMISE fact (ant AND cons), not a module RULE. Phase
                    # 2a folds this into the claim's premise (see
                    # _finalize_premise_envelope / PHASE 2a in arc_bench.py),
                    # so any *other* rule this module derives (e.g. "All Y
                    # are Z") applies to that same witness by ordinary
                    # modus ponens, and an existential conclusion ("some Z
                    # are ...") can be checked directly against the witness's
                    # derived facts -- no group/quantifier machinery needed
                    # (GroupDecl's FORALL/EXISTS reduce to a single
                    # (group_id, attribute) check over scenario-supplied
                    # membership and have no cross-group witness identity;
                    # they can't chain "some A are B, all B are C" the way
                    # a shared Skolem witness can).
                    #
                    # Confirmed scope (2026-08-19, hand-built envelopes
                    # through the real compose/verify pipeline, not just
                    # unit-level): sound and working end-to-end (FINDING:
                    # VALID) when the shared middle term stays in the
                    # CONDITION role in both this atom and the connecting
                    # universal rule (e.g. "Some licensed engineers are
                    # inventive problem-solvers" + "All licensed engineers
                    # are professionals" -- "licensed engineer" is the
                    # condition in both). NOT yet sound/complete when the
                    # middle term is this atom's ACTION but the connecting
                    # rule's CONDITION (e.g. "No greedy people are truly
                    # happy" + "Some wealthy people are greedy" -- "greedy"
                    # is a condition there, an action here) or when the
                    # negation lands on this atom's own action modality
                    # while a positive form of the same action is declared
                    # elsewhere ("All good leaders possess empathy" + "Some
                    # politicians do not possess empathy") -- both leave the
                    # witness's fact tied to a *different*, unlinked symbol
                    # (ensure_condition's is_X vs ensure_action's must_X/
                    # must_not_X are separate canonicalization namespaces
                    # with no cross-reference), so Z3 correctly reports
                    # SATISFIABLE_BUT_NOT_ENTAILED rather than an unsound
                    # VALID -- a safe, known gap, not a soundness risk.
                    witness_premise_facts.append({"op": "and", "args": [ant, cons]})
                    if ans.get("unsupported"):
                        unsupported.append(ans["unsupported"])
                    continue
                resolved_mod = (deontic_split(aid) or (None, None))[0] or (
                    ans["action"].get("modality") or "may"
                )
                expr = relation_expr(
                    ant, cons, cid, ans.get("relation"), ans["condition"].get("polarity") or "positive",
                    action_modality=resolved_mod,
                )
                record_relation_meta(expr, ans.get("relation"), ant, cons)
                emit_rule_for(tree, expr)
                if ans.get("unsupported"):
                    unsupported.append(ans["unsupported"])
                continue
            # Defensive fallback, not the primary fix: the atom-extraction
            # prompt (Role -> scope (a), "SCOPE ATOM MISSING HALF ITS
            # CONTENT") now tells the model explicitly to extract BOTH
            # condition and action for exactly this shape ("men are
            # mortal.", "reptiles have fur.", "snakes are reptiles." all hit
            # this branch), but that's still a prompt asking an LLM to do
            # the right thing, not a guarantee -- confirmed pre-fix on the
            # syllo corpus that roughly half of all quantified-categorical
            # clauses composed to zero declarations and zero rules with no
            # trace of why, because whichever single half survived (just a
            # condition, or just an action) has nothing here to pair it
            # with and falls straight through to gather_expr's generic
            # "quantified" handling below, which returns child_exprs[0] --
            # a bare, unlinked ref. Surface the loss instead of letting it
            # stay invisible: if exactly one of condition/action is present
            # on this quantified leaf, note it as suppressed content (same
            # list the hedge-suppression and root-conjunction guards
            # already report through) before falling through to the lossy
            # path, so a human reading the trace can see a rule was
            # attempted here and dropped, not just that the module came up
            # short with no explanation.
            elif tree.type == "quantified" and (ans.get("condition") or ans.get("action")):
                have = "condition" if ans.get("condition") else "action"
                missing = "action" if have == "condition" else "condition"
                have_article = "an" if have == "action" else "a"
                suppressed.append({
                    "text": tree.surface,
                    "reason": (
                        f"quantified categorical clause extracted only {have_article} "
                        f"{have}, no {missing} -- cannot compose into "
                        "a rule linking the quantified category to a predicate; not "
                        "asserted"
                    ),
                })
                # Must `continue`, not just record and fall through: without
                # this, the action-only case still reaches gather_expr's
                # generic "quantified" -> child_exprs[0] -> bare ref below,
                # which emit_rule_for then turns into exactly the
                # unconditional TRUE->action rule this whole fix exists to
                # stop (confirmed by this fix's own test suite catching it
                # -- the diagnostic was firing correctly but the dangerous
                # rule was ALSO still being emitted alongside it until this
                # `continue` was added). The condition-only case doesn't
                # strictly need this (gather_expr's fallback for a bare
                # condition ref never reaches emit_rule_for's unconditional-
                # rule branch, since that branch is gated on
                # action_symbol_ids), but skip it too for both shapes
                # uniformly -- there is nothing left here worth composing
                # either way once it's been recorded as suppressed.
                continue

        expr = gather_expr(t_idx, tree, "")
        emit_rule_for(tree, expr)

    unsupported.extend(suppressed)
    clean_uf = []
    for uf in unsupported:
        if not isinstance(uf, dict):
            continue
        text = uf.get("text") or ""
        reason = uf.get("reason") or "untranslatable"
        if text:
            clean_uf.append({"text": text, "reason": reason})

    def _symbol_ids_in_expr(expr: dict | None, out: set[str]) -> None:
        if not isinstance(expr, dict):
            return
        if expr.get("op") == "ref" and expr.get("symbol_id"):
            out.add(str(expr["symbol_id"]))
        for v in expr.values():
            if isinstance(v, dict):
                _symbol_ids_in_expr(v, out)
            elif isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        _symbol_ids_in_expr(item, out)

    used_ids: set[str] = set()
    for rule in rules:
        for key in ("guard", "assertion"):
            _symbol_ids_in_expr(rule.get(key), used_ids)
        for ex in rule.get("exceptions") or []:
            _symbol_ids_in_expr(ex, used_ids)
    # A symbol referenced only by a Skolem-witness fact (see the "some"
    # quantifier branch above) and by no rule would otherwise look
    # "unreferenced" and get pruned below -- but Phase 2b needs it
    # declared to offer it as a conclusion candidate at all (e.g. "some
    # licensed engineers are inventive problem-solvers" only declares
    # is_inventive_problem_solver here; no rule anywhere asserts it, the
    # witness fact IS its only source of truth).
    for fact in witness_premise_facts:
        _symbol_ids_in_expr(fact, used_ids)

    # Declared factual vocabulary is queryable even without an asserting rule.
    dropped_decls: list[dict] = []
    live_decls = close_action_modalities(
        list(decls_by_id.values()), span_id=span_id,
        action_ids=action_symbol_ids, labels=action_labels,
    )

    # If the envelope would otherwise end up completely empty -- no live
    # declarations, no rules, nothing already reported via clean_uf --
    # PolicyUnitEnvelope.no_silent_empty_output rejects it outright with no
    # explanation of what happened. Two independent things can cause that:
    #   - `suppressed` (above): an action/rule that WAS captured but was
    #     deliberately not asserted (hedge cue, mixed-conjunction check,
    #     negated-ref hedge scrutiny).
    #   - `dropped_decls`: a condition-only atom that was captured but
    #     never used as a guard/antecedent by anything else in the span
    #     (for example, a lone standalone fact or colon-list item with no
    #     governing rule anywhere else in the same evidence span).
    # `suppressed` already carries a more specific, sentence-level
    # explanation (see above) and takes priority when both are present --
    # dropped_decls is only surfaced when suppressed has nothing to say,
    # so a real suppression's explanation doesn't get diluted by also
    # listing every incidentally-orphaned condition it happened to leave
    # behind.
    if not live_decls and not rules and not clean_uf:
        if suppressed:
            seen_text: set[str] = set()
            for s in suppressed:
                if s["text"] not in seen_text:
                    seen_text.add(s["text"])
                    clean_uf.append(s)
        elif dropped_decls:
            for d in dropped_decls:
                label = d.get("name") or d.get("symbol_id") or "extracted fact"
                clean_uf.append({
                    "text": str(label),
                    "reason": (
                        "Extracted as a standalone fact/condition, but no "
                        "rule in this evidence span uses it as a guard or "
                        "asserts an action/outcome from it -- nothing to "
                        "verify."
                    ),
                })

    return {
        "schema_version": "0.2",
        "proposal_id": proposal_id,
        "proposer_id": proposer_id,
        "document_id": document_id,
        "span_ids": [span_id],
        "declarations": live_decls,
        "rules": rules,
        "ambiguities": detect_ambiguous_same_outcome_sufficiency(rules),
        "unsupported_fragments": clean_uf,
    }




_LINEAGE_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
_LINEAGE_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
    "if", "in", "is", "it", "may", "must", "not", "of", "on", "or", "that", "the",
    "their", "to", "was", "were", "will", "with", "you", "your", "when", "unless",
}


def _lineage_tokens(value: Any) -> set[str]:
    import json as _json
    text = value if isinstance(value, str) else _json.dumps(value, ensure_ascii=False, default=str)
    return {t.lower() for t in _LINEAGE_TOKEN_RE.findall(text or "") if len(t) > 2 and t.lower() not in _LINEAGE_STOP}


def _source_units_with_offsets(source_text: str) -> list[tuple[str, int, int]]:
    """Return conservative source units with exact inclusive offsets.

    The returned quote is always an exact substring of ``source_text``.  Units
    are sentence- or line-sized; this is provenance localization only, never a
    semantic rewrite of the source.
    """
    text = source_text or ""
    if not text:
        return []
    spans: list[tuple[str, int, int]] = []
    for m in re.finditer(r"[^\n.!?]+(?:[.!?]+|(?=\n|$))", text):
        raw = m.group(0)
        left = len(raw) - len(raw.lstrip(" \t\r•*-"))
        right = len(raw.rstrip())
        if right <= left:
            continue
        start = m.start() + left
        end_exclusive = m.start() + right
        quote = text[start:end_exclusive]
        if quote:
            spans.append((quote, start, end_exclusive - 1))
    if not spans and text.strip():
        start = len(text) - len(text.lstrip())
        end_exclusive = len(text.rstrip())
        spans.append((text[start:end_exclusive], start, end_exclusive - 1))
    return spans


def _best_source_lineage(atom: dict[str, Any], source_text: str | None) -> tuple[str, int, int] | None:
    """Best exact source unit for one CAR atom, for audit lineage only."""
    if not source_text:
        return None
    atom_tokens = _lineage_tokens(atom)
    action_tokens = _lineage_tokens((atom.get("action") or {}).get("label", "")) if isinstance(atom, dict) else set()
    best: tuple[float, tuple[str, int, int]] | None = None
    for unit in _source_units_with_offsets(source_text):
        unit_tokens = _lineage_tokens(unit[0])
        if not unit_tokens:
            continue
        overlap = len(atom_tokens & unit_tokens)
        action_overlap = len(action_tokens & unit_tokens)
        if not overlap and not action_overlap:
            continue
        overall = overlap / max(1, min(len(atom_tokens), len(unit_tokens)))
        action = action_overlap / max(1, len(action_tokens)) if action_tokens else overall
        score = 0.7 * action + 0.3 * overall
        if best is None or score > best[0]:
            best = (score, unit)
    return best[1] if best is not None else None


def _lineage_fields(atom: dict[str, Any], index: int, source_text: str | None, span_id: str) -> dict[str, Any]:
    relation = str(atom.get("relation") or "")
    fields: dict[str, Any] = {
        "source_atom_index": index,
        "source_transform": f"car:{relation or 'declaration'}",
    }
    quote = atom.get("source_quote")
    if isinstance(quote, str) and quote.strip():
        from app.policy_builder.b0plus import locate_source_quote, PROVENANCE_UNRESOLVED
        located_quote = locate_source_quote(quote, source_text)
        if located_quote is not None:
            q, start, end = located_quote
            fields["source_quote"] = q
            fields["provenance"] = [{"span_id": span_id, "start": start, "end": end}]
            return fields
        fields["source_quote"] = quote.strip()
        fields["provenance_unresolved"] = True
        fields["provenance"] = [{"span_id": span_id, "start": 0, "end": 0}]
        fields["provenance_note"] = PROVENANCE_UNRESOLVED
        return fields
    located = _best_source_lineage(atom, source_text)
    if located is not None:
        quote, start, end = located
        fields["source_quote"] = quote
        fields["provenance"] = [{"span_id": span_id, "start": start, "end": end}]
    return fields


# ---------------------------------------------------------------------------
# Monolithic composition: flat, self-contained CAR atoms, no discourse tree
# ---------------------------------------------------------------------------


_SIMPLE_FACT_NEGATION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Restrict normalization to auxiliaries where deleting ``not`` preserves
    # the same atomic predicate without any verb-inflection guess.  Do not add
    # ``cannot``/``can't`` or ``does not`` here: inability and lexical verb
    # negation need semantic interpretation rather than text surgery.
    (re.compile(r"\b(is|are|was|were)\s+not\s+", re.IGNORECASE), r"\1 "),
    (re.compile(r"\b(has|have|had)\s+not\s+", re.IGNORECASE), r"\1 "),
)


def _normalize_simple_negative_fact_label(label: str) -> tuple[str, bool]:
    """Return a positive-form fact label and whether one simple negation was removed.

    CAR fact identity should not split ``X is Y`` from ``X is not Y`` into two
    unrelated Boolean symbols.  Only syntactically safe auxiliary-negation
    forms are normalized here; everything else is left untouched for the
    extractor/unsupported path rather than guessed deterministically.
    """
    text = re.sub(r"\s+", " ", (label or "").strip())
    for pattern, replacement in _SIMPLE_FACT_NEGATION_PATTERNS:
        normalized, count = pattern.subn(replacement, text, count=1)
        if count:
            return re.sub(r"\s+", " ", normalized).strip(), True
    return text, False


def compile_car_condition(condition: dict, ensure_condition: Callable[..., str]) -> dict:
    """Compile an explicit Boolean condition, preserving typed actor identity."""
    if not isinstance(condition, dict):
        raise ValueError("CAR condition must be an object")
    actor = condition.get("actor", "applicant")
    actor_label = condition.get("actor_label")
    polarity = condition.get("polarity", "positive")
    if polarity not in ("positive", "negative"):
        raise ValueError(f"unsupported condition polarity: {polarity!r}")
    expression = condition.get("expression")
    if expression is not None:
        from app.llm.schemas import ConditionExpression
        expression = ConditionExpression.model_validate(expression).model_dump(exclude_none=True)
        def visit(node: dict, depth: int = 0) -> dict:
            if depth > 64:
                raise ValueError("condition expression exceeds depth limit")
            op = node["op"]
            if op == "fact":
                label, lexically_negative = _normalize_simple_negative_fact_label(node["label"])
                atom = ref(ensure_condition(label, None, None, actor, actor_label))
                return negate_expr(atom) if lexically_negative else atom
            if op == "bool":
                return {"op": "bool", "bool_value": node["bool_value"]}
            if op == "not":
                return {"op": "not", "arg": visit(node["arg"], depth + 1)}
            if op in ("and", "or"):
                return {"op": op, "args": [visit(x, depth + 1) for x in node.get("args", [])]}
            return implies(visit(node["antecedent"], depth + 1), visit(node["consequent"], depth + 1))
        out = visit(expression)
    else:
        label = condition.get("label")
        if not isinstance(label, str) or not label.strip():
            raise ValueError("atomic condition requires a nonempty label")
        normalized_label, lexically_negative = _normalize_simple_negative_fact_label(label)
        out = ref(ensure_condition(
            normalized_label, condition.get("symbol_id"), condition.get("group"),
            actor, actor_label,
        ))
        if lexically_negative:
            out = negate_expr(out)
    return negate_expr(out) if polarity == "negative" else out


def compose_envelope_from_atoms(
    atoms: list[dict], *, proposal_id: str, document_id: str, span_id: str,
    scope_definitions: list[dict] | None = None,
    proposer_id: str = "policyproof",
    source_text: str | None = None,
    canonical_condition_id: Callable[[str], str] = default_condition_id,
    canonical_action_id: Callable[[str, str], str] = default_action_id,
    canonical_group_id: Callable[[str], str] = default_group_id,
    canonical_attribute_id: Callable[[str], str] = default_attribute_id,
    display_name_lookup: Callable[[str], str | None] | None = None,
) -> dict[str, Any]:
    """Compile supported CAR records, retaining diagnostics and declared facts.

    Conditions/guards/exceptions accept explicit Boolean trees. Unsupported,
    non-relational, and malformed units never contribute rules. No rule is
    removed or strengthened based on a guess about the source's intent.
    """
    import json
    from app.policy_builder.condition_scopes import resolve_condition_scopes
    shared_scopes = resolve_condition_scopes(atoms, scope_definitions or [], source_text)
    declarations: dict[str, dict] = {}
    identities: dict[str, tuple] = {}
    action_labels: dict[str, str] = {}
    rules: list[dict] = []
    unsupported: list[dict] = []

    def register(sid: str, identity: tuple, declaration: dict, *, explicit: bool = False) -> str:
        previous = identities.get(sid)
        if previous is not None and previous != identity and not explicit:
            raise ValueError(f"symbol identity collision for {sid!r}")
        if sid not in declarations:
            declarations[sid] = declaration
            identities[sid] = identity
        return sid

    def ensure_group(group: dict | None) -> None:
        if not group:
            return
        role, attribute = group.get("role_label"), group.get("attribute_label")
        if not role or not attribute:
            raise ValueError("group requires role_label and attribute_label")
        gid = group.get("group_id") or canonical_group_id(role)
        aid = group.get("attribute_id") or canonical_attribute_id(attribute)
        if gid in declarations:
            if declarations[gid].get("kind") != "group":
                raise ValueError(f"group identity collides with symbol {gid!r}")
            if aid not in declarations[gid]["attributes"]:
                declarations[gid]["attributes"].append(aid)
        else:
            declarations[gid] = group_decl(gid, name=role, attributes=[aid],
                                           description=f"Members of {role}.", span_id=span_id)

    def ensure_condition(
        label: str, sid: str | None = None, group: dict | None = None,
        actor: str | None = None, actor_label: str | None = None,
    ) -> str:
        ensure_group(group)
        from app.policy_builder.b0plus import normalize_actor, with_actor_in_condition_id

        actor, actor_label = normalize_actor(actor, actor_label)
        explicit = bool(sid) or canonical_condition_id is not default_condition_id
        sid = sid or canonical_condition_id(label)
        sid = with_actor_in_condition_id(sid, actor, actor_label)
        declaration = bool_symbol_decl(
            sid, name=label, description=f"Whether {label}.", span_id=span_id,
            display=display_name_lookup(sid) if display_name_lookup else None)
        if actor != "applicant":
            declaration["actor"] = actor
            if actor_label:
                declaration["actor_label"] = actor_label
        return register(
            sid, ("fact", label.casefold().strip(), actor, actor_label or ""),
            declaration, explicit=explicit,
        )

    def ensure_action(action: dict, relation: str | None) -> str:
        if not isinstance(action.get("label"), str) or not action["label"].strip():
            raise ValueError("action requires a nonempty label")
        modality = action.get("modality")
        if modality not in ("may", "must", "must_not"):
            raise ValueError("supported action requires explicit may, must or must_not")
        ensure_group(action.get("group"))
        label, modality, sid = resolved_action_identity(
            action["label"], modality, relation=relation, symbol_id=action.get("symbol_id"),
            canonical_action_id=canonical_action_id)
        from app.policy_builder.b0plus import (
            with_actor_in_action_id, normalize_actor, actor_from_symbol_id,
        )
        actor, actor_label = normalize_actor(action.get("actor"), action.get("actor_label"))
        sid = with_actor_in_action_id(sid, actor, actor_label)
        # Role-binding changes the proposition. Explicitly typed patient and
        # beneficiary must not reuse an unqualified symbol or its modal sibling.
        patient = str(action.get("patient_label") or "").strip().casefold()
        beneficiary = str(action.get("beneficiary_label") or "").strip().casefold()
        if patient or beneficiary:
            suffix = "".join(
                f"__{role}_{slug_label(value)}" for role, value in
                (("patient", patient), ("beneficiary", beneficiary)) if value
            )
            sid += suffix
        declaration = bool_symbol_decl(sid, name=action_display_name(label, modality),
                                      description=f"Whether {modality} {label}.", span_id=span_id,
                                      display=display_name_lookup(sid) if display_name_lookup else None)
        explicit_action_id = (slug_label(str(action.get("action_id") or ""))
                              if action.get("action_id") else "")
        semantic_action_id = explicit_action_id or deontic_split(sid)[1]
        declaration.update(action_id=semantic_action_id, modality=modality)
        if actor != "applicant" or actor_from_symbol_id(sid) != "applicant":
            # Action labels sometimes start with a role word: e.g. an
            # applicant may request a "court review". Its B0-compatible
            # symbol may_court_review looks like a court-scoped action, but
            # is not. Record applicant explicitly rather than guessing.
            declaration["actor"] = actor
            if actor_label:
                declaration["actor_label"] = actor_label
        if action.get("exclusive"):
            declaration["exclusive"] = True
        if patient:
            declaration["patient_label"] = patient
        if beneficiary:
            declaration["beneficiary_label"] = beneficiary
        action_labels[semantic_action_id] = label
        return register(
            sid, ("action", label.casefold().strip(), modality, actor, actor_label or "", patient, beneficiary),
            declaration,
            explicit=bool(action.get("symbol_id")) or canonical_action_id is not default_action_id,
        )

    from app.policy_builder.b0plus import (
        UNATTACHED_EXCEPTION_REASON,
        combine_condition_exprs,
        exclusive_diagnostic,
        fold_conditions,
        label_has_swallowed_scope,
        source_modal_risk,
    )

    pending_exceptions: list[tuple[int, dict, dict]] = []
    rule_by_atom_index: dict[int, dict] = {}
    action_sid_to_rules: dict[str, list[dict]] = {}
    ambiguities: list[dict] = []

    for index, atom in enumerate(atoms):
        if isinstance(atom, dict) and atom.get("unsupported"):
            fragment = atom["unsupported"]
            unsupported.append({"text": str(fragment.get("text") or "unsupported CAR record"),
                                "reason": str(fragment.get("reason") or "unsupported")})
            continue
        # An invalid unit must not leak partially declared symbols or groups.
        import copy
        before, before_ids = copy.deepcopy(declarations), dict(identities)
        try:
            if not isinstance(atom, dict):
                raise ValueError("CAR record must be an object")
            condition_list = fold_conditions(atom)
            action, relation = atom.get("action"), atom.get("relation")
            logic = atom.get("condition_logic") or "all"
            scope_conditions = atom.get("scope_conditions") or []
            if scope_conditions:
                scope_quote = str(atom.get("scope_quote") or "").strip()
                atom_quote = str(atom.get("source_quote") or "").strip()
                if not scope_quote or not atom_quote:
                    raise ValueError("inherited scope requires source_quote and scope_quote")
                if source_text is not None:
                    scope_at = source_text.find(scope_quote)
                    atom_at = source_text.find(atom_quote)
                    if scope_at < 0 or atom_at < 0:
                        raise ValueError("inherited scope quote not found in original source")
                    if scope_at + len(scope_quote) > atom_at:
                        raise ValueError("inherited scope does not precede governed clause")
            if condition_list and action is None and relation is None and atom.get("overrides") is None:
                for cond in condition_list:
                    compile_car_condition(cond, ensure_condition)
                continue  # Declared factual vocabulary; not an asserted fact.
            if relation == "exception" or (
                atom.get("overrides") is not None
                and relation not in ("enables", "necessary", "prohibits", "obligation", "alternative")
            ):
                if not condition_list and not atom.get("exceptions"):
                    raise ValueError("exception clause requires a condition")
                compiled_conds = [
                    compile_car_condition(c, ensure_condition)
                    for c in (condition_list or list(atom.get("exceptions") or []))
                ]
                if scope_conditions:
                    scope_expr = combine_condition_exprs(
                        [compile_car_condition(c, ensure_condition) for c in scope_conditions],
                        atom.get("scope_logic") or "all",
                    )
                    compiled_conds = [combine_condition_exprs(compiled_conds, logic), scope_expr]
                    logic = "all"
                pending_exceptions.append((index, atom, {"conds": compiled_conds, "logic": logic}))
                continue
            if not condition_list or action is None or relation is None:
                raise ValueError("supported norm requires condition, action and explicit relation; use bool true for an unconditional norms")
            if relation not in ("enables", "necessary", "prohibits", "obligation", "alternative", "exception"):
                raise ValueError(f"unsupported relation {relation!r}")
            modal_risk = source_modal_risk(atom)
            if modal_risk:
                unsupported.append({
                    "text": str(atom.get("source_quote") or action.get("label") or "")[:2000],
                    "reason": modal_risk,
                })
                continue
            if isinstance(action, dict) and label_has_swallowed_scope(str(action.get("label") or "")):
                quote = str(atom.get("source_quote") or action.get("label") or "")
                unsupported.append({
                    "text": (quote or str(action.get("label")))[:2000],
                    "reason": "action label contains swallowed scope/restriction; not accepted as an unconditional action",
                })
                continue
            cond_exprs = [compile_car_condition(c, ensure_condition) for c in condition_list]
            ant = combine_condition_exprs(cond_exprs, logic)
            if index in shared_scopes:
                ant = combine_condition_exprs([
                    ant, *[compile_car_condition(c, ensure_condition)
                           for c in shared_scopes[index].conditions],
                ], "all")
            primary = condition_list[0]
            aid = ensure_action(action, relation)
            modality = deontic_split(aid)[0]
            if relation == "alternative":
                ant = ant if primary.get("polarity") == "negative" else negate_expr(ant)
                assertion = implies(ant, ref(aid))
            else:
                assertion = relation_expr(ant, ref(aid), "", relation,
                                          primary.get("polarity", "positive"), modality)
            guard = (compile_car_condition(atom["guard"], ensure_condition)
                     if atom.get("guard") is not None else {"op": "bool", "bool_value": True})
            if scope_conditions:
                scope_expr = combine_condition_exprs(
                    [compile_car_condition(c, ensure_condition) for c in scope_conditions],
                    atom.get("scope_logic") or "all",
                )
                guard = combine_condition_exprs([guard, scope_expr], "all")
            exceptions = [compile_car_condition(e, ensure_condition) for e in atom.get("exceptions", [])]
            name = str(primary.get("label") or "Boolean condition") + " / " + action["label"]
            lineage = _lineage_fields(atom, index, source_text, span_id)
            if lineage.get("provenance_unresolved"):
                ambiguities.append({
                    "ambiguity_id": f"provenance-unresolved-{index+1}",
                    "message": f"provenance_unresolved: quote not found in source for atom {index}",
                    "blocking": False,
                    "provenance": [{"span_id": span_id, "start": 0, "end": 0}],
                })
            if scope_conditions and source_text is not None:
                scope_start = source_text.find(scope_quote)
                scope_ref = {"span_id": span_id, "start": scope_start,
                             "end": scope_start + len(scope_quote)}
                lineage["provenance"] = [scope_ref, *lineage.get("provenance", [])]
            if index in shared_scopes:
                scoped = shared_scopes[index]
                lineage["provenance"] = [
                    {"span_id": span_id, "start": e.start, "end": e.end}
                    for e in (*scoped.evidence, scoped.child)
                ]
                lineage["source_transform"] = "explicit_condition_scope_expansion"
            rule = {"rule_id": f"r-{len(rules)+1:03d}", "name": name,
                    "source_relation": "necessary" if relation == "necessary" else "enables",
                    "source_condition": ant, "source_outcome": ref(aid),
                    "guard": guard, "exceptions": exceptions, "assertion": assertion,
                    "provenance": lineage.get("provenance", [{"span_id": span_id, "start": 0, "end": 0}]),
                    "source_atom_index": lineage["source_atom_index"],
                    "source_quote": lineage.get("source_quote"),
                    "source_transform": lineage["source_transform"]}
            rules.append(rule)
            rule_by_atom_index[index] = rule
            action_sid_to_rules.setdefault(aid, []).append(rule)
            diag = exclusive_diagnostic(action, aid)
            if diag:
                unsupported.append(diag)
        except (ValueError, TypeError, KeyError) as error:
            declarations, identities = before, before_ids
            unsupported.append({"text": json.dumps(atom, ensure_ascii=False, default=str)[:2000],
                                "reason": f"CAR record {index + 1}: {error}"[:500]})

    for index, atom, payload in pending_exceptions:
        compiled_conds: list[dict] = list(payload.get("conds") or [])
        # A single exception clause has one trigger: ALL conditions must
        # hold together (or ANY when explicitly requested). Separate clauses
        # remain independent exceptions and are ORed by the compiler.
        trigger = combine_condition_exprs(compiled_conds, payload.get("logic", "all"))
        targets: list[dict] = []
        overrides = atom.get("overrides")
        if isinstance(overrides, int) and overrides in rule_by_atom_index:
            targets = [rule_by_atom_index[overrides]]
        if not targets and isinstance(atom.get("action"), dict):
            try:
                aid = ensure_action(atom["action"], "enables")
            except (ValueError, TypeError, KeyError):
                aid = None
            if aid:
                targets = list(action_sid_to_rules.get(aid) or [])
        if (not targets and atom.get("overrides") is None
                and atom.get("action") is None and len(rule_by_atom_index) == 1):
            # An actionless exception may unambiguously target the sole rule;
            # a named but different action MUST NOT silently attach to it.
            targets = list(rule_by_atom_index.values())
        if not targets:
            action_label = ""
            taint_sid = ""
            if isinstance(atom.get("action"), dict):
                action_label = str(atom["action"].get("label") or "")
                try:
                    taint_sid = ensure_action(atom["action"], "enables")
                except (ValueError, TypeError, KeyError):
                    taint_sid = ""
            quote = str(atom.get("source_quote") or action_label
                        or json.dumps(atom, ensure_ascii=False, default=str)[:500])
            reason = UNATTACHED_EXCEPTION_REASON
            if taint_sid:
                reason = f"{UNATTACHED_EXCEPTION_REASON}; taints {taint_sid}"
            unsupported.append({"text": quote[:2000], "reason": reason[:500]})
            continue
        for rule in targets:
            existing = list(rule.get("exceptions") or [])
            existing.append(trigger)
            rule["exceptions"] = existing

    return {"schema_version": "0.2", "proposal_id": proposal_id, "proposer_id": proposer_id,
            "document_id": document_id, "span_ids": [span_id],
            "declarations": close_action_modalities(
                list(declarations.values()), span_id=span_id, labels=action_labels),
            "rules": rules,
            "ambiguities": ambiguities, "unsupported_fragments": unsupported}
