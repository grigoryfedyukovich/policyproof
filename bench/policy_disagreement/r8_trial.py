"""Run bounded Luna clause authoring on the archived R6 and R7.7 cohorts."""

from __future__ import annotations

import argparse
import base64
import fcntl
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.dsl.ast import Expr

from . import fresh_trial as r6
from . import r7_transfer as r7
from .fresh_score import usage
from .r8_clauses import admit, packet, sentences
from .r8_synthesis import MAX_COMBINATIONS, bits, enumerate_family, family_results
from .study import REPO, file_hash, read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r8-clause-search-v1"
STAGES = ("clauses", "clause-correction")
DEFAULT_ARCHIVES = {
    "r6": REPO / "evidence/policy-disagreement/fresh-study",
    "r77": REPO / "evidence/policy-disagreement/r7-transfer/study",
}


def code_hashes():
    paths = (
        Path(__file__),
        *(Path(__file__).with_name(f"r8_{part}.py") for part in ("clauses", "synthesis")),
    )
    return r7.code_hashes() | {str(path.relative_to(REPO)): file_hash(path) for path in paths}


def archived_inputs(archives, *, deep=False):
    records = {}
    for cohort, parent in archives.items():
        runner = r6 if cohort == "r6" else r7
        runner.verified(parent, deep=deep)
        phases = ("author", "case") if cohort == "r6" else ("author", "correction", "case")
        records[cohort] = {
            "root": str(parent.resolve()),
            "artifacts": {
                name: file_hash(parent / name)
                for name in (
                    "freeze.json",
                    "sources.json",
                    *(f"{phase}/sealed.json" for phase in phases),
                )
            },
        }
    return records


def freeze(root, archives=DEFAULT_ARCHIVES):
    parents = archived_inputs(archives)
    catalog, tasks, packets, blocked = {}, {}, {}, {}
    for cohort, parent in sorted(archives.items()):
        for key, item in read(parent / "sources.json").items():
            family = f"{cohort}-{key}"
            catalog[family] = {"cohort": cohort, "family": key, "source": item["source"]}
            paragraphs = dict.fromkeys(row.paragraph for row in sentences(item["source"]).values())
            for paragraph in paragraphs:
                task = f"{family}-{paragraph.split(':', 1)[1]}"
                tasks[task] = {"family": family, "paragraph": paragraph}
                slot = f"clause.{task}"
                template = packet(item["source"], paragraph)
                if template["focus"]:
                    packets[slot] = template
                else:
                    blocked[slot] = "host_handled_paragraph"
    root.mkdir(mode=0o700)
    write(root / "catalog.json", catalog)
    write(root / "tasks.json", tasks)
    slots = sorted(f"clause.{task}" for task in tasks)
    write(
        root / "freeze.json",
        {
            "protocol": PROTOCOL,
            "archives": parents,
            "settings": r7.SETTINGS,
            "binary": {"path": str(r7.BINARY), "sha256": file_hash(r7.BINARY)},
            "code": code_hashes(),
            "files": {name: file_hash(root / name) for name in ("catalog.json", "tasks.json")},
            "slots": {phase: slots for phase in STAGES},
            "limit_per_family": MAX_COMBINATIONS,
            "selection": "first executable combination ordered by sum of source-local preference "
            "ranks then lexicographic tuple, with no guard or held-out decisions",
            "alternative_generation": "independent session per source paragraph, with up to three "
            "readings per normative sentence and one correction per paragraph for invalid sentences only",
            "controls": "archived whole-policy author, direct answers and shared case mappings, "
            "retrospective reserved oracle, unanimous candidates, independently reviewed policy",
        },
    )
    r7.create_stage(
        root, STAGES[0], packets, blocked, {"freeze.json": file_hash(root / "freeze.json")}
    )


def verified(root, *, binary=False, deep=False):
    receipt = read(root / "freeze.json")
    if (
        receipt["protocol"] != PROTOCOL
        or receipt["code"] != code_hashes()
        or receipt["settings"] != r7.SETTINGS
        or receipt["limit_per_family"] != MAX_COMBINATIONS
    ):
        raise ValueError("registered protocol, settings, candidate budget or code changed")
    if any(file_hash(root / name) != sha for name, sha in receipt["files"].items()):
        raise ValueError("registered source catalog or task inventory changed")
    archives = {key: Path(item["root"]) for key, item in receipt["archives"].items()}
    if archived_inputs(archives, deep=deep) != receipt["archives"]:
        raise ValueError("archived inputs or captures changed")
    if binary and receipt["binary"] != {"path": str(r7.BINARY), "sha256": file_hash(r7.BINARY)}:
        raise ValueError("native binary changed after freeze")
    return receipt, archives


