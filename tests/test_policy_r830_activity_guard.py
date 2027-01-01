"""Source-bound correction of omitted activity requirements."""

from copy import deepcopy

import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r814_structured_review as structured
from bench.policy_disagreement import r827_waiver_locator_review as prior
from bench.policy_disagreement import r830_activity_guard as guard
from bench.policy_disagreement.study import digest, stable
from bench.policy_disagreement.witness import cedar_domain


def _grant(citations, suspended=None):
    return {
        "when": {
            "action": "read",
            "terms": {
                "approved": None,
                "member": None,
                "owner": True,
                "restricted": True,
                "suspended": suspended,
            },
            "sentence_ids": citations,
        }
    }


def _activity(sentence, *, required, action="read"):
    return {
        "sentence_id": sentence,
        "phrase": "Suspended owners" if required else "Active owners",
        "action": action,
        "suspended": required,
    }


def _issued(source, grants):
    frame = {"grants": grants, "barriers": [], "waivers": [], "unresolved": []}
    return (
        stable({"response": {"status": "reviewed", "frame": frame}}),
        structured.packet(source, "reviewer-1", "a" * 32),
    )


def _case(*, required=False, submitted=None, action="read"):
    subject = "Suspended owners" if required else "Active owners"
    source = f"{subject} may read sealed records."
    (sentence,) = reader.sentence_inventory(source)
    declarations = {
        "source_sha256": digest(source.encode()),
        "grants": [_activity(sentence, required=required, action=action)],
    }
    raw, issued = _issued(source, [_grant([sentence], submitted)])
    return raw, issued, declarations


@pytest.mark.parametrize("required", [False, True])
def test_admit_preserves_receipt_and_certifies_only_the_omitted_activity(required):
    raw, issued, declarations = _case(required=required)
    admitted, _ = prior.admit(raw, issued)
    result = guard.admit(raw, issued, declarations=declarations)
    assert {key: result[key] for key in admitted} == admitted
    certificate = result["activity_guard"]
    assert certificate["status"] == "applied"
    assert certificate["original_admission_sha256"] == digest(stable(admitted))
    assert certificate["original_enumeration_sha256"] == digest(stable(admitted["enumeration"]))
    candidate = guard.effective_enumeration(result)
    assert certificate["enumeration_sha256"] == digest(stable(candidate))

    (before,) = admitted["enumeration"]["alternatives"]
    (after,) = candidate["alternatives"]
    expected = [
        i
        for i, row in enumerate(cedar_domain().rows)
        if (row["owner"] and row["restricted"] and not row["edit"] and row["suspended"] != required)
    ]
    assert [
        i for i, (old, new) in enumerate(zip(before, after, strict=True)) if old != new
    ] == expected
    assert all(before[i] == "1" and after[i] == "0" for i in expected)
    (change,) = certificate["changes"]
    assert change["removed_permits"] == expected

    (old_reading,) = admitted["enumeration"]["alternatives"][before]["readings"]
    (new_reading,) = candidate["alternatives"][after]["readings"]
    corrected = deepcopy(old_reading)
    corrected["reading"]["grants"][0]["when"]["terms"]["suspended"] = required
    assert new_reading == corrected


@pytest.mark.parametrize(
    ("submitted", "action", "state"),
    [(False, "read", "matched"), (True, "read", "conflicting"), (None, "edit", "action_mismatch")],
)
def test_unchanged_activity_keeps_the_original_enumeration(submitted, action, state):
    raw, issued, declarations = _case(submitted=submitted, action=action)
    result = guard.admit(raw, issued, declarations=declarations)
    certificate = result["activity_guard"]
    assert certificate["status"] == "unchanged"
    assert certificate["diagnostic"]["observations"][0]["state"] == state
    assert "enumeration" not in certificate
    assert guard.effective_enumeration(result) == result["enumeration"]


def test_independent_grant_preserves_permits_and_conflict_blocks_an_amendment():
    source = "Active owners may read sealed records. Suspended owners may read sealed records."
    first, second = reader.sentence_inventory(source)
    declarations = {
        "source_sha256": digest(source.encode()),
        "grants": [_activity(first, required=False), _activity(second, required=True)],
    }
    raw, issued = _issued(source, [_grant([first]), _grant([second], True)])
    guarded = guard.admit(raw, issued, declarations=declarations)
    assert guard.effective_enumeration(guarded)["alternatives"].keys() == (
        guarded["enumeration"]["alternatives"].keys()
    )
    (change,) = guarded["activity_guard"]["changes"]
    assert change["removed_permits"] == []
    assert change["amended_grants"][0]["violating_profiles"]

    conflicting, _ = _issued(source, [_grant([first]), _grant([second], False)])
    blocked = guard.admit(conflicting, issued, declarations=declarations)
    assert blocked["activity_guard"]["status"] == "blocked"
    assert blocked["activity_guard"]["changes"] == []
    assert guard.effective_enumeration(blocked) == blocked["enumeration"]


def test_unavailable_receipt_and_stale_source_declarations():
    _, issued, declarations = _case()
    admitted = {"status": "missing", "transport_status": "timeout"}
    result = guard.apply(issued["source"], declarations, admitted)
    assert result["activity_guard"]["diagnostic"]["status"] == "unavailable"
    assert result["transport_status"] == "timeout"
    assert guard.effective_enumeration(result) == {"status": "missing", "alternatives": {}}
    with pytest.raises(ValueError, match="different source"):
        guard.apply(issued["source"] + " ", declarations, admitted)


@pytest.mark.parametrize("tamper", ["original", "candidate"])
def test_effective_enumeration_rejects_tampered_receipts(tamper):
    raw, issued, declarations = _case()
    result = guard.admit(raw, issued, declarations=declarations)
    if tamper == "original":
        result["status"] = "tampered"
    else:
        result["activity_guard"]["enumeration"]["alternatives"].clear()
    with pytest.raises(ValueError, match="certificate differs"):
        guard.effective_enumeration(result)
