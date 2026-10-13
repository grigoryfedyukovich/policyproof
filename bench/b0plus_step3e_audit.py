#!/usr/bin/env python3
"""Read-only, artifact-bound research audit for a frozen B0+ replay.

Distinguishes verifier findings from answer commitments and from unmatched-
question placeholder checks. No gold-aware gate change, no LLM, no mutation of
frozen inputs or replay results. Run after a completed replay.
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import re
from pathlib import Path

MODES = ("classical", "normal-case")
SCORES = {"TP", "TN", "FP", "FN", "ABSTAIN"}
FINDINGS = {"VALID", "INVALID", "SATISFIABLE_BUT_NOT_ENTAILED", ""}


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _object(path: Path) -> dict:
    val = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(val, dict):
        raise ValueError(f"expected JSON object: {path}")
    return val


def verify_snapshot(root: Path) -> dict:
    manifest = _object(root / "freeze_manifest.json")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("manifest has no file hash dictionary")
    frozen = root / "frozen"
    observed = set()
    for path in frozen.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlink in frozen snapshot: {path}")
        if path.is_file():
            observed.add(path.relative_to(frozen).as_posix())
    if observed != set(files):
        raise ValueError(f"frozen file inventory mismatch: missing={sorted(set(files)-observed)}, "
                         f"extra={sorted(observed-set(files))}")
    for name, sha in files.items():
        if not re.fullmatch(r"[0-9a-f]{64}", str(sha)) or _sha256(frozen / name) != sha:
            raise ValueError(f"frozen hash mismatch: {name}")
    return manifest


def last_field(text: str, name: str) -> str:
    vals = re.findall(r"^\s*" + re.escape(name) + r"\s*:\s*(.*?)\s*$", text, flags=re.M | re.I)
    return vals[-1] if vals else ""


def _summary(path: Path) -> dict[str, dict]:
    if not path.is_file():
        raise ValueError(f"missing replay summary: {path}")
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows or not all("item" in r and "score" in r and "finding" in r for r in rows):
        raise ValueError(f"malformed replay summary: {path}")
    out = {}
    for r in rows:
        item = r["item"]
        if item in out or r["score"] not in SCORES or (r["finding"] or "") not in FINDINGS:
            raise ValueError(f"duplicate item / unsupported score or finding: {item}")
        out[item] = r
    return out


def _question_shape(root: Path, item: str) -> tuple[str, str, str]:
    obj = _object(root / "frozen" / item / "question.json")
    matched = obj.get("matched")
    conclusion = obj.get("conclusion")
    if not isinstance(matched, bool):
        raise ValueError(f"question.matched is not bool: {item}")
    if not isinstance(conclusion, dict):
        raise ValueError(f"question conclusion not an object: {item}")
    raw_ambiguities = obj.get("ambiguities", [])
    if not isinstance(raw_ambiguities, list):
        raise ValueError(f"question ambiguities not a list: {item}")
    malformed = any(not isinstance(a, dict) for a in raw_ambiguities)
    placeholder = (conclusion.get("op") == "bool" and conclusion.get("bool_value") is False)
    return "true" if matched else "false", "true" if placeholder else "false", "true" if malformed else "false"


def _classify(*, score: str, finding: str, runtime_matched: str, raw_matched: str,
              bool_false: bool, gates: str) -> str:
    # Only a matched, meaningful target supports interpreting an INVALID as
    # evidence toward 'no'; the protocol's false placeholder proves nothing.
    if runtime_matched == "false" or (runtime_matched == "" and raw_matched == "false"):
        return "unmatched_question_verifier_diagnostic"
    if bool_false and raw_matched == "false":
        return "unmatched_question_verifier_diagnostic"
    if runtime_matched == "":
        return "question_mapping_not_verified_in_log"
    if score != "ABSTAIN":
        return "committed_requires_source_review"
    if "unresolved_action_scope" in gates:
        return "unresolved_action_scope"
    if "policy_overlap" in gates:
        return "policy_overlap_abstention"
    if "audit" in gates or "actor_mismatch" in gates:
        return "semantic_audit_abstention"
    if finding in {"VALID", "INVALID"}:
        return "conclusive_but_abstained"
    if finding == "SATISFIABLE_BUT_NOT_ENTAILED":
        return "not_entailed"
    return "inconclusive_or_phase_failure"


def analyze(root: Path, previous: Path | None = None) -> tuple[list[dict], dict]:
    current = verify_snapshot(root)
    if previous is not None:
        old = verify_snapshot(previous)
        if current["files"] != old["files"]:
            raise ValueError("old/new frozen inputs differ; not a fixed-input experiment")
    mode_results = {m: _summary(root / "runs" / m / "summary.csv") for m in MODES}
    expected_items = {p.name for p in (root / "frozen").iterdir() if p.is_dir()}
    for mode, rows in mode_results.items():
        if set(rows) != expected_items:
            raise ValueError(f"incomplete {mode} replay: expected {len(expected_items)}, got {len(rows)}")
    out = []
    for item in sorted(expected_items, key=lambda s: (s.split("-")[0], int(s.split("-")[-1]))):
        raw_matched, placeholder, malformed = _question_shape(root, item)
        for mode in MODES:
            score_row = mode_results[mode][item]
            log_path = root / "runs" / mode / "logs" / f"{item}.txt"
            if not log_path.is_file():
                raise ValueError(f"missing diagnostic log: {log_path}")
            log = log_path.read_text(encoding="utf-8", errors="replace")
            runtime_matched = last_field(log, "Matched").strip().lower()
            if runtime_matched not in {"true", "false", ""}:
                raise ValueError(f"unexpected Matched log marker: {item}")
            if score_row["score"] != "ABSTAIN" and runtime_matched != "true":
                raise ValueError(f"committed item has no verified matched target: {item} {mode}")
            reasons = last_field(log, "Gate reasons")
            finding = (score_row["finding"] or "").strip()
            log_finding = last_field(log, "Finding")
            if log_finding in FINDINGS and log_finding and finding and log_finding != finding:
                raise ValueError(f"summary/log finding mismatch: {item} {mode}")
            cls = _classify(score=score_row["score"], finding=finding,
                            runtime_matched=runtime_matched, raw_matched=raw_matched,
                            bool_false=placeholder == "true", gates=reasons)
            out.append({
                "item": item, "mode": mode, "gold": score_row.get("gold", ""),
                "score": score_row["score"], "finding": finding,
                "raw_question_matched": raw_matched, "runtime_matched": runtime_matched or "unknown",
                "raw_false_placeholder": placeholder, "legacy_ambiguity_shape": malformed,
                "gate_reasons": reasons, "classification": cls,
                "source_fidelity_verified": "unreviewed",  # Requires external source-based judgment.
            })
    counts = {mode: dict(sorted(collections.Counter(r["classification"] for r in out if r["mode"] == mode).items()))
              for mode in MODES}
    return out, {"items": len(expected_items), "frozen_files": len(current["files"]),
                 "same_frozen_as_previous": previous is not None, "classification_counts": counts,
                 "note": "Categories diagnose matching, proof and gates; gold agreement does not certify source fidelity."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Completed Step 3D replay root")
    parser.add_argument("--previous", type=Path, help="Optional previous frozen experiment root")
    parser.add_argument("--output", type=Path, help="Output directory (defaults to root/analysis/step3e)")
    args = parser.parse_args()
    root = args.root.resolve()
    outdir = (args.output or (root / "analysis" / "step3e")).resolve()
    if outdir == root / "frozen" or (root / "frozen") in outdir.parents:
        raise ValueError("output must not be inside frozen artifacts")
    if (root / "runs") in outdir.parents:
        raise ValueError("output must not be inside a replay run")
    records, stats = analyze(root, args.previous.resolve() if args.previous else None)
    outdir.mkdir(parents=True, exist_ok=True)
    with (outdir / "triage.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader(); writer.writerows(records)
    (outdir / "summary.json").write_text(json.dumps(stats, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    lines = ["# Step 3E: frozen-input research triage", "",
             f"Verified: {stats['items']} items, {stats['frozen_files']} input files.", "",
             "This is **not** a source-fidelity certificate and does **not** release gated answers.", ""]
    for mode in MODES:
        lines.extend([f"## {mode}", ""])
        for cls, n in stats["classification_counts"][mode].items():
            ids = ", ".join(r["item"] for r in records if r["mode"] == mode and r["classification"] == cls)
            lines.append(f"- {cls}: {n} ({ids})")
        lines.append("")
    lines.extend(["## Review discipline", "", "Treat `INVALID` for unmatched questions as a diagnostic,",
                  "not a negative answer. For conclusive-but-abstained cases, check original source",
                  "restrictions and proof-local applicability before changing any gate. Do not",
                  "infer source fidelity from the gold label or source-quote existence alone.", ""])
    (outdir / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {outdir} ({stats['items']} items; {len(records)} mode rows); frozen inputs verified")


if __name__ == "__main__":
    main()
