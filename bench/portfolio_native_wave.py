"""Claim and collect a small wave of prepacked Luna jobs with exact receipts."""

from __future__ import annotations

import argparse
import fcntl
import json
import re
from collections import Counter
from datetime import UTC, datetime
from math import ceil
from pathlib import Path

from bench.portfolio_corpus_journal import (
    REPLY_FOOTER,
    DispatchBlocked,
    _journal_rows,
    prepare_delivery,
    verify_receipt,
)
from bench.portfolio_corpus_transport import NativeWindow
from bench.portfolio_interpretation_native import _locate, _reader_message
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

MODEL = "gpt-6-luna"
_NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
_ROLES = {"generation", "assessment"}
_RETIREMENT = "retired-unlaunched.json"


def _plan(out, approved):
    path = out / "plan.json"
    if digest(path.read_bytes()) != approved:
        raise DispatchBlocked("native wave plan differs from the approved bytes")
    plan = read(path)
    jobs = plan["jobs"]
    caps = plan["caps"]
    if (plan["model"] != MODEL or not jobs or type(plan["parallel"]) is not int or not 1 <= plan["parallel"] <= 3
            or set(caps) != {*_ROLES, "coordination", "closeout", "total"}
            or any(type(n) is not int or n < 0 for n in caps.values())
            or sum(caps[role] for role in caps if role != "total") > caps["total"]
            or not 0 <= plan["coordination_reserve"] <= caps["coordination"]):
        raise DispatchBlocked("invalid native wave budget or model")
    names = {job["name"] for job in jobs}
    if (len(names) != len(jobs) or any(not _NAME.fullmatch(name) for name in names)
            or any(job["role"] not in _ROLES or type(job["reservation"]) is not int
                   or job["reservation"] <= 0 for job in jobs)):
        raise DispatchBlocked("invalid or duplicate registered reader job")
    if (not plan["controller"].startswith("/root")
            or any(window["role"] != "coordination" for window in plan["coordination_windows"])
            or not plan["coordination_windows"]):
        raise DispatchBlocked("registered coordination meter is required")
    if not plan["future_reserve"].keys() <= _ROLES or any(
        type(amount) is not int or amount < 0 for amount in plan["future_reserve"].values()
    ):
        raise DispatchBlocked("invalid downstream reservation")
    for field in ("coordination_per_wave", "future_waves"):
        value = plan.get(field, 0)
        if type(value) is not int or value < 0:
            raise DispatchBlocked(f"invalid {field} reservation")
    return plan


def _job_dir(out, job):
    return out / "jobs" / job["name"]


def _wire(out, job):
    wire = (out / job["wire"]).read_bytes()
    if digest(wire) != job["wire_sha256"]:
        raise DispatchBlocked("registered request bytes changed")
    return wire


def _terminal_usage(out, plan):
    # A separately pinned assessment plan can carry the preceding generation
    # charges without rereading or redispatching those native sessions.
    for prior in plan.get("prior_terminals", []):
        raw = (out / prior["path"]).read_bytes()
        if prior["role"] not in _ROLES or digest(raw) != prior["sha256"]:
            raise DispatchBlocked("prior terminal usage differs from its pin")
        yield prior["role"], json.loads(raw)
    for job in plan["jobs"]:
        path = _job_dir(out, job) / "terminal.json"
        if path.exists():
            yield job["role"], read(path)


def _continuation(out, plan, proposed=None):
    path = out / "coordination-continuation.json"
    if proposed is None and not path.exists():
        return plan, None
    raw = path.read_bytes() if proposed is None else canonical(proposed)
    scope = json.loads(raw)
    controller = scope["controller"]
    window = scope["coordination_window"]
    if (scope["plan_sha256"] != digest(canonical(plan)) or plan["controller"] != "/root"
            or not controller.startswith("/root/") or not _NAME.fullmatch(controller.removeprefix("/root/"))
            or type(scope["parallel"]) is not int or scope["parallel"] != 2 or plan["parallel"] < 2
            or any(job["role"] != "assessment" for job in plan["jobs"])
            or window["name"] != controller or window["role"] != "coordination" or window.get("start") is not None
            or type(scope["coordination_per_wave"]) is not int or scope["coordination_per_wave"] <= 0):
        raise DispatchBlocked("invalid or mismatched coordination continuation")
    with Path(window["journal"]).open() as stream:
        metadata = json.loads(stream.readline())
    if metadata.get("payload", {}).get("agent_path") != controller:
        raise DispatchBlocked("continuation journal belongs to a different coordinator")
    return plan | {
        "controller": controller, "parallel": scope["parallel"],
        "coordination_per_wave": scope["coordination_per_wave"],
        "coordination_windows": [*plan["coordination_windows"], window],
    }, digest(raw)


