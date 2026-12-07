"""Build and score a source-only interpretation benchmark on controlled policies."""

import argparse
from collections import Counter
from itertools import product
from pathlib import Path
from typing import Literal

from pydantic import Field

from bench.answer_specific_policy_qa_v1 import _strict
from bench.portfolio_runtime import Strict
from bench.roadmap_full_inputs import canonical, digest, read, seal

PROTOCOL = "policyproof-interpretation-controls-v1"
KEYED_PROTOCOL = "policyproof-interpretation-controls-v2"
PROMPT = """Interpret the original question and its sources. Report the target from
target_vocabulary and whether the original question negates that target. For every
fact in fact_vocabulary report true, false, or unknown, with an exact scenario quote
for true or false and null for unknown. A fact can be derived from reported numbers
or dates. Unreported facts are unknown. Identify each policy rule relevant to the
target by its source ID. For each rule give the result it supports for the underlying
target and its prerequisites as a disjunction of conjunctions. Each inner list is
a set of conditions that must all hold on one route. A term is a fact ID or !fact_id
for its negation. Use [[]] when a rule is unconditional. A failed sufficient route
does not establish the opposite unless the policy states an applicable negative
rule. Keep local routes, overall availability and individual eligibility separate.
Return only the schema object. The executor derives the original question's answer."""
KEYED_PROMPT = PROMPT.replace(
    "Report the target from\ntarget_vocabulary and whether the original question negates that target.",
    "Set target_id to exactly one object key in target_vocabulary. The descriptions are\n"
    "for interpreting the question. The target_id must be the key shown in the schema's\n"
    "enum. Set negated according to whether the original question negates that target.",
    1,
)


class ObservedFact(Strict):
    value: Literal["true", "false", "unknown"]
    quote: str | None


class Rule(Strict):
    source: str
    result: Literal["yes", "no"]
    when: list[list[str]] = Field(min_length=1, max_length=8)


class Interpretation(Strict):
    target: str
    negated: bool
    facts: dict[str, ObservedFact]
    rules: list[Rule] = Field(max_length=12)


def _matches(conditions, world):
    return any(all(world[term.removeprefix("!")] != term.startswith("!") for term in clause)
               for clause in conditions)


def _worlds(variables):
    return (dict(zip(variables, values, strict=True))
            for values in product((False, True), repeat=len(variables)))


def _apply(rules, world, negated):
    support = {rule["result"] for rule in rules if _matches(rule["when"], world)}
    if len(support) != 1:
        return "conflict" if support else "unresolved"
    answer, = support
    if negated:
        return {"yes": "no", "no": "yes"}[answer]
    return answer


def execute(facts, rules, negated):
    """Enumerate small fact completions without treating unknown as false."""
    return evaluate_completions(facts, lambda world: _apply(rules, world, negated))


def evaluate_completions(facts, evaluate):
    """Evaluate materiality from a caller's interpretation of complete worlds."""
    unknown = [name for name, value in facts.items() if value == "unknown"]
    known = {name: value == "true" for name, value in facts.items() if name not in unknown}
    result = {tuple(world.values()): evaluate(known | world)
              for world in _worlds(unknown)}
    possibilities = set(result.values())
    material = []
    for i, name in enumerate(unknown):
        if any(result[key] != result[key[:i] + (not key[i],) + key[i + 1:]] for key in result):
            material.append(name)
    answer = next(iter(possibilities)) if len(possibilities) == 1 else "unresolved"
    return {"answer": answer if answer in {"yes", "no"} else "abstain",
            "status": "conflict" if "conflict" in possibilities else answer,
            "material_unknowns": sorted(material), "possible_outcomes": sorted(possibilities)}


def request(public, *, protocol=PROTOCOL):
    schema = Interpretation.model_json_schema()
    if protocol == PROTOCOL:
        instruction = PROMPT
    elif protocol == KEYED_PROTOCOL:
        instruction = KEYED_PROMPT
        fields = schema["properties"]
        del fields["target"]
        fields["target_id"] = {"type": "string", "enum": sorted(public["target_vocabulary"])}
        schema["required"] = ["target_id" if field == "target" else field for field in schema["required"]]
    else:
        raise ValueError(f"unknown interpretation protocol: {protocol}")
    return {"instruction": instruction, "schema": schema, "inputs": public}


