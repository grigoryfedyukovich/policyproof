"""Run one blinded Luna session per unique R8.3e source and request."""

from __future__ import annotations

import argparse
import fcntl
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import r7_transfer as native
from . import r83_portfolio as portfolio
from . import r83d_trial as prior
from . import r83e_design as experiment
from .authoring import parse_json
from .fresh_score import usage
from .study import digest, file_hash, read, stable, write
from .witness import cedar_domain

PHASE = "reader"
PROTOCOL = "policyproof-r83e-isolated-reader-v1"
INSTRUCTIONS = (
    "Use only the policy and the fully specified request in this packet. "
    "Determine the requested access decision, including any overriding conditions. "
    "Return one JSON object with exactly two keys, verdict and support. "
    "Use allow, deny or abstain for verdict. For support give a brief clause quotation "
    "or explanation grounded in the policy. If the policy cannot settle the request, "
    "abstain and explain what is unclear. Do not use tools, other files or external information."
)


def packet(source, facts):
    return {
        "policy": source,
        "question": "Does the policy allow this request?",
        "request": {
            "action": "edit" if facts["edit"] else "read",
            "requester_is_a_member": facts["member"],
            "requester_owns_document": facts["owner"],
            "document_is_restricted": facts["restricted"],
            "requester_is_suspended": facts["suspended"],
            "request_has_temporary_approval": facts["approved"],
        },
        "instructions": INSTRUCTIONS,
    }


def decode(raw):
    value = parse_json(raw)
    if (
        set(value) != {"verdict", "support"}
        or value["verdict"] not in ("allow", "deny", "abstain")
        or not isinstance(value["support"], str)
        or not value["support"].strip()
        or len(value["support"]) > 1500
    ):
        raise ValueError("reader must return a registered verdict and concise source support")
    return value | {"status": "abstain" if value["verdict"] == "abstain" else "accepted"}


def register(offline, root):
    design, freeze, _ = experiment.inspected_controls(offline)
    score_digest = file_hash(offline / "score.json")
    _, catalog, _ = portfolio.archive(Path(freeze["archive"]))
    domain = cedar_domain()
    if digest(stable(domain.rows)) != freeze["domain_rows_sha256"]:
        raise ValueError("Cedar profile ordering changed")
    packets, custody = {}, {}
    for family, row in design["families"].items():
        source = catalog[family]["source"]
        if digest(source.encode()) != freeze["source_hashes"][family]:
            raise ValueError("reader source differs from the original registration")
        custody[family] = {}
        for arm, tree in row["trees"].items():
            custody[family][arm] = {}
            for index in sorted(experiment.question_rows(tree)):
                if index not in row["permitted"]:
                    raise ValueError("reader offered a nondevelopment request")
                raw = stable(packet(source, domain.rows[index]))
                checksum = digest(raw)
                packets[checksum] = raw
                custody[family][arm][str(index)] = checksum
    if len(packets) > 48:
        raise ValueError("reader panel exceeds 48 planned sessions")
    root.mkdir(mode=0o700)
    write(root / "custody.json", custody)
    write(
        root / "freeze.json",
        {
            "protocol": PROTOCOL,
            "controller_sha256": file_hash(Path(__file__)),
            "settings": native.SETTINGS,
            "binary_sha256": file_hash(native.BINARY),
            "offline": str(offline.resolve()),
            "offline_sha256": file_hash(offline / "offline-lock.json"),
            "offline_score_sha256": score_digest,
            "custody_sha256": file_hash(root / "custody.json"),
            "slots": {PHASE: sorted(f"reader.{key}" for key in packets)},
            "question_panels_before_sharing": design["planned_before_deduplication"],
            "deduplicated_slots": len(packets),
            "attempts_per_packet": 1,
        },
    )
    stage = root / PHASE
    (stage / "jobs").mkdir(parents=True, mode=0o700)
    (stage / "reader-inbox").mkdir(mode=0o700)
    jobs = []
    for checksum, raw in sorted(packets.items()):
        folder = stage / "jobs" / checksum
        folder.mkdir(mode=0o700)
        (folder / "packet.json").write_bytes(raw)
        (folder / "prompt.txt").write_bytes(raw)
        jobs.append(
            {
                "job_id": checksum,
                "task": checksum,
                "slot_name": f"{checksum}.json",
                "arm": "reader",
                "author": None,
                "packet_sha256": checksum,
                "prompt_sha256": checksum,
            }
        )
    write(
        stage / "registration.json",
        {
            "jobs": jobs,
            "blocked": {},
            "parents": {name: file_hash(root / name) for name in ("freeze.json", "custody.json")},
        },
    )
    write(
        root / "dispatch-lock.json",
        {
            "registration_sha256": file_hash(stage / "registration.json"),
        },
    )
    print(
        "reader slots",
        len(jobs),
        "before sharing",
        sum(design["planned_before_deduplication"].values()),
        flush=True,
    )


