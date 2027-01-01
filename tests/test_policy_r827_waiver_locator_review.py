"""Qualified source recovery of locally bound Cedar approval waivers."""

from copy import deepcopy

import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r814_structured_review as structured
from bench.policy_disagreement import r825_vacuous_target_review as prior
from bench.policy_disagreement import r827_waiver_locator_review as resolver
from bench.policy_disagreement.study import digest, stable


def condition(sentence, **terms):
    fields = dict.fromkeys(("approved", "member", "owner", "restricted", "suspended"))
    return {"action": "read", "sentence_ids": [sentence], "terms": fields | terms}


def direct(sentences, evidence):
    return {
        "kind": "direct",
        "rules": [{"sentence_id": sentence, "occurrence": None} for sentence in sentences],
        "evidence": {"sentence_ids": [evidence], "reason": "The source identifies the target."},
    }


def group_case():
    source = (
        "Active owners may read restricted ledgers through the owner grant. "
        "Members may read restricted ledgers through the member grant. "
        "Suspension bars use of both the owner grant and the member grant. "
        "Temporary approval waives that suspension restriction on both reading grants."
    )
    owner, member, barrier, waiver = reader.sentence_inventory(source)
    frame = {
        "grants": [
            {"when": condition(owner, owner=True, restricted=True, suspended=False)},
            {"when": condition(member, member=True, restricted=True)},
        ],
        "barriers": [
            {
                "when": condition(barrier, suspended=True),
                "scope": {"kind": "local", "target": direct([owner, member], barrier)},
            }
        ],
        "waivers": [
            {"when": condition(waiver, approved=True), "target": direct([owner, member], waiver)}
        ],
        "unresolved": [],
    }
    return source, frame, barrier


def named_case(kind):
    source = (
        "Owners may read restricted ledgers through the owner grant. "
        "Owners are barred from using the owner grant. "
        "Temporary approval waives the bar on the owner grant."
    )
    grant, barrier, waiver = reader.sentence_inventory(source)
    target = (
        {
            "kind": "target",
            "sentence_ids": [barrier],
            "phrase": "the bar on the owner grant",
            "single_target": None,
            "excludes": [],
        }
        if kind == "target"
        else {
            "kind": "shared_use",
            "use": {"sentence_id": grant, "occurrence": None},
            "evidence": direct([grant], waiver)["evidence"],
        }
    )
    frame = {
        "grants": [{"when": condition(grant, owner=True, restricted=True)}],
        "barriers": [
            {
                "when": condition(barrier, owner=True),
                "scope": {"kind": "local", "target": direct([grant], barrier)},
            }
        ],
        "waivers": [{"when": condition(waiver, approved=True), "target": target}],
        "unresolved": [],
    }
    return source, frame, barrier


def reviewed(frame):
    return stable({"response": {"status": "reviewed", "frame": frame}})


@pytest.mark.parametrize("kind", ["direct", "target", "shared_use"])
def test_resolution_changes_only_the_target_and_keeps_both_response_hashes(kind):
    source, frame, restriction = group_case() if kind == "direct" else named_case(kind)
    packet = structured.packet(source, "reviewer-1", "8" * 32)
    original_raw = reviewed(frame)
    original, _ = prior.admit(original_raw, packet)
    assert original["status"] == "invalid"

    admitted, compiled = resolver.admit(original_raw, packet)

    assert admitted["status"] == "complete"
    assert "error" not in admitted
    assert admitted["response_sha256"] == digest(original_raw)
    assert admitted["packet_sha256"] == digest(stable(packet))
    proof = admitted["waiver_resolution"]
    assert proof["protocol"] == resolver.PROTOCOL
    assert proof["original_error"] == original["error"]
    assert proof["original_semantic_reply_sha256"] == original["semantic_reply_sha256"]
    assert proof["original_target"] == frame["waivers"][0]["target"]
    assert proof["resolved_target"]["rules"] == [{"sentence_id": restriction, "occurrence": None}]
    assert proof["source_proof"]["restriction_anchor"] == restriction
    if kind == "target":
        assert proof["source_proof"]["verified_quote"] == "the bar on the owner grant"

    copy = deepcopy(frame)
    copy["waivers"][0]["target"] = proof["resolved_target"]
    repaired_raw = reviewed(copy)
    direct_admission, direct_compiled = prior.admit(repaired_raw, packet)
    assert proof["resolved_response_sha256"] == digest(repaired_raw) != digest(original_raw)
    assert proof["resolved_semantic_reply_sha256"] == direct_admission["semantic_reply_sha256"]
    assert admitted["enumeration"] == direct_admission["enumeration"]
    assert compiled == direct_compiled


@pytest.mark.parametrize(
    "defect", ["duplicate-anchor", "one-of", "wrong-group", "wrong-action", "operative-waiver"]
)
def test_joint_scope_refusals_preserve_the_original_receipt(defect):
    source, frame, _ = group_case()
    waiver = frame["waivers"][0]
    if defect == "duplicate-anchor":
        duplicate = deepcopy(frame["barriers"][0])
        duplicate["when"]["sentence_ids"].append(frame["grants"][0]["when"]["sentence_ids"][0])
        frame["barriers"].append(duplicate)
    elif defect == "one-of":
        waiver["target"]["kind"] = "one_of"
    elif defect == "wrong-group":
        waiver["target"]["rules"].pop()
    elif defect == "wrong-action":
        frame["grants"][0]["when"]["action"] = "edit"
    else:
        frame["barriers"][0]["when"]["terms"]["approved"] = False
    packet = structured.packet(source, "reviewer-2", "8" * 32)
    raw = reviewed(frame)
    original, compiled = prior.admit(raw, packet)
    assert original["status"] == "invalid"
    assert resolver.admit(raw, packet) == (original, compiled)


def test_quote_from_approval_verb_is_not_target_evidence():
    source, frame, _ = named_case("target")
    frame["waivers"][0]["target"]["phrase"] = "Temporary approval waives"
    packet = structured.packet(source, "reviewer-1", "8" * 32)
    raw = reviewed(frame)
    original, compiled = prior.admit(raw, packet)
    assert original["status"] == "invalid"
    assert resolver.admit(raw, packet) == (original, compiled)


def test_existing_certificate_remains_identical():
    source, frame, restriction = group_case()
    waiver = frame["waivers"][0]
    waiver["target"] = direct([restriction], waiver["when"]["sentence_ids"][0])
    packet = structured.packet(source, "reviewer-1", "8" * 32)
    raw = reviewed(frame)
    original, compiled = prior.admit(raw, packet)
    assert original["status"] == "complete"
    assert original["vacuous_scope"]
    assert resolver.admit(raw, packet) == (original, compiled)
