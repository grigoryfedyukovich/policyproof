"""ConditionalQA-compatible text metrics, separate from logical correctness.

Metric contract: haitian-sun/ConditionalQA/evaluate.py (BSD-2-Clause; see
licenses/ConditionalQA.txt). Matching uses polynomial assignment rather than
enumerating prediction permutations. Conditions are EXACT source-unit strings.
"""
from __future__ import annotations

import math
import re
import string
from collections import Counter

METRICS = ("EM", "EM_with_conditions", "F1", "F1_with_conditions")


def normalize_answer(text):
    lower = text.lower().translate(str.maketrans("", "", string.punctuation))
    return " ".join(re.sub(r"\b(a|an|the)\b", " ", lower).split())


def condition_f1(predicted, reference):
    p, g = set(predicted), set(reference)
    if not g:
        return float(not p)
    return 2 * len(p & g) / (len(p) + len(g))


def _pair(prediction, reference):
    p, g = normalize_answer(prediction[0]), normalize_answer(reference[0])
    em = float(p == g)
    pt, gt = p.split(), g.split()
    overlap = sum((Counter(pt) & Counter(gt)).values())
    f1 = (2 * overlap / (len(pt) + len(gt))) if pt and gt else float(pt == gt)
    cf1 = condition_f1(prediction[1], reference[1])
    return em, em * cf1, f1, f1 * cf1


def _best_assignment(matrix):
    """Maximum sum for distinct columns, one per row (rectangular Hungarian)."""
    n = len(matrix)
    if not n:
        return 0.0
    m = len(matrix[0])
    if m < n or any(len(row) != m for row in matrix):
        raise ValueError("assignment needs rectangular rows <= columns")
    u, v = [0.0] * (n + 1), [0.0] * (m + 1)
    matched, previous = [0] * (m + 1), [0] * (m + 1)
    for row in range(1, n + 1):
        matched[0] = row
        column = 0
        distance, used = [math.inf] * (m + 1), [False] * (m + 1)
        while True:
            used[column] = True
            current = matched[column]
            delta, next_column = math.inf, 0
            for j in range(1, m + 1):
                if used[j]:
                    continue
                reduced = -matrix[current - 1][j - 1] - u[current] - v[j]
                if reduced < distance[j]:
                    distance[j], previous[j] = reduced, column
                if distance[j] < delta:
                    delta, next_column = distance[j], j
            for j in range(m + 1):
                if used[j]:
                    u[matched[j]] += delta
                    v[j] -= delta
                else:
                    distance[j] -= delta
            column = next_column
            if matched[column] == 0:
                break
        while column:
            parent = previous[column]
            matched[column] = matched[parent]
            column = parent
    return sum(matrix[matched[j] - 1][j - 1] for j in range(1, m + 1) if matched[j])


def validate_answers(answers):
    if not isinstance(answers, list) or len(answers) > 256:
        raise ValueError("answer branches must be a list of at most 256 entries")
    for branch in answers:
        if (not isinstance(branch, (list, tuple)) or len(branch) != 2
                or not isinstance(branch[0], str) or not branch[0].strip()
                or not isinstance(branch[1], (list, tuple))
                or any(not isinstance(c, str) or not c.strip() for c in branch[1])):
            raise ValueError("each branch needs nonempty answer text and a list of exact condition strings")


def score_answers(prediction, reference):
    validate_answers(prediction)
    validate_answers(reference)
    if not reference:
        scores = [float(not prediction)] * 4
    else:
        # Official padding has real lexical behavior for article-only answers.
        # Do not replace dummy pairs with unconditional zero weights.
        padded = [*prediction, *(("", []) for _ in range(max(0, len(reference) - len(prediction))))]
        pairs = [[_pair(p, g) for p in padded] for g in reference]
        discount = math.exp(1 - len(padded) / len(reference))
        scores = [_best_assignment([[cell[k] for cell in row] for row in pairs])
                  / len(reference) * discount for k in range(4)]
    def branches(items):
        return Counter((normalize_answer(a), tuple(sorted(set(cs)))) for a, cs in items)
    return {**dict(zip(METRICS, scores, strict=True)),
            "exact_answers_and_conditions": float(branches(prediction) == branches(reference)),
            "exact_answers": float(Counter(normalize_answer(a) for a, _ in prediction)
                                   == Counter(normalize_answer(a) for a, _ in reference))}
