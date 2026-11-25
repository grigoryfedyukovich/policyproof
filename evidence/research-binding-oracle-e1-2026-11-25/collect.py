"""Prepare and verify E1 source reviews for the established native Codex runner."""

import argparse
from collections import Counter
from pathlib import Path

from prepare import RUN, pin, read, save, write

from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as native
from bench import answer_specific_source_audit as source

PRIOR = RUN.parent / "prospective-reference-continuation-2026-11-24" / "review-launch.json"
CWD = Path("/private/tmp/policyproof-e1-binding-oracle-native-empty")
PREFIX = (
    b"Use only the original question, scenario and archived source in this packet. "
    b"Do not use tools. Return one schema-root JSON object.\n"
)


def prepare():
    cohort_path = RUN / "cohort.json"
    cohort = read(cohort_path)
    cohort_hash = pin(cohort_path.read_bytes())
    if read(RUN / "offline-preflight.json")["cohort"]["cohort_sha256"] != cohort_hash:
        raise ValueError("cohort differs from the offline preflight")
    previous = read(PRIOR)
    argv = previous["argv"].copy()
    argv[argv.index("-C") + 1] = str(CWD)
    if not Path(argv[0]).is_file():
        raise ValueError("registered native Codex executable is missing")
    CWD.mkdir(exist_ok=True, mode=0o700)
    if CWD.is_symlink() or not CWD.is_dir() or any(CWD.iterdir()):
        raise ValueError("native runner requires an empty working directory")
    roster = []
    inputs = {}
    for case in cohort["cases"]:
        for reader, entry in case["references"].items():
            raw = (RUN / entry["path"]).read_bytes()
            if pin(raw) != entry["sha256"]:
                raise ValueError("source request differs from its cohort pin")
            packet = qa._strict(raw)
            source.verify_source_review_request(packet)
            identity = packet["public"]["id"]
            job = "j-" + pin(("e1-native-source/" + identity).encode())[:24]
            if job in inputs:
                raise ValueError("duplicate native source job")
            inputs[job] = raw
            roster.append(
                {
                    "job": job,
                    "case": case["case"],
                    "reader": reader,
                    "request_sha256": entry["sha256"],
                    "stdin_sha256": pin(PREFIX + raw),
                }
            )
    if len(roster) != 120:
        raise ValueError("expected 120 registered source-review slots")
    for job, raw in inputs.items():
        slot = RUN / "native-review" / job
        write(slot / "request.json", raw)
        write(slot / "stdin.txt", PREFIX + raw)
    config = {
        "stage": "source-adjudication",
        "cohort_sha256": cohort_hash,
        "prior_native_launch_sha256": pin(PRIOR.read_bytes()),
        "collector_sha256": pin(Path(__file__).read_bytes()),
        "native_runner_sha256": pin(Path(native.__file__).read_bytes()),
        "argv": argv,
        "cwd": str(CWD),
        "timeout_seconds": previous["timeout_seconds"],
        "maximum_attempts": 120,
        "jobs": roster,
    }
    save("native-review-launch.json", config)
    return config


def execute(config, *, dispatch):
    jobs = [
        native.PredictionJob(
            RUN / "native-review" / row["job"], row["request_sha256"], row["stdin_sha256"]
        )
        for row in config["jobs"]
    ]
    states = native.resume_first_attempt_batch(
        jobs,
        argv=config["argv"],
        cwd=Path(config["cwd"]),
        timeout_seconds=config["timeout_seconds"],
        dispatch=dispatch,
        stage=config["stage"],
    )
    counts = Counter(slot["status"] for slot in states["slots"].values())
    if states["complete"]:
        save(
            "native-review-closed.json",
            {
                "launch_sha256": pin((RUN / "native-review-launch.json").read_bytes()),
                "counts": dict(counts),
                "slots": states["slots"],
            },
        )
    print(dict(counts), flush=True)
    if dispatch and not states["complete"]:
        raise SystemExit(
            "Source-review wave still has incomplete slots. Consult saved terminal state."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Start the registered native model sessions"
    )
    args = parser.parse_args()
    execute(prepare(), dispatch=args.live)


if __name__ == "__main__":
    main()