def verified(root, *, binary=False):
    freeze = read(root / "freeze.json")
    offline = Path(freeze["offline"])
    if (
        freeze["protocol"] != PROTOCOL
        or freeze["controller_sha256"] != file_hash(Path(__file__))
        or freeze["settings"] != native.SETTINGS
        or freeze["offline_sha256"] != file_hash(offline / "offline-lock.json")
        or freeze["offline_score_sha256"] != file_hash(offline / "score.json")
        or freeze["custody_sha256"] != file_hash(root / "custody.json")
        or read(root / "dispatch-lock.json")["registration_sha256"]
        != file_hash(root / PHASE / "registration.json")
    ):
        raise ValueError("reader plan, code or settings differ from the freeze")
    if binary and freeze["binary_sha256"] != file_hash(native.BINARY):
        raise ValueError("native reader binary changed")
    return freeze, native.registered(root, PHASE)["jobs"]


def launch(root, workers):
    _, jobs = verified(root, binary=True)
    stage = root / PHASE
    runner = native.transport()
    with (stage / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (stage / "sealed.json").exists():
            raise ValueError("reader panel is already sealed")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(stage, native.BINARY, job), jobs))


def captured_rows(root):
    _, jobs = verified(root)
    stage = root / PHASE
    rows = {}
    for job in jobs:
        folder = stage / "jobs" / job["job_id"]
        terminal = read(folder / "terminal.json")
        row = {
            "status": terminal["status"],
            "terminal": terminal,
            "artifacts": native.captures(terminal, folder),
        }
        if row["status"] == "captured":
            try:
                row.update(decode((folder / "first-message.bin").read_bytes()))
            except (ValueError, RecursionError) as error:
                row.update(status="invalid", error=str(error))
        rows[job["job_id"]] = row
    native.ensure_independent([rows])
    return rows


