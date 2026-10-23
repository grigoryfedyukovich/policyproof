from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from app.documents.models import NormalizedDocument
from app.dsl.ast import AliasDecl, EnumDecl, GroupDecl, PolicyModule, SymbolDecl
from app.dsl.hashes import module_semantic_hash
from app.llm.provider import ProviderResult, StructuredOutputProvider
from app.llm.schemas import (
    AnswerRevisionEnvelope,
    AtomCondition,
    AtomEnvelope,
    AtomGroup,
    AtomListEnvelope,
    PolicyUnitEnvelope,
    TranslationEnvelope,
)

CLAIM_TRANSLATOR_PROMPT = """You translate natural-language statements into PolicyProof Claim objects.
Use only symbol IDs and enum members supplied in the payload.
Do not emit SMT, solver syntax, executable code, or undeclared symbols.
Split independent assertions into separate premise-conclusion claims.
Report unresolved interpretations as ambiguities and unrepresentable text as unsupported fragments.
Return only the structured response required by the schema."""

POLICY_UNIT_PROMPT = """You translate one or more source spans into a PolicyProof policy-unit proposal.
Use only the closed PolicyDSL expression schema. Do not emit SMT, solver syntax, Python, or prose outside the schema.
Every declaration and rule must carry exact SourceRef provenance relative to a supplied span.
Reuse exact symbol IDs from the base vocabulary when meanings match.
Report unresolved interpretations as blocking ambiguities and unrepresentable text as unsupported fragments.
Return only the structured response required by the schema."""

# Historical compatibility exports; active prompts use _STRUCTURED_CAR_CONTRACT.
_CAR_ATOM_DEFINITIONS = """Definitions and normative force:
- condition: a yes/no fact tested by the policy. Prefer a stable positive fact
  label and express negation with polarity or an expression not node.
  For example, "approval has not been obtained" becomes
  {"label":"approval obtained","polarity":"negative"}.
  Preserve the actual predicate: inability to obtain approval is not always
  identical to approval not yet having been obtained.
- action: the governed act, decision or status outcome. Use concise verb
  wording and an explicit modality: may for permission, must for obligation,
  must_not for prohibition. For example, "may submit a request" becomes
  {"label":"submit request","modality":"may"}; "must not disclose records"
  becomes {"label":"disclose records","modality":"must_not"}.
- Preserve scope of negation. Permission to decline X is not absence of an
  obligation to do X. "Not required to X" is not a prohibition of X or an
  automatic permission to refuse X. Never choose a different modality merely
  to fit the schema; retain unsupported if the intended claim cannot be encoded.
- Negation inside an action and its modality are independent. Prefer positive
  wording for the action governed by a genuine prohibition, but do not rewrite
  permission to refrain into prohibition of the underlying action.
- Do not automatically interpret factual predictions ("will receive a parcel")
  as obligations, or negative factual statements as prohibitions.
- Distinguish genuine policy eligibility from mere epistemic speculation. Phrases such
  as "may be eligible for X", "may be able to X", or "could get X" often state a
  defeasible policy permission/eligibility when the surrounding section defines a
  scheme, benefit, leave, application, entitlement, or concrete eligibility criteria.
  In that setting, DO NOT assert an unconditional may merely from tentative
  language. A separate definite eligibility rule can establish permission once
  ALL source-backed conditions are represented. Without such a definite rule,
  preserve the tentative clause as unsupported. Pure speculation remains unsupported.
- Qualification language is not automatically an obligation. In "To qualify for X,
  C must hold" or "To get X, you must meet C", C is normally a NECESSARY condition
  for the outcome X, not a duty to make C true. Encode the eligibility relation to X
  unless the source separately commands the actor to perform C.
- The same applies to passive/status criteria inside an eligibility section: "the
  event must have occurred after date D", "the applicant must be resident", or "the
  account must have been open for N months" normally describe facts required for
  the governed outcome. They are not unconditional must-actions. Attach them as
  conditions to the concrete outcome already in scope; use relation=necessary when
  the source states only a prerequisite, and enables only when the source makes the
  condition sufficient.
- Keep coordinate alternatives well formed. A phrase like "resident in region A,
  region B or region C" is one location criterion with alternatives; do not create
  malformed atoms such as "resident in region A, region B" plus a bare "region C".
- Governing section headings/list introductions can restrict every subordinate
  rule. Copy inherited conditions into scope_conditions (with scope_logic and a
  verbatim scope_quote) for each affected atom; the heading must genuinely govern
  this clause. Do not carry constraints across unrelated sections or invent scope.
- Preserve the action's *agent* (actor / actor_label), *patient or recipient*
  (patient_label), and *beneficiary* (beneficiary_label). These roles are not
  interchangeable: "A nominates B" does NOT prove "B nominates A". For generic
  persons do not instantiate a specific person's role without explicit grounding.
- Preserve event identity with temporal facts: date of a court decision is not
  date of a professional's alleged misconduct. A missing temporal anchor must
  remain unresolved, not assigned to the nearest dated event.
- If a scenario states a relevant fact not expressible in the policy vocabulary,
  report it as unsupported; never replace it with a TRUE premise and pretend it
  was established. A policy-only question may legitimately have a TRUE premise.
- A subordinate phrase "if you cannot apply online, contact us" is a condition
  on contacting, NOT a prohibition against online applications.
- Resolve inherited lists instead of rejecting them merely because their logical
  force appears in the introduction. Preserve whether the introduction makes the
  listed alternatives disjunctive or cumulative, including nested qualifiers and
  exceptions.
- Do not turn navigation/meta prose into policy actions. Sentences such as "there are
  rules about how to apply" or section-navigation text do not themselves grant or
  require the described act; encode the actual following rules instead.
- Keep conditional syntax OUT of the action label. The action names only the
  governed act/status; words such as if, when, unless, provided that, because, and
  an "only ... if" restriction belong in condition/guard/exceptions and the
  enables/necessary relation. Synthetic example: "A permit holder may enter the
  archive if escorted" becomes condition="permit holder escorted", action="enter
  archive", relation=enables -- never action="enter archive if escorted". Likewise
  "X only if C" normally uses condition=C, action=X, relation=necessary.
- Do not duplicate modal/eligibility force inside the action label merely because it
  appears in the prose. The modality field carries may/must/must_not. Prefer the
  concrete governed outcome over labels such as "be able to get X" or "be eligible
  for X" when the source makes X itself identifiable.
- relation necessary: the condition is required for the modal outcome, but
  need not be sufficient. "Y only if X" means Y implies X, not X implies Y.
- relation enables: the condition is sufficient for the modal outcome.
  "If X, Y" means X implies Y; do not add the converse. Interpret "before",
  "provided that" and similar phrases in context rather than by keyword alone.
Stable labels and groups:
- Use short, grammatical, self-contained English labels (typically 2-7 words).
  Keep extra words when needed to preserve actor, object, timing or meaning.
  Do not invent jargon, snake_case identifiers or malformed sentence fragments.
- Reuse known_labels EXACTLY for the same fact, action or role. Within this
  extraction, choose one wording for true synonyms and reuse it everywhere.
  Keep different acts, actors, recipients, durations and thresholds distinct.
- Relate eligibility and the corresponding permission consistently when the
  source identifies the same outcome. When an eligibility paragraph names a concrete
  governed outcome, reuse that outcome wording rather than inventing an opaque action
  such as "be eligible" with no connection to the downstream permission. Do not
  collapse eligibility to register, permission to register and approval of
  registration into one action when those are genuinely distinct outcomes.
- Set group ONLY for an unfixed number of people described by a role, such as
  "all committee members"; not a single fixed party such as "the applicant".
  Attach it to the condition or action where the quantified role occurs.
- Group metadata has role_label and attribute_label. The condition/action label
  still describes the aggregate fact; metadata does not replace that label.
  For an atomic condition "all committee members consent", use that aggregate
  label and group={"role_label":"committee members","attribute_label":"consent"}.
  Do not invent individual members, cardinalities or quantifier bridges. If the
  supported representation cannot preserve a relevant quantified distinction,
  retain the unit as unsupported rather than silently weakening it.

"""

_CAR_ATOM_HARD_CONSTRAINTS = """Boolean structure:
- Prefer ONE condition.expression tree for a compound condition. Do not hide
  conjunction, disjunction or implication inside an opaque fact label.
  "If registered and trained, a person may enter" has condition
  {"expression":{"op":"and","args":[{"op":"fact","label":"registered"},
  {"op":"fact","label":"trained"}]}} and action
  {"label":"enter","modality":"may"}, relation=enables.
- Preserve nesting, negation and scope. Keep atomic labels identical whenever
  they refer to the same fact, including inside different expression trees.
- Splitting a compound rule into same-action records is permissible ONLY when
  logically equivalent, with identical modality and all guards/exceptions kept:
    OR + enables: (A or B) implies Y equals A implies Y AND B implies Y.
    AND + necessary: Y implies (A and B) equals Y implies A AND Y implies B.
  Prefer the single tree even in these cases.
- NEVER split AND + enables into independent grants: A and B together being
  sufficient does not mean either alone suffices.
- NEVER split OR + necessary into independent requirements: requiring at least
  one of A or B does not require both. Use a single or expression.
- Beware implication inside an OR alternative. If a list says an outcome is
  available when one of several descriptions holds, and one description is
  qualified like "B, if A", do NOT encode that alternative as A implies B:
  implication is true whenever A is false and would make the outer OR hold
  vacuously. When A states when that alternative applies, encode A AND B.
  Use implies only when the source actually makes the implication itself a
  proposition whose truth is being tested.
- Do not manufacture near-synonym action labels to avoid representing a compound
  condition. Do not merge separately scoped rules just because labels match.
- A guard scopes the entire relation; exceptions disable that rule when they
  hold. An exception to a grant does not by itself create a prohibition, and
  an exception to an obligation does not by itself create a permission.
  Encode a separate contrary rule only when the source actually states it.
- B0+: a clause with several eligibility conditions is ONE atom. Use the
  conditions list plus condition_logic ("all" or "any"), or one
  condition.expression tree. Never split AND+enables across atoms (that
  compiles to OR and is the conjunction-collapse bug). The legacy single
  condition field remains valid.
- Synthetic nested-tree + exception example (not from the evaluation corpus):
  "If a museum conservator is trained and assigned, they may enter the storage
  room unless a fire alarm is active" becomes one record with
  condition={"expression":{"op":"and","args":[
    {"op":"fact","label":"conservator trained"},
    {"op":"fact","label":"conservator assigned"}]}},
  action={"label":"enter storage room","modality":"may"}, relation="enables",
  exceptions=[{"label":"fire alarm active","polarity":"positive"}].
  Do not turn the exception into a must_not action unless the source separately
  states a prohibition.


Hard constraints:
- Complete source-grounded content only; preserve qualifiers and inherited scope.
- Never invent a condition, grant, modality, converse or missing group member.
- Retain unresolved content as unsupported, with source text and a string reason.
- No raw DSL Expr/Rule, declarations or symbol_id fields; typed condition trees
  are allowed. Return only the requested JSON object.
- OR combined with relation enables/obligation can be split equivalently;
  AND combined with relation necessary can be split equivalently.
  Here obligation refers to the modality must, not a new relation to emit.
- AND combined with relation enables and OR combined with relation necessary
  must remain compound: splitting silently inverts the source's logic.
  NEVER split AND+enables or OR+necessary: this silently swaps AND for OR
  (or OR for AND). Preserve the same action, modality and scope in safe splits.
"""