def _usage(out, plan, active=None):
    if active is None:
        active, _ = _continuation(out, plan)
    outside = {}
    ledger_path = out / "outside-coordination.json"
    if ledger_path.exists():
        raw = ledger_path.read_bytes()
        ledger = json.loads(raw)
        if ledger["plan_sha256"] != digest(canonical(plan)):
            raise DispatchBlocked("outside-work ledger belongs to a different plan")
        for item in ledger["intervals"]:
            outside.setdefault(item["session"], []).append((item["first_meter_event"], item["last_meter_event"]))
        if outside.keys() - {row["session"] for row in active["coordination_windows"]}:
            raise DispatchBlocked("outside-work ledger references an unregistered session")
    windows = [NativeWindow(**(row | {"journal": Path(row["journal"])})).observed(tuple(outside.get(row["session"], ())))
               for row in active["coordination_windows"]]
    for row in windows:
        if row["session"] in outside:
            row["outside_coordination_ledger_sha256"] = digest(raw)
    totals = Counter(dict.fromkeys((*_ROLES, "coordination", "closeout"), 0))
    sessions = set()
    for row in windows:
        if row["session"] in sessions:
            raise DispatchBlocked("duplicate coordination window")
        sessions.add(row["session"])
        totals[row["role"]] += row["observed_tokens"]
    for role, terminal in _terminal_usage(out, plan):
        tokens = terminal["observed_tokens"]
        if terminal["session"] in sessions or type(tokens) is not int or tokens < 0:
            raise DispatchBlocked("reader usage is duplicate or unmetered")
        sessions.add(terminal["session"])
        totals[role] += tokens
    return dict(totals), windows


def _lock(out):
    """Use one lock for the claim and capture transactions in this directory."""
    file = (out / "wave.lock").open("ab")
    fcntl.flock(file, fcntl.LOCK_EX)
    return file


def _remaining(out, plan):
    return [job for job in plan["jobs"] if not (_job_dir(out, job) / "terminal.json").exists()]


def _effective_caps(out, plan):
    path = out / "coordination-budget-amendment.json"
    if not path.exists():
        return plan["caps"], None
    raw = path.read_bytes()
    amendment = json.loads(raw)
    cap = amendment["coordination_cap"]
    prior = plan["caps"]
    if (amendment["plan_sha256"] != digest(canonical(plan))
            or type(cap) is not int or cap <= prior["coordination"]
            or any(type(amendment[field]) is not int or amendment[field] < 0
                   for field in ("outer_allowance", "outer_observed", "study_observed"))
            or amendment["study_observed"] > amendment["outer_observed"]):
        raise DispatchBlocked("invalid or mismatched coordination budget amendment")
    total = prior["total"] - prior["coordination"] + cap
    if amendment["outer_observed"] + total - amendment["study_observed"] > amendment["outer_allowance"]:
        raise DispatchBlocked("amended study reservation exceeds the outer allowance")
    return prior | {"coordination": cap, "total": total}, digest(raw)


def _project(plan, observed, remaining):
    projected = Counter(observed)
    waves = ceil(len(remaining) / plan["parallel"]) + plan.get("future_waves", 0)
    projected["coordination"] += plan["coordination_reserve"] + waves * plan.get("coordination_per_wave", 0)
    projected["closeout"] += plan["caps"]["closeout"]
    projected.update(plan["future_reserve"])
    for job in remaining:
        projected[job["role"]] += job["reservation"]
    projected["total"] = sum(projected.values())
    return dict(projected)


