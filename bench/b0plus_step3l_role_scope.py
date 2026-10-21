#!/usr/bin/env python3
"""Step 3L: separately audit typed DOMAIN membership and participant BINDING.

A unary membership fact alone cannot establish that the source-rule actor,
beneficiary, and scenario participants are the same individuals. This tool
checks reviewer-authored, source-anchored annotations against Step 3J; it
never interprets prose automatically, certifies applicability, or releases.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError, require_hash
from bench.b0plus_step3k_domain_bridge import load_step3j, load_dossiers, review_one, template

_DOMAIN = "source_defined_domain_membership"
_ACTOR = "participant_and_actor_binding"


def _fail(message: str) -> None:
    raise EvidenceError(message)


def _goal_key(atom: Any) -> str:
    if atom is None:
        return ""
    return json.dumps(atom, sort_keys=True, separators=(",", ":"))


def audit_one(row: dict[str, Any], review: dict[str, Any], scenario: str | None = None) -> dict[str, Any]:
    require_hash(row, "Step 3J source evidence")
    goals = {o["obligation_id"]: o["kind"] for o in row["obligations"]
             if o["kind"] in (_ACTOR, _DOMAIN)}
    requested = review.get("goals")
    if not isinstance(requested, list):
        _fail("missing typed goals")
    by_kind: dict[str, list[dict[str, Any]]] = {_ACTOR: [], _DOMAIN: []}
    for goal in requested:
        if not isinstance(goal, dict) or goal.get("obligation_id") not in goals:
            _fail("invalid actor/domain goal")
        kind = goals[goal["obligation_id"]]
        by_kind[kind].append(goal)
        atom = goal.get("atom")
        if kind == _ACTOR and atom is not None:
            if not isinstance(atom, dict) or not isinstance(atom.get("args"), list):
                _fail("actor binding must be a typed relation")
            if len(atom["args"]) < 2 or len(set(atom["args"])) < 2:
                _fail("actor binding needs at least two distinct participants")
    for ag in by_kind[_ACTOR]:
        for dg in by_kind[_DOMAIN]:
            if ag.get("atom") is not None and _goal_key(ag.get("atom")) == _goal_key(dg.get("atom")):
                _fail("actor binding and domain membership must use distinct propositions")

    # This checks the full Step 3K annotation, including exact replay-bound
    # scenario quotes, typed facts, source fragments and core rule anchors.
    base = review_one(row, review, scenario)
    by_id = {g["obligation_id"]: g for g in base["goals"]}
    # Even two distinct propositions are insufficient when the conclusion is
    # merely asserted as a scenario fact. A domain chain must actually use a
    # definition fragment; a participant-binding chain must reach the bound
    # proof clause. Step 3K records the producing source_rule_i identifiers.
    def has_anchor(g: dict[str, Any], anchor: str) -> bool:
        for evidence in g["positive_evidence"]:
            if not isinstance(evidence, str) or not evidence.startswith("source_rule_"):
                continue
            suffix = evidence.removeprefix("source_rule_")
            if not suffix.isdigit() or int(suffix) >= len(review["rules"]):
                continue
            if anchor in review["rules"][int(suffix)]:
                return True
        return False

    domain = [{**by_id[g["obligation_id"]],
               "source_definition_anchored": has_anchor(by_id[g["obligation_id"]], "source_fragment_id")}
              for g in by_kind[_DOMAIN]]

    # A role relation may be *consumed* by the core rule rather than produced
    # by it. Treat this as provenance only when (a) the role relation itself
    # was derived through a source rule, not asserted in the scenario, (b) the
    # replay-bound core clause has it as a positive premise, and (c) the
    # source-domain membership goal is also a positive core premise. This is
    # a structural link in the annotated Horn theory, never natural-language
    # source certification. Do not infer the role merely from this link.
    def core_consumes_role(goal: dict[str, Any], evidence: dict[str, Any]) -> bool:
        atom = goal.get("atom")
        if atom is None:
            return False
        domain_atoms = [g.get("atom") for g in by_kind[_DOMAIN] if g.get("atom") is not None]
        if not domain_atoms:
            return False
        def positive_premise(p: Any, wanted: dict[str, Any]) -> bool:
            return (isinstance(p, dict) and p.get("positive") is True and
                    p.get("atom") == wanted)
        return any(
            r.get("source_rule_id") is not None and
            any(positive_premise(p, atom) for p in r.get("if_all", [])) and
            any(positive_premise(p, dg) for p in r.get("if_all", [])
                for dg in domain_atoms)
            for r in review["rules"]
        )

    actor = []
    for g in by_kind[_ACTOR]:
        evidence = by_id[g["obligation_id"]]
        direct = has_anchor(evidence, "source_rule_id")
        structural = core_consumes_role(g, evidence)
        # Structural connectivity can be observed without proving the actor
        # goal. It must not turn a missing/unknown relation into a proof.
        consumed = structural and any(str(e).startswith("source_rule_")
                                      for e in evidence["positive_evidence"])
        actor.append({**evidence,
                      "core_clause_structural_consumer": structural,
                      "core_clause_consumes_binding": consumed,
                      "core_clause_anchored": direct or consumed})
    statuses = [g["status"] for g in domain + actor]
    grounded = (all(g["source_definition_anchored"] for g in domain)
                and all(g["core_clause_anchored"] for g in actor))
    res = {
        "schema_version": "1.0", "item": row["item"], "mode": row["mode"],
        "step3j_evidence_sha256": row["evidence_sha256"],
        "annotation_sha256": canonical_sha(review),
        "domain_membership_goals": domain, "participant_binding_goals": actor,
        "all_role_goals_annotation_entailed": bool(statuses) and grounded and all(
            s == "annotated_positive" for s in statuses),
        "unresolved_source_obligations": len(row["obligations"]),
        "source_applicability_certified": False, "release_certified": False,
        "limitations": "Distinct annotated propositions and exact source quotes do not establish natural-language semantic faithfulness or missing-rule completeness.",
    }
    res["evidence_sha256"] = canonical_sha(res)
    return res


def run(evidence: Path, dest: Path, reviews: Path | None = None) -> list[dict[str, Any]]:
    rows = load_step3j(evidence)
    dossiers = load_dossiers(evidence)
    if dest.resolve() == evidence.resolve() or (evidence.is_dir() and evidence.resolve() in dest.resolve().parents):
        _fail("output cannot overwrite Step 3J evidence")
    if reviews is not None:
        if not reviews.is_dir():
            _fail("review directory not found")
        if dest.resolve() == reviews.resolve() or reviews.resolve() in dest.resolve().parents:
            _fail("output cannot overwrite reviewed annotations")
        expected = {f"{r['item']}__{r['mode']}.json" for r in rows}
        actual = {p.name for p in reviews.iterdir() if p.is_file() and p.suffix == ".json"}
        if expected != actual:
            _fail("review inputs must cover exactly every bound item and mode")
    dest.mkdir(parents=True, exist_ok=True)
    tdir = dest / "review_templates"
    tdir.mkdir(exist_ok=True)
    reports = []
    for row in rows:
        name = f"{row['item']}__{row['mode']}.json"
        blank = template(row)
        (tdir / name).write_text(json.dumps(blank, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        doc = (json.loads((reviews / name).read_text(encoding="utf-8"))
               if reviews is not None and (reviews / name).exists() else blank)
        dossier = dossiers.get((row["item"], row["mode"]))
        if dossier is not None and row.get("dossier_sha256") != dossier["evidence_sha256"]:
            _fail("mismatched Step 3J/Step 3G replay dossier")
        reports.append(audit_one(row, doc, dossier.get("scenario_text") if dossier else None))
    (dest / "role_scope_results.json").write_text(json.dumps(reports, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with (dest / "role_scope_frontier.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["item", "mode", "domain_goals", "actor_goals", "annotated_positive", "unknown_or_other", "release_certified"])
        w.writeheader()
        for r in reports:
            gs = r["domain_membership_goals"] + r["participant_binding_goals"]
            pos = sum(g["status"] == "annotated_positive" for g in gs)
            w.writerow({"item": r["item"], "mode": r["mode"], "domain_goals": len(r["domain_membership_goals"]),
                        "actor_goals": len(r["participant_binding_goals"]), "annotated_positive": pos,
                        "unknown_or_other": len(gs)-pos, "release_certified": False})
    lines = ["# Step 3L — Independent actor binding and source-domain membership", "",
             "All semantics come from independently reviewed annotations; exact quotations alone do not prove them.",
             "There are **no automatic source certifications or releases**.", "",
             "| Item | Mode | Domain goals | Binding goals | Annotated positives | Remaining |",
             "|---|---|---:|---:|---:|---:|"]
    for r in reports:
        gs = r["domain_membership_goals"] + r["participant_binding_goals"]
        pos = sum(g["status"] == "annotated_positive" for g in gs)
        lines.append(f"| {r['item']} | {r['mode']} | {len(r['domain_membership_goals'])} | {len(r['participant_binding_goals'])} | {pos} | {len(gs)-pos} |")
    (dest / "role_scope_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return reports


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--reviews", type=Path, default=None)
    args = parser.parse_args()
    records = run(args.evidence, args.output, args.reviews)
    print(f"Step 3L: {len(records)} evidence-bound reports; "
          f"{sum(len(r['domain_membership_goals'])+len(r['participant_binding_goals']) for r in records)} typed role goals; "
          "no releases")

if __name__ == "__main__":
    main()
