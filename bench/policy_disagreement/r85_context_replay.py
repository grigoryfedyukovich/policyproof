"""Resolve acyclic source-context links and replay affected frozen replies."""

from __future__ import annotations

import argparse
from collections import Counter
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from . import r83fg_native as batches
from . import r84_panel as panel
from . import r85_composed as contract
from . import r85_composition_trial as trial
from . import r85_qualification as whole
from .authoring import parse_json, recover_json
from .mutations import expr_data
from .study import file_hash, read, write
from .witness import cedar_domain

DIRECT_LINK_ERROR = "context must link directly to executable sentences"


def resolve_links(meanings):
    declarations = {
        key: row.linked_sentences if isinstance(row, contract.Context) else ()
        for key, row in meanings.items()
    }
    if any(target not in declarations for targets in declarations.values() for target in targets):
        raise ValueError("context links must name submitted source sentences")
    leaves = {}
    try:
        for key in TopologicalSorter(declarations).static_order():
            targets = declarations[key]
            leaves[key] = (
                tuple(dict.fromkeys(leaf for target in targets for leaf in leaves[target]))
                if targets
                else (key,)
            )
    except CycleError as error:
        raise ValueError("source context links must be acyclic") from error
    return leaves


def admit(raw, issued):
    try:
        return contract.admit(raw, issued)
    except ValueError as error:
        if DIRECT_LINK_ERROR not in str(error):
            raise
    # Admission reached composition, so the original binder and typed schema passed.
    reply = contract.Reply.model_validate(parse_json(recover_json(raw)[0]))
    links = resolve_links(reply.meanings)
    meanings = {
        key: item.model_copy(update={"linked_sentences": links[key]})
        if isinstance(item, contract.Context)
        else item
        for key, item in reply.meanings.items()
    }
    expression, provenance = contract.compose_meanings(issued["source"], meanings)
    for item in provenance["context"]:
        original = reply.meanings[item["sentence"]]
        item["executable_links"] = item["links"]
        item["links"] = list(original.linked_sentences)
    return {
        "status": "accepted",
        "formula": expr_data(expression),
        "provenance": provenance,
    }


def replay(root, scored_path, output):
    manifest, jobs = batches.verified(root)
    records = batches.sealed(root, contract.admit)
    old = read(scored_path)
    if (
        old["seal_sha256"] != file_hash(root / trial.PHASE / "sealed.json")
        or old["freeze_sha256"] != file_hash(root / "freeze.json")
        or manifest["score_inputs"] != batches.fingerprint(manifest["score_inputs"])
    ):
        raise ValueError("registered cohort or scoring inputs changed")
    archive = Path(manifest["archive"])
    _, _, refs, _ = panel.read_panel(archive / "panel", narratives=True, labels=True)
    narratives = read(archive / "transport-sensitivity.json")["families"]
    baseline = read(Path(manifest["baseline"]) / "score.json")["cases"]
    cohort = read(root / "cohort.json")
    domain = cedar_domain()
    changed = {}
    cases = dict(old["cases"])
    for job in jobs:
        key = job["task"]
        old_row = records[key]
        if old_row["status"] != "invalid" or DIRECT_LINK_ERROR not in old_row.get("error", ""):
            continue
        folder = root / trial.PHASE / "jobs" / job["job_id"]
        raw_path = folder / "first-message.bin"
        try:
            revised = admit(raw_path.read_bytes(), read(folder / "packet.json"))
        except ValueError as error:
            changed[key] = {"status": "invalid", "error": str(error)}
            continue
        origin = cohort[key]["origin"]
        reference = whole.scoring_reference(refs, cohort[key], key, domain)
        archived = narratives[key]["narratives"] if origin == "r8.4" else {}
        cases[key] = trial.evaluate_family(
            cohort[key]["source"], revised, reference, baseline[key], archived, domain
        ) | {"origin": origin}
        changed[key] = {
            "status": revised["status"],
            "raw_sha256": file_hash(raw_path),
            "source_links": revised["provenance"]["context"],
        }
    write(
        output,
        {
            "registered_score_sha256": file_hash(scored_path),
            "registered_seal_sha256": old["seal_sha256"],
            "changed": changed,
            "cases": cases,
            "status_counts": dict(Counter(row["status"] for row in cases.values())),
            "exact": sum(row["exact"] for row in cases.values()),
            "narratives": trial.summarize(cases),
            "new_benchmark_calls": 0,
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("score", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    replay(args.study, args.score, args.output)


if __name__ == "__main__":
    main()
