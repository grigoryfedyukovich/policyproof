"""Recover explicit approval references and verify their grant and barrier roles."""

from __future__ import annotations

import re

from . import r88_context as context
from . import r88_reader_contract as reader
from . import r89_denial_scope_guard as denials
from . import r89_source_alternatives as targets
from . import r810_frame_approval_exception as exceptions
from . import r810_frame_grounding as grounded
from . import r810_frame_roles as grant_roles
from . import r810_frame_scope as scope
from . import r810_frame_separate_approval as separate
from . import r810_source_clause_roles as clause_roles

SOURCE_ID = scope.CITATION.pattern
ROLE = rf"{separate.ROLE}(?:[- ]{separate.ROLE})?"
PREREQUISITE_DOUBT = re.compile(
    rf"{SOURCE_ID} (?:says|states) this (?P<action>reading|editing) permission "
    r"(?:starts only once (?:temporary )?approval is granted|requires (?:temporary )?approval); "
    r"the sentence does not identify whether this refers to the "
    rf"(?P=action) route in (?P<grant>{SOURCE_ID}) or a distinct route\."
)
NAMED_GRANT_DOUBT = re.compile(
    rf"{SOURCE_ID} is an approval prerequisite\. does it modify (?P<grant>{SOURCE_ID})\?"
)
CATEGORY_SCOPE_DOUBT = re.compile(
    rf"{SOURCE_ID} (?:says|states) (?P<category>restricted|unrestricted) "
    r"(?P<action>edits|reads) require (?:temporary )?approval, "
    rf"but does not specify a grant route for {ROLE} or the relationship of the requirement "
    rf"to {ROLE} (?P=action)\."
)
REQUIREMENT_TARGET_DOUBT = re.compile(
    rf"{SOURCE_ID} is (?:an approval prerequisite|a requirement), but its target is unclear\."
)
SUSPENDED_OVERRIDE = re.compile(
    rf"while suspended, (?:(?:a|an|the) )?(?P<roles>{ROLE}) (?:cannot|may not) "
    r"(?P<action>read|edit) (?:(?:a|an|the) )?(?P<category>restricted|unrestricted) documents?"
    r" even if the (?:temporary )?approval requirement is "
    r"(?:met or waived|waived or met|met|waived)\.",
    re.IGNORECASE,
)


def source_span(inventory, sentence):
    return {"sentence": sentence, **inventory[sentence]}


def supported_alias(reference, sentence, related):
    if reference is None or reference.excludes:
        return False
    anchors = set(reference.sentence_ids)
    cardinality = reference.single_target
    return (
        sentence in anchors
        and anchors <= related
        and (cardinality is None or set(cardinality.sentence_ids) <= related)
    )


def approval_issue(reason, sentence, condition, grant_sentence):
    note = " ".join(reason.casefold().split())
    if not note.startswith(f"{sentence} "):
        return False
    if grant_sentence is not None:
        direct = NAMED_GRANT_DOUBT.fullmatch(note)
        if direct:
            return direct["grant"] == grant_sentence
        narrow = PREREQUISITE_DOUBT.fullmatch(note)
        return bool(
            narrow
            and narrow["grant"] == grant_sentence
            and grounded.action_of(narrow["action"]) == condition.action
        )
    if REQUIREMENT_TARGET_DOUBT.fullmatch(note):
        return True
    category = CATEGORY_SCOPE_DOUBT.fullmatch(note)
    return bool(
        category
        and (category["category"] == "restricted") == condition.terms["restricted"]
        and category["action"].removesuffix("s") == condition.action
    )


def local_objection(frame, inventory, sentence, related, condition, grant_sentence=None):
    """A note can be discharged only with exact citations to the resolved construction."""
    names = []
    for name, reason in frame.unresolved.items():
        citations = set(scope.CITATION.findall(reason))
        if name == sentence or name not in inventory and sentence in citations:
            if citations - related or not approval_issue(
                reason, sentence, condition, grant_sentence
            ):
                return None
            names.append(name)
    return names if len(names) <= 1 else None


