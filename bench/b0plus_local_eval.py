#!/usr/bin/env python3
"""Operator-only B0+ experiment: emit, advance, freeze, replay, report.

No LLM is called by this tool. The operator fills CAR and Phase-2 JSON packs
using separate external model sessions. Neither gold answers nor previous
benchmarks are passed to the model. Replay uses identical frozen phase fills in
both exception modes, each in its own COPY because arc_bench mutates manifests.

Run ``python bench/b0plus_local_eval.py --help`` and see docs/b0plus_local_run.md.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "bench" / "arc_bench.py"
SUMMARIZER = ROOT / "bench" / "summarize_bench_logs.py"
BASE_JSON = ("formalize_car.json", "scenario.json", "question.json", "manifest.json")
# Preserve explicitly supplied secondary responses: silently dropping a negative
# semantic audit would change the answer protocol. Research previews are excluded.
REPLAY_PHASES = (
    "formalize_car",
    "scenario",
    "question",
    "formalize_car_repair",
    "scenario_repair",
    "question_repair",
    "scenario_sink_repair",
    "scenario_semantic_audit",
    "question_semantic_audit",
)
FROZEN_FILES = {"manifest.json"} | {
    f"{p}{suffix}" for p in REPLAY_PHASES for suffix in (".json", ".prompt.txt")
}
VALID_SCORES = {"TP", "TN", "FP", "FN", "ABSTAIN"}


def source_files() -> list[str]:
    """Capture the whole implementation, including additions and deletions."""
    paths = [
        p
        for folder in ("backend", "bench", "scripts", "research")
        for p in (ROOT / folder).rglob("*.py")
        if "__pycache__" not in p.parts
    ]
    paths.extend(
        ROOT / name
        for name in (
            "pyproject.toml",
            "requirements.txt",
            "bench/policy_vocab.json",
            "docs/b0plus_sep15_decision_drivers.md",
        )
    )
    return sorted(p.relative_to(ROOT).as_posix() for p in paths)


def runtime_versions() -> dict[str, str | None]:
    result: dict[str, str | None] = {"python": platform.python_version()}
    for package in ("pydantic", "z3-solver", "cvc5"):
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            result[package] = None
    return result


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def corpus_rows(base: Path, split: str) -> list[dict[str, Any]]:
    rows = json.loads((base / f"{split}.json").read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("corpus split must be a JSON array")
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)) or any(
        not isinstance(i, str) or not re.fullmatch(rf"{split}-\d+", i) for i in ids
    ):
        raise ValueError("corpus item ids are not unique or well-formed")
    return rows


def binary_gold(item: dict) -> str | None:
    if item.get("not_answerable"):
        return None
    answers = item.get("answers") or []
    if not answers:
        return None
    raw = answers[0]
    # The normal benchmark uses answers[0][0] when answers exist.
    first = raw[0] if isinstance(raw, (list, tuple)) and raw else raw
    label = re.sub(r"<[^>]+>", "", str(first)).strip().lower()
    return label if label in {"yes", "no"} else None


def config(base: Path, split: str) -> dict[str, Any]:
    rows = corpus_rows(base, split)
    return {
        "base": str(base.resolve()),
        "split": split,
        "items": [r["id"] for r in rows],
        "binary": {r["id"]: binary_gold(r) for r in rows if binary_gold(r)},
        "source_manifest_version": 2,
        "runtime": runtime_versions(),
        "protocol": "offline-bundle-replay; supplied-secondary-responses-preserved",
        "source_sha256": {p: digest(ROOT / p) for p in source_files()},
        "corpus_sha256": {
            p: digest(base / p) for p in [f"{split}.json", "documents.json"] if (base / p).is_file()
        },
    }


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )


def load_meta(dest: Path) -> dict:
    meta = dest / "run.json"
    if not meta.exists():
        raise ValueError(f"run not initialized: {meta}; use init")
    return json.loads(meta.read_text(encoding="utf-8"))


def check_environment(meta: dict, *, check_sources: bool = True) -> None:
    for filename, expected in meta["corpus_sha256"].items():
        source = Path(meta["base"]) / filename
        if not source.is_file() or digest(source) != expected:
            raise ValueError(f"corpus data changed: {source}")
    if check_sources:
        if meta.get("source_manifest_version") == 2:
            if set(meta["source_sha256"]) != set(source_files()):
                raise ValueError(
                    "source file set changed since initialization; start a new experiment"
                )
            if meta["runtime"] != runtime_versions():
                raise ValueError(
                    "runtime versions changed since initialization; start a new experiment"
                )
        for filename, expected in meta["source_sha256"].items():
            if digest(ROOT / filename) != expected:
                raise ValueError(
                    f"source changed since initialization: {filename}; restart a new experiment"
                )


def run_stage(cmd: list[str], log: Path) -> bool:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as file:
        result = subprocess.run(
            [sys.executable, str(RUNNER), *cmd],
            cwd=ROOT,
            stdout=file,
            stderr=subprocess.STDOUT,
            check=False,
        )
    return result.returncode == 0


def is_filled(path: Path) -> bool:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(obj, dict) and bool(obj) and obj.get("_fill_me") is not True


def init(args: argparse.Namespace) -> None:
    dest = args.root.resolve()
    if dest.exists():
        raise ValueError(f"refusing to initialize existing directory: {dest}")
    metadata = config(args.base, args.split)
    dest.mkdir(parents=True)
    write_json(dest / "run.json", metadata)
    print(f"Initialized {dest}: {len(metadata['items'])} items, {len(metadata['binary'])} binary.")
    if args.split == "dev" and len(metadata["binary"]) != 143:
        print("WARNING: dev binary count differs from archived 143; investigate corpus version.")


def emit(args: argparse.Namespace) -> None:
    dest = args.root.resolve()
    meta = load_meta(dest)
    check_environment(meta)
    failures = []
    for n, item in enumerate(meta["items"], 1):
        bundle = dest / "packs" / item
        if bundle.exists():
            if not all(
                (bundle / name).is_file()
                for name in ("manifest.json", "formalize_car.prompt.txt", "formalize_car.json")
            ):
                raise ValueError(
                    f"incomplete prior emission: {bundle}; inspect stage_logs or use a new root"
                )
            print(f"[{n}/{len(meta['items'])}] {item}: already exists; not rewriting")
            continue
        print(f"[{n}/{len(meta['items'])}] {item}: emitting CAR", flush=True)
        if not run_stage(
            [
                "--base",
                meta["base"],
                "--split",
                meta["split"],
                "--item",
                item,
                "--formalize-mode",
                "car_monolithic",
                "--emit-bundle",
                str(bundle),
            ],
            dest / "stage_logs" / f"{item}-emit.txt",
        ):
            failures.append(item)
    if failures:
        raise RuntimeError(f"CAR emit failed: {', '.join(failures)}; see stage_logs/")
    print("Fill each packs/<id>/formalize_car.json from its isolated prompt (no gold data).")


def advance(args: argparse.Namespace) -> None:
    dest = args.root.resolve()
    meta = load_meta(dest)
    check_environment(meta)
    missing, failures = [], []
    for n, item in enumerate(meta["items"], 1):
        bundle = dest / "packs" / item
        if not is_filled(bundle / "formalize_car.json"):
            missing.append(item)
            continue
        # Always let the runner recheck dependencies. Existing prompt paths do
        # not establish that they were built from the current CAR contents.
        print(f"[{n}/{len(meta['items'])}] {item}: advancing Phase-2 packs", flush=True)
        if not run_stage(
            [
                "--base",
                meta["base"],
                "--split",
                meta["split"],
                "--item",
                item,
                "--formalize-mode",
                "car_monolithic",
                "--advance-bundle",
                str(bundle),
                "--car-preflight", getattr(args, "car_preflight", "report"),
            ],
            dest / "stage_logs" / f"{item}-advance.txt",
        ):
            failures.append(item)
    print(f"CAR fills missing: {len(missing)}; Phase-2 advance errors: {len(failures)}")
    if missing or failures:
        raise RuntimeError("Complete all CAR fills before freezing; see stage_logs for errors")
    print("Fill each scenario.json and question.json from its own prompt, without oracle evidence.")


def freeze(args: argparse.Namespace) -> None:
    dest = args.root.resolve()
    meta = load_meta(dest)
    check_environment(meta)
    frozen = dest / "frozen"
    if frozen.exists():
        raise ValueError("frozen snapshot exists; never overwrite a comparison input")
    hashes: dict[str, str] = {}
    for item in meta["items"]:
        bundle = dest / "packs" / item
        for name in BASE_JSON:
            path = bundle / name
            if not is_filled(path):
                raise ValueError(f"missing/placeholder/invalid JSON: {path}")
        # Bind only the base phase files, prompts, and required manifests. Never
        # replay refinement artifacts from any earlier experiment or generation.
        for path in bundle.iterdir():
            if path.is_symlink():
                raise ValueError(f"symlink forbidden in frozen input: {path}")
            if path.is_file() and path.name in FROZEN_FILES:
                rel = f"{item}/{path.name}"
                hashes[rel] = digest(path)
    frozen.mkdir(parents=True)
    for rel in hashes:
        source = dest / "packs" / rel
        target = frozen / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    freeze_data = {
        "files": hashes,
        "source_sha256": meta["source_sha256"],
        "corpus_sha256": meta["corpus_sha256"],
        "item_count": len(meta["items"]),
        "split": meta["split"],
    }
    write_json(dest / "freeze_manifest.json", freeze_data)
    print(f"Frozen {len(meta['items'])} items and {len(hashes)} files. Do not edit frozen/.")


def verify_frozen(dest: Path, meta: dict) -> dict:
    check_environment(meta)
    manifest = json.loads((dest / "freeze_manifest.json").read_text(encoding="utf-8"))
    frozen = dest / "frozen"
    if frozen.is_symlink() or any(p.is_symlink() for p in frozen.rglob("*")):
        raise ValueError("symlink forbidden in frozen input")
    if {p.name for p in frozen.iterdir()} != set(meta["items"]):
        raise ValueError("frozen snapshot item set changed")
    if any(not p.is_file() for item in meta["items"] for p in (frozen / item).iterdir()):
        raise ValueError("unexpected directory in frozen bundle")
    if set(manifest["files"]) != {
        f"{i}/{p.name}"
        for i in meta["items"]
        for p in (dest / "frozen" / i).iterdir()
        if p.is_file()
    }:
        raise ValueError("frozen snapshot file set changed")
    for name, expected in manifest["files"].items():
        if digest(dest / "frozen" / name) != expected:
            raise ValueError(f"frozen input was modified: {name}")
    return manifest


def replay(args: argparse.Namespace) -> None:
    dest = args.root.resolve()
    meta = load_meta(dest)
    verify_frozen(dest, meta)
    modes = ["classical", "normal-case"] if args.mode == "both" else [args.mode]
    for mode in modes:
        run_dir = dest / "runs" / mode
        config_path = run_dir / "settings.json"
        settings = {
            "exception_default": mode,
            "fragmentation_gate": args.fragmentation_gate,
            "runner": "bench/arc_bench.py --consume-bundle --formalize-mode car_monolithic",
            "source_sha256": meta["source_sha256"],
            "corpus_sha256": meta["corpus_sha256"],
        }
        if config_path.is_file():
            if json.loads(config_path.read_text(encoding="utf-8")) != settings:
                raise ValueError(
                    f"{mode} run settings differ from previous attempt; use new --root"
                )
            if not args.resume:
                raise ValueError(f"{run_dir} already exists; use --resume for unfinished items")
        else:
            if run_dir.exists():
                raise ValueError(
                    f"{run_dir} exists without settings; refusing to merge experiments"
                )
            write_json(config_path, settings)
        failed: list[str] = []
        for n, item in enumerate(meta["items"], 1):
            log = run_dir / "logs" / f"{item}.txt"
            if args.resume and log.is_file() and (run_dir / "success" / item).exists():
                continue
            bundle = run_dir / "packs" / item
            if bundle.exists():
                shutil.rmtree(bundle)
            shutil.copytree(dest / "frozen" / item, bundle)
            print(f"[{mode} {n}/{len(meta['items'])}] {item}", flush=True)
            ok = run_stage(
                [
                    "--base",
                    meta["base"],
                    "--split",
                    meta["split"],
                    "--item",
                    item,
                    "--formalize-mode",
                    "car_monolithic",
                    "--consume-bundle",
                    str(bundle),
                    "--exception-default",
                    mode,
                    "--fragmentation-gate",
                    args.fragmentation_gate,
                    "--trace-dir",
                    str(run_dir / "traces"),
                ],
                log,
            )
            text = log.read_text(encoding="utf-8", errors="replace")
            if ok and re.search(r"\b(?:PASS|FAIL|DEFERRED)\s+verdict\s*:", text):
                marker = run_dir / "success" / item
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text("ok\n", encoding="utf-8")
            else:
                failed.append(item)
        summarize(run_dir)
        if failed:
            print(
                f"ERROR: {mode}: {len(failed)} unsuccessful/incomplete item(s): {', '.join(failed)}"
            )
            raise RuntimeError("replay incomplete; rerun with --resume after resolving environment")
    print(
        "Paired replay complete. Run report to compare modes against the archived B0 decision table."
    )


def summarize(run_dir: Path) -> None:
    log_dir = run_dir / "logs"
    if not log_dir.is_dir():
        return
    subprocess.run(
        [sys.executable, str(SUMMARIZER), str(log_dir), "-o", str(run_dir / "summary.csv")],
        cwd=ROOT,
        check=True,
    )
    with (run_dir / "summary.txt").open("w", encoding="utf-8") as file:
        subprocess.run(
            [sys.executable, str(SUMMARIZER), str(log_dir), "--format", "table"],
            cwd=ROOT,
            check=True,
            stdout=file,
        )


def b0_from_doc(path: Path) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\|\s*`(dev-\d+)`\s*\|\s*(TP|TN|FP|FN)\s*\|\s*([^|]+)\|", line)
        if match:
            item, score, driver = match.groups()
            if item in rows:
                raise ValueError(f"duplicate baseline item: {item}")
            rows[item] = {"score": score, "driver": driver.strip()}
    if collections.Counter(v["score"] for v in rows.values()) != {"TP": 30, "TN": 3, "FP": 4}:
        raise ValueError("B0 appendix does not reconstruct archived 30/3/4/0 baseline")
    return rows


def get_assumptions(log_path: Path, score: str) -> str:
    text = log_path.read_text(encoding="utf-8", errors="replace")
    lines = re.findall(r"^\s*Assumptions\s*:\s*(exception_default=[^\n]+)", text, flags=re.M)
    if score in {"TP", "TN", "FP", "FN"} and not lines:
        raise ValueError(f"committed answer has no assumption provenance in {log_path}")
    return lines[-1] if lines else ""


def load_results(path: Path, gold: dict[str, str]) -> dict[str, dict]:
    if not path.is_file():
        raise ValueError(f"missing replay summary {path}")
    rows = list(csv.DictReader(path.open(encoding="utf-8", newline="")))
    if len(rows) != len({r["item"] for r in rows}):
        raise ValueError(f"duplicate IDs in {path}")
    data = {r["item"]: r for r in rows if r["item"] in gold}
    if set(data) != set(gold):
        raise ValueError(f"missing binary items in {path}: {sorted(set(gold) - set(data))[:10]}")
    for item, row in data.items():
        value = row.get("score", "").strip().upper()
        if value not in VALID_SCORES:
            raise ValueError(f"missing/invalid score for {item} in {path}: {value!r}")
        if row.get("gold", "").lower() != gold[item]:
            raise ValueError(f"gold differs for {item}: {row.get('gold')!r} vs {gold[item]!r}")
    return data


def counts(data: dict[str, str], total: int) -> dict[str, Any]:
    c = collections.Counter(data.values())
    committed = sum(c.get(k, 0) for k in ("TP", "TN", "FP", "FN"))
    correct = c["TP"] + c["TN"]
    return {
        **{k: c.get(k, 0) for k in ("TP", "TN", "FP", "FN", "ABSTAIN")},
        "total_binary": total,
        "committed": committed,
        "correct": correct,
        "coverage": round(committed / total, 6),
        "selective_accuracy": round(correct / committed, 6) if committed else None,
        "strict_accuracy": round(correct / total, 6),
    }


def report(args: argparse.Namespace) -> None:
    dest = args.root.resolve()
    meta = load_meta(dest)
    verify_frozen(dest, meta)
    gold: dict[str, str] = meta["binary"]
    if meta["split"] != "dev":
        raise ValueError("historical B0 comparator is the dev split; report separately for train")
    historical = b0_from_doc(ROOT / "docs" / "b0plus_sep15_decision_drivers.md")
    diagnostic_cohort = (Path(meta["base"]) / "cohort_ids.txt").is_file()
    if diagnostic_cohort:
        # A predeclared subset is a diagnostic experiment, not a new estimate
        # of full benchmark precision. Only compare historical items inside it.
        historical = {i: row for i, row in historical.items() if i in gold}
    elif set(historical) - set(gold):
        raise ValueError("B0 IDs are not in the current binary slice; wrong corpus version")
    historical_fp_ids = {i for i, r in historical.items() if r["score"] == "FP"}
    baselines = {item: historical.get(item, {"score": "ABSTAIN"})["score"] for item in gold}
    classical = load_results(dest / "runs" / "classical" / "summary.csv", gold)
    normal = load_results(dest / "runs" / "normal-case" / "summary.csv", gold)
    classic_sc = {i: row["score"].upper() for i, row in classical.items()}
    normal_sc = {i: row["score"].upper() for i, row in normal.items()}
    assumption_tags = {
        mode: {
            i: get_assumptions(dest / "runs" / mode / "logs" / f"{i}.txt", score_map[i])
            for i in gold
        }
        for mode, score_map in (("classical", classic_sc), ("normal-case", normal_sc))
    }
    data = []
    for item in sorted(gold, key=lambda x: int(x.split("-")[1])):
        b0 = baselines[item]
        a = classic_sc[item]
        b = normal_sc[item]
        data.append(
            {
                "item": item,
                "gold": gold[item],
                "b0_score": b0,
                "classical_score": a,
                "normal_case_score": b,
                "b0_driver": historical.get(item, {}).get("driver", "uncommitted"),
                "b0_fp": item in historical_fp_ids,
                "classical_finding": classical[item]["finding"],
                "normal_case_finding": normal[item]["finding"],
                "classical_assumptions": assumption_tags["classical"][item],
                "normal_case_assumptions": assumption_tags["normal-case"][item],
                "classical_committed_changed": (b0 in {"TP", "TN", "FP", "FN"})
                != (a in {"TP", "TN", "FP", "FN"}),
                "normal_case_committed_changed": (b0 in {"TP", "TN", "FP", "FN"})
                != (b in {"TP", "TN", "FP", "FN"}),
                "classical_transition": f"{b0}->{a}",
                "normal_case_transition": f"{b0}->{b}",
            }
        )
    out = dest / "analysis"
    out.mkdir(exist_ok=True)
    with (out / "transitions.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)
    stats = {
        "B0_archived": counts(baselines, len(gold)),
        "B0plus_classical": counts(classic_sc, len(gold)),
        "B0plus_normal_case": counts(normal_sc, len(gold)),
        "classical_finding_histogram": dict(
            collections.Counter(r["finding"] for r in classical.values())
        ),
        "normal_case_finding_histogram": dict(
            collections.Counter(r["finding"] for r in normal.values())
        ),
        "committed_assumptions": {
            mode: dict(
                collections.Counter(
                    "nonempty_assumed_absent"
                    if re.search(r"assumed_absent=\{[^}]+\}", tag)
                    else "empty_assumed_absent"
                    for i, tag in assumption_tags[mode].items()
                    if (classic_sc if mode == "classical" else normal_sc)[i]
                    in {"TP", "TN", "FP", "FN"}
                )
            )
            for mode in ("classical", "normal-case")
        },
        "b0_fps": {
            i: {"classical": classic_sc[i], "normal_case": normal_sc[i]}
            for i in sorted(historical_fp_ids)
        },
        "historical_tp_by_driver": {
            label: {
                "total": len(ids),
                "classical": dict(collections.Counter(classic_sc[i] for i in ids)),
                "normal_case": dict(collections.Counter(normal_sc[i] for i in ids)),
            }
            for label, ids in {
                "scenario_dependent": [
                    i
                    for i, r in historical.items()
                    if r["score"] == "TP" and r["driver"].startswith("scenario")
                ],
                "policy_only": [
                    i
                    for i, r in historical.items()
                    if r["score"] == "TP" and r["driver"].startswith("policy")
                ],
            }.items()
        },
        "paired_transition_classical": dict(
            collections.Counter(row["classical_transition"] for row in data)
        ),
        "paired_transition_normal_case": dict(
            collections.Counter(row["normal_case_transition"] for row in data)
        ),
        "note": "B0 historical decisions reconstructed from archived decision-driver appendix; all 106 other binary items classified ABSTAIN. Solver findings and assumptions are reported only for B0+ runs. normal-case is diagnostic, not soundness-equivalent to classical.",
    }
    write_json(out / "metrics.json", stats)
    md = [
        "# Frozen B0 -> B0+ paired comparison",
        "",
        "**Diagnostic subset only; not full-corpus accuracy/coverage.**"
        if diagnostic_cohort
        else "**Full corpus comparison.**",
        "",
        "## Binary benchmark scores",
        "",
        "| configuration | TP | TN | FP | FN | abstain | committed | coverage | selective accuracy | strict accuracy |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in ("B0_archived", "B0plus_classical", "B0plus_normal_case"):
        c = stats[name]
        md.append(
            "| "
            + name
            + " | "
            + " | ".join(
                str(c[k])
                for k in (
                    "TP",
                    "TN",
                    "FP",
                    "FN",
                    "ABSTAIN",
                    "committed",
                    "coverage",
                    "selective_accuracy",
                    "strict_accuracy",
                )
            )
            + " |"
        )
    md.extend(
        [
            "",
            "## Four historical false positives",
            "",
            "| item | B0 | classical | normal-case |",
            "|---|---|---|---|",
        ]
    )
    for item in sorted(historical_fp_ids):
        md.append(f"| {item} | FP | {classic_sc[item]} | {normal_sc[item]} |")
    md.extend(
        [
            "",
            "## Historical TP drivers",
            "",
            "This classification follows the archived B0 proof-core audit; B0+ proof-core fidelity requires separate source-grounded inspection.",
        ]
    )
    for key, value in stats["historical_tp_by_driver"].items():
        md.append(
            f"- {key}: {value['total']} historical TP; classical {value['classical']}; normal-case {value['normal_case']}."
        )
    md.extend(
        [
            "",
            "Interpretation: normal-case assumes exception triggers absent when unstated. Its committed results must not be pooled with classical precision. The B0 comparison is observational, not a controlled front-end ablation: the B0 CAR extraction and current B0+ extraction differ. Diff source quotes and proof cores before attributing changes to any single fix.",
            "",
            "See transitions.csv for all 143 binary items and metrics.json for detailed transition counts.",
            "",
        ]
    )
    (out / "report.md").write_text("\n".join(md), encoding="utf-8")
    print(f"Wrote {out}/report.md, transitions.csv, metrics.json")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("action", choices=("init", "emit", "advance", "freeze", "replay", "report"))
    ap.add_argument(
        "--root",
        type=Path,
        required=True,
        help="new experiment directory; use absolute path ideally",
    )
    ap.add_argument("--base", type=Path, help="ConditionalQA/v1_0 (init only)")
    ap.add_argument("--split", choices=("dev", "train"), default="dev")
    ap.add_argument("--mode", choices=("both", "classical", "normal-case"), default="both")
    ap.add_argument(
        "--fragmentation-gate",
        choices=("abstain", "warn", "off"),
        default="abstain",
        help="keep same answer-gate mode in both replays; abstain matches main default",
    )
    ap.add_argument("--car-preflight", choices=("off", "report", "strict"), default="report",
                    help="advance only: report citation gaps, or stop before Phase 2")
    ap.add_argument("--resume", action="store_true", help="only for replay after partial failures")
    args = ap.parse_args()
    try:
        if args.action == "init" and args.base is None:
            ap.error("init requires --base")
        globals()[args.action](args)
        return 0
    except (ValueError, RuntimeError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
