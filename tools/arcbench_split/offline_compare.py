"""Differential, network-free integration checks against the pre-refactor runner.

Run with ARCBENCH_ORIG_REPO and ARCBENCH_NEW_REPO, or pass --original/--refactored.
Both runners use the same scratch paths, synthetic source, and response fixtures.
The real parser, emit/replay I/O, translations, gates, and SMT solver execute.
Clocks/UUIDs are deterministic; network calls are blocked. The supported repo
root override directs experiment persistence into each isolated case directory.
"""
from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def probe(repo: Path, arguments: list[str]) -> None:
    """Execute the actual entry-point guard with deterministic test dependencies."""
    import datetime
    import socket
    import time
    import uuid
    from itertools import count

    def reject_network(*_args, **_kwargs):
        raise AssertionError("offline differential check attempted network access")

    socket.socket.connect = reject_network
    socket.create_connection = reject_network
    serial = count(1)
    uuid.uuid4 = lambda: uuid.UUID(int=next(serial))
    time.monotonic = lambda: 100.0
    time.perf_counter = lambda: 100.0

    class FrozenDatetime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            value = cls(2026, 1, 1, tzinfo=datetime.UTC)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    entry = repo / "bench" / "arc_bench.py"
    spec = importlib.util.spec_from_file_location("arc_bench", entry)
    module = importlib.util.module_from_spec(spec)
    sys.modules["arc_bench"] = module
    spec.loader.exec_module(module)
    module.datetime = FrozenDatetime
    # Keep .env lookup and experiment writes in the synthetic fixture. The
    # original entry point supports this override (paired_decision uses it).
    data = Path(arguments[arguments.index("--base") + 1])
    module._REPO_ROOT = data.parent / "runtime"
    # Refinement journals import datetime inside their own module.
    datetime.datetime = FrozenDatetime
    sys.argv = ["arc_bench.py", *arguments]
    tree = ast.parse(entry.read_text(encoding="utf-8"))
    guard = next(n for n in tree.body if isinstance(n, ast.If)
                 and ast.unparse(n.test) == "__name__ == '__main__'")
    exec(compile(ast.Module(body=guard.body, type_ignores=[]), str(entry), "exec"), vars(module))


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def atom(variant: str, text: str) -> dict:
    return {
        "kind": "mixed",
        "condition": {"label": "hold a permit", "polarity": "positive"},
        "action": {"label": "enter", "modality": "may"},
        "relation": "necessary" if variant == "invalid" else "enables",
        "source_quote": text,
    }


def response_for(label: str, payload: dict, variant: str, source: str, repo: Path):
    if label == "formalize_car":
        return {"atoms": [atom(variant, source)]}
    if label == "formalize":
        sys.path.insert(0, str(repo / "backend"))
        from app.policy_builder.relation_rules import compose_envelope_from_atoms
        return compose_envelope_from_atoms(
            [atom(variant, source)], proposal_id=payload["proposal_id"],
            document_id=payload["document_id"], span_id=payload["span_ids"][0],
        )
    if label.startswith("atom_"):
        text = str(payload.get("text", payload.get("clause", payload))).lower()
        if "permit" in text and "enter" not in text:
            return {"kind": "condition", "condition": {"label": "hold a permit", "polarity": "positive"}}
        if "enter" in text and "permit" not in text:
            return {"kind": "action", "action": {"label": "enter", "modality": "may"}}
        return atom(variant, source)
    identity = {k: payload[k] for k in ("translator_id", "policy_model_id", "policy_semantic_hash")}
    identity.update(schema_version="0.2", ambiguities=[], unsupported_fragments=[])
    if label == "scenario":
        symbols = payload["policy_vocabulary"]["symbols"]
        facts = [s["symbol_id"] for s in symbols if not s["symbol_id"].startswith(("may_", "must_"))]
        assert facts, payload
        fact = {"op": "ref", "symbol_id": facts[0]}
        if variant in {"invalid", "open"}:
            fact = {"op": "not", "arg": fact}
        elif variant == "impossible":
            fact = {"op": "and", "args": [fact, {"op": "not", "arg": fact}]}
        return {**identity, "premise": fact, "group_instantiations": []}
    if label == "question":
        candidates = payload["outcome_candidates"]
        target = next(s for s in candidates if s.startswith("may_"))
        return {**identity, "question_kind": "YES_NO_PERMISSION", "matched": True,
                "conclusion": {"op": "ref", "symbol_id": target}}
    raise AssertionError(f"No synthetic response defined for phase {label!r}")


