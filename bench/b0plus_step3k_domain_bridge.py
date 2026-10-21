#!/usr/bin/env python3
"""Step 3K: typed, annotation-dependent source-domain bridge checker.

This is a *research-only* proof checker for explicitly authored annotations.
It cannot validate the interpretation of natural-language quotations, certify
policy completeness, or release an answer. Its input is Step 3J evidence and
human-authored typed facts/rules with verifiable textual anchors.

Negation must be explicit; absent facts never imply false. Rules are Horn
implications (sufficient antecedents only), not definitions by equivalence.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError, require_hash

_ID = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
_MAX_FACTS = 10000


def _fail(msg: str) -> None:
    raise EvidenceError(msg)


def _ident(val: Any, context: str) -> str:
    if not isinstance(val, str) or not _ID.fullmatch(val):
        _fail(f"{context}: invalid identifier")
    return val


def _quote(text: Any, corpus: str, context: str) -> None:
    if not isinstance(text, str) or not text.strip() or text not in corpus:
        _fail(f"{context}: quote missing from bound text")


def load_step3j(path: Path) -> list[dict[str, Any]]:
    """Load only a unique Step 3J record, checking its internal hash."""
    if path.is_dir():
        rows = json.loads((path / "scope_obligations.json").read_text(encoding="utf-8"))
    else:
        with zipfile.ZipFile(path) as z:
            matches = [n for n in z.namelist()
                       if not n.startswith("__MACOSX/") and
                       (n == "scope_obligations.json" or n.endswith("/scope_obligations.json"))]
            if len(matches) != 1:
                _fail("expected a unique Step 3J scope_obligations.json")
            rows = json.loads(z.read(matches[0]).decode("utf-8"))
    if not isinstance(rows, list) or not rows:
        _fail("Step 3J: missing records")
    keys = []
    for row in rows:
        require_hash(row, "Step 3J record")
        if not isinstance(row.get("obligations"), list):
            _fail("Step 3J record has no obligations")
        if row.get("source_applicability_certified") is not False or row.get("release_certified") is not False:
            _fail("Step 3J input is not an unreleased audit")
        keys.append((row.get("item"), row.get("mode")))
    if len(set(keys)) != len(keys):
        _fail("duplicate item/mode Step 3J record")
    return rows


def load_dossiers(path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """Recover scenario text from the replay-bound Step 3G dossiers, if present."""
    if path.is_dir():
        target = path / "core_dossiers.json"
        if not target.exists():
            return {}
        dossiers = json.loads(target.read_text(encoding="utf-8"))
    else:
        with zipfile.ZipFile(path) as z:
            matches = [n for n in z.namelist()
                       if n == "core_dossiers.json" or n.endswith("/core_dossiers.json")]
            if len(matches) != 1:
                return {}
            dossiers = json.loads(z.read(matches[0]).decode("utf-8"))
    if not isinstance(dossiers, list):
        _fail("malformed replay dossiers")
    result = {}
    for dossier in dossiers:
        require_hash(dossier, "Step 3G dossier")
        key = (dossier.get("item"), dossier.get("mode"))
        if key in result:
            _fail("duplicate replay dossier")
        result[key] = dossier
    return result


def template(row: dict[str, Any]) -> dict[str, Any]:
    """Empty review input; never invent facts or role definitions."""
    return {
        "schema_version": "1.0", "item": row["item"], "mode": row["mode"],
        "step3j_evidence_sha256": row["evidence_sha256"],
        "semantic_review_status": "unreviewed",
        "entities": [], "predicates": [], "facts": [], "rules": [],
        "goals": [
            {"obligation_id": o["obligation_id"], "atom": None}
            for o in row["obligations"] if o["kind"] in (
                "participant_and_actor_binding", "source_defined_domain_membership")
        ],
        "limitations": "An analyst must supply and separately justify all semantic annotations; source quotes do not verify their meaning.",
    }


def _schema_fields(obj: dict[str, Any], required: set[str], context: str, *, optional: set[str] = frozenset()) -> None:
    if not isinstance(obj, dict) or not required <= obj.keys() or obj.keys() - required - optional:
        _fail(f"{context}: unexpected or missing fields")


def _atom(raw: Any, signatures: dict[str, tuple[str, ...]], entities: dict[str, str], context: str) -> tuple[str, tuple[str, ...]]:
    _schema_fields(raw, {"predicate", "args"}, context)
    pred = _ident(raw["predicate"], context)
    if pred not in signatures:
        _fail(f"{context}: undeclared predicate {pred}")
    args = raw["args"]
    if not isinstance(args, list) or len(args) != len(signatures[pred]):
        _fail(f"{context}: incorrect arity")
    for e, kind in zip(args, signatures[pred]):
        if not isinstance(e, str) or entities.get(e) != kind:
            _fail(f"{context}: undeclared or ill-typed entity")
    return pred, tuple(args)


def _literal(raw: Any, signatures: dict[str, tuple[str, ...]], entities: dict[str, str], context: str) -> tuple[tuple[str, tuple[str, ...]], bool]:
    _schema_fields(raw, {"atom", "positive"}, context)
    if type(raw["positive"]) is not bool:
        _fail(f"{context}: positive must be boolean")
    return _atom(raw["atom"], signatures, entities, context), raw["positive"]


def review_one(row: dict[str, Any], annotation: dict[str, Any], scenario_override: str | None = None) -> dict[str, Any]:
    require_hash(row, "Step 3J record")
    required = {"schema_version", "item", "mode", "step3j_evidence_sha256", "semantic_review_status",
                "entities", "predicates", "facts", "rules", "goals", "limitations"}
    _schema_fields(annotation, required, "review")
    if (annotation["schema_version"] != "1.0" or
        (annotation["item"], annotation["mode"]) != (row["item"], row["mode"]) or
        annotation["step3j_evidence_sha256"] != row["evidence_sha256"]):
        _fail("review has wrong version, item/mode, or stale Step 3J evidence hash")
    if annotation["semantic_review_status"] not in ("unreviewed", "analyst_annotated"):
        _fail("invalid semantic review status")
    if not all(isinstance(annotation[k], list) for k in ("entities", "predicates", "facts", "rules", "goals")):
        _fail("review collections must be lists")
    if not isinstance(annotation["limitations"], str):
        _fail("limitations must be text")

    # Step 3J includes the question/scenario verbatim in the actor obligation.
    obligations = {o["obligation_id"]: o for o in row["obligations"]}
    scenario_texts = {o["source"]["scenario_text"] for o in row["obligations"]
                      if isinstance(o.get("source", {}).get("scenario_text"), str)}
    if len(scenario_texts) > 1 or (scenario_override is not None and
                                   scenario_texts and scenario_override not in scenario_texts):
        _fail("inconsistent bound scenario text")
    scenario_text = (scenario_override if scenario_override is not None else
                     scenario_texts.pop() if scenario_texts else None)
    if scenario_text is None and (annotation["entities"] or annotation["facts"]):
        _fail("no replay-bound scenario text available for annotated entities or facts")
    scenario_text = scenario_text or ""
    fragments = {o["source"]["fragment_id"]: o["source"]["quote"]
                 for o in row["obligations"]
                 if o["kind"] == "unsupported_fragment_relevance"}
    core_quotes = {o["source"]["rule_id"]: o["source"]["quote"]
                   for o in row["obligations"]
                   if o["kind"] == "core_source_scope_completeness"}

    entity_types: dict[str, str] = {}
    for obj in annotation["entities"]:
        _schema_fields(obj, {"id", "kind", "scenario_quote"}, "entity")
        entity, kind = _ident(obj["id"], "entity"), _ident(obj["kind"], "entity kind")
        _quote(obj["scenario_quote"], scenario_text, "entity")
        if entity in entity_types:
            _fail("duplicate entity")
        entity_types[entity] = kind
    signatures: dict[str, tuple[str, ...]] = {}
    for obj in annotation["predicates"]:
        _schema_fields(obj, {"name", "arg_kinds"}, "predicate")
        name = _ident(obj["name"], "predicate")
        args = obj["arg_kinds"]
        if name in signatures or not isinstance(args, list) or not 1 <= len(args) <= 3:
            _fail("duplicate predicate or unsupported arity")
        signatures[name] = tuple(_ident(t, "predicate kind") for t in args)

    # Literal evidence is *explicit*, never filled by substring heuristics.
    known: dict[tuple[tuple[str, tuple[str, ...]], bool], list[str]] = defaultdict(list)
    for i, fact in enumerate(annotation["facts"]):
        _schema_fields(fact, {"literal", "scenario_quote"}, "fact")
        _quote(fact["scenario_quote"], scenario_text, "fact")
        lit = _literal(fact["literal"], signatures, entity_types, "fact")
        known[lit].append(f"scenario_fact_{i}")

    rules = []
    for i, rule in enumerate(annotation["rules"]):
        _schema_fields(rule, {"source_quote", "if_all", "then"}, "rule",
                       optional={"source_fragment_id", "source_rule_id"})
        by_fragment = "source_fragment_id" in rule
        by_core = "source_rule_id" in rule
        if by_fragment == by_core:
            _fail("rule must use exactly one source fragment or bound core rule")
        if by_fragment:
            frag = rule["source_fragment_id"]
            if frag not in fragments:
                _fail("rule must use a Step 3J overlapping source fragment")
            anchor = fragments[frag]
        else:
            rid = rule["source_rule_id"]
            if rid not in core_quotes:
                _fail("rule must use a Step 3J replay-bound core rule")
            anchor = core_quotes[rid]
        _quote(rule["source_quote"], anchor, "rule source")
        conds = rule["if_all"]
        if not isinstance(conds, list) or not conds:
            _fail("source role implication needs explicit antecedents; unconditional role assertions forbidden")
        pre = [_literal(c, signatures, entity_types, "rule condition") for c in conds]
        head = _literal(rule["then"], signatures, entity_types, "rule head")
        rules.append((f"source_rule_{i}", pre, head))

    # Monotone forward closure, preserving explicit negative facts.
    for _ in range(_MAX_FACTS):
        changed = False
        for name, pre, head in rules:
            if all(p in known for p in pre) and head not in known:
                # Retain transitive provenance so a source-clause anchor is
                # not lost when a typed role proof has multiple Horn steps.
                provenance = [name]
                for premise in pre:
                    provenance.extend(known[premise])
                known[head] = list(dict.fromkeys(provenance))
                changed = True
        if not changed:
            break
    else:
        _fail("domain inference exceeded safety bound")

    if len(known) > _MAX_FACTS:
        _fail("too many inferred facts")
    goal_ids = [g.get("obligation_id") for g in annotation["goals"] if isinstance(g, dict)]
    if len(set(goal_ids)) != len(goal_ids):
        _fail("duplicate goal obligation")
    permitted_goals = {oid for oid, o in obligations.items() if o["kind"] in
                       ("participant_and_actor_binding", "source_defined_domain_membership")}
    if set(goal_ids) != permitted_goals:
        _fail("goals must enumerate every source-domain or actor-binding obligation")
    outcomes = []
    for goal in annotation["goals"]:
        _schema_fields(goal, {"obligation_id", "atom"}, "goal")
        oid = goal["obligation_id"]
        if oid not in permitted_goals:
            _fail("invalid goal obligation")
        if goal["atom"] is None:
            status, positive_path, negative_path = "not_annotated", [], []
        else:
            a = _atom(goal["atom"], signatures, entity_types, "goal")
            positive_path, negative_path = known.get((a, True), []), known.get((a, False), [])
            status = ("conflict" if positive_path and negative_path else
                      "annotated_positive" if positive_path else
                      "annotated_negative" if negative_path else "missing_prerequisite")
        missing = []
        if goal["atom"] is not None:
            for rule_name, premises, head in rules:
                if head[0] == a:
                    absent = [
                        {"predicate": lit[0][0], "args": list(lit[0][1]), "positive": lit[1]}
                        for lit in premises if lit not in known
                    ]
                    if absent:
                        missing.append({"rule": rule_name, "head_positive": head[1],
                                        "missing_premises": absent})
        outcomes.append({"obligation_id": oid, "status": status,
                         "positive_evidence": positive_path, "negative_evidence": negative_path,
                         "candidate_missing_premises": missing})
    result = {
        "schema_version": "1.0", "item": row["item"], "mode": row["mode"],
        "step3j_evidence_sha256": row["evidence_sha256"],
        "annotation_sha256": canonical_sha(annotation),
        "goals": outcomes,
        "unresolved_source_obligations": len(row["obligations"]),
        "semantic_review_status": annotation["semantic_review_status"],
        "source_applicability_certified": False, "release_certified": False,
        "limitations": "Forward chaining verifies the typed *annotated* rules, not natural-language semantic fidelity or omitted rule completeness. No release allowed.",
    }
    result["evidence_sha256"] = canonical_sha(result)
    return result


def run(evidence: Path, dest: Path, reviews: Path | None = None) -> list[dict[str, Any]]:
    rows = load_step3j(evidence)
    dossiers = load_dossiers(evidence)
    dest = dest.resolve()
    if dest == evidence.resolve() or (evidence.is_dir() and evidence.resolve() in dest.parents):
        _fail("output cannot overwrite evidence")
    dest.mkdir(parents=True, exist_ok=True)
    template_dir = dest / "review_templates"
    template_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for row in rows:
        fn = f"{row['item']}__{row['mode']}.json"
        doc = template(row)
        (template_dir / fn).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if reviews and (reviews / fn).exists():
            ann = json.loads((reviews / fn).read_text(encoding="utf-8"))
        else:
            ann = doc
        dossier = dossiers.get((row["item"], row["mode"]))
        if dossier and row.get("dossier_sha256") != dossier["evidence_sha256"]:
            _fail("Step 3J record does not match replay-bound dossier")
        results.append(review_one(row, ann, dossier.get("scenario_text") if dossier else None))
    (dest / "domain_bridge_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with (dest / "domain_bridge_frontier.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["item", "mode", "bridge_goals", "positive", "negative", "conflict", "unknown", "release_certified"])
        writer.writeheader()
        for r in results:
            counts = {s: sum(g["status"] == s for g in r["goals"]) for s in
                      ("annotated_positive", "annotated_negative", "conflict", "missing_prerequisite", "not_annotated")}
            writer.writerow({"item": r["item"], "mode": r["mode"], "bridge_goals": len(r["goals"]),
                             "positive": counts["annotated_positive"], "negative": counts["annotated_negative"],
                             "conflict": counts["conflict"], "unknown": counts["missing_prerequisite"] + counts["not_annotated"],
                             "release_certified": False})
    lines = ["# Step 3K — Typed source-domain bridge (research only)", "",
             "All outputs require separately reviewed semantic annotations. Quotes authenticate text presence, not interpretation.",
             "No releases or source-applicability certificates are produced.", "",
             "| Item | Mode | Positive | Negative | Conflict | Unknown |", "|---|---|---:|---:|---:|---:|"]
    for r in results:
        gs = [g["status"] for g in r["goals"]]
        lines.append(f"| {r['item']} | {r['mode']} | {gs.count('annotated_positive')} | {gs.count('annotated_negative')} | {gs.count('conflict')} | {gs.count('not_annotated')+gs.count('missing_prerequisite')} |")
    (dest / "domain_bridge_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True, help="Step 3J results ZIP or step3j output directory")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reviews", type=Path, help="optional human-authored Step 3K reviewed annotations folder")
    args = parser.parse_args()
    results = run(args.evidence, args.output, args.reviews)
    print(f"Step 3K: {len(results)} bound reports; "
          f"{sum(len(r['goals']) for r in results)} typed role/domain goals; "
          "0 releases; original inputs unchanged")


if __name__ == "__main__":
    main()
