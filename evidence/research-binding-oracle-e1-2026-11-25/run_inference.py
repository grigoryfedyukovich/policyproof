"""Run the sealed E1 inference wave and produce its evaluator-side terminal ledger."""

import json
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from prepare import RUN, pin, read, save

from bench import answer_specific_prediction_recovery as native


def output_row(job, state):
    if "job" not in job:
        return {
            "output": "not_run",
            "model_attempts": 0,
            "source_operations": 0,
            "reason": job.get("unavailable_reason") or "missing " + "+".join(job["missing_cards"]),
        }
    slot = RUN / "native-inference" / job["job"]
    path = slot / "terminal.json"
    if pin(path.read_bytes()) != state["terminal_sha256"]:
        raise ValueError("inference terminal changed")
    terminal = read(path)
    answer = terminal.get("answer") if state["status"] == "completed" else None
    result = {
        "output": {
            "yes": "yes",
            "no": "no",
            "abstain": "semantic_abstain",
            None: "operational_failure",
        }[answer],
        "model_attempts": 1,
        "source_operations": 0,
        "terminal_sha256": state["terminal_sha256"],
    }
    if answer is None:
        result["reason"] = terminal.get("error", state["status"])
    attempt = read(slot / "attempt.json")
    end = terminal.get("finished_at_epoch")
    if end is not None:
        result["latency_ms"] = round((end - attempt["started_at_epoch"]) * 1000)
    events_path = slot / "events.jsonl"
    if events_path.is_file():
        for line in events_path.read_text().splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                if answer is not None:
                    raise
                continue
            if event.get("type") == "turn.completed" and isinstance(event.get("usage"), dict):
                result.update(
                    {
                        k: event["usage"][k]
                        for k in ("input_tokens", "output_tokens")
                        if k in event["usage"]
                    }
                )
    return result


def main():
    plan_path = RUN / "inference-launch.json"
    plan = read(plan_path)
    if (
        plan["collector_sha256"] != pin((RUN / "inference.py").read_bytes())
        or plan["native_runner_sha256"] != pin(Path(native.__file__).read_bytes())
        or plan["oracle_cards_sha256"] != pin((RUN / "oracle-cards.json").read_bytes())
    ):
        raise ValueError("inference launch dependencies changed")
    jobs = [
        native.PredictionJob(
            RUN / "native-inference" / j["job"], j["request_sha256"], j["stdin_sha256"]
        )
        for j in plan["jobs"]
        if "job" in j
    ]
    if len(jobs) != 212 or len(plan["jobs"]) != 240:
        raise ValueError("inference scope differs from the authorized wave")
    cwd = Path(plan["cwd"])
    if cwd.is_symlink() or not cwd.is_dir() or any(cwd.iterdir()):
        raise ValueError("native runner requires an empty working directory")
    save(
        "inference-schedule.json",
        {
            "launch_sha256": pin(plan_path.read_bytes()),
            "operator_sha256": pin(Path(__file__).read_bytes()),
            "first_wave": 1,
            "maximum_concurrency": 4,
            "retry": False,
        },
    )
    options = dict(argv=plan["argv"], cwd=cwd, timeout_seconds=plan["timeout_seconds"])
    states = native.resume_first_attempt_batch(jobs, dispatch=False, **options)["slots"]
    pending = [job for job in jobs if states[job.original.name]["status"] == "untouched"]

    def run(job):
        return native.resume_first_attempt_batch([job], dispatch=True, **options)["slots"][
            job.original.name
        ]

    def clear():
        return all(
            s["status"] in {"untouched", "completed", "failure", "interrupted"}
            and not s.get("quota")
            and not s.get("launcher_failed")
            for s in states.values()
        )

    if len(pending) == len(jobs) and clear():
        first = pending.pop(0)
        states[first.original.name] = run(first)
        print("first slot", states[first.original.name]["status"], flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        inflight = {}
        while pending or inflight:
            while pending and len(inflight) < 4 and clear():
                job = pending.pop(0)
                inflight[pool.submit(run, job)] = job.original.name
            if not inflight:
                break
            completed, _ = wait(inflight, return_when=FIRST_COMPLETED)
            for future in completed:
                states[inflight.pop(future)] = future.result()
            if len(pending) % 8 < len(completed) or not pending:
                print(dict(Counter(s["status"] for s in states.values())), flush=True)
    if not all("terminal_sha256" in s for s in states.values()):
        raise SystemExit("Inference wave stopped with untouched or unreconciled slots")
    save(
        "inference-closed.json",
        {
            "launch_sha256": pin(plan_path.read_bytes()),
            "counts": dict(Counter(s["status"] for s in states.values())),
            "slots": states,
        },
    )
    by_case = defaultdict(dict)
    for job in plan["jobs"]:
        by_case[job["case"]][job["arm"]] = output_row(job, states.get(job.get("job"), {}))
    save(
        "inference-ledger.json",
        {
            "closed": True,
            "launch_sha256": pin(plan_path.read_bytes()),
            "cohort_sha256": plan["cohort_sha256"],
            "pre_dispatch_reference_sha256": plan["pre_dispatch_reference_sha256"],
            "by_case": dict(by_case),
        },
    )


if __name__ == "__main__":
    main()
