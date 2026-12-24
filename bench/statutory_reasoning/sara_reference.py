"""Replay the published SARA 3.1 training entailment directives in SWI-Prolog."""

from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import tarfile
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

RELEASE = "sara_v3.1"
RELEASE_URL = "https://nlp.jhu.edu/law/sara_v3/sara_v3.1.tar.gz"
RELEASE_SHA256 = "1dc7076b9133c5f3c35e5be5a99da4bc2db0e7624231538417c177f7ae5d981b"
SWI_VERSION = "10.0.2"
TIMEOUT_SECONDS = 10
QUESTION = re.compile(r"^% Question\s*\n(?P<question>.*?)\n% Facts", re.M | re.S)
TESTS = re.compile(r"^% Test\s*\n(?P<block>.*?)^:- halt\.\s*\Z", re.M | re.S)
DIRECTIVE = re.compile(r"^:-[ \t]*(.+?)\.[ \t]*$", re.M)
CONSULT = re.compile(r"^:-[ \t]*\[([^]\n]+)\]\.", re.M)
HELPER = re.compile(r"^goal[ \t]*:-[ \t]*(.+?)\.[ \t]*$", re.M | re.S)
PROLOG_QUOTED = re.compile(r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*' """, re.X | re.S)
PROLOG_VARIABLE = re.compile(r"\b(?:[A-Z]\w*|_\w*)\b")


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def read(archive: tarfile.TarFile, relative: str) -> bytes:
    member = archive.getmember(f"{RELEASE}/{relative}")
    if not member.isfile():
        raise ValueError(f"Expected a regular SARA file: {relative}")
    stream = archive.extractfile(member)
    if stream is None:
        raise ValueError(f"Unreadable SARA file: {relative}")
    with stream:
        return stream.read()


def split(archive: tarfile.TarFile, name: str) -> list[str]:
    values = read(archive, f"splits/{name}").decode().splitlines()
    if len(values) != len(set(values)) or not all(
        re.fullmatch(r"[A-Za-z0-9_]+", value) for value in values
    ):
        raise ValueError(f"Invalid SARA {name} case IDs")
    return values


def parse_case(source: str) -> dict:
    question = QUESTION.search(source)
    tests = TESTS.search(source)
    if question is None or tests is None:
        raise ValueError("Missing published question or test block")
    label = question["question"].strip().rsplit(maxsplit=1)[-1].lower()
    if label not in {"entailment", "contradiction"}:
        raise ValueError("Expected a published entailment-task label")
    directives = DIRECTIVE.findall(tests["block"])
    if len(directives) != 1:
        raise ValueError("Expected one published test directive")
    directive = directives[0]
    goal = directive
    if directive == "goal":
        helper = HELPER.search(tests["block"])
        if helper is None:
            raise ValueError("Missing published goal helper")
        goal = helper[1].strip()
    negative = goal.startswith("\\+")
    positive_goal = goal[2:].strip() if negative else goal
    names = PROLOG_VARIABLE.findall(PROLOG_QUOTED.sub(" ", positive_goal))
    return {
        "label": label,
        "test": directive,
        "positive_goal": positive_goal,
        "test_polarity": "negation_as_failure" if negative else "positive",
        "test_shape": "contains_variables" if names else "ground",
        "dependencies": sorted(set(CONSULT.findall(source))),
    }


def command_version(swipl: Path) -> str:
    identity = subprocess.run(
        [swipl, "--version"], check=True, capture_output=True, timeout=TIMEOUT_SECONDS, text=True
    ).stdout.strip()
    if f"version {SWI_VERSION} " not in identity:
        raise ValueError(f"Expected SWI-Prolog {SWI_VERSION}, observed {identity}")
    return identity


def decode(raw: bytes | None, cwd: Path) -> str:
    return (raw or b"").decode("utf-8", errors="replace").replace(f"{cwd}/", "").strip()


def execute(swipl: Path, cwd: Path, case_relpath: str) -> dict:
    command = [swipl, "-q", "-f", "none", "--on-error=halt", "-s", case_relpath, "-t", "halt"]
    try:
        run = subprocess.run(
            command, cwd=cwd, capture_output=True, timeout=TIMEOUT_SECONDS, check=False
        )
    except subprocess.TimeoutExpired as error:
        return {
            "status": "timeout",
            "returncode": None,
            "stdout": decode(error.stdout, cwd),
            "stderr": decode(error.stderr, cwd),
        }
    except OSError as error:
        return {"status": "runtime_error", "returncode": None, "stdout": "", "stderr": str(error)}
    stderr = decode(run.stderr, cwd)
    if run.returncode != 0 or re.search(r"(?m)^ERROR:", stderr):
        status = "runtime_error"
    elif "Goal (directive) failed" in stderr:
        status = "directive_failed"
    else:
        status = "passed"
    return {
        "status": status,
        "returncode": run.returncode,
        "stdout": decode(run.stdout, cwd),
        "stderr": stderr,
    }


def replay_case(archive: tarfile.TarFile, case_id: str, swipl: Path, work: Path) -> dict:
    relative = f"cases/{case_id}.pl"
    raw = read(archive, relative)
    row = {"source_sha256": digest(raw)}
    try:
        parsed = parse_case(raw.decode())
    except ValueError as error:
        return row | {
            "label": None,
            "reference_entails": None,
            "result": {"status": "input_error", "stderr": str(error)},
            "discrepancy": True,
        }
    (work / relative).write_bytes(raw)
    result = execute(swipl, work, relative)
    predicted = parsed["test_polarity"] == "positive" if result["status"] == "passed" else None
    return (
        row
        | parsed
        | {
            "reference_entails": predicted,
            "result": result,
            "discrepancy": predicted is not (parsed["label"] == "entailment"),
        }
    )


def selected_holdout(
    path: Path, expected: str, test_cases: list[str], split_hashes: dict[str, str]
) -> list[str]:
    raw = path.read_bytes()
    if digest(raw) != expected:
        raise ValueError("Frozen SARA selection digest differs")
    selection = json.loads(raw)
    if (
        selection.get("protocol") != "policyproof-sara-1"
        or selection.get("archive_sha256") != RELEASE_SHA256
        or selection.get("official_split_sha256") != split_hashes
    ):
        raise ValueError("Selection belongs to a different SARA release or split")
    cases = selection["selected_official_ids"]
    eligible = {case for case in test_cases if not case.startswith("tax_case_")}
    if not isinstance(cases, list) or not 0 < len(cases) <= 60:
        raise ValueError("Expected a bounded list of held-out cases")
    if len(set(cases)) != len(cases) or not set(cases) <= eligible:
        raise ValueError("Selection contains duplicate or ineligible cases")
    return cases


def run(
    archive: Path,
    swipl: Path,
    output: Path,
    *,
    selection: tuple[Path, str] | None = None,
) -> dict:
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Use a fresh SARA reference output path: {output}")
    raw = archive.read_bytes()
    if digest(raw) != RELEASE_SHA256:
        raise ValueError("Archive does not match pinned SARA 3.1 bytes")
    swipl = swipl.resolve(strict=True)
    runtime_version = command_version(swipl)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as bundle:
        train, heldout = (split(bundle, name) for name in ("train", "test"))
        split_hashes = {name: digest(read(bundle, f"splits/{name}")) for name in ("train", "test")}
        paths = {
            member.name.removeprefix(f"{RELEASE}/cases/").removesuffix(".pl")
            for member in bundle.getmembers()
            if member.isfile()
            and member.name.startswith(f"{RELEASE}/cases/")
            and member.name.endswith(".pl")
        }
        if set(train) & set(heldout) or paths != set(train) | set(heldout):
            raise ValueError("SARA split manifests and case inventory disagree")
        training_cases = [case for case in train if not case.startswith("tax_case_")]
        cases = selected_holdout(*selection, heldout, split_hashes) if selection else training_cases
        assets = sorted(
            member.name.removeprefix(f"{RELEASE}/")
            for member in bundle.getmembers()
            if member.isfile() and member.name.startswith(f"{RELEASE}/statutes/")
        )
        with TemporaryDirectory(dir=output.parent, prefix=".sara-reference-") as scratch:
            work = Path(scratch).resolve() / "release"
            (work / "cases").mkdir(parents=True)
            statute_inventory = {}
            for relative in assets:
                body = read(bundle, relative)
                path = work / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
                statute_inventory[relative] = {
                    "sha256": digest(body),
                    "loads": sorted(set(CONSULT.findall(body.decode())))
                    if relative.endswith(".pl")
                    else [],
                }
            rows = {case: replay_case(bundle, case, swipl, work) for case in cases}
            outcome = {
                "protocol": (
                    "sara-3.1-prolog-holdout-reference-v1"
                    if selection
                    else "sara-3.1-prolog-training-reference-v1"
                ),
                "archive_url": RELEASE_URL,
                "archive_sha256": RELEASE_SHA256,
                "runner_sha256": digest(Path(__file__).read_bytes()),
                "runtime_version": runtime_version,
                "runtime_sha256": digest(swipl.read_bytes()),
                "timeout_seconds": TIMEOUT_SECONDS,
                "official_splits": {
                    "train": {
                        "entries": len(train),
                        "entailment_task": len(training_cases),
                        "numerical": len(train) - len(training_cases),
                        "sha256": split_hashes["train"],
                    },
                    "test": {
                        "entries": len(heldout),
                        "entailment_task": sum(
                            not case.startswith("tax_case_") for case in heldout
                        ),
                        "numerical": sum(case.startswith("tax_case_") for case in heldout),
                        "sha256": split_hashes["test"],
                    },
                },
                "inventory": {
                    "statutes": statute_inventory,
                    ("selected_case_sections" if selection else "training_case_sections"): dict(
                        Counter(case.split("_", 1)[0] for case in cases)
                    ),
                    "test_polarities": dict(
                        Counter(row.get("test_polarity", "unparsed") for row in rows.values())
                    ),
                },
                "summary": {
                    "planned_cases": len(cases),
                    "statuses": dict(Counter(row["result"]["status"] for row in rows.values())),
                    "label_discrepancies": sum(row["discrepancy"] for row in rows.values()),
                },
                "cases": rows,
            }
            if selection:
                outcome["selection_sha256"] = selection[1]
            stage = Path(scratch) / "out"
            stage.mkdir()
            (stage / "reference.json").write_text(
                json.dumps(outcome, sort_keys=True, indent=2) + "\n", encoding="utf-8"
            )
            stage.rename(output)
    return outcome["summary"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--swipl", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--selection-sha")
    args = parser.parse_args()
    if (args.selection is None) != (args.selection_sha is None):
        parser.error("--selection and --selection-sha must be supplied together")
    selection = (args.selection, args.selection_sha) if args.selection is not None else None
    summary = run(args.archive, args.swipl, args.output, selection=selection)
    print(json.dumps(summary, sort_keys=True))
    if summary["label_discrepancies"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
