"""Freeze, dispatch, and seal the bounded policy authoring feedback study."""

from __future__ import annotations

import argparse
import fcntl
import importlib.util
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from .design import METERING, REPO, WITNESS_SCOPE, evaluation_cases, policy_inputs
from .logic import Domain

TRANSPORT = REPO / "evidence/academic-blind-transfer/published/v3/comparison/author_run.py"
CEDAR_RECEIPT = REPO / "evidence/cedar-c2/intake/receipt.json"
BINARY = Path(shutil.which("codex") or "/nonexistent/codex").resolve()
FORMULA_GRAMMAR = (
    "Use field names, True, False, whole integer constants, parentheses, and, or, not, "
    "and comparisons ==, !=, <, <=, >, >=. Use no calls, arithmetic, unknown fields "
    "or new helper variables. Each target needs one Boolean formula."
)
AUTHOR = (
    "Read the supplied benchmark source and scope. Independently produce a formula for "
    "each listed target. Return packet_sha256, author, status='authored', and formulas "
    "(an object mapping each target to one expression string). If you cannot supply a "
    "faithful encoding, return packet_sha256, author, status='abstain', and reason."
)
REVIEW = (
    "Review these two anonymous candidate policies against the source. Use the given "
    "comparison scenario if present as an example; if there is none, review the source "
    "and candidates directly. Select A or B as the better starting point. If both "
    "faithfully express the source, select either one without a change. You may make "
    "at most one change to one target formula, justified by an exact verbatim quote "
    "from the supplied source. Return packet_sha256, author, status='reviewed', selection "
    "('A' or 'B'), quote (one deciding source excerpt), and repair (null or an object "
    "with target and formula). If the source does not settle your choice, return "
    "packet_sha256, author, status='undetermined', and reason."
)
DIRECT = (
    "Use only the benchmark source, scope and scenario. Answer the indicated target "
    "yes if it follows, no if it is ruled out, or open if the facts permit both outcomes. "
    "An optional previous reading is provided for a second review; judge it against the "
    "source and scenario and correct it if needed. Return packet_sha256, author, verdict "
    "('yes', 'no', 'open', or 'abstain'), and a brief reason."
)
MAPPING = (
    "Map scenario facts into the supplied vocabulary without deciding the target. "
    "Include only observed facts and leave omitted facts absent. Use JSON Boolean values "
    "and whole integers for tax_year and agi_usd. Return packet_sha256, author, "
    "status='mapped', and facts, an object mapping known field names to their values. "
    "If unable to map, return packet_sha256, author, status='abstain', and reason."
)
MAX_JOBS = {"candidate": 4, "review": 4, "case": 24, "second": 12}
ENDPOINTS = {
    "primary": "paired corrections and regressions of witness review vs source review on "
    "fixed held-out inputs, counted per family and decision",
    "end_to_end": "all 12 case slots per arm with correct, wrong, unanswered and blocked",
    "repair_budget": "one target change at most per family per reviewer",
    "reference": "Cedar qualified desk oracle and independently reviewed SARA A-band trigger",
    "stopping": "one frozen cycle; if candidates agree, no solver-feedback effect is estimable",
    "source_evidence": "exact unique source quotation plus independent acceptance of behavioral effect",
    "credits": "each automatic formal arm charges shared candidates, its reviewer, and shared mappings",
}


def stable(value):
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def hash_bytes(raw):
    return sha256(raw).hexdigest()


def digest(path):
    return hash_bytes(path.read_bytes())


def unique_pairs(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate JSON fields")
    return result


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_pairs)


def save(path, raw):
    with path.open("xb") as stream:
        stream.write(raw)


def write(path, value):
    save(path, stable(value))


