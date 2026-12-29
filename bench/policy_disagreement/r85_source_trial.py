"""Replay source checks and qualify checked Cedar authoring on the development cohort."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from . import r7_transfer as native
from . import r83fg_native as batches
from . import r84_panel as panel
from . import r84_score as metrics
from . import r85_composed as original
from . import r85_composition_trial as composition
from . import r85_context_replay as context
from . import r85_qualification as whole
from . import r85_source_checks as checks
from .review_trial import TRANSPORT
from .study import digest, file_hash, read, write
from .witness import cedar_domain

PROTOCOL = "r85-development-source-checks-v1"
PHASE = batches.PHASE
KIND = "checked-clauses"


def prepare(baseline, root):
    prior = baseline / "study"
    old, _ = batches.verified(prior)
    cohort = read(prior / "cohort.json")
    archive = Path(old["archive"])
    if old["protocol"] != composition.PROTOCOL or len(cohort) != 8:
        raise ValueError("the frozen composed development cohort is required")
    root.mkdir(mode=0o700)
    write(root / "cohort.json", cohort)
    write(
        root / "freeze.json",
        {
            "protocol": PROTOCOL,
            "kind": KIND,
            "settings": native.SETTINGS,
            "binary_sha256": file_hash(native.BINARY),
            "code": batches.fingerprint(
                [
                    __file__,
                    checks.__file__,
                    composition.__file__,
                    original.__file__,
                    context.__file__,
                    native.__file__,
                    batches.__file__,
                    TRANSPORT,
                ]
            ),
            "inputs": batches.fingerprint(
                [
                    root / "cohort.json",
                    prior / "freeze.json",
                    prior / PHASE / "sealed.json",
                ]
            ),
            "score_inputs": batches.fingerprint(
                [
                    baseline / "score.json",
                    baseline / "context-replay.json",
                    Path(old["baseline"]) / "score.json",
                    archive / "panel/custody/reference.json",
                    archive / "transport-sensitivity.json",
                ]
            ),
            "slots": {PHASE: sorted(f"{KIND}.{key}" for key in cohort)},
            "attempts": old["attempts"],
            "operational_gate": old["operational_gate"],
            "baseline": str(baseline.resolve()),
            "archive": str(archive),
            "whole": old["baseline"],
        },
    )
    packets = {}
    for key, row in cohort.items():
        slot = f"{KIND}.{key}"
        author = "transfer-" + digest(f"{native.PROTOCOL}/{PHASE}/{slot}".encode())[:20]
        packets[slot] = checks.packet(row["source"], author)
    native.create_stage(root, PHASE, packets, {}, {"freeze.json": file_hash(root / "freeze.json")})
    write(
        root / "registration-lock.json", {"sha256": file_hash(root / PHASE / "registration.json")}
    )


def live(root, workers):
    manifest, _ = batches.verified(root, binary=True)
    if manifest["protocol"] != PROTOCOL:
        raise ValueError("expected the frozen source-check batch")
    if not (root / PHASE / "sealed.json").is_file():
        batches.launch(root, workers)
        batches.seal(root, checks.admit)


def saved_rows(baseline, manifest):
    root = baseline / "study"
    old, jobs = batches.verified(root)
    receipts = batches.sealed(root, original.admit)
    if old["archive"] != manifest["archive"]:
        raise ValueError("the archived trials refer to different reference panels")
    rows = {}
    for job in jobs:
        key = job["task"]
        captured = receipts[key]
        rows[key] = captured
        if captured["terminal"]["status"] != "captured":
            continue
        folder = root / PHASE / "jobs" / job["job_id"]
        try:
            candidate = checks.admit(
                (folder / "first-message.bin").read_bytes(), read(folder / "packet.json")
            )
        except ValueError:
            if captured["status"] != "invalid":
                raise
        else:
            rows[key] = candidate
    return rows


def evaluate(root, output, *, archived):
    manifest, _ = batches.verified(root)
    if manifest["protocol"] != PROTOCOL or manifest["score_inputs"] != batches.fingerprint(
        manifest["score_inputs"]
    ):
        raise ValueError("registered source-check inputs changed")
    baseline = Path(manifest["baseline"])
    rows = saved_rows(baseline, manifest) if archived else batches.sealed(root, checks.admit)
    old = read(baseline / "context-replay.json")
    reference_score = read(baseline / "score.json")
    if old["registered_score_sha256"] != file_hash(baseline / "score.json") or (
        old["registered_seal_sha256"] != reference_score["seal_sha256"]
    ):
        raise ValueError("the comparison score does not bind to the composed qualification")
    whole_cases = read(Path(manifest["whole"]) / "score.json")["cases"]
    archive = Path(manifest["archive"])
    _, _, references, _ = panel.read_panel(archive / "panel", narratives=True, labels=True)
    archived_cases = read(archive / "transport-sensitivity.json")["families"]
    cohort = read(root / "cohort.json")
    if cohort.keys() != rows.keys() or cohort.keys() != old["cases"].keys():
        raise ValueError("paired source-check comparison lost a family")
    domain = cedar_domain()
    checked, unchecked, findings = {}, {}, {}
    for key, info in cohort.items():
        reply = rows[key]
        source_cases = archived_cases[key]["narratives"] if info["origin"] == "r8.4" else {}
        reference = whole.scoring_reference(references, info, key, domain)
        args = (reference, whole_cases[key], source_cases, domain)
        checked[key] = composition.evaluate_family(info["source"], reply, *args) | {
            "origin": info["origin"]
        }
        if reply["status"] == "flagged":
            findings[key] = reply["findings"]
            unchecked[key] = composition.evaluate_family(
                info["source"], reply["unchecked"], *args
            ) | {"origin": info["origin"]}
        else:
            unchecked[key] = checked[key]
        if archived and (
            unchecked[key]["fixed"] != old["cases"][key]["fixed"]
            or unchecked[key]["narratives"] != old["cases"][key]["narratives"]
        ):
            raise ValueError(f"source checks changed the unchecked baseline for {key}")
    statuses = Counter(item["status"] for item in checked.values())
    focused = sum(
        row["status"] == "accepted" for row in checked.values() if row["origin"] == "r8.4"
    )
    gate = manifest["operational_gate"]
    write(
        output,
        {
            "view": "saved_composed_replies" if archived else "checked_authoring",
            "freeze_sha256": file_hash(root / "freeze.json"),
            "seal_sha256": file_hash(
                (baseline / "study" if archived else root) / PHASE / "sealed.json"
            ),
            "checked": checked,
            "unchecked": unchecked,
            "findings": findings,
            "flagged_exact_without_checks": [key for key in findings if unchecked[key]["exact"]],
            "status_counts": dict(statuses),
            "qualified": (
                statuses["accepted"] >= gate["minimum_total_accepted"]
                and focused >= gate["minimum_r8_4_accepted"]
                and statuses["invalid"] <= gate["maximum_invalid"]
            ),
            "checked_narratives": composition.summarize(checked),
            "unchecked_narratives": composition.summarize(unchecked),
            "usage": None if archived else metrics.cost(rows.values()),
            "new_benchmark_calls": 0 if archived else len(rows),
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    pre = commands.add_parser("prepare")
    pre.add_argument("baseline", type=Path)
    pre.add_argument("root", type=Path)
    launch = commands.add_parser("live")
    launch.add_argument("root", type=Path)
    launch.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    for action in ("offline", "score"):
        finish = commands.add_parser(action)
        finish.add_argument("root", type=Path)
        finish.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.baseline, args.root)
    elif args.action == "live":
        live(args.root, args.workers)
    else:
        evaluate(args.root, args.output, archived=args.action == "offline")


if __name__ == "__main__":
    main()
