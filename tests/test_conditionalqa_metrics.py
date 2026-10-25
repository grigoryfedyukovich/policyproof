"""Compatibility with the independently executed original evaluator."""
import copy
import itertools
import json
import math
import random
from pathlib import Path

import pytest

from bench.conditionalqa_metrics import _best_assignment, score_answers

ORACLE = json.loads((Path(__file__).parent / "fixtures/conditionalqa_metric_oracle.json").read_text())


@pytest.mark.parametrize("case", ORACLE["cases"], ids=lambda _: None)
def test_matches_original_evaluator_on_synthetic_branch_sets(case):
    original = copy.deepcopy(case)
    scores = score_answers(case["prediction"], case["reference"])
    assert [scores[k] for k in ("EM", "EM_with_conditions", "F1", "F1_with_conditions")] == pytest.approx(case["expected"])
    assert case == original


def test_assignment_against_independent_exhaustive_enumeration():
    rng = random.Random(12)
    for n in range(1, 6):
        for m in range(n, 7):
            matrix = [[rng.randrange(10) / 10 for _ in range(m)] for _ in range(n)]
            expected = max(sum(matrix[i][j] for i, j in enumerate(order))
                           for order in itertools.permutations(range(m), n))
            assert _best_assignment(matrix) == pytest.approx(expected)


def test_both_polarities_and_conditions_are_scored_independently():
    refs = [["yes", ["<p>A</p>"]], ["no", ["<p>B</p>"]]]
    result = score_answers(list(reversed(refs)), refs)
    assert all(v == 1 for v in result.values())
    wrong = score_answers([["yes", ["<p>B</p>"]], ["no", ["<p>A</p>"]]], refs)
    assert wrong["EM"] == 1 and wrong["EM_with_conditions"] == 0


def test_extra_answers_are_discounted_and_missing_answers_are_not_dropped():
    assert score_answers([["yes", []], ["no", []]], [["yes", []]])["EM"] == pytest.approx(math.exp(-1))
    assert score_answers([["yes", []]], [["yes", []], ["no", []]])["EM"] == 0.5


def test_official_condition_em_is_condition_f1_weighted_not_exact_match():
    score = score_answers([["yes", ["A"]]], [["yes", ["A", "B"]]])
    assert score["EM_with_conditions"] == pytest.approx(2 / 3)
    assert score["exact_answers_and_conditions"] == 0
    assert score_answers([["yes", ["<p>A</p>"]]], [["yes", ["A"]]])["EM_with_conditions"] == 0


def test_article_only_padding_matches_original_normalization():
    assert score_answers([], [["The", []]])["EM"] == 1
    assert score_answers([], [["The", []]])["exact_answers"] == 0


@pytest.mark.parametrize("bad", [[["yes"]], [["", []]], [["yes", "A"]], [[True, []]], {}])
def test_lossy_or_invalid_answer_shapes_are_rejected(bad):
    with pytest.raises(ValueError):
        score_answers(bad, [["yes", []]])