def seal(root):
    stage = root / PHASE
    with (stage / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows = captured_rows(root)
        write(
            stage / "sealed.json",
            {
                "registration_sha256": file_hash(stage / "registration.json"),
                "slots": rows,
            },
        )
    print("reader outcomes", dict(Counter(row["status"] for row in rows.values())), flush=True)


def sealed(root):
    stage = root / PHASE
    actual = captured_rows(root)
    frozen = read(stage / "sealed.json")
    if frozen != {"registration_sha256": file_hash(stage / "registration.json"), "slots": actual}:
        raise ValueError("sealed reader responses differ from native captures")
    return actual


def reader_reply(assignments, rows, corrected=None):
    def answer(row, depth):
        if corrected is not None and row == corrected[0]:
            return corrected[1], "trusted_replacement"
        capture = rows[assignments[str(row)]]
        if capture["status"] != "accepted":
            return None, capture["status"]
        return capture["verdict"] == "allow", "accepted"

    return answer


def choose_all(design, custody, rows):
    return {
        key: {
            arm: experiment.replay(
                tree, data["vectors"], data["incumbent"], reader_reply(custody[key][arm], rows)
            )
            for arm, tree in data["trees"].items()
        }
        for key, data in design["families"].items()
    }


def select(root):
    freeze, _ = verified(root)
    design, _ = experiment.checked_design(Path(freeze["offline"]))
    rows, custody = sealed(root), read(root / "custody.json")
    choices = choose_all(design, custody, rows)
    write(root / "selections.json", choices)
    write(
        root / "selection-lock.json",
        {
            name: file_hash(root / name)
            for name in (
                "freeze.json",
                "dispatch-lock.json",
                "reader/sealed.json",
                "selections.json",
            )
        },
    )


def counterfactuals(design, custody, rows, actual, truth):
    corrections, wrong_panel = {}, {}
    for key, family in design["families"].items():
        repairs = []
        for arm, tree in family["trees"].items():
            assignments = custody[key][arm]
            asked = {event["row"] for event in actual[key][arm]["observations"]}
            for name, checksum in assignments.items():
                row = int(name)
                capture = rows[checksum]
                label = truth[key][row]
                if capture["status"] != "accepted" or (capture["verdict"] == "allow") == label:
                    continue
                entry = wrong_panel.setdefault(
                    checksum, {"locations": [], "reader": capture["verdict"]}
                )
                location = {
                    "family": key,
                    "arm": arm,
                    "row": row,
                    "asked": row in asked,
                    "trusted": label,
                }
                entry["locations"].append(location)
                if row in asked:
                    method = f"correction_{len(repairs)}"
                    changed = experiment.replay(
                        tree,
                        family["vectors"],
                        family["incumbent"],
                        reader_reply(assignments, rows, corrected=(row, label)),
                    )
                    repairs.append(location | {"method": method, "replay": changed})
        corrections[key] = repairs
    return corrections, wrong_panel


def costs(custody, rows, actual):
    used = {
        arm: {
            custody[key][arm][str(observation["row"])]
            for key, family in actual.items()
            for observation in family[arm]["observations"]
        }
        for arm in experiment.ARMS
    }
    any_path = set().union(*used.values())
    return {
        "research_panel": usage(list(rows.values())),
        "standalone_paths": {
            arm: usage([rows[key] for key in sorted(ids)]) for arm, ids in used.items()
        },
        "panel_on_any_realized_path": usage([rows[key] for key in sorted(any_path)]),
        "panel_off_all_realized_paths": usage(
            [rows[key] for key in sorted(rows.keys() - any_path)]
        ),
    }


def score(root):
    freeze, _ = verified(root)
    lock = read(root / "selection-lock.json")
    if lock.keys() != {
        "freeze.json",
        "dispatch-lock.json",
        "reader/sealed.json",
        "selections.json",
    } or any(file_hash(root / name) != checksum for name, checksum in lock.items()):
        raise ValueError("reader policy choices differ from their selection lock")
    design, parent, _ = experiment.inspected_controls(Path(freeze["offline"]))
    actual, custody = (read(root / name) for name in ("selections.json", "custody.json"))
    rows = sealed(root)
    if actual != choose_all(design, custody, rows):
        raise ValueError("live policy choices do not reproduce")
    truth = prior.trusted_guards(
        parent, {key: item["permitted"] for key, item in design["families"].items()}
    )
    repairs, wrong = counterfactuals(design, custody, rows, actual, truth)
    width = max(map(len, repairs.values()))
    choices = {}
    for key, data in design["families"].items():
        diagnostics = {item["method"]: item["replay"]["vector"] for item in repairs[key]}
        choices[key] = {
            "incumbent": data["incumbent"],
            **{arm: actual[key][arm]["vector"] for arm in experiment.ARMS},
            **{f"correction_{i}": diagnostics.get(f"correction_{i}") for i in range(width)},
        }
    scored = experiment.score_choices(Path(parent["archive"]), choices)
    result = experiment.summarized(scored, experiment.ARMS)
    for key, probes in repairs.items():
        family = scored["families"][key]
        for probe in probes:
            probe["delta"] = experiment.changes(
                experiment.outcome(family, probe["arm"]),
                experiment.outcome(family, probe["method"]),
            )
    panel_correctness = Counter(
        "wrong" if checksum in wrong else "correct"
        for checksum, capture in rows.items()
        if capture["status"] == "accepted"
    )
    result.update(
        {
            "reader_status": dict(Counter(row["status"] for row in rows.values())),
            "reader_correctness": dict(panel_correctness),
            "reader_sessions": native.ensure_independent([rows]),
            "panel": {
                "before_deduplication": freeze["question_panels_before_sharing"],
                "deduplicated_slots": freeze["deduplicated_slots"],
            },
            "path_status": {
                arm: dict(Counter(row[arm]["status"] for row in actual.values()))
                for arm in experiment.ARMS
            },
            "by_family_paired": {
                key: experiment.contrasts({key: family}, experiment.ARMS)
                for key, family in scored["families"].items()
            },
            "optimization_comparison": {
                "different_paths": [
                    key
                    for key, data in actual.items()
                    if [item["row"] for item in data["adaptive"]["observations"]]
                    != [item["row"] for item in data["random_split"]["observations"]]
                ],
                "different_policies": [
                    key
                    for key, data in actual.items()
                    if data["adaptive"]["vector"] != data["random_split"]["vector"]
                ],
            },
            "wrong_reader_packets": wrong,
            "counterfactuals": repairs,
            "cost": costs(custody, rows, actual),
            "selection_lock_sha256": file_hash(root / "selection-lock.json"),
        }
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("register", "launch", "seal", "select", "score"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--offline", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "register":
        if args.offline is None:
            parser.error("register requires --offline")
        register(args.offline, args.root)
    elif args.action == "launch":
        launch(args.root, args.workers)
    elif args.action == "seal":
        seal(args.root)
    elif args.action == "select":
        select(args.root)
    else:
        if args.output is None:
            parser.error("score requires --output")
        result = score(args.root)
        write(args.output, result)
        print(result["totals"], flush=True)


if __name__ == "__main__":
    main()
