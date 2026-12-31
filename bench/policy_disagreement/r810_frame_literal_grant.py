"""Correct document and activity conditions on separately stated literal grants."""

from __future__ import annotations

import re

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_scoped_source_guard as source_guard
from . import r89_scoped_source_guard_v2 as broader
from . import r89_source_alternatives as targets
from . import r810_frame_document as document
from . import r810_frame_grounding as grounded
from . import r810_frame_universal_scope as prior
from .study import digest, stable

PROTOCOL = "policyproof-r810-frame-literal-grant-v1"
POSTPOSED_EITHER = re.compile(
    r"\b(documents?|records?|items?|files?) of either category\b", re.IGNORECASE
)
DOCUMENT_BLOCK = re.compile(
    r"(?:restricted|unrestricted) documents are blocked for (?P<action>reading|editing)\.",
    re.IGNORECASE,
)
CLEARANCE = re.compile(
    r"(?:temporary )?approval (?:clears|lifts|waives) the (?P<action>reading|editing) restriction"
    r"(?: for (?:non)?(?:members?|owners?)(?:[- ](?:non)?(?:members?|owners?))?)?(?: only)?\.",
    re.IGNORECASE,
)


def independent_action(frame, sentence, text):
    if match := DOCUMENT_BLOCK.fullmatch(text):
        rules = frame.barriers
    elif match := CLEARANCE.fullmatch(text):
        rules = frame.waivers
    else:
        return None
    action = grounded.action_of(match["action"])
    cited = [item for item in rules if sentence in item.when.sentence_ids]
    if len(cited) == 1 and cited[0].when.action == action:
        return action
    return None


def context_blockers(frame, inventory, action):
    """Require each surrounding clause to have an independently established role."""
    host_notes = set(reader.host_notes(inventory))
    blockers = []
    other = "edit" if action == "read" else "read"
    for sentence, span in inventory.items():
        text = span["text"]
        either = POSTPOSED_EITHER.sub(r"either category of \1", text)
        if (
            sentence in host_notes
            or source_guard.parse_grant(text) is not None
            or document.literal_grant(text) is not None
            or broader.either_category_grant(either) is not None
            or independent_action(frame, sentence, text) == other
        ):
            continue
        blockers.append(sentence)
    return blockers


def supported_replacement(grant, inventory):
    sentence, *other = grant.when.sentence_ids
    literal = source_guard.parse_grant(inventory[sentence]["text"])
    if other or literal is None or literal.actions != (grant.when.action,):
        return None
    original = grant.when.terms
    expected = literal.terms
    # Only the two documented discrepancies are repaired. The subject, action,
    # approval and every explicitly stated activity condition must already agree.
    difference = {
        key for key in original.keys() | expected.keys() if original.get(key) != expected.get(key)
    }
    if not difference or difference - {"restricted", "suspended"}:
        return None
    if ("restricted" in difference and "restricted" in original) or (
        "suspended" in difference and "suspended" in expected
    ):
        return None
    return grant.when.model_copy(update={"terms": expected})


def binding_vectors(enumeration):
    return {
        stable(row["bindings"]): vector
        for vector, alternative in enumeration["alternatives"].items()
        for row in alternative["readings"]
    }


def verify_decisions(before, after, original, replacement):
    if after["status"] != "complete":
        return {"status": "unverified_rewrite", "rewrite_status": after["status"]}
    old, new = binding_vectors(before), binding_vectors(after)
    if old.keys() != new.keys():
        return {"status": "compatible_bindings_changed"}
    added, withdrawn = set(), set()
    for key, old_vector in old.items():
        for i, (left, right) in enumerate(zip(old_vector, new[key], strict=True)):
            if left != right:
                (added if right == "1" else withdrawn).add(i)
    before_grant, after_grant = targets.matching(original), targets.matching(replacement)
    if added - (after_grant - before_grant) or withdrawn - (before_grant - after_grant):
        status = "decision_change_outside_grant"
    else:
        status = "verified" if added or withdrawn else "same_decisions"
    return {
        "status": status,
        "added_profiles": sorted(added),
        "withdrawn_profiles": sorted(withdrawn),
    }


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    receipt, current = prior.recover(source, frame, limit=limit)
    checked = receipt["enumeration"]
    if checked["status"] != "complete":
        return receipt, current
    inventory = reader.sentence_inventory(source)
    changes, deferred = [], []
    for grant in current.grants:
        desired = supported_replacement(grant, inventory)
        if desired is None:
            continue
        (sentence,) = grant.when.sentence_ids
        if (
            sum(
                sentence in item.when.sentence_ids
                for item in (*current.grants, *current.barriers, *current.waivers)
            )
            != 1
        ):
            continue
        evidence = grounded.named(sentence, inventory, "restore_literal_grant_conditions") | {
            "grant": grant.key
        }
        if blockers := context_blockers(current, inventory, grant.when.action):
            deferred.append(
                evidence | {"status": "unresolved_source_context", "blocking_sentences": blockers}
            )
            continue
        proposal = current.model_copy(
            update={
                "grants": tuple(
                    item.model_copy(update={"when": desired}) if item.key == grant.key else item
                    for item in current.grants
                )
            }
        )
        proposed = grounded.frame_status(source, proposal, limit)
        proof = verify_decisions(checked, proposed, grant.when, desired)
        if proof["status"] == "same_decisions":
            continue
        if proof["status"] != "verified":
            deferred.append(evidence | proof)
            continue
        changes.append(
            evidence | proof | {"before_terms": grant.when.terms, "after_terms": desired.terms}
        )
        current, checked = proposal, proposed
    if not changes and not deferred:
        return receipt, current
    result = receipt | {"literal_grant_deferrals": deferred}
    if not changes:
        return result, current
    return result | {
        "protocol": PROTOCOL,
        "enumeration": checked,
        "changes": [*receipt["changes"], *changes],
        "recovered_sha256": digest(stable(current.model_dump(mode="json"))),
    }, current


def reviews(root, source):
    seal, evidence, submitted = captured.reviews(root, source)
    usable = {}
    for slot, raw in submitted.items():
        result, frame = recover(source, raw)
        evidence[slot]["grounding"] = result
        if result["enumeration"]["status"] == "complete":
            usable[slot] = frame
    return seal, evidence, usable
