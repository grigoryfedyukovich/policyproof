#!/usr/bin/env python3
"""Step 3M: staged, evidence-bound source/grounding reviews for Step 3L.

Research-only annotation preparation. No LLM calls, automatic semantic
interpretation, new CAR refinements, source certificates, or answer releases.
Source and scenario reviewers explicitly supply interpretations; Step 3L
checks only well-typed, source-anchored consequences of those annotations.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError, require_hash
from bench.b0plus_step3k_domain_bridge import load_dossiers, load_step3j, template
from bench.b0plus_step3l_role_scope import audit_one, run as run_step3l

SCHEMA = "1.0"
ROLE_KINDS = {"source_defined_domain_membership", "participant_and_actor_binding"}
SOURCE_FIELDS = {"schema_version", "item", "mode", "step3j_evidence_sha256",
                 "semantic_review_status", "entities", "predicates", "rules",
                 "goals", "limitations"}
SCENARIO_FIELDS = {"schema_version", "item", "mode", "step3j_evidence_sha256",
                   "source_review_sha256", "scenario_review_status", "facts", "limitations"}


def fail(message: str) -> None:
    raise EvidenceError(message)


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"invalid or missing JSON at {path}: {exc}")


def write_new(path: Path, content: str) -> None:
    if path.exists():
        fail(f"refusing to overwrite {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def to_json(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def rows_and_dossiers(evidence: Path) -> tuple[list[dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    rows = load_step3j(evidence)
    dossiers = load_dossiers(evidence)
    for row in rows:
        dossier = dossiers.get((row["item"], row["mode"]))
        if dossier is not None and dossier.get("evidence_sha256") != row.get("dossier_sha256"):
            fail("Step 3J input is not bound to replay dossier")
    return rows, dossiers


def check_locations(evidence: Path, root: Path) -> None:
    a, b = evidence.resolve(), root.resolve()
    if b == a or (evidence.is_dir() and (b in a.parents or a in b.parents)):
        fail("annotation directory and evidence must be separate")


def row_name(row: dict[str, Any]) -> str:
    item, mode = row.get("item"), row.get("mode")
    if (not isinstance(item, str) or not item or "/" in item or "\\" in item or
        item in (".", "..") or not isinstance(mode, str) or not mode or
        "/" in mode or "\\" in mode or mode in (".", "..")):
        fail("unsafe item or mode name")
    return f"{item}__{mode}"


def matching_review(row: dict[str, Any], raw: Any, fields: set[str], label: str) -> None:
    require_hash(row, "Step 3J evidence")
    if not isinstance(raw, dict) or set(raw) != fields:
        fail(f"{label}: incorrect fields")
    if (raw["schema_version"] != SCHEMA or raw["item"] != row["item"] or
        raw["mode"] != row["mode"] or
        raw["step3j_evidence_sha256"] != row["evidence_sha256"]):
        fail(f"{label}: mismatched item/mode or stale evidence")


def source_review(row: dict[str, Any], path: Path, scenario: str | None) -> dict[str, Any]:
    raw = read_json(path)
    matching_review(row, raw, SOURCE_FIELDS, "source review")
    if raw["semantic_review_status"] not in ("unreviewed", "analyst_annotated"):
        fail("invalid source review status")
    if raw["semantic_review_status"] == "unreviewed" and (any(raw[k] for k in
           ("entities", "predicates", "rules")) or any(g.get("atom") is not None for g in raw["goals"])):
        fail("unreviewed source cannot supply semantic annotations")
    # An empty scenario is deliberate: source definitions are checked without
    # scenario facts, so the source author cannot smuggle facts into this phase.
    doc = {**raw, "facts": []}
    audit_one(row, doc, scenario)
    return raw


def scenario_review(row: dict[str, Any], raw: Any, source: dict[str, Any]) -> dict[str, Any]:
    matching_review(row, raw, SCENARIO_FIELDS, "scenario review")
    if raw["source_review_sha256"] != canonical_sha(source):
        fail("scenario review uses a stale source annotation")
    if raw["scenario_review_status"] not in ("unreviewed", "analyst_annotated"):
        fail("invalid scenario review status")
    if not isinstance(raw["facts"], list):
        fail("scenario facts must be a list")
    if raw["scenario_review_status"] == "unreviewed" and raw["facts"]:
        fail("unreviewed scenario cannot supply semantic facts")
    return raw


def scenario_text(row: dict[str, Any], dossier: dict[str, Any] | None) -> str | None:
    if dossier is not None:
        return dossier.get("scenario_text")
    found = {ob["source"]["scenario_text"] for ob in row["obligations"]
             if isinstance(ob.get("source", {}).get("scenario_text"), str)}
    if len(found) > 1:
        fail("inconsistent replay-bound scenario")
    return next(iter(found)) if found else None


def source_prompt(row: dict[str, Any], dossier: dict[str, Any] | None) -> str:
    scenario = scenario_text(row, dossier)
    lines = [
        "# Step 3M — Source definitions and participant semantics", "",
        "Complete source.json using explicit, independently reviewed interpretation.",
        "The scenario identifies participants only; do NOT put scenario facts in source.json.",
        "Use the exact bound source_quote with its source_fragment_id OR source_rule_id.",
        "Each rule needs nonempty if_all; do not invent unmentioned contracts, employment, or obligations.",
        "No closed-world negatives. Unknown is not false. Gold labels are not supplied.",
        "Actor binding and domain membership are separate goals, with different predicates.",
        "For an actor-binding goal use a relation with at least two distinct entities.",
        "If the policy leaves a role condition unresolved, preserve that missing prerequisite.",
        "The output is only an auditable annotation, never a release or source-fidelity certificate.", "",
        "## Scenario participants (entity-quote reference only)", "",
        scenario or "[scenario unavailable]", "", "## Question", "",
        dossier.get("question_text", "[not present]") if dossier else "[not present]", "",
        "## Allowed source anchors", "",
    ]
    for o in row["obligations"]:
        kind = o["kind"]
        if kind == "unsupported_fragment_relevance":
            src = o["source"]
            lines += [f"### definition/source fragment: {src['fragment_id']}", "",
                      src["quote"], ""]
        elif kind == "core_source_scope_completeness":
            src = o["source"]
            lines += [f"### replay-bound core rule: {src['rule_id']}", "", src["quote"], ""]
        elif kind in ROLE_KINDS:
            lines += [f"### obligation: {o['obligation_id']} ({kind})", "", o["question"], ""]
    lines += ["## Output contract", "",
              "Fill only source.json; retain all metadata and every goal obligation_id.",
              "Declare typed entities with verbatim scenario_quote; predicates with arg_kinds;",
              "Horn rules with source_quote, if_all, then, and exactly one source anchor;",
              "goal atoms must be well-typed. Set semantic_review_status=analyst_annotated",
              "only when you actually reviewed the interpretation. Leave uncertain goals null.",
              "Do not add a facts field here; scenario review is a separate stage.", ""]
    return "\n".join(lines)


def scenario_prompt(row: dict[str, Any], dossier: dict[str, Any] | None, source: dict[str, Any]) -> str:
    return "\n".join([
        "# Step 3M — Independent scenario fact grounding", "",
        "Extract ONLY facts explicitly supported by exact quotations of the scenario.",
        "Use only entities and predicates already declared by the source reviewer.",
        "DO NOT assume contracts from signing up, role membership from job titles,",
        "or that uncertain hypotheses in questions actually happened.",
        "A stated negative must be explicit; missing facts are unknown, not false.",
        "A quote containing the relevant words does not itself prove the inference:",
        "mark uncertain facts absent and explain the uncertainty in limitations.",
        "Do not see or use gold labels. Do not modify source.json.", "",
        "## Original scenario", "",
        scenario_text(row, dossier) or "[scenario unavailable]", "",
        "## Reviewed vocabulary and claims (not scenario facts)", "",
        to_json({k: source[k] for k in ("entities", "predicates", "rules", "goals")}),
        "## Output contract", "",
        "Fill scenario.json facts with literal:{atom:{predicate,args},positive}, scenario_quote.",
        "Preserve all hashes and metadata. Mark scenario_review_status=analyst_annotated",
        "only after independent semantic review, including the possibility of zero facts.",
        "No negative facts by default. Unknown is not negation.", "",
    ])


def emit_source(evidence: Path, dest: Path) -> int:
    check_locations(evidence, dest)
    rows, dossiers = rows_and_dossiers(evidence)
    planned: list[tuple[Path, str]] = []
    for row in rows:
        group = dest / "packs" / row_name(row)
        doc = template(row)
        doc.pop("facts")  # Facts are restricted to the independently reviewed scenario phase.
        planned.extend([(group / "source.json", to_json(doc)),
                        (group / "source.prompt.txt", source_prompt(row, dossiers.get((row["item"], row["mode"]))))])
    if any(p.exists() for p, _ in planned):
        fail("source stage already exists; never overwrite filled reviews")
    for p, content in planned:
        write_new(p, content)
    write_new(dest / "source_manifest.json", to_json({
        "schema_version": SCHEMA,
        "source_stage": [{"item": r["item"], "mode": r["mode"],
                          "step3j_evidence_sha256": r["evidence_sha256"]} for r in rows],
        "input_note": "Review content is not populated by generation; no labels or decisions supplied.",
    }))
    return len(rows)


def emit_scenario(evidence: Path, dest: Path) -> int:
    check_locations(evidence, dest)
    rows, dossiers = rows_and_dossiers(evidence)
    planned: list[tuple[Path, str]] = []
    for row in rows:
        pack = dest / "packs" / row_name(row)
        scenario = scenario_text(row, dossiers.get((row["item"], row["mode"])))
        source = source_review(row, pack / "source.json", scenario)
        document = {"schema_version": SCHEMA, "item": row["item"], "mode": row["mode"],
                    "step3j_evidence_sha256": row["evidence_sha256"],
                    "source_review_sha256": canonical_sha(source),
                    "scenario_review_status": "unreviewed", "facts": [],
                    "limitations": "No scenario facts supplied or endorsed by the pack generator."}
        planned.extend([(pack / "scenario.json", to_json(document)),
                        (pack / "scenario.prompt.txt",
                         scenario_prompt(row, dossiers.get((row["item"], row["mode"])), source))])
    if any(p.exists() for p, _ in planned):
        fail("scenario stage already exists; never overwrite filled reviews")
    for p, content in planned:
        write_new(p, content)
    return len(rows)


def semantic_fingerprint(row: dict[str, Any], merged: dict[str, Any]) -> str:
    # Identical source and scenario across two exception defaults must not
    # acquire different semantic assertions through mode-specific annotation.
    kinds = {o["obligation_id"]: o["kind"] for o in row["obligations"] if o["kind"] in ROLE_KINDS}
    goals = sorted([(kinds[g["obligation_id"]], g["atom"]) for g in merged["goals"]],
                   key=lambda v: (v[0], json.dumps(v[1], sort_keys=True)))
    return canonical_sha({"entities": merged["entities"], "predicates": merged["predicates"],
                          "facts": merged["facts"], "rules": merged["rules"],
                          "goals_by_kind": goals})


def assemble(evidence: Path, root: Path, output: Path) -> list[dict[str, Any]]:
    check_locations(evidence, root)
    check_locations(evidence, output)
    if output.resolve() == root.resolve() or root.resolve() in output.resolve().parents:
        fail("output must not overwrite annotation inputs")
    rows, dossiers = rows_and_dossiers(evidence)
    staged: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    comparable: dict[tuple[str, str, tuple[str, ...]], str] = {}
    for row in rows:
        pack = root / "packs" / row_name(row)
        scenario = scenario_text(row, dossiers.get((row["item"], row["mode"])))
        source = source_review(row, pack / "source.json", scenario)
        facts = scenario_review(row, read_json(pack / "scenario.json"), source)
        merged = {**source, "facts": facts["facts"]}
        checked = audit_one(row, merged, scenario)
        key = (row["item"], row.get("original_source_sha256", ""),
               row.get("scenario_sha256", ""), tuple(row.get("core_ids", ())))
        fingerprint = semantic_fingerprint(row, merged)
        old = comparable.setdefault(key, fingerprint)
        if old != fingerprint:
            fail("identical source/scenario has divergent semantic annotations across modes")
        staged.append((row, merged, checked))
    if output.exists() and any(output.iterdir()):
        fail("refusing to replace existing assembled output")
    output.mkdir(parents=True, exist_ok=True)
    merged_dir = output / "merged_reviews"
    merged_dir.mkdir()
    for row, merged, _ in staged:
        write_new(merged_dir / (row_name(row) + ".json"), to_json(merged))
    # Reuse the Step 3L checker and its immutable evidence binding, rather than
    # writing a second semantics engine or changing ordinary answer decisions.
    run_step3l(evidence, output / "step3l_checked", merged_dir)
    records = []
    for row, merged, checked in staged:
        records.append({"item": row["item"], "mode": row["mode"],
                        "source_review_sha256": canonical_sha({k: merged[k] for k in SOURCE_FIELDS}),
                        "merged_review_sha256": canonical_sha(merged),
                        "domain_goal_statuses": [g["status"] for g in checked["domain_membership_goals"]],
                        "actor_goal_statuses": [g["status"] for g in checked["participant_binding_goals"]],
                        "all_role_goals_annotation_entailed": checked["all_role_goals_annotation_entailed"],
                        "source_applicability_certified": False, "release_certified": False})
    (output / "annotation_summary.json").write_text(to_json(records), encoding="utf-8")
    with (output / "annotation_frontier.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["item", "mode", "domain_goals", "actor_goals",
                                           "role_annotated", "all_role_goals_annotation_entailed",
                                           "source_applicability_certified", "release_certified"])
        w.writeheader()
        for r in records:
            ds, acts = r["domain_goal_statuses"], r["actor_goal_statuses"]
            w.writerow({"item": r["item"], "mode": r["mode"], "domain_goals": len(ds),
                        "actor_goals": len(acts),
                        "role_annotated": sum(s not in ("not_annotated", "missing_prerequisite") for s in ds+acts),
                        "all_role_goals_annotation_entailed": r["all_role_goals_annotation_entailed"],
                        "source_applicability_certified": False, "release_certified": False})
    (output / "README.md").write_text(
        "# Step 3M staged semantic annotations\n\n"
        "Source annotations and independently grounded scenario facts were joined only after\n"
        "hash checking, source quotation checks, typed inference, and cross-mode consistency.\n"
        "All results are **research diagnostics**. No source fidelity certification or\n"
        "answer release is produced, even when every annotated goal follows.\n",
        encoding="utf-8")
    return records


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase", choices=("emit-source", "emit-scenario", "assemble"))
    p.add_argument("--evidence", required=True, type=Path)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    if args.phase == "emit-source":
        count = emit_source(args.evidence, args.root)
    elif args.phase == "emit-scenario":
        count = emit_scenario(args.evidence, args.root)
    else:
        if args.output is None:
            p.error("assemble needs --output")
        count = len(assemble(args.evidence, args.root, args.output))
    print(f"Step 3M {args.phase}: {count} evidence-bound reports; no automatic release")


if __name__ == "__main__":
    main()
