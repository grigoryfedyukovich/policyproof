from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator

from bench.policy_disagreement import r85_source_checks as author
from bench.policy_disagreement import r88_context as context
from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement.study import digest, stable

MEMBER = "An active member may read an unrestricted document."
OWNER = "Any active owner independently qualifies to read either kind of document."
SOURCE = f"{MEMBER} {OWNER}"
MEMBER_TERMS = {"member": True, "suspended": False, "restricted": False}
OWNER_TERMS = {"owner": True, "suspended": False}


def condition(action, terms, *sentences):
    return {"action": action, "terms": dict(terms), "sentence_ids": list(sentences)}


def review(packet, grants, barriers=()):
    return {
        "packet_sha256": packet["packet_sha256"],
        "status": "reviewed",
        "note": "Source-only interpretation.",
        "readings": [
            {
                "name": "review",
                "grants": list(grants),
                "barriers": list(barriers),
                "context": {},
                "unresolved": {},
            }
        ],
    }


def author_reply(packet, alternative):
    return stable(
        {
            "author": packet["author"],
            "packet_sha256": digest(stable(packet)),
            "status": "translated",
            "meanings": {
                key: {"kind": "rules", "grants": [{"action": "read", "groups": groups}]}
                for key, groups in zip(
                    packet["focus"], ([MEMBER_TERMS, alternative], [OWNER_TERMS]), strict=True
                )
            },
        }
    )


def paired_fixture():
    packet = reader.source_packet(SOURCE)
    one, two = packet["source_sentences"]
    reply = review(
        packet,
        [
            {"key": "member", "when": condition("read", MEMBER_TERMS, one)},
            {"key": "owner", "when": condition("read", OWNER_TERMS, two)},
        ],
    )
    return author.packet(SOURCE, "fixture"), packet, reply


def with_barriers():
    packet = reader.source_packet(
        "Members may edit. Owners may read or edit. Restriction blocks the member edit grant. "
        "Approval clears the member editing restriction. Suspension denies access."
    )
    member, owner, restriction, approval, suspension = packet["source_sentences"]
    reply = review(
        packet,
        [
            {"key": "member", "when": condition("edit", {"member": True}, member)},
            {"key": "owner", "when": condition("any", {"owner": True}, owner)},
        ],
        [
            {
                "key": "restricted",
                "when": condition("edit", {"restricted": True}, restriction),
                "scope": {
                    "kind": "grants",
                    "grant_keys": ["member"],
                    "sentence_ids": [restriction],
                },
                "clearances": [condition("edit", {"approved": True}, approval)],
            },
            {
                "key": "suspended",
                "when": condition("any", {"suspended": True}, suspension),
                "scope": {"kind": "global", "sentence_ids": [suspension]},
                "clearances": [],
            },
        ],
    )
    return packet, reply


def test_repeated_sentences_resolve_by_occurrence_and_schema_accepts_the_reply():
    rule = "Owners may read."
    source = f"  {rule} {rule}\n\nDeny by default."
    packet = reader.source_packet(source)
    one, two, default = packet["source_sentences"]
    reply = review(packet, [{"key": "owner", "when": condition("read", {"owner": True}, two)}])
    reply["readings"][0]["context"][one] = {"rule_keys": ["owner"], "reason": "Repeated grant."}
    assert packet["host_handled_notes"] == [default]
    Draft202012Validator.check_schema(packet["response_schema"])
    Draft202012Validator(packet["response_schema"]).validate(reply)
    receipt = reader.decode(stable(reply), packet)
    assert receipt["status"] == "accepted"
    assert receipt["coverage_complete"] == {"review": True}
    spans = receipt["source_spans"]
    assert spans[one]["start"] < spans[two]["start"]
    for key in (one, two):
        row = spans[key]
        assert source[row["start"] : row["end"]] == row["text"] == rule


def test_typed_actions_explicit_scope_and_clearance_hold_on_all_profiles():
    packet, reply = with_barriers()
    inventory, labels = reader.checked_packet(packet)
    _, readings = reader.bind_reply(stable(reply), packet, inventory, labels, "fixture")

    def allows(profile):
        member, owner, restricted, suspended, edit, approved = profile
        return not suspended and (owner or (member and edit and (not restricted or approved)))

    table = {row: allows(row) for row in context.PROFILES}
    audit = context.audit(
        labels, readings, table, tuple(row for row, allow in table.items() if allow)
    )
    assert audit.status == "explained"
    assert any(w.cleared_barriers == ("restricted",) for w in audit.flagged_profiles)
    independent = (True, True, True, False, True, False)
    assert next(w for w in audit.flagged_profiles if w.profile == independent).surviving == (
        "owner",
    )


@pytest.mark.parametrize("missing", ["scope", "clearances"])
def test_barrier_fields_are_required(missing):
    packet, reply = with_barriers()
    del reply["readings"][0]["barriers"][0][missing]
    assert not Draft202012Validator(packet["response_schema"]).is_valid(reply)
    with pytest.raises(ValueError, match="Field required"):
        reader.decode(stable(reply), packet)