def launch(root, phase, workers):
    verified(root, binary=True)
    registered = r7.registered(root, phase)
    stage = root / phase
    runner = r7.transport()
    with (stage / "dispatch.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (stage / "sealed.json").exists():
            raise ValueError("clause phase already sealed")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(stage, r7.BINARY, job), registered["jobs"]))


def seal_rows(root, phase, *, existing=False):
    stage = root / phase
    registration = r7.registered(root, phase)
    rows = {
        key: {"status": "blocked", "reason": value}
        for key, value in registration["blocked"].items()
    }
    for job in registration["jobs"]:
        folder = stage / "jobs" / job["job_id"]
        terminal = read(folder / "terminal.json")
        template = read(folder / "packet.json")
        row = {
            "status": terminal["status"],
            "terminal": terminal,
            "artifacts": r7.captures(terminal, folder),
        }
        if row["status"] == "captured":
            row["admission"] = admit((folder / "first-message.bin").read_bytes(), job, template)
        else:
            row["admission"] = {
                "sentences": {key: {"status": terminal["status"]} for key in template["focus"]}
            }
        rows[f"{job['arm']}.{job['task']}"] = row
    r7.ensure_independent([rows])
    receipt = {"registration_sha256": file_hash(stage / "registration.json"), "slots": rows}
    if existing:
        if receipt != read(stage / "sealed.json"):
            raise ValueError("sealed clause responses differ from their native captures")
    else:
        write(stage / "sealed.json", receipt)
        counts = Counter(
            item["status"]
            for row in rows.values()
            for item in row.get("admission", {}).get("sentences", {}).values()
        )
        print(phase, "sentence outcomes", dict(counts), flush=True)
    return rows


