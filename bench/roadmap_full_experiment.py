"""Run both ConditionalQA evaluation splits with four matched acquisition arms."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from bench.roadmap_acquisition import (
    SOURCE_LIMIT,
    ArchiveCandidate,
    ArchiveIndex,
    select_candidates,
)
from bench.roadmap_full_collection import stage
from bench.roadmap_full_evaluation import evaluate
from bench.roadmap_full_inputs import canonical, digest, load_corpus, seal
from bench.roadmap_sol_transport import native_argv

MODEL = "gpt-6.2-sol"
ARMS = {
    "A": "original evidence and batched V2-guided direct",
    "B": "question and gap lexical retrieval and the same direct method",
    "C": "Sol selection from the same shortlist and the same direct method",
    "D": "identical C evidence and a structured alternatives and implication check",
}


def acquire(
    root: Path,
    cases: Mapping[str, Mapping[str, str]],
    index: ArchiveIndex,
    baseline: Mapping[str, Mapping[str, Any]],
    sources: Mapping[str, str],
    argv: Sequence[str],
    cwd: Path,
    workers: int,
    *,
    record_citation_occurrences: bool = False,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    candidates, options = {}, {}
    for case, row in cases.items():
        reply = baseline[case]["result"]
        gap = (reply.get("gap") or "").strip()[:250] if reply is not None else ""
        ranked = index.rank(row["question"] + " " + gap, row["scenario"], row["url"])
        candidates[case] = ranked
        if ranked:
            options[case] = {**row, "gap": gap, "evidence": [item.to_dict() for item in ranked]}

    captured = stage(root, {"selection": ("selector", options)}, sources, argv, cwd, workers)
    selections = captured["selection"]
    b_packets, c_packets, outcomes = {}, {}, {}
    for case, row in cases.items():
        ranked = candidates[case]
        base = {**row, "evidence": [item.to_dict() for item in ranked[:SOURCE_LIMIT]]}
        b_packets[case] = base
        targeted = selections.get(case)
        failure = None
        selected: tuple[ArchiveCandidate, ...] = ()
        if targeted is not None:
            if targeted["result"] is None:
                failure = targeted["status"]
            else:
                try:
                    selected = select_candidates(ranked, targeted["result"]["selected"])
                except ValueError:
                    failure = "invalid_selection"
        if failure is None:
            c_packets[case] = {**row, "evidence": [item.to_dict() for item in selected]}
        outcomes[case] = {
            "B_evidence_sha256": digest(canonical(base)),
            "B_sources": len(base["evidence"]),
            "C_evidence_sha256": digest(canonical(c_packets[case])) if case in c_packets else None,
            "C_sources": len(selected),
            "C_selection_failure": failure,
            "C_model_cost": targeted["cost"] if targeted is not None else {},
            "A_gap_cost": baseline[case]["cost"],
            "C_shortlist_sources": len(ranked),
        }
    seal(root / "evidence-selection.json", outcomes)
    if record_citation_occurrences:
        from bench.portfolio_acquisition_citations import write_acquisition_citations

        write_acquisition_citations(root / "acquisition-citations.json", sources, {"B": b_packets, "C": c_packets})
    return b_packets, c_packets, outcomes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--record-citation-occurrences", action="store_true",
                        help="write separate citation receipts for the selected acquisition excerpts")
    args = parser.parse_args()
    cases, sources, labels, pins = load_corpus(args.corpus)
    index = ArchiveIndex(sources)
    root, cwd = args.output.resolve(), args.cwd.resolve()
    cwd.mkdir(parents=True, exist_ok=True, mode=0o700)
    argv = native_argv(cwd)
    seal(
        root / "registration.json",
        {
            "corpus_sha256": pins,
            "cases": len(cases),
            "documents": len(sources),
            "archive_index_sha256": index.manifest_sha256,
            "arms": ARMS,
            "model": MODEL,
            "source_operations_per_method_case": SOURCE_LIMIT,
            "workers": args.workers,
            "argv": argv,
            "operator_sha256": {
                path.name: digest(path.read_bytes())
                for path in sorted(Path(__file__).parent.glob("roadmap_*.py"))
            },
            "references": "one first candidate-blind Sol reading per evidence view",
            "published": "development reported separately from source judgments",
            **({"record_citation_occurrences": True} if args.record_citation_occurrences else {}),
        },
    )
    seal(root / "public-cases.json", cases)
    seal(root / "evaluator-labels.json", labels)
    print(f"{len(cases)} cases across {len(sources)} archived documents", flush=True)
    if not args.live:
        return
    a = stage(
        root / "01-original",
        {"A": ("direct", cases), "referenceA": ("reference", cases)},
        sources,
        argv,
        cwd,
        args.workers,
    )
    b, c, outcomes = acquire(
        root / "02-acquisition", cases, index, a["A"], sources, argv, cwd, args.workers,
        record_citation_occurrences=args.record_citation_occurrences,
    )
    seal(root / "matched-public-packets.json", {"B": b, "C_and_D": c})
    refs = stage(
        root / "03-final-references",
        {
            "referenceB": ("reference", b),
            "referenceC": ("reference", c),
        },
        sources,
        argv,
        cwd,
        args.workers,
    )
    final = stage(
        root / "04-final",
        {
            "B": ("direct", b),
            "C": ("direct", c),
            "D": ("structured", c),
        },
        sources,
        argv,
        cwd,
        args.workers,
    )
    evaluate(root, cases, labels, a, {**refs, **final}, outcomes)


if __name__ == "__main__":
    main()
