"""Freeze label-blind single-edit alternatives and SMT distinguishing scenarios."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from random import Random
from time import perf_counter_ns

from app.compiler.evaluator import evaluate
from app.dsl.ast import Expr
from app.dsl.typecheck import DSLValidationError, infer_sort

from bench.policy_authoring_feedback.logic import formula

from .authoring import DECODER, parse_json
from .mutations import edits, expr_data
from .witness import cedar_domain, sara_domain

REPO = Path(__file__).resolve().parents[2]
CEDAR = REPO / "evidence/cedar-c3"
FEEDBACK = REPO / "evidence/policy-authoring-feedback/study"
DESK = REPO / "examples/cedar_revision/after.json"
C3_OPERATION_FIELDS = {
    "ref": {"symbol_id"},
    "bool": {"bool_value"},
    "and": {"args"},
    "or": {"args"},
    "not": {"arg"},
}
SEED = "policyproof-disagreement-r4-v1"
DESK_SOURCE = (
    "Members may read; an owner may edit. Suspension denies all requests. "
    "A restricted document cannot be accessed without temporary approval; "
    "approval does not supply a grant."
)


def stable(value):
    return (
        json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    ).encode()


def digest(raw):
    return sha256(raw).hexdigest()


def file_hash(path):
    return digest(path.read_bytes())


def read(path):
    value = DECODER.decode(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object in {path}")
    return value


def write(path, obj):
    with path.open("xb") as stream:
        stream.write(stable(obj))


def c3_expression(node):
    if not isinstance(node, dict) or type(node.get("op")) is not str:
        raise ValueError("invalid expression node")
    op = node["op"]
    if op not in C3_OPERATION_FIELDS or set(node) != C3_OPERATION_FIELDS[op] | {"op"}:
        raise ValueError("expression differs from the frozen C3 grammar")
    if op == "bool" and type(node["bool_value"]) is not bool:
        raise ValueError("expected an exact Boolean literal")
    if op == "ref" and type(node["symbol_id"]) is not str:
        raise ValueError("expected a declared input name")
    if op == "not":
        c3_expression(node["arg"])
    if op in ("and", "or"):
        if not isinstance(node["args"], list) or not node["args"]:
            raise ValueError("expected one or more Boolean operands")
        for child in node["args"]:
            c3_expression(child)
    return node


def c3_captures():
    study = CEDAR / "study"
    registration = read(study / "registration.json")
    seal = read(study / "sealed.json")
    if seal["registration_sha256"] != file_hash(study / "registration.json"):
        raise ValueError("C3 registration differs from the seal")
    specs_path = CEDAR / "specifications.json"
    if registration["specifications_sha256"] != file_hash(specs_path):
        raise ValueError("C3 source wording differs from the freeze")
    sources = read(specs_path)
    rows = {}
    for job in registration["jobs"]:
        if job["arm"] != "formal":
            continue
        key = Path(job["slot_name"]).stem
        sealed = seal["slots"][job["job_id"]]
        folder = study / "jobs" / job["job_id"]
        packet = folder / "packet.json"
        raw = folder / "first-message.bin"
        if file_hash(folder / "terminal.json") != sealed["terminal_sha256"]:
            raise ValueError(f"C3 terminal integrity failed for {key}")
        if file_hash(packet) != job["packet_sha256"] or read(packet)["policy"] != sources[key]:
            raise ValueError(f"C3 source packet mismatch for {key}")
        outcome = {
            "origin": "cedar_c3",
            "domain": "cedar",
            "status": sealed["outcome"],
            "source": sources[key],
            "capture_sha256": sealed["first_message_sha256"],
        }
        if raw.is_file() and file_hash(raw) != sealed["first_message_sha256"]:
            raise ValueError(f"C3 response integrity failed for {key}")
        if not raw.is_file():
            outcome["status"] = "missing_capture"
        elif sealed["outcome"] == "captured":
            try:
                value = parse_json(raw.read_bytes())
                if any(value.get(field) != job[field] for field in ("author", "packet_sha256")):
                    raise ValueError("C3 response binds to a different packet or author")
                if value.get("status") == "abstain":
                    outcome.update(status="abstain", reason=value.get("reason"))
                elif (
                    set(value) == {"author", "packet_sha256", "status", "formula"}
                    and value["status"] == "translated"
                ):
                    outcome.update(status="executable", original=c3_expression(value["formula"]))
                else:
                    raise ValueError("unrecognized C3 formal response")
            except (ValueError, RecursionError) as error:
                outcome.update(status="invalid", reason=str(error))
        rows[key] = outcome
    if set(rows) != set(sources):
        raise ValueError("C3 capture inventory differs from the source cohort")
    return rows


def controls(sara):
    lock = read(FEEDBACK / "candidate-lock.json")
    registered = read(FEEDBACK / "review/registration.json")["parent_sha256"]["candidates"]
    if registered != file_hash(FEEDBACK / "candidate-lock.json"):
        raise ValueError("the prior SARA candidate lock changed")
    originals = {
        f"sara68-{side.lower()}": {
            "domain": "sara",
            "origin": "sara_model_control",
            "status": "executable",
            "source": read(FEEDBACK / "sources.json")["sara"]["source"],
            "original": expr_data(formula(candidate["formulas"]["trigger"], sara.fields)),
        }
        for side, candidate in lock["sara"]["candidates"].items()
        if candidate["status"] == "authored"
    }
    originals["cedar-desk"] = {
        "domain": "cedar",
        "origin": "cedar_reviewed_control",
        "status": "executable",
        "source": DESK_SOURCE,
        "original": expr_data(Expr.model_validate(read(DESK))),
    }
    return originals


def bits(values):
    return "".join("1" if value else "0" for value in values)


def proposals(key, item, domain, timings):
    original = Expr.model_validate(item["original"])
    original_predictions = domain.table(original)
    signature = bits(original_predictions)
    records, groups = [], {}
    for index, edit in enumerate(edits(original, domain.env), 1):
        slot = f"{key}-m{index:03d}"
        record = {
            "id": slot,
            "location": list(edit.location),
            "edit": edit.kind,
            "before": expr_data(edit.before),
            "after": expr_data(edit.after),
        }
        try:
            alternative = Expr.model_validate(expr_data(edit.alternative))
            predictions = bits(domain.table(alternative))
        except (ValueError, DSLValidationError, RecursionError) as error:
            records.append(record | {"status": "invalid", "reason": str(error)})
            continue
        if predictions in groups:
            records.append(record | {"status": "duplicate", "representative": groups[predictions]})
            continue
        groups[predictions] = slot
        start = perf_counter_ns()
        result = domain.compare(original, alternative)
        timings["smt_ns"] += perf_counter_ns() - start
        start = perf_counter_ns()
        first_diff = next(
            (
                index
                for index, facts in enumerate(domain.rows)
                if evaluate(original, facts) != evaluate(alternative, facts)
            ),
            None,
        )
        timings["exhaustive_ns"] += perf_counter_ns() - start
        timings["behavior_classes_measured"] += 1
        status = result["status"]
        if (
            status == "equivalent"
            and first_diff is not None
            or status == "distinguished"
            and first_diff is None
        ):
            raise RuntimeError(f"SMT result contradicts exhaustive interpreter for {slot}")
        record.update(
            result,
            alternative=expr_data(alternative),
            alternative_predictions=predictions,
            exhaustive={
                "first_distinguishing_index": first_diff,
                "profiles_examined_until_witness": (
                    first_diff + 1 if first_diff is not None else len(domain.rows)
                ),
            },
        )
        if status == "distinguished":
            # Sampling and presentation order are independent of all reference outcomes.
            seed = int(digest(f"{SEED}/{slot}".encode()), 16)
            rng = Random(seed)
            random_index = rng.randrange(len(domain.rows))
            witness_index = domain.rows.index(result["facts"])
            if result["predictions"] != [
                original_predictions[witness_index],
                predictions[witness_index] == "1",
            ]:
                raise RuntimeError(f"witness replay does not match complete tables for {slot}")
            order = ["original", "alternative"]
            rng.shuffle(order)
            record.update(
                {
                    "witness_index": witness_index,
                    "random_index": random_index,
                    "order": order,
                    "random_scenario": domain.rows[random_index],
                    "random_predictions": [
                        original_predictions[random_index],
                        predictions[random_index] == "1",
                    ],
                    "reserved_indices": [
                        index
                        for index in range(len(domain.rows))
                        if index not in (random_index, witness_index)
                    ],
                }
            )
        records.append(record)
    return item | {"original_predictions": signature, "mutations": records}


def freeze(root):
    cedar, sara = cedar_domain(), sara_domain()
    inputs = c3_captures() | controls(sara)
    domains = {"cedar": cedar, "sara": sara}
    locked = {}
    timings = {}
    for key, item in sorted(inputs.items()):
        if item["status"] != "executable":
            locked[key] = item
            continue
        domain = domains[item["domain"]]
        try:
            infer_sort(Expr.model_validate(item["original"]), domain.env)
        except (ValueError, RecursionError) as error:
            locked[key] = item | {"status": "invalid", "reason": str(error)}
            continue
        locked[key] = proposals(key, item, domain, timings.setdefault(item["origin"], Counter()))

    root.mkdir(mode=0o700)
    selection_sha = digest(stable(locked))
    write(root / "selection.json", locked)
    write(root / "domains.json", {key: domain.rows for key, domain in domains.items()})
    write(root / "timings.json", timings)
    here = Path(__file__).parent
    checked_code = [
        here / f"{name}.py" for name in ("study", "mutations", "witness", "authoring", "evaluate")
    ]
    write(
        root / "freeze.json",
        {
            "protocol": SEED,
            "selection_sha256": selection_sha,
            "domains_sha256": file_hash(root / "domains.json"),
            "c3_seal_sha256": file_hash(CEDAR / "study/sealed.json"),
            "model_control_lock_sha256": file_hash(FEEDBACK / "candidate-lock.json"),
            "code_sha256": {str(path.relative_to(REPO)): file_hash(path) for path in checked_code},
            "registered_operator": "retrospective development only; independent reference opened in score phase",
            "originals": dict(Counter(row["status"] for row in locked.values())),
            "mutations": dict(
                Counter(
                    edit["status"] for row in locked.values() for edit in row.get("mutations", [])
                )
            ),
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    freeze(args.root)


if __name__ == "__main__":
    main()
