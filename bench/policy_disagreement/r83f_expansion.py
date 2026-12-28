"""Compare source-only specialist and ordinary authors on frozen singleton families."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from . import r83_portfolio as portfolio
from . import r83d_trial as prior
from . import r83e_design as question
from . import r83e_trial as readers
from . import r83fg_native as batch
from . import r83fg_replay as replay
from .authoring import parse_json, recover_json
from .fresh_score import usage
from .r8_clauses import admit, sentences
from .r8_clauses import packet as clause_packet
from .r8_synthesis import enumerate_family
from .study import digest, file_hash, read, stable, write
from .witness import cedar_domain

SEED = "policyproof-r83f-singleton-study-v1"
ARMS = {
    "special": ("interpretation", "attachment"),
    "ordinary": ("ordinary-1", "ordinary-2"),
}
ROLES = {
    "interpretation": (
        "Act as an independent source interpreter. Focus on alternative readings of the source's "
        "conditions, including necessary versus sufficient conditions and the grouping of conjunctions "
        "and disjunctions. Use another meaning only when the supplied text supports it."
    ),
    "attachment": (
        "Act as an independent exception and scope analyst. Examine which condition qualifies one "
        "grant or all compatible grants, and whether an exception modifies a local restriction or a "
        "broader denial. Use explicit target_sentence bindings for cross-sentence exceptions. "
        "Preserve the requirement for an underlying grant when the text retains an existing permission."
    ),
    "ordinary": "Independently translate the source sentences into their usual typed clause readings.",
}


def author_packet(source, role):
    inventory = sentences(source)
    value = clause_packet(source, next(iter(inventory.values())).paragraph)
    value["focus"] = [key for key, row in inventory.items() if not row.structural_note]
    del value["response_schema"]
    value["instructions"] = (
        ROLES[role if role in ROLES else "ordinary"]
        + " "
        + value["instructions"]
        .replace(
            "Return author, packet_sha256 and sentences, a mapping with exactly those IDs.",
            "Return one JSON object with only sentences, a mapping from supplied sentence IDs. "
            "You may leave out an unsupported sentence; include only source-supported readings.",
        )
        .replace(
            "For each sentence, return interpreted with up to three genuinely distinct plausible readings",
            "For each sentence, return interpreted with up to two genuinely distinct plausible readings",
        )
        .replace("Use two or three when there is ambiguity", "Use two when there is ambiguity")
        + " For each supplied sentence add source_excerpt with an exact unique substring of that sentence. "
        "Keep reasons short. The host supplies all receipt and output identifiers."
    )
    return value


def author_decode(raw, issued):
    body = parse_json(recover_json(raw)[0])
    if set(body) != {"sentences"} or not isinstance(body["sentences"], dict):
        raise ValueError("expected only source-linked sentence interpretations")
    submitted, errors = {}, {}
    for key, raw_reading in body["sentences"].items():
        if key not in issued["focus"] or not isinstance(raw_reading, dict):
            raise ValueError("the response contains an unissued source sentence")
        item = dict(raw_reading)
        support = item.pop("source_excerpt", None)
        if (
            not isinstance(support, str)
            or not support.strip()
            or issued["source_sentences"][key].count(support) != 1
        ):
            errors[key] = "source excerpt does not exactly identify the sentence"
            continue
        choices = item.get("readings", [])
        if not isinstance(choices, list) or len(choices) > 2:
            errors[key] = "at most two readings per sentence are allowed"
            continue
        binding = {"author": "host", "packet_sha256": digest(stable(issued))}
        admission = admit(
            stable(binding | {"sentences": {key: item}}), binding, issued | {"focus": [key]}
        )
        row = admission["sentences"][key]
        if row["status"] == "interpreted":
            submitted[key] = row | {"excerpt": support}
        else:
            errors[key] = row.get("error", row.get("reason", "unsupported"))
    return {
        "status": "accepted" if submitted else "unsupported",
        "choices": submitted,
        "errors": errors,
    }


def reader_decode(raw, _):
    return readers.decode(raw)


def panel(baseline, expansion):
    parent, _, catalog, plan, prior_freeze, selected = replay.inputs(baseline)
    if file_hash(expansion / "lock.json") != prior_freeze["expansion_lock_sha256"]:
        raise ValueError("singleton study requires the frozen R8.3c expansion")
    rows = read(expansion / "candidates.json")
    if (
        file_hash(expansion / "candidates.json")
        != read(expansion / "lock.json")["candidates_sha256"]
    ):
        raise ValueError("frozen expanded candidates changed")
    eligible = set()
    domain = cedar_domain()
    for key, original in rows.items():
        vectors = portfolio.compiled_vectors(original, domain)
        if vectors != plan["families"][key]["vectors"]:
            raise ValueError("candidate order or behavior differs from the frozen question study")
        if len(vectors) == 1:
            eligible.add(key)
    return parent, catalog, plan, selected, rows, eligible


def register_authors(baseline, expansion, offline, root):
    _, catalog, _, _, _, eligible = panel(baseline, expansion)
    if read(offline)["baseline_sha256"] != file_hash(baseline / "selection-lock.json"):
        raise ValueError("offline replay uses a different baseline")
    packets = {
        f"{key}.{role}": author_packet(catalog[key]["source"], role)
        for key in sorted(eligible)
        for roles in ARMS.values()
        for role in roles
    }
    batch.register(
        root,
        "authorship",
        packets,
        (
            baseline / "selection-lock.json",
            expansion / "lock.json",
            offline,
        ),
        (__file__, replay.__file__),
    )


def enriched(original, records, source, domain):
    """Keep old readings in place and append independently sourced alternatives."""
    choices = {
        key: row | {"readings": list(row["readings"])} for key, row in original["choices"].items()
    }
    inventory = sentences(source)
    for role, record in records.items():
        for key, response in record.get("choices", {}).items():
            readings = choices[key]["readings"]
            for item in response["readings"]:
                semantic = {name: value for name, value in item.items() if name != "reason"}
                if any(
                    semantic == {name: value for name, value in old.items() if name != "reason"}
                    for old in readings
                ):
                    continue
                start = inventory[key].span.start + inventory[key].text.index(response["excerpt"])
                choices[key].setdefault("appended", []).append(
                    {
                        "index": len(readings),
                        "role": role,
                        "excerpt": response["excerpt"],
                        "start": start,
                        "end": start + len(response["excerpt"]),
                    }
                )
                readings.append(item)
    result = enumerate_family(source, choices, domain)
    incumbent = original["selected"]
    if incumbent not in {item["vector"] for item in result["candidates"]}:
        raise ValueError("expanded singleton inventory lost its original behavior")
    result["selected"] = incumbent
    return result


def freeze_expansion(baseline, expansion, authors, root):
    _, catalog, prior_plan, selected, old, eligible = panel(baseline, expansion)
    contributions = batch.sealed(authors, author_decode)
    if set(contributions) != {
        f"{key}.{role}" for key in eligible for roles in ARMS.values() for role in roles
    }:
        raise ValueError("authoring did not use matched generation on every singleton")
    domain = cedar_domain()
    result = {}
    for key, row in prior_plan["families"].items():
        incumbent = selected[key]["random_split"]["vector"]
        results = {}
        for arm, roles in ARMS.items():
            if key in eligible:
                candidate = enriched(
                    old[key],
                    {role: contributions[f"{key}.{role}"] for role in roles},
                    catalog[key]["source"],
                    domain,
                )
                vectors = portfolio.compiled_vectors(candidate, domain)
            else:
                candidate, vectors = None, [incumbent]
            if incumbent not in vectors:
                raise ValueError("incumbent absent from the planned question inventory")
            tree = question.random_tree(vectors, row["permitted"], f"{SEED}/{key}")
            results[arm] = {
                "candidate_inventory": candidate,
                "vectors": vectors,
                "tree": tree,
                "development_signatures": len(
                    {tuple(v[i] for i in row["permitted"]) for v in vectors}
                ),
                "eligible_first_questions": question.separating(vectors, row["permitted"]),
            }
        result[key] = {
            "incumbent": incumbent,
            "permitted": row["permitted"],
            "singleton_trigger": key in eligible,
            "arms": results,
        }
    root.mkdir(mode=0o700)
    write(root / "expansion.json", result)
    write(
        root / "expansion-lock.json",
        {
            "expansion_sha256": file_hash(root / "expansion.json"),
            "baseline_sha256": file_hash(baseline / "selection-lock.json"),
            "authors": str(authors.resolve()),
            "authors_sha256": file_hash(authors / "sessions/sealed.json"),
            "code_sha256": file_hash(Path(__file__)),
            "seed": SEED,
        },
    )


def inventory(root, baseline):
    lock = read(root / "expansion-lock.json")
    if (
        lock["expansion_sha256"] != file_hash(root / "expansion.json")
        or lock["baseline_sha256"] != file_hash(baseline / "selection-lock.json")
        or lock["authors_sha256"] != file_hash(Path(lock["authors"]) / "sessions/sealed.json")
        or lock["code_sha256"] != file_hash(Path(__file__))
    ):
        raise ValueError("F inventory differs from its freeze")
    return read(root / "expansion.json"), lock


def register_questions(root, baseline):
    rows, _ = inventory(root, baseline)
    _, _, catalog, _, _, _ = replay.inputs(baseline)
    existing = readers.sealed(baseline)
    packets, assignments = {}, {}
    domain = cedar_domain()
    for key, row in rows.items():
        assignments[key] = {}
        for arm, data in row["arms"].items():
            assignments[key][arm] = {}
            for index in sorted(question.question_rows(data["tree"])):
                if index not in row["permitted"]:
                    raise ValueError("new question uses a reserved row")
                packet = readers.packet(catalog[key]["source"], domain.rows[index])
                sha = digest(stable(packet))
                if sha not in existing:
                    packets[sha] = packet
                assignments[key][arm][str(index)] = sha
    if len(packets) > 36:
        raise ValueError("singleton question count exceeds the depth-two budget")
    write(root / "custody.json", assignments)
    batch.register(
        root / "questions",
        "question",
        packets,
        (
            root / "expansion-lock.json",
            root / "custody.json",
            baseline / "reader/sealed.json",
        ),
        (__file__, readers.__file__),
    )


def question_data(root, baseline):
    new = batch.sealed(root / "questions", reader_decode)
    existing = readers.sealed(baseline)
    if new.keys() & existing.keys():
        raise ValueError("historical blind reader packet was issued again")
    return new, existing, read(root / "custody.json")


def select(root, baseline):
    rows, _ = inventory(root, baseline)
    new, existing, assignments = question_data(root, baseline)
    captured = existing | new
    chosen = {
        key: {
            arm: question.replay(
                item["tree"],
                item["vectors"],
                row["incumbent"],
                readers.reader_reply(assignments[key][arm], captured),
            )
            for arm, item in row["arms"].items()
        }
        for key, row in rows.items()
    }
    write(root / "selection.json", chosen)
    write(
        root / "selection-lock.json",
        {
            name: file_hash(root / name)
            for name in (
                "selection.json",
                "expansion-lock.json",
                "custody.json",
                "questions/sessions/sealed.json",
            )
        },
    )


def locked_selection(root, baseline):
    inventory(root, baseline)
    lock = read(root / "selection-lock.json")
    required = {
        "selection.json",
        "expansion-lock.json",
        "custody.json",
        "questions/sessions/sealed.json",
    }
    if lock.keys() != required or any(file_hash(root / name) != sha for name, sha in lock.items()):
        raise ValueError("F selection differs from its lock")
    return read(root / "selection.json")


def score(root, baseline):
    chosen = locked_selection(root, baseline)
    rows, lock = inventory(root, baseline)
    parent, _, _, _, frozen, _ = replay.inputs(baseline)
    truth = prior.trusted_guards(frozen, {key: row["permitted"] for key, row in rows.items()})
    new, existing, assignments = question_data(root, baseline)
    picked = portfolio.policies(parent)
    trusted, readers_by_arm = {}, {arm: set() for arm in ARMS}
    for key, row in rows.items():
        picked[key]["choices"]["incumbent"] = {"source": "incumbent", "vector": row["incumbent"]}
        trusted[key] = {}
        for arm, item in row["arms"].items():
            live = chosen[key][arm]
            control = question.replay(
                item["tree"], item["vectors"], row["incumbent"], question.trusted_reply(truth[key])
            )
            trusted[key][arm] = control
            for label, decision in ((f"{arm}_live", live), (f"{arm}_trusted", control)):
                picked[key]["choices"][label] = {"source": label, "vector": decision["vector"]}
            picked[key]["alternatives"][arm] = item["vectors"]
            readers_by_arm[arm].update(
                assignments[key][arm][str(event["row"])] for event in live["observations"]
            )
    full = portfolio.score(parent, picked)
    methods = (
        *[f"{arm}_{model}" for arm in ARMS for model in ("live", "trusted")],
        "oracle_special",
        "oracle_ordinary",
    )
    result = question.summarized(full, methods)
    authors = batch.sealed(Path(lock["authors"]), author_decode)
    result.update(
        {
            "families_triggered": [key for key, row in rows.items() if row["singleton_trigger"]],
            "trusted": trusted,
            "capture_status": {
                arm: dict(Counter(row[arm]["status"] for row in chosen.values())) for arm in ARMS
            },
            "new_reader_correctness": reader_quality(new, assignments, truth),
            "cost": {
                "authors": {
                    arm: usage(
                        record for key, record in authors.items() if key.split(".")[-1] in roles
                    )
                    for arm, roles in ARMS.items()
                },
                "new_reader_panel": usage(new.values()),
                "retained_reader_packets": len(
                    {
                        sha
                        for arms in assignments.values()
                        for values in arms.values()
                        for sha in values.values()
                        if sha in existing
                    }
                ),
                "realized_paths": {
                    arm: usage((new | existing)[key] for key in keys)
                    for arm, keys in readers_by_arm.items()
                },
            },
        }
    )
    return result


def reader_quality(new, assignments, truth):
    expected = {
        sha: truth[key][int(index)]
        for key, arms in assignments.items()
        for values in arms.values()
        for index, sha in values.items()
    }
    return dict(
        Counter(
            capture["status"]
            if capture["status"] != "accepted"
            else "correct"
            if (capture["verdict"] == "allow") == expected[sha]
            else "wrong"
            for sha, capture in new.items()
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "register-authors",
            "launch",
            "seal-authors",
            "freeze",
            "register-questions",
            "seal-questions",
            "select",
            "score",
        ),
    )
    parser.add_argument("root", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--expansion", type=Path)
    parser.add_argument("--offline", type=Path)
    parser.add_argument("--authors", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    if args.action == "register-authors":
        if not all((args.baseline, args.expansion, args.offline)):
            parser.error("author registration requires baseline, expansion and offline replay")
        register_authors(args.baseline, args.expansion, args.offline, args.root)
    elif args.action == "launch":
        batch.launch(args.root, args.workers)
    elif args.action == "seal-authors":
        batch.seal(args.root, author_decode)
    elif args.action == "seal-questions":
        batch.seal(args.root / "questions", reader_decode)
    elif args.action == "freeze":
        if not all((args.baseline, args.expansion, args.authors)):
            parser.error("freeze requires baseline, expansion and sealed authors")
        freeze_expansion(args.baseline, args.expansion, args.authors, args.root)
    elif args.action == "register-questions":
        register_questions(args.root, args.baseline)
    elif args.action == "select":
        select(args.root, args.baseline)
    else:
        if not all((args.baseline, args.output)):
            parser.error("score requires baseline and output")
        write(args.output, score(args.root, args.baseline))


if __name__ == "__main__":
    main()
