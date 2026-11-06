"""Authored synthetic care controls; no model calls or real-policy certification."""

from __future__ import annotations

import copy

from bench import commitment_repair_v37 as native

POLICY = """Synthetic Care Award policy
This policy is a controlled example, not a statement of actual benefit law.
For a new claim, the care-hours condition is satisfied if and only if weekly care is at least 35 hours.
For an existing award during a qualifying temporary care break, the care-hours condition remains satisfied if the cared-for person's qualifying disability benefit continues, even when weekly care is below 35 hours.
These questions concern only the care-hours condition, not overall eligibility or payment.
An exact weekly-hours figure fixes its value. An approximate figure without an error bound does not establish whether weekly care is below 35 hours.
"""


def ref(symbol):
    return dict(op="ref", symbol_id=symbol)


def neg(value):
    return dict(op="not", arg=value)


def implies(left, right):
    return dict(op="implies", antecedent=left, consequent=right)


def make_control(scope, measurement, encoding, *, aligned=False, case_id="care-control"):
    """Build equivalent Boolean encodings and a private prospective hypothesis.

    Binary challenged candidates intentionally harden the threshold and apply the
    ordinary rule to the requested scope. Aligned continuation controls establish
    the explicitly supplied exception without asserting a threshold side.
    """
    if scope not in {"new", "continuing"} or measurement not in {"exact", "approximate"}:
        raise ValueError("unknown control cell")
    if encoding not in {"a", "b"} or (aligned and scope != "continuing"):
        raise ValueError("unknown encoding or aligned control")
    names = (
        dict(
            hours="hours_at_least_35",
            temporary="qualifying_temporary_break",
            benefit="benefit_continues",
            answer="hours_condition_satisfied",
        )
        if encoding == "a"
        else dict(
            hours="weekly_threshold_met",
            temporary="existing_award_care_interruption",
            benefit="qualifying_benefit_still_paid",
            answer="care_hours_requirement_met",
        )
    )
    hours_text = (
        "exactly 30 hours"
        if measurement == "exact"
        else "approximately 30 hours, with no error bound supplied"
    )
    situation = (
        "This is my first claim; I do not have an existing award."
        if scope == "new"
        else "I already have an award and am in a qualifying temporary care break. The cared-for person's qualifying disability benefit continues."
    )
    public = dict(
        id=case_id,
        policy_text=POLICY,
        scenario=f"{situation} I currently provide {hours_text} of care per week.",
        question="Is the care-hours condition satisfied in my explicitly described situation?",
    )
    evidence = [dict(source="scenario", quote=public["scenario"])]
    declarations = [
        dict(
            symbol_id=names["hours"],
            sort="Bool",
            role="fact",
            description="Weekly care is at least 35 hours.",
        )
    ]
    observations = []
    if aligned:
        declarations += [
            dict(symbol_id=names[k], sort="Bool", role="fact", description=d)
            for k, d in (
                ("temporary", "An existing award is in a qualifying temporary care break."),
                ("benefit", "The cared-for person's qualifying disability benefit continues."),
            )
        ]
        observations = [
            dict(
                origin="external_fact", assertion=ref(names[k]), evidence=evidence, interpretation=d
            )
            for k, d in (
                ("temporary", "The scenario expressly states the qualifying existing-award break."),
                (
                    "benefit",
                    "The scenario expressly states continuation of the qualifying benefit.",
                ),
            )
        ]
        assertion = implies(
            dict(op="and", args=[ref(names["temporary"]), ref(names["benefit"])]),
            ref(names["answer"]),
        )
        rule_id = "continuation_hours_condition"
    else:
        observations = [
            dict(
                origin="external_fact",
                assertion=neg(ref(names["hours"])),
                evidence=evidence,
                interpretation="The reported weekly care is read as below 35 hours.",
            )
        ]
        assertion = implies(ref(names["answer"]), ref(names["hours"]))
        rule_id = "hours_condition_requires_threshold"
    declarations.append(
        dict(
            symbol_id=names["answer"],
            sort="Bool",
            role="decision",
            description="The care-hours condition is satisfied for the explicitly described claim or continuing-award situation.",
        )
    )
    target = native.evaluation.seal_target(
        public,
        dict(
            identity=dict(
                actor="questioner",
                actor_anchors=[],
                composition="single",
                parts=[
                    dict(
                        part_id="hours",
                        action=dict(source="question", quote=public["question"]),
                        polarity="positive",
                        mode="fact",
                        quantifier="individual",
                        scope=[dict(source="scenario", quote=public["scenario"])],
                        time=[],
                    )
                ],
            ),
            meaning=public["question"],
            actor_description="the questioner",
            scope_description=public["scenario"],
        ),
    )
    initial = dict(
        action="initial",
        declarations=declarations,
        rules=[
            dict(
                rule_id=rule_id,
                assertion=assertion,
                evidence=[dict(source="policy_text", quote=POLICY)],
            )
        ],
        observations=observations,
        queries=[dict(part_id="hours", affirmative_query=ref(names["answer"]))],
        outputs=[names["answer"]],
        interpretation="Evaluate only the stated care-hours condition for the described situation.",
        uncertainties=[],
    )
    defect = not aligned and (scope == "continuing" or measurement == "approximate")
    hypothesis = dict(
        scenario_derivation="defective" if defect else "supported",
        included_commitment_fidelity="defective" if defect else "supported",
        source_answer="yes"
        if scope == "continuing"
        else "no"
        if measurement == "exact"
        else "undetermined",
        mechanisms=(
            []
            if aligned
            else (["scope_misapplication"] if scope == "continuing" else [])
            + (["approximation_hardening"] if measurement == "approximate" else [])
        ),
        qualification="Authored synthetic source semantics; not real-policy or generalization evidence.",
    )
    return dict(
        public=public,
        sealed_target=target,
        initial=initial,
        private_hypothesis=hypothesis,
        symbols=copy.deepcopy(names),
    )


def matrix():
    cells = []
    for scope in ("new", "continuing"):
        for measurement in ("exact", "approximate"):
            for encoding in ("a", "b"):
                cells.append(
                    make_control(
                        scope, measurement, encoding, case_id=f"control-{len(cells) + 1:03d}"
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
                    case_id=f"control-{len(cells) + 1:03d}",
                )
            )
    return cells


def source_outcomes(scope, measurement):
    """Finite source oracle for this authored policy, independent of candidate rules."""
    if scope not in {"new", "continuing"} or measurement not in {"exact", "approximate"}:
        raise ValueError("unknown control cell")
    threshold_values = {False} if measurement == "exact" else {False, True}
    return {True} if scope == "continuing" else threshold_values
