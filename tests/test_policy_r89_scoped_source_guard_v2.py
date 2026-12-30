import pytest

from bench.policy_disagreement import r89_scoped_author as author
from bench.policy_disagreement import r89_scoped_source_guard as old
from bench.policy_disagreement import r89_scoped_source_guard_v2 as guard
from bench.policy_disagreement.study import read, stable, write
from bench.policy_disagreement.witness import cedar_domain

ACORN = (
    "Members may read unrestricted documents. Approval clears the restriction on that reading grant only "
    "for nonowners. Owners may read either category of document through a separate grant. A nonmember "
    "nonowner may edit a restricted document only with approval. Suspension denies every request, "
    "regardless of which grant applies."
)
BANK = (
    "Owners may edit unrestricted documents. Approval clears this editing restriction for a member-owner only. "
    "Members may edit unrestricted documents with approval under an independent grant. A nonmember may read a "
    "restricted document only when approval is absent, regardless of ownership. Every grant is overridden on a "
    "restricted request when the requester is suspended."
)


def condition(action, terms, sentence):
    return {"action": action, "terms": terms, "sentence_ids": [sentence]}


def route(key, action, terms, sentence):
    return {"key": key, "when": condition(action, terms, sentence)}


def barrier(key, action, terms, sentence, routes=(), clearances=()):
    scope = {"kind": "global", "sentence_ids": [sentence]}
    if routes:
        scope = {"kind": "grants", "grant_keys": list(routes), "sentence_ids": [sentence]}
    return route(key, action, terms, sentence) | {"scope": scope, "clearances": list(clearances)}


def submission(packet, grants, barriers):
    return stable(
        {
            "author": packet["author"],
            "packet_sha256": packet["packet_sha256"],
            "status": "translated",
            "note": "Bound source fixture.",
            "reading": {
                "name": "routes",
                "grants": grants,
                "barriers": barriers,
                "context": {},
                "unresolved": {},
            },
        }
    )


def acorn_fixture(globalized):
    packet = author.packet(ACORN, "fixture")
    member, approval, owner, edit, suspension = packet["source_sentences"]
    grants = [
        route("member_read", "read", {"member": True}, member),
        route("owner_read", "read", {"owner": True}, owner),
        route(
            "edit",
            "edit",
            {"owner": False, "member": False, "restricted": True, "approved": True},
            edit,
        ),
    ]
    barriers = [
        barrier(
            "member_limit",
            "read",
            {"restricted": True},
            member,
            [] if globalized else ["member_read"],
            [condition("read", {"approved": True, "owner": False}, approval)],
        ),
        barrier("suspension", "any", {"suspended": True}, suspension),
    ]
    return packet, submission(packet, grants, barriers)


def bank_fixture(omitted):
    packet = author.packet(BANK, "fixture")
    owner, approval, member, read, ban = packet["source_sentences"]
    read_terms = {"member": False, "approved": False}
    if not omitted:
        read_terms["restricted"] = True
    grants = [
        route("owner_edit", "edit", {"owner": True}, owner),
        route(
            "member_edit", "edit", {"member": True, "restricted": False, "approved": True}, member
        ),
        route("nonmember_read", "read", read_terms, read),
    ]
    barriers = [
        barrier(
            "owner_limit",
            "edit",
            {"restricted": True},
            owner,
            ["owner_edit"],
            [condition("edit", {"approved": True, "member": True}, approval)],
        ),
        barrier("restricted_suspension", "any", {"restricted": True, "suspended": True}, ban),
    ]
    return packet, submission(packet, grants, barriers)


@pytest.mark.parametrize(
    "phrase",
    [
        "Owners may read either category of document through a separate grant.",
        "Owners may read any document.",
        "Owners may read restricted or unrestricted documents.",
    ],
)
def test_either_category_has_no_implicit_document_qualifier(phrase):
    clause = guard.either_category_grant(phrase)
    assert clause.actions == ("read",)
    assert clause.terms == {"owner": True}


def test_new_scope_witnesses_include_either_category_and_respect_global_suspension():
    packet, raw = acorn_fixture(globalized=True)
    baseline, held = old.admit(raw, packet), guard.admit(raw, packet)
    assert baseline["status"] == "accepted" and held["status"] == "flagged"
    assert held["unchecked"]["formula"] == baseline["formula"]
    (finding,) = held["findings"]
    assert (finding["code"], finding["grant"], finding["profile_indices"]) == (
        "local_document_barrier_applied_globally",
        "owner_read",
        [24, 25, 56, 57],
    )
    assert finding["witness"]["suspended"] is False
    packet, raw = acorn_fixture(globalized=False)
    assert guard.admit(raw, packet)["status"] == "accepted"


def test_overriding_prohibition_does_not_waive_an_independent_read_qualifier():
    packet, raw = bank_fixture(omitted=True)
    baseline, held = old.admit(raw, packet), guard.admit(raw, packet)
    prohibition = list(packet["source_sentences"])[-1]
    assert baseline["status"] == "accepted" and held["status"] == "flagged"
    report = held["scoped_source_guard_v2"]
    assert report["overriding_prohibitions"][prohibition] == {"restricted": True, "suspended": True}
    assert prohibition not in {item["sentence"] for item in report["possible_waivers"]}
    (finding,) = held["findings"]
    assert (finding["code"], finding["grant"], finding["profile_indices"]) == (
        "grant_bypasses_document_qualifier",
        "nonmember_read",
        [0, 4, 16, 20],
    )
    packet, raw = bank_fixture(omitted=False)
    assert guard.admit(raw, packet)["status"] == "accepted"


def test_source_prohibition_masks_counterfactual_witnesses_even_if_omitted_from_submission():
    domain = cedar_domain()
    findings = [{"profile_indices": [24, 28], "witness": domain.rows[24]}]
    assert list(guard.surviving_scope_findings(findings, {"ban": {"suspended": True}}, domain)) == [
        {"profile_indices": [24], "witness": domain.rows[24]}
    ]
    assert (
        list(guard.surviving_scope_findings(findings, {"ban": {"restricted": True}}, domain)) == []
    )


def test_unresolved_exception_wording_still_requires_conservative_deferral():
    text = "Every grant is overridden on a restricted request when the requester is suspended, unless approval is present."
    assert guard.global_prohibition(text) is None
    assert guard.global_prohibition("Approval overrides the editing restriction.") is None
    assert (
        guard.either_category_grant(
            "Owners may read restricted or unrestricted documents after approval or when active."
        )
        is None
    )


def test_cli_preserves_the_original_bound_reply(tmp_path, monkeypatch):
    packet, raw = bank_fixture(omitted=True)
    packet_path, reply, output = (tmp_path / name for name in ("packet", "reply", "receipt"))
    write(packet_path, packet)
    reply.write_bytes(raw)
    monkeypatch.setattr("sys.argv", ["guard-v2", *map(str, (packet_path, reply, output))])
    guard.main()
    assert read(output)["status"] == "flagged"
