"""Compute must and may Cedar decisions and preserve unsupported requests."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.dsl.ast import Expr, ExprOp

from . import r88_reader_contract as reader
from . import r89_host_bound_review as host
from . import r89_scoped_author as scoped
from . import r89_source_alternatives as targets
from .mutations import expr_data
from .r8_clauses import join
from .study import digest, read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r89-decision-regions-v1"


def decision_vector(domain, expression):
    return "".join("1" if allow else "0" for allow in domain.table(expression))


def collect(source, enumerations):
    """Merge identical decision classes while retaining every source reading."""
    classes = {}
    for identity, result in enumerations.items():
        if result["source_sha256"] != digest(source.encode()):
            raise ValueError("decision classes belong to a different policy source")
        for vector, entry in result["alternatives"].items():
            merged = classes.setdefault(vector, {"formula": entry["formula"], "provenance": []})
            merged["provenance"].extend({"input": identity, **item} for item in entry["readings"])
    return classes


def compare(candidate, classes, *, incomplete=(), original_status="review_required"):
    """Build expressions and witnesses from a trusted, source-only enumeration."""
    result = {
        "protocol": PROTOCOL,
        "original_status": original_status,
        "evidence_issues": sorted(
            set(incomplete) | ({"no_alternatives"} if not classes else set())
        ),
        "regions": None,
        "profiles": [],
        "whole_policy_status": "review_required",
    }
    domain = cedar_domain()
    actual = None if candidate is None else decision_vector(domain, candidate)
    if result["evidence_issues"] or actual is None:
        reason = "incomplete_evidence" if result["evidence_issues"] else "candidate_unavailable"
        result["profiles"] = [{"status": reason} for _ in domain.rows]
        return result

    vectors, expressions = sorted(classes), []
    for vector in vectors:
        formula = Expr.model_validate(classes[vector]["formula"])
        if decision_vector(domain, formula) != vector or not classes[vector]["provenance"]:
            raise ValueError("decision class differs from its checked formula or lacks provenance")
        expressions.append(formula)
    must = join(ExprOp.AND, tuple(expressions))
    may = join(ExprOp.OR, tuple(expressions))
    lower = decision_vector(domain, must)
    upper = decision_vector(domain, may)
    result["regions"] = {
        "must_allow": expr_data(must),
        "may_allow": expr_data(may),
        "must_vector": lower,
        "may_vector": upper,
        "decision_classes": classes,
    }
    for index, (lo, hi, decision) in enumerate(zip(lower, upper, actual, strict=True)):
        row = {"candidate": decision == "1", "must_allow": lo == "1", "may_allow": hi == "1"}
        if lo != hi:
            row["status"] = "ambiguous_policy"
            row["witness"] = {
                "facts": domain.rows[index],
                "allow_class": next(vector for vector in vectors if vector[index] == "1"),
                "deny_class": next(vector for vector in vectors if vector[index] == "0"),
            }
        elif lo != decision:
            row["status"] = "candidate_conflict"
            row["witness"] = {"facts": domain.rows[index], "common_class": vectors[0]}
        else:
            row["status"] = "supported"
            row["allow"] = decision == "1"
        result["profiles"].append(row)
    if original_status == "accepted" and all(
        row["status"] == "supported" for row in result["profiles"]
    ):
        result["whole_policy_status"] = "accepted"
        result["formula"] = expr_data(candidate)
    return result


def request(result, facts):
    """Answer only when all compatible completions have supported decisions."""
    domain = cedar_domain()
    domain.equalities(facts)
    rows = result["profiles"]
    compatible = [
        index
        for index, complete in enumerate(domain.rows)
        if all(complete[key] == value for key, value in facts.items())
    ]
    withheld = [index for index in compatible if rows[index]["status"] != "supported"]
    if withheld:
        return {
            "status": "review_required",
            "verdict": None,
            "completions": compatible,
            "withheld": withheld,
            "reasons": sorted({rows[index]["status"] for index in withheld}),
        }
    values = {rows[index]["allow"] for index in compatible}
    verdict = "open" if len(values) > 1 else "yes" if True in values else "no"
    return {"status": "supported", "verdict": verdict, "completions": compatible, "withheld": []}


def preserved_readings(source, evidence):
    """Keep all original complete source readings alongside newly enumerated ones."""
    inventory = reader.sentence_inventory(source)
    labels = "\n".join(map(reader.anchor, inventory))
    domain = cedar_domain()
    result = {}
    for identity, item in evidence.items():
        if item["status"] != "complete":
            continue
        reply = reader.REPLY.validate_python(item["reply"])
        for reading in reply.readings:
            expression = scoped.compose(
                reader.compile_reading(reading, reading.name, inventory, labels)
            )
            vector = decision_vector(domain, expression)
            group = result.setdefault(vector, {"formula": expr_data(expression), "readings": []})
            group["readings"].append(
                {"reviewer": identity, "reading": reading.model_dump(mode="json")}
            )
    return {"alternatives": result, "source_sha256": digest(source.encode())}


def admit(raw, packet, capture, frames, *, limit=targets.MAX_ASSIGNMENTS):
    """Evaluate trusted source frames alongside independently attested reviews."""
    receipt = host.admit(raw, packet, capture)
    source = packet["source"]
    evidence = receipt["reader_evidence"]
    if frames.keys() - evidence.keys():
        raise ValueError("source frame names an unregistered review slot")
    results = {
        key: targets.enumerate_readings(source, frame, limit=limit) for key, frame in frames.items()
    }
    problems = [
        f"review/{key}/{item['status']}"
        for key, item in evidence.items()
        if item["status"] != "complete"
    ]
    problems.extend(f"frame/{slot}/missing" for slot in sorted(evidence.keys() - frames.keys()))
    problems.extend(
        f"frame/{key}/{item['status']}"
        for key, item in results.items()
        if item["status"] != "complete"
    )
    if receipt["author_status"] != "accepted":
        problems.append(f"author/{receipt['author_status']}")
    author_formula = receipt.get("unchecked", receipt).get("formula")
    candidate = Expr.model_validate(author_formula) if author_formula is not None else None
    evidence_sets = results | {"original_reviews": preserved_readings(source, evidence)}
    checked = compare(
        candidate,
        collect(source, evidence_sets),
        incomplete=problems,
        original_status=receipt["status"],
    )
    return checked | {"capture_sha256": receipt["capture_sha256"], "frame_receipts": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("reply", type=Path)
    parser.add_argument("capture", type=Path)
    parser.add_argument("frames", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--facts", type=Path)
    args = parser.parse_args()
    frames = {
        slot: targets.SourceFrame.model_validate(row) for slot, row in read(args.frames).items()
    }
    result = admit(args.reply.read_bytes(), read(args.packet), args.capture, frames)
    if args.facts is not None:
        result["request"] = request(result, read(args.facts))
    write(args.output, result)


if __name__ == "__main__":
    main()
