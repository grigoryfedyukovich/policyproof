"""Replay rejected R7.7 responses with bounded, independently auditable edits."""

from __future__ import annotations

import argparse
from collections import Counter
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from app.dsl.ast import Expr
from z3 import Z3Exception

from . import r7_transfer as archive
from .authoring import input_evidence, parse_json, recover_json
from .fresh_score import decisions, expected_answer
from .r7_replay import mapped_verdict
from .r7_transfer_score import apply_treatments, changed_indices, freeze_proposals
from .r7_transfer_score import score as archived_score
from .structured import FragmentReply, Program, construct
from .study import file_hash, read, stable, write
from .witness import cedar_domain


def graph(program):
    return {index: step.inputs for index, step in enumerate(program.steps)}


def order_program(program):
    """Remap existing zero-based references without changing any dependency."""
    edges = graph(program)
    root = len(edges) - 1
    if any(child not in edges for children in edges.values() for child in children):
        raise ValueError("dependency refers to a nonexistent step")
    sorter = TopologicalSorter(edges)
    try:
        sorter.prepare()
    except CycleError as error:
        raise ValueError(f"dependency cycle: {error.args[1]}") from error
    if any(root in edges[index] for index in edges if index != root):
        raise ValueError("a non-output step depends on the registered output step")
    order = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        order.extend(index for index in ready if index != root)
        sorter.done(*ready)
    order.append(root)
    new_index = {old: new for new, old in enumerate(order)}
    steps = tuple(
        program.steps[old].model_copy(
            update={"inputs": tuple(new_index[child] for child in edges[old])}
        )
        for old in order
    )
    return program.model_copy(update={"steps": steps}), order


def inspect_program(program):
    edges = graph(program)
    reached, pending = set(), [len(edges) - 1]
    while pending:
        step = pending.pop()
        if step in edges and step not in reached:
            reached.add(step)
            pending.extend(edges[step])
    orphaned = set(edges) - reached
    shadowed = {child for step in orphaned for child in edges[step]}
    return {
        "self_references": [index for index, children in edges.items() if index in children],
        "forward_references": [
            [index, child]
            for index, children in edges.items()
            for child in children
            if index < child
        ],
        "disconnected": [
            {"index": index, **program.steps[index].model_dump(mode="json", exclude_defaults=True)}
            for index in sorted(orphaned)
        ],
        "disconnected_roots": sorted(orphaned - shadowed),
        "possible_boolean_attachments": [
            {
                "index": index,
                "op": program.steps[index].op,
                "inputs": list(edges[index]),
            }
            for index in sorted(reached)
            if orphaned and program.steps[index].op in ("and", "or", "branch")
        ],
        "citations": [citation.model_dump(mode="json") for citation in program.citations],
    }


def program_formula(program, source, author):
    archive.bound_program(program)
    return archive.expression(
        construct(
            archive.contract(source),
            program,
            author,
        ).model_dump(mode="json")
    )


def review_record(raw, job, issued, source, offer):
    payload = parse_json(recover_json(raw)[0])
    if any(payload.get(key) != job[key] for key in ("author", "packet_sha256")):
        raise ValueError("archived review binds to a different packet")
    if payload.get("choice") != "repair":
        raise ValueError("expected an archived replacement attempt")
    target = payload["program"]["target"]
    moved = target == issued["target"] and target != archive.contract(source).output
    if moved:
        payload["program"]["target"] = archive.contract(source).output
    record = {"raw": input_evidence(raw), "submitted_target": target, "target_normalized": moved}
    try:
        formula = program_formula(Program.model_validate(payload["program"]), source, job["author"])
        record.update(program_status="executable", formula_for_diagnosis=formula)
    except (ValueError, ArithmeticError, RecursionError, Z3Exception) as error:
        record.update(program_status="invalid", program_error=str(error))
    try:
        record["admission"] = archive.decode_review(stable(payload), job, source, offer)
    except (ValueError, ArithmeticError, RecursionError, Z3Exception) as error:
        record["admission"] = {"status": "invalid", "error": str(error)}
    return record


def author_record(raw, job, source):
    payload = FragmentReply.model_validate(parse_json(recover_json(raw)[0]))
    if (payload.author, payload.packet_sha256) != (job["author"], job["packet_sha256"]):
        raise ValueError("archived author binds to a different packet")
    program = payload.program
    if program is None:
        raise ValueError("expected an archived author program")
    record = {"raw": input_evidence(raw), "graph": inspect_program(program)}
    try:
        reordered, order = order_program(program)
        record["order"] = order
        record.update(
            status="executable", formula=program_formula(reordered, source, job["author"])
        )
    except (ValueError, ArithmeticError, RecursionError, Z3Exception) as error:
        record.update(status="unresolved", error=str(error))
    return record


