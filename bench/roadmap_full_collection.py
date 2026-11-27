"""Collect sealed native batches and allocate measured cost to each case."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from bench.roadmap_full_inputs import BatchContract, batches, canonical, digest, seal, validate
from bench.roadmap_sol_transport import run_jobs

_TOKEN_KEYS = ("input_tokens", "cached_input_tokens", "output_tokens")


class StageBlocked(RuntimeError):
    """A quota or startup failure prevented dispatch of registered cases."""


def _allocate(value: int | None, index: int, count: int) -> int | None:
    if value is None:
        return None
    quotient, remainder = divmod(value, count)
    return quotient + (index < remainder)


def _case_cost(terminal: dict[str, Any], index: int, count: int) -> dict[str, Any]:
    parts = {key: _allocate(terminal.get(key), index, count) for key in _TOKEN_KEYS}
    input_count, output_count = parts["input_tokens"], parts["output_tokens"]
    fields = {
        **parts,
        "tokens": input_count + output_count
        if input_count is not None and output_count is not None
        else None,
        "calls": 1 / count,
        "model_calls": 1 / count,
        "latency_ms": _allocate(terminal.get("latency_ms"), index, count),
    }
    return {key: value for key, value in fields.items() if value is not None}


def _items(reply: dict[str, Any], expected: tuple[str, ...]) -> dict[str, Any] | None:
    if set(reply) != {"results"} or not isinstance(reply["results"], dict):
        return None
    found: dict[str, Any] = reply["results"]
    return found if found.keys() <= set(expected) else None


def stage(
    root: Path,
    work: Mapping[str, tuple[str, Mapping[str, dict[str, Any]]]],
    sources: Mapping[str, str],
    argv: Sequence[str],
    cwd: Path,
    workers: int,
    *,
    contracts: Mapping[str, BatchContract] | None = None,
    groups: Mapping[str, Sequence[Sequence[str]]] | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Seal a whole stage, run its first-attempt batches, then validate against their inputs."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    jobs: dict[str, bytes] = {}
    members: dict[str, tuple[str, ...]] = {}
    lane: dict[str, str] = {}
    contracts = contracts or {}
    for name, (mode, rows) in work.items():
        batch_jobs, batch_members = batches(
            name, mode, rows, sources, contract=contracts.get(mode), groups=(groups or {}).get(name)
        )
        coverage = [case for group in batch_members.values() for case in group]
        if (
            len(coverage) != len(rows)
            or set(coverage) != set(rows)
            or set(batch_jobs) != set(batch_members)
            or set(batch_jobs) & set(jobs)
            or any(not group for group in batch_members.values())
        ):
            raise ValueError(f"invalid batch enrollment for {name}")
        jobs.update(batch_jobs)
        members.update(batch_members)
        lane.update(dict.fromkeys(batch_jobs, name))

    plan = {
        "schema": "roadmap-full-collection-v1",
        "argv": list(argv),
        "cwd": str(cwd.resolve()),
        "workers": workers,
        "work": {
            name: {"mode": mode, "input_sha256": digest(canonical(rows))}
            for name, (mode, rows) in work.items()
        },
        "sources": {
            url: digest(sources[url].encode())
            for url in sorted({row["url"] for _, rows in work.values() for row in rows.values()})
        },
        "jobs": {
            job: {"arm": lane[job], "prompt_sha256": digest(prompt), "cases": members[job]}
            for job, prompt in jobs.items()
        },
    }
    seal(root / "plan.json", plan)
    terminals = run_jobs(root / "native", jobs, argv, cwd, workers=workers) if jobs else {}
    if any(row["status"] == "untouched" for row in terminals.values()):
        blocked = [
            j for j, row in terminals.items() if row["status"] in {"quota", "launcher_failed"}
        ]
        count = sum(row["status"] == "untouched" for row in terminals.values())
        raise StageBlocked(f"{count} registered native batches remain untouched after {blocked}")

    outcome: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in work}
    for job, member_ids in members.items():
        name = lane[job]
        mode = work[name][0]
        terminal = terminals[job]
        status = terminal["status"]
        items = _items(terminal["reply"], member_ids) if status == "completed" else None
        if status == "completed" and items is None:
            status = "invalid"
        for index, case in enumerate(member_ids):
            row = work[name][1][case]
            record = items.get(case) if items else None
            result = None
            if isinstance(record, dict):
                policy = sources[row["url"]]
                contract = contracts.get(mode)
                result = (
                    contract.validate(row, record, policy)
                    if contract
                    else validate(mode, row, record, policy)
                )
            outcome[name][case] = {
                "job": job,
                "result": result,
                "status": "invalid" if status == "completed" and result is None else status,
                "cost": _case_cost(terminal, index, len(member_ids)),
            }
    seal(root / "collection.json", {"plan_sha256": digest(canonical(plan)), "outcomes": outcome})
    return outcome
