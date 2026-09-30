#!/usr/bin/env python3
"""Batch-run arc_bench.py over many items with real crash resilience.

Why this exists: the previous ad-hoc way of driving arc_bench.py over a
corpus loses items silently. Most recent observed run: 71 items attempted,
36 (51%) came back as 0-byte trace files -- syllo-35 through syllo-70, one
unbroken block, immediately following a clean, fully-completed syllo-34.
Whatever failed took the rest of the batch with it, and there's nothing in
a 0-byte file to diagnose from. A batch run that silently loses half its
items makes "did the fix work" unanswerable, not just slower to answer --
that's a bigger problem than any single item's correctness.

Design:

- Each item runs arc_bench.py in its OWN subprocess, not an in-process
  loop. arc_bench.py's main() calls sys.exit() directly in several places
  (missing LLM config, missing item, replay-dir errors, ...) -- importing
  and calling it in-process would take the whole batch down with the first
  item that hits any of those. Subprocess isolation is the simple, safe
  choice.
- stdout/stderr are captured by THIS process via subprocess.PIPE, and
  written to a per-item trace file by the parent regardless of how the
  child exited -- including on a timeout kill, where CalledProcessError /
  TimeoutExpired still carry whatever was buffered before death. This is
  deliberately independent of arc_bench.py's own --trace-dir file-writing:
  if the child gets hard-killed mid-write, its own trace file can end up
  empty or truncated, but the parent's pipe buffer already has whatever
  the child printed before dying, and this script writes that out itself.
  That's the actual fix for the 0-byte trace file problem, not just a
  detection mechanism for it.
- Every item gets a result row, no matter what happened -- crashed items
  never just vanish from the output the way they currently do.
- The final scoreboard keeps two buckets strictly separate: SCORED
  (PASS / FAIL / PASS_HEURISTIC / DEFERRED -- these already exit 0 today)
  and ATTEMPTED-BUT-UNSCORED (nonzero exit, timeout, killed by signal, or
  produced no output at all). Nobody downstream should be able to compute
  an accuracy number against a denominator that quietly excludes the
  crashes -- printing them as one combined "N/M complete" figure is
  exactly the failure mode that let 36 items disappear unnoticed.

Usage:
    python bench/batch_run.py --items syllo-35,syllo-36,syllo-37
    python bench/batch_run.py --item-range syllo:0:70
    python bench/batch_run.py --base ./ConditionalQA-master/v1_0 --split dev \\
        --item-range dev:0:34 --replay-dir ./traces/some-run --jobs 4

Anything after `--` is passed through verbatim to every arc_bench.py
invocation (e.g. `-- --formalize-mode preprocess --model llama3.1:latest`).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_ARC_BENCH = Path(__file__).resolve().parent / "arc_bench.py"

# Matches arc_bench.py's exact verdict line, e.g.:
#   "  PASS  verdict: yes  —  item dev-N"
#   "  DEFERRED  verdict: abstain  —  item syllo-8"
# _c() only adds ANSI color codes when stdout.isatty(); a piped subprocess
# never is, so the captured text is always plain -- no ANSI stripping needed.
_VERDICT_RE = re.compile(
    r"^\s*(PASS_HEURISTIC|PASS|FAIL|DEFERRED)\s+verdict:\s+(\S.*?)\s+—\s+item\s+(\S+)\s*$",
    re.MULTILINE,
)
# Matches the scoring line directly under it. Binary gold renders a
# confusion-matrix label; non-binary gold renders a general comparison label.
_GROUND_TRUTH_RE = re.compile(
    r"^\s*Ground truth:\s*(.*?)\s*→\s*(.*?)\s*$",
    re.MULTILINE,
)
_SCORE_RE = re.compile(r"^\s*Score\s*:\s*(\S+)\s*$", re.MULTILINE)


@dataclass
class ItemOutcome:
    """Result of classifying one subprocess run. Pure data -- no I/O here,
    see classify_result() below for the pure classification logic this
    carries, and run_one_item() for the subprocess plumbing that produces
    the inputs to it.
    """

    item_id: str
    bucket: str  # "scored" | "unscored"
    # scored fields (bucket == "scored")
    verdict: str | None = None  # PASS / FAIL / PASS_HEURISTIC / DEFERRED
    verdict_word: str | None = None  # "yes" / "no" / "abstain" / ...
    ground_truth: str | None = None
    scoring_label: str | None = None  # human-readable comparison text
    evaluation_code: str | None = None  # TP/FP/TN/FN/ABSTAIN/MISMATCH/UNSCORED
    # unscored fields (bucket == "unscored")
    reason: str | None = None  # "timeout" | "nonzero_exit" | "zero_output" | "no_verdict_found"
    returncode: int | None = None
    signal: int | None = None  # set when returncode < 0 (killed by signal N on POSIX)
    stderr_tail: str = ""
    # always present
    wall_seconds: float = 0.0
    stdout_bytes: int = 0
    stderr_bytes: int = 0


def classify_result(
    item_id: str,
    *,
    returncode: int | None,
    stdout: str,
    stderr: str,
    timed_out: bool,
    wall_seconds: float,
) -> ItemOutcome:
    """Pure classification: subprocess result -> ItemOutcome.

    No subprocess calls, no file I/O -- this is the piece that actually
    needs to be correct, and the piece that's cheap to test exhaustively
    without spawning anything.

    Priority, matching the brief's bucket rule exactly:
      1. timeout                        -> unscored, regardless of anything else
      2. no output at all               -> unscored ("zero_output") -- checked
         BEFORE returncode, since this is exactly the symptom that a naive
         exit-code-only check misses (a hard kill can leave a clean-looking
         but empty result)
      3. returncode != 0 (incl. killed by signal, i.e. returncode < 0 on
         POSIX)                         -> unscored ("nonzero_exit"), even
         if some verdict-shaped text happens to appear in partial output
      4. returncode == 0, has output, verdict line found -> scored
      5. returncode == 0, has output, NO verdict line found -> unscored
         ("no_verdict_found") -- completed cleanly but printed nothing
         recognizable; safer to flag than to silently assume success
    """
    stdout_bytes = len(stdout.encode("utf-8", errors="replace"))
    stderr_bytes = len(stderr.encode("utf-8", errors="replace"))
    stderr_tail = stderr[-2000:]

    if timed_out:
        return ItemOutcome(
            item_id=item_id, bucket="unscored", reason="timeout",
            returncode=returncode, stderr_tail=stderr_tail,
            wall_seconds=wall_seconds, stdout_bytes=stdout_bytes, stderr_bytes=stderr_bytes,
        )

    if stdout_bytes == 0 and stderr_bytes == 0:
        return ItemOutcome(
            item_id=item_id, bucket="unscored", reason="zero_output",
            returncode=returncode,
            signal=-returncode if returncode is not None and returncode < 0 else None,
            stderr_tail=stderr_tail,
            wall_seconds=wall_seconds, stdout_bytes=stdout_bytes, stderr_bytes=stderr_bytes,
        )

    if returncode != 0:
        return ItemOutcome(
            item_id=item_id, bucket="unscored", reason="nonzero_exit",
            returncode=returncode,
            signal=-returncode if returncode is not None and returncode < 0 else None,
            stderr_tail=stderr_tail,
            wall_seconds=wall_seconds, stdout_bytes=stdout_bytes, stderr_bytes=stderr_bytes,
        )

    verdict_match = _VERDICT_RE.search(stdout)
    if verdict_match is None:
        return ItemOutcome(
            item_id=item_id, bucket="unscored", reason="no_verdict_found",
            returncode=returncode, stderr_tail=stderr_tail,
            wall_seconds=wall_seconds, stdout_bytes=stdout_bytes, stderr_bytes=stderr_bytes,
        )

    verdict, verdict_word, _matched_item = verdict_match.groups()
    ground_truth = None
    scoring_label = None
    evaluation_code = None
    gt_match = _GROUND_TRUTH_RE.search(stdout, verdict_match.end())
    if gt_match:
        ground_truth, scoring_label = gt_match.group(1), gt_match.group(2)
    score_match = _SCORE_RE.search(stdout, verdict_match.end())
    if score_match:
        evaluation_code = score_match.group(1)

    return ItemOutcome(
        item_id=item_id, bucket="scored",
        verdict=verdict, verdict_word=verdict_word,
        ground_truth=ground_truth, scoring_label=scoring_label,
        evaluation_code=evaluation_code,
        returncode=returncode,
        wall_seconds=wall_seconds, stdout_bytes=stdout_bytes, stderr_bytes=stderr_bytes,
    )


def run_one_item(
    item_id: str,
    *,
    arc_bench_path: Path,
    common_args: list[str],
    extra_args: list[str],
    timeout_seconds: float,
    trace_out_dir: Path,
) -> ItemOutcome:
    """Run one item as a subprocess, capture everything, write the raw
    trace regardless of outcome, and classify it via classify_result().
    """
    cmd = [sys.executable, str(arc_bench_path), "--item", item_id, *common_args, *extra_args]
    start = time.monotonic()
    stdout, stderr = "", ""
    returncode: int | None = None
    timed_out = False
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout_seconds,
            cwd=str(_REPO_ROOT),
        )
        stdout, stderr, returncode = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        # Partial output captured before the kill -- exactly the data a
        # naive "just check returncode" runner would throw away.
        stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else (exc.stdout or b"").decode("utf-8", errors="replace")
        stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else (exc.stderr or b"").decode("utf-8", errors="replace")
    wall_seconds = time.monotonic() - start

    trace_out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = trace_out_dir / f"{item_id}.txt"
    header = (
        f"# item={item_id} returncode={returncode} timed_out={timed_out} "
        f"wall_seconds={wall_seconds:.2f}\n# cmd: {' '.join(cmd)}\n"
        f"{'=' * 72}\n"
    )
    trace_path.write_text(
        header + stdout + ("\n\n----- stderr -----\n" + stderr if stderr else ""),
        encoding="utf-8",
    )

    return classify_result(
        item_id, returncode=returncode, stdout=stdout, stderr=stderr,
        timed_out=timed_out, wall_seconds=wall_seconds,
    )


def enumerate_items(args: argparse.Namespace) -> list[str]:
    if args.items:
        return [i.strip() for i in args.items.split(",") if i.strip()]
    if args.item_range:
        prefix, start, end = args.item_range.split(":")
        return [f"{prefix}-{i}" for i in range(int(start), int(end) + 1)]
    # Fall back to every item in the loaded split file (mirrors arc_bench.py's
    # own load_split -- kept import-free here since this script must stay
    # runnable even when the app package isn't importable, e.g. to at least
    # report an environment problem instead of crashing before enumeration).
    split_path = Path(args.base) / f"{args.split}.json"
    if not split_path.is_file():
        sys.exit(
            f"ERROR: no --items or --item-range given, and {split_path} not found "
            "to enumerate from."
        )
    with split_path.open(encoding="utf-8") as f:
        return [i["id"] for i in json.load(f)]


def _resolve_extra_args(argv: list[str]) -> tuple[list[str], list[str]]:
    """Split argv on a bare `--`: everything after it is passed through
    verbatim to arc_bench.py, everything before is this script's own args.
    """
    if "--" in argv:
        idx = argv.index("--")
        return argv[:idx], argv[idx + 1 :]
    return argv, []


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--base", default="./ConditionalQA-master/v1_0",
                        help="Passed through to arc_bench.py as --base.")
    parser.add_argument("--split", choices=["dev", "train"], default="dev",
                        help="Passed through to arc_bench.py as --split.")
    parser.add_argument("--items", default=None,
                        help="Comma-separated explicit item ids, e.g. syllo-35,syllo-36.")
    parser.add_argument("--item-range", default=None,
                        help="PREFIX:START:END, e.g. syllo:35:70 -> syllo-35 .. syllo-70 inclusive.")
    parser.add_argument("--replay-dir", default=None,
                        help="Passed through to arc_bench.py as --replay-dir (per item, if a "
                             "directory named <replay-dir>/<item-id> exists there; otherwise "
                             "the given path is passed through unchanged for every item).")
    parser.add_argument("--arc-bench", default=str(_DEFAULT_ARC_BENCH),
                        help="Path to the script to invoke per item (default: sibling arc_bench.py; "
                             "overridable for testing against a stand-in).")
    parser.add_argument("--timeout", type=float, default=300.0,
                        help="Per-item wall-clock timeout in seconds (default: 300).")
    parser.add_argument("--jobs", type=int, default=1,
                        help="Number of items to run concurrently (default: 1, sequential).")
    parser.add_argument("--out-dir", default=None,
                        help="Output directory for per-item traces + the scoreboard "
                             "(default: bench/batch_runs/<UTC timestamp>).")
    parser.add_argument("--resume", action="store_true",
                        help="Skip items that already have a trace file in --out-dir.")
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = sys.argv[1:] if argv is None else argv
    own_argv, extra_args = _resolve_extra_args(raw_argv)
    parser = build_arg_parser()
    args = parser.parse_args(own_argv)

    arc_bench_path = Path(args.arc_bench).resolve()
    if not arc_bench_path.is_file():
        sys.exit(f"ERROR: --arc-bench path not found: {arc_bench_path}")

    out_dir = (
        Path(args.out_dir) if args.out_dir
        else _REPO_ROOT / "bench" / "batch_runs" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    items = enumerate_items(args)
    if args.resume:
        items = [i for i in items if not (out_dir / f"{i}.txt").is_file()]

    common_args = ["--base", args.base, "--split", args.split]
    if args.replay_dir:
        common_args += ["--replay-dir", args.replay_dir]

    print(f"batch_run: {len(items)} item(s), jobs={args.jobs}, timeout={args.timeout}s, "
          f"out_dir={out_dir}")

    outcomes: list[ItemOutcome] = []

    def _run(item_id: str) -> ItemOutcome:
        return run_one_item(
            item_id,
            arc_bench_path=arc_bench_path,
            common_args=common_args,
            extra_args=extra_args,
            timeout_seconds=args.timeout,
            trace_out_dir=out_dir,
        )

    if args.jobs <= 1:
        for item_id in items:
            outcome = _run(item_id)
            outcomes.append(outcome)
            _print_progress(outcome)
    else:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(_run, item_id): item_id for item_id in items}
            for fut in as_completed(futures):
                outcome = fut.result()
                outcomes.append(outcome)
                _print_progress(outcome)

    _write_scoreboard(outcomes, out_dir)
    _print_scoreboard(outcomes, out_dir)
    return 0


def _confusion_code(verdict: str | None, ground_truth: str | None) -> str | None:
    """Return TP/FP/TN/FN for committed yes/no decisions only."""
    gt = (ground_truth or "").strip().lower()
    if gt not in ("yes", "no"):
        return None
    v = "PASS" if verdict == "PASS_HEURISTIC" else verdict
    return {
        ("PASS", "yes"): "TP",
        ("PASS", "no"): "FP",
        ("FAIL", "no"): "TN",
        ("FAIL", "yes"): "FN",
    }.get((v, gt))


def _score_code(verdict: str | None, ground_truth: str | None) -> str:
    cm = _confusion_code(verdict, ground_truth)
    if cm is not None:
        return cm
    if (ground_truth or "").strip().lower() in ("yes", "no") and verdict == "DEFERRED":
        return "ABSTAIN"
    return "UNSCORED"


def _print_progress(o: ItemOutcome) -> None:
    if o.bucket == "scored":
        print(f"  [{o.item_id}] scored: {o.verdict} ({o.verdict_word}) "
              f"[{o.wall_seconds:.1f}s]")
    else:
        sig = f" signal={o.signal}" if o.signal else ""
        print(f"  [{o.item_id}] UNSCORED: {o.reason}{sig} "
              f"returncode={o.returncode} [{o.wall_seconds:.1f}s]")


def _write_scoreboard(outcomes: list[ItemOutcome], out_dir: Path) -> None:
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "total_attempted": len(outcomes),
        "scored": [
            {
                "item_id": o.item_id, "verdict": o.verdict, "verdict_word": o.verdict_word,
                "ground_truth": o.ground_truth, "scoring_label": o.scoring_label,
                "score_code": _score_code(o.verdict, o.ground_truth),
                "confusion_matrix": _confusion_code(o.verdict, o.ground_truth),
                "wall_seconds": o.wall_seconds,
            }
            for o in outcomes if o.bucket == "scored"
        ],
        "unscored": [
            {
                "item_id": o.item_id, "reason": o.reason, "returncode": o.returncode,
                "signal": o.signal, "wall_seconds": o.wall_seconds,
                "stdout_bytes": o.stdout_bytes, "stderr_bytes": o.stderr_bytes,
                "stderr_tail": o.stderr_tail,
            }
            for o in outcomes if o.bucket == "unscored"
        ],
    }
    (out_dir / "scoreboard.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _print_scoreboard(outcomes: list[ItemOutcome], out_dir: Path) -> None:
    scored = [o for o in outcomes if o.bucket == "scored"]
    unscored = [o for o in outcomes if o.bucket == "unscored"]

    print()
    print("=" * 72)
    print(f"TOTAL ATTEMPTED: {len(outcomes)}")
    print(f"  scored:   {len(scored)}")
    print(f"  unscored: {len(unscored)}   <-- NOT included in any accuracy figure below")
    print("=" * 72)

    if unscored:
        by_reason: dict[str, int] = {}
        for o in unscored:
            by_reason[o.reason or "unknown"] = by_reason.get(o.reason or "unknown", 0) + 1
        print("\nUnscored breakdown:")
        for reason, count in sorted(by_reason.items(), key=lambda kv: -kv[1]):
            print(f"  {reason}: {count}")
        print(f"\nUnscored item ids: {', '.join(o.item_id for o in unscored)}")

    if scored:
        by_label: dict[str, int] = {}
        for o in scored:
            key = o.scoring_label or f"(no ground truth / {o.verdict})"
            by_label[key] = by_label.get(key, 0) + 1
        print("\nScored breakdown:")
        for label, count in sorted(by_label.items(), key=lambda kv: -kv[1]):
            print(f"  {label}: {count}")
        by_code: dict[str, int] = {}
        for o in scored:
            code = o.evaluation_code or "(missing)"
            by_code[code] = by_code.get(code, 0) + 1
        print("\nEvaluation codes:")
        for code, count in sorted(by_code.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"  {code}: {count}")

        # Confusion-matrix accounting uses committed binary decisions only.
        # DEFERRED is an abstention, never a TN, regardless of whether gold is "no".
        yes_no = [o for o in scored if (o.ground_truth or "").strip().lower() in ("yes", "no")]
        counts = {"TP": 0, "FP": 0, "TN": 0, "FN": 0}
        abstentions: list[ItemOutcome] = []
        for o in yes_no:
            code = _confusion_code(o.verdict, o.ground_truth)
            if code is None:
                if o.verdict == "DEFERRED":
                    abstentions.append(o)
                continue
            counts[code] += 1

        committed_n = sum(counts.values())
        if yes_no:
            print(
                "\nCommitted confusion matrix: "
                f"TP={counts['TP']}  FP={counts['FP']}  "
                f"TN={counts['TN']}  FN={counts['FN']}"
            )
            print(f"  abstentions on yes/no gold: {len(abstentions)}")
            if committed_n:
                correct_n = counts["TP"] + counts["TN"]
                pct = 100.0 * correct_n / committed_n
                print(
                    "Committed accuracy (abstentions excluded): "
                    f"{correct_n}/{committed_n} ({pct:.1f}%)"
                )
            print(
                f"(of {len(outcomes)} attempted total -- {len(unscored)} process-unscored "
                f"+ {len(scored) - len(yes_no)} non-binary-gold "
                f"+ {len(abstentions)} abstentions excluded from committed accuracy)"
            )

    print(f"\nFull scoreboard: {out_dir / 'scoreboard.json'}")
    print(f"Per-item traces: {out_dir}/<item-id>.txt")


if __name__ == "__main__":
    sys.exit(main())