def transport(allowance):
    spec = importlib.util.spec_from_file_location("qualified_policy_feedback_transport", TRANSPORT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.MODEL = METERING["model"]
    module.EFFORT = METERING["effort"]
    module.TIME_LIMIT = METERING["timeout_seconds"]
    module.OUTPUT_BUDGET = allowance
    return module


def phase(root, stage, packets, parents):
    folder = root / stage
    folder.mkdir(mode=0o700)
    (folder / "jobs").mkdir()
    allowance = METERING["policy_tokens" if stage in ("candidate", "review") else "case_tokens"]
    if len(packets) > MAX_JOBS[stage]:
        raise ValueError(f"{stage} exceeds its planned slots")
    template = transport(allowance).LAUNCHER.replace("8192 tokens", f"{allowance} tokens")
    jobs = []
    for key, packet in sorted(packets.items()):
        arm = key.split("-", 1)[0]
        (folder / f"{arm}-inbox").mkdir(exist_ok=True)
        jobdir = folder / "jobs" / key
        jobdir.mkdir(mode=0o700)
        raw = stable(packet)
        h = hash_bytes(raw)
        author = f"feedback-{key}"
        prompt = template.format(digest=h, author=author).encode() + raw
        save(jobdir / "packet.json", raw)
        save(jobdir / "prompt.txt", prompt)
        jobs.append(
            dict(
                job_id=key,
                arm=arm,
                slot_name=f"{key}.json",
                author=author,
                packet_sha256=h,
                prompt_sha256=hash_bytes(prompt),
            )
        )
    write(
        folder / "registration.json",
        {
            "jobs": sorted(jobs, key=lambda item: item["packet_sha256"]),
            "allowance": allowance,
            "parent_sha256": parents,
        },
    )


def freeze(root):
    root.mkdir(mode=0o700)
    public = policy_inputs()
    write(root / "sources.json", public)
    write(root / "cases-in-custody.json", evaluation_cases())
    sources = [
        Path(__file__),
        Path(__file__).with_name("design.py"),
        Path(__file__).with_name("logic.py"),
        Path(__file__).with_name("score.py"),
        TRANSPORT,
    ]
    write(
        root / "freeze.json",
        {
            "model": METERING,
            "witness_scope": WITNESS_SCOPE,
            "endpoints": ENDPOINTS,
            "planned": MAX_JOBS,
            "sources_sha256": digest(root / "sources.json"),
            "case_custody_sha256": digest(root / "cases-in-custody.json"),
            "cedar_receipt_sha256": digest(CEDAR_RECEIPT),
            "binary_sha256": digest(BINARY),
            "code_sha256": {str(path.relative_to(REPO)): digest(path) for path in sources},
        },
    )
    packets = {
        f"author-{family}-{side}": {**source, "language": FORMULA_GRAMMAR, "instructions": AUTHOR}
        for family, source in public.items()
        for side in ("a", "b")
    }
    phase(root, "candidate", packets, {"freeze": digest(root / "freeze.json")})


def verify(root):
    record = read(root / "freeze.json")
    if (
        record["sources_sha256"] != digest(root / "sources.json")
        or record["case_custody_sha256"] != digest(root / "cases-in-custody.json")
        or record["cedar_receipt_sha256"] != digest(CEDAR_RECEIPT)
        or record["binary_sha256"] != digest(BINARY)
        or any(digest(REPO / path) != h for path, h in record["code_sha256"].items())
    ):
        raise ValueError("frozen source, code, native launcher, or evaluation custody differs")


def launch(root, stage, workers):
    verify(root)
    folder = root / stage
    record = read(folder / "registration.json")
    runner = transport(record["allowance"])
    for job in record["jobs"]:
        jobdir = folder / "jobs" / job["job_id"]
        if (
            digest(jobdir / "packet.json") != job["packet_sha256"]
            or digest(jobdir / "prompt.txt") != job["prompt_sha256"]
        ):
            raise ValueError("registered packet or prompt differs")
    with (folder / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (folder / "sealed.json").exists():
            raise ValueError("phase is already sealed")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(folder, BINARY, job), record["jobs"]))


