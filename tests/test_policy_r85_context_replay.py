import pytest
from app.dsl.ast import Expr

from bench.policy_disagreement import r85_composed, r85_context_replay
from bench.policy_disagreement.study import digest, stable
from bench.policy_disagreement.witness import cedar_domain


def fixture():
    source = "Two notes describe the grant. The next sentence gives the grant. Members may read."
    packet = r85_composed.packet(source, "fixture")
    start, middle, final = packet["focus"]
    reply = {
        "author": packet["author"],
        "packet_sha256": digest(stable(packet)),
        "status": "translated",
        "meanings": {
            start: {
                "kind": "context",
                "linked_sentences": [middle, final],
                "reason": "Grant context.",
            },
            middle: {"kind": "context", "linked_sentences": [final], "reason": "Grant context."},
            final: {"kind": "rules", "grants": [{"action": "read", "groups": [{"member": True}]}]},
        },
    }
    return packet, reply


def test_chain_preserves_source_links_and_executes_only_the_actual_grant():
    packet, reply = fixture()
    start, middle, final = packet["focus"]
    with pytest.raises(ValueError, match="directly"):
        r85_composed.admit(stable(reply), packet)
    repaired = r85_context_replay.admit(stable(reply), packet)
    links = {row["sentence"]: row for row in repaired["provenance"]["context"]}
    assert links[start]["links"] == [middle, final]
    assert links[start]["executable_links"] == [final]
    domain = cedar_domain()
    formula = Expr.model_validate(repaired["formula"])
    assert list(domain.table(formula)) == [row["member"] and not row["edit"] for row in domain.rows]


@pytest.mark.parametrize(("cycle", "error"), [(True, "acyclic"), (False, "submitted")])
def test_invalid_chains_and_packet_binding_are_still_rejected(cycle, error):
    packet, reply = fixture()
    start, middle, _ = packet["focus"]
    reply["meanings"][middle]["linked_sentences"] = [start if cycle else "unknown"]
    with pytest.raises(ValueError, match=error):
        r85_context_replay.admit(stable(reply), packet)
    with pytest.raises(ValueError, match="bind"):
        r85_context_replay.admit(stable(reply | {"author": "other"}), packet)
