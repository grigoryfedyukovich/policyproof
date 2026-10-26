#!/usr/bin/env python3
"""Replay frozen bound replies under a new implementation, without refilling."""
# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.translation.decision import fingerprint

from bench import route_measurement as m


def prepare_replay(parent, parent_source, out, *, source_protocol=None, allow_pending_parent=False):
    """Verify with the old source, then reuse only byte-identical request frames.

    Public/evaluation inputs and original receipts are copied without changing
    their values. No evaluator JSON is parsed. An incompatible request remains
    pending; no response is rebound to a different request or silently repaired.
    """
    parent, parent_source, out = (Path(p).resolve() for p in (parent, parent_source, out))
    if source_protocol is not None and source_protocol not in {m.route_service.PROTOCOL, m.construct_service.PROTOCOL}:
        raise ValueError("unsupported replay source protocol")
    if out.exists() or out.is_relative_to(parent) or out.is_relative_to(parent_source):
        raise ValueError("code replay requires a new directory outside its parent and source")
    complete = (parent / "decision-freeze.json").is_file()
    if not complete and not allow_pending_parent:
        raise ValueError("freeze the complete parent decisions before code replay")
    program = (
        "import json,sys; from pathlib import Path; "
        "sys.path[:0]=[sys.argv[1],str(Path(sys.argv[1])/'backend')]; "
        "from bench import route_measurement as m; "
        "print(json.dumps(m.verify(Path(sys.argv[2]))))"
    )
    checked = subprocess.run([sys.executable, "-c", program, str(parent_source), str(parent)],
                             cwd=parent_source, capture_output=True, text=True, check=False)
    if checked.returncode:
        raise ValueError("parent checkpoint verification failed: " + checked.stderr[-2000:])
    old = json.loads(checked.stdout)
    # A phase-boundary replay seals the complete validated parent journal,
    # without pretending its pending tasks are terminal decisions.
    snapshot = {p.relative_to(parent).as_posix(): m.sha(p) for p in sorted(parent.rglob("*")) if p.is_file()}
    out.mkdir(parents=True)
    inputs = {}

    def copy(src, name):
        destination = out / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, destination)
        inputs[name] = m.sha(destination)

    for name in old["inputs"]:
        if not name.startswith("replay-inputs/"):
            copy(parent / name, name)
    for name in (("run.json", "decision-freeze.json") if complete else ("run.json", "progress.json")):
        copy(parent / name, "replay-inputs/parent-" + name)
    m.write(out / "replay-inputs/parent-checkpoint.json", snapshot)
    inputs["replay-inputs/parent-checkpoint.json"] = m.sha(out / "replay-inputs/parent-checkpoint.json")
    for response in sorted((parent / "items").glob("*/*.response.json")):
        phase = response.name.removesuffix(".response.json")
        if phase not in {"goal", "policy", "scenario"}:
            continue
        for suffix in ("request.json", "response.json"):
            name = f"items/{response.parent.name}/{phase}.{suffix}"
            copy(parent / name, "replay-inputs/" + name)
    if snapshot != {p.relative_to(parent).as_posix(): m.sha(p) for p in sorted(parent.rglob("*")) if p.is_file()}:
        raise ValueError("parent checkpoint changed while preparing replay")
    manifest = {k: v for k, v in old.items() if k not in {"experiment_id", "replay"}}
    manifest.update(implementation=m.paired.implementation(), runtime=m.paired.runtime_versions(), inputs=inputs,
        qualification="development code replay of sealed replies; no fresh model-quality measurement",
        replay={"protocol": "code-replay-v1" if complete else "phase-replay-v1", "parent_experiment_id": old["experiment_id"],
                "parent_manifest_sha256": m.sha(parent / "run.json"),
                "parent_decision_freeze_sha256": m.sha(parent / "decision-freeze.json") if complete else None,
                "parent_complete": complete,
                "parent_checkpoint_sha256": fingerprint(snapshot),
                "reuse_policy": "unchanged complete request and original receipt values only"})
    if source_protocol is not None:
        manifest["source_protocol"] = source_protocol
    manifest["experiment_id"] = fingerprint(manifest)
    m.write(out / "run.json", manifest)
    progress = m.advance(out)
    reused = Counter()
    with tempfile.TemporaryDirectory(prefix="policyproof-code-replay-") as temporary:
        temporary = Path(temporary)
        for index in range(3):
            empty, filled = temporary / f"empty-{index}.zip", temporary / f"filled-{index}.zip"
            m.export(out, empty)
            with zipfile.ZipFile(empty) as z, zipfile.ZipFile(filled, "w", zipfile.ZIP_DEFLATED) as result:
                frontier = json.loads(z.read("frontier.json"))
                replacements, admissions = {}, []
                for task in frontier["tasks"]:
                    name = f"items/{task['id']}/{task['phase']}"
                    original = out / "replay-inputs" / (name + ".response.json")
                    if not original.exists():
                        continue
                    if m.read(out / (name + ".request.json")) != m.read(out / "replay-inputs" / (name + ".request.json")):
                        continue
                    replacements[task["task"] + "/response.json"] = original.read_bytes()
                    admissions.append((task, name, original))
                for name in z.namelist():
                    result.writestr(name, replacements.get(name, z.read(name)))
            if not admissions:
                break
            imported = m.import_replies(out, filled)
            if imported["imported"] != len(admissions):
                raise ValueError("unexpected code-replay admission count")
            for task, name, original in admissions:
                m.write(out / (name + ".replay.json"), {
                    "parent_experiment_id": old["experiment_id"],
                    "source_response_sha256": m.sha(original),
                    "request_sha256": task["request_sha256"]})
                reused[task["phase"]] += 1
            progress = m.advance(out)
    m.verify(out)
    return {"experiment_id": manifest["experiment_id"], "parent_experiment_id": old["experiment_id"],
            "reused_replies": dict(reused), "new_model_calls": 0,
            "progress": dict(Counter(r["status"] + ":" + str(r.get("phase") or r.get("answer")) for r in progress))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", type=Path, required=True)
    parser.add_argument("--parent-source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source-protocol", choices=("constructs", "routes"))
    parser.add_argument("--allow-pending-parent", action="store_true",
                        help="Seal a validated phase-boundary journal without declaring pending decisions complete")
    args = parser.parse_args()
    try:
        protocol = (m.construct_service.PROTOCOL if args.source_protocol == "constructs" else
                    m.route_service.PROTOCOL if args.source_protocol == "routes" else None)
        print(json.dumps(prepare_replay(args.parent, args.parent_source, args.out, source_protocol=protocol,
                                      allow_pending_parent=args.allow_pending_parent), indent=2))
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as error:
        parser.exit(2, f"route code replay: {error}\n")


if __name__ == "__main__":
    main()
