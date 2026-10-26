"""Read-only structural explanations. These reports never repair a proposal."""

from __future__ import annotations

from collections import Counter

from app.translation.construct_compiler import _constructs, source_units
from app.translation.construct_models import ConstructTheory
from app.translation.decision import Citation
from app.translation.route_compiler import KIND_FOR_LEVEL, normalize_route_theory
from app.translation.route_models import RouteGoal


def binding_key(binding):
    condition = (
        binding.condition_id if binding.kind in {"prerequisite", "scope", "exception"} else None
    )
    return binding.kind, binding.owner_id, condition


def binding_record(pair):
    uid, (kind, owner, condition) = pair
    return {"unit_id": uid, "kind": kind, "owner_id": owner, "condition_id": condition}


def ordered(pairs):
    return [
        binding_record(p)
        for p in sorted(pairs, key=lambda p: (p[0], p[1][0], p[1][1], p[1][2] or ""))
    ]


def inventory_report(public, proposal):
    """Expose exact expected foreign keys without waiving evidence intersections."""
    units = {
        u["unit_id"]: Citation.model_validate(u["citation"])
        for u in source_units(public.policy_text)
    }
    constructs = _constructs(proposal)
    required = set()
    issues = []
    for key, evidence in constructs.items():
        if not evidence:
            issues.append({"code": "missing_construct_evidence", "owner_id": key[1]})
        for citation in evidence:
            citation.check(public.policy_text)
            for uid, unit in units.items():
                if citation.start < unit.end and citation.end > unit.start:
                    required.add((uid, key))
    dispositions = Counter(uid for d in proposal.units for uid in d.unit_ids)
    for uid, count in sorted(dispositions.items()):
        if count > 1:
            issues.append({"code": "duplicate_unit_disposition", "unit_id": uid, "count": count})
    for uid in sorted(units.keys() - dispositions.keys()):
        issues.append({"code": "missing_unit_disposition", "unit_id": uid})
    for uid in sorted(dispositions.keys() - units.keys()):
        issues.append({"code": "unknown_unit", "unit_id": uid})
    provided, raw_seen = set(), set()
    for item in proposal.units:
        for uid in item.unit_ids:
            if item.disposition == "irrelevant" and item.bindings:
                issues.append({"code": "irrelevant_unit_has_bindings", "unit_id": uid})
            if item.disposition != "irrelevant" and not item.bindings:
                issues.append({"code": "missing_unit_bindings", "unit_id": uid})
            for binding in item.bindings:
                key = binding_key(binding)
                pair = (uid, key)
                raw = (uid, binding.kind, binding.owner_id, binding.condition_id)
                if raw in raw_seen:
                    issues.append({"code": "duplicate_binding", **binding_record(pair)})
                raw_seen.add(raw)
                provided.add(pair)
                if key not in constructs:
                    issues.append(
                        {
                            "code": "unknown_binding_identity",
                            **binding_record(pair),
                            "available_owner_bindings": ordered(
                                (uid, k) for k in constructs if k[1] == key[1]
                            ),
                        }
                    )
                elif pair not in required:
                    issues.append(
                        {
                            "code": "evidence_unit_mismatch",
                            **binding_record(pair),
                            "expected_unit_ids": sorted(u for u, k in required if k == key),
                            "evidence": [c.model_dump(mode="json") for c in constructs[key]],
                        }
                    )
                if item.disposition == "unsupported" and binding.kind not in {"gap", "diagnostic"}:
                    issues.append(
                        {"code": "unsupported_unit_has_executable_binding", **binding_record(pair)}
                    )
    for record in ordered(required - provided):
        issues.append({"code": "missing_evidence_binding", **record})
    return {
        "expected_bindings": ordered(required),
        "provided_bindings": ordered(provided),
        "issues": issues,
        "unit_count": len(units),
        "construct_count": len(constructs),
        "qualification": "structural inventory only; no English completeness certification",
    }


def fact_partition(goal, proposal):
    symbols = {s.symbol_id: s for s in (*goal.symbols, *proposal.symbols)}
    facts = {sid for sid, value in symbols.items() if value.kind == "fact"}
    heads = {
        r.target.symbol_id for r in (*proposal.routes, *proposal.requirements, *proposal.exhaustive)
    }
    counts = Counter(c.symbol_id for c in proposal.facts)
    expected = facts - heads
    return {
        "factual_inputs": sorted(expected),
        "source_output_heads": sorted(heads),
        "declared_cards": sorted(counts),
        "missing_cards": sorted(expected - counts.keys()),
        "extra_cards": sorted(counts.keys() - expected),
        "duplicate_cards": sorted(sid for sid, n in counts.items() if n > 1),
    }


def diagnose_goal(public, response, *, answer_mode="conditional"):
    from app.translation import construct_service as service

    report = {"owner": "goal", "valid": False, "issues": []}
    try:
        goal = RouteGoal.model_validate(response)
        symbols = {s.symbol_id: s for s in goal.symbols}
        for target in goal.contract.targets:
            actual = symbols.get(target.symbol_id)
            expected = KIND_FOR_LEVEL[target.level]
            if actual is None or actual.kind != expected:
                report["issues"].append(
                    {
                        "code": "target_kind_mismatch",
                        "symbol_id": target.symbol_id,
                        "decision_level": target.level,
                        "actual_symbol_kind": actual.kind if actual else None,
                        "expected_symbol_kind_for_current_contract": expected,
                        "instruction": "Review the question meaning. Do not mechanically change its decision facet or proposition kind.",
                    }
                )
        service.validate_response("goal", public, response, answer_mode=answer_mode)
        report["valid"] = True
    except (ValueError, KeyError) as error:
        report["validation_error"] = str(error)
    return report


def diagnose_policy(public, goal, response, *, answer_mode="conditional"):
    from app.translation import construct_service as service

    report = {"owner": "policy", "valid": False}
    try:
        value = service._align(public, ConstructTheory.model_validate(response), "policy_text")
        value = normalize_route_theory(goal, value)
        report["inventory"] = inventory_report(public, value)
        report["fact_partition"] = fact_partition(goal, value)
        service.validate_response("policy", public, response, goal, answer_mode=answer_mode)
        report["valid"] = True
    except (ValueError, KeyError) as error:
        report["validation_error"] = str(error)
    return report