def source_grants(frame, inventory, *, blocked=frozenset()):
    """Require one independently recognized declaration for each retained grant."""
    expected = {}
    for sentence, span in inventory.items():
        literal = clause_roles.affirmative(span["text"])
        if literal is None:
            continue
        if len(literal.actions) != 1:
            return None
        action = literal.actions[0]
        desired = grounded.condition(action, (sentence,), **literal.terms)
        independent = clause_roles.INDEPENDENT_APPROVAL.search(span["text"])
        if independent and targets.matching(desired) & blocked:
            return None
        expected[sentence] = desired
    if len(frame.grants) != len(expected):
        return None
    restored = []
    for grant in frame.grants:
        first, *extra = grant.when.sentence_ids
        desired = expected.pop(first, None)
        if desired is None or extra or grant.when.action != desired.action:
            return None
        if grant.when != desired:
            if not grant_roles.EVEN_UNAPPROVED.search(inventory[first]["text"]):
                return None
            # The same declaration proves both the activity qualifier and independence of approval.
            terms = grant.when.terms
            without_activity = {
                key: value for key, value in desired.terms.items() if key != "suspended"
            }
            if terms not in (without_activity, desired.terms | {"approved": False}):
                return None
            grant = grant.model_copy(update={"when": desired})
        restored.append(grant)
    return tuple(restored)


def source_global_barrier(barrier, inventory):
    first, *extra = barrier.when.sentence_ids
    if (
        extra
        or first not in inventory
        or barrier.scope != reader.GlobalScope(kind="global", sentence_ids=(first,))
    ):
        return False
    text = inventory[first]["text"]
    if override := SUSPENDED_OVERRIDE.fullmatch(text):
        who = separate.role_terms(override["roles"])
        if who is None:
            return False
        expected = grounded.condition(
            override["action"].casefold(),
            (first,),
            suspended=True,
            restricted=override["category"].casefold() == "restricted",
            **who,
        )
    else:
        denial = denials.global_denial(first, text)
        if denial is None or denial.waivers:
            return False
        terms = denial.terms.copy()
        edit = terms.pop("edit", None)
        action = "any" if edit is None else ("edit" if edit else "read")
        expected = grounded.condition(action, (first,), **terms)
    return barrier.when == expected


def expected_classes(frame, inventory, extra_denial=frozenset()):
    """Replay separately grounded conjunctions via finite set operations."""
    permitted = set().union(*(targets.matching(grant.when) for grant in frame.grants))
    denied = set(extra_denial)
    for barrier in frame.barriers:
        if not source_global_barrier(barrier, inventory):
            return None
        denied.update(targets.matching(barrier.when))
    final = permitted - denied
    return ["".join("1" if index in final else "0" for index in range(len(context.PROFILES)))]


def prerequisite(frame, inventory):
    """Reissue the uniquely named grant qualification in place of its unused alias."""
    candidates = []
    for alias in grounded.unused_references(frame):
        reference = frame.references[alias]
        if reference.kind != "grant" or len(reference.sentence_ids) != 1:
            continue
        (sentence,) = reference.sentence_ids
        if sentence in inventory and separate.PREREQUISITE.fullmatch(inventory[sentence]["text"]):
            candidates.append((alias, sentence))
    if len(candidates) != 1 or frame.waivers or source_grants(frame, inventory) != frame.grants:
        return frame, []
    ((alias, sentence),) = candidates
    reference = frame.references[alias]
    if not supported_alias(reference, sentence, {sentence}):
        return frame, []
    # Ask the existing binder to identify the grant from source before resolving the note.
    draft = frame.model_copy(update={"unresolved": {}})
    bound, findings = separate.bind_requirements(draft, inventory)
    if len(findings) != 1 or findings[0]["sentence"] != sentence:
        return frame, []
    (change,) = findings
    grant_sentence = change["grant_sentence"]
    (grant,) = [item for item in frame.grants if item.key == change["grant"]]
    objections = local_objection(
        frame, inventory, sentence, {sentence, grant_sentence}, grant.when, grant_sentence
    )
    if objections is None:
        return frame, []
    revised = bound.model_copy(
        update={
            "references": {key: ref for key, ref in frame.references.items() if key != alias},
            "unresolved": {
                key: note for key, note in frame.unresolved.items() if key not in objections
            },
        }
    )
    vectors = expected_classes(revised, inventory)
    if revised.references or revised.unresolved or vectors is None:
        return frame, []
    return revised, [
        change
        | {
            "operation": "replace_unused_reference_with_named_approval_prerequisite",
            "removed_reference": alias,
            "resolved_aliases": objections,
            "source_spans": [source_span(inventory, key) for key in (grant_sentence, sentence)],
            "expected_classes": vectors,
        }
    ]


