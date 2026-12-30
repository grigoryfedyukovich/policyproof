from bench.policy_disagreement import r89_global_prohibition_guard as guard
from bench.policy_disagreement import r89_scoped_author as author
from bench.policy_disagreement import r89_scoped_source_guard_v2 as prior
from bench.policy_disagreement.study import read, stable, write


def condition(action, terms, sentence):
    return {"action": action, "terms": terms, "sentence_ids": [sentence]}


def grant(key, action, terms, sentence):
    return {"key": key, "when": condition(action, terms, sentence)}


def barrier(key, action, terms, sentence, targets=(), clearances=()):
    scope = {"kind": "global", "sentence_ids": [sentence]}
    if targets:
        scope = {"kind": "grants", "grant_keys": list(targets), "sentence_ids": [sentence]}
    return {
        "key": key,
        "when": condition(action, terms, sentence),
        "scope": scope,
        "clearances": list(clearances),
    }


def submission(packet, grants, barriers=(), context=None):
    return stable(
        {
            "status": "translated",
            "author": packet["author"],
            "packet_sha256": packet["packet_sha256"],
            "note": "Source fixture.",
            "reading": {
                "name": "routes",
                "grants": grants,
                "barriers": list(barriers),
                "context": context or {},
                "unresolved": {},
            },
        }
    )


def context(*rules):
    return {"rule_keys": list(rules), "reason": "Source fixture context."}


def simple(blocked=False):
    source = "Members may read unrestricted documents. Suspension denies every request."
    packet = author.packet(source, "fixture")
    member, suspension = packet["source_sentences"]
    terms = {"member": True, "restricted": False}
    if blocked:
        terms["suspended"] = False
    raw = submission(
        packet, [grant("members", "read", terms, member)], context={suspension: context("members")}
    )
    return packet, raw, suspension


def test_omitted_prohibition_holds_the_original_formula_and_all_witnesses():
    packet, raw, sentence = simple()
    old = prior.admit(raw, packet)
    held = guard.admit(raw, packet)
    assert old["status"] == "accepted" and held["status"] == "flagged"
    assert held["unchecked"]["formula"] == old["formula"] and "formula" not in held
    (finding,) = held["findings"]
    assert (finding["code"], finding["sentence"], finding["profile_indices"]) == (
        "global_prohibition_violated",
        sentence,
        [36, 37, 52, 53],
    )
    assert finding["source_span"]["text"] == "Suspension denies every request."
    assert finding["witness"]["suspended"] is True


def test_equivalent_prerequisites_satisfy_the_final_decision_check():
    packet, raw, _ = simple(blocked=True)
    result = guard.admit(raw, packet)
    assert result["status"] == "accepted"
    report = result["global_prohibition_guard"]
    assert report["status"] == "satisfied"
    (check,) = report["checks"]
    assert len(check["checked_profiles"]) == 32 and check["violation_profiles"] == []


def test_a_prohibition_scoped_to_one_grant_can_be_bypassed_by_another():
    source = (
        "Members may read restricted documents. Owners may edit restricted documents. "
        "Every grant is overridden on a restricted request when the requester is suspended."
    )
    packet = author.packet(source, "fixture")
    member, owner, suspension = packet["source_sentences"]
    routes = [
        grant("members", "read", {"member": True, "restricted": True}, member),
        grant("owners", "edit", {"owner": True, "restricted": True}, owner),
    ]
    local = barrier(
        "suspension", "any", {"restricted": True, "suspended": True}, suspension, ["members"]
    )
    result = guard.admit(submission(packet, routes, [local]), packet)
    assert result["status"] == "flagged"
    (finding,) = result["global_prohibition_guard"]["findings"]
    assert finding["profile_indices"] == [30, 31, 62, 63]
    assert finding["witness"]["owner"] and finding["witness"]["edit"]


