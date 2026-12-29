"""Qualify the bound whole-policy authoring path on a fixed development cohort."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from app.dsl.ast import Expr

from bench.policy_authoring_feedback.logic import formula

from . import r7_transfer as native
from . import r83_portfolio as portfolio
from . import r83fg_native as batches
from . import r84_core as core
from . import r84_panel as panel
from . import r84_score as scores
from . import r85_contract as contract
from .fresh_policies import FAMILIES as R6
from .r85_replay import route
from .review_trial import TRANSPORT
from .study import digest, file_hash, read, write
from .transfer_policies import FAMILIES as R77
from .witness import cedar_domain

PROTOCOL = "r85-development-whole-v1"
KIND = "typed-whole"
PHASE = batches.PHASE


def cohort(r84, r85):
    (sources,) = panel.read_panel(r84 / "panel")
    repair = read(r85 / "freeze.json")
    cases = {
        key: {"origin": "r8.4", "source": sources[key]["source"]}
        for key in repair["admissions"]["whole"]
    }
    if len(cases) != 3:
        raise ValueError("qualification needs the three originally missing R8.4 policies")
    for name, families, count in (("r6", R6, 2), ("r7.7", R77, 3)):
        # Source-hash sampling depends on neither historical scores nor family names.
        ranked = sorted(
            families.items(), key=lambda row: digest(f"{PROTOCOL}/{row[1].source}".encode())
        )
        for key, policy in ranked[:count]:
            cases[key] = {"origin": name, "source": policy.source}
    if len(cases) != 8:
        raise ValueError("development identifiers must be unique")
    return cases


def prepare(r84, r85, root):
    cases = cohort(r84, r85)
    root.mkdir(mode=0o700)
    write(root / "cohort.json", cases)
    write(
        root / "freeze.json",
        {
            "protocol": PROTOCOL,
            "kind": KIND,
            "settings": native.SETTINGS,
            "binary_sha256": file_hash(native.BINARY),
            "code": batches.fingerprint([__file__, contract.__file__, native.__file__, TRANSPORT]),
            "inputs": batches.fingerprint(
                [
                    root / "cohort.json",
                    r84 / "panel/freeze.json",
                    r85 / "freeze.json",
                    Path(__file__).with_name("fresh_policies.py"),
                    Path(__file__).with_name("transfer_policies.py"),
                ]
            ),
            "score_inputs": batches.fingerprint(
                [
                    r84 / "panel/custody/reference.json",
                    r84 / "transport-sensitivity.json",
                ]
            ),
            "slots": {PHASE: sorted(f"{KIND}.{key}" for key in cases)},
            "attempts": 1,
            "operational_gate": {
                "minimum_total_accepted": 7,
                "minimum_r8_4_accepted": 2,
                "maximum_invalid": 0,
            },
            "archive": str(r84.resolve()),
        },
    )
    # create_stage binds the author identifier and packet hash in the native launcher prefix.
    packets = {}
    for key, row in cases.items():
        slot = f"{KIND}.{key}"
        author = "transfer-" + digest(f"{native.PROTOCOL}/{PHASE}/{slot}".encode())[:20]
        packets[slot] = contract.packet(row["source"], author)
    native.create_stage(root, PHASE, packets, {}, {"freeze.json": file_hash(root / "freeze.json")})
    write(
        root / "registration-lock.json", {"sha256": file_hash(root / PHASE / "registration.json")}
    )


def check(root, *, binary=False):
    manifest, jobs = batches.verified(root, binary=binary)
    if manifest["protocol"] != PROTOCOL or manifest["kind"] != KIND or manifest["attempts"] != 1:
        raise ValueError("development qualification differs from registration")
    for job in jobs:
        packet = read(root / PHASE / "jobs" / job["job_id"] / "packet.json")
        if packet["author"] != job["author"]:
            raise ValueError("packet author differs from launcher binding")
    return manifest


def live(root, workers):
    check(root, binary=True)
    if not (root / PHASE / "sealed.json").is_file():
        batches.launch(root, workers)
        batches.seal(root, contract.admit)


def scoring_reference(refs, case, key, domain):
    if case["origin"] == "r8.4":
        return refs[key]
    reference = (R6 if case["origin"] == "r6" else R77)[key]
    reviewed = formula(reference.reviewed, domain.fields)
    return {
        "cedar": reference.cedar,
        "reviewed": reviewed.model_dump(mode="json"),
        "vector": portfolio.vector(reviewed, domain),
    }


def score(root, output):
    manifest = check(root)
    receipts = batches.sealed(root, contract.admit)
    if manifest["score_inputs"] != batches.fingerprint(manifest["score_inputs"]):
        raise ValueError("qualified reference inputs changed")
    archive = Path(manifest["archive"])
    _, _, refs, _ = panel.read_panel(archive / "panel", narratives=True, labels=True)
    narratives = read(archive / "transport-sensitivity.json")["families"]
    domain = cedar_domain()
    cases = {}
    for key, case in read(root / "cohort.json").items():
        row = receipts[key]
        reference = scoring_reference(refs, case, key, domain)
        vector = portfolio.vector(row["formula"], domain) if row["status"] == "accepted" else None
        target = reference["vector"]
        panel.validate_native(
            (case["source"], target, Expr.model_validate(reference["reviewed"]), reference["cedar"])
        )
        replay = {}
        if case["origin"] == "r8.4":
            for request, record in narratives[key]["narratives"].items():
                mapping = {"status": record["mapping_status"], "facts": record["mapping_facts"]}
                formal = core.policy_answer(vector, mapping, domain)
                direct = record["answers"]["direct"]
                replay[request] = {
                    "expected": record["expected"],
                    "formal": formal,
                    "direct": direct,
                    "hybrid": route(formal, direct, True),
                }
        cases[key] = {
            "origin": case["origin"],
            "status": row["status"],
            "error": row.get("error"),
            "exact": vector == target,
            "fixed": scores.fixed(vector, target, range(64)),
            "witness": scores.profile_witness(vector, reference, domain),
            "narratives": replay,
        }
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
            "usage": scores.cost(receipts.values()),
            "freeze_sha256": file_hash(root / "freeze.json"),
            "seal_sha256": file_hash(root / PHASE / "sealed.json"),
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("prepare")
    start.add_argument("r84", type=Path)
    start.add_argument("r85", type=Path)
    start.add_argument("root", type=Path)
    run = commands.add_parser("live")
    run.add_argument("root", type=Path)
    run.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    finish = commands.add_parser("score")
    finish.add_argument("root", type=Path)
    finish.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.r84, args.r85, args.root)
    elif args.action == "live":
        live(args.root, args.workers)
    else:
        score(args.root, args.output)


if __name__ == "__main__":
    main()
