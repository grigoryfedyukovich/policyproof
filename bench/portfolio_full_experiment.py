"""Run the frozen PolicyProof portfolio comparison on both evaluation splits."""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from bench.portfolio_native import TIMEOUT, attest_historical, stage_predictions
from bench.portfolio_pipeline import (
    acquisitions,
    admit_candidates,
    evidence_views,
    repeated_batches,
)
from bench.portfolio_scoring import POLICIES, evaluate
from bench.portfolio_targets import (
    TARGET_CONTRACT,
    load_target_review,
    reference_consensus,
    target_rows,
)
from bench.roadmap_full_collection import stage
from bench.roadmap_full_inputs import digest, load_corpus, read, seal
from bench.roadmap_sol_transport import NATIVE_MODEL, native_argv


def read_views(
    root: Path,
    packets: Mapping[str, dict[str, Any]],
    sources: Mapping[str, str],
    argv: Sequence[str],
    cwd: Path,
    workers: int,
) -> dict[str, dict[str, Any]]:
    both = stage(
        root,
        {"first": ("target", packets), "second": ("target", packets)},
        sources,
        argv,
        cwd,
        workers,
        contracts={"target": TARGET_CONTRACT},
    )
    agreed = {
        case: reference_consensus(both["first"][case]["result"], both["second"][case]["result"])
        for case in packets
    }
    seal(root / "consensus.json", agreed)
    return agreed


