import sys
from copy import deepcopy

import pytest

from bench.policy_disagreement import r85_source_checks as author
from bench.policy_disagreement import r88_clearance_admission as gate
from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement.study import digest, read, stable, write

BASE = "An active owner may edit an unrestricted document."
CLEARANCE = "Approval can clear the editing restriction only for an owner who is also a member."
SOURCE = f"{BASE} {CLEARANCE}"
OWNER = {"owner": True, "suspended": False}


def receipt(packet, grants, *, unresolved=None):
    return {
        "packet_sha256": packet["packet_sha256"],
        "status": "reviewed",
        "note": "Source-only fixture.",
        "readings": [
            {
                "name": "owner edits",
                "grants": grants,
                "barriers": [],
                "context": {},
                "unresolved": unresolved or {},
            }
        ],
    }


def grant(key, terms, *sentences):
    return {"key": key, "when": {"action": "edit", "terms": terms, "sentence_ids": sentences}}


def fixture(source=SOURCE):
    issued = author.packet(source, "fixture")
    packet = reader.source_packet(source)
    base, clearance = packet["source_sentences"]
    source_reading = receipt(
        packet,
        [
            grant("base", OWNER | {"restricted": False}, base),
            grant(
                "clearance",
                OWNER | {"restricted": True, "member": True, "approved": True},
                clearance,
            ),
        ],
    )
    return issued, packet, source_reading


def translation(issued, status="translated", *, approval=None, misuse_requirement=False):
    base, clause = issued["focus"]
    groups = [OWNER | {"restricted": False}]
    if approval is not None:
        groups.append(OWNER | {"restricted": True, "approved": True} | approval)
    linked = {"kind": "context", "linked_sentences": [base], "reason": "Owner edit route."}
    meanings = {
        base: {"kind": "rules", "grants": [{"action": "edit", "groups": groups}]},
        clause: {"kind": "rules", "grants": [{"action": "edit", "groups": [{"approved": True}]}]}
        if misuse_requirement
        else linked,
    }
    return stable(
        {
            "author": issued["author"],
            "packet_sha256": digest(stable(issued)),
            "status": status,
            "meanings": meanings if status == "translated" else {},
            "reason": "Unclear." if status == "abstain" else "",
        }
    )


def pair(first, second=None):
    return {"reviewer-1": stable(first), "reviewer-2": stable(first if second is None else second)}


def test_cues_bind_occurrences_and_require_positive_clearance_wording():
    source = (
        f"{CLEARANCE} Editing requires approval. Approval does not lift the restriction. "
        f"Owners may edit approved documents, and temporary approval lifts that grant’s restriction. {CLEARANCE}"
    )
    cues = gate.clearance_cues(source)
    assert list(cues) == ["source:p0001.s01", "source:p0001.s04", "source:p0001.s05"]
    assert all(source[row["start"] : row["end"]] == row["text"] for row in cues.values())
    assert cues["source:p0001.s01"]["start"] < cues["source:p0001.s05"]["start"]


@pytest.mark.parametrize(
    "approval,original,expected,allows,denials",
    [
        ({"member": True}, "flagged", "confirmed", [], []),
        ({}, "flagged", "disputed", [27], []),
        (None, "accepted", "disputed", [], [59]),
    ],
)
def test_pair_preserves_formula_and_detects_both_directions(
    approval, original, expected, allows, denials
):
    issued, packet, reading = fixture()
    result = gate.paired_admission(
        translation(issued, approval=approval), issued, packet, pair(reading)
    )
    assert result["original"]["status"] == original
    review = result["clearance_review"]
    assert (review["status"], review["disputed_allows"], review["disputed_denials"]) == (
        expected,
        allows,
        denials,
    )
    submitted = result["original"].get("unchecked", result["original"])
    revised = result["revised"]
    if expected == "confirmed":
        assert revised["status"] == "accepted" and revised["formula"] == submitted["formula"]
    else:
        assert revised["status"] == "flagged" and revised["unchecked"] == submitted
        assert "formula" not in revised


def test_missing_invalid_and_abstaining_evidence_withholds_an_old_acceptance():
    issued, packet, reading = fixture()
    abstain = stable(
        {"packet_sha256": packet["packet_sha256"], "status": "abstain", "note": "Unclear."}
    )
    for status, second in (("missing", None), ("invalid", b"{}"), ("abstain", abstain)):
        replies = {"reviewer-1": stable(reading)}
        if second is not None:
            replies["reviewer-2"] = second
        result = gate.paired_admission(translation(issued), issued, packet, replies)
        assert (
            result["original"]["status"] == "accepted" and result["revised"]["status"] == "flagged"
        )
        assert result["source_audit"] is None
        assert result["reader_evidence"]["reviewer-2"]["status"] == status
        assert result["clearance_review"]["status"] == "awaiting_evidence"


