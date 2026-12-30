import pytest

from bench.policy_disagreement import r89_grant_qualifier_guard as prior
from bench.policy_disagreement import r89_scoped_author as author
from bench.policy_disagreement import r89_scoped_source_guard as guard
from bench.policy_disagreement.study import read, stable, write

GROVE = (
    "An owner may read an unrestricted document even while suspended. Approval removes the restriction "
    "on that reading grant only for active owners. A member nonowner may edit a restricted document "
    "without approval, while active or suspended. Approval disqualifies that edit."
)
BRIAR = (
    "Members may read unrestricted documents, even while suspended. Approval lifts the reading restriction "
    "for active member-owners only. A nonmember owner may read a restricted document only when approval "
    "is absent, even while suspended. An active member-owner may edit an unrestricted document."
)


def condition(action, terms, *ids):
    return {"action": action, "terms": terms, "sentence_ids": list(ids)}


def grant(key, action, terms, *ids):
    return {"key": key, "when": condition(action, terms, *ids)}


def block(key, action, terms, sentence, targets=None, clearances=()):
    scope = {"kind": "global", "sentence_ids": [sentence]}
    if targets is not None:
        scope = {"kind": "grants", "grant_keys": list(targets), "sentence_ids": [sentence]}
    return {
        "key": key,
        "when": condition(action, terms, sentence),
        "scope": scope,
        "clearances": list(clearances),
    }


def connect(keys):
    return {"rule_keys": keys, "reason": "Source-linked fixture."}


def reply(packet, grants, barriers, context=None):
    return stable(
        {
            "status": "translated",
            "author": packet["author"],
            "packet_sha256": packet["packet_sha256"],
            "note": "Source fixture.",
            "reading": {
                "name": "routes",
                "grants": grants,
                "barriers": barriers,
                "context": {} if context is None else context,
                "unresolved": {},
            },
        }
    )


def briar_fixture(suffix=""):
    packet = author.packet(BRIAR + suffix, "fixture")
    member, clearance, independent, edit, *_ = packet["source_sentences"]
    grants = [
        grant("member_read", "read", {"member": True}, member),
        grant(
            "nonmember_restricted_read",
            "read",
            {"owner": True, "member": False, "restricted": True, "approved": False},
            independent,
        ),
        grant(
            "member_owner_edit",
            "edit",
            {"owner": True, "member": True, "suspended": False, "restricted": False},
            edit,
        ),
    ]
    barriers = [
        block(
            "member_read_limit",
            "read",
            {"restricted": True},
            member,
            clearances=[
                condition(
                    "read",
                    {"approved": True, "member": True, "owner": True, "suspended": False},
                    clearance,
                )
            ],
        )
    ]
    return packet, grants, barriers


def test_parse_chained_grant_qualifiers_conservatively():
    clause = guard.parse_grant(
        "A member nonowner may edit a restricted document without approval, while active or suspended."
    )
    assert clause.actions == ("edit",)
    assert clause.terms == {"member": True, "owner": False, "restricted": True, "approved": False}
    clause = guard.parse_grant(
        "An owner may read or edit an unrestricted document with approval and while active."
    )
    assert clause.actions == ("read", "edit")
    assert clause.terms == {
        "owner": True,
        "restricted": False,
        "approved": True,
        "suspended": False,
    }


@pytest.mark.parametrize(
    "suffix",
    [
        "with approval or when the file is restricted",
        "with approval and without approval",
        "without approval, subject to another policy",
    ],
)
def test_parse_rejects_unknown_disjunctions_and_contradictory_qualifiers(suffix):
    assert guard.parse_grant(f"An owner may edit an unrestricted document {suffix}.") is None


def test_chained_document_qualifier_catches_grove_edit_profiles():
    packet = author.packet(GROVE, "fixture")
    reading, clearance, edit, disqualifier = packet["source_sentences"]
    grants = [
        grant("owner_read", "read", {"owner": True}, reading),
        grant(
            "member_edit",
            "edit",
            {"member": True, "owner": False, "approved": False},
            edit,
            disqualifier,
        ),
    ]
    barriers = [
        block(
            "read_limit",
            "read",
            {"restricted": True},
            reading,
            ["owner_read"],
            [condition("read", {"approved": True, "suspended": False}, clearance)],
        )
    ]
    raw = reply(packet, grants, barriers)
    baseline = prior.admit(raw, packet)
    result = guard.admit(raw, packet)
    assert baseline["status"] == "accepted" and result["status"] == "flagged"
    assert result["unchecked"]["formula"] == baseline["formula"]
    (finding,) = result["findings"]
    assert (finding["code"], finding["grant"], finding["profile_indices"]) == (
        "grant_bypasses_document_qualifier",
        "member_edit",
        [34, 38],
    )


def test_global_barrier_that_blocks_independent_read_has_concrete_witnesses():
    packet, grants, barriers = briar_fixture()
    raw = reply(packet, grants, barriers)
    baseline = prior.admit(raw, packet)
    result = guard.admit(raw, packet)
    assert baseline["status"] == "accepted" and result["status"] == "flagged"
    assert result["unchecked"]["formula"] == baseline["formula"]
    (finding,) = result["findings"]
    assert (finding["code"], finding["barrier"], finding["grant"], finding["profile_indices"]) == (
        "local_document_barrier_applied_globally",
        "member_read_limit",
        "nonmember_restricted_read",
        [24, 28],
    )
    barriers[0]["scope"].update({"kind": "grants", "grant_keys": ["member_read"]})
    assert guard.admit(reply(packet, grants, barriers), packet)["status"] == "accepted"


def test_recognized_global_source_prohibition_leaves_scope_to_review():
    packet, grants, barriers = briar_fixture(
        " This restriction applies globally to all reading grants."
    )
    global_sentence = list(packet["source_sentences"])[-1]
    result = guard.admit(
        reply(packet, grants, barriers, {global_sentence: connect(["member_read_limit"])}), packet
    )
    assert result["status"] == "accepted"
    assert result["scoped_source_guard"]["unresolved_document_prohibitions"] == [global_sentence]


def test_second_barrier_can_block_the_independent_read_without_scope_effect():
    packet, grants, barriers = briar_fixture(
        " An independent prohibition blocks the nonmember owner's read."
    )
    separate = list(packet["source_sentences"])[-1]
    # A structurally valid fixture for a second blocking barrier. Removing the
    # spurious global barrier alone leaves the same denied decision.
    barriers.append(block("second_limit", "read", {}, separate, ["nonmember_restricted_read"]))
    result = guard.admit(reply(packet, grants, barriers), packet)
    assert result["status"] == "accepted"
    assert result["scoped_source_guard"]["findings"] == []


def test_main_writes_the_bound_receipt(tmp_path, monkeypatch):
    packet, grants, barriers = briar_fixture()
    paths = tuple(tmp_path / name for name in ("packet", "reply", "output"))
    write(paths[0], packet)
    paths[1].write_bytes(reply(packet, grants, barriers))
    monkeypatch.setattr("sys.argv", ["guard", *map(str, paths)])
    guard.main()
    assert read(paths[2])["status"] == "flagged"
