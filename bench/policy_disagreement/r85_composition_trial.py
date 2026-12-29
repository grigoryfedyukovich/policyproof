"""Run the paired development test of host-composed Cedar grants and barriers."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from app.dsl.ast import Expr

from . import r7_transfer as native
from . import r8_clauses
from . import r83_portfolio as portfolio
from . import r83fg_native as batches
from . import r84_core as core
from . import r84_panel as panel
from . import r84_score as metrics
from . import r85_composed as contract
from . import r85_qualification as previous
from .r85_replay import route
from .review_trial import TRANSPORT
from .study import digest, file_hash, read, write
from .witness import cedar_domain

PROTOCOL = "r85-development-composed-v1"
KIND = "composed"
PHASE = batches.PHASE


def prepare(baseline, root):
    old_root = baseline / "study"
    old = previous.check(old_root)
    cohort = read(old_root / "cohort.json")
    archive = Path(old["archive"])
    if len(cohort) != 8 or not (old_root / PHASE / "sealed.json").is_file():
        raise ValueError("the complete predecessor cohort and receipts are required")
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
                    contract.__file__,
                    r8_clauses.__file__,
                    previous.__file__,
                    metrics.__file__,
                    core.__file__,
                    native.__file__,
                    batches.__file__,
                    TRANSPORT,
                ]
            ),
            "inputs": batches.fingerprint(
                [
                    root / "cohort.json",
                    old_root / "cohort.json",
                    old_root / "freeze.json",
                    old_root / PHASE / "sealed.json",
                ]
            ),
            "score_inputs": batches.fingerprint(
                [
                    baseline / "score.json",
                    archive / "panel/custody/reference.json",
                    archive / "transport-sensitivity.json",
                ]
            ),
            "slots": {PHASE: sorted(f"{KIND}.{key}" for key in cohort)},
            "attempts": old["attempts"],
            "operational_gate": old["operational_gate"],
            "archive": str(archive),
            "baseline": str(baseline.resolve()),
        },
    )
    packets = {}
    for key, row in cohort.items():
        slot = f"{KIND}.{key}"
        author = "transfer-" + digest(f"{native.PROTOCOL}/{PHASE}/{slot}".encode())[:20]
        packets[slot] = contract.packet(row["source"], author)
    native.create_stage(root, PHASE, packets, {}, {"freeze.json": file_hash(root / "freeze.json")})
    write(
        root / "registration-lock.json", {"sha256": file_hash(root / PHASE / "registration.json")}
    )


def live(root, workers):
    manifest, _ = batches.verified(root, binary=True)
    if manifest["protocol"] != PROTOCOL:
        raise ValueError("expected the frozen composed development batch")
    if not (root / PHASE / "sealed.json").is_file():
        batches.launch(root, workers)
        batches.seal(root, contract.admit)


def evaluate_family(source, row, reference, old, archived, domain):
    vector = portfolio.vector(row["formula"], domain) if row["status"] == "accepted" else None
    target = reference["vector"]
    panel.validate_native(
        (source, target, Expr.model_validate(reference["reviewed"]), reference["cedar"])
    )
    narratives = {}
    for request, record in archived.items():
        mapping = {"status": record["mapping_status"], "facts": record["mapping_facts"]}
        formal = core.policy_answer(vector, mapping, domain)
        direct = record["answers"]["direct"]
        narratives[request] = {
            "expected": record["expected"],
            "formal": formal,
            "hybrid": route(formal, direct, True),
            "direct": direct,
            "whole": old["narratives"][request],
        }
    fixed = metrics.fixed(vector, target, range(64))
    return {
        "status": row["status"],
        "error": row.get("error"),
        "reason": row.get("reason"),
        "fixed": fixed,
        "whole_fixed": old["fixed"],
        "fixed_gain": fixed["correct"] - old["fixed"]["correct"],
        "exact": vector == target,
        "whole_exact": old["exact"],
        "witness": metrics.profile_witness(vector, reference, domain),
        "narratives": narratives,
    }


def summarize(cases):
    counts = {
        arm: Counter() for arm in ("direct", "whole_hybrid", "composed_formal", "composed_hybrid")
    }
    paired = Counter()
    for case in cases.values():
        for row in case["narratives"].values():
            expected = row["expected"]
            values = {
                "direct": row["direct"],
                "whole_hybrid": row["whole"]["hybrid"]["verdict"],
                "composed_formal": row["formal"],
                "composed_hybrid": row["hybrid"]["verdict"],
            }
            for arm, answer in values.items():
                counts[arm][portfolio.classification(answer, expected)] += 1
            direct = portfolio.classification(values["direct"], expected)
            hybrid = portfolio.classification(values["composed_hybrid"], expected)
            paired[f"{direct}_to_{hybrid}"] += 1
    return {
        "outcomes": {arm: dict(item) for arm, item in counts.items()},
        "paired_direct_hybrid": dict(paired),
    }


def score(root, output):
    manifest, _ = batches.verified(root)
    rows = batches.sealed(root, contract.admit)
    if manifest["protocol"] != PROTOCOL or manifest["score_inputs"] != batches.fingerprint(
        manifest["score_inputs"]
    ):
        raise ValueError("registered scoring inputs changed")
    baseline = Path(manifest["baseline"])
    old = read(baseline / "score.json")
    if old["seal_sha256"] != file_hash(baseline / "study" / PHASE / "sealed.json"):
        raise ValueError("predecessor score does not bind to the sealed responses")
    archive = Path(manifest["archive"])
    _, _, refs, _ = panel.read_panel(archive / "panel", narratives=True, labels=True)
    archived = read(archive / "transport-sensitivity.json")["families"]
    domain = cedar_domain()
    cohort = read(root / "cohort.json")
    if cohort.keys() != rows.keys() or cohort.keys() != old["cases"].keys():
        raise ValueError("paired qualification lost a family")
    cases = {}
    for key, info in cohort.items():
        selected = archived[key]["narratives"] if info["origin"] == "r8.4" else {}
        reference = previous.scoring_reference(refs, info, key, domain)
        cases[key] = evaluate_family(
            info["source"], rows[key], reference, old["cases"][key], selected, domain
        ) | {"origin": info["origin"]}
    statuses = Counter(row["status"] for row in cases.values())
    focused = sum(row["status"] == "accepted" for row in cases.values() if row["origin"] == "r8.4")
    gate = manifest["operational_gate"]
    write(
        output,
        {
            "protocol": PROTOCOL,
            "cases": cases,
            "status_counts": dict(statuses),
            "r8_4_accepted": focused,
            "exact": sum(row["exact"] for row in cases.values()),
            "operational_gate_passed": (
                statuses["accepted"] >= gate["minimum_total_accepted"]
                and focused >= gate["minimum_r8_4_accepted"]
                and statuses["invalid"] <= gate["maximum_invalid"]
            ),
            "narratives": summarize(cases),
            "usage": metrics.cost(rows.values()),
            "whole_usage": old["usage"],
            "freeze_sha256": file_hash(root / "freeze.json"),
            "seal_sha256": file_hash(root / PHASE / "sealed.json"),
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    pre = actions.add_parser("prepare")
    pre.add_argument("baseline", type=Path)
    pre.add_argument("root", type=Path)
    run = actions.add_parser("live")
    run.add_argument("root", type=Path)
    run.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    finish = actions.add_parser("score")
    finish.add_argument("root", type=Path)
    finish.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.baseline, args.root)
    elif args.action == "live":
        live(args.root, args.workers)
    else:
        score(args.root, args.output)


if __name__ == "__main__":
    main()
