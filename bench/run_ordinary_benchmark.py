#!/usr/bin/env python3
"""Replay all IDs in a corpus split on copies of current base bundles; never apply refinement."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bench.b0plus_local_eval import (
    BASE_JSON,
    FROZEN_FILES,
    ROOT,
    check_environment,
    config,
    digest,
    write_json,
)
from bench.summarize_bench_logs import VERDICT


def run(base: Path, work: Path, output: Path, split: str, timeout: float) -> int:
    base, work, output = base.resolve(), work.resolve(), output.absolute()
    if output.exists():
        raise ValueError(f"output already exists; choose a new directory: {output}")
    meta = config(base, split)
    if not meta["items"]:
        raise ValueError("corpus split is empty")
    inputs = {}
    for item in meta["items"]:
        bundle = work / item
        if bundle.is_symlink():
            raise ValueError(f"symlink bundle forbidden: {bundle}")
        for name in BASE_JSON:
            if not (bundle / name).is_file():
                raise ValueError(f"missing base input: {bundle / name}")
        for name in sorted(FROZEN_FILES):
            path = bundle / name
            if path.is_symlink():
                raise ValueError(f"symlink input forbidden: {path}")
            if path.is_file():
                inputs[f"{item}/{name}"] = digest(path)
    output.mkdir(parents=True)
    write_json(output / "run.json", {**meta, "kind": "ordinary-classical", "bundle_sha256": inputs})
    # Copy the complete cohort before invoking any mutable consume operation.
    for rel, expected in inputs.items():
        source, target = work / rel, output / "packs" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        if digest(target) != expected:
            raise ValueError(f"input changed during snapshot: {rel}")
    outcomes = {}
    logs = output / "logs"
    logs.mkdir()
    for n, item in enumerate(meta["items"], 1):
        check_environment(meta)
        command = [
            sys.executable,
            str(ROOT / "bench/arc_bench.py"),
            "--base",
            str(base),
            "--split",
            split,
            "--item",
            item,
            "--formalize-mode",
            "car_monolithic",
            "--consume-bundle",
            str(output / "packs" / item),
            "--exception-default",
            "classical",
            "--fragmentation-gate",
            "abstain",
            "--trace-dir",
            str(output / "traces"),
        ]
        print(f"[{n}/{len(meta['items'])}] {item}", flush=True)
        log = logs / f"{item}.txt"
        with log.open("w", encoding="utf-8") as file:
            try:
                completed = subprocess.run(
                    command,
                    cwd=ROOT,
                    stdout=file,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                    check=False,
                )
                rc = completed.returncode
            except subprocess.TimeoutExpired:
                rc = 124
        text = log.read_text(encoding="utf-8", errors="replace")
        outcomes[item] = {"returncode": rc, "complete": rc == 0 and bool(VERDICT.search(text))}
        write_json(logs / "process_outcomes.json", outcomes)
    for format_name, filename in (("csv", "summary.csv"), ("json", "summary.json")):
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "bench/summarize_bench_logs.py"),
                str(logs),
                "--format",
                format_name,
                "-o",
                str(output / filename),
            ],
            cwd=ROOT,
            check=True,
        )
    failed = [item for item, result in outcomes.items() if not result["complete"]]
    write_json(
        output / "completion.json",
        {
            "expected": len(meta["items"]),
            "completed": len(outcomes) - len(failed),
            "failed": failed,
        },
    )
    print(f"{len(outcomes) - len(failed)}/{len(outcomes)} complete; results: {output}")
    return int(bool(failed))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("dev", "train"), default="dev")
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    try:
        return run(args.base, args.work, args.output, args.split, args.timeout)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