def preflight(out, approved):
    """Check outstanding reservations without claiming jobs."""
    plan = _plan(out, approved)
    with _lock(out):
        active, _ = _continuation(out, plan)
        remaining = _remaining(out, plan)
        caps, amendment_sha256 = _effective_caps(out, plan)
        meter = usage(out, approved)
        observed = {role: meter["observed"][role] for role in caps if role != "total"}
        projected = _project(active, observed, remaining)
        return {"remaining_jobs": len(remaining), "projected": projected, "meter": meter, "caps": caps,
                "budget_amendment_sha256": amendment_sha256,
                "exceeded": [role for role, cap in caps.items() if projected[role] > cap]}


def forecast_continuation(out, approved, scope, *, install=False):
    """Check a dedicated coordinator against the original caps and exact job list."""
    plan = _plan(out, approved)
    with _lock(out):
        remaining = _remaining(out, plan)
        if (not remaining or (out / "closeout-start.json").exists()
                or (out / "coordination-continuation.json").exists()
                or any((_job_dir(out, job) / "claim.json").exists() for job in remaining)):
            raise DispatchBlocked("continuation requires an open, fully accounted wave boundary")
        active, scope_pin = _continuation(out, plan, scope)
        observed, windows = _usage(out, plan, active)
        projected = _project(active, observed, remaining)
        caps, _ = _effective_caps(out, plan)
        exceeded = [role for role, cap in caps.items() if projected[role] > cap]
        if install:
            if exceeded:
                raise DispatchBlocked(f"proposed coordinator exceeds the sealed caps: {projected}")
            seal(out / "coordination-continuation.json", scope)
        return {"remaining_jobs": len(remaining), "scope_sha256": scope_pin, "projected": projected,
                "observed": observed, "windows": windows, "exceeded": exceeded}


def claim(out, approved):
    plan = _plan(out, approved)
    with _lock(out):
        if (out / "closeout-start.json").exists() or (out / _RETIREMENT).exists():
            return {"state": "closed_to_dispatch"}
        remaining = _remaining(out, plan)
        held = [job["name"] for job in remaining if (_job_dir(out, job) / "claim.json").exists()]
        if held:
            return {"state": "awaiting_capture", "jobs": held}
        if not remaining:
            return {"state": "complete"}
        active, continuation_sha256 = _continuation(out, plan)
        caps, amendment_sha256 = _effective_caps(out, plan)
        observed, windows = _usage(out, plan, active)
        projected = _project(active, observed, remaining)
        if any(projected[key] > limit for key, limit in caps.items()):
            raise DispatchBlocked(f"remaining work exceeds absolute caps: {projected}")

        # Reserve the whole remaining schedule once and issue up to one wave.
        # A claimed job is never returned for dispatch again.
        wave = [(job, _wire(out, job)) for job in remaining[:active["parallel"]]]
        prepared = [(job, prepare_delivery(wire, (_job_dir(out, job) / "delivery").resolve()))
                    for job, wire in wave]
        offered = []
        for job, manifest in prepared:
            stage = _job_dir(out, job)
            reader = f"{active['controller']}/{job['name']}"
            seal(stage / "claim.json", {
                "reader": reader, "manifest_sha256": digest(manifest.read_bytes()),
                "claimed_at": datetime.now(UTC).isoformat(), "plan_sha256": approved,
                "observed": observed, "coordination_windows": windows, "projected": dict(projected),
                "continuation_sha256": continuation_sha256,
                "budget_amendment_sha256": amendment_sha256,
            })
            offered.append({"name": job["name"], "model": MODEL,
                            "message": _reader_message(manifest.parent, glob_chunks=True)})
        return {"state": "dispatch_permitted_once", "jobs": offered}


def _completion(rows):
    complete = any(row.get("type") == "event_msg" and row["payload"].get("type") == "task_complete"
                   for row in rows)
    if not complete:
        return None
    finals = [row["payload"].get("content") for row in rows if row.get("type") == "response_item"
              and row["payload"].get("phase") == "final_answer"]
    if len(finals) == 1 and isinstance(finals[0], list) and len(finals[0]) == 1:
        entry = finals[0][0]
        if isinstance(entry, dict) and isinstance(entry.get("text"), str):
            return entry["text"]
    return ""


