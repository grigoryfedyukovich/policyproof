import sys
from copy import deepcopy

import pytest

from bench.policy_disagreement import r89_scoped_author as author
from bench.policy_disagreement import r89_structured_source_review as gate
from bench.policy_disagreement import r89_structured_source_review_v2 as recovered
from bench.policy_disagreement.authoring import MAX_REPLY_BYTES
from bench.policy_disagreement.study import digest, read, stable

SOURCE = (
    "A catalog member qualifies to edit a restricted record. "
    "The owner has a separate route to edit the same restricted records. "
    "Suspension disables the member's editing route. "
    "Request approval restores that route while the account remains suspended. "
    "Deny by default."
)
LEFT, RIGHT = gate.REVIEWERS


def condition(terms, sentence):
    return {"action": "edit", "terms": terms, "sentence_ids": [sentence]}


def fixture(source=SOURCE):
    packet = author.packet(source, "author")
    member, owner, restriction, approval, _ = packet["source_sentences"]
    reading = {
        "name": "scoped",
        "grants": [
            {"key": "member", "when": condition({"member": True, "restricted": True}, member)},
            {"key": "owner", "when": condition({"owner": True, "restricted": True}, owner)},
        ],
        "barriers": [
            {
                "key": "suspension",
                "when": condition({"suspended": True}, restriction),
                "scope": {
                    "kind": "grants",
                    "grant_keys": ["member"],
                    "sentence_ids": [restriction],
                },
                "clearances": [condition({"approved": True}, approval)],
            }
        ],
        "context": {},
        "unresolved": {},
    }
    return packet, reading


def translation(packet, reading):
    return stable(
        {
            "status": "translated",
            "author": packet["author"],
            "packet_sha256": packet["packet_sha256"],
            "note": "Scoped author fixture.",
            "reading": reading,
        }
    )


def review(identity, *readings, source=SOURCE):
    packet = gate.source_packet(source, identity)
    return stable(
        {
            "status": "reviewed",
            "packet_sha256": packet["packet_sha256"],
            "note": "Source review fixture.",
            "readings": list(readings),
        }
    )


def globalized(reading):
    altered = deepcopy(reading)
    scope = altered["barriers"][0]["scope"]
    del scope["grant_keys"]
    scope["kind"] = "global"
    return altered


def owner_only_barrier(reading):
    altered = deepcopy(reading)
    altered["barriers"][0]["scope"]["grant_keys"] = ["owner"]
    return altered


def test_source_only_packets_have_distinct_slot_bindings():
    one, two = (gate.source_packet(SOURCE, slot) for slot in gate.REVIEWERS)
    assert one["source"] == two["source"] == SOURCE
    assert not {"formula", "reading", "author", "reply"} & one.keys()
    for packet, slot in ((one, LEFT), (two, RIGHT)):
        assert packet["reviewer"] == slot
        assert packet["packet_sha256"] == digest(
            stable({key: value for key, value in packet.items() if key != "packet_sha256"})
        )
    assert one["packet_sha256"] != two["packet_sha256"]


def test_complete_agreement_preserves_formula_despite_equivalent_route_decomposition():
    packet, reading = fixture()
    split = deepcopy(reading)
    split["name"] = "owner split"
    member, owner = split["grants"]
    split["grants"] = [member]
    for flag in (False, True):
        variant = deepcopy(owner)
        variant["key"] += str(flag)
        variant["when"]["terms"]["member"] = flag
        split["grants"].append(variant)
    original = translation(packet, reading)
    receipt = gate.admit(
        original, packet, {LEFT: review(LEFT, reading), RIGHT: review(RIGHT, reading, split)}
    )
    assert receipt["status"] == "accepted"
    assert receipt["formula"] == author.admit(original, packet)["formula"]
    assert receipt["source_review"]["checked_profiles"] == 64
    assert receipt["source_review"]["status"] == "equivalent"
    assert set(receipt["source_review"]["disputed_profiles_by_reading"]) == {
        "reviewer-1/scoped",
        "reviewer-2/scoped",
        "reviewer-2/owner split",
    }


def test_agreeing_readings_flag_both_directions_and_keep_original_candidate():
    packet, reading = fixture()
    disputed = translation(packet, owner_only_barrier(reading))
    result = gate.admit(disputed, packet, {slot: review(slot, reading) for slot in gate.REVIEWERS})
    assert result["status"] == "flagged"
    assert "formula" not in result
    assert result["unchecked"]["formula"] == author.admit(disputed, packet)["formula"]
    metrics = result["source_review"]
    assert metrics["status"] == "disagreement"
    assert metrics["reader_disagreement_profiles"] == []
    assert metrics["findings"] == [
        {"code": "reviewed_source_false_permission", "profile_indices": [46]},
        {"code": "reviewed_source_false_denial", "profile_indices": [30]},
    ]
    assert {item["profile_index"] for item in metrics["witnesses"]} == {30, 46}