def snapshot(path: Path) -> dict[str, str]:
    """Compare all emitted bytes; ZIP member bytes matter, ZIP mtimes do not."""
    out = {}
    for file in sorted(path.rglob("*")):
        if not file.is_file():
            continue
        relative = file.relative_to(path).as_posix()
        if file.suffix == ".zip":
            with zipfile.ZipFile(file) as archive:
                for name in sorted(archive.namelist()):
                    out[f"{relative}!{name}"] = hashlib.sha256(archive.read(name)).hexdigest()
        else:
            out[relative] = hashlib.sha256(file.read_bytes()).hexdigest()
    return out


def run(repo: Path, args: list[str], scratch: Path) -> tuple[int, str, str]:
    env = dict(os.environ)
    for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        env.pop(key, None)
    env["PYTHONHASHSEED"] = "0"
    env["PYTHONPATH"] = str(repo / "backend")
    process = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--_probe", str(repo), *args],
        cwd=scratch, env=env, capture_output=True, text=True, timeout=90,
    )
    # No general UUID/number/hash normalization: those are held deterministic.
    def normalize(value):
        return value.replace(str(repo), "<REPO>")
    return process.returncode, normalize(process.stdout), normalize(process.stderr)


def observed_findings(stdout: str) -> list[str]:
    return re.findall(r"(?m)^\s*Finding\s*:\s*(\S+)\s*$", stdout)


def assert_completed(case: Path, result: tuple[int, str, str], expected: str) -> None:
    assert result[0] == 0, (case.name, result[2][-3000:])
    assert "PHASE 3" in result[1] and observed_findings(result[1]) == [expected], (
        case.name, expected, observed_findings(result[1]), result[1][-4000:])
    assert "Failed to write offline artifacts:" not in result[1], result[1][-3000:]
    assert re.search(r"(?m)^\s*Experiment log\s*:", result[1]), result[1][-3000:]
    runs = case / "runtime" / "experiments" / "runs.jsonl"
    latest = json.loads(runs.read_text(encoding="utf-8").splitlines()[-1])
    assert latest["finding"] == latest["logical_finding"] == expected, latest


def bundle_step(repo, scratch, case, args, bundle, steps, label, flag, *, finding=None):
    result = run(repo, [*args, flag, str(bundle)], scratch)
    assert result[0] == 0, (case.name, label, result[2][-3000:], result[1][-3000:])
    if finding:
        assert_completed(case, result, finding)
    steps.append({"label": label, "result": result, "files": snapshot(case)})


