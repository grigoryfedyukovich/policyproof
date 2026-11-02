"""Ground live policy inputs and preserve source-cited hypothesis revisions.

SAT runs for all candidates. Semantic retirement and grounding validation are
explicit post-SAT dispositions, never hidden edits to a recorded response.
"""

from __future__ import annotations

import copy
from typing import Literal

from pydantic import Field

from app.translation.decision import InputCitation, Observation, Record, fingerprint
from app.translation.formula_models import FormulaReply
from app.translation.sat_diagnostics import conjunction, local_slice, probe, refs


class HypothesisUpdate(Record):
    candidate_id: str = Field(min_length=1)
    candidate_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["retain", "revise", "reject"]
    defect_kind: Literal[
        "none", "query_meaning", "source_semantics", "source_scope", "observation_support"
    ] = "none"
    reason: str = Field(min_length=1)
    evidence: tuple[InputCitation, ...] = ()
    observations: tuple[Observation, ...] | None = None
    replacement: FormulaReply | None = None
    unresolved_inputs: tuple[str, ...] = ()


class GroundingRefinementReply(Record):
    parent_pool_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    updates: tuple[HypothesisUpdate, ...] = Field(min_length=1)
    explanation: str = Field(min_length=1)


def grounding_diagnostics(formula):
    component = local_slice(formula)
    used = refs(formula["query"])
    for rule in component["rules"]:
        used |= refs(rule["assertion"])
    outputs = set(formula.get("outputs", []))
    observed = refs(formula["premise"])
    declarations = {d["symbol_id"]: d for d in formula["declarations"] if d.get("symbol_id")}
    ids = used & declarations.keys() - outputs
    cards = []
    for sid in sorted(ids):
        d = declarations[sid]
        cards.append(
            {
                "symbol_id": sid,
                "description": d.get("description") or d.get("name") or sid,
                "sort": d.get("sort", "Bool"),
                "used_by_rules": [
                    r["rule_id"] for r in component["rules"] if sid in refs(r["assertion"])
                ],
                "already_in_premise": sid in observed,
            }
        )
    return {
        "live_input_cards": cards,
        "unused_observation_symbols": sorted(observed - used),
        "decision_or_derived_observations": sorted(observed & outputs),
        "query_symbols_absent_from_source_rules": sorted(
            refs(formula["query"]) - set().union(*(refs(r["assertion"]) for r in formula["rules"]))
        ),
        "grounded_live_input_symbols": sorted(observed & ids),
        "missing_live_input_symbols": sorted(ids - observed),
        "omitted_rule_ids": component["omitted_rule_ids"],
    }


def diagnose(candidate):
    formula = candidate["formula"]
    global_result = probe(formula)
    sliced = local_slice(formula)
    local_result = probe(sliced)
    chosen = global_result if global_result["answer"] in {"yes", "no"} else local_result
    return {
        "candidate_id": candidate["candidate_id"],
        "candidate_sha256": fingerprint(formula),
        "active": candidate.get("active", True),
        "global": global_result,
        "query_component": local_result,
        "answer": chosen["answer"],
        "basis": "global" if chosen is global_result else "query_component",
        "grounding": grounding_diagnostics(formula),
        "uncertainties": formula.get("uncertainties", []),
        "warnings": candidate.get("warnings", []),
    }


def result_for(item, pool):
    reports = [diagnose(c) for c in pool]
    active = [r for r in reports if r["active"]]
    answers = {r["answer"] for r in active if r["answer"] in {"yes", "no"}}
    status = (
        "PROVISIONAL"
        if len(answers) == 1
        else "CONFLICT"
        if len(answers) > 1
        else "ERROR"
        if active and all(r["global"]["status"] == "ERROR" for r in active)
        else "ABSTAIN"
    )
    return {
        "id": item,
        "status": status,
        "answer": next(iter(answers)) if len(answers) == 1 else "abstain",
        "hypotheses": reports,
        "qualification": "Provisional formula prediction; source semantics and scope remain fallible",
    }