@pytest.mark.parametrize("matches_reader", [True, False])
def test_different_readers_require_review_even_if_candidate_matches_neither(matches_reader):
    packet, reading = fixture()
    candidate = reading if matches_reader else owner_only_barrier(reading)
    result = gate.admit(
        translation(packet, candidate),
        packet,
        {LEFT: review(LEFT, reading), RIGHT: review(RIGHT, globalized(reading))},
    )
    assert result["status"] == "review_required"
    comparison = result["source_review"]
    assert comparison["reason"] == "reader_disagreement"
    assert comparison["reader_disagreement_profiles"] == [30, 62]
    assert comparison["findings"] == []
    assert "formula" not in result and result["unchecked"]["formula"]


def test_alternative_in_one_reader_cannot_be_discarded():
    packet, reading = fixture()
    alternative = globalized(reading) | {"name": "global interpretation"}
    result = gate.admit(
        translation(packet, reading),
        packet,
        {LEFT: review(LEFT, reading), RIGHT: review(RIGHT, reading, alternative)},
    )
    assert result["status"] == "review_required"
    assert result["source_review"]["reader_disagreement_profiles"] == [30, 62]


@pytest.mark.parametrize(
    "failure",
    ["missing", "abstain", "malformed", "wrong_slot", "wrong_source", "bad_scope", "bad_citation"],
)
def test_incomplete_review_packet_cannot_release_formula(failure):
    packet, reading = fixture()
    replies = {LEFT: review(LEFT, reading)}
    expected = "invalid"
    if failure == "missing":
        expected = "missing"
    elif failure == "abstain":
        expected = "abstain"
        replies[RIGHT] = stable(
            {
                "status": "abstain",
                "packet_sha256": gate.source_packet(SOURCE, RIGHT)["packet_sha256"],
                "note": "Unclear scope.",
            }
        )
    elif failure == "malformed":
        replies[RIGHT] = b'{"status":'
    elif failure == "wrong_slot":
        replies[RIGHT] = replies[LEFT]
    elif failure == "wrong_source":
        replies[RIGHT] = review(RIGHT, reading, source=SOURCE + "\n")
    else:
        invalid = deepcopy(reading)
        scope = invalid["barriers"][0]["scope"]
        field, value = (
            ("grant_keys", ["absent"]) if failure == "bad_scope" else ("sentence_ids", ["absent"])
        )
        scope[field] = value
        replies[RIGHT] = review(RIGHT, invalid)
    result = gate.admit(translation(packet, reading), packet, replies)
    assert result["status"] == "review_required" and "formula" not in result
    assert result["source_review"]["reviewer_statuses"] == {RIGHT: expected}
    rejected = result["reader_evidence"][RIGHT]
    assert rejected["status"] == expected
    if RIGHT in replies:
        assert rejected["reply_sha256"] == digest(replies[RIGHT])


def test_context_only_and_explicit_unresolved_scope_require_review():
    packet, reading = fixture()
    _, _, restriction, approval, default = packet["source_sentences"]
    context_only = deepcopy(reading)
    context_only["barriers"].clear()
    context_only["context"] = {
        key: {"rule_keys": ["member"], "reason": "Concerns this route."}
        for key in (restriction, approval)
    }
    unresolved = deepcopy(reading)
    unresolved["unresolved"][restriction] = "Ambiguous grant scope."
    result = gate.admit(
        translation(packet, reading),
        packet,
        {LEFT: review(LEFT, context_only), RIGHT: review(RIGHT, unresolved)},
    )
    assert result["status"] == "review_required"
    evidence = result["reader_evidence"]
    assert evidence[LEFT]["coverage"]["scoped"] == {
        "unresolved_sentences": [],
        "uncited_sentences": [restriction, approval],
    }
    assert evidence[RIGHT]["coverage"]["scoped"] == {
        "unresolved_sentences": [restriction],
        "uncited_sentences": [],
    }
    assert default not in evidence[LEFT]["coverage"]["scoped"]["uncited_sentences"]


