from copy import deepcopy

import pytest

from bench.policy_disagreement import r85_source_checks as checks
from bench.policy_disagreement.study import digest, stable


def rules(action, groups):
    return {"kind": "rules", "grants": [{"action": action, "groups": groups}]}


def reply_for(packet, meanings):
    return {
        "status": "translated",
        "packet_sha256": digest(stable(packet)),
        "author": packet["author"],
        "meanings": dict(zip(packet["focus"], meanings, strict=True)),
    }


def test_bare_and_contextual_requirements_cannot_introduce_grants():
    source = (
        "Editing requires approval. On restricted documents the read grant additionally requires "
        "ownership or the combination of membership and approval."
    )
    packet = checks.packet(source, "writer")
    reply = reply_for(
        packet, [rules("edit", [{"approved": True}]), rules("read", [{"owner": True}])]
    )
    record = checks.admit(stable(reply), packet)
    assert record["status"] == "flagged"
    assert [(x["sentence"], x["code"]) for x in record["findings"]] == [
        (key, "requirement_as_grant") for key in packet["focus"]
    ]
    for issue in record["findings"]:
        assert source[issue["span"]["start"] : issue["span"]["end"]] == issue["text"]


def test_requirement_as_barrier_preserves_grant_and_is_not_flagged():
    packet = checks.packet("A member may edit a document. Editing requires approval.", "writer")
    reply = reply_for(
        packet,
        [
            rules("edit", [{"member": True}]),
            {
                "kind": "rules",
                "restrictions": [
                    {
                        "when": {"action": "edit", "groups": [{}]},
                        "clearances": [{"action": "edit", "groups": [{"approved": True}]}],
                    }
                ],
            },
        ],
    )
    assert checks.admit(stable(reply), packet)["status"] == "accepted"


def test_separate_groups_do_not_meet_joint_qualifiers():
    packet = checks.packet("An active member may read or edit an unrestricted record.", "writer")
    reply = reply_for(
        packet, [rules("any", [{"member": True, "suspended": False}, {"restricted": False}])]
    )
    result = checks.admit(stable(reply), packet)
    assert result["status"] == "flagged"
    assert result["unchecked"]["status"] == "accepted"
    (finding,) = result["findings"]
    assert finding["code"] == "grant_bypasses_necessary_terms"
    assert finding["facts"]["member"] is False
    assert finding["facts"]["restricted"] is False
    assert finding["necessary"]["groups"] == [
        {"member": True, "suspended": False, "restricted": False}
    ]


def test_independent_barriers_can_enforce_a_dropped_grant_qualifier():
    packet = checks.packet(
        "An active member may read or edit an unrestricted record. Suspension blocks access.",
        "writer",
    )
    reply = reply_for(
        packet,
        [
            rules("any", [{"member": True, "restricted": False}]),
            {
                "kind": "rules",
                "restrictions": [{"when": {"action": "any", "groups": [{"suspended": True}]}}],
            },
        ],
    )
    assert checks.admit(stable(reply), packet)["status"] == "accepted"


def test_explicit_alternatives_remain_executable():
    packet = checks.packet("A member or the owner may read an unrestricted record.", "writer")
    reply = reply_for(
        packet,
        [
            rules(
                "read",
                [
                    {"member": True, "restricted": False},
                    {"owner": True, "restricted": False},
                ],
            )
        ],
    )
    assert checks.admit(stable(reply), packet)["status"] == "accepted"


def test_hint_changes_and_wrong_binding_are_rejected():
    packet = checks.packet(
        "An owner may read a restricted record after temporary approval.", "writer"
    )
    changed = deepcopy(packet)
    changed["source_constraints"] = {}
    reply = reply_for(
        changed, [rules("read", [{"owner": True, "restricted": True, "approved": True}])]
    )
    with pytest.raises(ValueError, match="source constraints"):
        checks.admit(stable(reply), changed)
    with pytest.raises(ValueError, match="bind"):
        checks.admit(stable(reply), packet)