def apply_updates(public, pool, raw, parent_sha256, round_number):
    reply = GroundingRefinementReply.model_validate(raw)
    if reply.parent_pool_sha256 != parent_sha256:
        raise ValueError("Reply belongs to a different hypothesis pool")
    updates = {u.candidate_id: u for u in reply.updates}
    if len(updates) != len(reply.updates):
        raise ValueError("Duplicate hypothesis update")
    active_ids = {c["candidate_id"] for c in pool if c.get("active", True)}
    if set(updates) - active_ids:
        raise ValueError("Update names a missing or retired candidate")
    updated = copy.deepcopy(pool)
    changes = []
    for candidate in list(updated):
        cid = candidate["candidate_id"]
        if not candidate.get("active", True):
            continue
        if cid not in updates:
            changes.append(
                {
                    "candidate_id": cid,
                    "applied": False,
                    "error": "No update supplied; previous hypothesis retained",
                }
            )
            continue
        u = updates[cid]
        before = diagnose(candidate)  # Always run SAT, including rejected meanings.
        change = {
            "candidate_id": cid,
            "action": u.action,
            "defect_kind": u.defect_kind,
            "reason": u.reason,
            "before": before,
            "applied": False,
        }
        try:
            if u.candidate_sha256 != fingerprint(candidate["formula"]):
                raise ValueError("Update belongs to a different formula")
            live = {c["symbol_id"] for c in before["grounding"]["live_input_cards"]}
            if not set(u.unresolved_inputs) <= live:
                raise ValueError("Unresolved inputs must name live policy-input cards")
            if u.action in {"reject", "revise"}:
                if u.defect_kind == "none" or not u.evidence:
                    raise ValueError(
                        "Retirement/revision needs a semantic defect and exact input evidence; missing facts alone do not retire a hypothesis"
                    )
                for cite in u.evidence:
                    cite.check(getattr(public, cite.source))
            if u.action == "reject":
                if u.replacement is not None or u.observations is not None:
                    raise ValueError(
                        "Rejected candidate cannot also contain a replacement or observations"
                    )
                candidate.update(
                    active=False, retired_round=round_number, retirement=u.model_dump(mode="json")
                )
                change["applied"] = True
                changes.append(change)
                continue
            if u.action == "revise":
                if u.replacement is None or u.observations is not None:
                    raise ValueError("Revision needs a complete replacement, with its own premise")
                formula = u.replacement.model_dump(mode="json")
                formula["outputs"] = sorted(
                    set(formula["outputs"])
                    | {
                        d["symbol_id"]
                        for d in formula["declarations"]
                        if d["role"] in {"decision", "derived"}
                    }
                )
            else:
                if u.replacement is not None:
                    raise ValueError("Retain cannot replace the source theory or query")
                formula = copy.deepcopy(candidate["formula"])
                if u.observations is not None:
                    formula["premise"] = conjunction(
                        o.assertion.model_dump(mode="json") for o in u.observations
                    )
                    formula["premise_evidence"] = [
                        c.model_dump(mode="json") for o in u.observations for c in o.evidence
                    ]
            attempted = {
                "candidate_id": cid + "@r" + str(round_number),
                "formula": formula,
                "active": True,
            }
            change["attempted"] = diagnose(attempted)  # Check even an invalid grounding.
            if u.observations is not None:
                for observation in u.observations:
                    used = refs(observation.assertion.model_dump(mode="json"))
                    if not used or not used <= live:
                        raise ValueError(
                            "Ground only the listed live input IDs; narrative-only and decision atoms are not input groundings"
                        )
                    if not observation.evidence:
                        raise ValueError("Every new observation needs exact scenario evidence")
                    for cite in observation.evidence:
                        cite.check(public.scenario)
            if change["attempted"]["global"]["status"] == "ERROR":
                raise ValueError(
                    "Replacement/grounding is not executable; previous hypothesis retained"
                )
            if formula == candidate["formula"]:
                change.update(applied=True, unchanged=True)
                changes.append(change)
                continue
            candidate.update(active=False, superseded_round=round_number)
            attempted.update(
                parent_candidate_id=cid,
                parent_sha256=fingerprint(candidate["formula"]),
                round=round_number,
                origin="recorded grounding/refinement reply",
                update=u.model_dump(mode="json"),
            )
            updated.append(attempted)
            change.update(
                applied=True,
                child_candidate_id=attempted["candidate_id"],
                removed_rule_ids=[
                    r["rule_id"] for r in candidate["formula"]["rules"] if r not in formula["rules"]
                ],
                unresolved_inputs=list(u.unresolved_inputs),
            )
        except ValueError as error:
            change["error"] = str(error)
        changes.append(change)
    return updated, changes