def exercise(repo: Path, scratch: Path, selected: str | None = None) -> dict:
    if scratch.exists():
        shutil.rmtree(scratch)
    scratch.mkdir(parents=True)
    evidence = {}
    for mode, variant in [
        ("car_monolithic", "valid"), ("car_monolithic", "invalid"),
        ("car_monolithic", "open"), ("car_monolithic", "impossible"),
        ("monolithic", "valid"), ("preprocess", "valid"),
    ]:
        name = f"{mode}-{variant}"
        if selected and selected != name:
            continue
        case = scratch / name
        data, fills, trace = case / "data", case / "fills", case / "trace"
        source = "You may enter only if you hold a permit." if variant == "invalid" else "If you hold a permit, you may enter."
        scenario = "I do not hold a permit." if variant in {"invalid", "open"} else "I hold a permit."
        if variant == "impossible":
            scenario = "I hold a permit and I do not hold a permit."
        write_json(data / "dev.json", [{"id": "synthetic-check", "url": "fixture:permit",
            "scenario": scenario, "question": "May I enter?", "answers": [["yes"]], "evidences": []}])
        write_json(data / "documents.json", [{"url": "fixture:permit", "title": "Synthetic permit policy", "contents": [source]}])
        args = ["--base", str(data), "--item", "synthetic-check", "--formalize-mode", mode,
                "--work-dir", str(fills), "--trace-dir", str(trace), "--smt-dump-dir", str(case / "smt")]
        steps = []
        for step in range(10):
            result = run(repo, args, scratch)
            steps.append({"label": f"staged-{step}", "result": result, "files": snapshot(case)})
            if result[0] != 0:
                raise AssertionError(f"{name} step {step} failed: {result[2][-3000:]}\n{result[1][-3000:]}")
            pending = []
            for request in sorted(fills.glob("*-request.json")):
                request_data = json.loads(request.read_text())
                phase = request_data["phase"]
                destination = fills / f"{phase}.json"
                current = json.loads(destination.read_text()) if destination.exists() else {}
                if not current or current.get("_fill_me"):
                    pending.append((destination, phase, request_data["user_payload"]))
            if not pending:
                expected = {"valid": "VALID", "invalid": "INVALID", "open": "SATISFIABLE_BUT_NOT_ENTAILED", "impossible": "IMPOSSIBLE_PREMISES"}[variant]
                assert_completed(case, result, expected)
                break
            for destination, phase, payload in pending:
                write_json(destination, response_for(phase, payload, variant, source, repo))
        else:
            raise AssertionError(f"{name}: staged flow failed to finish")
        # Replay uses the actual replay reader and performs the supplied semantic
        # audit hops, unlike work-dir's intentionally skipped offline audits.
        for phase in ("scenario_semantic_audit", "question_semantic_audit"):
            write_json(fills / f"{phase}.json", {"supported": True, "reason": "Synthetic exact source fixture."})
        replay_args = list(args)
        replay_args[replay_args.index("--work-dir")] = "--replay-dir"
        replay_result = run(repo, replay_args, scratch)
        assert_completed(case, replay_result, expected)
        steps.append({"label": "strict-replay", "result": replay_result, "files": snapshot(case)})

        if mode == "car_monolithic" and variant in {"valid", "open"}:
            bundle = case / "bundle"
            bundle_args = args[:args.index("--work-dir")] + args[args.index("--work-dir") + 2:]
            common = (repo, scratch, case, bundle_args, bundle, steps)
            bundle_step(*common, "isolated-emit", "--emit-bundle")
            write_json(bundle / "formalize_car.json", {"atoms": [atom(variant, source)]})
            bundle_step(*common, "isolated-advance", "--advance-bundle")
            for phase in ("scenario", "question"):
                prompt = (bundle / f"{phase}.prompt.txt").read_text()
                payload = json.loads(prompt.rsplit("\nINPUT:\n", 1)[1])
                write_json(bundle / f"{phase}.json", response_for(phase, payload, variant, source, repo))
            bundle_step(*common, "isolated-consume", "--consume-bundle", finding=expected)
            bundle_step(*common, "refinement-emit", "--refine-bundle", finding=expected)
            # Applying an empty/no-op batch is a supported workflow that must
            # preserve the verified theory and still run the reporting pass.
            bundle_step(*common, "refinement-apply-noop", "--apply-refine-all", finding=expected)
        evidence[name] = steps
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", default=os.environ.get("ARCBENCH_ORIG_REPO"), type=Path)
    parser.add_argument("--refactored", default=os.environ.get("ARCBENCH_NEW_REPO"), type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--case", help="Run one named synthetic case while developing the harness")
    args = parser.parse_args()
    if not args.original or not args.refactored:
        parser.error("both --original and --refactored are required")
    with tempfile.TemporaryDirectory(prefix="arcbench-differential-") as temporary:
        scratch = Path(temporary) / "case"
        original = exercise(args.original.resolve(), scratch, args.case)
        refactored = exercise(args.refactored.resolve(), scratch, args.case)
        report = {"cases": [], "passed": True}
        for name, old in original.items():
            new = refactored[name]
            same = old == new
            report["cases"].append({"name": name, "stages": len(old), "identical": same,
                "checks": [{"label": stage["label"], "exit_code": stage["result"][0],
                    "observed_findings": observed_findings(stage["result"][1]),
                    "stdout_sha256": hashlib.sha256(stage["result"][1].encode()).hexdigest(),
                    "stderr_sha256": hashlib.sha256(stage["result"][2].encode()).hexdigest(),
                    "artifact_count": len(stage["files"]),
                    "artifact_hashes": stage["files"]} for stage in old]})
            print(f"{'SAME' if same else 'DIFF'} {name}: {len(old)} staged invocations")
            if not same:
                report["passed"] = False
                difference = list(difflib.unified_diff(json.dumps(old, indent=2).splitlines(), json.dumps(new, indent=2).splitlines(), fromfile="original", tofile="refactored"))
                report["cases"][-1]["diff"] = difference
                print("\n".join(difference[:90]))
        if args.output:
            write_json(args.output, report)
        return 0 if report["passed"] else 1


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--_probe":
        probe(Path(sys.argv[2]), sys.argv[3:])
    else:
        raise SystemExit(main())
