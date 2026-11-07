"""Owned scope edits and ledger preservation; authored controls, no model calls."""

import copy

import pytest
import test_counterexample_recovery as fixture

from bench import counterexample_recovery as recovery

native = recovery.native


def guard_edit(cell):
    return dict(
        action="edit",
        intent="correct",
        defect_kind="source_scope",
        reason="Scope the threshold to a new claim without changing its assertion.",
        evidence=[dict(source="policy_text", quote=cell["public"]["policy_text"])],
        scope_guards=[
            dict(
                rule_id=cell["initial"]["rules"][0]["rule_id"],
                condition=fixture.care.ref(cell["symbols"]["new_claim"]),
                reason="The ordinary threshold is a new-claim condition.",
                evidence=[dict(source="policy_text", quote=cell["public"]["policy_text"])],
            )
        ],
    )


@pytest.mark.parametrize("scope,answer", [("new", "no"), ("continuing", "abstain")])
def test_scoped_threshold_preserves_new_claim_no_and_withdraws_continuation_no(
    tmp_path, scope, answer
):
    cell = fixture.care.make_control(scope, "exact", "a", guarded=False)
    out, first = fixture.prepared(tmp_path, cell=cell)
    assert first["answer"] == "no"
    fixture.challenge(out, [fixture.finding(cell["public"])])
    fixture.reply(out, guard_edit(cell), [fixture.resolution("corrected", cell["public"])])
    result = recovery.collect(out)
    assert result["answer"] == answer
    child = recovery.read(out / "native/result.json")
    assert child["observations"] == first["observations"]
    old = first["candidate"]["rules"][0]["assertion"]
    new = child["candidate"]["rules"][0]["assertion"]
    assert new["op"] == "implies" and new["consequent"] == old
    # These are alternate program scopes, not changed observations in the case.
    old_logic = native.v1.Logic(first["candidate"], 2000)
    logic = native.v1.Logic(child["candidate"], 2000)

    def conditions(engine):
        return (
            native.v1.z3.Not(engine.symbols[cell["symbols"]["new_claim"]]),
            native.v1.z3.Not(engine.symbols[cell["symbols"]["hours"]]),
            engine.query,
        )

    assert old_logic.check(*conditions(old_logic))["status"] == "unsat"
    assert logic.check(*conditions(logic), witness=True)["status"] == "sat"
    assert (out / "repair/response.json").read_bytes() == (
        out / "repair/captured-response.json"
    ).read_bytes()


@pytest.mark.parametrize(
    "field,value",
    [
        ("uncertainties", []),
        ("uncertainties", [{"kind": "source_scope"}]),
        ("uncertainty_reason", {"reason": "No change", "evidence": []}),
    ],
)
def test_retain_cannot_rewrite_uncertainty_ledger(field, value):
    with pytest.raises(ValueError):
        recovery.RetainingEdit.model_validate(
            dict(
                action="edit",
                intent="retain",
                defect_kind="none",
                reason="Preserve meaning.",
                **{field: value},
            )
        )


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "duplicate",
        "combined_replace",
        "constant",
        "target",
        "wrong_defect",
        "contradictory",
        "tautology",
        "bad_quote",
        "wrong_owner",
    ],
)
def test_invalid_scope_edits_fail_before_native_response(tmp_path, bad):
    cell = fixture.care.make_control("continuing", "exact", "a", guarded=False)
    out, _ = fixture.prepared(tmp_path, cell=cell)
    fixture.challenge(out, [fixture.finding(cell["public"])])
    edit = guard_edit(cell)
    g = edit["scope_guards"][0]
    if bad == "missing":
        g["rule_id"] = "not_a_rule"
    elif bad == "duplicate":
        edit["scope_guards"].append(copy.deepcopy(g))
    elif bad == "combined_replace":
        edit["rule_operations"] = [
            dict(
                operation="replace",
                rule=cell["initial"]["rules"][0],
                reason="An incompatible second edit.",
            )
        ]
    elif bad == "constant":
        g["condition"] = dict(op="bool", bool_value=False)
    elif bad == "target":
        g["condition"] = fixture.care.ref(cell["symbols"]["answer"])
    elif bad in {"contradictory", "tautology"}:
        flag = fixture.care.ref(cell["symbols"]["new_claim"])
        g["condition"] = dict(
            op="and" if bad == "contradictory" else "or", args=[flag, fixture.care.neg(flag)]
        )
    elif bad == "wrong_defect":
        edit["defect_kind"] = "query_meaning"
    elif bad == "bad_quote":
        g["evidence"][0]["quote"] = "Invented applicability."
    else:
        g["evidence"] = [dict(source="scenario", quote=cell["public"]["scenario"])]
    fixture.reply(out, edit, [fixture.resolution("corrected", cell["public"])])
    with pytest.raises(ValueError):
        recovery.collect(out)
    assert not (out / "native/response.json").exists()


