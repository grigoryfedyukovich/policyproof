from copy import deepcopy

from bench.policy_disagreement import r85_source_checks as author
from bench.policy_disagreement import r88_context as context
from bench.policy_disagreement import r88c_trial as trial
from bench.policy_disagreement.study import digest, stable

MEMBER = "An active member may read an unrestricted document."
OWNER = "Any active owner independently qualifies to read either kind of document."
SOURCE = f"{MEMBER} {OWNER}"
BASE = {"member": True, "suspended": False, "restricted": False}
INDEPENDENT = {"owner": True, "suspended": False}


def reply(packet, first_grant):
    return stable(
        {
            "status": "translated",
            "author": packet["author"],
            "packet_sha256": digest(stable(packet)),
            "meanings": {
                key: {"kind": "rules", "grants": [{"action": "read", "groups": groups}]}
                for key, groups in zip(packet["focus"], (first_grant, [INDEPENDENT]), strict=True)
            },
        }
    )


def readings():
    row = {
        "name": "explicit-reads",
        "grants": [
            {
                "key": key,
                "when": {"quote": sentence, "terms": terms | {"edit": False}},
            }
            for key, sentence, terms in (("member", MEMBER, BASE), ("owner", OWNER, INDEPENDENT))
        ],
        "barriers": [],
        "barriers_complete": True,
        "grants_complete": True,
    }
    return {
        key: {"readings": [deepcopy(row)], "note": "The two read grants are independent."}
        for key in ("reviewer-1", "reviewer-2")
    }


def test_scope_release_preserves_the_exact_saved_formula():
    packet = author.packet(SOURCE, "sol")
    result = trial.paired_admission(reply(packet, [BASE, INDEPENDENT]), packet, readings())
    assert result["original"]["status"] == "flagged"
    assert result["revised"]["status"] == "accepted"
    assert result["revised"]["formula"] == result["original"]["unchecked"]["formula"]
    audit = result["source_audit"]
    assert audit["status"] == "explained"
    assert len(audit["challenged_profile_indices"]) == 6
    assert {trace["surviving"] for trace in audit["flagged_profiles"]} == {("owner",)}


def test_approval_or_missing_review_cannot_release_an_unsupported_grant():
    packet = author.packet(SOURCE, "sol")
    raw = reply(packet, [BASE, {"approved": True}])
    result = trial.paired_admission(raw, packet, readings())
    assert result["original"] == result["revised"]
    assert result["source_audit"]["status"] == "conflict"
    assert any(
        row["profile"][context.FIELDS.index("approved")] and not row["required"]
        for row in result["source_audit"]["contradictions"]
    )
    no_review = trial.paired_admission(raw, packet, {})
    assert no_review["original"] == no_review["revised"]
    assert no_review["source_audit"] is None
    malformed = readings()
    malformed["reviewer-2"]["readings"] = [{}]
    invalid = trial.paired_admission(raw, packet, malformed)
    assert invalid["original"] == invalid["revised"]
    assert invalid["source_audit"]["status"] == "invalid_reading"


def test_model_comparison_shares_each_packet_and_retry():
    public = {"one": {"source": SOURCE}}
    scenarios = {"one": {"req": "Lee is an active owner and asks to read a document."}}
    bindings = trial.prompts(public, scenarios)
    assert bindings["author-luna"] == bindings["author-sol"]
    assert bindings["reader-1"] == bindings["reader-2"]
    assert (
        bindings["direct-luna"]
        == bindings["direct-sol"]
        == bindings["direct-retry-luna"]
        == bindings["direct-retry-sol"]
    )
    assert bindings["mapping"] != bindings["mapping-retry"]
