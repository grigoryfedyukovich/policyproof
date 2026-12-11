"""Drive registered PolicyProof batches without a model API or duplicate dispatch."""

import json
from datetime import date, timedelta
from math import ceil
from pathlib import Path

from bench.portfolio_corpus_journal import REPLY_FOOTER, DispatchBlocked
from bench.portfolio_corpus_transport import NativeWindow
from bench.roadmap_full_inputs import digest, read, seal, seal_bytes


def _locate(agent):
    rooted = Path.home() / ".codex/sessions"
    found = []
    for delta in (-1, 0, 1):
        folder = rooted / (date.today() + timedelta(days=delta)).strftime("%Y/%m/%d")
        for path in folder.glob("*.jsonl"):
            with path.open() as file:
                first = file.readline()
            if agent not in first:
                continue
            payload = json.loads(first)["payload"]
            source = payload.get("source")
            if (isinstance(source, dict)
                    and source.get("subagent", {}).get("thread_spawn", {}).get("agent_path") == agent):
                found.append((payload["id"], path))
    if len(found) > 1:
        raise DispatchBlocked("ambiguous native agent window")
    return found[0] if found else None


def _register(directory, agent, role, found):
    session, journal = found
    seal(directory / (session + ".json"), {"name": agent, "role": role, "session": session, "journal": str(journal)})


def _ledger(config_path, authorization, reserve):
    fields = read(config_path)

    def observed(data):
        return NativeWindow(**(data | {"journal": Path(data["journal"])})).observed()

    main = observed(fields["main"])
    baseline_workers = [observed(row) for row in fields["workers"]]
    directory = config_path.parent / "native-windows"
    archived = fields.get("reconciled_closed_sessions", [])
    workers = {row["session"]: row for row in archived}
    for row in baseline_workers:
        if row["session"] in workers and row["observed_tokens"] < workers[row["session"]]["observed_tokens"]:
            raise DispatchBlocked("native accounting would understate an archived session")
        workers[row["session"]] = row
    for path in sorted(directory.glob("*.json")):
        row = observed(read(path))
        if row["session"] in workers:
            raise DispatchBlocked("native usage registered twice")
        workers[row["session"]] = row
    cap = authorization["cumulative_limit"]
    entries = [main, *workers.values()]
    return {
        "validated": True, "status": "active", "main": main, "workers": list(workers.values()),
        "registered_workers": [row["name"] for row in workers.values()],
        "role_caps": dict.fromkeys({row["role"] for row in entries}, cap),
        "session_caps": {row["session"]: cap for row in entries},
        "budget": {"observed_tokens": sum(row["observed_tokens"] for row in entries),
                   "cap_tokens": cap, "next_dispatch_tokens": reserve},
    }


def usage_snapshot(config_path):
    """Read a prospective native baseline for a user-authorized trial."""
    return _ledger(config_path, {"cumulative_limit": 2**63 - 1}, 1)["budget"]["observed_tokens"]


def _capture(out, directory):
    from bench.portfolio_corpus_journal import _journal_rows
    from bench.portfolio_interpretation_trial import record

    lock = out / "attempts/.active-dispatch.lock"
    if lock.is_file():
        stage = Path(lock.read_text())
    else:
        recoverable = [path.parent for path in (out / "attempts").glob("*/seal.json")
                       if not path.with_name("terminal.json").is_file()]
        if not recoverable:
            return None
        if len(recoverable) != 1:
            raise DispatchBlocked("multiple unclosed sealed attempts")
        stage, = recoverable
    held = read(stage / "pre-dispatch-usage.json")
    agent = held["expected_reader"]
    found = _locate(agent)
    if found is None:
        return {"state": "awaiting_native_reader", "job": stage.name, "reader": agent}
    session, journal = found
    try:
        rows = list(_journal_rows(journal.read_bytes()))
    except DispatchBlocked:
        return {"state": "awaiting_native_journal", "job": stage.name}
    if not any(row.get("type") == "event_msg" and row["payload"].get("type") == "task_complete" for row in rows):
        return {"state": "awaiting_native_reply", "job": stage.name}
    answers = [row["payload"]["content"][0]["text"]
               for row in rows if row.get("type") == "response_item"
               and row["payload"].get("phase") == "final_answer"
               and isinstance(row["payload"].get("content"), list)
               and len(row["payload"]["content"]) == 1 and "text" in row["payload"]["content"][0]]
    if read(out / "registration.json")["stage"] == "ordinary":
        for index, answer in enumerate(answers, 1):
            seal_bytes(stage / f"native-final-{index}.bin", answer.encode())
    raw = answers[0].removesuffix(REPLY_FOOTER).encode() if len(answers) == 1 else b""
    captured = stage / "first-final.bin"
    seal_bytes(captured, raw)
    role = "assessment" if stage.name.startswith("assessment") else "production"
    _register(directory, agent, role, found)
    record(out, stage.name, journal, session, captured)
    return None


def _reader_message(directory, *, glob_chunks=False):
    manifest = read(directory / "manifest.json")
    chunks = ("[0-9][0-9][0-9].txt" if glob_chunks else
              " ".join(f"{i:03d}.txt" for i in range(len(manifest["chunks"]))))
    args = json.dumps({"cmd": "cat -- " + chunks, "workdir": str(directory), "max_output_tokens": 24_000})
    return (
        "Before answering, make exactly one tool call. Copy only the JavaScript inside this block "
        "verbatim into functions.exec.\n\n"
        "```javascript\n"
        '// @exec: {"max_output_tokens": 26000}\n'
        f"const packet = await tools.exec_command({args});\n"
        'if (packet.exit_code !== 0) throw new Error("read failed");\n'
        "text(packet.output);\n"
        "```\n\n"
        "Read the packet from the tool output. Use one plain CASE record per requested ID in your final reply, "
        "following the packet's schema and framing. End with exactly two newlines and **Next step** test."
    )


