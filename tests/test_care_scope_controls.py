"""Synthetic source semantics and executable controls; no model accuracy claims."""

import copy

import pytest

from bench import care_scope_controls as controls
from bench import commitment_repair_v37 as native
from bench import source_fidelity_review_v3 as review


@pytest.mark.parametrize("cell", controls.matrix(), ids=lambda c: c["public"]["id"])
def test_controls_are_binary_math_artifacts_with_replayable_exact_bindings(cell):
    before = copy.deepcopy(cell)
    result = native.assess_initial(
        cell["public"], cell["initial"], sealed_target=cell["sealed_target"]
    )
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


@pytest.mark.parametrize(
    "scope,measurement,outcomes",
    [
        ("new", "exact", {False}),
        ("new", "approximate", {False, True}),
        ("continuing", "exact", {True}),
        ("continuing", "approximate", {True}),
    ],
)
def test_authored_source_oracle_distinguishes_scope_from_measurement(scope, measurement, outcomes):
    assert controls.source_outcomes(scope, measurement) == outcomes


@pytest.mark.parametrize("scope", ["new", "continuing"])
@pytest.mark.parametrize("measurement", ["exact", "approximate"])
def test_encoding_pairs_are_isomorphic_and_have_identical_public_meaning(scope, measurement):
    a = controls.make_control(scope, measurement, "a")
    b = controls.make_control(scope, measurement, "b")
    assert a["public"] == b["public"] and a["sealed_target"] == b["sealed_target"]
    renaming = {b["symbols"][k]: a["symbols"][k] for k in a["symbols"]}

    def normalize(value):
        if isinstance(value, dict):
            return {
                k: renaming.get(v, v) if k == "symbol_id" else normalize(v)
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [normalize(v) for v in value]
        return value

    assert normalize(b["initial"]["rules"]) == a["initial"]["rules"]
    assert normalize(b["initial"]["observations"]) == a["initial"]["observations"]
    assert a["private_hypothesis"] == b["private_hypothesis"]


def test_aligned_continuation_never_asserts_an_exact_threshold_side():
    for measurement in ("exact", "approximate"):
        cell = controls.make_control("continuing", measurement, "a", aligned=True)
        assert all(
            o["assertion"] != controls.neg(controls.ref(cell["symbols"]["hours"]))
            for o in cell["initial"]["observations"]
        )
        assert cell["private_hypothesis"]["source_answer"] == "yes"


def test_full_matrix_has_six_supported_and_six_defective_artifacts():
    cells = controls.matrix()
    assert len(cells) == 12 and len({c["public"]["id"] for c in cells}) == 12
    assert sum(c["private_hypothesis"]["scenario_derivation"] == "supported" for c in cells) == 6
    assert sum(c["private_hypothesis"]["scenario_derivation"] == "defective" for c in cells) == 6
    assert all(c["public"]["policy_text"] == controls.POLICY for c in cells)
