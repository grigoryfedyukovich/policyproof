"""Localize a plural Cedar restriction only when all decisions are preserved."""

from __future__ import annotations

from app.dsl.ast import Expr

from . import r88_reader_contract as reader
from . import r89_frame_review_recovery as captured
from . import r89_source_alternatives as targets
from . import r810_frame_approval as approval
from . import r810_frame_scope as scope
from .study import digest, stable
from .witness import cedar_domain

PROTOCOL = "policyproof-r810-frame-scope-preservation-v1"


def propose_local_scope(frame, inventory, sentence):
    if len(frame.barriers) != 1:
        return frame, []
    (barrier,) = frame.barriers
    alias = f"host-plural-scope-input/{sentence}"
    if (
        not isinstance(barrier.scope, reader.GlobalScope)
        or barrier.scope.sentence_ids != (sentence,)
        or barrier.when.sentence_ids != (sentence,)
        or alias in frame.references
    ):
        return frame, []
    # The established binder validates the two antecedents and the action of the waiver.
    scoped = barrier.model_copy(
        update={"scope": targets.LocalScope(kind="reference", reference=alias)}
    )
    provisional = frame.model_copy(
        update={
            "barriers": (scoped,),
            "references": frame.references
            | {
                alias: targets.TargetReference(kind="grant", sentence_ids=(sentence,)),
            },
        }
    )
    return scope.bind_both_grants(provisional, inventory)


def verify_preservation(before, after):
    if after["status"] != "complete" or len(after["alternatives"]) != 1:
        return {"status": "unverified_rewrite", "rewrite_status": after["status"]}
    ((old, original),) = before["alternatives"].items()
    ((new, rewritten),) = after["alternatives"].items()
    domain = cedar_domain()
    solver = domain.compare(
        Expr.model_validate(original["formula"]), Expr.model_validate(rewritten["formula"])
    )
    changed = [i for i, (a, b) in enumerate(zip(old, new, strict=True)) if a != b]
    index = domain.rows.index(solver["facts"]) if solver["status"] == "distinguished" else None
    if solver["status"] == "equivalent" and not changed:
        status = "preserved"
    elif index in changed:
        status = "decision_changed"
    else:
        status = "unverified_rewrite"
    return {
        "status": status,
        "smt": solver,
        "counterexample_profile": index,
        "profiles_checked": len(old),
        "withdrawn_profiles": [i for i in changed if old[i] == "1"],
        "added_profiles": [i for i in changed if old[i] == "0"],
    }


def recover(source, frame, *, limit=targets.MAX_ASSIGNMENTS):
    prior, revised = approval.recover(source, frame, limit=limit)
    before = prior["enumeration"]
    issues = prior.get("source_issues", [])
    if (
        revised != frame
        or prior["before"] != "complete"
        or before["status"] != "source_conflict"
        or before.get("provisional_status") != "complete"
        or len(before["alternatives"]) != 1
        or len(issues) != 1
        or issues[0]["operation"] != "plural_scope_conflict"
    ):
        return prior, revised
    inventory = reader.sentence_inventory(source)
    proposal, changes = propose_local_scope(revised, inventory, issues[0]["sentence"])
    if not changes:
        return prior, revised
    checked, localized = approval.recover(source, proposal, limit=limit)
    proof = verify_preservation(before, checked["enumeration"])
    if proof["status"] != "preserved":
        return prior | {"scope_preservation": proof}, revised
    (change,) = changes
    return checked | {
        "protocol": PROTOCOL,
        "before": prior["before"],
        "frame_sha256": prior["frame_sha256"],
        "recovered_sha256": digest(stable(localized.model_dump(mode="json"))),
        "changes": [
            change | {"operation": "localize_plural_scope_with_preserved_decisions"},
            *checked["changes"],
        ],
        "scope_preservation": proof,
    }, localized


def reviews(root, source):
    seal, evidence, submitted = captured.reviews(root, source)
    usable = {}
    for slot, raw in submitted.items():
        result, frame = recover(source, raw)
        evidence[slot]["grounding"] = result
        if result["enumeration"]["status"] == "complete":
            usable[slot] = frame
    return seal, evidence, usable
