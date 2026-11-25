"""Dispatch the sealed native review slots using the historical four-worker schedule."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from collect import RUN, native, pin, prepare, save


def main():
    config = prepare()
    launch = RUN / "native-review-launch.json"
    save(
        "native-review-schedule.json",
        {
            "launch_sha256": pin(launch.read_bytes()),
            "schedule_sha256": pin(Path(__file__).read_bytes()),
            "first_wave": 1,
            "maximum_concurrency": 4,
            "retry": False,
        },
    )
    jobs = [
        native.PredictionJob(
            RUN / "native-review" / j["job"], j["request_sha256"], j["stdin_sha256"]
        )
        for j in config["jobs"]
    ]
    options = dict(
        argv=config["argv"],
        cwd=Path(config["cwd"]),
        timeout_seconds=config["timeout_seconds"],
        stage=config["stage"],
    )

    def dispatch(job):
        return native.resume_first_attempt_batch([job], dispatch=True, **options)["slots"][
            job.original.name
        ]

    states = native.resume_first_attempt_batch(jobs, dispatch=False, **options)["slots"]
    pending = [job for job in jobs if states[job.original.name]["status"] == "untouched"]
    width = 1 if len(pending) == len(jobs) else 4
    with ThreadPoolExecutor(max_workers=4) as workers:
        while pending and all(
            row["status"] in {"untouched", "completed", "failure", "interrupted"}
            and not row.get("quota")
            and not row.get("launcher_failed")
            for row in states.values()
        ):
            batch, pending = pending[:width], pending[width:]
            for job, state in zip(batch, workers.map(dispatch, batch), strict=True):
                states[job.original.name] = state
            counts = Counter(row["status"] for row in states.values())
            print(dict(counts), flush=True)
            width = 4
    if not all("terminal_sha256" in row for row in states.values()):
        raise SystemExit("Review wave stopped with untouched or unreconciled slots.")
    save(
        "native-review-closed.json",
        {
            "launch_sha256": pin(launch.read_bytes()),
            "counts": dict(Counter(row["status"] for row in states.values())),
            "slots": states,
        },
    )


if __name__ == "__main__":
    main()