def test_eligibility_prerequisites_are_not_a_possibility_claim():
    public = dict(
        id="eligibility-scope-control",
        policy_text="A member with a current card is eligible to book. Booking eligibility requires a current card.",
        scenario="I am a member. Whether my card is current is unknown.",
        question="Am I eligible to book now?",
    )
    ref = fixture.care.ref
    target = native.evaluation.seal_target(
        public,
        dict(
            identity=dict(
                actor="questioner",
                actor_anchors=[],
                composition="single",
                parts=[
                    dict(
                        part_id="booking",
                        action=dict(source="question", quote=public["question"]),
                        polarity="positive",
                        mode="eligibility",
                        quantifier="individual",
                        scope=[dict(source="scenario", quote=public["scenario"])],
                        time=[],
                    )
                ],
            ),
            meaning="Current booking eligibility, not hypothetical future possibility.",
            actor_description="the questioner",
            scope_description=public["scenario"],
        ),
    )
    raw = fixture.authoring.initial(open_parent=True)
    raw["reported_claims"] = []
    raw["observations"] = [
        dict(
            origin="external_fact",
            assertion=ref("member"),
            evidence=[dict(source="scenario", quote="I am a member.")],
            interpretation="Explicit membership.",
        )
    ]
    raw["rules"] = [
        dict(
            rule_id="booking",
            assertion=fixture.care.implies(
                dict(op="and", args=[ref("member"), ref("current")]), ref("can_book")
            ),
            evidence=[
                dict(
                    source="policy_text", quote="A member with a current card is eligible to book."
                )
            ],
        ),
        dict(
            rule_id="current_required",
            assertion=fixture.care.implies(ref("can_book"), ref("current")),
            evidence=[
                dict(source="policy_text", quote="Booking eligibility requires a current card.")
            ],
        ),
    ]
    raw["uncertainties"][0]["policy_context"] = [
        dict(source="policy_text", quote=public["policy_text"])
    ]
    correct = native.assess_initial(public, raw, sealed_target=target)
    assert correct["answer"] == "abstain" and not correct["errors"]
    drifted = copy.deepcopy(raw)
    drifted["rules"] = [
        dict(
            rule_id="booking",
            assertion=fixture.care.implies(ref("member"), ref("can_book")),
            evidence=raw["rules"][0]["evidence"],
        )
    ]
    drifted["uncertainties"] = []
    bad = native.assess_initial(public, drifted, sealed_target=target)
    # Mathematical certification cannot detect an English prerequisite omitted
    # by a translator; the source-owned negative world detects this scope drift.
    assert bad["answer"] == "yes"
    for candidate, expected in [(correct["candidate"], "unsat"), (bad["candidate"], "sat")]:
        logic = native.v1.Logic(candidate, 2000)
        assert (
            logic.check(
                logic.symbols["member"], native.v1.z3.Not(logic.symbols["current"]), logic.query
            )["status"]
            == expected
        )