def test_author_abstention_and_existing_hold_are_preserved():
    packet, reading = fixture()
    evidence = {slot: review(slot, reading) for slot in gate.REVIEWERS}
    abstain = stable(
        {
            "status": "abstain",
            "author": packet["author"],
            "packet_sha256": packet["packet_sha256"],
            "note": "Uncertain policy.",
        }
    )
    result = gate.admit(abstain, packet, evidence)
    assert result["status"] == "abstain" and result["source_review"]["status"] == "no_candidate"
    assert len(result["reader_evidence"]) == 2
    submission = deepcopy(reading)
    submission["unresolved"][next(iter(packet["source_sentences"]))] = "Unsure who is a member."
    result = gate.admit(translation(packet, submission), packet, evidence)
    assert result["source_review"]["status"] == "equivalent"
    assert result["status"] == "flagged" and "formula" not in result
    assert result["findings"][0]["code"] == "unresolved_source"


def test_cli_issues_packet_and_saves_review_required_outcome(tmp_path, monkeypatch):
    normalized = SOURCE.replace(" Deny by default.", "\nDeny by default.")
    packet, reading = fixture(normalized)
    source = tmp_path / "policy.txt"
    issued_review, issued_author, raw, output = (
        tmp_path / name for name in ("review.json", "author.json", "reply.json", "result.json")
    )
    source.write_bytes(normalized.replace("\n", "\r\n").encode())
    monkeypatch.setattr(
        sys, "argv", ["author", "packet", str(source), "author", str(issued_author)]
    )
    author.main()
    assert read(issued_author) == packet
    monkeypatch.setattr(sys, "argv", ["review", "packet", str(source), LEFT, str(issued_review)])
    gate.main()
    assert read(issued_review) == gate.source_packet(normalized, LEFT)
    raw.write_bytes(translation(packet, reading))
    monkeypatch.setattr(sys, "argv", ["review", "admit", *map(str, (issued_author, raw, output))])
    gate.main()
    assert read(output)["status"] == "review_required"

    first, second, released = (
        tmp_path / name for name in ("one.json", "two.json", "accepted.json")
    )
    first.write_bytes(review(LEFT, reading, source=normalized))
    second.write_bytes(review(RIGHT, reading, source=normalized))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "review",
            "admit",
            *map(str, (issued_author, raw, released)),
            "--reviewer-1",
            str(first),
            "--reviewer-2",
            str(second),
        ],
    )
    gate.main()
    assert read(released)["status"] == "accepted"


@pytest.mark.parametrize("suffix", [b"]", b"]}", b"}}", b"  ] \t } \n"])
def test_bounded_recovery_preserves_the_complete_object(suffix):
    original = ' {"note": "Café with literal ]} inside a string"}'.encode()
    reconstructed, removed = recovered.recover_reply(original + suffix)
    assert reconstructed == original
    assert removed == b"".join(suffix.split()).decode()


@pytest.mark.parametrize(
    "raw",
    [
        b'{"ok":true}{}',
        b'{"ok":true} explanation ]}',
        b'{"ok":true} ]]]',
        b'{"truncated":true',
        b'{"duplicate":1,"duplicate":2}]}',
        b"[{}]}",
        b'{"normal":true}\n',
        b'{"legacy":true}}',
        b"\xff{}]}",
    ],
)
def test_recovery_leaves_unrelated_and_legacy_inputs_to_the_original_gate(raw):
    assert recovered.recover_reply(raw) == (raw, None)


def test_recovery_does_not_bypass_the_original_byte_limit():
    raw = b'{"ok":true}' + b" " * MAX_REPLY_BYTES + b"]}"
    assert recovered.recover_reply(raw) == (raw, None)


def test_recovered_review_keeps_raw_hash_and_applies_the_same_binding():
    packet, reading = fixture()
    original = review(RIGHT, reading).rstrip()
    malformed = original + b"]}\n"
    replies = {LEFT: review(LEFT, reading), RIGHT: malformed}
    author_reply = translation(packet, reading)
    assert gate.admit(author_reply, packet, replies)["status"] == "review_required"
    result = recovered.admit(author_reply, packet, replies)
    complete = result["reader_evidence"][RIGHT]
    assert result["status"] == "accepted"
    assert complete["reply_sha256"] == digest(malformed)
    assert complete["syntax_recovery"] == {
        "operation": "surplus_closing_delimiters",
        "removed_delimiters": "]}",
        "original_sha256": digest(malformed),
        "recovered_sha256": digest(original),
    }
    wrong = review(LEFT, reading).rstrip() + b"]}"
    rejected = recovered.admit(author_reply, packet, replies | {RIGHT: wrong})
    assert rejected["status"] == "review_required" and "formula" not in rejected
    assert rejected["reader_evidence"][RIGHT]["status"] == "invalid"
    assert rejected["reader_evidence"][RIGHT]["reply_sha256"] == digest(wrong)