def _validated(public, raw, *, protocol=PROTOCOL):
    if protocol == KEYED_PROTOCOL:
        if not isinstance(raw, dict) or "target_id" not in raw or "target" in raw:
            raise ValueError("the keyed protocol requires target_id")
        raw = {k: v for k, v in raw.items() if k != "target_id"} | {"target": raw["target_id"]}
    data = Interpretation.model_validate(raw)
    facts, clauses = set(public["fact_vocabulary"]), {row["id"] for row in public["policy"]}
    if data.target not in public["target_vocabulary"] or data.facts.keys() != facts:
        raise ValueError("unrecognized target or incomplete fact vocabulary")
    if len({row.source for row in data.rules}) != len(data.rules):
        raise ValueError("duplicate policy source")
    for fact in data.facts.values():
        if fact.value == "unknown":
            if fact.quote is not None:
                raise ValueError("an unknown fact has no scenario citation")
        elif not fact.quote or not fact.quote.strip() or fact.quote not in public["scenario"]:
            raise ValueError("a reported fact needs an exact scenario citation")
    for rule in data.rules:
        if rule.source not in clauses or any(
            term.removeprefix("!") not in facts for branch in rule.when for term in branch
        ):
            raise ValueError("unknown rule source or condition")
    return data.model_dump()


def _rule_signatures(rules, variables):
    worlds = list(_worlds(variables))
    return {rule["source"]: (rule["result"], tuple(_matches(rule["when"], w) for w in worlds))
            for rule in rules}


def score(public, evaluator, replies, *, protocol=PROTOCOL):
    """Score interpretation dimensions separately from the derived answer."""
    if protocol not in {PROTOCOL, KEYED_PROTOCOL}:
        raise ValueError(f"unknown interpretation protocol: {protocol}")
    if public.keys() != evaluator["cases"].keys():
        raise ValueError("public and evaluator enrollments differ")
    extra = set(replies) - public.keys()
    if extra:
        raise ValueError("reply contains unenrolled case IDs")
    rows, totals = {}, Counter(enrolled=len(public))
    for cid, packet in public.items():
        expected = evaluator["cases"][cid]
        if cid not in replies:
            rows[cid] = {"status": "missing"}
            totals["missing"] += 1
            continue
        try:
            prediction = _validated(packet, replies[cid], protocol=protocol)
        except ValueError:
            rows[cid] = {"status": "invalid"}
            totals["invalid"] += 1
            continue
        totals["valid"] += 1
        values = {name: fact["value"] for name, fact in prediction["facts"].items()}
        derived = execute(values, prediction["rules"], prediction["negated"])
        variables = sorted(values)
        checks = {
            "target": prediction["target"] == expected["target"],
            "polarity": prediction["negated"] == expected["negated"],
            "facts": values == expected["facts"],
            "fact_grounding": values == expected["facts"] and all(
                all(term in (prediction["facts"][name]["quote"] or "") for term in terms)
                for name, terms in expected["fact_quote_anchors"].items()
            ),
            "rules_and_conditions": _rule_signatures(prediction["rules"], variables)
                == _rule_signatures(expected["rules"], variables),
            "material_unknowns": derived["material_unknowns"] == expected["derived"]["material_unknowns"],
            "answer": derived["answer"] == expected["derived"]["answer"],
        }
        rows[cid] = {"status": "valid", "checks": checks, "derived": derived}
        for key, ok in checks.items():
            totals[key + "_correct"] += ok
        totals["jointly_correct"] += all(checks.values())
        totals["derived_conflicts"] += derived["status"] == "conflict"
    paired = []
    for pair in evaluator["counterfactuals"]:
        a, b = (rows[cid] for cid in pair["cases"])
        handled = a["status"] == b["status"] == "valid"
        predicted_change = a["derived"]["answer"] != b["derived"]["answer"] if handled else None
        paired.append(pair | {"both_answers_correct": handled and a["checks"]["answer"] and b["checks"]["answer"],
                              "answer_change_correct": handled and predicted_change == pair["answer_changes"]})
    return {"totals": totals, "cases": rows, "pairs": paired, "paired_enrollment": len(paired),
            "pairs_with_both_answers_correct": sum(p["both_answers_correct"] for p in paired),
            "pairs_with_correct_change": sum(p["answer_change_correct"] for p in paired)}