def test_unbound_approval_waiver_defers_only_the_potentially_affected_action():
    source = "Members may read or edit unrestricted documents. Suspension denies every request. Approval clears suspension for edits."
    packet = author.packet(source, "fixture")
    member, suspension, approval = packet["source_sentences"]
    grants = [grant("members", "any", {"member": True, "restricted": False}, member)]
    clearance = condition("edit", {"approved": True}, approval)
    full = barrier("suspension", "any", {"suspended": True}, suspension, clearances=[clearance])
    result = guard.admit(submission(packet, grants, [full]), packet)
    assert result["status"] == "accepted"
    assert result["global_prohibition_guard"]["status"] == "deferred"
    assert result["global_prohibition_guard"]["deferred_waivers_by_action"] == {"edit": [approval]}
    narrowed = barrier(
        "suspension", "edit", {"suspended": True}, suspension, clearances=[clearance]
    )
    held = guard.admit(submission(packet, grants, [narrowed]), packet)
    assert held["status"] == "flagged"
    (finding,) = held["global_prohibition_guard"]["findings"]
    assert finding["profile_indices"] == [36, 37, 52, 53]


def test_local_document_clearance_does_not_waive_the_global_prohibition():
    source = "Members may read unrestricted documents. Approval lifts this reading restriction. Suspension denies every request."
    packet = author.packet(source, "fixture")
    member, approval, suspension = packet["source_sentences"]
    local = barrier(
        "member_limit",
        "read",
        {"restricted": True},
        member,
        ["members"],
        [condition("read", {"approved": True}, approval)],
    )
    raw = submission(
        packet,
        [grant("members", "read", {"member": True}, member)],
        [local],
        {suspension: context("members")},
    )
    report = guard.admit(raw, packet)["global_prohibition_guard"]
    assert report["status"] == "violated"
    assert report["findings"][0]["profile_indices"] == [36, 37, 45, 52, 53, 61]


def test_an_existing_hold_keeps_its_findings_and_original_unchecked_formula():
    source = "Members may read unrestricted documents. Approval lifts this reading restriction. Suspension denies every request."
    packet = author.packet(source, "fixture")
    member, approval, suspension = packet["source_sentences"]
    raw = submission(
        packet,
        [grant("members", "read", {"member": True, "restricted": False}, member)],
        context={approval: context("members"), suspension: context("members")},
    )
    original = prior.admit(raw, packet)
    assert original["status"] == "flagged"
    guarded = guard.admit(raw, packet)
    assert guarded["unchecked"] == original["unchecked"]
    assert guarded["findings"][:-1] == original["findings"]
    assert guarded["findings"][-1]["code"] == "global_prohibition_violated"


def test_unrecognized_prohibition_is_reported_without_a_fabricated_witness():
    source = (
        "Owners may edit unrestricted documents. If a requester is suspended, deny every request."
    )
    packet = author.packet(source, "fixture")
    owner, suspension = packet["source_sentences"]
    raw = submission(
        packet,
        [grant("owners", "edit", {"owner": True, "restricted": False}, owner)],
        context={suspension: context("owners")},
    )
    result = guard.admit(raw, packet)
    assert result["status"] == "accepted"
    assert result["global_prohibition_guard"]["status"] == "no_recognized_prohibition"


def test_cli_and_abstention_preserve_bound_receipts(tmp_path, monkeypatch):
    packet, raw, _ = simple()
    packet_path, reply_path, output = (tmp_path / name for name in ("packet", "reply", "result"))
    write(packet_path, packet)
    reply_path.write_bytes(raw)
    monkeypatch.setattr(
        "sys.argv", ["prohibition-guard", *map(str, (packet_path, reply_path, output))]
    )
    guard.main()
    assert read(output)["status"] == "flagged"

    raw = stable(
        {
            "status": "abstain",
            "author": packet["author"],
            "packet_sha256": packet["packet_sha256"],
            "note": "Uncertain.",
        }
    )
    result = guard.admit(raw, packet)
    assert (
        result["status"] == "abstain"
        and result["global_prohibition_guard"]["status"] == "no_candidate"
    )
