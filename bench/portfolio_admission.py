"""Source-bound admission on a reviewer's localized Boolean rule.

The reviewer binds the candidate and policy language to the original question,
chooses the implication direction, and interprets the quoted fact evidence.
The verifier checks citation provenance and consequences of that encoding.
Independent adjudication of the question uses a separate candidate-blind stage.
"""

from collections.abc import Mapping
from itertools import product
from typing import Any

_MAX_FACTS = 8
_ATOMS = frozenset("abcdefgh")
_BINARY = ("yes", "no")

ADMISSION_PROMPT = """Independently check whether each proposed binary answer is supported by
this case's frozen sources for the unchanged question. The candidate is untrusted and
supplies an answer, optional stated proposition, and proposed grounds. Check the source
text yourself. A single supported route can justify YES. NO requires a failed necessary
condition, an applicable prohibition, or exhaustion of all permitted routes. An unmet
sufficient route or an unreported condition cannot alone justify NO.

For each case return exactly {"target":"exact"|"different"|"unclear",
"proposition":"short statement of the candidate's commitment", "rationale":"one short
sentence on fit and the decisive dependency", "rule":null|<rule>, "facts":{...}}.
Use exact only when the commitment answers the original subject, time, modality,
quantification, and procedure. Use different for a scope or proposition substitution,
and unclear when the commitment cannot be established. For different or unclear, set
rule to null and facts to {}. Also use null and {} if no source-supported Boolean rule
can be bound to the original proposition.

A rule is {"direction":"sufficient"|"necessary"|"exhaustive","formula":[["a","!b"],["c"]],
"evidence":[{"source":"exact source ID","quote":"exact verbatim substring"}]}.
The example formula means (a AND NOT b) OR c. Give at most 8 nonempty clauses. Use
sufficient if the formula implies YES, necessary if YES implies the formula, and
exhaustive only if the source warrants both directions for the entire proposition.
For a prohibition, use the absence of that applicable prohibition as a necessary
condition. Cite 1 to 4 policy passages using the case's policy ID or a supplemental
candidate_id; cite the language on which the direction and scope depend. Preserve all
relevant qualifiers, alternative routes, limitations, and exceptions. Do not encode
the desired answer as a fact or use tautologies, contradictions, or default assumptions.

Each atom is a short source-level condition. Define only used atoms, with IDs a through
h, using arrays like {"a":["reported age is at least 18","true",{"source":"S",
"quote":"I am 21 years old"}],"b":["filed on time","unknown",null]}. Use true or false
only when an exact quote warrants the factual assignment. S is the scenario and Q is
the question; quote Q as factual evidence only for a fact explicitly reported there.
Policy and supplemental passages can support facts they establish for the case, but a
condition in a rule alone establishes neither that the case meets it nor that it fails.
Use unknown and null for a missing or unresolved fact. Copy citations verbatim. Hold
by reporting the unknown facts and the strongest applicable direction, even where its
logical consequence cannot settle the candidate's answer."""


def _string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def project_candidate(result: Mapping[str, Any]) -> dict[str, Any]:
    """Project only polarity, stated proposition, and proposed grounds."""
    answer = result.get("answer")
    if answer not in _BINARY:
        raise ValueError("candidate admission requires a binary answer")
    evidence = result.get("evidence")
    citation = None
    if isinstance(evidence, Mapping) and all(
        _string(evidence.get(key)) for key in ("source", "quote")
    ):
        citation = {key: evidence[key] for key in ("source", "quote")}
    decisive = []
    for ground in result.get("decisive_grounds", [])[:6]:
        exact = [
            {"source": item["source"], "quote": item["quote"][:400]}
            for item in ground["evidence"][:4]
        ]
        decisive.append({"claim": ground["claim"][:400], "evidence": exact})
    return {
        "answer": answer,
        "proposition": result["proposition"] if _string(result.get("proposition")) else None,
        "grounds": {
            "rationale": result["rationale"] if _string(result.get("rationale")) else None,
            "evidence": citation,
            **({"decisive": decisive} if decisive else {}),
        },
    }


def _cites(citation: Any, sources: Mapping[str, str]) -> bool:
    if not isinstance(citation, dict) or set(citation) != {"source", "quote"}:
        return False
    source, quote = citation["source"], citation["quote"]
    return _string(source) and source in sources and _string(quote) and quote in sources[source]


def _formula(value: Any, facts: set[str]) -> list[frozenset[str]] | None:
    if not isinstance(value, list) or not 1 <= len(value) <= _MAX_FACTS:
        return None
    clauses: list[frozenset[str]] = []
    used: set[str] = set()
    for clause in value:
        if not isinstance(clause, list) or not 1 <= len(clause) <= _MAX_FACTS:
            return None
        atoms: set[str] = set()
        for literal in clause:
            if not isinstance(literal, str):
                return None
            atom = literal.removeprefix("!")
            if atom not in facts or atom in atoms:
                return None
            atoms.add(atom)
        parsed = frozenset(clause)
        if parsed in clauses:
            return None
        clauses.append(parsed)
        used.update(atoms)
    return clauses if used == facts else None


