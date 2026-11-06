"""Versioned synthetic controls with explicit current-claim applicability.

Historical controls remain unchanged. Private parameters and expected judgments
are operator data and must never enter review packets.
"""

from __future__ import annotations

import copy

from bench import care_scope_controls as previous

native = previous.native
POLICY = previous.POLICY
PROTOCOL = "care-scope-explicit-guard-controls-v2"
ref, neg, implies = previous.ref, previous.neg, previous.implies


def make_control(
    scope, measurement, encoding, *, guarded=True, aligned=False, case_id="care-control-v2"
):
    if type(guarded) is not bool:
        raise ValueError("guarded must be a Boolean")
    if scope == "continuing" and guarded and not aligned:
        raise ValueError(
            "guarded ordinary-only continuation is an OPEN counterfactual, not a binary review control"
        )
    cell = copy.deepcopy(
        previous.make_control(scope, measurement, encoding, aligned=aligned, case_id=case_id)
    )
    status = "new_claim" if encoding == "a" else "initial_claim_context"
    cell["symbols"]["new_claim"] = status
    public, initial = cell["public"], cell["initial"]
    clarification = (
        "The situation in this question is a new claim."
        if scope == "new"
        else "The situation in this question is continuation of my existing award, not a new claim."
    )
    public["scenario"] += " " + clarification
    target = copy.deepcopy(cell["sealed_target"]["target"])
    target["identity"]["parts"][0]["scope"] = [dict(source="scenario", quote=public["scenario"])]
    target["scope_description"] = public["scenario"]
    cell["sealed_target"] = native.evaluation.seal_target(public, target)
    initial["declarations"].insert(
        0,
        dict(
            symbol_id=status,
            sort="Bool",
            role="fact",
            description="The situation in the current question is a new claim rather than continuation of an existing award.",
        ),
    )
    initial["observations"].insert(
        0,
        dict(
            origin="external_fact",
            assertion=ref(status) if scope == "new" else neg(ref(status)),
            evidence=[dict(source="scenario", quote=clarification)],
            interpretation="The scenario explicitly identifies the current question's claim status.",
        ),
    )
    assertion = initial["rules"][0]["assertion"]
    if aligned:
        assertion["antecedent"] = dict(op="and", args=[neg(ref(status)), assertion["antecedent"]])
    elif guarded:
        assertion["antecedent"] = dict(op="and", args=[ref(status), assertion["antecedent"]])
    # Rule IDs, explanations, cited source and current facts stay identical in
    # guarded/unguarded contrasts; only the applicability expression changes.
    scenario_defect = not aligned and (scope == "continuing" or measurement == "approximate")
    commitment_defect = not aligned and (not guarded or measurement == "approximate")
    cell["private_hypothesis"] = dict(
        scenario_derivation="defective" if scenario_defect else "supported",
        included_commitment_fidelity="defective" if commitment_defect else "supported",
        source_answer="yes"
        if scope == "continuing"
        else "no"
        if measurement == "exact"
        else "undetermined",
        mechanisms=(
            []
            if aligned
            else (["unqualified_rule_overbreadth"] if not guarded else [])
            + (["approximation_hardening"] if measurement == "approximate" else [])
        ),
        qualification="Prospective authored synthetic criteria, not real-policy precision evidence.",
    )
    cell["parameters"] = dict(
        scope=scope, measurement=measurement, encoding=encoding, guarded=guarded, aligned=aligned
    )
    return cell


def matrix():
    cells = []
    for encoding in ("a", "b"):
        for guarded in (True, False):
            cells.append(
                make_control(
                    "new",
                    "exact",
                    encoding,
                    guarded=guarded,
                    case_id=f"guard-control-{len(cells) + 1:03d}",
                )
            )
    for encoding in ("a", "b"):
        cells.append(
            make_control(
                "new", "approximate", encoding, case_id=f"guard-control-{len(cells) + 1:03d}"
            )
        )
    for measurement in ("exact", "approximate"):
        for encoding in ("a", "b"):
            cells.append(
                make_control(
                    "continuing",
                    measurement,
                    encoding,
                    aligned=True,
                    case_id=f"guard-control-{len(cells) + 1:03d}",
                )
            )
    return cells
