#!/usr/bin/env python3
"""Read-only, label-independent front-end audit and reproducible pilot selection.

Reads base CAR/question files and their isolated prompts. Never reads gold,
benchmark summaries, solver outcomes or refinement history; never calls a model.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))
from app.llm.frontend_review import VERSION, audit_car, audit_question, fingerprint  # noqa: E402


def _read(path: Path) -> str:
    if path.is_symlink():
        raise ValueError(f"symlink input refused: {path}")
    return path.read_text(encoding="utf-8")


def _payload(path: Path) -> dict:
    return json.loads(_read(path).rsplit("INPUT:\n", 1)[1])


def run(work: Path, output: Path, *, pilot_size: int = 12, seed: str = "frontend-pilot-v1",
        emit_pilot: bool = False, external_model: str | None = None) -> dict:
    work, output = work.resolve(), output.absolute()
    if output.exists() or output.resolve().is_relative_to(work):
        raise ValueError("output must be a new directory outside the input work tree")
    if not work.is_dir():
        raise ValueError(f"missing input directory: {work}")
    bundles = sorted(p for p in work.iterdir()
                     if (p / "formalize_car.json").is_file()
                     and (p / "formalize_car.prompt.txt").is_file())
    if not bundles:
        raise ValueError("no CAR bundles found")
    results, failures, hashes, rows = [], [], {}, []
    for bundle in bundles:
        try:
            if bundle.is_symlink():
                raise ValueError("symlink bundle refused")
            names = ["formalize_car.json", "formalize_car.prompt.txt"]
            names += [n for n in ("question.json", "question.prompt.txt") if (bundle / n).exists()]
            for name in names:
                hashes[f"{bundle.name}/{name}"] = hashlib.sha256(_read(bundle / name).encode()).hexdigest()
            raw = json.loads(_read(bundle / "formalize_car.json"))
            atoms = raw.get("atoms") if isinstance(raw, dict) else raw
            if not isinstance(atoms, list) or not all(isinstance(a, dict) for a in atoms):
                raise ValueError("CAR is not a filled atom list")
            source = _payload(bundle / "formalize_car.prompt.txt")["text"]
            car = audit_car(source, atoms, scope_definitions=(raw.get("scope_definitions") if isinstance(raw, dict) else None))
            question = None
            qpath, prompt = bundle / "question.json", bundle / "question.prompt.txt"
            if qpath.exists() and prompt.exists():
                response = json.loads(_read(qpath))
                if not isinstance(response, dict):
                    raise ValueError("question response is not an object")
                if response.get("_fill_me") is not True:
                    question = audit_question(_payload(prompt)["question"], response)
            issues = car["issues"] + (question["issues"] if question else [])
            results.append({"item": bundle.name, "car": car, "question": question,
                            "codes": sorted({i["code"] for i in issues})})
            for issue in issues:
                rows.append({"item": bundle.name, **{k: issue.get(k, "") for k in
                             ("code", "severity", "unit_id", "atom_index", "text", "context")}})
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            failures.append({"item": bundle.name, "error": str(exc)})
    # Fail before output if a selected input changed during the audit.
    for name, expected in hashes.items():
        if hashlib.sha256(_read(work / name).encode()).hexdigest() != expected:
            raise ValueError(f"input changed during audit: {name}")
    output.mkdir(parents=True)
    for entry in results:
        dest = output / "items" / entry["item"]
        dest.mkdir(parents=True)
        for phase in ("car", "question"):
            if entry[phase] is not None:
                (dest / f"{phase}_preflight.json").write_text(json.dumps(entry[phase], ensure_ascii=False, indent=2) + "\n")
    counts = collections.Counter(row["code"] for row in rows)
    summary = {"version": VERSION, "input_root": str(work), "inputs": hashes,
               "expected": len(bundles), "completed": len(results), "failures": failures,
               "issue_counts": dict(sorted(counts.items())),
               "items_with_citation_errors": sum(e["car"]["citation_errors"] > 0 for e in results),
               "gold_or_solver_results_read": False, "semantic_fidelity_certified": False}
    # Round-robin across diagnostic strata. Select distinct policy texts before
    # considering another question about the same policy. No labels are consulted.
    strata = ["normative_citation_gap", "unconditional_scope_review", "preceding_context_review",
              "boolean_kind_review", "unmatched_target", "other"]
    ordered = sorted(results, key=lambda e: fingerprint([seed, e["car"]["source_sha256"],
                                                       e["question"]["question_sha256"] if e["question"] else None]))
    selected, seen_items, seen_sources = [], set(), set()
    while len(selected) < pilot_size:
        added = False
        for stratum in strata:
            candidate = next((e for e in ordered if e["item"] not in seen_items
                              and e["car"]["source_sha256"] not in seen_sources
                              and (stratum in e["codes"] or stratum == "other")), None)
            if candidate is None:
                continue
            selected.append({"item": candidate["item"], "selection_reason": stratum,
                             "source_sha256": candidate["car"]["source_sha256"],
                             "diagnostic_codes": candidate["codes"]})
            seen_items.add(candidate["item"])
            seen_sources.add(candidate["car"]["source_sha256"])
            added = True
            if len(selected) == pilot_size:
                break
        if not added:
            break
    pilot = {"version": VERSION, "seed": seed, "input_fingerprint": fingerprint(hashes),
             "selection": "diagnostic strata; distinct policy texts; no gold or solver scores",
             "development_data_not_holdout": True, "items": selected}
    for name, value in (("summary.json", summary), ("pilot.json", pilot)):
        (output / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    if emit_pilot:
        # The original scenario/question/response are NOT forwarded into a CAR
        # task. Only policy text enters the canonical isolated pack writer.
        from bench.arc_bench import emit_formalize_bundle
        for item in selected:
            source = _payload(work / item["item"] / "formalize_car.prompt.txt")["text"]
            if hashlib.sha256(source.encode()).hexdigest() != item["source_sha256"]:
                raise ValueError("source changed before pilot emission")
            emit_formalize_bundle(output / "pilot-packs" / item["item"],
                item_id=item["item"], document_title="Source-only front-end pilot",
                document_url="", evidence_text=source, proposal_id=str(uuid.uuid4()),
                formalize_mode="car_monolithic", external_model=external_model)
    with (output / "review.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["item", "code", "severity", "unit_id", "atom_index", "text", "context"])
        writer.writeheader()
        writer.writerows(rows)
    (output / "README.md").write_text(
        f"# Front-end preflight\n\n{len(results)}/{len(bundles)} bundles audited; "
        f"{len(failures)} errors. {len(selected)} distinct-policy pilot tasks selected.\n\n"
        "Citation accounting and surface cues locate review work. They do not prove "
        "source completeness, scope, target equivalence, or answer correctness. "
        "Review unsupported units as well as missing quotes. Inputs were not edited; "
        "no model, gold labels or solver results were used.\n"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pilot-size", type=int, default=12)
    parser.add_argument("--seed", default="frontend-pilot-v1")
    parser.add_argument("--emit-pilot", action="store_true", help="Emit fresh isolated CAR tasks for selected policies")
    parser.add_argument("--external-model", help="Record the intended independent fill model in new CAR manifests")
    args = parser.parse_args()
    if args.pilot_size < 0:
        parser.error("pilot-size must be nonnegative")
    try:
        result = run(args.work, args.output, pilot_size=args.pilot_size, seed=args.seed,
                     emit_pilot=args.emit_pilot, external_model=args.external_model)
        print(f"{result['completed']}/{result['expected']} audited; output: {args.output}")
        return int(bool(result["failures"]))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