def test_scope_rejects_absent_grants_and_unissued_source_sentences():
    packet, reply = with_barriers()
    scope = reply["readings"][0]["barriers"][0]["scope"]
    scope["grant_keys"] = ["absent"]
    with pytest.raises(ValueError, match="invalid local scope"):
        reader.decode(stable(reply), packet)
    scope["grant_keys"] = ["member"]
    scope["sentence_ids"] = ["absent"]
    with pytest.raises(ValueError, match="issued sentence IDs"):
        reader.decode(stable(reply), packet)


def test_coverage_requires_accounting_for_each_normative_sentence():
    _, packet, reply = paired_fixture()
    row = reply["readings"][0]
    uncited = row["grants"].pop()["when"]["sentence_ids"][0]
    with pytest.raises(ValueError, match="unaccounted source sentences"):
        reader.decode(stable(reply), packet)
    row["context"][uncited] = {"rule_keys": ["missing"], "reason": "No executable link."}
    with pytest.raises(ValueError, match="executable rule keys"):
        reader.decode(stable(reply), packet)
    del row["context"][uncited]
    row["unresolved"][uncited] = "Cannot read this grant confidently."
    assert reader.decode(stable(reply), packet)["coverage_complete"] == {"review": False}


def test_packet_binding_and_strict_boolean_terms():
    _, packet, reply = paired_fixture()
    changed = deepcopy(packet)
    changed["source_sentences"].clear()
    with pytest.raises(ValueError, match="packet changed"):
        reader.decode(stable(reply), changed)
    changed = reader.source_packet(SOURCE)
    changed["inputs"]["owner"] = "Different field meaning."
    with pytest.raises(ValueError, match="packet changed"):
        reader.decode(stable(reply), changed)
    wrong = reply | {"packet_sha256": "0" * 64}
    with pytest.raises(ValueError, match="does not bind"):
        reader.decode(stable(wrong), packet)
    terms = reply["readings"][0]["grants"][0]["when"]["terms"]
    terms["member"] = "true"
    with pytest.raises(ValueError, match="valid boolean"):
        reader.decode(stable(reply), packet)
    terms["member"] = True
    terms["edit"] = "any"
    with pytest.raises(ValueError, match="approved.+member.+owner.+restricted.+suspended"):
        reader.decode(stable(reply), packet)


def test_complete_pair_releases_only_the_unchanged_executable_formula():
    issued, packet, reply = paired_fixture()
    raw = author_reply(issued, OWNER_TERMS)
    replies = dict.fromkeys(reader.replay.REVIEWERS, stable(reply))
    result = reader.paired_admission(raw, issued, packet, replies)
    assert result["original"]["status"] == "flagged"
    assert result["revised"]["status"] == "accepted"
    assert result["revised"]["formula"] == result["original"]["unchecked"]["formula"]
    assert result["source_audit"]["status"] == "explained"
    assert len(result["source_audit"]["challenged_profile_indices"]) == 6
    changed = reader.source_packet(SOURCE + " Deny by default.")
    with pytest.raises(ValueError, match="different policy sources"):
        reader.paired_admission(raw, issued, changed, replies)


def test_unresolved_alternative_and_unsupported_grant_stay_flagged():
    issued, packet, reply = paired_fixture()
    variant = deepcopy(reply["readings"][0])
    variant["name"] = "scope unresolved"
    scope = variant["grants"][1]["when"]["sentence_ids"][0]
    variant["unresolved"][scope] = "Some conditions on the owner route are uncertain."
    ambiguous = reply | {"readings": [reply["readings"][0], variant]}
    result = reader.paired_admission(
        author_reply(issued, OWNER_TERMS),
        issued,
        packet,
        {"reviewer-1": stable(reply), "reviewer-2": stable(ambiguous)},
    )
    assert result["revised"] == result["original"]
    assert result["source_audit"]["status"] == "review"
    assert not result["reader_evidence"]["reviewer-2"]["coverage_complete"]["scope unresolved"]
    unsupported = reader.paired_admission(
        author_reply(issued, {"approved": True}),
        issued,
        packet,
        dict.fromkeys(reader.replay.REVIEWERS, stable(reply)),
    )
    assert unsupported["revised"] == unsupported["original"]
    assert unsupported["source_audit"]["status"] == "conflict"


def test_missing_abstaining_and_invalid_readers_preserve_the_flag():
    issued, packet, reply = paired_fixture()
    raw = author_reply(issued, OWNER_TERMS)
    cases = {
        "abstain": stable(
            {
                "status": "abstain",
                "packet_sha256": packet["packet_sha256"],
                "note": "Unclear scope.",
            }
        ),
        "invalid": b'{"bogus":true}',
    }
    for status in ("missing", *cases):
        replies = {"reviewer-1": stable(reply)}
        if status != "missing":
            replies["reviewer-2"] = cases[status]
        pair = reader.paired_admission(raw, issued, packet, replies)
        assert pair["original"] == pair["revised"]
        assert pair["source_audit"] is None
        assert pair["reader_evidence"]["reviewer-2"]["status"] == status
