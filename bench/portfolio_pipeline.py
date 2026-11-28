"""Freeze acquisition and evidence views for the policy QA portfolios."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from bench.portfolio_admission import ADMISSION_PROMPT, project_candidate, validate_admission
from bench.roadmap_acquisition import SOURCE_LIMIT, ArchiveIndex, select_candidates
from bench.roadmap_full_collection import stage
from bench.roadmap_full_inputs import BatchContract, canonical, digest, read, seal

Packets = Mapping[str, Mapping[str, Any]]
ADMISSION = BatchContract(
    ADMISSION_PROMPT,
    lambda row: {"candidate": project_candidate(row["candidate"])},
    validate_admission,
)


def acquisitions(
    root: Path,
    cases: Packets,
    sources: Mapping[str, str],
    anchor: Packets,
    argv: Sequence[str],
    cwd: Path,
    workers: int,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any]]:
    index = ArchiveIndex(sources)
    ranked, offered, ordinary = {}, {}, {}
    for case, packet in cases.items():
        gap = (anchor[case]["result"] or {}).get("gap") or ""
        entries = index.rank(packet["question"] + " " + gap, packet["scenario"], packet["url"])
        ranked[case] = entries
        options = [entry.to_dict() for entry in entries]
        ordinary[case] = {**packet, "evidence": options[:SOURCE_LIMIT]}
        if entries:
            offered[case] = {**packet, "gap": gap, "evidence": options}
    selection = stage(root, {"selector": ("selector", offered)}, sources, argv, cwd, workers)[
        "selector"
    ]
    targeted = {}
    for case, packet in cases.items():
        if case not in offered:
            targeted[case] = {**packet, "evidence": []}
        elif result := selection[case]["result"]:
            chosen = select_candidates(ranked[case], result["selected"])
            targeted[case] = {**packet, "evidence": [candidate.to_dict() for candidate in chosen]}
    seal(root / "packets.json", {"B": ordinary, "C": targeted})
    return ordinary, targeted, selection


def repeated_batches(
    root: Path,
    selection_root: Path,
    cases: Packets,
    sources: Mapping[str, str],
    argv: Sequence[str],
    cwd: Path,
    workers: int,
) -> dict[str, dict[str, Any]]:
    plan = read(selection_root / "plan.json")
    groups = [job["cases"] for job in plan["jobs"].values()]
    packets = {case: dict(cases[case]) for group in groups for case in group}
    return stage(
        root, {"R2": ("direct", packets)}, sources, argv, cwd, workers, groups={"R2": groups}
    )["R2"]


def admit_candidates(
    output: Path,
    candidates: Mapping[str, Packets],
    packets: Mapping[str, Packets],
    sources: Mapping[str, str],
    argv: Sequence[str],
    cwd: Path,
    workers: int,
) -> dict[str, dict[str, dict[str, Any]]]:
    work = {}
    for lane, rows in candidates.items():
        eligible = {}
        for case_id, capture in rows.items():
            candidate = capture.get("result")
            if candidate is not None and candidate["answer"] in {"yes", "no"}:
                eligible[case_id] = {**packets[lane][case_id], "candidate": candidate}
        work[lane] = ("admission", eligible)
    return stage(output, work, sources, argv, cwd, workers, contracts={"admission": ADMISSION})


def evidence_views(
    lanes: Mapping[str, Packets],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, str]]]:
    """Read identical per-case evidence once per reviewer and share the judgment."""
    rows: dict[str, dict[str, Any]] = {}
    views: dict[str, dict[str, str]] = {}
    for lane, packets in lanes.items():
        views[lane] = {}
        for case, packet in packets.items():
            key = (
                "v-"
                + digest(canonical([case, {**packet, "evidence": packet.get("evidence", [])}]))[:24]
            )
            rows.setdefault(key, dict(packet))
            views[lane][case] = key
    return rows, views