def require_fields(value, *keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError(f"expected fields {keys}")


def seal(root, stage):
    verify(root)
    folder = root / stage
    slots = {}
    with (folder / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for job in read(folder / "registration.json")["jobs"]:
            path = folder / "jobs" / job["job_id"]
            terminal = read(path / "terminal.json")
            first = path / "first-message.bin"
            row = {"transport": terminal["status"], "terminal": terminal, "response_sha256": None}
            if first.is_file():
                row["response_sha256"] = digest(first)
            if terminal["status"] == "captured":
                if row["response_sha256"] != terminal["response_sha256"]:
                    raise ValueError("native response digest differs")
                try:
                    value = read(first)
                    if not isinstance(value, dict) or any(
                        value.get(key) != job[key] for key in ("author", "packet_sha256")
                    ):
                        raise ValueError("invalid author binding")
                    row["response"] = {
                        key: value
                        for key, value in value.items()
                        if key not in ("author", "packet_sha256")
                    }
                except (ValueError, RecursionError) as error:
                    row.update(transport="malformed", reason=str(error))
            slots[job["job_id"]] = row
        write(
            folder / "sealed.json",
            {"slots": slots, "registration_sha256": digest(folder / "registration.json")},
        )
    print(stage, "sealed", len(slots), flush=True)
    return slots


def rows(root, stage):
    folder = root / stage
    data = read(folder / "sealed.json")
    if data["registration_sha256"] != digest(folder / "registration.json"):
        raise ValueError("sealed registration changed")
    for key, value in data["slots"].items():
        job = folder / "jobs" / key
        raw = job / "first-message.bin"
        expected = digest(raw) if raw.is_file() else None
        if read(job / "terminal.json") != value["terminal"] or expected != value["response_sha256"]:
            raise ValueError(f"sealed terminal artifacts changed for {key}")
    return data["slots"]


def candidate(row, source, domain):
    if row["transport"] != "captured":
        return {"status": row["transport"]}
    value = row["response"]
    try:
        if value.get("status") == "abstain":
            require_fields(value, "status", "reason")
            return value
        require_fields(value, "status", "formulas")
        if value["status"] != "authored":
            raise ValueError("unrecognized candidate status")
        require_fields(value["formulas"], *source["decisions"])
        for expr in value["formulas"].values():
            domain.term(expr)
        return value
    except (ValueError, RecursionError) as error:
        return {"status": "invalid", "reason": str(error)}


def describe(witness, source):
    return {
        "scenario": "; ".join(
            f"{source['vocabulary'][key]} = {str(value).lower()}"
            for key, value in witness["facts"].items()
        ),
        "target": witness["target"],
        "possible_conclusions": dict(zip(("A", "B"), witness["verdicts"], strict=True)),
    }


def prepare_review(root):
    verify(root)
    sources, responses = read(root / "sources.json"), rows(root, "candidate")
    lock, packets = {}, {}
    for family, source in sources.items():
        domain = Domain(family)
        # Change position by family and use the same presentation in both arms.
        sides = sorted(
            ("a", "b"), key=lambda side: hash_bytes(f"feedback/v1/{family}/{side}".encode())
        )
        candidates = dict(
            zip(
                ("A", "B"),
                (candidate(responses[f"author-{family}-{side}"], source, domain) for side in sides),
                strict=True,
            )
        )
        record = {"candidates": candidates, "transport_order": sides, "witness": None}
        if all(row["status"] == "authored" for row in candidates.values()):
            by_target = {
                target: tuple(row["formulas"][target] for row in candidates.values())
                for target in source["decisions"]
            }
            try:
                record["witness"] = domain.witness(by_target)
                record["comparison"] = (
                    "disagreement" if record["witness"] else "no_development_disagreement"
                )
            except RuntimeError as error:
                record.update(comparison="solver_unresolved", reason=str(error))
            common = {
                **source,
                "language": FORMULA_GRAMMAR,
                "instructions": REVIEW,
                "candidates": {side: row["formulas"] for side, row in candidates.items()},
            }
            packets[f"source-{family}"] = common
            packets[f"witness-{family}"] = common | (
                {"comparison": describe(record["witness"], source)} if record["witness"] else {}
            )
        else:
            record["comparison"] = "candidate_blocked"
        lock[family] = record
    write(root / "candidate-lock.json", lock)
    phase(
        root,
        "review",
        packets,
        {
            "candidates": digest(root / "candidate-lock.json"),
            "author_seal": digest(root / "candidate/sealed.json"),
        },
    )
    print({family: value["comparison"] for family, value in lock.items()}, flush=True)


def review(row, source, candidates, domain):
    if row is None:
        return {"status": "blocked"}
    if row["transport"] != "captured":
        return {"status": row["transport"]}
    value = row["response"]
    try:
        if value.get("status") == "undetermined":
            require_fields(value, "status", "reason")
            return value
        require_fields(value, "status", "selection", "quote", "repair")
        selection = value["selection"]
        if value["status"] != "reviewed" or selection not in ("A", "B"):
            raise ValueError("unexpected review selection")
        quote = value["quote"]
        source_text = source["source"]
        if type(quote) is not str or len(quote.strip()) < 12 or source_text.count(quote) != 1:
            raise ValueError("ambiguous or nonverbatim source quote")
        offset = source_text.index(quote)
        formulas = candidates[selection]["formulas"].copy()
        patch = value["repair"]
        if patch is not None:
            require_fields(patch, "target", "formula")
            if patch["target"] not in formulas:
                raise ValueError("repair changes an unknown target")
            domain.term(patch["formula"])
            formulas[patch["target"]] = patch["formula"]
        return {**value, "formulas": formulas, "source_span": [offset, offset + len(quote)]}
    except (TypeError, ValueError, RecursionError) as error:
        return {"status": "invalid", "reason": str(error)}


def prepare_cases(root):
    from .score import cedar_reference, development_check

    verify(root)
    sources = read(root / "sources.json")
    locked, reviews = read(root / "candidate-lock.json"), rows(root, "review")
    if read(root / "review/registration.json")["parent_sha256"]["candidates"] != digest(
        root / "candidate-lock.json"
    ):
        raise ValueError("locked candidates changed after review registration")
    native = cedar_reference()
    record = {}
    for family, source in sources.items():
        domain = Domain(family)
        candidates = locked[family]["candidates"]
        outcomes = {}
        for arm in ("source", "witness"):
            result = review(reviews.get(f"{arm}-{family}"), source, candidates, domain)
            if result["status"] == "reviewed":
                result["development_check"] = development_check(family, result["formulas"], native)
                other = candidates["B" if result["selection"] == "A" else "A"]["formulas"]
                examples = locked[family]["witness"]
                try:
                    result["residual_vs_other_candidate"] = domain.witness(
                        {key: (value, other[key]) for key, value in result["formulas"].items()},
                        excluded=[examples["facts"]] if examples else [],
                    )
                except RuntimeError as error:
                    result["residual_unresolved"] = str(error)
            outcomes[arm] = result
        record[family] = outcomes
    write(root / "review-lock.json", record)
    cases = read(root / "cases-in-custody.json")
    packets = {}
    for key, case in cases.items():
        source = sources[case["family"]]
        packet = {**source, "target": case["target"], "scenario": case["scenario"]}
        packets[f"initial-{key}"] = packet | {"instructions": DIRECT}
        packets[f"mapping-{key}"] = packet | {"instructions": MAPPING}
    phase(
        root,
        "case",
        packets,
        {
            "review_lock": digest(root / "review-lock.json"),
            "case_custody": digest(root / "cases-in-custody.json"),
        },
    )


def direct(row):
    if row["transport"] != "captured":
        return {"verdict": "unanswered", "status": row["transport"]}
    value = row["response"]
    try:
        require_fields(value, "verdict", "reason")
        if value["verdict"] not in ("yes", "no", "open", "abstain"):
            raise ValueError("invalid verdict")
        if not isinstance(value["reason"], str):
            raise ValueError("missing reason")
        return value
    except ValueError as error:
        return {"verdict": "unanswered", "status": "invalid", "reason": str(error)}


def prepare_second(root):
    verify(root)
    responses = rows(root, "case")
    cases = read(root / "cases-in-custody.json")
    sources = read(root / "sources.json")
    packets = {}
    for key, case in cases.items():
        original = direct(responses[f"initial-{key}"])
        packets[f"second-{key}"] = {
            **sources[case["family"]],
            "target": case["target"],
            "scenario": case["scenario"],
            "instructions": DIRECT,
            "previous_reading": (
                original if original["verdict"] in ("yes", "no", "open", "abstain") else None
            ),
        }
    phase(root, "second", packets, {"case_seal": digest(root / "case/sealed.json")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=("freeze", "launch", "seal", "review", "cases", "second")
    )
    parser.add_argument("root", type=Path)
    parser.add_argument("--stage", choices=MAX_JOBS)
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    if args.command == "launch" and args.stage:
        launch(args.root, args.stage, args.workers)
    elif args.command == "seal" and args.stage:
        seal(args.root, args.stage)
    else:
        actions = {
            "freeze": freeze,
            "review": prepare_review,
            "cases": prepare_cases,
            "second": prepare_second,
        }
        if args.command not in actions:
            parser.error("--stage is required")
        actions[args.command](args.root)


if __name__ == "__main__":
    main()
