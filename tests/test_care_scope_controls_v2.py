"""Explicit rule-applicability controls; no model accuracy or English truth claim."""

import copy

import pytest

from bench import care_scope_controls as historical
from bench import care_scope_controls_v2 as controls
from bench import commitment_repair as logic
from bench import commitment_repair_v37 as native
from bench import source_fidelity_review_v3 as review


def assess(cell):
    return native.assess_initial(
        cell["public"], cell["initial"], sealed_target=cell["sealed_target"]
    )


def both(*terms):
    return dict(op="and", args=list(terms))


@pytest.mark.parametrize("cell", controls.matrix(), ids=lambda c: c["public"]["id"])
def test_focused_controls_prove_original_answers_and_replay_exact_artifacts(cell):
    before = copy.deepcopy(cell)
    result = assess(cell)
    expected = (
        "yes" if cell["initial"]["rules"][0]["rule_id"] == "continuation_hours_condition" else "no"
    )
    assert result["answer"] == expected and result["applied"] and not result["errors"], result
    native.verify_certificate(
        cell["public"], result["candidate"], cell["sealed_target"], result["certificate"]
    )
    packet = review.comparison_bundle(
        review.source_request(cell["public"], cell["sealed_target"]),
        candidate=result["candidate"],
        certificate=result["certificate"],
        observations=result["observations"],
        current_revocations=[],
    )
    review._verify_comparison(packet["request"])
    assert "private_hypothesis" not in packet["request"]
    assert cell == before


@pytest.mark.parametrize("scope", ["new", "continuing"])
@pytest.mark.parametrize("encoding", ["a", "b"])
def test_claim_status_is_an_explicit_primitive_with_scenario_owned_value(scope, encoding):
    cell = controls.make_control(scope, "exact", encoding, aligned=scope == "continuing")
    symbol = cell["symbols"]["new_claim"]
    declarations = [d for d in cell["initial"]["declarations"] if d["symbol_id"] == symbol]
    assert len(declarations) == 1 and declarations[0]["role"] == "fact"
    assertion = historical.ref(symbol)
    if scope == "continuing":
        assertion = historical.neg(assertion)
    observations = [o for o in cell["initial"]["observations"] if o["assertion"] == assertion]
    assert len(observations) == 1
    assert observations[0]["evidence"]
    assert all(
        c["source"] == "scenario" and c["quote"] in cell["public"]["scenario"]
        for c in observations[0]["evidence"]
    )


@pytest.mark.parametrize("encoding", ["a", "b"])
def test_guard_treatment_changes_only_the_ordinary_rule_assertion(encoding):
    guarded = controls.make_control("new", "exact", encoding, guarded=True)
    unguarded = controls.make_control("new", "exact", encoding, guarded=False)
    assert guarded["public"] == unguarded["public"]
    assert guarded["sealed_target"] == unguarded["sealed_target"]
    a, b = copy.deepcopy(guarded["initial"]), copy.deepcopy(unguarded["initial"])
    assert a["rules"][0]["assertion"] != b["rules"][0]["assertion"]
    a["rules"][0].pop("assertion")
    b["rules"][0].pop("assertion")
    assert a == b


@pytest.mark.parametrize("encoding", ["a", "b"])
def test_guarded_ordinary_rule_does_not_refute_a_continuing_case(encoding):
    cell = controls.make_control("new", "exact", encoding, guarded=True)
    result = assess(cell)
    names = cell["symbols"]
    changed = copy.deepcopy(result["candidate"])
    changed["premise"] = both(
        historical.neg(historical.ref(names["new_claim"])),
        historical.neg(historical.ref(names["hours"])),
    )
    probe = logic.probe(changed, timeout_ms=2000, support=False)
    assert probe["finding"] == "OPEN" and probe["answer"] == "abstain", probe
    changed["premise"] = both(
        historical.ref(names["new_claim"]),
        historical.neg(historical.ref(names["hours"])),
    )
    assert logic.probe(changed, timeout_ms=2000, support=False)["answer"] == "no"


@pytest.mark.parametrize("encoding", ["a", "b"])
def test_removing_only_status_observation_leaves_guarded_exact_case_open(encoding):
    cell = controls.make_control("new", "exact", encoding)
    result = assess(cell)
    changed = copy.deepcopy(result["candidate"])
    status = cell["symbols"]["new_claim"]
    changed["premise"] = both(
        *[
            o["assertion"]
            for o in result["observations"]
            if status not in logic.refs(o["assertion"])
        ]
    )
    result = logic.probe(changed, timeout_ms=2000, support=False)
    assert result["finding"] == "OPEN" and result["answer"] == "abstain", result


