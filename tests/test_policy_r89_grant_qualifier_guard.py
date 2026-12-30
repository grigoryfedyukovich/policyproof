from copy import deepcopy

from bench.policy_disagreement import r89_grant_qualifier_guard as guard
from bench.policy_disagreement import r89_scoped_author as author
from bench.policy_disagreement.study import read, stable, write

ZIRCON = (
    "Active members who are nonowners may read unrestricted documents, and approval removes "
    "only this reading restriction. Suspended member-owners may edit restricted documents "
    "under a separate grant when approval is absent. An active nonmember owner may edit an "
    "unrestricted document with or without approval."
)


def condition(action, terms, sentence):
    return {"action": action, "terms": terms, "sentence_ids": [sentence]}


def grant(key, action, terms, sentence):
    return {"key": key, "when": condition(action, terms, sentence)}


def block(key, action, terms, targets, sentence, clearances=()):
    scope = {"kind": "global", "sentence_ids": [sentence]}
    if targets:
        scope = {"kind": "grants", "grant_keys": list(targets), "sentence_ids": [sentence]}
    return {
        "key": key,
        "when": condition(action, terms, sentence),
        "scope": scope,
        "clearances": list(clearances),
    }


def submission(issued, grants, barriers=(), context=None):
    return stable(
        {
            "status": "translated",
            "author": issued["author"],
            "packet_sha256": issued["packet_sha256"],
            "note": "Source fixture.",
            "reading": {
                "name": "author fixture",
                "grants": grants,
                "barriers": list(barriers),
                "context": {} if context is None else context,
                "unresolved": {},
            },
        }
    )


def zircon_fixture():
    issued = author.packet(ZIRCON, "fixture")
    reading, suspended, owner = issued["source_sentences"]
    grants = [
        grant("member_read", "read", {"member": True, "owner": False, "suspended": False}, reading),
        grant(
            "suspended_edit",
            "edit",
            {
                "member": True,
                "owner": True,
                "suspended": True,
                "restricted": True,
                "approved": False,
            },
            suspended,
        ),
        grant("owner_edit", "edit", {"member": False, "owner": True, "suspended": False}, owner),
    ]
    barriers = [
        block(
            "member_read_restriction",
            "read",
            {"restricted": True},
            ["member_read"],
            reading,
            [condition("read", {"approved": True}, reading)],
        )
    ]
    return issued, grants, barriers


def test_flags_the_independent_edit_even_if_the_author_assigns_the_read_clearance_to_it():
    issued, grants, barriers = zircon_fixture()
    reading, _, owner = issued["source_sentences"]
    # The author's claimed assignment of the read condition to an editing grant
    # cannot change what the source actually says about the independent edit.
    barriers[0]["scope"]["grant_keys"].append("owner_edit")
    raw = submission(issued, grants, barriers)
    original = author.admit(raw, issued)
    result = guard.admit(raw, issued)
    assert original["status"] == "accepted" and result["status"] == "flagged"
    assert result["unchecked"]["formula"] == original["formula"] and "formula" not in result
    (finding,) = result["findings"]
    assert finding == {
        "code": "grant_bypasses_document_qualifier",
        "grant": "owner_edit",
        "sentence": owner,
        "action": "edit",
        "required": {"restricted": False},
        "profile_indices": [26, 27],
        "witness": {
            "member": False,
            "owner": True,
            "restricted": True,
            "suspended": False,
            "edit": True,
            "approved": False,
        },
    }
    assert reading not in result["qualifier_guard"]["enforced"]


def test_factoring_the_qualifier_into_an_effective_barrier_preserves_admission():
    issued, grants, barriers = zircon_fixture()
    owner = list(issued["source_sentences"])[-1]
    barriers.append(
        block("owner_edit_restriction", "edit", {"restricted": True}, ["owner_edit"], owner)
    )
    result = guard.admit(submission(issued, grants, barriers), issued)
    assert result["status"] == "accepted"
    assert result["qualifier_guard"]["checked_routes"] == ["owner_edit"]