def test_preserves_disagreeing_alternatives_and_incomplete_coverage():
    issued, packet, reading = fixture()
    raw = translation(issued, approval={"member": True})
    ambiguous = deepcopy(reading)
    choice = deepcopy(ambiguous["readings"][0])
    choice["name"] = "broader clearance"
    del choice["grants"][1]["when"]["terms"]["member"]
    ambiguous["readings"].append(choice)
    result = gate.paired_admission(raw, issued, packet, pair(reading, ambiguous))
    assert result["clearance_review"]["status"] == "disputed"
    assert result["clearance_review"]["disputed_denials"] == [27]

    incomplete = deepcopy(reading)
    clearance = list(packet["source_sentences"])[1]
    incomplete["readings"][0]["unresolved"][clearance] = "Approval qualifier uncertain."
    result = gate.paired_admission(raw, issued, packet, pair(reading, incomplete))
    assert result["clearance_review"]["status"] == "unresolved"
    assert result["revised"]["status"] == "flagged"


def test_a_cue_accounted_for_only_as_context_does_not_support_release():
    issued, packet, reading = fixture()
    base, clearance = packet["source_sentences"]
    only_context = receipt(packet, [grant("base", OWNER | {"restricted": False}, base)])
    only_context["readings"][0]["context"][clearance] = {
        "rule_keys": ["base"],
        "reason": "Discusses this route.",
    }
    result = gate.paired_admission(translation(issued), issued, packet, pair(only_context))
    assert result["source_audit"]["status"] == "consistent"
    assert result["clearance_review"]["status"] == "unresolved"
    assert result["clearance_review"]["unlinked_cues"] == {
        "reviewer-1/owner edits": [clearance],
        "reviewer-2/owner edits": [clearance],
    }
    assert result["revised"]["status"] == "flagged"


def test_other_author_failures_and_no_cue_follow_original_route():
    issued, packet, reading = fixture()
    raw = translation(issued, status="abstain")
    result = gate.paired_admission(raw, issued, packet, pair(reading))
    assert result["original"] == result["revised"] and result["revised"]["status"] == "abstain"

    issued, packet, reading = fixture(f"{BASE} Editing requires approval.")
    raw = translation(issued, misuse_requirement=True)
    old = reader.paired_admission(raw, issued, packet, pair(reading))
    assert old["original"]["status"] == "flagged"
    assert all(item["code"] == "requirement_as_grant" for item in old["original"]["findings"][:1])
    expected = old | {"protocol": gate.PROTOCOL, "clearance_review": None}
    assert gate.paired_admission(raw, issued, packet, pair(reading)) == expected


def test_clearance_review_cannot_override_an_unrelated_flag_or_use_wrong_source():
    issued, packet, reading = fixture()
    raw = translation(issued, approval={"member": True})
    different = reader.source_packet(SOURCE + " Deny by default.")
    with pytest.raises(ValueError, match="different policy sources"):
        gate.paired_admission(raw, issued, different, pair(reading))

    extra = author.packet(f"{SOURCE} Editing requires approval.", "fixture")
    base, clearance, requirement = extra["focus"]
    raw = stable(
        {
            "author": extra["author"],
            "packet_sha256": digest(stable(extra)),
            "status": "translated",
            "meanings": {
                base: {
                    "kind": "rules",
                    "grants": [{"action": "edit", "groups": [OWNER | {"restricted": False}]}],
                },
                clearance: {
                    "kind": "context",
                    "linked_sentences": [base],
                    "reason": "Clearance context.",
                },
                requirement: {
                    "kind": "rules",
                    "grants": [{"action": "edit", "groups": [{"approved": True}]}],
                },
            },
        }
    )
    result = gate.paired_admission(raw, extra, reader.source_packet(extra["source"]), {})
    assert result["clearance_review"]["status"] == "ineligible"
    assert result["revised"] == result["original"] and result["revised"]["status"] == "flagged"


def test_cli_loads_the_bound_packets_and_saved_replies(tmp_path, monkeypatch):
    issued, packet, reading = fixture()
    author_packet, submission, reader_packet, reader_reply, output = (
        tmp_path / name for name in ("author", "submission", "reader", "reply", "output")
    )
    write(author_packet, issued)
    submission.write_bytes(translation(issued))
    write(reader_packet, packet)
    write(reader_reply, reading)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "admission",
            "admit",
            *map(str, (author_packet, submission, reader_packet, output)),
            "--reviewer-1",
            str(reader_reply),
            "--reviewer-2",
            str(reader_reply),
        ],
    )
    gate.main()
    result = read(output)
    assert result["protocol"] == gate.PROTOCOL
    assert result["clearance_review"]["disputed_denials"] == [59]
    assert result["revised"]["status"] == "flagged"
