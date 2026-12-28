import json
import subprocess
import sys
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path

from bench.policy_disagreement import r83d_questions as rq


def vector(bits, reserved=0):
    """Encode four tested development coordinates plus arbitrary holdout bits."""
    chars = ["0"] * 64
    for row, bit in zip((0, 1, 2, 3), bits, strict=True):
        chars[row] = str(bit)
    for row in range(4, 64):
        chars[row] = str((reserved >> (row - 4)) & 1)
    return "".join(chars)


def oracle(signatures, rows):
    """Small independent exhaustive adaptive decision-tree oracle."""

    @lru_cache(None)
    def solve(state, remaining):
        if state.bit_count() <= 1:
            return state.bit_count()
        if remaining == 0:
            return state.bit_count()
        answer = state.bit_count()
        for row in rows:
            yes = sum(1 << i for i, sig in enumerate(signatures) if sig[row] == "1")
            left, right = state & yes, state & ~yes
            if left and right:
                answer = min(answer, max(solve(left, remaining - 1), solve(right, remaining - 1)))
        return answer

    full = (1 << len(signatures)) - 1
    return [solve(full, k) for k in range(4)]


class QuestionPlannerTests(unittest.TestCase):
    def test_weighted_and_signature_optima_can_choose_different_questions(self):
        dev = list(range(16))
        patterns = ((0, 0, 0, 0), (0, 1, 0, 0), (1, 0, 0, 0), (1, 1, 0, 0))
        weights = (5, 4, 1, 1)
        vectors = [
            vector(pattern)[:16] + format(alias, "048b")
            for pattern, weight in zip(patterns, weights, strict=True)
            for alias in range(weight)
        ]
        result = rq.plan_family(vectors, dev, budget=3)
        self.assertEqual(result["signature_trees_by_budget"][1]["profile_index"], 0)
        self.assertEqual(result["behavior_trees_by_budget"][1]["profile_index"], 1)
        self.assertEqual(result["worst_surviving_behaviors_by_budget"], [11, 6, 5, 5])
        self.assertEqual(result["worst_surviving_signatures_by_budget"], [4, 2, 1, 1])

    def test_exact_small_adaptive_costs_match_exhaustive_oracle(self):
        dev = [0, 1, 2, 3] + list(range(4, 16))
        cases = [
            ["0000", "0001", "0010", "0100", "1000"],
            ["0000", "0011", "1100", "1111"],
            ["0000", "0001", "0011", "0111", "1111", "1010"],
        ]
        for patterns in cases:
            vectors = [vector(tuple(map(int, p))) for p in patterns]
            got = rq.plan_family(vectors, dev, budget=3)
            self.assertEqual(
                got["worst_surviving_signatures_by_budget"], oracle(patterns, range(4))
            )
            self.assertEqual(
                got["minimum_worst_case_questions_for_signatures"],
                next((k for k, n in enumerate(oracle(patterns, range(4))) if n == 1), 4),
            )

    def test_reserved_only_differences_are_impossible_to_discriminate(self):
        dev = list(range(16))
        a_chars, b_chars = ["0"] * 64, ["0"] * 64
        a_chars[16], b_chars[17] = "1", "1"
        a, b = "".join(a_chars), "".join(b_chars)
        report = rq.plan_family([a, b], dev, budget=3)
        self.assertEqual(report["distinct_behaviors"], 2)
        self.assertEqual(report["development_signatures"], 1)
        self.assertFalse(report["all_behaviors_separable"])
        self.assertEqual(report["minimum_worst_case_questions_for_signatures"], 0)
        self.assertEqual(report["groups"][0]["ambiguous_reserved_count"], 2)

    def test_validation_rejects_bad_budget_indices_and_vectors(self):
        good = ["0" * 64]
        for budget in (True, -1, 17, 1.0):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                rq.plan_family(good, list(range(16)), budget)
        for dev in (
            list(range(15)),
            list(range(15)) + [14],
            list(range(15)) + [64],
            [False] + list(range(1, 16)),
        ):
            with self.subTest(dev=dev), self.assertRaises(ValueError):
                rq.plan_family(good, dev)
        for vectors in ([], ["0" * 63], ["0" * 63 + "2"], [None]):
            with self.subTest(vectors=vectors), self.assertRaises(ValueError):
                rq.plan_family(vectors, list(range(16)))

    def test_cli_is_deterministic_and_index_export_has_only_indices(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            inv = {
                "family": {
                    "candidates": [{"vector": vector((0,) * 4)}, {"vector": vector((1, 0, 0, 0))}]
                }
            }
            idx = {"family": list(range(16))}
            (d / "inventory.json").write_text(json.dumps(inv), encoding="utf-8")
            (d / "indices.json").write_text(json.dumps(idx), encoding="utf-8")
            outputs = []
            for name in ("one.json", "two.json"):
                subprocess.run(
                    [
                        sys.executable,
                        str(Path(rq.__file__)),
                        "plan",
                        str(d / "inventory.json"),
                        str(d / "indices.json"),
                        "--budget",
                        "2",
                        str(d / name),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                outputs.append((d / name).read_bytes())
            self.assertEqual(outputs[0], outputs[1])

            guard = {"family": {str(i): "opaque-label" for i in range(16)}}
            (d / "r6.json").write_text(json.dumps(guard), encoding="utf-8")
            (d / "r77.json").write_text(json.dumps(guard), encoding="utf-8")
            subprocess.run(
                [
                    sys.executable,
                    str(Path(rq.__file__)),
                    "indices",
                    str(d / "r6.json"),
                    str(d / "r77.json"),
                    str(d / "export.json"),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            exported = json.loads((d / "export.json").read_text(encoding="utf-8"))
            self.assertEqual(
                exported, {"r6-family": list(range(16)), "r77-family": list(range(16))}
            )
            self.assertNotIn("opaque-label", (d / "export.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
