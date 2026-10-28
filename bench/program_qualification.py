#!/usr/bin/env python3
"""Small blind source-program qualification before exporting another full cohort.

The public pack contains no expectations or fixture replies. Catalogs are
hand-authored control inputs, so this does not measure catalog extraction.
Only the report action reads expectations, after all outcomes are frozen.
"""

# ruff: noqa: E402
from __future__ import annotations

import argparse
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
from app.translation import source_program_service as service
from app.translation.decision import fingerprint

from bench import obligation_measurement as c
from bench.source_program_controls import (
    fact_fixture,
    fixture,
    procedure_catalog_conflict_fixture,
    simple_fixture,
)


def cases():
    """Fixed public controls, with independently specified outcome expectations."""
    complete = {"registered": True, "age": 20, "local": True, "active": True, "suspended": False}
    result = []
    for role, observations in [
        ("grant", [(True, "yes"), (False, "abstain"), (None, "conditional")]),
        ("negative", [(True, "no"), (False, "abstain")]),
        ("necessary", [(False, "no"), (True, "abstain")]),
        ("discretion", [(True, "abstain")]),
        ("procedure", [(True, "yes")]),
    ]:
        for observed, expected in observations:
            result.append(
                (
                    f"control-{len(result) + 1:02d}",
                    procedure_catalog_conflict_fixture()
                    if role == "procedure"
                    else simple_fixture(role, observed),
                    expected,
                )
            )
    result.append(("control-10", fact_fixture(), "yes"))
    for observed, expected in [
        ({**complete, "active": False, "exempt": True}, "yes"),
        ({**complete, "active": False, "exempt": False}, "no"),
    ]:
        result.append((f"control-{len(result) + 1:02d}", fixture(observed, nested=True), expected))
    for observed, expected in [
        ({**complete, "local": False, "emergency": True}, "yes"),
        ({**complete, "local": False, "emergency": False}, "no"),
    ]:
        result.append(
            (f"control-{len(result) + 1:02d}", fixture(observed, alternative=True), expected)
        )
    # A second factual document supplies an explicit negative, independently
    # from the positive factual control and with no observation request.
    from app.translation.obligation_models import SourceCatalog

    from bench.source_program_controls import bind

    public, catalog, program, binding = fact_fixture()
    text = "An assistance hotline does not exist."
    public = public.model_copy(update={"policy_text": text})
    cat = catalog.model_dump(mode="json")
    cat["source_sha256"] = fingerprint(text)
    cat["clauses"][0].update(kind="negative", statement=text)
    catalog = SourceCatalog.model_validate(cat)
    program = program.model_copy(
        update={"source_sha256": catalog.source_sha256, "catalog_sha256": fingerprint(catalog)}
    )
    result.append(
        ("control-15", (public, catalog, program, bind(program, catalog, binding.goal)), "no")
    )
    return result


def prepare(out, archive=None):
    out = Path(out)
    controls = cases()
    rows = [{"id": item, **values[0].model_dump(mode="json")} for item, values, _ in controls]
    expected = {item: answer for item, _, answer in controls}
    with tempfile.TemporaryDirectory(prefix="policyproof-qualification-") as temporary:
        path = Path(temporary) / "expectations.json"
        c.write(
            path,
            {
                "qualification": "synthetic control contract, not corpus accuracy",
                "expected": expected,
            },
        )
        manifest = c.prepare_public(
            rows, out, engine=service, sealed_inputs={"qualification/expectations.json": path}
        )
    catalogs = {
        service.source_request(values[0].policy_text)["request_sha256"]: values[1]
        for _, values, _ in controls
    }
    for task in c.frontier(out)["tasks"]:
        frame = c.read(out / task["folder"] / (task["phase"] + ".request.json"))
        c._admit(
            out / task["folder"],
            frame,
            {
                "request_sha256": frame["request_sha256"],
                "provider": "fixture-control",
                "model": "hand-authored-catalog-v1",
                "response": catalogs[frame["request_sha256"]].model_dump(mode="json"),
            },
        )
    c.advance(out)
    if archive is not None:
        c.export(out, Path(archive))
    return {
        "experiment_id": manifest["experiment_id"],
        "items": len(rows),
        "documents": len(catalogs),
        "tasks": len(c.frontier(out)["tasks"]),
        "expected_answers_exported": False,
    }


def report(out):
    out = Path(out)
    c.verify(out)
    if not (out / "decision-freeze.json").exists():
        raise ValueError("freeze every qualification outcome before consulting expectations")
    frozen = c.sha(out / "decision-freeze.json")
    # This is the first expectation read in the execution/scoring workflow.
    expected = c.read(out / "qualification/expectations.json")["expected"]
    rows = c.read(out / "progress.json")["rows"]
    if {r["id"] for r in rows} != set(expected) or any(r["status"] == "pending" for r in rows):
        raise ValueError("qualification cohort is incomplete")
    results = [
        {
            "id": row["id"],
            "status": row["status"],
            "answer": row["answer"],
            "expected": expected[row["id"]],
            "passed": row["status"] == "completed" and row["answer"] == expected[row["id"]],
        }
        for row in rows
    ]
    if c.sha(out / "decision-freeze.json") != frozen:
        raise ValueError("qualification freeze changed while reporting")
    return {
        "experiment_id": c.read(out / "run.json")["experiment_id"],
        "freeze_sha256": frozen,
        "items": len(results),
        "passed": sum(r["passed"] for r in results),
        "gate_passed": all(r["passed"] for r in results),
        "outcomes": dict(
            Counter(r["answer"] if r["status"] == "completed" else r["status"] for r in rows)
        ),
        "qualification": "Synthetic blind contract controls only. Fixture replay is not fresh model quality or corpus TP/TN evidence. Do not export the full cohort after a failed gate.",
        "rows": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", required=True, choices=["prepare", "report"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        result = prepare(args.out, args.archive) if args.action == "prepare" else report(args.out)
        if args.report:
            c.write(args.report, result)
        print(__import__("json").dumps(result))
        return int(args.action == "report" and not result["gate_passed"])
    except (ValueError, OSError, KeyError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