def historical_refs(path: Path, labels: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    by_index = read(path / "historical-comparison.json")["by_development_id"]
    return {
        case: by_index[row["index_id"]]["original_source_reference"]
        for case, row in labels.items()
        if row["split"] == "dev" and row["index_id"] in by_index
    }


def physical_cost(root: Path) -> dict[str, Any]:
    """Verify exact captures and sum usage once per invocation."""
    output = {}
    threads: set[str] = set()
    for directory in sorted(root.glob("[0-9][0-9]-*")):
        totals: Counter[str] = Counter()
        observed: Counter[str] = Counter()
        statuses: Counter[str] = Counter()
        plan = read(directory / "plan.json")["jobs"]
        for job, row in plan.items():
            slot = directory / "native" / job
            capture = read(slot / "terminal.json")
            statuses[capture["status"]] += 1
            if capture["sha256"]["stdin.txt"] != row["prompt_sha256"]:
                raise ValueError("terminal does not bind the stage request")
            for leaf, expected in capture["sha256"].items():
                if digest((slot / leaf).read_bytes()) != expected:
                    raise ValueError("native capture changed")
            for key in ("input_tokens", "cached_input_tokens", "output_tokens", "latency_ms"):
                if key in capture:
                    totals[key] += capture[key]
                    observed[key] += 1
            events = slot / "events.jsonl"
            if events.is_file():
                with events.open("rb") as stream:
                    line = stream.readline()
                if line:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        event = {}
                    if isinstance(event, dict) and event.get("type") == "thread.started":
                        thread = event["thread_id"]
                        if thread in threads:
                            raise ValueError("native thread identity repeated")
                        threads.add(thread)
        output[directory.name] = {
            "jobs": len(plan),
            "status_counts": statuses,
            "observed_units": observed,
            "observed_totals": totals,
        }
    return {"stages": output, "distinct_native_thread_ids": len(threads)}


def _preserve(path: Path, content: bytes) -> None:
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"frozen artifact changed: {path}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(content)


def _write_report(root: Path, result: Mapping[str, Any], physical: Mapping[str, Any]) -> None:
    lines = [
        "# ConditionalQA portfolio comparison",
        "",
        f"Registered cases: {result['case_count']}.",
        "",
        "| Configuration | TP | TN | FP | FN | Abstain | Failure |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, policy in result["policies"].items():
        metric = policy["published_binary"]
        cells = [str(metric[key]) for key in ("TP", "TN", "FP", "FN", "abstain", "failure")]
        lines.append("| " + " | ".join([name, *cells]) + " |")
    batches = sum(stage["jobs"] for stage in physical["stages"].values())
    lines.extend(
        [
            "",
            f"Native attempts: {batches}. Published binary scores cover the 106 labeled cases. "
            "Source-reference estimates and original-evidence preservation are in the evaluation.",
            "",
            "[Full evaluation](evaluation.json) · [Physical costs](physical-cost.json) · "
            "[Source-only review](09-source-views/consensus.json)",
            "",
        ]
    )
    _preserve(root / "report.md", "\n".join(lines).encode())


def run(
    root: Path,
    cwd: Path,
    argv: list[str],
    workers: int,
    cases: dict[str, dict[str, str]],
    sources: dict[str, str],
    labels: dict[str, dict[str, str]],
    aliases: dict[str, str],
    diagnostic: dict[str, dict[str, Any]],
    diagnostic_sources: dict[str, str],
    previous: Path,
    citation_revision: bool,
) -> None:
    def predict(stage_name: str, lane: str, packets: Mapping[str, Mapping[str, Any]]) -> Any:
        return stage_predictions(
            root / stage_name, lane, packets, sources, aliases, argv, cwd, workers
        )

    if citation_revision:
        anchor_dir = root / "01-anchor"
        old_plan = read(anchor_dir / "plan.json")
        old_outcomes = read(anchor_dir / "collection.json")["outcomes"]
        if set(old_outcomes) != set(cases) or any(
            not (anchor_dir / "native" / job / "terminal.json").is_file()
            for job in old_plan["jobs"]
        ):
            raise ValueError("citation correction requires a closed anchor stage")
        anchor = stage_predictions(
            anchor_dir,
            "N",
            cases,
            sources,
            aliases,
            argv,
            cwd,
            workers,
            collection_name="collection-citations-v2.json",
        )
        for case, corrected in anchor.items():
            old = old_outcomes[case]
            fields = ("answer", "proposition", "rationale", "gap")
            if corrected["status"] != old["status"] or any(
                (corrected["result"] or {}).get(key) != (old["result"] or {}).get(key)
                for key in fields
            ):
                raise ValueError("citation correction changed a first-attempt decision or gap")
    else:
        anchor = predict("01-anchor", "N", cases)
    repeated = predict("02-exact-repeat", "R", cases)
    ordinary, targeted, selection = acquisitions(
        root / "03-selection", cases, sources, anchor, argv, cwd, workers
    )
    matched = repeated_batches(
        root / "04-matched-repeat", root / "03-selection", cases, sources, argv, cwd, workers
    )
    plain = predict("05-ordinary", "B", ordinary)
    selected = predict("06-targeted", "C", targeted)
    for case in cases.keys() - selected.keys():
        selected[case] = {
            "status": "acquisition_failed",
            "result": None,
            "cost": {"model_calls": 0},
            "acquisition_status": selection[case]["status"],
        }
    for case in cases.keys() - matched.keys():
        matched[case] = {"status": "not_applicable", "result": None, "cost": {"model_calls": 0}}
    candidates = {"N": anchor, "R": repeated, "B": plain, "C": selected, "R2": matched}
    seal(root / "candidates.json", candidates)

    read_views(root / "07-blind-diagnostic", diagnostic, diagnostic_sources, argv, cwd, workers)
    admissions = admit_candidates(
        root / "08-admission",
        candidates,
        {"N": cases, "R": cases, "R2": cases, "B": ordinary, "C": targeted},
        sources,
        argv,
        cwd,
        workers,
    )
    views, source_keys = evidence_views({"N": cases, "B": ordinary, "C": targeted})
    seal(root / "evidence-view-keys.json", source_keys)
    judgments = read_views(root / "09-source-views", views, sources, argv, cwd, workers)
    strict_references = {
        lane: {case: judgments[key] for case, key in keys.items()}
        for lane, keys in source_keys.items()
    }
    references = {
        lane: {
            case: {**judgment, "answer": judgment["scope_answer"]}
            for case, judgment in rows.items()
        }
        for lane, rows in strict_references.items()
    }
    seal(root / "references-by-lane.json", references)
    preservation = historical_refs(previous, labels)
    result = evaluate(cases, labels, candidates, references, admissions, preservation)
    strict_result = evaluate(cases, labels, candidates, strict_references, admissions, preservation)
    seal(root / "evaluation.json", result)
    seal(root / "strict-reference-evaluation.json", strict_result)
    usage = physical_cost(root)
    seal(root / "physical-cost.json", usage)
    _write_report(root, result, usage)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("corpus", "output", "historical", "previous", "review-zip", "cwd"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--citation-revision", action="store_true")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    cases, sources, labels, corpus_pins = load_corpus(args.corpus)
    aliases, historical_attestation = attest_historical(args.historical, cases, labels, sources)
    review = load_target_review(args.review_zip, args.previous)
    diagnostic, diagnostic_sources = target_rows(review)
    root, cwd = args.output.resolve(), args.cwd.resolve()
    cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
    argv = native_argv(cwd)
    cli_version = subprocess.check_output([argv[0], "--version"], text=True).strip()
    operator_dir = Path(__file__).parent
    paths = sorted(operator_dir.glob("portfolio_*.py")) + sorted(operator_dir.glob("roadmap_*.py"))
    paths += [
        operator_dir / filename
        for filename in (
            "answer_specific_policy_qa_v1.py",
            "answer_specific_experiment_io.py",
            "answer_specific_review.py",
            "answer_specific_schema_presentation.py",
            "source_fidelity_review_v3.py",
            "conditionalqa_contract.py",
        )
    ]
    operator = {path.name: path.read_bytes() for path in paths}
    qualifier = "-citations-v2" if args.citation_revision else ""
    for name, content in operator.items():
        _preserve(root / ("frozen-tool" + qualifier) / "bench" / name, content)
    historical_replay = read(args.previous / "portfolio-replay-verified.json")
    seal(root / "historical-replay.json", historical_replay)
    seal(root / "historical-wire-attestation.json", historical_attestation)
    seal(root / "diagnostic-input-attestation.json", dict(review.audit))
    seal(
        root / ("registration" + qualifier + ".json"),
        {
            "case_count": len(cases),
            "diagnostic_case_count": len(diagnostic),
            "model": NATIVE_MODEL,
            "cli_version": cli_version,
            "workers": args.workers,
            "prediction_timeout": TIMEOUT,
            "argv": argv,
            "corpus_sha256": corpus_pins,
            "operator_sha256": {name: digest(content) for name, content in operator.items()},
            **(
                {
                    "prior_registration_sha256": digest((root / "registration.json").read_bytes()),
                    "projection_revision": "Preserve policy segment identity by sealed citation offsets. Keep every raw anchor request and reply unchanged.",
                }
                if args.citation_revision
                else {}
            ),
            "review_zip_sha256": digest(args.review_zip.read_bytes()),
            "old_source_preservation_sha256": digest(
                (args.previous / "historical-comparison.json").read_bytes()
            ),
            "historical_replay_sha256": digest((root / "historical-replay.json").read_bytes()),
            "policy_configs": POLICIES,
            "matched_budget": "N/R/B/C one-case first attempts; R2 repeats compactly over the selector's exact batch groups",
            "references": "two candidate-blind first readings per distinct evidence view, with scope-and-answer agreement and stricter proposition agreement recorded separately",
            "exposure": "Entire evaluation corpus is exposed development material. Published and model-judged references are scored separately.",
        },
    )
    seal(root / "public-cases.json", cases)
    seal(root / "evaluator-labels.json", labels)
    print(
        f"Preflight verified {len(cases)} registered cases; {len(diagnostic)} separate blind diagnostic packets",
        flush=True,
    )
    if not args.live:
        return
    run(
        root,
        cwd,
        argv,
        args.workers,
        cases,
        sources,
        labels,
        aliases,
        diagnostic,
        diagnostic_sources,
        args.previous,
        args.citation_revision,
    )


if __name__ == "__main__":
    main()
