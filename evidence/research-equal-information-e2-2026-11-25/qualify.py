"""Prepare or run the sealed E2 source-only qualification wave."""

import argparse
from collections import Counter
from pathlib import Path

from prepare_intake import INTAKE, ROOT, read, write

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as native
from bench import answer_specific_source_audit as source

PREVIOUS = ROOT.parent / "research-binding-oracle-e1-2026-11-25" / "native-review-launch.json"
CWD = Path("/private/tmp/policyproof-e2-source-qualification-empty")
PREFIX = (
    b"Use only the supplied archived text and exact question. Preserve all actor, time and "
    b"transaction conditions. Do not use tools or assume unreported facts. Return one JSON object.\n"
)


def freeze():
    selection = ROOT / "source-qualification-plan.json"
    slate = read(selection)
    original_text = INTAKE / "original-text.json"
    argv = read(PREVIOUS)["argv"].copy()
    argv[argv.index("-C") + 1] = str(CWD)
    CWD.mkdir(exist_ok=True, mode=0o700)
    if CWD.is_symlink() or any(CWD.iterdir()):
        raise ValueError("native source review requires an empty working directory")
    rows = []
    for case in slate["cases"].values():
        if case["disposition"] != "packet_ready_review_pending":
            continue
        base = ROOT / "candidate-inputs" / case["case"]
        final_path = base / "shared-final-evidence.json"
        if io._digest(final_path.read_bytes()) != case["final_evidence_sha256"]:
            raise ValueError("registered final evidence changed")
        final_evidence = read(final_path)
        views = {
            "original": read(base / "original-public.json"),
            "final": final_evidence["public"],
        }
        scope = final_evidence["scope"]
        scope_header = io._canonical(
            {"archived_as_of": scope["as_of"], "jurisdiction": scope["jurisdiction"]}
        )
        for review in case["review_slots"]:
            raw = (ROOT / review["path"]).read_bytes()
            if io._digest(raw) != review["sha256"]:
                raise ValueError("sealed source request changed")
            request = qa._strict(raw)
            source.verify_source_review_request(request)
            public = request["public"]
            if {**public, "id": case["case"]} != views[review["pack"]]:
                raise ValueError("review request changed original or final evidence")
            job = "j-" + io._digest(("e2-source/" + public["id"]).encode())[:24]
            slot = ROOT / "native-qualification" / job
            rows.append(
                {
                    "job": job,
                    "case": case["case"],
                    "pack": review["pack"],
                    "reader": review["reader"],
                    "request_sha256": write(slot / "request.json", raw),
                    "stdin_sha256": write(
                        slot / "stdin.txt", PREFIX + scope_header + b"\n\n" + raw
                    ),
                }
            )
    if len(rows) != 8 or len({row["job"] for row in rows}) != 8:
        raise ValueError("expected eight distinct original/final reader positions")
    manifest = {
        "jobs": rows,
        "argv": argv,
        "cwd": str(CWD),
        "timeout_seconds": 150,
        "maximum_attempts": 8,
        "first_reply_per_slot": True,
        "selection_sha256": io._digest(selection.read_bytes()),
        "extracted_source_sha256": io._digest(original_text.read_bytes()),
        "operator_sha256": io._digest(Path(__file__).read_bytes()),
        "native_runner_sha256": io._digest(Path(native.__file__).read_bytes()),
    }
    raw = io._canonical(manifest)
    digest = write(ROOT / "qualification-launch.json", raw)
    return manifest, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    manifest, launch_hash = freeze()
    jobs = [
        native.PredictionJob(
            ROOT / "native-qualification" / j["job"], j["request_sha256"], j["stdin_sha256"]
        )
        for j in manifest["jobs"]
    ]
    state = native.resume_first_attempt_batch(
        jobs,
        argv=manifest["argv"],
        cwd=CWD,
        timeout_seconds=manifest["timeout_seconds"],
        dispatch=args.live,
        stage="source-adjudication",
    )
    counts = Counter(s["status"] for s in state["slots"].values())
    if state["complete"]:
        write(
            ROOT / "qualification-closed.json",
            io._canonical(
                {"launch_sha256": launch_hash, "counts": counts, "slots": state["slots"]}
            ),
        )
    print(dict(counts), flush=True)
    if args.live and not state["complete"]:
        raise SystemExit("E2 qualification stopped with untouched or unreconciled slots")


if __name__ == "__main__":
    main()