def _completions(
    formula: list[frozenset[str]], facts: Mapping[str, str]
) -> tuple[list[str], dict[tuple[bool, ...], bool]]:
    known = {atom: status == "true" for atom, status in facts.items() if status != "unknown"}
    unknown = sorted(set(facts) - known.keys())
    outcomes = {}
    for completion in product((False, True), repeat=len(unknown)):
        bindings = known | dict(zip(unknown, completion, strict=True))
        outcomes[completion] = any(
            all(
                bindings[literal.removeprefix("!")] != literal.startswith("!") for literal in clause
            )
            for clause in formula
        )
    return unknown, outcomes


def _materiality(
    unknown: list[str], outcomes: Mapping[tuple[bool, ...], bool]
) -> dict[str, Any] | None:
    for index, atom in enumerate(unknown):
        for completion, outcome in outcomes.items():
            opposite = (*completion[:index], not completion[index], *completion[index + 1 :])
            if outcome and not outcomes[opposite]:
                return {
                    "varied_atom": atom,
                    "yes": dict(zip(unknown, completion, strict=True)),
                    "no": dict(zip(unknown, opposite, strict=True)),
                }
    return None


def validate_admission(item: Mapping[str, Any], row: Any, policy: str) -> dict[str, Any] | None:
    """Verify one reviewer row, returning its computed disposition or invalidity."""
    from bench.roadmap_full_inputs import policy_id

    if not isinstance(row, dict) or set(row) != {
        "target",
        "proposition",
        "rationale",
        "rule",
        "facts",
    }:
        return None
    target, rule, facts = row["target"], row["rule"], row["facts"]
    if (
        target not in ("exact", "different", "unclear")
        or not _string(row["proposition"])
        or not _string(row["rationale"])
        or not isinstance(facts, dict)
        or not facts.keys() <= _ATOMS
    ):
        return None
    candidate = project_candidate(item["candidate"])
    result = {
        **row,
        "candidate_answer": candidate["answer"],
        "possible": list(_BINARY),
        "materiality": None,
    }
    if rule is None or target != "exact":
        if rule is not None or facts:
            return None
        if target == "different":
            return {**result, "decision": "reject", "reason": "different_target"}
        return {
            **result,
            "decision": "hold",
            "reason": "unclear_target" if target == "unclear" else "missing_rule",
        }

    if not isinstance(rule, dict) or set(rule) != {"direction", "formula", "evidence"}:
        return None
    direction, evidence = rule["direction"], rule["evidence"]
    if direction not in ("sufficient", "necessary", "exhaustive") or not isinstance(evidence, list):
        return None
    formula = _formula(rule["formula"], set(facts))
    if formula is None or not 1 <= len(evidence) <= 4:
        return None
    sources = {
        candidate["candidate_id"]: candidate["text"] for candidate in item.get("evidence", [])
    }
    sources[policy_id(policy)] = policy
    if not all(_cites(citation, sources) for citation in evidence):
        return None
    sources.update(S=item["scenario"], Q=item["question"])
    statuses: dict[str, str] = {}
    conditions: set[str] = set()
    for atom, fact in facts.items():
        if not isinstance(fact, list) or len(fact) != 3:
            return None
        condition, status, citation = fact
        if not _string(condition) or status not in ("true", "false", "unknown"):
            return None
        normalized = " ".join(condition.casefold().split())
        if normalized in conditions or (status == "unknown" and citation is not None):
            return None
        if status != "unknown" and not _cites(citation, sources):
            return None
        statuses[atom] = status
        conditions.add(normalized)

    _, unconstrained = _completions(formula, dict.fromkeys(statuses, "unknown"))
    if len(set(unconstrained.values())) < 2:
        return None
    unknown, outcomes = _completions(formula, statuses)
    values = set(outcomes.values())
    if values == {True} and direction in ("sufficient", "exhaustive"):
        implied = "yes"
    elif values == {False} and direction in ("necessary", "exhaustive"):
        implied = "no"
    else:
        witness = _materiality(unknown, outcomes) if direction == "exhaustive" else None
        return {
            **result,
            "decision": "hold",
            "reason": "material_unknown" if witness else "unsettled_implication",
            "materiality": witness,
        }
    admit = candidate["answer"] == implied
    return {
        **result,
        "decision": "admit" if admit else "reject",
        "reason": "implied" if admit else "opposite_implied",
        "possible": [implied],
    }
