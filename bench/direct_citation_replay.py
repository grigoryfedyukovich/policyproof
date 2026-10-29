#!/usr/bin/env python3
"""Replay only the phase-citation rejection with identical recorded inputs/replies."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]

from app.translation.decision import PublicInput, Situation, fingerprint  # noqa: E402
from app.translation.direct_policy import decide_document, validate_policy, validate_question  # noqa: E402
from app.translation.direct_service import align_citations, scenario_request  # noqa: E402
from direct_measurement import immutable, read, write  # noqa: E402
from refinement_measurement import verify_parent  # noqa: E402


def replay(parent, out):
    state, public_values = verify_parent(parent)
    public = {
        r["id"]: PublicInput.model_validate({k: r[k] for k in PublicInput.model_fields})
        for r in public_values
    }
    original = read(parent / "decision-freeze.json")
    rows = {r["id"]: r for r in original["items"]}
    records = []
    for item, row in list(rows.items()):
        if (
            row.get("stop") != "scenario_validation_failed"
            or row.get("error") != "citation names a phase input that is unavailable"
        ):
            continue
        entry = state["items"][item]
        doc = state["documents"][entry["document"]]
        policy = validate_policy(
            public[item].policy_text, read(parent / "validated" / (doc["policy_task"] + ".json"))
        )
        question = validate_question(
            public[item],
            policy,
            read(parent / "validated" / (entry["question_task"] + ".json")),
            answer_mode=state["answer_mode"],
        )
        expected = scenario_request(public[item], policy, question)
        candidates = [
            (tid, t)
            for tid, t in state["tasks"].items()
            if t["phase"] == "scenario"
            and t["request_sha256"] == expected["request_sha256"]
            and "receipt" in t
        ]
        if not candidates:
            raise ValueError("missing bound scenario receipt")
        envelopes = [read(parent / t["receipt"]) for _, t in candidates]
        if any(e != envelopes[0] for e in envelopes):
            raise ValueError("multiple differing first replies for the same complete request")
        tid, task = candidates[0]
        if read(parent / "requests" / (tid + ".json")) != expected:
            raise ValueError("scenario request/prompt changed")
        aligned, changes = align_citations(
            envelopes[0]["response"], public[item].scenario, default_source="scenario"
        )
        situation = Situation.model_validate(aligned)
        result = decide_document(public[item], policy, question, situation)
        rows[item] = {"id": item, **result}
        records.append(
            {
                "id": item,
                "request_sha256": task["request_sha256"],
                "receipt_sha256": hashlib.sha256(
                    (parent / task["receipt"]).read_bytes()
                ).hexdigest(),
                "old_status": row["status"],
                "new_status": result["status"],
                "answer": result["answer"],
                "citation_alignments": changes,
            }
        )
    out.mkdir(parents=True, exist_ok=False)
    code = fingerprint(
        {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [
                Path(__file__),
                ROOT / "bench/refinement_measurement.py",
                ROOT / "bench/direct_measurement.py",
                *sorted((ROOT / "backend/app").rglob("*.py")),
            ]
        }
    )
    state.update(protocol="direct-citation-replay-v1", code_sha256=code)
    for item, row in rows.items():
        path = f"results/{item}.json"
        immutable(out / path, row)
        state["items"][item].update(status=row["status"], result=path)
    write(out / "public.json", public_values)
    write(out / "state.json", state)
    evidence = {
        "qualification": "Code-only replay, not fresh generation or a semantic-refinement result.",
        "parent_freeze_sha256": hashlib.sha256(
            (parent / "decision-freeze.json").read_bytes()
        ).hexdigest(),
        "changed_inputs_or_replies": 0,
        "model_calls": 0,
        "replays": records,
    }
    immutable(out / "replay-integrity.json", evidence)
    immutable(
        out / "decision-freeze.json",
        {
            "protocol": state["protocol"],
            "code_sha256": code,
            "public_sha256": state["public_sha256"],
            "items": [rows[k] for k in sorted(rows)],
            "attempts_sha256": fingerprint(state["tasks"]),
            "acceptance": state["acceptance"],
            "replay_integrity_sha256": fingerprint(evidence),
        },
    )
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent-run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(replay(args.parent_run, args.out), indent=2))