def match_exception_inputs(frame, restriction, clearance):
    """Identify only a waiver and requirement supported by this exact pair of clauses."""
    (requirement,), (exception,) = restriction.sentence_ids, clearance.sentence_ids
    nearby = {requirement, exception}
    grants = [item for item in frame.grants if nearby.intersection(item.when.sentence_ids)]
    barriers = [item for item in frame.barriers if nearby.intersection(item.when.sentence_ids)]
    if len(barriers) > 1 or len(grants) > 1 or len(frame.waivers) != 1:
        return None
    (waiver,) = frame.waivers
    category = restriction.terms["restricted"]
    explicit = clearance.model_copy(update={"terms": clearance.terms | {"restricted": category}})
    if waiver.when not in (clearance, explicit):
        return None
    if (
        waiver.reference in grounded.referenced_by_barriers(frame)
        or not supported_alias(frame.references.get(waiver.reference), requirement, nearby)
        and not supported_alias(frame.references.get(waiver.reference), exception, nearby)
    ):
        return None
    if grants and grants[0].when != grounded.condition(
        restriction.action, (requirement,), restricted=category, approved=True
    ):
        return None
    if barriers and (
        barriers[0].when != restriction
        or barriers[0].scope != reader.GlobalScope(kind="global", sentence_ids=(requirement,))
    ):
        return None
    return waiver, (barriers[0] if barriers else None), (grants[0] if grants else None)


def approval_exception(frame, inventory):
    pair = exceptions.source_pair(inventory)
    if pair is None or (matched := match_exception_inputs(frame, *pair)) is None:
        return frame, []
    restriction, clearance = pair
    (requirement,), (exception,) = restriction.sentence_ids, clearance.sentence_ids
    old_waiver, old_gate, unsupported = matched
    involved = {requirement, exception}
    objections = local_objection(frame, inventory, requirement, involved, restriction)
    if objections is None or set(frame.unresolved) != set(objections):
        return frame, []
    independent = frame.model_copy(
        update={
            "grants": tuple(grant for grant in frame.grants if grant != unsupported),
            "barriers": tuple(barrier for barrier in frame.barriers if barrier != old_gate),
        }
    )
    blocked = targets.matching(restriction) - targets.matching(clearance)
    grants = source_grants(independent, inventory, blocked=blocked)
    if grants is None:
        return frame, []
    if not any(
        targets.matching(item.when) & targets.matching(restriction) & targets.matching(clearance)
        for item in grants
    ):
        return frame, []
    gate_key = old_gate.key if old_gate else f"host-approval-requirement/{requirement}"
    alias = f"host-approval-clearance/{exception}"
    occupied = {item.key for item in (*frame.grants, *frame.barriers)} | frame.references.keys()
    if alias in occupied or (old_gate is None and gate_key in occupied):
        return frame, []
    gate = targets.Barrier(
        key=gate_key,
        when=restriction,
        scope=reader.GlobalScope(kind="global", sentence_ids=(requirement,)),
    )
    proof = targets.SourceReason(
        sentence_ids=(requirement, exception),
        reason="The adjacent waiver names this approval prerequisite and clears it alone.",
    )
    barriers = (*independent.barriers, gate)
    refs = {
        key: reference for key, reference in frame.references.items() if key != old_waiver.reference
    }
    if refs:
        return frame, []
    revised = frame.model_copy(
        update={
            "grants": grants,
            "barriers": barriers,
            "waivers": (targets.Waiver(when=clearance, reference=alias),),
            "references": {
                alias: scope.exact_reference(
                    "barrier", exception, {item.key for item in barriers}, gate_key, proof
                )
            },
            "unresolved": {},
        }
    )
    vectors = expected_classes(
        independent.model_copy(update={"grants": grants}), inventory, blocked
    )
    if vectors is None:
        return frame, []
    original = {item.key: item.when for item in frame.grants}
    return revised, [
        grounded.named(requirement, inventory, "reissue_grounded_approval_exception")
        | {
            "barrier": gate_key,
            "exception": exception,
            "removed_reference": old_waiver.reference,
            "replaced_waiver": old_waiver.model_dump(mode="json"),
            "clearance_reference": alias,
            "resolved_aliases": objections,
            "unsupported_grant": unsupported.key if unsupported else None,
            "affected_grants": [
                {"key": item.key, **source_span(inventory, item.when.sentence_ids[0])}
                for item in grants
                if targets.matching(item.when) & targets.matching(restriction)
            ],
            "restored_grants": [
                {
                    "key": item.key,
                    "before": original[item.key].model_dump(mode="json"),
                    "after": item.when.model_dump(mode="json"),
                    "source_span": source_span(inventory, item.when.sentence_ids[0]),
                }
                for item in grants
                if item.when != original[item.key]
            ],
            "source_spans": [source_span(inventory, key) for key in (requirement, exception)],
            "expected_classes": vectors,
        }
    ]


def apply(frame, inventory):
    """Propose a typed recovery only when the source fixes the approval role."""
    revised, changes = prerequisite(frame, inventory)
    if changes:
        return revised, changes
    return approval_exception(frame, inventory)