def build(out, *, protocol=KEYED_PROTOCOL, scope_holdout=False):
    from bench.portfolio_interpretation_cases import cases

    track = "authored_controlled_policies"
    if scope_holdout:
        from bench.portfolio_interpretation_scope_controls import cases as scope_cases

        if protocol != KEYED_PROTOCOL:
            raise ValueError("the scope holdout uses the frozen keyed protocol")
        development, dev_key = cases()
        public, evaluator = scope_cases()
        dev_policies = {digest(canonical(packet["policy"])) for packet in development.values()}
        holdout_policies = {digest(canonical(packet["policy"])) for packet in public.values()}
        dev_families = {row["family"] for row in dev_key["cases"].values()}
        holdout_families = {row["family"] for row in evaluator["cases"].values()}
        if development.keys() & public.keys() or dev_policies & holdout_policies or dev_families & holdout_families:
            raise ValueError("the scope holdout overlaps the exposed controls")
        track = "authored_scope_holdout"
    else:
        public, evaluator = cases()
    requests = {cid: request(packet, protocol=protocol) for cid, packet in public.items()}
    seal(out / "requests.json", requests)
    seal(out / "evaluator" / "expected.json", evaluator)
    manifest = {"protocol": protocol, "track": track, "enrolled": len(public),
                "pairs": len(evaluator["counterfactuals"]),
                "request_sha256": digest(canonical(requests)), "evaluator_sha256": digest(canonical(evaluator))}
    seal(out / "manifest.json", manifest)
    return manifest


def export_supervision(corpus, out):
    """Export published answer-and-condition branches from the train split only."""
    from bench.conditionalqa_contract import project

    files = {name: corpus / (name + ".json") for name in ("train", "dev", "test_no_answer", "documents")}
    train, dev, test, documents = (read(path) for path in files.values())
    projection = project(train)
    expected = projection["evaluation"]
    docs = {item["url"]: item for item in documents}
    if len(docs) != len(documents):
        raise ValueError("duplicate document URL")
    held_out_urls = {row["url"] for row in (*dev, *test)}
    held_out_ids = {row["id"] for row in (*dev, *test)}
    held_out_texts = {digest(canonical(docs[url]["contents"])) for url in held_out_urls}
    kept, selected_documents, excluded = [], {}, []
    for row in projection["public"]:
        label = expected[row["id"]]
        if not any(conditions for _, conditions in label["answers"]):
            continue
        url = row["url"]
        source = docs[url]
        sha = digest(canonical(source["contents"]))
        if row["id"] in held_out_ids or url in held_out_urls or sha in held_out_texts:
            excluded.append(row["id"])
            continue
        kept.append(row | {"annotation": label, "document_sha256": sha})
        selected_documents[url] = source
    seal(out / "train-conditioned.json", kept)
    seal(out / "train-documents.json", selected_documents)
    manifest = {"track": "published_train_answer_and_conditions", "questions": len(kept),
                "document_urls": len(selected_documents), "exclusions": excluded,
                "split_guard": "Exact ID, URL and document-content matching. This is a training artifact.",
                "source_sha256": {path.name: digest(path.read_bytes()) for path in files.values()}}
    seal(out / "manifest.json", manifest)
    return manifest
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "score", "export-supervision"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--replies", type=Path)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--protocol", choices=(PROTOCOL, KEYED_PROTOCOL), default=KEYED_PROTOCOL)
    parser.add_argument("--scope-holdout", action="store_true")
    args = parser.parse_args()
    if args.action == "build":
        print(canonical(build(args.out, protocol=args.protocol, scope_holdout=args.scope_holdout)).decode())
        return
    if args.action == "export-supervision":
        if args.corpus is None:
            parser.error("--corpus is required for export-supervision")
        print(canonical(export_supervision(args.corpus, args.out)).decode())
        return
    if args.replies is None:
        parser.error("--replies is required for score")
    requests, ev, manifest = (read(args.out / file) for file in
                              ("requests.json", "evaluator/expected.json", "manifest.json"))
    if (digest(canonical(requests)) != manifest["request_sha256"]
            or digest(canonical(ev)) != manifest["evaluator_sha256"]):
        raise ValueError("frozen benchmark artifacts changed")
    result = score({cid: req["inputs"] for cid, req in requests.items()}, ev,
                   _strict(args.replies.read_bytes()), protocol=manifest["protocol"])
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
