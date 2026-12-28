import pytest

from bench.policy_disagreement import r8_review
from bench.policy_disagreement.r8_diagnose import inspect_program, order_program
from bench.policy_disagreement.structured import Program
from bench.policy_disagreement.study import digest, stable

SOURCE = "Members may read."
OFFER = {
    "original": {"op": "ref", "symbol_id": "member"},
    "alternative": {"op": "bool", "bool_value": False},
    "order": ["original", "alternative"],
    "facts": {"member": True},
    "predictions": [True, False],
}
CITATION = {"clause_id": "source:p0001", "excerpt": SOURCE}
REPLACEMENT = {"steps": [{"op": "ref", "field": "member"}], "citations": [CITATION]}


@pytest.mark.parametrize("choice", ("A", "B", "repair", "abstain"))
def test_forward_review_round_trips_without_a_model_supplied_output(choice):
    packet = r8_review.packet(SOURCE, OFFER, "solver")
    job = {"author": "reviewer", "packet_sha256": digest(stable(packet))}
    reply = job | {"choice": choice, "reason": "Source-backed fixture."}
    if choice != "abstain":
        reply["citation"] = CITATION
    if choice == "repair":
        reply["program"] = REPLACEMENT
    assert packet["output"]["id"] == "allow"
    assert "question_text" in packet and "target" not in packet
    result = r8_review.decode(stable(reply), job, SOURCE, OFFER, packet)
    assert result["status"] == ("abstain" if choice == "abstain" else "accepted")
    if choice == "repair":
        assert result["formula"] == OFFER["original"]


@pytest.mark.parametrize(
    ("updates", "match"),
    (
        ({"citation": None}, "citation is required"),
        ({"program": REPLACEMENT | {"target": "wrong"}}, "target"),
        ({"program": REPLACEMENT | {"steps": [{"op": "not", "inputs": [0]}]}}, "earlier steps"),
    ),
)
def test_forward_review_preserves_other_validation(updates, match):
    packet = r8_review.packet(SOURCE, OFFER, "solver")
    job = {"author": "reviewer", "packet_sha256": digest(stable(packet))}
    reply = (
        job
        | {
            "choice": "repair",
            "reason": "Fixture.",
            "citation": CITATION,
            "program": REPLACEMENT,
        }
    ) | updates
    with pytest.raises(ValueError, match=match):
        r8_review.decode(stable(reply), job, SOURCE, OFFER, packet)


def make_program(steps):
    return Program.model_validate({"target": "allow", "steps": steps, "citations": [CITATION]})


def test_reordering_remaps_pure_dependencies_without_deleting_steps():
    program = make_program(
        [
            {"op": "not", "inputs": [1]},
            {"op": "ref", "field": "member"},
            {"op": "const", "value": True},
            {"op": "and", "inputs": [0, 2]},
        ]
    )
    rewritten, permutation = order_program(program)
    assert permutation == [1, 2, 0, 3]
    assert rewritten.steps[2].inputs == (0,)
    assert rewritten.steps[3].inputs == (2, 1)
    assert inspect_program(rewritten)["disconnected"] == []


def test_reordering_neither_cuts_cycles_nor_prunes_disconnected_clauses():
    cyclic = make_program([{"op": "not", "inputs": [0]}])
    with pytest.raises(ValueError, match="dependency cycle"):
        order_program(cyclic)
    detached = make_program([{"op": "ref", "field": "member"}, {"op": "const", "value": True}])
    reordered, _ = order_program(detached)
    assert inspect_program(reordered)["disconnected_roots"] == [0]
