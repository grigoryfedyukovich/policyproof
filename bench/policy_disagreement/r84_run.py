"""Run the registered Cedar transfer pipeline without evaluation labels."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import r7_transfer as native
from . import r83_alternatives as alternatives
from . import r83_portfolio as portfolio
from . import r83e_design as questions
from . import r83e_trial as readers
from . import r83f_expansion as authors
from . import r83fg_native as batches
from . import r83g_mapping as mapping
from . import r84_core as core
from . import r84_panel as panel
from . import structured
from .authoring import parse_json, recover_json
from .r8_clauses import sentences
from .r8_synthesis import enumerate_family
from .review_trial import CEDAR_VOCABULARY
from .study import digest, file_hash, read, stable, write
from .witness import cedar_domain

AUTHOR_STAGES = (
    "clauses",
    "sentence-recovery",
    "sentence-diagnostic",
    "whole",
    "whole-diagnostic",
    "singleton",
)
NARRATIVE_STAGES = ("mapping", "mapping-retry", "direct", "direct-retry")


def settings():
    return batches.fingerprint(
        Path(__file__).with_name(f"{name}.py")
        for name in (
            "r84_run",
            "r84_core",
            "r84_panel",
            "r84_score",
            "r83fg_native",
            "r83f_expansion",
            "r83e_trial",
            "r83e_design",
            "r83_alternatives",
            "r83g_mapping",
            "r8_clauses",
            "r8_synthesis",
            "structured",
            "witness",
        )
    )


def add(path, data):
    if not path.exists():
        write(path, data)
    elif path.read_bytes() != stable(data):
        raise ValueError(f"sealed artifact differs on replay: {path}")


def freeze(panel_root, root, replay):
    (sources,) = panel.read_panel(panel_root)
    if len(sources) != core.CONFIG.families or read(replay)["narrative_correct"] != 92:
        raise ValueError("new panel and qualified development replay are required")
    anchors = [
        [r for r in sentences(item["source"]).values() if not r.structural_note]
        for item in sources.values()
    ]
    normative = sum(map(len, anchors))
    paragraphs = sum(len({r.paragraph for r in group}) for group in anchors)
    n = len(sources)
    maximum = {
        "clauses": paragraphs,
        "sentence-recovery": normative,
        "sentence-diagnostic": normative,
        "whole": n,
        "whole-diagnostic": n,
        "singleton": n * 4,
        "questions": n * 6,
        **dict.fromkeys(NARRATIVE_STAGES, n * 6),
    }
    root.mkdir(mode=0o700)
    (root / "batches").mkdir(mode=0o700)
    write(
        root / "freeze.json",
        {
            "version": core.CONFIG.version,
            "config": core.CONFIG.record(),
            "code": settings(),
            "panel": str(panel_root.resolve()),
            "panel_sha256": file_hash(panel_root / "freeze.json"),
            "archive_replay": str(replay.resolve()),
            "archive_sha256": file_hash(replay),
            "maximum_slots": maximum,
            "maximum_tokens_at_output_admission_cap": sum(maximum.values())
            * native.SETTINGS["output_tokens"],
            "procedure_delta": "prospective source-hash seeds and a single registered sentence "
            "recovery sequence, with matching timeout or abstention retries for direct and mapping",
        },
    )


def registered(root):
    record = read(root / "freeze.json")
    if (
        record["version"] != core.CONFIG.version
        or record["config"] != core.CONFIG.record()
        or record["code"] != settings()
        or record["panel_sha256"] != file_hash(Path(record["panel"]) / "freeze.json")
        or record["archive_sha256"] != file_hash(Path(record["archive_replay"]))
    ):
        raise ValueError("registered source, code, or settings changed")
    return record


def decode(stage):
    if stage in ("clauses", "sentence-recovery", "sentence-diagnostic", "singleton"):
        return authors.author_decode
    return {
        "whole": whole_decode,
        "whole-diagnostic": whole_decode,
        "questions": authors.reader_decode,
        "mapping": first_map,
        "mapping-retry": mapping.decode,
        "direct": direct_answer,
        "direct-retry": direct_answer,
    }[stage]


def phase_receipt(root, stage):
    return root / "batches" / stage / "sessions/sealed.json"


def dispatch(root, stage, packets, workers, parents=()):
    if len(packets) > registered(root)["maximum_slots"][stage]:
        raise ValueError(f"{stage} exceeds registered exposure")
    target = root / "batches" / stage
    if not target.exists():
        batches.register(
            target, stage, packets, [root / "freeze.json", *parents], (__file__, core.__file__)
        )
    _, jobs = batches.verified(target)
    if {job["task"]: job["packet_sha256"] for job in jobs} != {
        key: digest(stable(packet)) for key, packet in packets.items()
    }:
        raise ValueError(f"{stage} inputs differ from their freeze")
    if not phase_receipt(root, stage).exists():
        batches.launch(target, workers)
        batches.seal(target, decode(stage))
    return batches.sealed(target, decode(stage))


def author_packet(source, focus, diagnostic=None):
    packet = authors.author_packet(source, "ordinary") | {"focus": focus}
    if diagnostic is not None:
        packet["diagnostic"] = diagnostic
        packet["instructions"] += (
            " Repair only the listed unresolved sentence using the surrounding source."
        )
    return packet


def whole_packet(source, diagnostic=None):
    value = structured.make_packet(native.contract(source))
    del value["response_schema"]
    value["instructions"] = (
        "Compose the complete Boolean allow decision using the supplied source and input declarations. "
        "Include default denial, all grants and overriding restrictions. Return JSON with status translated "
        "and program containing steps and citations, or status abstain and reason. Number steps from zero. "
        "A ref step has field, a const step value, and other steps inputs listing earlier step indices. "
        "Use only ref, const, and, or, not, eq, ne, branch. Use every step and make the last step the "
        "decision. Include literal excerpts with clause_ids in citations. The host sets all identifiers."
    )
    if diagnostic is not None:
        value["compiler_diagnostic"] = diagnostic
    return value


def whole_decode(raw, packet):
    reply = parse_json(recover_json(raw)[0])
    if (
        reply.get("status") == "abstain"
        and set(reply) == {"status", "reason"}
        and isinstance(reply["reason"], str)
        and reply["reason"].strip()
    ):
        return reply
    if (
        set(reply) != {"status", "program"}
        or reply["status"] != "translated"
        or not isinstance(reply["program"], dict)
    ):
        raise ValueError("expected a complete translated program")
    source = "\n\n".join(item["text"] for item in packet["clauses"].values())
    program = structured.Program.model_validate(reply["program"] | {"target": "allow"})
    native.bound_program(program)
    compiled = structured.construct(native.contract(source), program, "host")
    return {"status": "accepted", "formula": native.expression(compiled.model_dump(mode="json"))}


def collect(sources, phases):
    data = {
        key: {
            anchor: {"status": "unresolved"}
            for anchor, row in sentences(info["source"]).items()
            if not row.structural_note
        }
        for key, info in sources.items()
    }
    for phase in phases:
        for slot, response in phase.items():
            key, target = slot.split("/", 1)
            if target in data[key] and data[key][target]["status"] != "interpreted":
                data[key][target] = {"status": response["status"]}
            for anchor, item in response.get("choices", {}).items():
                if data[key][anchor]["status"] == "interpreted":
                    raise ValueError("sentence retry would overwrite an accepted reading")
                data[key][anchor] = item
    return data


def clause_rounds(root, sources, workers):
    packets = {}
    for key, info in sources.items():
        paragraphs = {}
        for anchor, row in sentences(info["source"]).items():
            if not row.structural_note:
                paragraphs.setdefault(row.paragraph, []).append(anchor)
        packets.update(
            {f"{key}/{p}": author_packet(info["source"], scope) for p, scope in paragraphs.items()}
        )
    first = dispatch(root, "clauses", packets, workers)
    accepted = collect(sources, (first,))
    retry = {}
    for key, family in accepted.items():
        siblings = {
            anchor: row["readings"][:1]
            for anchor, row in family.items()
            if row["status"] == "interpreted"
        }
        for anchor, row in family.items():
            if row["status"] != "interpreted":
                retry[f"{key}/{anchor}"] = author_packet(
                    sources[key]["source"],
                    [anchor],
                    {
                        "prior_status": row["status"],
                        "admitted_siblings": siblings,
                    },
                )
    second = dispatch(root, "sentence-recovery", retry, workers, [phase_receipt(root, "clauses")])
    corrections = {}
    for slot, row in second.items():
        issue = row.get("error")
        if row["status"] == "unsupported":
            issue = row.get("errors", {}).get(slot.split("/", 1)[1])
        if issue and (row["status"] == "invalid" or issue.startswith("source excerpt")):
            corrections[slot] = retry[slot] | {"compiler_diagnostic": issue}
    third = dispatch(
        root,
        "sentence-diagnostic",
        corrections,
        workers,
        [phase_receipt(root, "sentence-recovery")],
    )
    return collect(sources, (first, second, third))


def merge_on_whole(old, contributions, source, domain):
    merged = dict(old["choices"])
    for response in contributions.values():
        for anchor, choice in response.get("choices", {}).items():
            if merged[anchor]["status"] != "interpreted":
                merged[anchor] = choice
    base = enumerate_family(source, merged, domain)
    return authors.enriched(base, contributions, source, domain) if base["candidates"] else base


def author(root, workers):
    record = registered(root)
    (sources,) = panel.read_panel(Path(record["panel"]))
    domain = cedar_domain()
    captured = clause_rounds(root, sources, workers)
    initial = {
        key: enumerate_family(sources[key]["source"], rows, domain)
        for key, rows in captured.items()
    }
    needed = {
        key: whole_packet(sources[key]["source"])
        for key, item in initial.items()
        if not item["candidates"]
    }
    whole = dispatch(root, "whole", needed, workers, [phase_receipt(root, "sentence-diagnostic")])
    corrections = {
        key: whole_packet(sources[key]["source"], row.get("error", "Invalid program."))
        for key, row in whole.items()
        if row["status"] == "invalid"
    }
    corrected = dispatch(
        root, "whole-diagnostic", corrections, workers, [phase_receipt(root, "whole")]
    )
    base, singleton = {}, {}
    for key, info in sources.items():
        row = initial[key]
        whole_choice = corrected.get(key, whole.get(key, {}))
        incumbent = row["selected"]
        if incumbent is None and whole_choice.get("status") == "accepted":
            incumbent = portfolio.vector(whole_choice["formula"], domain)
        completed, _ = alternatives.complete_literal_requirements(info["source"], row, domain)
        expanded, _ = alternatives.expand_family(info["source"], completed, domain)
        incumbent = expanded["selected"] if incumbent is None else incumbent
        vectors = core.pool(portfolio.compiled_vectors(expanded, domain), incumbent)
        base[key] = {"inventory": expanded, "vectors": vectors, "incumbent": incumbent}
        if len(vectors) == 1:
            for roles in authors.ARMS.values():
                for role in roles:
                    singleton[f"{key}/{role}"] = authors.author_packet(info["source"], role)
    add(root / "base.json", base)
    responses = dispatch(root, "singleton", singleton, workers, [root / "base.json"])
    result = {}
    for key, row in base.items():
        result[key] = {
            "incumbent": row["incumbent"],
            "singleton": len(row["vectors"]) == 1,
            "arms": {},
        }
        for arm, roles in authors.ARMS.items():
            vectors, candidate = row["vectors"], row["inventory"]
            source = sources[key]["source"]
            if len(vectors) == 1:
                contributions = {role: responses[f"{key}/{role}"] for role in roles}
                candidate = (
                    authors.enriched(candidate, contributions, source, domain)
                    if candidate["candidates"]
                    else merge_on_whole(candidate, contributions, source, domain)
                )
                vectors = core.pool(portfolio.compiled_vectors(candidate, domain), row["incumbent"])
            permitted = sources[key]["permitted"]
            result[key]["arms"][arm] = {
                "vectors": vectors,
                "tree": core.plan(vectors, permitted, sources[key]["seed"]),
                "development_signatures": len({tuple(v[i] for i in permitted) for v in vectors}),
                "admission": candidate,
            }
    add(root / "inventory.json", result)
    add(root / "inventory-lock.json", {"inventory_sha256": file_hash(root / "inventory.json")})


def select(root, workers):
    record = registered(root)
    (sources,) = panel.read_panel(Path(record["panel"]))
    if read(root / "inventory-lock.json")["inventory_sha256"] != file_hash(root / "inventory.json"):
        raise ValueError("candidate inventory differs from its lock")
    inventory = read(root / "inventory.json")
    assignments, packets = {}, {}
    domain = cedar_domain()
    for key, row in inventory.items():
        assignments[key] = {}
        for arm, info in row["arms"].items():
            entries = {}
            for index in sorted(questions.question_rows(info["tree"])):
                if index not in sources[key]["permitted"]:
                    raise ValueError("question outside the registered development split")
                packet = readers.packet(sources[key]["source"], domain.rows[index])
                identifier = digest(stable(packet))
                packets[identifier] = packet
                entries[str(index)] = identifier
            assignments[key][arm] = entries
    add(root / "question-assignments.json", assignments)
    replies = dispatch(
        root,
        "questions",
        packets,
        workers,
        [root / "inventory-lock.json", root / "question-assignments.json"],
    )
    rows = {}
    for key, row in inventory.items():
        rows[key] = {
            "no_questions": {"vector": row["incumbent"], "status": "incumbent", "observations": []}
        }
        for arm, info in row["arms"].items():
            rows[key][arm] = core.choose(
                info["tree"],
                info["vectors"],
                row["incumbent"],
                readers.reader_reply(assignments[key][arm], replies),
            )
    add(root / "policies.json", rows)
    add(
        root / "policy-lock.json",
        {
            name: file_hash(root / name)
            for name in (
                "inventory-lock.json",
                "policies.json",
                "question-assignments.json",
                "batches/questions/sessions/sealed.json",
            )
        },
    )


def first_map(raw, _):
    reply = parse_json(recover_json(raw)[0])
    if (
        reply.get("status") == "abstain"
        and set(reply) == {"status", "reason"}
        and isinstance(reply["reason"], str)
        and reply["reason"].strip()
    ):
        return reply
    if (
        set(reply) != {"status", "facts"}
        or reply["status"] != "mapped"
        or not isinstance(reply["facts"], dict)
    ):
        raise ValueError("expected a mapping or abstention")
    if (
        not reply["facts"]
        or set(reply["facts"]) - set(CEDAR_VOCABULARY)
        or any(type(value) is not bool for value in reply["facts"].values())
    ):
        raise ValueError("invalid typed fact assignments")
    return {"status": "accepted", "facts": reply["facts"]}


def direct_answer(raw, _):
    reply = parse_json(recover_json(raw)[0])
    if (
        set(reply) != {"verdict", "reason"}
        or reply["verdict"] not in ("yes", "no", "open", "abstain")
        or not isinstance(reply["reason"], str)
        or not reply["reason"].strip()
    ):
        raise ValueError("expected a direct verdict and explanation")
    return reply | {"status": "abstain" if reply["verdict"] == "abstain" else "accepted"}


def narrative_packets(sources, requests):
    mappers, direct = {}, {}
    for key, family in requests.items():
        for name, scenario in family.items():
            case = f"{key}/{name}"
            mappers[case] = {
                "scenario": scenario,
                "fields": CEDAR_VOCABULARY,
                "instructions": "Map only stated scenario facts into the six Boolean fields. Omit unknown fields. "
                "Return JSON with status mapped and facts, or status abstain and reason. "
                "Partial mappings are allowed. Do not decide permission.",
            }
            direct[case] = {
                "source": sources[key]["source"],
                "scenario": scenario,
                "instructions": "Determine whether the policy allows the request. Use yes if every compatible "
                "completion allows it, no if all deny, and open if compatible completions disagree. "
                "If unable to settle it, abstain. Return one JSON object with verdict and reason.",
            }
    return mappers, direct


def policy_lock(root):
    lock = read(root / "policy-lock.json")
    if lock.keys() != {
        "inventory-lock.json",
        "policies.json",
        "question-assignments.json",
        "batches/questions/sessions/sealed.json",
    } or any(file_hash(root / name) != expected for name, expected in lock.items()):
        raise ValueError("chosen policies changed")
    return read(root / "policies.json")


def narratives(root, workers):
    record = registered(root)
    policy_lock(root)
    sources, requests = panel.read_panel(Path(record["panel"]), narratives=True)
    mappers, direct = narrative_packets(sources, requests)
    parents = [root / "policy-lock.json", Path(record["panel"]) / "requests.json"]
    each = max(1, workers // 2)

    def collect_mapping():
        first = dispatch(root, "mapping", mappers, each, parents)
        retry = {
            key: mapping.packet(mappers[key]["scenario"])
            for key, row in first.items()
            if row["status"] in core.FAILURES
        }
        dispatch(root, "mapping-retry", retry, each, [phase_receipt(root, "mapping")])

    def collect_direct():
        first = dispatch(root, "direct", direct, each, parents)
        retry = {key: direct[key] for key, row in first.items() if row["status"] in core.FAILURES}
        dispatch(root, "direct-retry", retry, each, [phase_receipt(root, "direct")])

    with ThreadPoolExecutor(max_workers=2 if workers > 1 else 1) as pool:
        for future in [pool.submit(run) for run in (collect_mapping, collect_direct)]:
            future.result()
    add(
        root / "narrative-lock.json",
        {
            f"batches/{stage}/sessions/sealed.json": file_hash(phase_receipt(root, stage))
            for stage in NARRATIVE_STAGES
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "author", "select", "narratives", "run"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--panel", type=Path)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 13), default=6)
    args = parser.parse_args()
    if args.action == "freeze":
        if args.panel is None or args.replay is None:
            parser.error("freeze requires panel and qualified replay")
        freeze(args.panel, args.root, args.replay)
    if args.action in ("author", "run"):
        author(args.root, args.workers)
    if args.action in ("select", "run"):
        select(args.root, args.workers)
    if args.action in ("narratives", "run"):
        narratives(args.root, args.workers)


if __name__ == "__main__":
    main()
