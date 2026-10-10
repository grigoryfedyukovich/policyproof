"""B0+ structural protections: typed actors, conjunction guards, attached
exceptions, clause provenance, and scope-swallow rejection.

These helpers are deterministic and LLM-free. The composer
(``compose_envelope_from_atoms``) is the only caller that emits rules; the
solver is unchanged. ``apply_exception_default`` runs at premise construction
so ``classical`` vs ``normal-case`` is an explicit, tagged assumption.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Literal

from app.dsl.ast import Claim, Expr, ExprOp, PolicyModule, Rule

Actor = Literal["applicant", "employer", "agency", "court", "authority", "other"]
ACTORS: tuple[str, ...] = ("applicant", "employer", "agency", "court", "authority", "other")
NON_APPLICANT_ACTORS: tuple[str, ...] = ("employer", "agency", "court", "authority", "other")

EXCEPTION_DEFAULTS: tuple[str, ...] = ("classical", "normal-case")

# Aligned with app.llm.services._CAR_SCOPE_MARKER_RE (the production CAR
# safeguard), not the broader proof-trust regex in arc_bench which also
# matches bare only/if/when/before/after. Those tokens are too common in
# legitimate action labels ("vaccinated before 18") to reject at compose
# time; the design's "measure before adopting" step could not run without
# Sep-16 artifacts, so P5 hard-rejects only restriction/exception syntax.
SCOPE_IN_LABEL_RE = re.compile(
    r"\b(?:if|when|unless|provided\s+that|only\s+if|except(?:\s+if|\s+when)?|"
    r"subject\s+to|apart\s+from|other\s+than)\b"
    r"|(?:\s[-–—:;]\s+)(?:only|unless|except|because|if|when|provided\s+that|subject\s+to)\b",
    re.I,
)

# Conservative, local source-language guards; these do not infer missing
# eligibility constraints or attempt to decide what a document means.
TENTATIVE_GRANT_RE = re.compile(
    r"\b(?:may|might)\s+be\s+(?:able\s+to|eligible\s+for)\b|"
    r"\bcould\s+(?:be\s+eligible\s+for|get\b)", re.I,
)
QUALIFIED_PROHIBITION_RE = re.compile(
    r"\b(?:usually|normally|generally|in\s+most\s+cases)\s+"
    r"(?:you\s+|they\s+|the\s+applicant\s+)?(?:cannot|can\s+not|can't)\b",
    re.I,
)
CONDITIONAL_INABILITY_RE = re.compile(
    r"^\s*if\s+(?:you|they|the\s+applicant|a\s+person)\s+cannot\b", re.I,
)


def source_modal_risk(atom: dict[str, Any]) -> str | None:
    """Block demonstrably tentative grants and miscast conditional inability.

    Requires verbatim source_quote evidence; do not guess from action labels.
    """
    quote = str(atom.get("source_quote") or "")
    action = atom.get("action") or {}
    if not isinstance(action, dict):
        return None
    if atom.get("relation") in ("enables", "alternative") and action.get("modality") == "may":
        if TENTATIVE_GRANT_RE.search(quote):
            return "tentative policy language is not a definite permission"
    if action.get("modality") == "must_not":
        if CONDITIONAL_INABILITY_RE.search(quote):
            return "conditional inability is not a source-backed prohibition"
        if QUALIFIED_PROHIBITION_RE.search(quote):
            return "qualified or discretionary prohibition cannot be unconditional"
    return None

UNATTACHED_EXCEPTION_REASON = "exception without attachable target"
PROVENANCE_UNRESOLVED = "provenance_unresolved"
ACTOR_MISMATCH = "actor_mismatch"


def normalize_actor(value: Any, actor_label: Any = None) -> tuple[str, str | None]:
    raw = str(value or "applicant").strip().lower() or "applicant"
    if raw not in ACTORS:
        raw = "other"
    label = None
    if raw == "other":
        text = str(actor_label or "").strip()
        label = text or "other"
    return raw, label


def actor_token(actor: str, actor_label: str | None = None) -> str | None:
    """Token inserted into a non-applicant symbol id, or None for applicant."""
    actor, label = normalize_actor(actor, actor_label)
    if actor == "applicant":
        return None
    if actor == "other":
        from app.policy_builder.relation_rules import slug_label
        slug = slug_label(label or "other") or "other"
        return slug
    return actor


def with_actor_in_action_id(symbol_id: str, actor: str, actor_label: str | None = None) -> str:
    """Applicant ids stay byte-identical; others become ``may_{actor}_{stem}``."""
    from app.dsl.deontic import deontic_split

    token = actor_token(actor, actor_label)
    if not token:
        return symbol_id
    split = deontic_split(symbol_id)
    if split is None:
        if symbol_id.startswith(f"{token}_"):
            return symbol_id
        return f"{token}_{symbol_id}"
    modality, stem = split
    if stem.startswith(f"{token}_"):
        return symbol_id
    return f"{modality}_{token}_{stem}"


def with_actor_in_condition_id(symbol_id: str, actor: str, actor_label: str | None = None) -> str:
    """Applicant fact ids stay unchanged; non-applicant facts retain role identity.

    Default condition ids are ``has_<stem>``.  Insert the actor after ``has_``
    so the original label stem remains readable: ``has_employer_approved``.
    """
    token = actor_token(actor, actor_label)
    if not token:
        return symbol_id
    for prefix in ("has_", "is_"):
        if symbol_id.startswith(prefix):
            stem = symbol_id[len(prefix):]
            if stem.startswith(f"{token}_"):
                return symbol_id
            return f"{prefix}{token}_{stem}"
    if symbol_id.startswith(f"{token}_"):
        return symbol_id
    return f"{token}_{symbol_id}"


def actor_from_symbol_id(symbol_id: str) -> str:
    """Best-effort actor recovered from a B0+ action id. Applicant if unmarked."""
    from app.dsl.deontic import deontic_split

    split = deontic_split(symbol_id)
    stem = split[1] if split else str(symbol_id or "")
    for actor in NON_APPLICANT_ACTORS:
        if actor != "other" and (stem == actor or stem.startswith(f"{actor}_")):
            return actor
    return "applicant"


def actor_from_declaration(decl: Any) -> str:
    value = getattr(decl, "actor", None)
    if value:
        return str(value)
    if isinstance(decl, dict) and decl.get("actor"):
        return str(decl["actor"])
    sid = getattr(decl, "symbol_id", None) or (decl.get("symbol_id") if isinstance(decl, dict) else "")
    return actor_from_symbol_id(str(sid or ""))


def actor_label_from_declaration(decl: Any) -> str | None:
    value = getattr(decl, "actor_label", None)
    if value:
        return str(value)
    if isinstance(decl, dict) and decl.get("actor_label"):
        return str(decl["actor_label"])
    return None


_QUESTION_AUX_RE = re.compile(
    r"^(?:(?:what|when|where|why|how|who)\s+)?"
    r"(?:can|may|must|could|should|does|do|did|is|are|am|will|would|has|have)\s+"
    r"(?P<tail>.+)$",
    re.I,
)

_ROLE_FORMS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(?:(?:the|a|an|my|your|our|this|that)\s+)?(?:local\s+)?courts?\b", re.I), "court"),
    (re.compile(r"^(?:(?:the|a|an|my|your|our|this|that)\s+)?employers?\b", re.I), "employer"),
    (re.compile(r"^(?:(?:the|a|an|my|your|our|this|that)\s+)?(?:employment\s+)?agenc(?:y|ies)\b", re.I), "agency"),
    (re.compile(r"^(?:(?:the|a|an|my|your|our|this|that)\s+)?(?:local\s+)?authorit(?:y|ies)\b", re.I), "authority"),
)


def _question_subject_tail(question_text: str) -> str | None:
    text = re.sub(r"\s+", " ", str(question_text or "").strip())
    match = _QUESTION_AUX_RE.match(text)
    return match.group("tail").strip() if match else None


def question_actor(question_text: str) -> str:
    """Return the explicit subject actor, defaulting to the applicant.

    Matching is anchored to grammatical subject position after the question
    auxiliary.  This accepts singular/plural role forms and ``local authority``
    while ignoring role mentions later in conditions or objects.
    """
    tail = _question_subject_tail(question_text)
    if not tail:
        return "applicant"
    # In causatives, the semantic agent is the person asked to do the act,
    # not the grammatical subject who asks them ("Can I get my friend to...").
    if re.match(r"^i\s+(?:get|ask|have)\s+(?:my|a|the)\s+[\w -]+?\s+to\b", tail, re.I):
        return "other"
    if re.match(r"^(?:i|we|you)\b", tail, flags=re.I):
        return "applicant"
    for pattern, actor in _ROLE_FORMS:
        if pattern.search(tail):
            return actor
    return "applicant"


def _question_subject_matches_label(question_text: str, actor_label: str | None) -> bool:
    """Whether a generic ``other`` actor label is the question subject.

    We deliberately do not search the full question: a label mentioned only in
    a condition/object must not be mistaken for the actor performing the query.
    """
    label = re.sub(r"\s+", " ", str(actor_label or "").strip())
    tail = _question_subject_tail(question_text)
    if not label or not tail:
        return False
    tail = re.sub(r"^(?:(?:the|a|an|my|your|our|this|that)\s+)", "", tail, flags=re.I)
    if re.match(rf"^{re.escape(label)}\b", tail, flags=re.I):
        return True
    return bool(re.match(
        rf"^i\s+(?:get|ask|have)\s+(?:my|a|the)\s+{re.escape(label)}\s+to\b",
        tail, flags=re.I,
    ))



def label_has_swallowed_scope(label: str) -> bool:
    return bool(SCOPE_IN_LABEL_RE.search(label or ""))


def fold_conditions(atom: dict[str, Any]) -> list[dict[str, Any]]:
    """Legacy single ``condition`` folds into ``conditions``. Empty -> []."""
    items: list[dict[str, Any]] = []
    raw_list = atom.get("conditions")
    if isinstance(raw_list, list):
        items.extend(c for c in raw_list if isinstance(c, dict))
    single = atom.get("condition")
    if isinstance(single, dict):
        if not items:
            items.append(single)
        elif single not in items:
            # Keep the legacy field as an extra conjunct when both are present
            # and the list did not already include it.
            items.insert(0, single)
    return items


def combine_condition_exprs(exprs: list[dict], logic: str) -> dict:
    if not exprs:
        return {"op": "bool", "bool_value": True}
    if len(exprs) == 1:
        return exprs[0]
    op = "or" if str(logic or "all").lower() == "any" else "and"
    return {"op": op, "args": exprs}


def locate_source_quote(quote: str | None, source_text: str | None) -> tuple[str, int, int] | None:
    """Locate a verbatim quote using offsets into the original source text.

    ``source_quote`` is an audit artifact, so normalized/collapsed matching must
    never fabricate offsets that index a transformed copy of the source.  A
    non-verbatim quote is therefore unresolved and remains a diagnostic.
    """
    if not quote or not source_text:
        return None
    start = source_text.find(quote)
    if start < 0:
        return None
    return quote, start, start + len(quote)


def collect_symbol_ids(expr: Any) -> set[str]:
    ids: set[str] = set()

    def walk(node: Any) -> None:
        if node is None:
            return
        if isinstance(node, dict):
            if node.get("op") in ("ref",) and node.get("symbol_id"):
                ids.add(str(node["symbol_id"]))
            for key in ("arg", "left", "right", "antecedent", "consequent"):
                walk(node.get(key))
            for item in node.get("args") or ():
                walk(item)
            return
        op = getattr(getattr(node, "op", None), "value", getattr(node, "op", None))
        if op in ("ref", ExprOp.REF) and getattr(node, "symbol_id", None):
            ids.add(str(node.symbol_id))
        for key in ("arg", "left", "right", "antecedent", "consequent"):
            walk(getattr(node, key, None))
        for item in getattr(node, "args", ()) or ():
            walk(item)

    walk(expr)
    return ids


def _as_expr(node: Any) -> Expr:
    if isinstance(node, Expr):
        return node
    return Expr.model_validate(node)


def exception_symbols(module: PolicyModule) -> set[str]:
    out: set[str] = set()
    for rule in module.rules:
        for item in rule.exceptions or ():
            out |= collect_symbol_ids(item)
    return out


def apply_exception_default(
    premise: Expr,
    module: PolicyModule,
    mode: str = "classical",
) -> tuple[Expr, set[str]]:
    """Assume unmentioned exceptions are absent under ``normal-case``.

    ``classical`` (default): leave exception symbols free. A silent scenario
    then fails to entail the grant, which is the sound reading.
    ``normal-case``: conjoin ``Not(exception_expr)`` for each exception the
    premise does not mention. This is an explicit assumption and must be
    tagged on every committed answer.

    Negating the exception *expression* (not merely its symbols) is required
    so a negative-polarity ``unless not C`` is treated as absent by assuming
    ``C``, not by assuming ``¬C`` (which would fire the exception).
    """
    if mode not in EXCEPTION_DEFAULTS:
        raise ValueError(f"unknown exception-default mode: {mode!r}")
    if mode == "classical":
        return premise, set()
    mentioned = collect_symbol_ids(premise)
    extras: list[Expr] = []
    assumed: set[str] = set()
    seen: set[str] = set()
    for rule in module.rules:
        for item in rule.exceptions or ():
            expr = _as_expr(item)
            ids = collect_symbol_ids(expr)
            if not ids or ids & mentioned:
                continue
            key = str(expr.model_dump(mode="json"))
            if key in seen:
                continue
            seen.add(key)
            extras.append(Expr(op=ExprOp.NOT, arg=expr))
            assumed |= ids
    if not extras:
        return premise, set()
    if premise.op == ExprOp.BOOL and premise.bool_value is True:
        new_premise = extras[0] if len(extras) == 1 else Expr(op=ExprOp.AND, args=tuple(extras))
    else:
        new_premise = Expr(op=ExprOp.AND, args=(premise, *extras))
    return new_premise, assumed


def apply_exception_default_to_claim(
    claim: Claim, module: PolicyModule, mode: str = "classical",
) -> tuple[Claim, set[str]]:
    premise, assumed = apply_exception_default(claim.premise, module, mode)
    if not assumed:
        return claim, assumed
    updated = claim.model_copy(update={"premise": premise})
    return updated, assumed


def tainted_action_symbols(unsupported: Iterable[dict[str, Any]] | None) -> dict[str, str]:
    """action symbol_id -> exception text, from unattached-exception fragments."""
    out: dict[str, str] = {}
    for frag in unsupported or ():
        reason = str(frag.get("reason") if isinstance(frag, dict) else getattr(frag, "reason", "") or "")
        text = str(frag.get("text") if isinstance(frag, dict) else getattr(frag, "text", "") or "")
        if UNATTACHED_EXCEPTION_REASON not in reason:
            continue
        # reason suffix: "...; taints may_claim"
        m = re.search(r"taints\s+(\S+)", reason)
        if m:
            out[m.group(1)] = text
    return out


def source_supported_generic_agency(
    question_text: str, *, actor_label: str | None,
    symbol_id: str, module: Any,
) -> bool:
    """Allow an exact generic-agency subject only when the source says so.

    A recruitment agency does not subsume every modelling or entertainment
    agency. Only a source-backed *generic* 'your/the agency' rule for this exact
    sink licenses the otherwise ambiguous generic question subject.
    """
    if not re.match(r"^(?:the|an|your)\s+agency\b", _question_subject_tail(question_text) or "", re.I):
        return False
    if str(actor_label or "").casefold().strip() not in {"recruitment agency", "employment agency"}:
        return False
    for rule in getattr(module, "rules", ()) or ():
        quote = str(getattr(rule, "source_quote", None) or "")
        if not re.search(r"\b(?:your|the|an)\s+agency\b", quote, re.I):
            continue
        asserted = getattr(rule, "source_outcome", None)
        if asserted is not None:
            from app.dsl.deontic import deontic_split
            target_action = deontic_split(symbol_id)
            for source_sid in collect_symbol_ids(asserted):
                source_action = deontic_split(source_sid)
                if (source_sid == symbol_id or
                        (target_action is not None and source_action is not None and
                         target_action[1] == source_action[1])):
                    return True
    return False


_COMPLAINT_WORD_RE = re.compile(r"\bcomplain(?:t|ts|ing)?\b", re.I)
_EXPLICIT_COMPLAINT_EXCLUSION_RE = re.compile(
    r"\b(?:cannot|can\s+not|can't|must\s+not|not\s+allowed\s+to)\s+"
    r"(?:make\s+)?(?:a\s+)?complaint\b|"
    r"\b(?:cannot|can\s+not|can't|must\s+not)\s+complain\b",
    re.I,
)


def unresolved_action_scope_reason(
    conclusion_expr: Any, module: Any, unsupported: Any = None,
) -> str | None:
    """Reject a broad complaint grant with an unlinked source prohibition.

    SAT closure does not automatically attach a prohibition of one complaint
    *subject* to a generic permission over all subjects. Until the CAR states
    explicit ground identity and exclusion applicability, a model-relative
    positive proof is insufficient for release. This checks actual verbatim
    rule provenance, never the benchmark gold label or an unrelated date.
    """
    targets = collect_symbol_ids(conclusion_expr)
    if not any(sid.startswith("may_") and _COMPLAINT_WORD_RE.search(sid.replace("_", " "))
               for sid in targets):
        return None
    for rule in getattr(module, "rules", ()) or ():
        quote = str(getattr(rule, "source_quote", None) or "")
        if not _EXPLICIT_COMPLAINT_EXCLUSION_RE.search(quote):
            continue
        sink = getattr(rule, "source_outcome", None)
        if sink is None:
            continue
        if any(sid.startswith("must_not_") and _COMPLAINT_WORD_RE.search(sid.replace("_", " "))
               for sid in collect_symbol_ids(sink)):
            return (
                "unresolved_action_scope: generic complaint grant has distinct "
                f"source-backed subject exclusion in {getattr(rule, 'rule_id', 'rule')}; "
                "complaint ground and exclusion applicability are not established"
            )
    # A source-grounded ban can be retained as an unsupported CAR fragment,
    # for example when a multi-clause quotation also contains a qualified
    # 'usually cannot' rule. In that case no must_not rule survives the
    # conservative composer, but ignoring the excluded clause would turn a
    # generic complaint permission into an unconditional answer.
    for fragment in unsupported or ():
        quote = str(fragment.get("text", "") if isinstance(fragment, dict)
                    else getattr(fragment, "text", "") or "")
        if _EXPLICIT_COMPLAINT_EXCLUSION_RE.search(quote):
            return (
                "unresolved_action_scope: complaint permission has source-backed "
                "uncompiled exclusions; queried ground and applicability unresolved"
            )
    return None


def actor_mismatch_reason(
    *,
    question_text: str,
    conclusion_expr: Any,
    module: Any,
) -> str | None:
    """Concrete item-local reason, or None if the actors agree."""
    asked = question_actor(question_text)
    decl_by_id: dict[str, Any] = {}
    for decl in getattr(module, "declarations", ()) or ():
        sid = getattr(decl, "symbol_id", None)
        if sid:
            decl_by_id[str(sid)] = decl
    for sid in collect_symbol_ids(conclusion_expr):
        decl = decl_by_id.get(sid)
        sink_actor = actor_from_declaration(decl) if decl is not None else actor_from_symbol_id(sid)
        if decl is not None:
            patient = str(getattr(decl, "patient_label", None) or "").strip().casefold()
            # Explicit question patient "me" binds to applicant; do not
            # silently instantiate a generic "someone" or reverse roles.
            if re.search(r"\b(?:nominate|appoint|recommend)\s+me\b", question_text, re.I):
                if patient and patient not in ("applicant", "me", "myself"):
                    return f"{ACTOR_MISMATCH}: question patient applicant vs sink {sid} patient {patient!r}"
        if sink_actor == "other":
            label = actor_label_from_declaration(decl) if decl is not None else None
            if not (_question_subject_matches_label(question_text, label)
                    or source_supported_generic_agency(
                        question_text, actor_label=label, symbol_id=sid, module=module
                    )):
                return (
                    f"{ACTOR_MISMATCH}: question actor subject does not match "
                    f"sink {sid} actor {label or 'other'!r}"
                )
            continue
        if sink_actor != asked:
            return (
                f"{ACTOR_MISMATCH}: question actor {asked!r} vs sink {sid} actor {sink_actor!r}"
            )
    return None


def unattached_exception_reason(
    *,
    conclusion_expr: Any,
    unsupported: Iterable[dict[str, Any]] | None,
) -> str | None:
    taint = tainted_action_symbols(unsupported)
    if not taint:
        return None
    for sid in collect_symbol_ids(conclusion_expr):
        if sid in taint:
            quote = taint[sid]
            return f"unattached_exception: {quote}" if quote else "unattached_exception"
        # Modal siblings share a stem; a ban/permission of the same action is
        # the same queried act for taint purposes.
        from app.dsl.deontic import deontic_split
        split = deontic_split(sid)
        if split:
            stem = split[1]
            for tainted in taint:
                other = deontic_split(tainted)
                if other and other[1] == stem:
                    quote = taint[tainted]
                    return f"unattached_exception: {quote}" if quote else "unattached_exception"
    return None


def exclusive_diagnostic(action: dict[str, Any], symbol_id: str) -> dict[str, str] | None:
    if not action.get("exclusive"):
        return None
    actor, label = normalize_actor(action.get("actor"), action.get("actor_label"))
    who = label if actor == "other" else actor
    return {
        "text": str(action.get("label") or symbol_id),
        "reason": (
            f"exclusive actor recorded on {symbol_id}: only {who} may perform this act "
            "(v1 does not emit negative rules for other actors)"
        ),
    }


def exception_expr_from_condition(compiled: dict, polarity: str | None) -> dict:
    """Attach ``ref(C)`` (or ``not ref(C)``) as a Rule.exceptions entry.

    ``compiled`` already respects the condition's own polarity field.
    """
    _ = polarity
    return compiled


def assumption_tag(mode: str, assumed_absent: Iterable[str]) -> str:
    assumed = ",".join(sorted(assumed_absent))
    return f"exception_default={mode}; assumed_absent={{{assumed}}}"


def _true_condition(cond: dict[str, Any]) -> bool:
    expr = cond.get("expression") if isinstance(cond, dict) else None
    return isinstance(expr, dict) and expr.get("op") == "bool" and expr.get("bool_value") is True


def compose_b0_collapse(
    atoms: list[dict[str, Any]],
    *,
    proposal_id: str,
    document_id: str,
    span_id: str,
    source_text: str | None = None,
    proposer_id: str = "b0-collapse",
) -> dict[str, Any]:
    """Replay B0 composer mistakes so the explorer can compare encodings.

    Not used in the live B0+ path. Behaviour (verified against the B0 design):

    * a multi-condition atom is split into one rule per condition (OR collapse)
    * ``relation=exception`` becomes a standalone ``implies(¬C, A)``
    * ``Rule.exceptions`` is never populated
    * actor is dropped from symbol ids
    * swallowed-scope labels are accepted
    * provenance is the whole span
    """
    from app.dsl.deontic import deontic_split
    from app.policy_builder.relation_rules import (
        action_display_name,
        bool_symbol_decl,
        close_action_modalities,
        compile_car_condition,
        default_condition_id,
        ref,
        relation_expr,
        resolved_action_identity,
    )

    _ = source_text
    declarations: dict[str, dict] = {}
    action_labels: dict[str, str] = {}
    rules: list[dict] = []
    unsupported: list[dict] = []

    def register(sid: str, declaration: dict) -> str:
        declarations.setdefault(sid, declaration)
        return sid

    def ensure_condition(
        label: str, sid: str | None = None, group: dict | None = None,
        actor: str | None = None, actor_label: str | None = None,
    ) -> str:
        # Historical B0 simulation intentionally ignores typed actors.
        _ = group, actor, actor_label
        sid = sid or default_condition_id(label)
        return register(sid, bool_symbol_decl(
            sid, name=label, description=f"Whether {label}.", span_id=span_id,
        ))

    def ensure_action(action: dict, relation: str | None) -> str:
        label, modality, sid = resolved_action_identity(
            action["label"], action.get("modality"), relation=relation,
            symbol_id=action.get("symbol_id"),
        )
        declaration = bool_symbol_decl(
            sid, name=action_display_name(label, modality),
            description=f"Whether {modality} {label}.", span_id=span_id,
        )
        explicit_action_id = str(action.get("action_id") or "")
        semantic_action_id = explicit_action_id or deontic_split(sid)[1]
        declaration.update(action_id=semantic_action_id, modality=modality)
        action_labels[semantic_action_id] = label
        return register(sid, declaration)

    expanded: list[dict[str, Any]] = []
    last_action: dict | None = None
    for atom in atoms:
        if not isinstance(atom, dict):
            continue
        if atom.get("unsupported"):
            expanded.append(atom)
            continue
        action = atom.get("action") if isinstance(atom.get("action"), dict) else None
        if action:
            last_action = action
        conds = [c for c in fold_conditions(atom) if not _true_condition(c)] or fold_conditions(atom)
        relation = atom.get("relation")
        if relation == "exception" or atom.get("overrides") is not None:
            target = action or last_action
            for cond in conds or [{"expression": {"op": "bool", "bool_value": True}}]:
                expanded.append({
                    "condition": cond,
                    "action": target,
                    "relation": "exception",
                })
            continue
        if len(conds) > 1 and relation in ("enables", "necessary", "prohibits", "obligation", "alternative"):
            for cond in conds:
                clone = dict(atom)
                clone["condition"] = cond
                clone["conditions"] = []
                clone["exceptions"] = []
                clone["condition_logic"] = "all"
                expanded.append(clone)
            continue
        expanded.append(atom)

    for index, atom in enumerate(expanded):
        if atom.get("unsupported"):
            fragment = atom["unsupported"]
            unsupported.append({
                "text": str(fragment.get("text") or "unsupported"),
                "reason": str(fragment.get("reason") or "unsupported"),
            })
            continue
        try:
            conds = fold_conditions(atom)
            action, relation = atom.get("action"), atom.get("relation")
            if not conds or action is None or relation is None:
                raise ValueError("B0 collapse requires condition, action and relation")
            ant = compile_car_condition(conds[0], ensure_condition)
            aid = ensure_action(action, relation)
            modality = deontic_split(aid)[0]
            polarity = conds[0].get("polarity", "positive")
            assertion = relation_expr(ant, ref(aid), "", relation, polarity, modality)
            name = str(conds[0].get("label") or "Boolean condition") + " / " + action["label"]
            rules.append({
                "rule_id": f"b0-r-{len(rules)+1:03d}",
                "name": name,
                "source_relation": "necessary" if relation == "necessary" else "enables",
                "source_condition": ant,
                "source_outcome": ref(aid),
                "guard": {"op": "bool", "bool_value": True},
                "exceptions": [],
                "assertion": assertion,
                "provenance": [{"span_id": span_id, "start": 0, "end": 0}],
                "source_atom_index": index,
                "source_quote": None,
                "source_transform": f"b0-collapse:{relation}",
            })
        except (ValueError, TypeError, KeyError) as error:
            import json
            unsupported.append({
                "text": json.dumps(atom, ensure_ascii=False, default=str)[:2000],
                "reason": f"B0 collapse record {index + 1}: {error}"[:500],
            })

    return {
        "schema_version": "0.2",
        "proposal_id": proposal_id,
        "proposer_id": proposer_id,
        "document_id": document_id,
        "span_ids": [span_id],
        "declarations": close_action_modalities(
            list(declarations.values()), span_id=span_id, labels=action_labels,
        ),
        "rules": rules,
        "ambiguities": [],
        "unsupported_fragments": unsupported,
    }
