#!/usr/bin/env python3
"""Read-only, frozen-input Rule Witness Audit for B0+ conclusive abstentions.

Recomposes CAR with the repository compiler and inventories exact source-quote
witnesses, modal-negative counterparts, conditions, and unresolved unsupported
fragments. It deliberately NEVER licenses releasing an answer. A full source
review remains necessary even for a directly quoted prohibition.

No benchmark gold data is used for relevance or candidate selection.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from app.dsl.ast import Expr, PolicyModule
from app.policy_builder.relation_rules import compose_envelope_from_atoms
from bench import arc_bench
from bench.b0plus_step3e_audit import MODES, _object, _summary, last_field, verify_snapshot


def source_from_car_prompt(path: Path) -> str:
    """Read the original document from the already frozen input (not a quote)."""
    contents = path.read_text(encoding="utf-8")
    header = "\nINPUT:\n"
    if contents.count(header) != 1:
        raise ValueError(f"missing/ambiguous CAR prompt INPUT marker in {path}")
    obj = json.loads(contents.split(header, 1)[1].strip())
    if not isinstance(obj, dict) or not isinstance(obj.get("text"), str):
        raise ValueError(f"CAR input is missing document text: {path}")
    return obj["text"]


def build_witness(root: Path, item: str, mode: str) -> dict[str, Any]:
    folder = root / "frozen" / item
    source = source_from_car_prompt(folder / "formalize_car.prompt.txt")
    atoms = _object(folder / "formalize_car.json").get("atoms")
    if not isinstance(atoms, list):
        raise ValueError(f"no CAR atoms in {item}")
    question = _object(folder / "question.json")
    if not isinstance(question.get("conclusion"), dict):
        raise ValueError(f"malformed question conclusion in {item}")
    result = compose_envelope_from_atoms(atoms, proposal_id="recomposed-for-audit",
        document_id="source", span_id="full-source", source_text=source)
    module = PolicyModule(module_id="audit", declarations=result["declarations"],
                          rules=result["rules"])
    q = Expr.model_validate(question["conclusion"])
    names = {decl.symbol_id: decl.name for decl in module.declarations
             if hasattr(decl, "symbol_id")}
    fragments = result["unsupported_fragments"]
    overlaps = arc_bench.unsupported_fragments_overlapping_query(
        fragments, "", q, name_map=names, policy_text=source)
    witness = arc_bench._rule_local_overlap_audit(overlaps, module, q, source)
    summary = _summary(root / "runs" / mode / "summary.csv")[item]
    log = (root / "runs" / mode / "logs" / f"{item}.txt").read_text(
        encoding="utf-8", errors="replace")
    recorded = arc_bench._conclusion_symbol_ids(q)
    verified = [r for r in witness["candidate_rules"] if r["quote_verified"]]
    fragments_with_source = []
    for frag in fragments:
        text = str(frag.get("text") or "")
        if not text or text not in overlaps:
            continue
        start = source.find(text)
        fragments_with_source.append({
            "text": text,
            "reason": frag.get("reason", ""),
            "source_offsets": {"start": start, "end": start + len(text)} if start >= 0 else None,
            "source_verified": start >= 0,
        })
    return {
        "item": item,
        "mode": mode,
        "score": summary["score"],
        "finding": summary["finding"],
        "question_matched_in_frozen": question.get("matched") is True,
        "runtime_matched": last_field(log, "Matched").strip().lower() == "true",
        "query_symbols": sorted(recorded),
        "witness_rules": witness["candidate_rules"],
        "verified_witnesses": len(verified),
        "overlapping_unsupported_fragments": fragments_with_source,
        "missing_or_unresolved_source_overlap": len(fragments_with_source) != len(overlaps),
        "release_certified": False,
        "source_fidelity": "unreviewed",
        "limitations": (
            "CAR recomposition reproduces source-outcome relations for diagnosis, but is not a "
            "replayed unsat core. Source-quote existence, explicit modal syntax and the "
            "benchmark score cannot certify completeness of governing restrictions."
        ),
        "gate_reasons": last_field(log, "Gate reasons"),
    }


def audit(root: Path, items: list[str], modes: list[str]) -> list[dict[str, Any]]:
    verify_snapshot(root)
    valid_items = {p.name for p in (root / "frozen").iterdir() if p.is_dir()}
    if not items:
        items = sorted(valid_items)
    if any(i not in valid_items for i in items):
        raise ValueError(f"item absent from frozen set: {sorted(set(items)-valid_items)}")
    if not all(m in MODES for m in modes):
        raise ValueError("unsupported replay mode")
    return [build_witness(root, item, mode) for item in items for mode in modes]


def write_report(rows: list[dict[str, Any]], dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "rule_witnesses.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with (dest / "review_frontier.csv").open("w", newline="", encoding="utf-8") as fp:
        fields = ["item", "mode", "finding", "score", "gate_reasons", "target",
                  "source_verified_witnesses", "overlap_fragments", "relationship_types",
                  "release_certified", "source_review_decision", "source_review_evidence"]
        w = csv.DictWriter(fp, fieldnames=fields); w.writeheader()
        for r in rows:
            w.writerow({
                "item": r["item"], "mode": r["mode"], "finding": r["finding"],
                "score": r["score"], "gate_reasons": r["gate_reasons"],
                "target": ",".join(r["query_symbols"]),
                "source_verified_witnesses": r["verified_witnesses"],
                "overlap_fragments": len(r["overlapping_unsupported_fragments"]),
                "relationship_types": ",".join(sorted({x["relationship"] for x in r["witness_rules"]})),
                "release_certified": False,
                "source_review_decision": "unreviewed",
                "source_review_evidence": "",
            })
    md = ["# Step 3F — Source-grounded rule witness audit", "",
          "**This report cannot release a gated answer.** A verbatim source quote",
          "does not prove that a governing exception or qualifier was included in CAR.",
          "Modal-negative siblings are possible logical witnesses, not independently",
          "validated unsat cores. No benchmark gold label is consulted.", ""]
    for r in rows:
        md.extend([f"## {r['item']} — {r['mode']}", "",
                  f"Finding: `{r['finding']}`; score: `{r['score']}`; gates: `{r['gate_reasons']}`.",
                  f"Target: `{', '.join(r['query_symbols'])}`.",
                  f"Rule candidates: {len(r['witness_rules'])}; matched unsupported fragments: {len(r['overlapping_unsupported_fragments'])}.", ""])
        for x in r["witness_rules"]:
            md.extend([f"- `{x['rule_id']}` ({x['relationship']}), source verified: {x['quote_verified']}, "
                       f"atom index: {x['source_atom_index']}, offsets: {x['source_offsets']}",
                       f"  - Quote: {json.dumps(x['source_quote'], ensure_ascii=False)}",
                       f"  - Source condition: `{json.dumps(x['source_condition'], ensure_ascii=False)}`",
                       f"  - Antecedent: `{json.dumps(x['assertion_antecedent'], ensure_ascii=False)}`",
                       f"  - Exceptions: `{json.dumps(x['exceptions'], ensure_ascii=False)}`"])
        for x in r["overlapping_unsupported_fragments"]:
            md.extend([f"- **Unresolved overlap** (source-verified={x['source_verified']}): "
                       f"{json.dumps(x['text'], ensure_ascii=False)}", f"  - Retention reason: {x['reason']}"])
        md.extend(["", "Disposition: **review required; no automatic release**.", ""])
    (dest / "rule_witnesses.md").write_text("\n".join(md), encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, type=Path, help="Completed frozen experiment")
    p.add_argument("--item", action="append", default=[], help="Repeat for multiple items; omit for all")
    p.add_argument("--mode", choices=[*MODES, "both"], default="classical")
    p.add_argument("--output", type=Path, help="Output directory, defaults to analysis/step3f")
    args = p.parse_args()
    root = args.root.resolve()
    dest = (args.output or root / "analysis" / "step3f").resolve()
    if dest == root / "frozen" or root / "frozen" in dest.parents or root / "runs" in dest.parents:
        raise ValueError("output cannot overwrite frozen inputs or replay outputs")
    modes = list(MODES) if args.mode == "both" else [args.mode]
    rows = audit(root, args.item, modes)
    write_report(rows, dest)
    print(f"Wrote {dest}; {len(rows)} verified-input reports; no release decisions changed")


if __name__ == "__main__":
    main()