def diagnosis(parent):
    archive.verified(parent)
    phases = ("author", "correction", "review")
    sources, offers = read(parent / "sources.json"), read(parent / "offers.json")
    sealed = {phase: archive.sealed(parent, phase) for phase in phases}
    missing = {
        key
        for key, row in sealed["author"].items()
        if row["status"] == "invalid" and sealed["correction"][key]["status"] == "invalid"
    }
    authors = {key: {} for key in sorted(missing)}
    reviews = {}
    for phase in phases:
        stage = parent / phase
        for job in archive.registered(parent, phase)["jobs"]:
            key = f"{job['arm']}.{job['task']}"
            source = sources[job["task"]]["source"]
            folder = stage / "jobs" / job["job_id"]
            if phase == "review" and sealed[phase][key]["status"] == "invalid":
                reviews[key] = review_record(
                    (folder / "first-message.bin").read_bytes(),
                    job,
                    read(folder / "packet.json"),
                    source,
                    offers[job["task"]],
                )
            elif phase != "review" and key in missing:
                authors[key][phase] = author_record(
                    (folder / "first-message.bin").read_bytes(),
                    job,
                    source,
                )
    return {
        "archive": str(parent.resolve()),
        "archive_freeze_sha256": file_hash(parent / "freeze.json"),
        "archive_lock_sha256": file_hash(parent / "lock-receipt.json"),
        "snapshots": {phase: file_hash(parent / phase / "sealed.json") for phase in phases},
        "authors": authors,
        "reviews": reviews,
    }


def outcome(table, narrative_program, truth, cases, mapped, domain):
    narrative = {}
    for key, case in cases.items():
        answer = expected_answer(truth[i] for i in case["completion_indices"])
        result = mapped_verdict(narrative_program, mapped[f"map.{key}"], domain)
        narrative[key] = {"expected": answer, "result": result}
    return {"fixed": decisions(table, truth, None), "narrative": narrative}


def panel_outcome(baseline, family, trial):
    fixed = {
        metric: baseline["fixed_totals"]["author"][metric]
        - baseline["fixed_by_family"][family]["author"][metric]
        + trial["fixed"][metric]
        for metric in ("correct", "wrong", "unanswered", "exact")
    }
    classes = Counter()
    for key, row in baseline["narratives"].items():
        if key not in trial["narrative"]:
            classes[row["classes"]["author"]] += 1
            continue
        case = trial["narrative"][key]
        label = (
            "unanswered"
            if case["result"] == "unanswered"
            else "correct"
            if case["result"] == case["expected"]
            else "wrong"
        )
        classes[label] += 1
    return {"fixed": fixed, "narrative": dict(classes)}


def evaluate(parent, diagnostic):
    if diagnostic != diagnosis(parent):
        raise ValueError("frozen reconstruction or archived inputs differ")
    archive.verified(parent, deep=True)
    domain = cedar_domain()
    hidden, guards = read(parent / "hidden-reference.json"), read(parent / "guard.json")
    cases, mapping = read(parent / "case-custody.json"), archive.sealed(parent, "case")
    sources, offers = read(parent / "sources.json"), read(parent / "offers.json")
    manual = read(parent / "manual-scopes.json")
    baseline = archived_score(parent)
    results = {"authors": {}, "reviews": {}}
    for kind, names in (("authors", diagnostic["authors"]), ("reviews", diagnostic["reviews"])):
        for key, row in names.items():
            family = key.split(".", 1)[1]
            truth = {int(index): decision for index, decision in hidden[family]["rows"].items()}
            requests = {cid: case for cid, case in cases.items() if case["family"] == family}
            if kind == "authors":
                results[kind][key] = {}
                for phase, item in row.items():
                    trial = outcome(
                        domain.table(Expr.model_validate(item["formula"]))
                        if "formula" in item
                        else None,
                        [item["formula"]] if "formula" in item else [],
                        truth,
                        requests,
                        mapping,
                        domain,
                    )
                    results[kind][key][phase] = trial | {
                        "whole_panel": panel_outcome(baseline, family, trial)
                    }
                continue
            gates = freeze_proposals(sources, offers, {key: row["admission"]}, manual, domain)[key]
            parent_formula = gates["parent"]
            base = domain.table(Expr.model_validate(parent_formula))
            treatments = apply_treatments(gates, parent_formula, guards[family], domain)
            treatments["parent"] = {"formula": parent_formula, "action": "parent"}
            if row["admission"]["status"] == "accepted":
                treatments["raw_normalized"] = {
                    "formula": gates["proposed"],
                    "action": "diagnostic_only",
                }
            elif row["program_status"] == "executable":
                treatments["compiled_only"] = {
                    "formula": row["formula_for_diagnosis"],
                    "action": "inadmissible_counterfactual",
                }
            details = {}
            for method, treatment in treatments.items():
                expression = treatment["formula"]
                table = domain.table(Expr.model_validate(expression))
                details[method] = (
                    outcome(table, [expression], truth, requests, mapping, domain)
                    | changed_indices(truth, base, table)
                    | {key: value for key, value in treatment.items() if key != "formula"}
                )
                details[method]["whole_panel"] = panel_outcome(baseline, family, details[method])
            results[kind][key] = {"scope_proofs": gates, "treatments": details}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    frozen = diagnosis(args.archive)
    inventory = args.output / "diagnosis.json"
    write(inventory, frozen)
    write(args.output / "score.json", evaluate(args.archive, read(inventory)))


if __name__ == "__main__":
    main()
