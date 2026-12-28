"""Enumerate distinct clause compositions before opening reference decisions."""

from __future__ import annotations

from collections import Counter
from heapq import heappop, heappush
from math import prod

from app.dsl.ast import Expr

from .fresh_score import expected_answer
from .mutations import expr_data
from .r8_clauses import Reading, compose, sentences

MAX_COMBINATIONS = 1024


def ranked_combinations(widths, limit):
    """Visit low ranked alternatives across clauses before deeper combinations."""
    initial = (0,) * len(widths)
    pending, seen = [(0, initial)], {initial}
    for _ in range(limit):
        if not pending:
            return
        rank, indices = heappop(pending)
        yield indices
        for axis, index in enumerate(indices):
            if index + 1 == widths[axis]:
                continue
            neighbor = indices[:axis] + (index + 1,) + indices[axis + 1 :]
            if neighbor not in seen:
                seen.add(neighbor)
                heappush(pending, (rank + 1, neighbor))


def bits(table):
    return "".join("1" if value else "0" for value in table)


def enumerate_family(source, captured, domain, limit=MAX_COMBINATIONS):
    inventory = sentences(source)
    keys = [key for key, row in inventory.items() if not row.structural_note]
    if set(captured) != set(keys):
        raise ValueError("frozen clause slot inventory differs from its source")
    missing = {
        key: captured[key]["status"] for key in keys if captured[key]["status"] != "interpreted"
    }
    choices = {
        key: [Reading.model_validate(reading) for reading in captured[key]["readings"]]
        for key in keys
        if key not in missing
    }
    widths = [len(choices.get(key, ())) for key in keys]
    possible = prod(widths)
    record = {
        "source_inventory": {
            key: {
                "text": row.text,
                "span": row.span.model_dump(mode="json"),
                "host_note": row.structural_note,
            }
            for key, row in inventory.items()
        },
        "missing": missing,
        "choices": {key: captured[key] for key in keys},
        "choice_order": keys,
        "possible_combinations": possible,
        "examined_combinations": 0,
        "pruned_by_budget": max(0, possible - limit),
        "invalid_combinations": {},
        "candidates": [],
        "selected": None,
    }
    if missing:
        return record
    candidates, invalid = {}, Counter()
    equivalence = None
    for indices in ranked_combinations(widths, limit):
        record["examined_combinations"] += 1
        try:
            decision, provenance = compose(
                inventory,
                {key: choices[key][index] for key, index in zip(keys, indices, strict=True)},
            )
            vector = bits(domain.table(decision))
        except ValueError as error:
            invalid[str(error)] += 1
            continue
        if vector not in candidates:
            candidates[vector] = {
                "vector": vector,
                "representative": expr_data(decision),
                "provenance": provenance,
                "interpretation_combinations": [],
            }
        elif equivalence is None:
            prior = Expr.model_validate(candidates[vector]["representative"])
            equivalence = domain.compare(prior, decision)
            if equivalence["status"] == "distinguished":
                raise ValueError("solver disagrees with the complete decision vector")
        candidates[vector]["interpretation_combinations"].append(list(indices))
    record.update(
        invalid_combinations=dict(invalid),
        candidates=list(candidates.values()),
        selected=next(iter(candidates), None),
        solver_equivalence_sample=equivalence,
    )
    return record


def consensus(vectors, size):
    return (
        tuple(column[0] if len(set(column)) == 1 else None for column in zip(*vectors, strict=True))
        if vectors
        else (None,) * size
    )


def fixed_counts(vector, truth):
    result = {"correct": 0, "wrong": 0, "unanswered": 0, "exact": False}
    for index, answer in truth.items():
        value = vector[index] if vector is not None else None
        if value is None:
            result["unanswered"] += 1
        elif (value == "1") == answer:
            result["correct"] += 1
        else:
            result["wrong"] += 1
    result["exact"] = result["correct"] == len(truth)
    return result


def narrative_prediction(vectors, mapping, domain):
    if not vectors or mapping["status"] != "accepted":
        return "unanswered"
    facts = mapping["facts"]
    compatible = [
        index
        for index, values in enumerate(domain.rows)
        if all(values[field] == value for field, value in facts.items())
    ]
    answers = {expected_answer(vector[index] == "1" for index in compatible) for vector in vectors}
    return next(iter(answers)) if len(answers) == 1 else "unanswered"


def family_results(row, prior, truth, reserved, reference, cases, mapped, domain):
    vectors = [candidate["vector"] for candidate in row["candidates"]]
    selected = row["selected"]
    oracle = max(
        vectors, key=lambda vector: fixed_counts(vector, reserved)["correct"], default=None
    )
    agreement = consensus(vectors, len(domain.rows))
    choices = {
        "whole_author": prior,
        "selected": selected,
        "oracle_fixed": oracle,
        "reviewed": reference,
    }
    fixed = {method: fixed_counts(vector, reserved) for method, vector in choices.items()}
    fixed["consensus"] = fixed_counts(agreement, reserved)
    narratives = {}
    for key, case in cases.items():
        expected = expected_answer(reserved[index] for index in case["completion_indices"])
        direct = mapped[f"direct.{key}"]
        answers = {
            method: narrative_prediction([vector] if vector else [], mapped[f"map.{key}"], domain)
            for method, vector in choices.items()
        }
        answers.update(
            consensus=narrative_prediction(vectors, mapped[f"map.{key}"], domain),
            direct=direct["verdict"] if direct["status"] == "accepted" else "unanswered",
        )
        narratives[key] = {"expected": expected, "answers": answers}
    return {
        "candidates": len(vectors),
        "exact_full_candidates": sum(vector == truth for vector in vectors),
        "exact_reserved_candidates": sum(
            fixed_counts(vector, reserved)["exact"] for vector in vectors
        ),
        "selected_equals_oracle_on_reserved_accuracy": selected is not None
        and fixed["selected"]["correct"] == fixed["oracle_fixed"]["correct"],
        "oracle_vector": oracle,
        "fixed": fixed,
        "narrative": narratives,
    }