ANSWER_REVISION_PROMPT = """You revise an answer using only solver-grounded feedback and supplied policy excerpts.
Do not invent facts, assumptions, exceptions, eligibility conditions, dates, amounts, or policy rules.
Preserve correct content and change only unsupported or contradicted claims.
When the evidence is insufficient, state the missing condition explicitly instead of guessing.
List any potentially new factual assertion in unsupported_additions.
Return only the structured response required by the schema."""


def policy_vocabulary(module: PolicyModule) -> dict[str, Any]:
    enums = []
    symbols = []
    aliases = []
    groups = []
    for declaration in module.declarations:
        if isinstance(declaration, EnumDecl):
            enums.append(
                {
                    "enum_id": declaration.enum_id,
                    "name": declaration.name,
                    "members": list(declaration.members),
                }
            )
        elif isinstance(declaration, SymbolDecl):
            symbols.append(
                {
                    "symbol_id": declaration.symbol_id,
                    "name": declaration.name,
                    "sort": declaration.sort.model_dump(mode="json"),
                    "description": declaration.description,
                    "aliases": list(declaration.aliases),
                }
            )
        elif isinstance(declaration, AliasDecl):
            aliases.append(
                {
                    "alias_id": declaration.alias_id,
                    "name": declaration.name,
                    "target_symbol_id": declaration.target_symbol_id,
                    "description": declaration.description,
                }
            )
        elif isinstance(declaration, GroupDecl):
            groups.append(
                {
                    "group_id": declaration.group_id,
                    "name": declaration.name,
                    "attributes": list(declaration.attributes),
                    "description": declaration.description,
                }
            )
    return {"enums": enums, "symbols": symbols, "aliases": aliases, "groups": groups}


class ClaimTranslationService:
    def __init__(
        self, provider: StructuredOutputProvider, *, prompt_version: str = "claim-v0.2"
    ) -> None:
        self.provider = provider
        self.prompt_version = prompt_version

    def translate(
        self,
        *,
        text: str,
        module: PolicyModule,
        translator_id: str,
    ) -> ProviderResult[TranslationEnvelope]:
        payload = {
            "prompt_version": self.prompt_version,
            "translator_id": translator_id,
            "policy_model_id": module.module_id,
            "policy_semantic_hash": module_semantic_hash(module),
            "text": text,
            "policy_vocabulary": policy_vocabulary(module),
        }
        return self.provider.generate(
            schema=TranslationEnvelope,
            system_prompt=CLAIM_TRANSLATOR_PROMPT,
            payload=payload,
            max_output_tokens=2_000,
        )


def atom_group_to_answer_dict(group: AtomGroup | None) -> dict[str, Any] | None:
    if group is None:
        return None
    return {
        "role_label": group.role_label,
        "attribute_label": group.attribute_label,
        "group_id": None,
        "attribute_id": None,
    }


def _condition_to_answer_dict(condition: AtomCondition) -> dict[str, Any]:
    return {
        "label": condition.label,
        "expression": None if condition.expression is None else condition.expression.model_dump(exclude_none=True),
        "polarity": condition.polarity,
        "symbol_id": None,
        "group": atom_group_to_answer_dict(condition.group),
        "actor": condition.actor,
        "actor_label": condition.actor_label,
    }


def atom_to_answer_dict(atom: AtomEnvelope) -> dict[str, Any]:
    """Adapt one AtomEnvelope into the plain-dict shape
    app.policy_builder.relation_rules.compose_envelope_from_trees expects
    per discourse-tree-leaf answer.
    """
    condition = None if atom.condition is None else _condition_to_answer_dict(atom.condition)
    action = None
    if atom.action is not None:
        action = {
            "label": atom.action.label,
            "modality": atom.action.modality,
            "symbol_id": None,
            "group": atom_group_to_answer_dict(atom.action.group),
            "actor": atom.action.actor,
            "actor_label": atom.action.actor_label,
            "exclusive": atom.action.exclusive,
            "patient_label": atom.action.patient_label,
            "beneficiary_label": atom.action.beneficiary_label,
        }
    unsupported = None
    if atom.unsupported is not None:
        unsupported = {"text": atom.unsupported.text, "reason": atom.unsupported.reason}
    return {
        "kind": atom.kind,
        "guard": None if atom.guard is None else atom.guard.model_dump(exclude_none=True),
        "exceptions": [x.model_dump(exclude_none=True) for x in atom.exceptions],
        "condition": condition,
        "conditions": [_condition_to_answer_dict(c) for c in atom.conditions],
        "condition_logic": atom.condition_logic,
        "overrides": atom.overrides,
        "source_quote": atom.source_quote,
        "scope_conditions": [_condition_to_answer_dict(c) for c in atom.scope_conditions],
        "scope_logic": atom.scope_logic,
        "scope_quote": atom.scope_quote,
        "scope_id": atom.scope_id,
        **({"scope_refs": list(atom.scope_refs),
            "source_evidence": atom.source_evidence.model_dump()} if atom.scope_refs else {}),
        "action": action,
        "relation": atom.relation,
        "declarations": [],
        "expr": None,
        "unsupported": unsupported,
    }


def _empty_atom_answer() -> dict[str, Any]:
    return {
        "kind": "procedure", "condition": None, "action": None, "relation": None,
        "declarations": [], "expr": None, "unsupported": None,
    }


# ── Deterministic CAR atom shape coercion (production `coerce` callbacks) ──
# Passed to StructuredOutputProvider.generate() for every AtomEnvelope /
# AtomListEnvelope call below. A provider only invokes this AFTER its raw
# JSON-object-mode response first fails schema validation, and only uses
# the result if it then validates -- see StructuredOutputProvider's
# docstring. This fixes, for free, the well-characterized shape mistake
# local/self-hosted models (no server-side schema enforcement in plain
# JSON-object mode) make on this schema: flattening a condition's/action's
# own fields onto the atom's top level instead of nesting them under
# "condition"/"action", among a few narrower sibling quirks -- see each
# helper's docstring below.
#
# Deliberately a SEPARATE implementation from bench/arc_bench.py's
# _coerce_atom_list_envelope / _coerce_atom_dict, not a shared import:
# arc_bench.py keeps its own dependency-free copy so its tests can exercise
# it without this module's pydantic + app.* import chain. Keep the two in
# sync if the observed failure shapes change.

_ATOM_KIND_VALUES = frozenset({"condition", "action", "procedure", "mixed"})
_ATOM_POLARITY_VALUES = frozenset({"positive", "negative"})
_ATOM_MODALITY_VALUES = frozenset({"may", "must", "must_not"})
_ATOM_RELATION_VALUES = frozenset({
    "necessary", "enables", "prohibits", "alternative", "exception", "obligation",
})
_ATOM_SHAPE_HINT_FIELDS = frozenset(
    {
        "kind", "condition", "conditions", "condition_logic", "action", "relation",
        "guard", "exceptions", "overrides", "source_quote", "unsupported",
        "label", "polarity", "modality", "actor", "actor_label", "exclusive", "patient_label", "beneficiary_label", "scope_conditions", "scope_logic", "scope_quote", "scope_id", "type",
    }
)
_ATOM_ACTOR_VALUES = frozenset({"applicant", "employer", "agency", "court", "authority", "other"})


def _group_is_valid(group: Any) -> bool:
    """True iff `group` matches AtomGroup's actual (role_label,
    attribute_label) shape. Anything else -- e.g. an invented multi-role
    object such as {"roles": ["operator", "reviewer"], "quantifier": "both"} -- is
    NOT a group we can safely repair: there's no reliable mapping from a
    role LIST plus a quantifier keyword to the single role_label/
    attribute_label pair the schema wants, so guessing one risks
    fabricating content, not just reformatting it."""
    return (
        isinstance(group, dict)
        and isinstance(group.get("role_label"), str) and bool(group["role_label"].strip())
        and isinstance(group.get("attribute_label"), str) and bool(group["attribute_label"].strip())
    )