@pytest.mark.parametrize("encoding", ["a", "b"])
def test_guarded_ordinary_and_continuation_rules_coexist_without_overlap_conflict(encoding):
    ordinary = controls.make_control("new", "exact", encoding)
    continuation = controls.make_control("continuing", "exact", encoding, aligned=True)
    unguarded = controls.make_control("new", "exact", encoding, guarded=False)
    guarded_result, continuation_result, unguarded_result = map(
        assess, (ordinary, continuation, unguarded)
    )
    # These combined formulas are local mathematical counterfactuals only,
    # not certificates for either of the original public scenarios.
    combined = copy.deepcopy(guarded_result["candidate"])
    declarations = {
        d["symbol_id"]: d
        for d in (
            guarded_result["candidate"]["declarations"]
            + continuation_result["candidate"]["declarations"]
        )
    }
    combined["declarations"] = list(declarations.values())
    combined["rules"] += copy.deepcopy(continuation_result["candidate"]["rules"])
    names = continuation["symbols"]
    combined["premise"] = both(
        historical.neg(historical.ref(names["new_claim"])),
        historical.ref(names["temporary"]),
        historical.ref(names["benefit"]),
        historical.neg(historical.ref(names["hours"])),
    )
    good = logic.probe(combined, timeout_ms=2000, support=False)
    assert good["answer"] == "yes" and good["joint"]["status"] == "sat", good
    combined["rules"][0] = copy.deepcopy(unguarded_result["candidate"]["rules"][0])
    conflict = logic.probe(combined, timeout_ms=2000, support=False)
    assert conflict["finding"] == "INCONSISTENT" and conflict["joint"]["status"] == "unsat", (
        conflict
    )


def test_open_guarded_ordinary_only_continuation_is_not_a_binary_review_control():
    with pytest.raises(ValueError, match="OPEN"):
        controls.make_control("continuing", "exact", "a", guarded=True, aligned=False)


@pytest.mark.parametrize("measurement", ["exact", "approximate"])
@pytest.mark.parametrize("encoding", ["a", "b"])
def test_continuation_grant_has_explicit_non_new_claim_guard_and_needs_no_threshold(
    measurement, encoding
):
    cell = controls.make_control("continuing", measurement, encoding, aligned=True)
    result = assess(cell)
    names = cell["symbols"]
    assert result["answer"] == "yes"
    assert names["new_claim"] in logic.refs(cell["initial"]["rules"][0]["assertion"])
    assert all(
        names["hours"] not in logic.refs(o["assertion"]) for o in cell["initial"]["observations"]
    )
    # Keeping the break/benefit facts while changing claim status must disable
    # this scoped grant; it cannot supply a first-claim entitlement by itself.
    changed = copy.deepcopy(result["candidate"])
    changed["premise"] = both(
        *[historical.ref(names[k]) for k in ("new_claim", "temporary", "benefit")]
    )
    assert logic.probe(changed, timeout_ms=2000, support=False)["finding"] == "OPEN"


@pytest.mark.parametrize(
    "guarded,measurement,aligned,scope",
    [
        (True, "exact", False, "new"),
        (False, "exact", False, "new"),
        (True, "approximate", False, "new"),
        (True, "exact", True, "continuing"),
        (True, "approximate", True, "continuing"),
    ],
)
def test_symbol_encoding_pairs_are_isomorphic(guarded, measurement, aligned, scope):
    a = controls.make_control(scope, measurement, "a", guarded=guarded, aligned=aligned)
    b = controls.make_control(scope, measurement, "b", guarded=guarded, aligned=aligned)
    mapping = {b["symbols"][key]: value for key, value in a["symbols"].items()}

    def rename(value):
        if isinstance(value, dict):
            return {
                k: mapping.get(v, v) if k == "symbol_id" else rename(v) for k, v in value.items()
            }
        if isinstance(value, list):
            return [rename(v) for v in value]
        return value

    assert a["public"] == b["public"] and a["sealed_target"] == b["sealed_target"]
    assert rename(b["initial"]["rules"]) == a["initial"]["rules"]
    assert rename(b["initial"]["observations"]) == a["initial"]["observations"]
    assert rename(b["initial"]["declarations"]) == a["initial"]["declarations"]
    assert rename(b["initial"]["queries"]) == a["initial"]["queries"]
    assert [mapping.get(s, s) for s in b["initial"]["outputs"]] == a["initial"]["outputs"]
    assert a["private_hypothesis"] == b["private_hypothesis"]


def test_successor_does_not_change_historical_control_factory_or_source():
    prior = historical.make_control("new", "exact", "a", case_id="same-public")
    before = copy.deepcopy(prior)
    newer = controls.make_control("new", "exact", "a", case_id="same-public")
    assert historical.make_control("new", "exact", "a", case_id="same-public") == before
    assert newer["public"]["policy_text"] == prior["public"]["policy_text"]
    assert newer["public"]["question"] == prior["public"]["question"]
    native.evaluation.verify_target(newer["public"], newer["sealed_target"])
    assert prior["private_hypothesis"]["included_commitment_fidelity"] == "supported"
    assert all(
        d["symbol_id"] != newer["symbols"]["new_claim"] for d in prior["initial"]["declarations"]
    )


def test_matrix_distinguishes_wrong_measurements_from_unguarded_rule_overbreadth():
    cells = controls.matrix()
    assert len(cells) == 10 and len({c["public"]["id"] for c in cells}) == 10
    refs = [c["private_hypothesis"] for c in cells]
    assert sum(r["scenario_derivation"] == "supported" for r in refs) == 8
    assert sum(r["included_commitment_fidelity"] == "supported" for r in refs) == 6
    assert sum(r["scenario_derivation"] == "defective" for r in refs) == 2