def test_independent_allow_on_the_same_profile_does_not_implicate_the_blocked_grant():
    source = "Members may read unrestricted documents. Owners may read any document."
    issued = author.packet(source, "fixture")
    member, owner = issued["source_sentences"]
    grants = [
        grant("member", "read", {"member": True}, member),
        grant("owner", "read", {"owner": True}, owner),
    ]
    barred = block("member_only", "read", {"restricted": True}, ["member"], member)
    result = guard.admit(submission(issued, grants, [barred]), issued)
    assert result["status"] == "accepted"
    assert result["qualifier_guard"]["checked_routes"] == ["member"]
    assert result["qualifier_guard"]["findings"] == []


def test_inline_clearance_stays_with_its_named_grant_even_on_the_same_action():
    source = (
        "Members may read unrestricted documents, and approval clears this reading restriction. "
        "Owners may read unrestricted documents."
    )
    issued = author.packet(source, "fixture")
    member, owner = issued["source_sentences"]
    grants = [
        grant("member", "read", {"member": True}, member),
        grant("owner", "read", {"owner": True}, owner),
    ]
    barrier = block(
        "member_only",
        "read",
        {"restricted": True},
        ["member"],
        member,
        [condition("read", {"approved": True}, member)],
    )
    result = guard.admit(submission(issued, grants, [barrier]), issued)
    assert result["qualifier_guard"]["deferred"] == {member: {"read": [member]}}
    assert [row["grant"] for row in result["findings"]] == ["owner"]
    assert result["status"] == "flagged"


def test_adjacent_clearance_for_reads_preserves_edit_qualifier_on_a_shared_grant():
    source = "Members may read or edit unrestricted documents. Approval clears this restriction for reads."
    issued = author.packet(source, "fixture")
    member, clearance = issued["source_sentences"]
    shared = grant("member", "any", {"member": True}, member)
    read_barrier = block(
        "read",
        "read",
        {"restricted": True},
        ["member"],
        member,
        [condition("read", {"approved": True}, clearance)],
    )
    result = guard.admit(submission(issued, [shared], [read_barrier]), issued)
    assert result["qualifier_guard"]["deferred"] == {member: {"read": [clearance]}}
    assert [item["action"] for item in result["findings"]] == ["edit"]
    edit_barrier = block("edit", "edit", {"restricted": True}, ["member"], member)
    assert (
        guard.admit(submission(issued, [shared], [read_barrier, edit_barrier]), issued)["status"]
        == "accepted"
    )


def test_ambiguous_exception_scope_is_deferred_and_old_findings_remain():
    source = "Members may read unrestricted documents. An exception may apply after approval."
    issued = author.packet(source, "fixture")
    member, exception = issued["source_sentences"]
    grants = [grant("member", "read", {"member": True}, member)]
    raw = submission(
        issued,
        grants,
        context={exception: {"rule_keys": ["member"], "reason": "Possible exception."}},
    )
    result = guard.admit(raw, issued)
    assert result["qualifier_guard"]["deferred"] == {member: {"read": [exception]}}
    assert result["qualifier_guard"]["checked_routes"] == []

    issued, grants, barriers = zircon_fixture()
    grants = deepcopy(grants)
    grants[0]["when"]["terms"]["restricted"] = False
    result = guard.admit(submission(issued, grants, barriers), issued)
    assert [item["code"] for item in result["findings"]] == [
        "clearance_has_no_eligible_grant",
        "grant_bypasses_document_qualifier",
    ]


def test_cli_and_abstention_preserve_the_bound_original_reply(tmp_path, monkeypatch):
    issued, grants, barriers = zircon_fixture()
    packet_path, reply_path, result_path = (
        tmp_path / name for name in ("packet", "reply", "result")
    )
    write(packet_path, issued)
    reply_path.write_bytes(submission(issued, grants, barriers))
    monkeypatch.setattr(
        "sys.argv", ["qualifier-guard", *map(str, (packet_path, reply_path, result_path))]
    )
    guard.main()
    assert read(result_path)["status"] == "flagged"

    raw = stable(
        {
            "status": "abstain",
            "author": issued["author"],
            "packet_sha256": issued["packet_sha256"],
            "note": "Uncertain.",
        }
    )
    result = guard.admit(raw, issued)
    assert result["status"] == "abstain" and result["qualifier_guard"]["status"] == "no_candidate"
