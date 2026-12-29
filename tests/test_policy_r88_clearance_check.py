from dataclasses import replace

from bench.policy_disagreement import r88_clearance_check as check
from bench.policy_disagreement import r88_context as context
from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement.study import digest, stable

MEMBER = "Members may edit unrestricted documents."
OWNER = "Owners may edit any document."
BARRIER = "Restriction blocks the member grant."
CLEARANCE = "Approval clears the restriction for editing."
GLOBAL_DENIAL = "An independent prohibition denies all requests."
SOURCE = f"{MEMBER} {OWNER} {BARRIER} {CLEARANCE} {GLOBAL_DENIAL}"


def condition(quote, **terms):
    return context.Condition(quote, tuple(terms.items()))


def reading():
    return context.Reading(
        "member edit",
        grants=(
            context.Grant("member", condition(MEMBER, member=True, restricted=False, edit=True)),
            context.Grant("owner", condition(OWNER, owner=True, edit=True)),
        ),
        barriers=(
            context.Barrier(
                "restricted",
                condition(BARRIER, restricted=True, edit=True),
                ("member",),
                (condition(CLEARANCE, approved=True, edit=True),),
            ),
        ),
        grants_complete=True,
        barriers_complete=True,
    )


def test_local_clearance_reports_blocked_grant_even_with_an_independent_grant():
    source_reading = reading()
    (finding,) = check.check_reading(SOURCE, source_reading)
    assert finding["status"] == "no_eligible_grant"
    assert finding["affected_grants"] == ["member"]
    assert finding["clearance_firing_profiles"] == 8
    assert finding["profiles_with_eligible_scoped_grant"] == 0
    facts = finding["witness"]["facts"]
    profile = tuple(facts[key] for key in context.FIELDS)
    assert source_reading.barriers[0].when.matches(profile)
    assert source_reading.barriers[0].clearances[0].matches(profile)
    assert finding["witness"]["unmet_grant_terms"] == {"member": {"restricted": False}}

    global_barrier = replace(source_reading.barriers[0], scope=None)
    (global_check,) = check.check_reading(
        SOURCE, replace(source_reading, barriers=(global_barrier,))
    )
    assert global_check["status"] == "eligible_grant"
    assert global_check["affected_grants"] == ["member", "owner"]
    assert global_check["profiles_with_eligible_scoped_grant"] == 4


def test_clearance_alternatives_are_checked_separately():
    source_reading = reading()
    grant = context.Grant("member", condition(MEMBER, member=True, edit=True))
    barrier = replace(
        source_reading.barriers[0],
        clearances=(
            condition(CLEARANCE, approved=True, member=False),
            condition(CLEARANCE, approved=True, member=True),
            condition(CLEARANCE, approved=True, edit=False),
        ),
    )
    checks = check.check_reading(
        SOURCE, replace(source_reading, grants=(grant,), barriers=(barrier,))
    )
    assert [row["status"] for row in checks] == [
        "no_eligible_grant",
        "eligible_grant",
        "never_applies",
    ]
    assert [row["clearance_index"] for row in checks] == [0, 1, 2]
    assert checks[2]["clearance_firing_profiles"] == 0
    assert checks[2]["witness"] is None


def test_incomplete_grant_inventory_does_not_support_a_definite_warning():
    (result,) = check.check_reading(SOURCE, replace(reading(), grants_complete=False))
    assert result["status"] == "incomplete_grants"
    assert result["profiles_with_eligible_scoped_grant"] == 0
    assert result["witness"] is None


def test_eligible_grant_can_still_be_blocked_by_an_independent_barrier():
    source_reading = reading()
    member = context.Grant("member", condition(MEMBER, member=True, edit=True))
    denial = context.Barrier("always_denied", condition(GLOBAL_DENIAL))
    source_reading = replace(
        source_reading, grants=(member,), barriers=(*source_reading.barriers, denial)
    )
    (result,) = check.check_reading(SOURCE, source_reading)
    assert result["status"] == "eligible_grant"
    assert result["profiles_with_eligible_scoped_grant"] == 4
    audit = context.audit(SOURCE, (source_reading,), dict.fromkeys(context.PROFILES, False))
    assert not audit.contradictions


def test_reader_reply_diagnostic_preserves_capture_and_binds_citations():
    source = f"{MEMBER} {BARRIER} {CLEARANCE}"
    packet = reader.source_packet(source)
    member, barrier, clearance = packet["source_sentences"]
    raw = stable(
        {
            "status": "reviewed",
            "packet_sha256": packet["packet_sha256"],
            "note": "Scope diagnostic fixture.",
            "readings": [
                {
                    "name": "restriction duplicated in grant",
                    "grants": [
                        {
                            "key": "member",
                            "when": {
                                "action": "edit",
                                "terms": {"member": True, "restricted": False},
                                "sentence_ids": [member],
                            },
                        }
                    ],
                    "barriers": [
                        {
                            "key": "restricted",
                            "when": {
                                "action": "edit",
                                "terms": {"restricted": True},
                                "sentence_ids": [barrier],
                            },
                            "scope": {
                                "kind": "grants",
                                "grant_keys": ["member"],
                                "sentence_ids": [barrier],
                            },
                            "clearances": [
                                {
                                    "action": "edit",
                                    "terms": {"approved": True},
                                    "sentence_ids": [clearance],
                                }
                            ],
                        }
                    ],
                    "context": {},
                    "unresolved": {},
                }
            ],
        }
    )
    receipt = check.inspect_reply(raw, packet)
    (finding,) = receipt.pop("clearance_checks")
    assert receipt == reader.decode(raw, packet)
    assert receipt["status"] == "accepted"
    assert receipt["reply_sha256"] == digest(raw)
    assert finding["status"] == "no_eligible_grant"
    assert finding["sentence_ids"] == {
        "barrier": [barrier],
        "scope": [barrier],
        "clearance": [clearance],
    }
    span = receipt["source_spans"][clearance]
    assert source[span["start"] : span["end"]] == CLEARANCE
