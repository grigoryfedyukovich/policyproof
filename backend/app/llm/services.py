from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.documents.models import NormalizedDocument
from app.dsl.ast import AliasDecl, EnumDecl, GroupDecl, PolicyModule, SymbolDecl
from app.dsl.hashes import module_semantic_hash
from app.llm.provider import ProviderResult, StructuredOutputProvider
from app.llm.schemas import (
    AnswerRevisionEnvelope,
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

_CAR_ATOM_DEFINITIONS = """Definitions:
  condition  - a yes/no fact the policy tests (consent obtained, age >= 18, ...).
               Always write label in POSITIVE form; put negation in polarity.
               e.g. clause "you cannot get consent" ->
                 {"label": "consent obtained", "polarity": "negative"}
  action     - the governed permission / obligation / decision / status outcome.
               e.g. "renewing the business license" ->
                 {"label": "renew business license", "modality": "may"}
               Label MUST be positive wording (no leading "not" / "no").
               Put prohibition in modality=must_not, never in the label.
               e.g. "you will not be paid" ->
                 {"label": "be paid", "modality": "must_not"}
               e.g. "you can claim expenses" ->
                 {"label": "claim expenses", "modality": "may"}
               e.g. "you will be given equipment" ->
                 {"label": "receive equipment", "modality": "must"}
  group      - ONLY set when the condition/action is about an UNFIXED NUMBER of
               people by role ("everyone who has parental responsibility", "all
               directors", "any joint tenant"), not a single fixed party ("the
               applicant", "the landlord" stay plain, no group). The label you
               give still describes the AGGREGATE fact; group is extra structure
               attached to it, not a replacement. Set it on whichever side
               (condition or action) the quantified role appears.
  relation   - "necessary" = X is required for Y but may not be enough on its
               own (need X before Y, Y only if X). Does NOT license the
               converse "X is sufficient for Y" - there may be other unstated
               requirements besides X.
               "enables" = X is being treated as sufficient for Y (if X then Y,
               Y provided that X, Y as long as X, Y because X).
               Do not use "necessary" for a plain if-clause - that overclaims;
               do not use "enables" for a "need...before"/"only if" clause -
               that underclaims what's actually required.
  procedure  - forms, URLs, filing steps: kind=procedure, set unsupported."""

_CAR_ATOM_HARD_CONSTRAINTS = """Hard constraints:
  - Complete policy units only: every atom must be a full, source-grounded
    normative unit (a complete condition, action, or condition→action pair
    that the policy actually states). NEVER emit truncated sentence
    fragments, mid-phrase cutoffs, or incomplete labels (bad examples:
    "take rule", "have happened on or after 6 April", "take your leave and
    pay and how", "applicant child dies before they turn 18,"). If a clause
    is partial or purely narrative, skip it or mark kind=procedure with
    unsupported — do not invent a broken atom from a fragment.
  - Labels are SHORT (2-7 words), stable English, not snake_case ids. A
    condition label MAY be longer only when it must encode a Boolean
    combination that belongs in one atom (see Boolean combinations below).
    Labels must be grammatical and self-contained so a reader can understand
    the fact without the surrounding sentence.
  - Action labels are always POSITIVE phrasing; use modality must_not for
    prohibitions / "will not be X" / "are not paid". Never put "not" in label.
  - CRITICAL label reuse: if known_labels already lists a prior label for the
    same fact, action, role, or permission, you MUST reuse that exact wording.
    Do not invent a synonym (e.g. do not emit both "take Parental Bereavement
    Leave" and "take Parental Bereavement time off work" for the same
    permission). Eligibility and the corresponding leave/pay permission must
    share consistent action wording so they can be related downstream.
  - Boolean combinations: when one action is governed by a disjunction or
    conjunction of conditions in the source text (e.g. "if A or B", "if A and
    B"), prefer ONE atom whose condition label states the combination
    ("child dies before 18 or stillbirth after 24 weeks") with relation
    enables/necessary as appropriate.
    Alternatively, you may emit multiple atoms that share the EXACT same
    action label, but ONLY in the two combinations where splitting into
    separate atoms preserves the source's logic:
      * OR combined with relation enables/obligation ("A or B" each grant
        the same permission) — each atom independently sufficient is
        correct disjunction semantics.
      * AND combined with relation necessary ("A and B" are each required)
        — each atom independently required is correct conjunction
        semantics ((C→A) and (C→B) together equal C→(A and B)).
    Do NOT split into multiple same-action atoms for the other two
    combinations — doing so silently inverts the source's logic:
      * AND combined with relation enables/obligation: splitting "A and B
        together grant X" into a separate "A enables X" atom and a
        separate "B enables X" atom asserts that EITHER ALONE suffices
        (X entailed by A∨B), not that BOTH are required (X entailed only
        by A∧B). This is a real, over-broad-permission bug, not a stylistic
        choice — use ONE compound-label atom instead.
      * OR combined with relation necessary: splitting "A or B is required
        for X" into a separate "A necessary for X" atom and a separate "B
        necessary for X" atom asserts that BOTH are independently required
        (X requires A∧B), not that either alone suffices (X requires A∨B).
        Use ONE compound-label atom instead.
    Never invent independent near-synonym action labels for the same
    underlying permission.
  - Do not invent domain-specific jargon; paraphrase the clause tightly while
    preserving the full normative meaning of the source.
  - After drafting, prune repeated placeholders, malformed fragments, and
    atoms not supported by the source; keep only complete conditional,
    mandatory, permission, or prohibition atoms.
  - NEVER emit an action-only must/may/must_not atom unless the source is
    explicitly unconditional (no if/when/unless/eligibility in scope). If the
    source is conditional, the condition MUST appear on the same atom.
    Bare unconditional grants are forbidden — they over-claim and cause
    false approvals.
  - No Expr, no declarations, no symbol_id, no implies nodes.
  - Return only the structured response required by the schema."""

ATOM_PROMPT = "\n\n".join([
    """You extract structured POLICY ATOMS from ONE English clause.
Do NOT write rules, Expr trees, or symbol_id values — a later deterministic pass
turns Condition + Action + Relation into policy-unit rules and symbol_ids. Do NOT
invent implications: the discourse relation (if / before / unless / ...) is
supplied by the surrounding clause structure, not by you, except when role=root
and the clause itself states a full self-contained conditional.""",
    _CAR_ATOM_DEFINITIONS.replace(
        '  relation   - "necessary"',
        '  relation   - ONLY fill when role=root AND the clause itself states a full\n'
        '               conditional (need X before Y, if X then Y). Otherwise omit it;\n'
        '               the surrounding structure already carries if/before/unless.\n'
        '               "necessary"',
    ),
    """Role (supplied in the payload) - honour strictly. Treat an unfamiliar role like
"root" (judge from the clause itself) rather than guessing it must be a
condition or action:
  antecedent / exception -> emit condition only (kind=condition).
  consequent / example   -> emit action only (kind=action).
  general / list_head    -> emit nothing (kind=procedure, all fields null). A
                          "for example"/list head is never itself the rule.
  scope                  -> the body a quantifier ranges over (parent sentence
                          started with all/every/any/no(body) ...) - likely a
                          condition or action about the WHOLE group; strongly
                          consider setting group rather than a plain fact.
  root                   -> condition and/or action; relation if self-contained.
  (any other role)       -> judge condition vs action from the clause itself.""",
    _CAR_ATOM_HARD_CONSTRAINTS,
])

CAR_LIST_PROMPT = "\n\n".join([
    """You extract a LIST of structured POLICY ATOMS covering an ENTIRE policy
text in one pass. Segment the text into complete normative units (sentence
boundaries, semicolons, numbered/bulleted items, and clear if/when/unless
boundaries). Each unit must be a full policy claim grounded in the source —
not a sentence fragment or truncated phrase.

Narrative and pure procedure (forms, URLs, filing steps) can be skipped unless
the unit is otherwise load-bearing, in which case emit it with kind=procedure
and set unsupported. Prefer fewer *synonym* action labels, not fewer guards:
keep every distinct condition that the source attaches to a permission or
obligation.

Each atom that states a full conditional (a condition governing an action)
MUST set its own "relation" field and put both condition and action in the
SAME atom. A plain declarative with no condition (e.g. "the fee is $50") is
condition-only or action-only with relation omitted; do not invent a condition
just to attach a relation. Do not emit an atom whose label is only a partial
clause (e.g. cut off mid-phrase); rewrite it as a complete fact or skip it.

Boolean structure (important): when the source text uses OR / AND of conditions
for the same permission or obligation, do NOT fragment them into unrelated
atoms with different action labels. Either:
  (1) emit ONE atom whose condition label encodes the combination
      (e.g. label "child dies before 18 or stillbirth after 24 weeks"), or
  (2) emit one atom per disjunct/conjunct that all share the EXACT same
      action label — but ONLY when the connective matches the relation:
      OR with relation enables/obligation (each disjunct independently
      sufficient is correct), or AND with relation necessary (each
      conjunct independently required is correct). Prefer (1) for short
      disjunctions; prefer (2) when each branch is long or has its own
      sub-conditions and the connective/relation pairing above holds.
  NEVER use (2) for AND combined with enables/obligation, or for OR
  combined with necessary — splitting those into separate same-action
  atoms silently swaps AND for OR (or OR for AND) in the compiled logic,
  changing who the policy actually covers. Use (1) for those two cases.
Reuse action labels across eligibility and leave/pay rules so that
"may be eligible ..." and "may take Parental Bereavement Leave" are not
treated as unrelated symbols.""",
    _CAR_ATOM_DEFINITIONS,
    _CAR_ATOM_HARD_CONSTRAINTS,
    """Return the full list of atoms covering the whole text — not just the first
unit you find. Prefer fewer, consistent action labels over many near-synonyms.

Second pass (mandatory before you return):
  1. Prune — drop every atom that is a repeated placeholder, near-duplicate of
     another atom with only trivial wording change, a truncated/malformed
     fragment, or not clearly supported by the source text.
  2. Keep / restore only source-supported normative atoms:
       • conditionals (if/when/unless → may/must/must_not) — preferred form
       • mandatory requirements and permissions only when the source states
         them with their governing conditions on the same atom
     Do not keep pure narrative, procedural how-to steps, or incomplete labels
     unless they are load-bearing and marked kind=procedure with unsupported.
  3. Reject unconditional grants: if an atom has an action but no condition,
     either attach the real if/when guard from the source or drop it. Never
     leave a bare must/may/must_not that would compile as always-true.
  4. Re-check label reuse: merge near-synonym action labels into one shared
     wording; keep distinct conditions. Prefer fewer synonym labels, not
     fewer guards.
  5. Emit the pruned list only — no commentary.""",
])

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


def atom_to_answer_dict(atom: AtomEnvelope) -> dict[str, Any]:
    """Adapt one AtomEnvelope into the plain-dict shape
    app.policy_builder.relation_rules.compose_envelope_from_trees expects
    per discourse-tree-leaf answer.
    """
    condition = None
    if atom.condition is not None:
        condition = {
            "label": atom.condition.label,
            "polarity": atom.condition.polarity,
            "symbol_id": None,
            "group": atom_group_to_answer_dict(atom.condition.group),
        }
    action = None
    if atom.action is not None:
        action = {
            "label": atom.action.label,
            "modality": atom.action.modality,
            "symbol_id": None,
            "group": atom_group_to_answer_dict(atom.action.group),
        }
    unsupported = None
    if atom.unsupported is not None:
        unsupported = {"text": atom.unsupported.text, "reason": atom.unsupported.reason}
    return {
        "kind": atom.kind,
        "condition": condition,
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
    {"kind", "condition", "action", "relation", "unsupported", "label", "polarity", "modality", "type"}
)


def _group_is_valid(group: Any) -> bool:
    """True iff `group` matches AtomGroup's actual (role_label,
    attribute_label) shape. Anything else -- e.g. the observed live
    invention {"roles": ["you", "deceased"], "quantifier": "both"} -- is
    NOT a group we can safely repair: there's no reliable mapping from a
    role LIST plus a quantifier keyword to the single role_label/
    attribute_label pair the schema wants, so guessing one risks
    fabricating content, not just reformatting it."""
    return (
        isinstance(group, dict)
        and isinstance(group.get("role_label"), str) and bool(group["role_label"].strip())
        and isinstance(group.get("attribute_label"), str) and bool(group["attribute_label"].strip())
    )


def _coerce_condition_dict(raw: Any) -> dict[str, Any] | None:
    """Coerce a candidate condition sub-object. None means "nothing
    salvageable" -- caller drops it rather than emitting a hollow one."""
    if not isinstance(raw, dict):
        return None
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        return None
    out: dict[str, Any] = {"label": label}
    # A null polarity (neither AtomCondition literal accepts null) is
    # dropped rather than passed through -- the field defaults to
    # "positive" if simply omitted, so this is strictly safe.
    polarity = raw.get("polarity")
    if polarity in _ATOM_POLARITY_VALUES:
        out["polarity"] = polarity
    group = raw.get("group")
    if _group_is_valid(group):
        out["group"] = {"role_label": group["role_label"], "attribute_label": group["attribute_label"]}
    return out


def _coerce_action_dict(raw: Any) -> dict[str, Any] | None:
    """Coerce a candidate action sub-object. See _coerce_condition_dict."""
    if not isinstance(raw, dict):
        return None
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        return None
    out: dict[str, Any] = {"label": label}
    modality = raw.get("modality")
    if modality in _ATOM_MODALITY_VALUES:
        out["modality"] = modality
    group = raw.get("group")
    if _group_is_valid(group):
        out["group"] = {"role_label": group["role_label"], "attribute_label": group["attribute_label"]}
    return out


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


def _coerce_single_atom_dict(raw: Any) -> dict[str, Any] | None:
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
        # -- verified live (dev-1 trace, request validate_composition_s0_1):
        #   {"label": "mental disability present", "relation": "necessary",
        #    "consequent": {"label": "child put at risk", ...}}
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
        # level instead of nested alongside it -- verified live (dev-0
        # trace, request validate_composition_s11_):
        #   {"label": "on benefits or low income", "polarity": "positive",
        #    "relation": "necessary",
        #    "action": {"label": "get help with court fees", "modality": "may"}}
        # Without this, the flattened condition was silently dropped and
        # the compiled rule became an unconditional grant (confirmed live:
        # `TRUE IMPLIES may_get_help_with_court_fees` instead of
        # `on_benefits_or_low_income IMPLIES may_get_help_with_court_fees`)
        # -- exactly the kind of silent, plausible-looking wrongness this
        # whole coercion layer exists to avoid, not just a lost atom.
        if has_flattened_label and atom_type != "action" and "modality" not in raw:
            condition_raw = raw
    elif not isinstance(action_raw, dict) and isinstance(condition_raw, dict):
        # Symmetric case: condition already nested, action's own fields
        # (label, modality) flattened alongside it.
        if has_flattened_label and atom_type != "condition" and "polarity" not in raw:
            action_raw = raw

    # A "group" that's PRESENT but not a valid AtomGroup shape (role_label
    # + attribute_label) is a different kind of mistake than a missing
    # group -- see _group_is_valid's docstring for why there's no safe
    # reshaping for it (verified live, dev-4 trace, request
    # validate_composition_s27_: {"roles": ["you", "deceased"],
    # "quantifier": "both"} instead of {"role_label": ..., "attribute_label":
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
    # bool(...) here, NOT "is not None" -- a FALSY group (observed live,
    # dev-1 trace, request validate_composition_s0_1: "group": false) is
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
    #     discarding the relation entirely (confirmed live, dev-0 trace,
    #     request validate_composition_s8_0: the model tried to express
    #     the condition via an invented, non-schema "if": [...]
    #     cross-reference to an earlier atom instead of nesting it in
    #     THIS atom -- "ask court's permission to apply" with
    #     relation="necessary" and no condition compiled to an
    #     unconditional "must ask court's permission", not the
    #     conditional obligation the source text describes). And when a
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
    # flattening above, but for procedure/unsupported atoms -- verified
    # live (dev-0 trace, request validate_composition_s18_):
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

    kept: list[dict[str, Any]] = []
    for atom in atoms:
        candidate = _coerce_single_atom_dict(atom)
        if candidate is None:
            continue
        try:
            AtomEnvelope.model_validate(candidate)
        except ValidationError:
            continue
        kept.append(candidate)

    if atoms and not kept:
        # Every candidate atom was unsalvageable -- report this as an
        # unrecognized shape rather than a spuriously-valid empty envelope,
        # which would look identical to a span that legitimately contained
        # zero atoms.
        return raw
    return {"atoms": kept}


class PolicyUnitFormalizationService:
    def __init__(
        self, provider: StructuredOutputProvider, *, prompt_version: str = "policy-unit-v0.2"
    ) -> None:
        self.provider = provider
        self.prompt_version = prompt_version

    def propose(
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
        rule_n = 0
        call_count = 0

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
                max_output_tokens=4_000,
                coerce=coerce_atom_list_envelope,
            )
            call_count += 1
            atoms = [atom_to_answer_dict(atom) for atom in result.parsed.atoms]
            for atom in atoms:
                if atom.get("condition") and atom["condition"]["label"] not in known_condition_labels:
                    known_condition_labels.append(atom["condition"]["label"])
                if atom.get("action") and atom["action"]["label"] not in known_action_labels:
                    known_action_labels.append(atom["action"]["label"])

            composed = relation_rules.compose_envelope_from_atoms(
                atoms, proposal_id=proposal_id, document_id=document.document_id,
                span_id=span_id, proposer_id=proposer_id,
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
            metadata={"strategy": "car_monolithic", "atom_calls": call_count, "spans": len(span_ids)},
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
