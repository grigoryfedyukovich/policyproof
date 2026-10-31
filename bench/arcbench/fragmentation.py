"""Fragmented-conjunction sensitivity gate."""

from __future__ import annotations

from typing import Any

# ── Fragmented-conjunction sensitivity gate (audit finding #3) ─────────────
#
# Two rules  A -> O  and  B -> O  are model-theoretically identical to
# (A or B) -> O, and ALSO to what a mis-fragmented "A and B jointly grant O"
# compiles to. relation_rules.detect_ambiguous_same_outcome_sufficiency sees
# this and files a NON-blocking ambiguity, and the bench only abstains on ERROR
# diagnostics -- so with scenario "A" alone the bench says VALID / "yes".
#
# Gate: a VALID that depends on such a group must survive the *conjunctive
# reading*. For every flagged group we build M' in which each fragment rule
# keeps its id/guard/exceptions but its antecedent becomes (A1 and ... and Ak).
# Each rewritten rule is ENTAILED by the original (Ai -> O  implies
# (A1 and ... and Ak) -> O), so M |= M' and therefore
#         M' and P |= C   ==>   M and P |= C   under EVERY reading of the group
# (all-or, all-and, or any mix). VALID under M' is thus a sound, reading-
# independent yes; VALID only under the disjunctive reading abstains.
#
# Known cost: a GENUINE disjunction ("over 65 OR disabled") with a scenario that
# states only one branch also abstains -- nothing in the compiled rules tells the
# two cases apart (that is the detector's own point). `--fragmentation-gate off`
# restores the old behaviour so the recall cost can be measured. Only VALID
# ("yes") is gated: the false-grant direction this ambiguity produces.


def find_fragmented_sufficiency_groups(module: Any) -> dict[str, list[tuple[str, str, bool]]]:
    """outcome_sid -> [(rule_id, cond_sid, cond_negated), ...] for every outcome
    granted by 2+ rules from DIFFERENT single-symbol conditions. Same predicate
    as relation_rules.detect_ambiguous_same_outcome_sufficiency, but computed
    structurally on the compiled module (so it also covers monolithic/freeform
    Phase 1, which never runs that detector) and returning rule ids."""

    def _opv(e: Any) -> str | None:
        op = getattr(e, "op", None)
        return getattr(op, "value", op)

    by_outcome: dict[str, list[tuple[str, str, bool]]] = {}
    for rule in getattr(module, "rules", ()) or ():
        a = getattr(rule, "assertion", None)
        if a is None or _opv(a) != "implies":
            continue
        ant, cons = a.antecedent, a.consequent
        if ant is None or cons is None or _opv(cons) != "ref" or not cons.symbol_id:
            continue
        if _opv(ant) == "ref" and ant.symbol_id:
            cond = (str(ant.symbol_id), False)
        elif _opv(ant) == "not" and ant.arg is not None and _opv(ant.arg) == "ref" and ant.arg.symbol_id:
            cond = (str(ant.arg.symbol_id), True)
        else:
            continue  # compound condition: already one atom, no fragmentation risk
        by_outcome.setdefault(str(cons.symbol_id), []).append(
            (str(getattr(rule, "rule_id", "") or ""), cond[0], cond[1])
        )
    return {
        o: entries for o, entries in by_outcome.items()
        if len({c for _rid, c, _n in entries}) >= 2
    }


def check_fragmented_conjunction_sensitivity(
    *,
    verify_module: Any,
    groups: dict[str, list[tuple[str, str, bool]]],
    core_rule_ids: Any,
    expr_cls: Any,
    finding_fn: Any,
) -> tuple[bool, list[str], tuple[str, ...]]:
    """Returns (ok, reasons, fragment_rule_ids).

    ok=True  -> the VALID stands (no group involved in the proof, or it also
                holds under the conjunctive reading).
    ok=False -> advisory review warning; `reasons` say why. Any solver result
                other than VALID under M' (including unknown/timeout) is a fail.

    `finding_fn(alt_module) -> str` runs the SAME claim against alt_module and
    returns the finding value (injected so this is testable without Z3)."""
    all_fragment_ids = tuple(
        rid for entries in groups.values() for rid, _c, _n in entries if rid
    )
    if not all_fragment_ids:
        return True, [], ()
    core_ids = {str(r) for r in (core_rule_ids or ())}
    # Only groups touched by the actual VALID proof are actionable.  Unrelated
    # same-outcome groups must not trigger broad CAR refinement.
    active_groups = {
        outcome: entries
        for outcome, entries in groups.items()
        if any(rid and rid in core_ids for rid, _c, _n in entries)
    }
    fragment_ids = tuple(
        rid for entries in active_groups.values() for rid, _c, _n in entries if rid
    )
    if not fragment_ids:
        return True, [], ()

    def _lit(cond_sid: str, negated: bool) -> dict[str, Any]:
        node: dict[str, Any] = {"op": "ref", "symbol_id": cond_sid}
        return {"op": "not", "arg": node} if negated else node

    new_ant: dict[str, dict[str, Any]] = {}   # rule_id -> conjunction dict
    outcome_of: dict[str, str] = {}
    for outcome, entries in active_groups.items():
        lits: list[dict[str, Any]] = []
        seen_lit: set[tuple[str, bool]] = set()
        for _rid, cond, neg in entries:
            if (cond, neg) not in seen_lit:
                seen_lit.add((cond, neg))
                lits.append(_lit(cond, neg))
        conj = {"op": "and", "args": lits}
        for rid, _cond, _neg in entries:
            new_ant[rid] = conj
            outcome_of[rid] = outcome

    rewritten = []
    for rule in verify_module.rules:
        rid = str(getattr(rule, "rule_id", "") or "")
        if rid in new_ant:
            assertion = expr_cls.model_validate({
                "op": "implies",
                "antecedent": new_ant[rid],
                "consequent": {"op": "ref", "symbol_id": outcome_of[rid]},
            })
            rule = rule.model_copy(update={"assertion": assertion})
        rewritten.append(rule)
    alt = verify_module.model_copy(update={"rules": tuple(rewritten)})

    try:
        alt_finding = str(finding_fn(alt))
    except Exception as exc:  # noqa: BLE001 -- fail closed
        return False, [f"conjunctive-reading re-verify failed ({type(exc).__name__}: {exc})"], fragment_ids
    if alt_finding == "VALID":
        return True, [], fragment_ids
    outs = ", ".join(sorted(groups))
    return False, [
        f"proof relies on rules that independently grant {outs} from different "
        "conditions; under the conjunctive reading (all conditions required) the "
        f"conclusion is {alt_finding}, so the 'yes' holds only if the source meant OR"
    ], fragment_ids
