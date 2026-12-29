"""Freeze and run the prospective same-request Cedar hybrid comparison."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import r7_transfer as native
from . import r83fg_native as batches
from . import r83g_mapping as mapping
from . import r84_core as core
from . import r84_panel as panel
from . import r84_run as previous
from . import r85_source_checks as author
from . import r86_panel as enrollment
from . import r86_transport as transport
from .review_trial import TRANSPORT
from .study import digest, file_hash, read, stable, write

VERSION = "policyproof-r86-hybrid-v1"
FAMILIES = 32
REQUESTS_PER_FAMILY = 6
NARRATIVE_STAGES = ("direct", "direct-retry", "mapping", "mapping-retry")
STAGES = ("author", *NARRATIVE_STAGES)
DECODE = {
    "author": author.admit,
    "direct": previous.direct_answer,
    "direct-retry": previous.direct_answer,
    "mapping": previous.first_map,
    "mapping-retry": mapping.decode,
}


def settings():
    return {
        "version": VERSION,
        "families": FAMILIES,
        "reserved_fixed_per_family": 48,
        "full_profiles_per_family": 64,
        "requests_per_family": REQUESTS_PER_FAMILY,
        "maximum_slots": {
            "author": FAMILIES,
            **dict.fromkeys(NARRATIVE_STAGES, FAMILIES * REQUESTS_PER_FAMILY),
        },
        "native": native.SETTINGS,
        "retry_statuses": sorted(core.FAILURES),
        "primary": "retry-inclusive hybrid minus retry-inclusive direct narrative correctness",
        "uncertainty": "10,000 paired whole-family bootstrap resamples",
        "author_rule": "one checked host-composed reply per family",
        "routing": "skip mapping without an executable policy and preserve formal yes, no and open",
        "direct_reuse": "same retry-inclusive direct reply used on every hybrid fallback",
        "standalone_cost": "charge only policy setup, issued mappings and the direct attempts actually routed",
        "transport_notice": transport.NOTICE,
    }


def code():
    names = (
        "r86_run",
        "r86_score",
        "r86_transport",
        "r86_panel",
        "r85_source_checks",
        "r85_composed",
        "r85_context_replay",
        "r85_replay",
        "r84_run",
        "r84_core",
        "r84_panel",
        "r84_score",
        "r84_replay",
        "r83_portfolio",
        "r83fg_native",
        "r83g_mapping",
        "r8_clauses",
        "r8_synthesis",
        "r7_transfer",
        "structured",
        "authoring",
        "witness",
        "study",
    )
    return batches.fingerprint(
        [TRANSPORT, *(Path(__file__).with_name(f"{name}.py") for name in names)]
    )


def author_packets(sources):
    return {
        key: author.packet(row["source"], transport.author_id("author", key))
        for key, row in sources.items()
    }


def narrative_packets(sources, requests):
    first_map, direct = previous.narrative_packets(sources, requests)
    return {
        "direct": direct,
        "direct-retry": direct,
        "mapping": first_map,
        "mapping-retry": {
            key: mapping.packet(packet["scenario"]) for key, packet in first_map.items()
        },
    }


def packet_index(stage, packets):
    launcher = (
        native.transport().LAUNCHER.replace(
            "8192 tokens", f"{native.SETTINGS['output_tokens']} tokens"
        )
        if stage == "author"
        else None
    )
    result = {}
    for key, packet in packets.items():
        raw = stable(packet)
        packet_hash = digest(raw)
        prefix = (
            launcher.format(digest=packet_hash, author=packet["author"]).encode()
            if launcher
            else b""
        )
        result[key] = {"packet_sha256": packet_hash, "prompt_sha256": digest(prefix + raw)}
    return result


def freeze(root, panel_path, qualification):
    enrollment.verify_custody(panel_path)
    sources, requests = panel.read_panel(panel_path, narratives=True)
    if (
        len(sources) != FAMILIES
        or requests.keys() != sources.keys()
        or any(len(value) != REQUESTS_PER_FAMILY for value in requests.values())
        or not read(qualification)["qualified"]
    ):
        raise ValueError("R8.6 requires the qualified method and the complete independent panel")
    planned = {"author": author_packets(sources), **narrative_packets(sources, requests)}
    root.mkdir(mode=0o700)
    (root / "batches").mkdir(mode=0o700)
    write(
        root / "prompt-lock.json",
        {stage: packet_index(stage, packets) for stage, packets in planned.items()},
    )
    record = settings()
    write(
        root / "freeze.json",
        {
            "config": record,
            "panel": str(panel_path.resolve()),
            "panel_sha256": file_hash(panel_path / "freeze.json"),
            "qualification": str(qualification.resolve()),
            "qualification_sha256": file_hash(qualification),
            "prompt_lock_sha256": file_hash(root / "prompt-lock.json"),
            "native_binary_sha256": file_hash(native.BINARY),
            "code": code(),
            "maximum_admissible_output_tokens": sum(record["maximum_slots"].values())
            * native.SETTINGS["output_tokens"],
        },
    )


def registered(root, *, binary=False):
    record = read(root / "freeze.json")
    if (
        record["config"] != settings()
        or record["code"] != code()
        or record["panel_sha256"] != file_hash(Path(record["panel"]) / "freeze.json")
        or record["qualification_sha256"] != file_hash(Path(record["qualification"]))
        or record["prompt_lock_sha256"] != file_hash(root / "prompt-lock.json")
        or (binary and record["native_binary_sha256"] != file_hash(native.BINARY))
    ):
        raise ValueError("R8.6 code, inputs or registration changed")
    return record


def phase_receipt(root, stage):
    return root / "batches" / stage / transport.PHASE / "sealed.json"


def dispatch(root, stage, packets, workers, parents=()):
    manifest = registered(root, binary=True)
    expected = read(root / "prompt-lock.json")[stage]
    issued = packet_index(stage, packets)
    if (
        len(issued) > manifest["config"]["maximum_slots"][stage]
        or any(expected.get(key) != value for key, value in issued.items())
        or (stage in ("author", "direct") and issued.keys() != expected.keys())
    ):
        raise ValueError(f"{stage} prompts or slots differ from the freeze")
    target = root / "batches" / stage
    if not target.exists():
        transport.register(
            target,
            stage,
            packets,
            [root / "freeze.json", *parents],
            [__file__],
            bound=stage == "author",
        )
    _, jobs = batches.verified(target, binary=True)
    if issued != {
        job["task"]: {field: job[field] for field in ("packet_sha256", "prompt_sha256")}
        for job in jobs
    }:
        raise ValueError(f"{stage} registration differs from the frozen prompt bytes")
    if not phase_receipt(root, stage).exists():
        transport.launch(target, workers)
        batches.seal(target, DECODE[stage])
    return batches.sealed(target, DECODE[stage])


def policy_record(rows):
    return {
        key: {
            "status": row["status"],
            "formula": row.get("formula"),
            "unchecked_formula": row.get("unchecked", row).get("formula"),
            "findings": row.get("findings", []),
        }
        for key, row in rows.items()
    }


def author_policies(root, workers):
    record = registered(root, binary=True)
    (sources,) = panel.read_panel(Path(record["panel"]))
    rows = dispatch(root, "author", author_packets(sources), workers)
    previous.add(root / "policies.json", policy_record(rows))
    previous.add(
        root / "policy-lock.json",
        {
            "policies.json": file_hash(root / "policies.json"),
            "author_seal": file_hash(phase_receipt(root, "author")),
        },
    )


def policy_lock(root):
    lock = read(root / "policy-lock.json")
    if lock != {
        "policies.json": file_hash(root / "policies.json"),
        "author_seal": file_hash(phase_receipt(root, "author")),
    }:
        raise ValueError("registered policy choices changed")
    return read(root / "policies.json")


def routed_mapping_keys(policies, cases):
    return {key for key in cases if policies[key.split("/", 1)[0]]["status"] == "accepted"}


def retry_keys(rows):
    return {key for key, row in rows.items() if row["status"] in core.FAILURES}


def narratives(root, workers):
    record = registered(root, binary=True)
    policies = policy_lock(root)
    source_path = Path(record["panel"])
    sources, requests = panel.read_panel(source_path, narratives=True)
    packets = narrative_packets(sources, requests)
    mapping_keys = routed_mapping_keys(policies, packets["mapping"])
    parents = [root / "policy-lock.json", source_path / "requests.json"]
    each = max(1, workers // 2)

    def collect(kind, keys):
        rows = dispatch(root, kind, {key: packets[kind][key] for key in keys}, each, parents)
        retry = f"{kind}-retry"
        dispatch(
            root,
            retry,
            {key: packets[retry][key] for key in retry_keys(rows)},
            each,
            [phase_receipt(root, kind)],
        )

    with ThreadPoolExecutor(max_workers=2 if workers > 1 else 1) as pool:
        jobs = [
            pool.submit(collect, "direct", packets["direct"]),
            pool.submit(collect, "mapping", mapping_keys),
        ]
        for future in jobs:
            future.result()
    previous.add(
        root / "narrative-lock.json",
        {stage: file_hash(phase_receipt(root, stage)) for stage in NARRATIVE_STAGES},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    prepare = actions.add_parser("freeze")
    prepare.add_argument("root", type=Path)
    prepare.add_argument("panel", type=Path)
    prepare.add_argument("qualification", type=Path)
    for name in ("author", "narratives", "run"):
        step = actions.add_parser(name)
        step.add_argument("root", type=Path)
        step.add_argument("--workers", type=int, choices=range(1, 13), default=8)
    args = parser.parse_args()
    if args.action == "freeze":
        freeze(args.root, args.panel, args.qualification)
    if args.action in ("author", "run"):
        author_policies(args.root, args.workers)
    if args.action in ("narratives", "run"):
        narratives(args.root, args.workers)


if __name__ == "__main__":
    main()