def _coordinator_exit(out, plan):
    active, _ = _continuation(out, plan)
    controller = active["controller"]
    windows = [row for row in active["coordination_windows"] if row["name"] == controller]
    if controller == "/root" or len(windows) != 1:
        raise DispatchBlocked("retirement requires a registered delegated coordinator")
    window = windows[0]
    journal = Path(window["journal"]).read_bytes()
    rows = list(_journal_rows(journal))
    if (not rows or rows[0].get("type") != "session_meta"
            or rows[0]["payload"].get("id") != window["session"]
            or rows[0]["payload"].get("agent_path") != controller):
        raise DispatchBlocked("retirement coordinator journal identity mismatch")
    states = [row for row in rows if row.get("type") == "event_msg"
              and row["payload"].get("type") in {"task_started", "task_complete"}]
    if not states or states[-1]["payload"]["type"] != "task_complete":
        raise DispatchBlocked("retirement requires a completed coordinator turn")
    launches = set()
    for row in rows:
        payload = row.get("payload", {})
        if row.get("type") == "response_item" and payload.get("name") == "spawn_agent":
            try:
                launches.add(json.loads(payload["arguments"])["task_name"])
            except (KeyError, TypeError, ValueError) as error:
                raise DispatchBlocked("could not verify coordinator launch history") from error
    return controller, window["session"], digest(journal), states[-1]["timestamp"], launches


def _unlaunched_claim(out, job, approved, controller, launches):
    name = job["name"]
    folder = _job_dir(out, job)
    raw = (folder / "claim.json").read_bytes()
    issued = json.loads(raw)
    reader = f"{controller}/{name}"
    if issued["plan_sha256"] != approved or issued["reader"] != reader:
        raise DispatchBlocked(f"retirement does not match the registered claim: {name}")
    if (folder / "terminal.json").exists() or name in launches or reader in launches or _locate(reader) is not None:
        raise DispatchBlocked(f"native launch evidence prevents retirement: {name}")
    return {"reader": reader, "claim_sha256": digest(raw)}


def _retired(out, plan, approved):
    path = out / _RETIREMENT
    if not path.exists():
        return {}
    audit = read(path)
    controller, session, journal_sha, completed_at, launches = _coordinator_exit(out, plan)
    if (audit["plan_sha256"] != approved or audit["coordinator_session"] != session
            or audit["coordinator_journal_sha256"] != journal_sha or audit["coordinator_completed_at"] != completed_at):
        raise DispatchBlocked("retirement no longer matches the completed coordinator journal")
    jobs = {job["name"]: job for job in plan["jobs"]}
    for name, row in audit["jobs"].items():
        if name not in jobs:
            raise DispatchBlocked("retirement references an unregistered job")
        if row != _unlaunched_claim(out, jobs[name], approved, controller, launches):
            raise DispatchBlocked(f"retirement conflicts with current job evidence: {name}")
    return audit["jobs"]


def retire_unlaunched(out, approved, names):
    """Seal explicit unlaunched claims and close this stage to new dispatch."""
    plan = _plan(out, approved)
    with _lock(out):
        previous = _retired(out, plan, approved)
        if previous:
            if set(previous) != set(names):
                raise DispatchBlocked("stage already has a different retirement")
            return {"status": "retired_before_launch", "jobs": sorted(previous)}
        held = {job["name"]: job for job in _remaining(out, plan)
                if (_job_dir(out, job) / "claim.json").exists()}
        if not names or len(set(names)) != len(names) or held.keys() != set(names):
            raise DispatchBlocked("retirement must name every outstanding claim exactly once")
        controller, session, journal_sha, completed_at, launches = _coordinator_exit(out, plan)
        retired = {name: _unlaunched_claim(out, job, approved, controller, launches) for name, job in held.items()}
        seal(out / _RETIREMENT, {"plan_sha256": approved, "jobs": retired, "coordinator_session": session,
                               "coordinator_journal_sha256": journal_sha, "coordinator_completed_at": completed_at})
    return {"status": "retired_before_launch", "jobs": sorted(retired)}