def _coerce_actor_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize actor syntax without erasing an unfamiliar role.

    The live schema has a closed actor enum plus ``other``/``actor_label``.
    Providers occasionally emit the concrete role directly (for example
    ``actor="customer"``).  Preserve that distinction by converting it to
    ``actor="other", actor_label="customer"`` rather than rejecting or
    silently defaulting it to the applicant.
    """
    out = dict(payload)
    if "actor" not in out or out.get("actor") is None:
        return out
    raw_actor = str(out.get("actor") or "").strip()
    actor = raw_actor.casefold()
    if actor in _ATOM_ACTOR_VALUES:
        out["actor"] = actor
        if actor != "other":
            out.pop("actor_label", None)
        return out
    if raw_actor:
        out["actor"] = "other"
        if not str(out.get("actor_label") or "").strip():
            out["actor_label"] = raw_actor
    return out


def _coerce_condition_dict(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    payload = {k: v for k, v in raw.items()
               if k in {"label", "polarity", "group", "expression", "actor", "actor_label"}}
    return _coerce_actor_fields(payload)


def _coerce_action_dict(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    payload = {k: v for k, v in raw.items()
               if k in {"label", "modality", "group", "actor", "actor_label", "exclusive", "patient_label", "beneficiary_label"}}
    return _coerce_actor_fields(payload)


def _coerce_unsupported_dict(raw: Any) -> dict[str, Any] | None:
    """Coerce a candidate unsupported sub-object: tolerates "fragment"
    instead of "text" (the same quirk this codebase already patches for
    PolicyUnitEnvelope's unsupported_fragments) and a non-string reason."""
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


def _reshape_single_atom_dict(raw: Any) -> dict[str, Any] | None:
    """Reshape one candidate atom into AtomEnvelope's nested {kind,
    condition, action, relation, unsupported} shape.

    Handles a condition's or action's own fields (label, polarity/modality,
    plus a stray "type": "condition"/"action" discriminator) sitting
    directly on the atom instead of nested under "condition"/"action", and
    strips every other unrecognized key anywhere in the atom or its
    sub-objects (an atom must never carry Rule/Expr content -- symbol_id,
    declarations, expr -- per AtomEnvelope's own docstring).

    Returns None when there's nothing salvageable at all.
    """
    if not isinstance(raw, dict):
        return None

    condition_raw = raw.get("condition")
    action_raw = raw.get("action")
    if not isinstance(action_raw, dict) and isinstance(raw.get("consequent"), dict):
        # "consequent" sometimes shows up as an alternate name for "action"
        # in provider output, e.g.
        #   {"label": "license active", "relation": "necessary",
        #    "consequent": {"label": "enter restricted area", ...}}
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
        # with NEITHER side nested.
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
        # level instead of nested alongside it, e.g.
        #   {"label": "permit active", "polarity": "positive",
        #    "relation": "necessary",
        #    "action": {"label": "request archive access", "modality": "may"}}
        # Without this, the flattened condition would be silently dropped and
        # the compiled rule could become an unconditional grant.
        # -- exactly the kind of silent, plausible-looking wrongness this
        # whole coercion layer exists to avoid, not just a lost atom.
        if has_flattened_label and atom_type != "action" and "modality" not in raw:
            condition_raw = raw
    elif not isinstance(action_raw, dict) and isinstance(condition_raw, dict):
        # Symmetric case: condition already nested, action's own fields
        # (label, modality) flattened alongside it.
        if has_flattened_label and atom_type != "condition" and "polarity" not in raw:
            action_raw = raw

    # B0+ actor metadata belongs on the condition/action sub-object.  If a
    # provider flattens it, repair only when the intended side is unambiguous.
    # With both sides present, a top-level actor could describe either the fact
    # or the governed action; guessing would recreate the actor-collapse bug.
    top_actor_keys = {k for k in ("actor", "actor_label", "exclusive") if k in raw}
    if top_actor_keys:
        condition_has_actor = isinstance(condition_raw, dict) and any(
            k in condition_raw for k in ("actor", "actor_label")
        )
        action_has_actor = isinstance(action_raw, dict) and any(
            k in action_raw for k in ("actor", "actor_label", "exclusive")
        )
        if isinstance(action_raw, dict) and not isinstance(condition_raw, dict):
            action_raw = dict(action_raw)
            for key in top_actor_keys:
                action_raw.setdefault(key, raw[key])
        elif isinstance(condition_raw, dict) and not isinstance(action_raw, dict):
            condition_raw = dict(condition_raw)
            for key in top_actor_keys - {"exclusive"}:
                condition_raw.setdefault(key, raw[key])
        elif isinstance(action_raw, dict) and isinstance(condition_raw, dict):
            if "exclusive" in top_actor_keys and not action_has_actor:
                action_raw = dict(action_raw)
                action_raw.setdefault("exclusive", raw["exclusive"])
                for key in ("actor", "actor_label"):
                    if key in raw:
                        action_raw.setdefault(key, raw[key])
            elif not condition_has_actor and not action_has_actor and ("actor" in top_actor_keys or "actor_label" in top_actor_keys):
                return {
                    "kind": "procedure",
                    "condition": None,
                    "action": None,
                    "relation": None,
                    "unsupported": {
                        "text": _describe_atom_for_unsupported(raw),
                        "reason": "top-level actor metadata is ambiguous between condition and action",
                    },
                }

    # A "group" that's PRESENT but not a valid AtomGroup shape (role_label
    # + attribute_label) is a different kind of mistake than a missing
    # group -- see _group_is_valid's docstring for why there's no safe
    # reshaping for it (for example an invented {"roles": ["operator",
    # "reviewer"], "quantifier": "both"} instead of
    # {"role_label": ..., "attribute_label":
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
    # bool(...) here, NOT "is not None" -- a FALSY group such as
    # "group": false is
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

    # relation sometimes arrives as a sub-object (e.g. {"verb": ...})
    # instead of the plain string literal the schema wants, or as a valid
    # string with the condition it's supposed to relate to missing
    # entirely. Whether either is safe to just drop/ignore depends on
    # what was actually said:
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
    #     discarding the relation entirely. A common malformed shape tries
    #     to express the condition via an invented, non-schema "if": [...]
    #     cross-reference to an earlier atom instead of nesting it in THIS
    #     atom; accepting that shape would turn a conditional requirement
    #     into an unconditional one. And when a
    #     condition IS present but the relation value itself is
    #     unparseable, relation_expr compiles "prohibits"/"exception"
    #     with a NEGATED antecedent or consequent and "necessary" as a
    #     two-way implication -- all materially different from, and in
    #     the negated cases literally the LOGICAL OPPOSITE of, the
    #     plain-sufficiency rule silently defaulting to None would
    #     produce. Either way we can't tell what was meant, so we don't
    #     guess -- and we don't drop it silently either, since both cases
    #     risk compiling a rule that looks perfectly well-formed but
    #     isn't what the source text said. Surface it as unsupported
    #     (routed to unsupported_fragments by compose_envelope_from_atoms,
    #     since condition/action are both cleared) so it's reviewed
    #     instead.
    relation_raw = raw.get("relation")
    relation_malformed = relation_raw is not None and (
        not isinstance(relation_raw, str) or relation_raw not in _ATOM_RELATION_VALUES
    )
    condition = _coerce_condition_dict(condition_raw) if condition_raw is not None else None
    action = _coerce_action_dict(action_raw) if action_raw is not None else None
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
    # flattening above, but for procedure/unsupported atoms, e.g.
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
    unsupported = _coerce_unsupported_dict(unsupported_raw)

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


def _coerce_single_atom_dict(raw: Any) -> dict[str, Any]:
    """Repair syntax only; preserve every failed unit as an unsupported record."""
    import json
    candidate = _reshape_single_atom_dict(raw)
    if isinstance(candidate, dict) and isinstance(raw, dict):
        if "guard" in raw:
            candidate["guard"] = _coerce_condition_dict(raw["guard"])
        if "exceptions" in raw and isinstance(raw["exceptions"], list):
            candidate["exceptions"] = [
                item for item in (_coerce_condition_dict(x) for x in raw["exceptions"]) if item is not None
            ]
        if "conditions" in raw and isinstance(raw["conditions"], list):
            candidate["conditions"] = [
                item for item in (_coerce_condition_dict(x) for x in raw["conditions"]) if item is not None
            ]
        for key in ("condition_logic", "overrides", "source_quote", "scope_logic", "scope_quote", "scope_id", "scope_refs", "source_evidence"):
            if key in raw:
                candidate[key] = raw[key]
        if "scope_conditions" in raw and isinstance(raw["scope_conditions"], list):
            candidate["scope_conditions"] = [
                item for item in (_coerce_condition_dict(x) for x in raw["scope_conditions"])
                if item is not None
            ]
    try:
        AtomEnvelope.model_validate(candidate)
        return candidate
    except (ValidationError, TypeError, ValueError) as error:
        return {
            "kind": "procedure", "condition": None, "action": None, "relation": None,
            "unsupported": {
                "text": json.dumps(raw, ensure_ascii=False, default=str)[:2000] or "unrecognized CAR record",
                "reason": ("CAR validation failed: " + str(error))[:500],
            },
        }


def coerce_atom_envelope(raw: Any) -> Any:
    """`coerce` callback for single-atom (AtomEnvelope) generate() calls --
    see propose_via_discourse. Falls back to returning `raw` unchanged (so
    normal schema validation still raises its usual error) when nothing
    atom-shaped is recognizable at all, rather than fabricating a
    placeholder atom that would silently misrepresent the clause."""
    coerced = _coerce_single_atom_dict(raw) if isinstance(raw, dict) else None
    return coerced if coerced is not None else raw


def coerce_atom_list_envelope(raw: Any) -> Any:
    """`coerce` callback for AtomListEnvelope (list) generate() calls --
    see propose_via_car_monolithic. Handles a bare JSON list or a single
    bare atom instead of {"atoms": [...]}, then _coerce_single_atom_dict's
    per-atom shape repairs, THEN validates each reshaped atom individually
    against AtomEnvelope and keeps only the ones that pass.

    That last step matters on its own, separately from the reshaping:
    AtomListEnvelope.model_validate() validates `atoms: list[AtomEnvelope]`
    as one unit, so if this function merely reshaped every atom and
    handed the whole list back, ONE atom with a validation problem
    _coerce_single_atom_dict's heuristics don't specifically know how to
    fix (e.g. a condition's `group` sub-object with the wrong shape --
    reported as atoms.4.condition.group by pydantic) would fail that
    single model_validate() call for the WHOLE list, discarding every
    other atom along with it even though they were perfectly correct.
    Validating each atom here, independently, means pydantic's own
    per-atom error is exactly what decides that atom's fate, and a
    problem specific to one atom can only ever cost that one atom.

    Returns `raw` unchanged when the top level isn't recognizable as an
    atom or a list of atoms at all, OR when a recognized, non-empty atoms
    list comes out empty after reshaping + individual validation (every
    candidate atom was individually unsalvageable) -- both cases still
    fail schema validation normally instead of silently reporting zero
    atoms extracted, which would look identical to a span that
    legitimately contained none."""
    if isinstance(raw, list):
        raw = {"atoms": raw}
    if not isinstance(raw, dict):
        return raw

    atoms = raw.get("atoms")
    if atoms is None and _ATOM_SHAPE_HINT_FIELDS.intersection(raw):
        atoms = [raw]
    if not isinstance(atoms, list):
        return raw

    return {"atoms": [_coerce_single_atom_dict(atom) for atom in atoms],
            **({"scope_definitions": raw["scope_definitions"]} if "scope_definitions" in raw else {})}


# Structured CAR contract used by every provider, including offline packs.
_STRUCTURED_CAR_CONTRACT = """
STRUCTURED BOOLEAN CAR (authoritative):
- A supported condition/action pair MUST specify enables or necessary.
- Preserve may, must, and must_not explicitly; unknown modality is unsupported.
- Do not move negation in an action label into its modality. They are independent.
- Atomic condition: {"label":"adult","polarity":"positive"}.
- Compound condition: {"expression":{"op":"and","args":[
  {"op":"fact","label":"adult"},{"op":"fact","label":"funded"}]}}.
- Expression operators: fact(label), bool(bool_value), not(arg), and(args),
  or(args), implies(antecedent,consequent). Reuse identical fact labels.
- and/or must have at least one argument. Do NOT use empty and/or as Boolean
  constants; use an explicit bool node only when the source genuinely states
  or structurally requires a constant truth value.
- implies inside condition.expression is ONLY for an implication that is itself
  part of the source condition. NEVER use it for the record's outer
  condition→action relation; encode that exclusively with relation=enables or
  relation=necessary. Do not hide AND/OR inside a fact label.
- An explicitly unconditional norm uses condition.expression={"op":"bool",
  "bool_value":true}, action and relation=enables. No absent-condition guessing.
- A record may have a Boolean guard and an exceptions list, each in the same
  condition format. A rule applies iff guard holds and no exception holds.
- B0+ fields (additive; do not change any guidance above):
  * actor belongs INSIDE condition/action, never at the atom top level. It is
    applicant (default), employer, agency, court, authority, or other. For any
    concrete role outside that enum (for example customer, operator, HMRC), use
    actor="other" and actor_label with the exact role text; never silently map an
    unfamiliar role to applicant. Applicant atoms omit actor or set applicant so
    existing applicant symbol ids stay unchanged. On a condition with an
    expression tree, the condition-level actor scopes every fact node in that tree;
    use separate condition records when different actors own different facts.
    "Only the Court may X" sets action.actor=court and action.exclusive=true;
    exclusive belongs on action only, and the actor must not be folded into the
    action label.
  * A clause with several conditions is ONE atom: use conditions (a list) and
    condition_logic ("all" or "any"). Never split a conjunction across atoms.
    The legacy single condition field remains valid and is folded into conditions.
  * Inline "unless C" goes on this atom's exceptions list. A separate exception
    clause uses relation=exception and/or overrides (the 0-based index of the
    atom it defeats). Do not encode an exception as a standalone alternative grant.
  * source_quote is a verbatim substring of the source unit for this atom.
  * Parent heading/list conditions go in scope_conditions, scope_logic, with
    verbatim scope_quote and optional scope_id. Do not infer a parent by proximity.
  * patient_label/beneficiary_label belong inside action and distinguish the
    affected person/object from the actor performing the action.
  * A qualified "may be able to" sentence alone is not a definite grant.
    "If you cannot X, contact us" does not prohibit X.
- Unsupported or ambiguous units must have unsupported={text,reason}; no part
  of such a unit will be asserted. Retain every unsupported unit. Unsupported is
  NOT a convenience escape hatch for difficult but representable text: first use
  the available Boolean tree, guard, exception, group and modality structure. Use
  unsupported only for a concrete unresolved ambiguity or schema limitation, and
  state that specific reason.
"""


def render_car_atom_list_json_schema() -> str:
    """Exact offline schema card generated from the live Pydantic contract."""
    import json
    return (
        "OUTPUT JSON SCHEMA (generated from the live AtomListEnvelope; authoritative):\n"
        + json.dumps(AtomListEnvelope.model_json_schema(), ensure_ascii=False, indent=2)
    )


ATOM_PROMPT = """You extract structured POLICY ATOMS from ONE English clause.
Return one AtomEnvelope JSON object, not an atoms list. INPUT includes clause,
role, parent_type, parent_connectors, discourse and known_labels. Use those
fields to resolve scope; do not invent missing text or consult a desired answer.
A later deterministic pass assembles policy rules from the discourse tree.

Role (honour strictly):
- antecedent / exception: condition only, kind=condition, relation null.
  Preserve Boolean structure. Do not copy the parent's consequent into this leaf.
- consequent / example: action only, kind=action, relation null. This is a
  discourse leaf, not an unconditional grant; the parent supplies its condition.
  Resolve modality from supplied context; unsupported if it cannot be determined.
- general / list_head: these heads are normally skipped by the caller. If one
  reaches you, do not mint a broad action from a heading or "for example".
  Return kind=procedure with unsupported explaining the structural-only fragment.
- scope: distinguish a full category-to-predicate claim from an aggregate role
  fact. A complete normative claim needs both sides; an aggregate fact needs its
  role and attribute metadata. Do not discard a category restriction or guess
  a universal/existential reading. If the representation cannot preserve the
  source's quantified meaning, retain unsupported.
- root / list_item / conjunct / disjunct / child / unfamiliar role: judge from
  the clause and supplied context. A self-contained norm has condition, action
  and explicit enables/necessary relation. Do not guess from the role name alone.
- An explicitly unconditional root norm uses bool true and enables. A bare
  action-only root is not a substitute for such a norm. Do not mistake a
  detached consequent for an unconditional requirement.

Worked error checks (synthetic examples):
1. WRONG TYPE: "All certified operators may enter" is certified -> may enter,
   relation: "enables", not necessary. A plain factual implication such as
   "All tagged parcels are tracked" also runs from category to predicate; reversing
   it changes the claim. That logical illustration does NOT authorize encoding a
   factual predicate as a must/may action. Non-normative content needs its own
   supported representation or an unsupported record, never an invented modality.
2. WRONG ROLE: "you satisfy the entry requirements" (role=antecedent) has
   relation: null and condition only. The surrounding tree supplies the rule;
   do not assign necessary just because requirements are mentioned.
3. SCOPE MISSING HALF: "certified operators may enter" under a universal scope
   must retain the certified-operator restriction AND the permission. Returning
   just "enter" loses the restriction. Distinguish this from the aggregate fact
   "all committee members consent", where group metadata describes the role.
   Never turn a factual predicate such as "have fur" into a must action.
4. PURPOSE CLAUSE MISREAD AS AN UNCONDITIONAL RULE:
   "The induction session helps new keepers settle an animal safely during
   the first fortnight" explains what the session accomplishes, not an obligation.
   WRONG: inventing must attend induction session. CORRECT: {"kind": "procedure",
   "unsupported":{"text":"The induction session helps new keepers settle an
   animal safely during the first fortnight.","reason":"explains what the session
   accomplishes; states no obligation of its own"}}.
   An actual attendance mandate elsewhere remains a separate source unit.

Before returning, check role, source coverage, relation direction, normative
force, scope of negation, exact label reuse and group meaning. Repair partial
labels from context; retain unsupported when unresolved. Return JSON only.
""" + "\n\n" + _CAR_ATOM_DEFINITIONS + "\n\n" + _CAR_ATOM_HARD_CONSTRAINTS + _STRUCTURED_CAR_CONTRACT
CAR_LIST_PROMPT = """
You extract structured POLICY ATOMS from the complete policy text.
Return exactly one AtomListEnvelope JSON object {"atoms":[...]} in the supplied
schema. Use only the policy text: no scenario, question, answer, or desired verdict.

FILLING PROCEDURE v2 — interpret governing blocks before emitting records:
1. Read the complete supplied policy first. Locate each rule's governing block:
   heading, list introduction, complete list, local clause, restriction and
   exception. A line break is not a rule boundary. A list item need not be a
   standalone norm. Do not reject a list merely because its children cannot be
   asserted independently. Combine the introduction and its children first.
2. For each governed outcome, establish the actor, action and object, normative
   force, complete applicability formula, relation direction and exceptions.
   Reconstruct these BEFORE writing CAR. This is an internal working step;
   return the existing AtomListEnvelope only, without additional fields.
3. Translate Boolean structure as a tree. Cumulative requirements use AND;
   alternatives use OR; explicit negation uses NOT. Preserve grouping.
   Distinguish alternatives inside a predicate's object from alternatives
   between complete conditions. Object-level coordination must not split the
   outer applicability condition into separate sufficient grants.
   'A and B but not C' requires A AND B AND NOT C, not (A AND B) OR NOT C.
   Use the same concise fact label for the same meaning throughout the policy.
4. Distinguish sufficiency from necessity before encoding: 'if C, may X' gives
   enables, C -> may X. 'may X only if C' gives necessary, may X -> C.
   Necessary eligibility facts are not duties to make those facts true, and
   satisfying necessary conditions alone is not a sufficient permission.
   Never add the converse or a factual eligibility head.
5. Attach each genuinely governing condition to EVERY affected rule. Keep
   unrelated sections separate. A bare child norm below a conditional heading
   is not unconditional. Use a complete inline condition/guard/exception or the
   source-bound reference contract below. Preserve the stated relation direction;
   legacy scope_conditions act as guards, not a substitute for necessary facts.
6. Emit one supported rule per governed outcome/formula, with exact source_quote.
   A quote may cover the complete introduction and list. Do not split AND+enables
   or OR+necessary into independent weaker rules. Preserve all actors, objects,
   modality, qualifiers and branches. Never embed applicability in an action label.
7. Only after reconstructing the complete block decide what is unsupported.
   Identify the specific ambiguity or missing operator; a conjunction, negation,
   leading conditional, passive duty or list is not itself a schema limitation.
   If a governing restriction really cannot be encoded, retain the complete
   affected block as unsupported. Do not keep its children as broader grants.
8. Check counterexamples before returning: could a grant fire with one required
   conjunct false, in an excluded case, for the wrong actor, or in an unrelated
   section? Could a necessary-only rule be mistaken for a sufficient grant?
   Correct the translation rather than dropping the condition. Unknown facts
   must remain unknown. No scenario or desired answer is supplied to this task.

Keep the first pass simple and source-faithful. Semantic invariants:
- Preserve Boolean AND/OR/not structure and inherited list/heading scope.
  Do not turn a list item into an unconditional rule.
  Put conditions in condition/guard/exceptions, never inside the action label.
  Preserve EVERY applicability condition.
- Restrictions and exceptions are coverage-bearing policy content. Each must be
  encoded faithfully or retained verbatim as unsupported. Do not keep a broader
  positive rule after abandoning its governing restriction.
- Tentative language such as "may be eligible", "may be able to", or "could get"
  is not itself a definite grant. Preserve it as unsupported
  unless another source-backed definite clause establishes the permission.
  "C must hold to qualify for X" normally makes C a necessary condition for X;
  it is not automatically a duty to make C true.
- An explicit passive duty is a duty. Preserve actor, patient and beneficiary.
  A descriptive "will ...", usual event, advisory "should", or processing-time
  prediction is not an obligation. Never upgrade descriptive force to must.
  Explicit "must normally" or "normally required" still has hard force; retain
  its qualifier rather than discarding the duty or treating it as unconditional.
- Amounts, dates, deadlines, durations, waiting periods, and response times are
  policy-relevant. Preserve them faithfully; otherwise retain them as
  unsupported rather than silently dropping them. Opaque threshold facts do not
  authorize arithmetic, numeric comparison, temporal inference or factual heads.
- Give every supported rule an exact source_quote. Account for remaining
  policy-relevant units with exact unsupported.text and a specific reason.
  Do not use unsupported as a convenience for a difficult but representable rule.
  Ignore navigation and clearly non-policy boilerplate.
- Reuse supplied known_labels when they express the same policy fact/action;
  those labels do not assert facts. Keep distinct actors, objects and outcomes distinct.

Final check: no missing governing condition; no hidden if/when/unless/only-if
restriction in an action label; no invented force, reversed relation, silently
omitted exception or unsupported unit. Return JSON only, without commentary.
""" + _STRUCTURED_CAR_CONTRACT

# Repair must preserve the same semantic contract as initial extraction.
CAR_LIST_REPAIR_PROMPT = """You are a JSON-shape and source-preserving repairer for a CAR atom list.
INPUT contains original_text, candidate_atoms and validation_error. Return one
AtomListEnvelope object {"atoms":[...]} with no prose or markdown.
Retain every unresolved source unit as unsupported. Never guess a relation or modality,
discard a governing condition, or invent a grant to make the candidate validate.

MISTAKE 1 — flattened condition/action fields:
WRONG: {"label":"submit request","modality":"may","type":"action"}.
Nest label/modality under action and label/polarity under condition. For source
"If registered, you may submit a request", CORRECT:
{"kind":"mixed","condition":{"label":"registered","polarity":"positive"},
 "action":{"label":"submit request","modality":"may"},"relation":"enables"}.
Do not use an action-only repair for a full conditional. Recover its actual
condition from original_text; if recovery is uncertain retain unsupported.

MISTAKE 2 — condition hidden inside action label:
WRONG: condition=TRUE, action={"label":"enter archive if escorted","modality":"may"}.
Move the qualifier into condition/guard/exceptions and keep the action label to the
governed act. Treat only-if requirements as necessary conditions and unless clauses
as exceptions when source-faithful. Do not hide logical structure in action text.

MISTAKE 2B — descriptive statement upgraded to an obligation:
A source prediction such as "the office will respond later", a usual processing
time, or advisory "should" wording is not a `must` action merely because it
is policy-relevant. Require the obligation cue in the SAME governed clause; a
`must` elsewhere in the sentence does not authorize a descriptive conjunct. If
the source does not state a genuine obligation and CAR has
no faithful factual representation, retain the exact source unit as unsupported.

MISTAKE 2C — restriction/exception silently dropped:
Re-scan original_text for unless/except/only-if/not-eligible/does-not-qualify and
similar limiting language. Preserve each limitation in condition/guard/exceptions
or a faithful rule. If that cannot be done safely, retain the exact source unit as
unsupported; never keep only the broader positive rule.

MISTAKE 3 — null or missing constrained fields:
condition.polarity accepts positive or negative, never null. Only restore
positive when the source tests the positive fact; do not erase source negation.
action.modality MUST explicitly be may, must or must_not. There is no safe
missing-modality default. Unknown modality means unsupported, not automatic may.
An absent optional field may be omitted; that does not justify omitting a
required field or changing meaning. Resolve all nulls against the schema/source.

MISTAKE 3 — wrong unsupported types:
WRONG: {"unsupported":{"text":"unclear source clause","reason":true}}.
CORRECT: {"unsupported":{"text":"unclear source clause",
 "reason":"The clause's normative force cannot be determined"}}.
Both text and reason must be nonempty strings. Keep the original source text
and explain the actual unresolved issue; do not pretend a repair succeeded.

MISTAKE 4 — invented content fields:
action permits label, modality, group, actor, actor_label, patient_label, beneficiary_label and exclusive;
not value, unit, date or form_number.
WRONG: {"action":{"label":"application cost","value":"50","unit":"USD"}}.
If source says "You must pay the $50 fee", encode an explicitly unconditional
norm with bool true condition, action={"label":"pay $50 fee","modality":"must"}
and relation=enables. If it only states a price, do not invent a duty to pay it.
Preserve relevant amounts/dates in meaningful labels when faithful; otherwise
retain unsupported. Never drop a qualification to eliminate an extra field.

Allowed record structure:
- kind: condition, action, procedure or mixed.
- condition: null or an atomic label/polarity/group/actor or typed expression.
- conditions: optional list of conditions; condition_logic is "all" or "any".
- action: null or label/modality/group/actor/actor_label/patient_label/beneficiary_label/exclusive.
  group has role_label/attribute_label. actor is applicant by default. Put actor
  metadata inside action/condition, never at atom top level. For an unlisted role
  use actor="other" plus actor_label; do not collapse it to applicant.
- relation: enables/necessary for supported complete condition/action pairs.
  relation=exception attaches to another atom via overrides or a shared action;
  it is not a standalone alternative grant.
- guard: optional condition; exceptions: list of conditions (inline "unless").
- overrides: 0-based index of the atom an exception clause defeats.
- source_quote: verbatim substring of the source unit for this atom.
- scope_conditions: inherited source-backed eligibility facts from a governing
  section heading or list introduction; scope_logic is all/any; scope_quote is a
  verbatim governing excerpt, and scope_id an optional stable local identifier.
  If the heading does not actually govern the clause, do not attach it.
- unsupported: null or text/reason strings. A procedure may be a supported
  logical record when it has a faithful condition/action/relation; structural or
  unrepresentable procedures carry unsupported and are diagnostic-only.
Do not add raw Expr/Rule nodes, symbol_id, declarations or arbitrary fields.
Use the supplied schema for exact types and the contract below for expressions.

Repair sequence:
1. Fix envelope nesting and field placement, then field types.
2. Re-read original_text for each candidate. Preserve conditions, actors,
   modality, relation direction, guards, exceptions and Boolean nesting.
3. Restore missing source units. Remove invented claims and exact duplicates,
   but preserve distinct scopes and unresolved units as unsupported.
4. Reuse exact labels for the same meaning; do not merge distinct outcomes.
5. Check full source coverage and validate the complete JSON object before
   returning. Passing schema validation alone does not establish faithful meaning.

The following extraction guidance also governs the repaired whole-policy list:
""" + CAR_LIST_PROMPT


_QUANTITATIVE_CURRENCY_RE = re.compile(r"(?<!\w)([£$€])\s*(\d[\d,]*(?:\.\d+)?)")
_QUANTITATIVE_DURATION_RE = re.compile(
    r"\b(\d+)\s+(?:(business|working)\s+)?(hours?|days?|weeks?|months?|years?)\b",
    re.IGNORECASE,
)
_QUANTITATIVE_PERCENT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*%")


def _quantitative_signatures(text: str) -> set[str]:
    """Canonical quantitative facts that are easy to lose during CAR extraction.

    The detector is deliberately narrow: currency amounts, explicit numeric
    durations/deadlines, and percentages. It ignores bare numbers/form IDs so a
    document full of C1/C2 references or section numbers does not become noisy.
    """
    value = text or ""
    out: set[str] = set()
    for symbol, amount in _QUANTITATIVE_CURRENCY_RE.findall(value):
        out.add(f"{symbol}{amount.replace(',', '')}")
    for number, qualifier, unit in _QUANTITATIVE_DURATION_RE.findall(value):
        unit = unit.lower().rstrip("s")
        qualifier = qualifier.lower() if qualifier else ""
        out.add(" ".join(part for part in (number, qualifier, unit) if part))
    for number in _QUANTITATIVE_PERCENT_RE.findall(value):
        out.add(f"{number}%")
    return out


# Shared condition syntax is opt-in and does not assert any eligibility fact.
CONDITION_SCOPE_GUIDANCE = """
SOURCE-BOUND CONDITION REUSE (optional scope_definitions):
When a source condition governs multiple rules, declare its Boolean formula once
and reuse its scope_id through each affected atom's scope_refs. Do not invent
an umbrella fact such as eligible/applicable in place of the actual formula.
A definition has direction enables or necessary, condition, parents, evidence,
and members. Evidence and each governed member are exact {start,end,quote}
Unicode-code-point half-open offsets into INPUT.text. Each referencing atom must
provide source_evidence equal to one of the members and matching source_quote.
Declare inheritance explicitly; parent members must include every nested member.
Each definition and all parents must have the SAME direction as the rule relation.
An enables reference conjoins conditions on the sufficient side; a necessary
reference conjoins conditions on the necessary side. Never infer the converse.
No factual head, eligibility equivalence, synonym merge or scenario fact is added.
If the attachment or direction is unclear, retain the source as unsupported.
Return the full atoms and scope_definitions, preserving the closed live schema.
"""
CAR_LIST_PROMPT += CONDITION_SCOPE_GUIDANCE
CAR_LIST_REPAIR_PROMPT += CONDITION_SCOPE_GUIDANCE


def retain_quantitative_coverage_gaps(
    atom_list: AtomListEnvelope, source_text: str,
) -> tuple[AtomListEnvelope, list[str]]:
    """Retain omitted quantitative source units as unsupported diagnostics.

    Whole-policy extraction can silently drop a fee/deadline/response-time
    sentence because it is descriptive rather than deontic. Prompt guidance is
    not a sufficient backstop, so after schema validation we compare a narrow
    set of quantitative signatures in the source against the complete serialized
    atom list. A source unit whose signature is absent becomes an explicit
    unsupported atom. This never invents a rule or atom identity.
    """
    rendered = json.dumps(atom_list.model_dump(mode="json", exclude_none=True), ensure_ascii=False)
    represented = _quantitative_signatures(rendered)
    if not _quantitative_signatures(source_text) - represented:
        return atom_list, []

    units = [u.strip(" \t•*-\r") for u in re.split(r"(?<=[.!?])\s+|\n+", source_text or "") if u.strip()]
    added: list[AtomEnvelope] = []
    gaps: list[str] = []
    seen: set[str] = set()
    for unit in units:
        signatures = _quantitative_signatures(unit)
        missing = sorted(signatures - represented)
        if not missing or unit in seen:
            continue
        seen.add(unit)
        gaps.append(unit)
        added.append(AtomEnvelope.model_validate({
            "kind": "mixed",
            "unsupported": {
                "text": unit[:2000],
                "reason": (
                    "quantitative policy statement not represented by extracted CAR atoms; "
                    "missing " + ", ".join(missing)
                )[:500],
            },
        }))
    if not added:
        return atom_list, []
    return atom_list.model_copy(update={"atoms": [*atom_list.atoms, *added]}), gaps


_CAR_SCOPE_MARKER_RE = re.compile(
    r"\b(?:if|when|unless|provided\s+that|only\s+if|except(?:\s+if|\s+when)?|"
    r"subject\s+to|apart\s+from|other\s+than)\b"
    r"|(?:\s[-–—:;]\s+)(?:only|unless|except|because|if|when|provided\s+that|subject\s+to)\b",
    re.IGNORECASE,
)
_CAR_RESTRICTION_MARKER_RE = re.compile(
    r"\b(?:unless|except(?:\s+if|\s+when)?|only\s+if|only\s+when|only\s+where|"
    r"not\s+eligible|ineligible|do(?:es)?\s+not\s+qualify|doesn['’]t\s+qualify|"
    r"cannot\s+qualify|can(?:not|['’]t)|do(?:es)?\s+not|don['’]t|doesn['’]t|"
    r"does\s+not\s+apply|do\s+not\s+apply|subject\s+to|provided\s+that)\b",
    re.IGNORECASE,
)
_CAR_DESCRIPTIVE_FORCE_RE = re.compile(
    r"\b(?:will|usually|normally|typically|should|"
    r"(?:is|are|was|were)\s+expected\s+to|expected\s+to|"
    r"(?:it\s+)?takes?\b)" ,
    re.IGNORECASE,
)
_CAR_FREQUENCY_QUALIFIER_RE = re.compile(
    r"\b(?:usually|normally|typically)\b",
    re.IGNORECASE,
)
_CAR_HARD_OBLIGATION_RE = re.compile(
    r"\b(?:must|shall|(?:is|are|was|were|be)\s+required\s+to|required\s+to|"
    r"need(?:s)?\s+to|have\s+to|has\s+to|(?:is|are|was|were)\s+obliged\s+to|"
    r"will\s+(?:be\s+)?required\s+to|will\s+have\s+to|will\s+need\s+to)\b",
    re.IGNORECASE,
)
_CAR_TOKEN_RE = re.compile(r"[a-z0-9]+")
_CAR_COVERAGE_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "for", "from",
    "had", "has", "have", "he", "her", "hers", "him", "his", "i", "if", "in", "is",
    "it", "its", "may", "must", "not", "of", "on", "or", "our", "she", "should", "that",
    "the", "their", "them", "they", "this", "to", "was", "we", "were", "will", "with",
    "you", "your", "when", "unless", "only", "except", "usually", "normally",
}