def seal(root, phase):
    verified(root)
    with (root / phase / "dispatch.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        seal_rows(root, phase)


def correction(root):
    verified(root)
    first = seal_rows(root, STAGES[0], existing=True)
    catalog, tasks = read(root / "catalog.json"), read(root / "tasks.json")
    packets, blocked = {}, {}
    for slot, row in first.items():
        admission = row.get("admission", {})
        errors = {
            key: item["error"]
            for key, item in admission.get("sentences", {}).items()
            if item["status"] == "invalid"
        }
        if not errors:
            blocked[slot] = "no_captured_invalid_sentence"
            continue
        task = tasks[slot.split(".", 1)[1]]
        template = packet(
            catalog[task["family"]]["source"], task["paragraph"], focus=sorted(errors)
        )
        packets[slot] = template | {
            "correction": {
                "first_response_sha256": admission["capture"]["sha256"],
                "first_response": base64.b64decode(admission["capture"]["raw_b64"]).decode(
                    "utf-8", errors="replace"
                ),
                "validation_errors": errors,
            },
            "instructions": template["instructions"]
            + " Correct the listed invalid sentences once.",
        }
    r7.create_stage(
        root,
        STAGES[1],
        packets,
        blocked,
        {f"{STAGES[0]}/sealed.json": file_hash(root / STAGES[0] / "sealed.json")},
    )


def merged_by_family(root, first, second):
    tasks = read(root / "tasks.json")
    merged = {family: {} for family in read(root / "catalog.json")}
    for slot, row in first.items():
        family = tasks[slot.split(".", 1)[1]]["family"]
        before = row.get("admission", {}).get("sentences", {})
        after = second[slot].get("admission", {}).get("sentences", {})
        if any(key not in before or before[key]["status"] != "invalid" for key in after):
            raise ValueError("correction tried to replace a previously valid or unissued sentence")
        for key, value in before.items():
            merged[family][key] = value if key not in after else after[key]
    return merged


def lock_candidates(root):
    study, _ = verified(root)
    first, second = (seal_rows(root, phase, existing=True) for phase in STAGES)
    r7.ensure_independent([first, second])
    clauses = merged_by_family(root, first, second)
    domain = cedar_domain()
    rows = {
        family: enumerate_family(row["source"], clauses[family], domain, study["limit_per_family"])
        for family, row in read(root / "catalog.json").items()
    }
    write(root / "candidates.json", rows)
    write(
        root / "candidate-lock.json",
        {
            name: file_hash(root / name)
            for name in (
                "freeze.json",
                "candidates.json",
                *(f"{phase}/sealed.json" for phase in STAGES),
            )
        },
    )
    print(
        "candidate coverage",
        {family: len(row["candidates"]) for family, row in rows.items()},
        flush=True,
    )


def cohort_data(parent, cohort):
    held, guard = read(parent / "hidden-reference.json"), read(parent / "guard.json")
    if cohort == "r6":
        authors = {key: row["formula"] for key, row in r6.prior_authors(parent).items()}
        mappings = r6.sealed(parent, "case")
    else:
        authors = {
            key.split(".", 1)[1]: row.get("formula")
            for key, (_, row) in r7.author_rows(parent).items()
        }
        mappings = r7.sealed(parent, "case")
    return held, guard, authors, read(parent / "case-custody.json"), mappings


def summarize(results):
    methods = next(iter(results.values()))["fixed"]
    narratives = [row for family in results.values() for row in family["narrative"].values()]
    return {
        "families": len(results),
        "executable_families": sum(bool(row["candidates"]) for row in results.values()),
        "exact_full_families": sum(bool(row["exact_full_candidates"]) for row in results.values()),
        "exact_reserved_families": sum(
            bool(row["exact_reserved_candidates"]) for row in results.values()
        ),
        "fixed": {
            method: {
                metric: sum(row["fixed"][method][metric] for row in results.values())
                for metric in ("correct", "wrong", "unanswered", "exact")
            }
            for method in methods
        },
        "narrative": {
            method: dict(
                Counter(
                    "unanswered"
                    if row["answers"][method] == "unanswered"
                    else "correct"
                    if row["answers"][method] == row["expected"]
                    else "wrong"
                    for row in narratives
                )
            )
            for method in ("direct", *methods)
        },
    }


def score(root):
    lock = read(root / "candidate-lock.json")
    if any(file_hash(root / name) != sha for name, sha in lock.items()):
        raise ValueError("candidate set or selection changed after the holdout freeze")
    study, archives = verified(root, deep=True)
    first, second = (seal_rows(root, phase, existing=True) for phase in STAGES)
    sessions = r7.ensure_independent([first, second])
    data = {cohort: cohort_data(parent, cohort) for cohort, parent in archives.items()}
    catalog, candidates = read(root / "catalog.json"), read(root / "candidates.json")
    if set(catalog) != set(candidates):
        raise ValueError("candidate inventory differs from registered families")
    domain = cedar_domain()
    results = {}
    for key, info in catalog.items():
        cohort, family = info["cohort"], info["family"]
        held, guard, authored, cases, mappings = data[cohort]

        def vector(formula):
            return bits(domain.table(Expr.model_validate(formula))) if formula is not None else None

        reference = vector(held[family]["reviewed"])
        reserved = {int(index): value for index, value in held[family]["rows"].items()}
        all_truth = guard[family] | held[family]["rows"]
        truth = bits(all_truth[str(index)] for index in range(len(domain.rows)))
        if truth != reference:
            raise ValueError("reviewed baseline differs from independent Cedar decisions")
        results[key] = family_results(
            candidates[key],
            vector(authored[family]),
            truth,
            reserved,
            reference,
            {cid: case for cid, case in cases.items() if case["family"] == family},
            mappings,
            domain,
        )
    merged = merged_by_family(root, first, second)
    return {
        "registration_sha256": file_hash(root / "freeze.json"),
        "candidate_lock_sha256": file_hash(root / "candidate-lock.json"),
        "slots_planned": sum(map(len, study["slots"].values())),
        "native_sessions": sessions,
        "cost": {
            phase: usage(rows.values()) for phase, rows in zip(STAGES, (first, second), strict=True)
        }
        | {"total": usage([*first.values(), *second.values()])},
        "final_sentence_status": dict(
            Counter(row["status"] for rows in merged.values() for row in rows.values())
        ),
        "families": results,
        "cohorts": {
            cohort: summarize(
                {key: row for key, row in results.items() if catalog[key]["cohort"] == cohort}
            )
            for cohort in archives
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("freeze", "launch", "seal", "correction", "lock", "score")
    )
    parser.add_argument("root", type=Path)
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        freeze(args.root)
    elif args.action in ("launch", "seal"):
        if args.stage is None:
            parser.error("launch and seal require --stage")
        if args.action == "launch":
            launch(args.root, args.stage, args.workers)
        else:
            seal(args.root, args.stage)
    elif args.action == "correction":
        correction(args.root)
    elif args.action == "lock":
        lock_candidates(args.root)
    else:
        if args.output is None:
            parser.error("score requires --output")
        result = score(args.root)
        write(args.output, result)
        print(result["cohorts"], flush=True)


if __name__ == "__main__":
    main()