def _reserve(out, roles, forecast, reserve=None):
    def tokens(byte_count):
        high, mean = forecast["observed_token_max"], forecast["observed_mean_wire_bytes"]
        return ceil(max(high, high * byte_count / (2 * mean)) * 1.35)

    remaining = forecast["closeout_and_inflight"] if reserve is None else reserve
    next_job = None
    for role in roles:
        path = out / "queue" / (role + ".json")
        if path.is_file():
            jobs = [row for row in read(path)["jobs"]
                    if not (out / "attempts" / row["key"] / "terminal.json").is_file()]
            if jobs and next_job is None:
                next_job = jobs[0]
            remaining += sum(tokens(job["bytes"]) for job in jobs)
        else:
            remaining += forecast["maximum_followups"][role]["tokens"]
    return remaining, next_job


def step(out, config, coordinator):
    """Advance an authorized study until the next isolated reader or closeout."""
    from bench.portfolio_interpretation_trial import (
        _load,
        claim,
        closeout,
        execute,
        freeze_interpretations,
        ordinary_checkpoint,
        plan_assessments,
        score,
    )

    config = config.resolve()
    registration, _ = _load(out)
    authorization_path = out / "authorization.json"
    if not authorization_path.is_file():
        raise DispatchBlocked("no scoped qualification allowance")
    authorization = read(authorization_path)
    if (authorization["registration_sha256"] != digest((out / "registration.json").read_bytes())
            or authorization["forecast_sha256"] != digest((out / "forecast.json").read_bytes())
            or Path(authorization["usage_config"]).resolve() != config):
        raise DispatchBlocked("authorization is detached from this trial or its usage ledger")
    prior = out / "closeout.json"
    if prior.is_file():
        return {"state": "complete", "decision": read(prior)["decision"]}
    directory = config.parent / "native-windows"
    if registration["stage"] != "ordinary" or coordinator != "/root":
        found = _locate(coordinator)
        if found is None:
            raise DispatchBlocked("coordinator native window is unavailable")
        _register(directory, coordinator, "coordination", found)
    if (pending := _capture(out, directory)) is not None:
        return pending
    forecast = read(out / "forecast.json")
    roles = (("direct",) if registration["stage"] == "m3" else ()) + (
        "interpretation", "assessment-1", "assessment-2"
    )
    if _ledger(config, authorization, 1)["budget"]["observed_tokens"] >= authorization["cumulative_limit"]:
        raise DispatchBlocked("native allowance exhausted before scoring or dispatch")
    if registration["stage"] == "ordinary" and ordinary_checkpoint(out)["decision"] == "fail":
        execute(out)
        score(out)
        value = closeout(out, _ledger(config, authorization, 1))
        return {"state": "complete", **value}
    if roles[0] == "direct" and _done(out, "direct") and not _queued(out, "interpretation"):
        freeze_interpretations(out)
    if _done(out, "interpretation") and not (out / "evaluator/assessment-key.json").is_file():
        execute(out)
        plan_assessments(out)
    if all(_done(out, role) for role in roles):
        score(out)
        value = closeout(out, _ledger(config, authorization, 1))
        return {"state": "complete", **value}
    reserve, job = _reserve(out, roles, forecast, authorization.get("closeout_and_inflight"))
    if job is None:
        raise DispatchBlocked("trial has no runnable registered job")
    meter = _ledger(config, authorization, reserve)
    name = job["key"].replace("-", "_")
    permitted = claim(out, job["key"], meter, reader=f"{coordinator}/{name}")
    return {"state": permitted["state"], "job": job["key"], "reader": name,
            "message": _reader_message((out / "deliveries" / job["key"]).resolve()),
            "observed_since_start": meter["budget"]["observed_tokens"] - authorization["observed_at_start"],
            "outstanding_reserve": reserve}


def _queued(out, role):
    return (out / "queue" / (role + ".json")).is_file()


def _done(out, role):
    if not _queued(out, role):
        return False
    return all((out / "attempts" / row["key"] / "terminal.json").is_file()
               for row in read(out / "queue" / (role + ".json"))["jobs"])


def authorize_ordinary(out, config, allowance):
    """Bind an explicitly granted incremental allowance to this frozen schedule."""
    from bench.portfolio_interpretation_trial import _load

    registration, _ = _load(out)
    forecast = out / "forecast.json"
    plan = read(forecast)
    if registration["stage"] != "ordinary" or type(allowance) is not int or allowance < plan["planning_total"]:
        raise DispatchBlocked("explicit allowance does not cover the full ordinary qualification forecast")
    config = config.resolve()
    opening = usage_snapshot(config)
    reserve = max(plan["closeout_and_inflight"], ceil(allowance * .15))
    if opening > allowance // 5 or plan["experimental"] + opening + reserve > allowance:
        raise DispatchBlocked("observed preparation and the reserved schedule exceed the ordinary allowance")
    value = {"registration_sha256": digest((out / "registration.json").read_bytes()),
             "forecast_sha256": digest(forecast.read_bytes()), "usage_config": str(config),
             "observed_at_start": 0, "observed_at_authorization": opening,
             "cumulative_limit": allowance, "closeout_and_inflight": reserve}
    seal(out / "authorization.json", value)
    return value
