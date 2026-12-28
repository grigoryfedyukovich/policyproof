from hashlib import sha256

import pytest
from app.compiler.evaluator import evaluate
from app.dsl.ast import BOOL, INT, PolicyModule, SymbolDecl

from bench.policy_disagreement.authoring import Contract, correction_packet
from bench.policy_disagreement.structured import admit, admit_correction, make_packet
from bench.policy_disagreement.study import stable

CONTRACT = Contract(
    "structured",
    {"source": "Approve the request only when the condition applies."},
    (
        SymbolDecl(symbol_id="condition", name="condition", description="Condition", sort=BOOL),
        SymbolDecl(symbol_id="year", name="year", description="Calendar year", sort=INT),
    ),
    "allow",
    "Permission",
)
AUTHOR = "isolated-structured-test"


def encode(packet, steps):
    return stable(
        {
            "author": AUTHOR,
            "packet_sha256": sha256(stable(packet)).hexdigest(),
            "status": "translated",
            "program": {
                "target": "allow",
                "steps": steps,
                "citations": [{"clause_id": "source:p0001", "excerpt": "Approve the request"}],
            },
        }
    )


def test_program_builds_branch_from_acyclic_typed_fragments_and_resolves_source():
    packet = make_packet(CONTRACT)
    body = encode(
        packet,
        [
            {"op": "ref", "field": "condition"},
            {"op": "const", "value": True},
            {"op": "const", "value": False},
            {"op": "branch", "inputs": [0, 1, 2]},
        ],
    )
    row = admit(CONTRACT, body, sha256(stable(packet)).hexdigest(), AUTHOR)
    assert row["status"] == "accepted"
    rule = PolicyModule.model_validate(row["module"]).rules[0]
    assert evaluate(rule.assertion.right, {"condition": True})
    assert not evaluate(rule.assertion.right, {"condition": False})
    assert rule.provenance[0].start == 0


def test_compiler_diagnostic_for_bad_operand_and_one_correction_are_preserved():
    packet = make_packet(CONTRACT)
    first = admit(
        CONTRACT,
        encode(
            packet,
            [
                {"op": "ref", "field": "year"},
                {"op": "not", "inputs": [0]},
            ],
        ),
        sha256(stable(packet)).hexdigest(),
        AUTHOR,
    )
    assert first["status"] == "invalid"
    assert "steps[1] not" in first["error"]
    next_packet = correction_packet(packet, first)
    latest = admit_correction(
        CONTRACT,
        first,
        next_packet,
        encode(next_packet, [{"op": "ref", "field": "condition"}]),
        sha256(stable(next_packet)).hexdigest(),
        AUTHOR,
    )
    assert latest["final_status"] == "accepted"
    assert latest["original"] == first["original"]
    with pytest.raises(ValueError, match="one correction"):
        correction_packet(packet, latest)


@pytest.mark.parametrize(
    "steps",
    [
        [{"op": "not", "inputs": [0]}],
        [{"op": "const", "value": "true"}],
        [{"op": "const", "value": False}, {"op": "ref", "field": "condition"}],
    ],
)
def test_rejects_non_structural_coercions_cycles_and_unused_steps(steps):
    packet = make_packet(CONTRACT)
    assert (
        admit(CONTRACT, encode(packet, steps), sha256(stable(packet)).hexdigest(), AUTHOR)["status"]
        == "invalid"
    )