def _capture_job(out, job, approved):
    stage = _job_dir(out, job)
    terminal = stage / "terminal.json"
    if terminal.exists():
        return read(terminal)
    path = stage / "claim.json"
    if not path.exists():
        return {"status": "not_dispatched"}
    held = read(path)
    if held["plan_sha256"] != approved:
        raise DispatchBlocked("retained claim belongs to a different plan")
    found = _locate(held["reader"])
    if found is None:
        return {"status": "awaiting_reader"}
    session, journal = found
    journal_bytes = journal.read_bytes()
    try:
        rows = list(_journal_rows(journal_bytes))
    except DispatchBlocked:
        return {"status": "awaiting_complete_journal"}
    final = _completion(rows)
    if final is None:
        return {"status": "awaiting_reply"}
    manifest = (stage / "delivery/manifest.json").read_bytes()
    if digest(manifest) != held["manifest_sha256"]:
        raise DispatchBlocked("delivery manifest differs from claim")
    wire = _wire(out, job)
    reply = final.removesuffix(REPLY_FOOTER).encode()
    seal_bytes(stage / "native-final.bin", final.encode())
    seal_bytes(stage / "reply.bin", reply)
    try:
        observed = NativeWindow(held["reader"], job["role"], session, journal).observed()["observed_tokens"]
    except DispatchBlocked:
        observed = None
    result = {"status": "verified_reply", "session": session, "observed_tokens": observed,
              "native_sha256": digest(journal_bytes), "reply_sha256": digest(reply)}
    try:
        if (rows[0].get("type") != "session_meta"
                or datetime.fromisoformat(rows[0]["timestamp"]) < datetime.fromisoformat(held["claimed_at"])):
            raise DispatchBlocked("native reader predates the claim")
        receipt = verify_receipt(journal_bytes, session, wire, reply, manifest, one_call=True, allow_joined=True)
    except DispatchBlocked as error:
        result.update(status="delivery_failure", reason=str(error))
    else:
        seal(stage / "receipt.json", receipt)
    seal_bytes(stage / "journal.jsonl", journal_bytes)
    seal(terminal, result)
    return result


def capture(out, approved):
    plan = _plan(out, approved)
    with _lock(out):
        retired = _retired(out, plan, approved)
        results = {job["name"]: {"status": "retired_before_launch"} if job["name"] in retired
                   else _capture_job(out, job, approved) for job in plan["jobs"]}
    return {"statuses": dict(Counter(row["status"] for row in results.values())), "jobs": results}


def usage(out, approved):
    plan = _plan(out, approved)
    caps, _ = _effective_caps(out, plan)
    observed, windows = _usage(out, plan)
    marker = out / "closeout-start.json"
    if marker.exists():
        saved = read(marker)
        if saved["plan_sha256"] != approved or saved["coordination"] > observed["coordination"]:
            raise DispatchBlocked("closeout usage conflicts with its saved opening meter")
        observed["closeout"] = observed["coordination"] - saved["coordination"]
        observed["coordination"] = saved["coordination"]
    observed["total"] = sum(observed.values())
    return {"observed": observed, "coordination_windows": windows,
            "outside_coordination": sum(row.get("outside_coordination_tokens", 0) for row in windows),
            "exceeded": [role for role, limit in caps.items() if observed[role] > limit]}


def closeout(out, approved):
    plan = _plan(out, approved)
    with _lock(out):
        retired = _retired(out, plan, approved)
        for job in plan["jobs"]:
            stage = _job_dir(out, job)
            if ((stage / "claim.json").exists() and not (stage / "terminal.json").exists()
                    and job["name"] not in retired):
                raise DispatchBlocked("closeout requires every dispatched job to be accounted for")
        marker = out / "closeout-start.json"
        if not marker.exists():
            totals, _ = _usage(out, plan)
            seal(marker, {"plan_sha256": approved, "coordination": totals["coordination"]})
    return usage(out, approved)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("claim", "capture", "usage", "closeout", "preflight", "retire-unlaunched",
                                           "continuation-forecast", "continuation-install"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--plan-sha256", required=True)
    parser.add_argument("--scope", type=Path)
    parser.add_argument("--job", action="append", default=[])
    args = parser.parse_args()
    actions = {"claim": claim, "capture": capture, "usage": usage, "closeout": closeout, "preflight": preflight}
    if args.action == "retire-unlaunched":
        result = retire_unlaunched(args.out, args.plan_sha256, args.job)
    elif args.action.startswith("continuation-"):
        if args.scope is None:
            parser.error("--scope is required for a coordination continuation")
        result = forecast_continuation(args.out, args.plan_sha256, read(args.scope),
                                       install=args.action == "continuation-install")
    else:
        result = actions[args.action](args.out, args.plan_sha256)
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
