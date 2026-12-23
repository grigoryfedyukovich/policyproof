import json
import os
import random
import subprocess
import sys
from itertools import product
from pathlib import Path

import pytest
from app.translation.sat_diagnostics import (
    boolean,
    completion,
    conjunction,
    evaluate,
    implies,
    local_slice,
    negate,
    probe,
)


def ref(s):
    return {"op": "ref", "symbol_id": s}


def fixture(rules, p=None, q=None):
    return {
        "declarations": [
            {"kind": "symbol", "symbol_id": s, "sort": "Bool"} for s in ("c", "e", "h", "z")
        ],
        "rules": [{"rule_id": "r" + str(i), "assertion": x} for i, x in enumerate(rules)],
        "premise": p or boolean(True),
        "query": q or ref("h"),
        "outputs": ["h"],
        "group_instantiations": [],
    }


def test_direction_and_unsafe_completion_are_distinct():
    necessary = fixture([implies(ref("h"), ref("c"))], ref("c"))
    assert probe(necessary)["finding"] == "OPEN"
    assert probe(completion(necessary))["answer"] == "yes"
    necessary["premise"] = negate(ref("c"))
    assert probe(necessary)["answer"] == "no"
    assert probe(fixture([implies(ref("c"), ref("h"))], negate(ref("c"))))["finding"] == "OPEN"


def test_exception_and_polarity():
    f = fixture(
        [implies(conjunction([ref("c"), negate(ref("e"))]), negate(ref("h")))],
        conjunction([ref("c"), negate(ref("e"))]),
    )
    assert probe(f)["answer"] == "no"
    f["query"] = negate(ref("h"))
    assert probe(f)["answer"] == "yes"
    f["premise"] = conjunction([ref("c"), ref("e")])
    assert probe(f)["finding"] == "OPEN"


def test_inconsistency_is_not_vacuous_success_and_slice_is_explicit():
    f = fixture([ref("h"), ref("z"), negate(ref("z"))])
    assert probe(f)["finding"] == "INCONSISTENT"
    sliced = local_slice(f)
    assert sliced["omitted_rule_ids"] == ["r1", "r2"]
    assert probe(sliced)["answer"] == "yes"
    f = fixture([ref("h"), boolean(False)])
    assert probe(local_slice(f))["finding"] == "INCONSISTENT"


def test_missing_metadata_does_not_prevent_a_formula_query():
    f = fixture([implies(ref("c"), ref("h"))], ref("c"))
    assert probe(f)["answer"] == "yes"
    assert "targets" not in f
    f["query"] = boolean(True)
    assert probe(f)["status"] == "ERROR"


def test_independent_truth_table_against_sat_for_random_boolean_formulas():
    rng = random.Random(31233)

    def tree(depth):
        if depth == 0 or rng.random() < 0.25:
            return (
                ref(rng.choice(["c", "e", "h", "z"]))
                if rng.random() < 0.85
                else boolean(rng.choice([True, False]))
            )
        op = rng.choice(["not", "and", "or", "implies", "eq", "ne"])
        if op == "not":
            return negate(tree(depth - 1))
        if op in ("and", "or"):
            return {"op": op, "args": [tree(depth - 1), tree(depth - 1)]}
        if op == "implies":
            return implies(tree(depth - 1), tree(depth - 1))
        return {"op": op, "left": tree(depth - 1), "right": tree(depth - 1)}

    for _ in range(300):
        f = fixture([tree(3), tree(2)], tree(2), ref("h"))
        worlds = [
            dict(zip(["c", "e", "h", "z"], bits, strict=True))
            for bits in product([False, True], repeat=4)
        ]
        models = [
            a
            for a in worlds
            if all(evaluate(r["assertion"], a) for r in f["rules"]) and evaluate(f["premise"], a)
        ]
        expected = (
            "INCONSISTENT"
            if not models
            else "ENTAILED"
            if all(a["h"] for a in models)
            else "REFUTED"
            if all(not a["h"] for a in models)
            else "OPEN"
        )
        actual = probe(f, support=False)
        assert actual["finding"] == expected


def test_exact_real_division_and_numeric_witnesses():
    f = {
        "declarations": [{"kind": "symbol", "symbol_id": "n", "sort": "Int"}],
        "rules": [],
        "premise": {"op": "eq", "left": ref("n"), "right": {"op": "int", "int_value": 3}},
        "query": {
            "op": "gt",
            "left": {"op": "div", "left": ref("n"), "right": {"op": "int", "int_value": 2}},
            "right": {"op": "real", "real_value": {"numerator": 1, "denominator": 1}},
        },
        "outputs": [],
    }
    assert probe(f)["answer"] == "yes"


def test_completion_support_identifies_missing_positive_route():
    f = fixture([implies(ref("h"), ref("c"))])
    assert probe(f)["factual_completion_support"] == {"yes": "unsat", "no": "sat"}
    assert probe(completion(f))["factual_completion_support"] == {"yes": "sat", "no": "sat"}


@pytest.mark.parametrize("optimize", [[], ["-O"]], ids=["normal", "optimized"])
def test_probe_rejects_invalid_witnesses_regardless_of_python_optimization(optimize):
    code = """
import json
import sys
from unittest.mock import patch

from app.translation.sat_diagnostics import Logic, probe

formula = json.load(sys.stdin)
run_check = Logic.check
results = {"faithful": probe(formula, support=False)}
for field in ("observation_value", "query_value"):
    def corrupt(self, *extras, **kwargs):
        result = run_check(self, *extras, **kwargs)
        if kwargs.get("witness") and result["status"] == "sat":
            result[field] = False
        return result

    with patch.object(Logic, "check", corrupt):
        results[field] = probe(formula, support=False)
print(json.dumps(results))
"""
    backend = Path(__file__).resolve().parents[1] / "backend"
    env = {key: value for key, value in os.environ.items() if key != "PYTHONOPTIMIZE"}
    result = subprocess.run(
        [sys.executable, *optimize, "-B", "-c", code],
        input=json.dumps(fixture([implies(ref("c"), ref("h"))], ref("c"))),
        env=env | {"PYTHONPATH": str(backend)},
        capture_output=True,
        text=True,
        check=True,
    )
    reports = json.loads(result.stdout)
    assert reports["faithful"]["finding"] == "ENTAILED"
    assert reports["observation_value"]["status"] == "ERROR"
    assert reports["query_value"]["status"] == "ERROR"
    assert "submitted premise" in reports["observation_value"]["error"]
    assert "signed query" in reports["query_value"]["error"]
