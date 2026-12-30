"""Route Cedar narrative requests through frozen per-profile decisions."""

from __future__ import annotations

from .fresh_score import expected_answer
from .r85_replay import route


def decide(mapping, direct, vectors, domain):
    """Use one observed fact mapping and one fallback across all formal arms."""
    fallback = direct["verdict"] if direct["status"] == "accepted" else "unanswered"
    facts = mapping["facts"] if mapping["status"] == "accepted" else None
    completions = []
    if facts is not None:
        domain.equalities(facts)
        completions = [
            index
            for index, row in enumerate(domain.rows)
            if all(row[key] == value for key, value in facts.items())
        ]
    arms = {}
    for name, vector in vectors.items():
        formal = "unanswered"
        withheld = completions
        if vector is not None:
            if len(vector) != len(domain.rows) or set(vector) - {"0", "1", "?"}:
                raise ValueError("invalid frozen decision vector")
            withheld = [index for index in completions if vector[index] == "?"]
            if completions and not withheld:
                formal = expected_answer(vector[index] == "1" for index in completions)
        arms[name] = route(formal, fallback, True) | {"formal": formal, "withheld": withheld}
    return {"direct": fallback, "completions": completions, "arms": arms}
