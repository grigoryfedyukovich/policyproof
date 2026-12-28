from uuid import NAMESPACE_DNS, uuid5

import pytest

from bench.policy_disagreement import r7_transfer as transfer
from bench.policy_disagreement import r7_transfer_score as evaluation
from bench.policy_disagreement.authoring import Contract
from bench.policy_disagreement.study import digest, read, stable, write


def deliver(root, phase, reply):
    for job in transfer.registered(root, phase)["jobs"]:
        folder = root / phase / "jobs" / job["job_id"]
        body = reply(job)
        if body is None:
            write(folder / "terminal.json", {"status": "timeout", "usage": {}})
            continue
        raw = stable(body | {key: job[key] for key in ("author", "packet_sha256")})
        (folder / "first-message.bin").write_bytes(raw)
        write(
            folder / "terminal.json",
            {
                "status": "captured",
                "response_sha256": digest(raw),
                "observed": {
                    "model": transfer.SETTINGS["model"],
                    "effort": transfer.SETTINGS["effort"],
                },
                "sessions": [str(uuid5(NAMESPACE_DNS, job["author"]))],
                "usage": {"input_tokens": 100, "output_tokens": 25, "cached_input_tokens": 12},
            },
        )
    transfer.seal(root, phase)


def translated(step):
    return {
        "status": "translated",
        "program": {
            "target": "allow",
            "steps": [step],
            "citations": [
                {
                    "clause_id": "source:p0001",
                    "excerpt": "Deny a request without a grant.",
                }
            ],
        },
    }


def test_transfer_replays_shared_proposals_and_preserves_all_slot_outcomes(tmp_path):
    root = tmp_path / "study"
    transfer.freeze(root)
    # Deliberately make the held-out values inaccessible until the review lock is fixed.
    hidden = root / "hidden-reference.json"
    custody = hidden.with_name("operator-only.json")
    hidden.rename(custody)
    deliver(
        root,
        "author",
        lambda job: (
            translated({"op": "ref", "field": "unknown"}) if job["task"] == "atlas-vault" else None
        ),
    )
    transfer.prepare_correction(root)
    deliver(root, "correction", lambda _: translated({"op": "const", "value": True}))
    transfer.prepare_review(root)
    registration = transfer.registered(root, "review")
    assert len(registration["jobs"]) == 2 and len(registration["blocked"]) == 14
    uniform, solver = [
        read(root / "review" / "jobs" / job["job_id"] / "packet.json")
        for job in registration["jobs"]
    ]
    assert uniform["candidates"] == solver["candidates"]
    assert uniform["source_clauses"] == solver["source_clauses"]
    assert uniform["instructions"] == solver["instructions"]
    assert "guard" not in solver and "reserved" not in solver
    deliver(
        root,
        "review",
        lambda job: (
            {
                "choice": "A",
                "reason": "Test only.",
                "citation": {
                    "clause_id": "source:p0002",
                    "excerpt": "A restricted document also requires member status for reading.",
                },
            }
            if job["arm"] == "solver"
            else None
        ),
    )
    evaluation.lock(root)
    first = transfer.sealed(root, "author")["author.atlas-vault"]
    final = transfer.sealed(root, "correction")["author.atlas-vault"]
    assert first["status"] == "invalid"
    assert final["status"] == "accepted"
    assert (
        evaluation.locked(root)["uniform.atlas-vault"]["scope_limited"]["action"] == "kept_timeout"
    )
    assert (
        read(root / "proposals.json")["solver.atlas-vault"]["automatic"]["scope"]["rule"]
        == "role_requirement"
    )
    transfer.prepare_cases(root)
    deliver(
        root,
        "case",
        lambda job: (
            (
                {"status": "mapped", "facts": {}}
                if job["arm"] == "map"
                else {"verdict": "open", "reason": "Test only."}
            )
            if job["task"] == "atlas-vault-01"
            else None
        ),
    )
    custody.rename(hidden)
    outcome = evaluation.score(root)
    assert outcome["planned_slots"] == 128
    assert outcome["unique_native_sessions"] == 5
    assert outcome["cost"]["total"]["issued_slots"] == 107
    assert outcome["cost"]["total"]["blocked_slots"] == 21
    assert outcome["cost"]["total"]["unmetered_slots"] == 102
    assert outcome["cost"]["total"]["output_tokens"] == 125
    assert outcome["coverage"]["first"] == 0 and outcome["coverage"]["author"] == 1
    assert outcome["fixed_totals"]["reviewed"]["correct"] == 384
    assert outcome["narrative_totals"]["direct"]["answers"] == {"open": 1, "unanswered": 47}
    hidden.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="frozen input differs"):
        evaluation.score(root)


def test_structured_program_rejects_exponential_expansion_with_a_retained_diagnostic():
    source = "Deny a request without a grant."
    assert isinstance(transfer.contract(source), Contract)
    body = translated({"op": "const", "value": True}) | {
        "author": "fixture",
        "packet_sha256": "f" * 64,
    }
    body["program"]["steps"].extend({"op": "and", "inputs": [i, i]} for i in range(12))
    response = stable(body)
    admitted = transfer.decode_author(response, body, source)
    assert admitted["status"] == "invalid"
    assert "expanded decision size limit" in admitted["error"]
    assert admitted["original"]["sha256"] == digest(response)
