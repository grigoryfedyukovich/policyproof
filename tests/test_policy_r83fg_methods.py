import pytest

from bench.policy_disagreement import r83f_expansion as synthesis
from bench.policy_disagreement import r83g_mapping as mapping
from bench.policy_disagreement.study import stable


def test_author_independence_and_excerpts():
    source = "A member may read. Deny by default."
    ordinary = synthesis.author_packet(source, "ordinary-1")
    assert ordinary == synthesis.author_packet(source, "ordinary-2")
    assert (
        ordinary["source_sentences"]
        == synthesis.author_packet(source, "attachment")["source_sentences"]
    )
    assert (
        ordinary["instructions"]
        != synthesis.author_packet(source, "interpretation")["instructions"]
    )
    assert "packet_sha256" not in ordinary["instructions"]
    entry = {
        "status": "interpreted",
        "source_excerpt": "A member may read.",
        "readings": [
            {
                "reason": "Explicit grant.",
                "rules": [
                    {"effect": "permit", "when": {"action": "read", "groups": [{"member": True}]}}
                ],
            }
        ],
    }
    focus = ordinary["focus"][0]
    accepted = synthesis.author_decode(stable({"sentences": {focus: entry}}), ordinary)
    assert accepted["choices"][focus]["excerpt"] == source.split(" Deny")[0]
    rejected = synthesis.author_decode(
        stable({"sentences": {focus: entry | {"source_excerpt": "Owners may read"}}}),
        ordinary,
    )
    assert rejected["status"] == "unsupported"


def test_mapping_partial_facts_require_literal_support():
    scenario = "Rae is not a member. The requested action is unspecified."
    issued = mapping.packet(scenario)
    reply = {
        "status": "mapped",
        "facts": {"member": False},
        "support": {"member": "Rae is not a member"},
    }
    accepted = mapping.decode(stable(reply), issued)
    assert accepted["facts"] == {"member": False}
    assert accepted["support_spans"]["member"]["start"] == 0
    with pytest.raises(ValueError, match="exact unique excerpt"):
        mapping.decode(stable(reply | {"support": {"member": "Rae has no membership"}}), issued)
    with pytest.raises(ValueError, match="typed fact"):
        mapping.decode(stable(reply | {"facts": {"member": 0}}), issued)