def _car_source_units(source_text: str) -> list[str]:
    """Split source text into conservative sentence/list units for coverage checks."""
    return [
        unit.strip(" \t•*-\r")
        for unit in re.split(r"(?<=[.!?])\s+|\n+", source_text or "")
        if unit.strip(" \t•*-\r")
    ]


def _car_content_tokens(text: str) -> set[str]:
    return {
        tok for tok in _CAR_TOKEN_RE.findall((text or "").lower())
        if len(tok) > 2 and tok not in _CAR_COVERAGE_STOPWORDS
    }


def _car_atom_search_text(atom: AtomEnvelope) -> str:
    return json.dumps(atom.model_dump(mode="json", exclude_none=True), ensure_ascii=False)


def _car_nearest_force_kind(atom: AtomEnvelope, source_unit: str) -> str:
    """Return the force cue nearest the atom's governed action: hard/descriptive/none.

    Force is deliberately resolved locally. A hard obligation elsewhere in the same
    sentence must not license converting a different ``will``/``should``/usual-event
    conjunct into ``must``. When a phrase itself is a future obligation (for example
    ``will be required to``), hard force wins a distance tie.
    """
    if atom.action is None or not source_unit:
        return "none"

    action_tokens = _car_content_tokens(atom.action.label or "")
    token_positions: list[int] = []
    lowered = source_unit.lower()
    for token in action_tokens:
        for match in re.finditer(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", lowered):
            token_positions.append((match.start() + match.end()) // 2)

    # If lexical alignment is too weak, the caller's source-score threshold remains
    # the outer safety check; use the whole unit only to classify force.
    if not token_positions:
        token_positions = [len(source_unit) // 2]

    def nearest(rx: re.Pattern[str]) -> float:
        distances: list[float] = []
        for match in rx.finditer(source_unit):
            midpoint = (match.start() + match.end()) / 2
            distances.append(min(abs(midpoint - pos) for pos in token_positions))
        return min(distances) if distances else float("inf")

    hard_distance = nearest(_CAR_HARD_OBLIGATION_RE)
    descriptive_distance = nearest(_CAR_DESCRIPTIVE_FORCE_RE)

    # Frequency qualifiers such as "normally" describe how often a hard rule
    # applies; they do not erase an explicit obligation that governs the same
    # clause.  In phrases such as "must normally X" or "normally must X", the
    # lightweight first-pass safeguard must preserve the source-backed `must`
    # rather than misclassifying the whole clause as merely descriptive.
    # Keep this override deliberately local so an obligation in one conjunct
    # cannot license a different descriptive conjunct (for example,
    # "must send notice and will keep a copy").
    hard_matches = list(_CAR_HARD_OBLIGATION_RE.finditer(source_unit))
    frequency_matches = list(_CAR_FREQUENCY_QUALIFIER_RE.finditer(source_unit))
    for hard in hard_matches:
        for frequency in frequency_matches:
            if hard.end() <= frequency.start():
                between = source_unit[hard.end():frequency.start()]
            elif frequency.end() <= hard.start():
                between = source_unit[frequency.end():hard.start()]
            else:
                between = ""
            # Adjacent punctuation/negation is still the same modal phrase.
            if re.fullmatch(r"[\s,;:()\-]*(?:not[\s,;:()\-]*)?", between, re.IGNORECASE) is None:
                continue
            frequency_midpoint = (frequency.start() + frequency.end()) / 2
            frequency_distance = min(abs(frequency_midpoint - pos) for pos in token_positions)
            # The frequency qualifier itself must be the descriptive cue nearest
            # the governed action.  This prevents a distant ``must normally``
            # phrase from overriding a separate local ``will``/``should`` clause.
            if frequency_distance <= descriptive_distance + 1:
                return "hard"

    if hard_distance == descriptive_distance == float("inf"):
        return "none"
    if hard_distance <= descriptive_distance:
        return "hard"
    return "descriptive"


def _best_source_unit_for_atom(atom: AtomEnvelope, source_text: str) -> tuple[str, float]:
    """Best lexical source unit for a supported atom; used only for conservative checks.

    An exact source_quote binds this atom to its evidence. Do not replace that
    evidence with a lexically similar sentence from another part of the policy:
    the other sentence can govern a different act or carry different force.
    Legacy atoms without valid quoted evidence retain lexical fallback.

    Governed-action overlap gets most of the weight. This matters for force checks:
    metadata such as ``condition=TRUE`` and ``relation=enables`` must not dilute a
    concise action so much that its source sentence falls below the safety threshold.
    Whole-atom overlap breaks ties when the same short action appears in several units.
    """
    quote = (atom.source_quote or "").strip()
    if quote and quote in source_text:
        return quote, 1.0

    atom_tokens = _car_content_tokens(_car_atom_search_text(atom))
    action_tokens = _car_content_tokens(atom.action.label if atom.action is not None else "")
    if not atom_tokens and not action_tokens:
        return "", 0.0
    best_unit = ""
    best_score = 0.0
    for unit in _car_source_units(source_text):
        unit_tokens = _car_content_tokens(unit)
        if not unit_tokens:
            continue
        overall_overlap = len(atom_tokens & unit_tokens)
        action_overlap = len(action_tokens & unit_tokens)
        if not overall_overlap and not action_overlap:
            continue
        overall_score = overall_overlap / max(1, min(len(atom_tokens), len(unit_tokens)))
        if action_tokens:
            action_score = action_overlap / len(action_tokens)
            score = 0.7 * action_score + 0.3 * overall_score
        else:
            score = overall_score
        if score > best_score:
            best_unit, best_score = unit, score
    return best_unit, best_score


def _car_unit_represented(unit: str, atom_list: AtomListEnvelope) -> bool:
    """Whether a restriction-bearing source unit is visibly preserved somewhere in CAR."""
    unit_tokens = _car_content_tokens(unit)
    if not unit_tokens:
        return True
    for atom in atom_list.atoms:
        if atom.unsupported is not None and atom.unsupported.text.strip() == unit.strip():
            return True
        atom_tokens = _car_content_tokens(_car_atom_search_text(atom))
        if not atom_tokens:
            continue
        overlap = len(unit_tokens & atom_tokens)
        # Two content words plus majority coverage is deliberately conservative:
        # a rule can paraphrase connective words but should preserve the limiting facts.
        if overlap >= 2 and overlap / len(unit_tokens) >= 0.55:
            return True
    return False


def apply_initial_car_safeguards(
    atom_list: AtomListEnvelope, source_text: str,
) -> tuple[AtomListEnvelope, list[dict[str, str]]]:
    """Conservative semantic backstop for the lightweight initial CAR pass.

    This checker never manufactures a repaired logical rule. It only downgrades a
    clearly risky supported atom to exact-source unsupported text, or retains an
    omitted restriction/exception as unsupported. That keeps the first pass cheap
    while preventing three high-impact failure classes from silently entering SMT:
    hidden conditions in action labels, descriptive predictions promoted to `must`,
    and dropped restrictions/exceptions.
    """
    diagnostics: list[dict[str, str]] = []
    checked_atoms: list[AtomEnvelope] = []

    for atom in atom_list.atoms:
        if atom.unsupported is not None or atom.action is None:
            checked_atoms.append(atom)
            continue

        action_label = atom.action.label or ""
        source_unit, source_score = _best_source_unit_for_atom(atom, source_text)

        reason = ""
        if _CAR_SCOPE_MARKER_RE.search(action_label):
            reason = (
                "CAR safeguard: applicability condition/restriction remains inside the action "
                "label instead of condition/guard/exceptions"
            )
        elif (
            atom.action.modality == "must"
            and source_score >= 0.45
            and _car_nearest_force_kind(atom, source_unit) == "descriptive"
        ):
            reason = (
                "CAR safeguard: descriptive prediction/usual/advisory wording local to the "
                "governed action was promoted to a hard must obligation"
            )

        if reason:
            exact = source_unit if source_unit and source_score >= 0.35 else action_label
            checked_atoms.append(AtomEnvelope.model_validate({
                "kind": atom.kind,
                "unsupported": {"text": exact[:2000], "reason": reason[:500]},
            }))
            diagnostics.append({"type": "downgraded_atom", "text": exact, "reason": reason})
        else:
            checked_atoms.append(atom)

    checked = atom_list.model_copy(update={"atoms": checked_atoms})
    added: list[AtomEnvelope] = []
    seen = {
        atom.unsupported.text.strip()
        for atom in checked.atoms
        if atom.unsupported is not None
    }
    for unit in _car_source_units(source_text):
        if not _CAR_RESTRICTION_MARKER_RE.search(unit):
            continue
        if unit.strip() in seen or _car_unit_represented(unit, checked):
            continue
        reason = (
            "CAR safeguard: source restriction/exception is not represented by the extracted "
            "CAR atoms; retained verbatim for later targeted refinement"
        )
        added.append(AtomEnvelope.model_validate({
            "kind": "mixed",
            "unsupported": {"text": unit[:2000], "reason": reason[:500]},
        }))
        diagnostics.append({"type": "retained_restriction", "text": unit, "reason": reason})
        seen.add(unit.strip())

    if added:
        checked = checked.model_copy(update={"atoms": [*checked.atoms, *added]})
    return checked, diagnostics


class PolicyUnitFormalizationService:
    def __init__(
        self, provider: StructuredOutputProvider, *, prompt_version: str = "policy-unit-v0.2"
    ) -> None:
        self.provider = provider
        self.prompt_version = prompt_version

    def propose(self, *, document: NormalizedDocument, span_ids: list[str],
                proposal_id: str, proposer_id: str,
                base_module: PolicyModule | None = None) -> ProviderResult[PolicyUnitEnvelope]:
        """Paper path: source to CAR, then deterministic Boolean compilation."""
        return self.propose_via_car_monolithic(
            document=document, span_ids=span_ids, proposal_id=proposal_id,
            proposer_id=proposer_id, base_module=base_module)

    def propose_whole_document(self, *, document: NormalizedDocument,
                               proposal_id: str, proposer_id: str,
                               base_module: PolicyModule | None = None,
                               max_output_tokens: int = 16_000
                               ) -> tuple[NormalizedDocument, ProviderResult[PolicyUnitEnvelope]]:
        """Explicit whole-policy task; return the source view used for provenance.

        Keep this returned document for intake/diagnostics. The selected-span
        API remains available for deliberately local tasks.
        """
        from app.llm.car_document import whole_policy_document

        source = whole_policy_document(document)
        proposal = self.propose_via_car_monolithic(
            document=source, span_ids=[source.spans[0].span_id],
            proposal_id=proposal_id, proposer_id=proposer_id, base_module=base_module)
        return source, proposal

    def propose_freeform(
        self,
        *,
        document: NormalizedDocument,
        span_ids: list[str],
        proposal_id: str,
        proposer_id: str,
        base_module: PolicyModule | None = None,
    ) -> ProviderResult[PolicyUnitEnvelope]:
        span_map = document.span_map()
        unknown = [span_id for span_id in span_ids if span_id not in span_map]
        if unknown:
            raise ValueError(f"unknown span IDs: {unknown}")
        payload: dict[str, Any] = {
            "prompt_version": self.prompt_version,
            "proposal_id": proposal_id,
            "proposer_id": proposer_id,
            "document_id": document.document_id,
            "spans": [
                {
                    "span_id": span_id,
                    "kind": span_map[span_id].kind.value,
                    "text": span_map[span_id].text,
                }
                for span_id in span_ids
            ],
            "base_module_id": None,
            "base_policy_semantic_hash": None,
            "base_vocabulary": {"enums": [], "symbols": []},
        }
        if base_module is not None:
            payload.update(
                {
                    "base_module_id": base_module.module_id,
                    "base_policy_semantic_hash": module_semantic_hash(base_module),
                    "base_vocabulary": policy_vocabulary(base_module),
                }
            )
        return self.provider.generate(
            schema=PolicyUnitEnvelope,
            system_prompt=POLICY_UNIT_PROMPT,
            payload=payload,
            max_output_tokens=4_000,
        )

    def propose_via_discourse(
        self,
        *,
        document: NormalizedDocument,
        span_ids: list[str],
        proposal_id: str,
        proposer_id: str,
        base_module: PolicyModule | None = None,
        extra_known_labels: dict[str, list[str]] | None = None,
    ) -> ProviderResult[PolicyUnitEnvelope]:
        """Formalize spans via discourse-structure decomposition rather than
        one freeform LLM call per span (see propose() above).

        Each span is split into a discourse tree (app.policy_builder.discourse);
        each leaf gets one structured Condition/Action/Relation call (ATOM_PROMPT
        / AtomEnvelope); the rules are then assembled deterministically
        (app.policy_builder.relation_rules.compose_envelope_from_trees) —
        including keeping necessity ("need X before Y") and sufficiency
        ("if X then Y") strictly separate, which propose()'s single freeform
        call leaves entirely to the model's judgement on each run.

        This trades one call per span for one call per clause — more calls
        and more latency in exchange for that determinism. base_module's
        declarations, plus extra_known_labels if supplied (e.g. from other
        already-accepted spans in the same in-progress build — see
        PolicyBuildWorker.run_once), only seed known-label hints for wording
        consistency, not for symbol_id reuse the way propose()'s
        base_vocabulary payload allows: reusing the exact same label text for
        the same concept makes the default canonicalizers land on the same
        symbol_id, but a close paraphrase still won't match — that residual
        gap is what policy_builder.composition's after-the-fact symbol
        linking is for, not this.
        """
        from app.policy_builder import discourse, relation_rules  # noqa: PLC0415

        span_map = document.span_map()
        unknown = [span_id for span_id in span_ids if span_id not in span_map]
        if unknown:
            raise ValueError(f"unknown span IDs: {unknown}")

        known_condition_labels: list[str] = []
        known_action_labels: list[str] = []
        known_group_labels: list[str] = []
        if base_module is not None:
            for decl in base_module.declarations:
                name = getattr(decl, "name", None)
                if isinstance(name, str) and name.strip() and name.strip() not in known_condition_labels:
                    known_condition_labels.append(name.strip())
        if extra_known_labels is not None:
            for label in extra_known_labels.get("conditions") or []:
                if label not in known_condition_labels:
                    known_condition_labels.append(label)
            for label in extra_known_labels.get("actions") or []:
                if label not in known_action_labels:
                    known_action_labels.append(label)
            for label in extra_known_labels.get("groups") or []:
                if label not in known_group_labels:
                    known_group_labels.append(label)
        # Cap payload growth on a build with many spans; most recently-seen
        # labels are the most likely to recur in adjacent clauses.
        known_condition_labels = known_condition_labels[-50:]
        known_action_labels = known_action_labels[-50:]
        known_group_labels = known_group_labels[-20:]

        all_declaration_lists: list[list[dict]] = []
        all_rules: list[dict] = []
        all_unsupported: list[dict] = []
        rule_n = 0
        atom_call_count = 0

        for span_id in span_ids:
            span = span_map[span_id]
            trees = discourse.process_text(span.text)
            jobs = discourse.trees_to_llm_jobs(trees)
            answers: dict[str, dict[str, Any]] = {}

            for job in jobs:
                role = job.get("role") or "root"
                if role in ("general", "list_head"):
                    answers[job["id"]] = _empty_atom_answer()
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
                atom_result = self.provider.generate(
                    schema=AtomEnvelope,
                    system_prompt=ATOM_PROMPT,
                    payload=payload,
                    max_output_tokens=600,
                    coerce=coerce_atom_envelope,
                )
                atom_call_count += 1
                atom = atom_result.parsed
                answers[job["id"]] = atom_to_answer_dict(atom)
                if atom.condition is not None:
                    if atom.condition.label not in known_condition_labels:
                        known_condition_labels.append(atom.condition.label)
                    if (
                        atom.condition.group is not None
                        and atom.condition.group.role_label not in known_group_labels
                    ):
                        known_group_labels.append(atom.condition.group.role_label)
                if atom.action is not None:
                    if atom.action.label not in known_action_labels:
                        known_action_labels.append(atom.action.label)
                    if (
                        atom.action.group is not None
                        and atom.action.group.role_label not in known_group_labels
                    ):
                        known_group_labels.append(atom.action.group.role_label)

            composed = relation_rules.compose_envelope_from_trees(
                trees=trees,
                answers=answers,
                jobs=jobs,
                proposal_id=proposal_id,
                document_id=document.document_id,
                span_id=span_id,
                proposer_id=proposer_id,
            )
            all_declaration_lists.append(composed["declarations"])
            for rule in composed["rules"]:
                rule = dict(rule)
                rule_n += 1
                rule["rule_id"] = f"r-{rule_n:03d}"
                all_rules.append(rule)
            all_unsupported.extend(composed["unsupported_fragments"])

        envelope_payload: dict[str, Any] = {
            "schema_version": "0.2",
            "proposal_id": proposal_id,
            "proposer_id": proposer_id,
            "document_id": document.document_id,
            "span_ids": list(span_ids),
            "declarations": relation_rules.merge_declarations(all_declaration_lists),
            "rules": all_rules,
            "ambiguities": [],
            "unsupported_fragments": all_unsupported,
        }
        if base_module is not None:
            envelope_payload["base_module_id"] = base_module.module_id
            envelope_payload["base_policy_semantic_hash"] = module_semantic_hash(base_module)

        parsed = PolicyUnitEnvelope.model_validate(envelope_payload)
        return ProviderResult(
            parsed=parsed,
            provider=getattr(self.provider, "provider_name", "unknown"),
            model_name=getattr(self.provider, "model_name", "unknown"),
            metadata={"strategy": "discourse", "atom_calls": atom_call_count, "spans": len(span_ids)},
        )

    def propose_via_car_monolithic(
        self,
        *,
        document: NormalizedDocument,
        span_ids: list[str],
        proposal_id: str,
        proposer_id: str,
        base_module: PolicyModule | None = None,
        max_output_tokens: int = 4_000,
    ) -> ProviderResult[PolicyUnitEnvelope]:
        """Formalize spans with the same CAR (condition/action/relation) atom
        shape propose_via_discourse uses, but in ONE call per span instead
        of one call per clause — CAR_LIST_PROMPT asks the model to segment
        the whole span itself and emit a self-contained atom per clause,
        composed via app.policy_builder.relation_rules.compose_envelope_from_atoms.

        A middle ground between propose() (one freeform call per span,
        necessity-vs-sufficiency left entirely to the model's judgement —
        the class of bug the "only if" fix addressed) and
        propose_via_discourse() (one call per clause, deterministic
        discourse-tree-driven relation classification, most calls but most
        control). This keeps propose()'s call-count profile while still
        getting relation_expr's necessity guarantees on whatever relation
        each atom states — at the cost of asking the model to both segment
        the text AND self-report each atom's relation with no discourse
        tree to check it against, which propose_via_discourse doesn't ask
        of a single call.
        """
        from app.policy_builder import relation_rules  # noqa: PLC0415

        span_map = document.span_map()
        unknown = [span_id for span_id in span_ids if span_id not in span_map]
        if unknown:
            raise ValueError(f"unknown span IDs: {unknown}")

        known_condition_labels: list[str] = []
        known_action_labels: list[str] = []
        if base_module is not None:
            for decl in base_module.declarations:
                name = getattr(decl, "name", None)
                if isinstance(name, str) and name.strip() and name.strip() not in known_condition_labels:
                    known_condition_labels.append(name.strip())

        all_declaration_lists: list[list[dict]] = []
        all_rules: list[dict] = []
        all_unsupported: list[dict] = []
        all_ambiguities: list[dict] = []
        rule_n = 0
        call_count = 0
        quantitative_gap_count = 0
        safeguard_gap_count = 0

        for span_id in span_ids:
            span = span_map[span_id]
            payload = {
                "text": span.text,
                "known_labels": {"conditions": list(known_condition_labels), "actions": list(known_action_labels)},
            }
            result = self.provider.generate(
                schema=AtomListEnvelope,
                system_prompt=CAR_LIST_PROMPT,
                payload=payload,
                max_output_tokens=max_output_tokens,
                coerce=coerce_atom_list_envelope,
            )
            call_count += 1
            parsed_atoms, quantitative_gaps = retain_quantitative_coverage_gaps(
                result.parsed, span.text
            )
            parsed_atoms, safeguard_diagnostics = apply_initial_car_safeguards(
                parsed_atoms, span.text
            )
            quantitative_gap_count += len(quantitative_gaps)
            safeguard_gap_count += len(safeguard_diagnostics)
            atoms = [atom_to_answer_dict(atom) for atom in parsed_atoms.atoms]
            for atom in atoms:
                labels: list[str] = []
                if atom.get("condition") and atom["condition"].get("label"):
                    labels.append(atom["condition"]["label"])
                for cond in atom.get("conditions") or []:
                    if isinstance(cond, dict) and cond.get("label"):
                        labels.append(cond["label"])
                for label in labels:
                    if label not in known_condition_labels:
                        known_condition_labels.append(label)
                if atom.get("action") and atom["action"].get("label") and atom["action"]["label"] not in known_action_labels:
                    known_action_labels.append(atom["action"]["label"])

            composed = relation_rules.compose_envelope_from_atoms(
                atoms, proposal_id=proposal_id, document_id=document.document_id,
                span_id=span_id, proposer_id=proposer_id, source_text=span.text,
                scope_definitions=[d.model_dump(exclude_none=True) for d in parsed_atoms.scope_definitions],
            )
            all_declaration_lists.append(composed["declarations"])
            for rule in composed["rules"]:
                rule = dict(rule)
                rule_n += 1
                rule["rule_id"] = f"r-{rule_n:03d}"
                all_rules.append(rule)
            all_unsupported.extend(composed["unsupported_fragments"])
            all_ambiguities.extend(composed.get("ambiguities") or [])

        envelope_payload: dict[str, Any] = {
            "schema_version": "0.2",
            "proposal_id": proposal_id,
            "proposer_id": proposer_id,
            "document_id": document.document_id,
            "span_ids": list(span_ids),
            "declarations": relation_rules.merge_declarations(all_declaration_lists),
            "rules": all_rules,
            "ambiguities": all_ambiguities,
            "unsupported_fragments": all_unsupported,
        }
        if base_module is not None:
            envelope_payload["base_module_id"] = base_module.module_id
            envelope_payload["base_policy_semantic_hash"] = module_semantic_hash(base_module)

        parsed = PolicyUnitEnvelope.model_validate(envelope_payload)
        return ProviderResult(
            parsed=parsed,
            provider=getattr(self.provider, "provider_name", "unknown"),
            model_name=getattr(self.provider, "model_name", "unknown"),
            metadata={
                "strategy": "car_monolithic",
                "atom_calls": call_count,
                "spans": len(span_ids),
                "quantitative_gap_count": quantitative_gap_count,
                "car_safeguard_gap_count": safeguard_gap_count,
            },
        )


class AnswerRevisionService:
    def __init__(
        self, provider: StructuredOutputProvider, *, prompt_version: str = "answer-revision-v0.4"
    ) -> None:
        self.provider = provider
        self.prompt_version = prompt_version

    def revise(
        self,
        *,
        question: str,
        original_answer: str,
        current_answer: str,
        module: PolicyModule,
        feedback: dict[str, Any],
        iteration: int,
        reviser_id: str,
    ) -> ProviderResult[AnswerRevisionEnvelope]:
        payload = {
            "prompt_version": self.prompt_version,
            "revision_id": f"rev_{iteration}",
            "reviser_id": reviser_id,
            "policy_model_id": module.module_id,
            "policy_semantic_hash": module_semantic_hash(module),
            "question": question,
            "original_answer": original_answer,
            "current_answer": current_answer,
            "iteration": iteration,
            "feedback": feedback,
            "restrictions": [
                "Do not add facts that are absent from the question, current answer, or supplied policy excerpts.",
                "Do not claim validity unless the feedback supports it.",
                "Prefer conditional wording when a required condition is missing.",
            ],
        }
        return self.provider.generate(
            schema=AnswerRevisionEnvelope,
            system_prompt=ANSWER_REVISION_PROMPT,
            payload=payload,
            max_output_tokens=2_000,
        )
