"""Activity diagnostics identify independently reviewed access grants."""

import json

import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r818_category_review as category_review
from bench.policy_disagreement import r821_activity_review as activity_review
from bench.policy_disagreement.study import digest, stable


def case(*, action="edit", declarations=None, restricted=None):
    source = "Active owners may edit unsealed records."
    (sentence_id,) = reader.sentence_inventory(source)
    if declarations is None:
        declarations = {
            "source_sha256": digest(source.encode()),
            "grants": [
                {
                    "sentence_id": sentence_id,
                    "phrase": "Active owners",
                    "action": "edit",
                    "suspended": False,
                }
            ],
        }
    terms = {
        "approved": None,
        "member": None,
        "owner": True,
        "restricted": restricted,
        "suspended": None,
    }
    raw = stable(
        {
            "response": {
                "status": "reviewed",
                "frame": {
                    "grants": [
                        {
                            "when": {
                                "action": action,
                                "terms": terms,
                                "sentence_ids": [sentence_id],
                            }
                        }
                    ],
                    "barriers": [],
                    "waivers": [],
                    "unresolved": [],
                },
            }
        }
    )
    issued = category_review.packet(
        source,
        "reviewer-1",
        "a" * 32,
        declarations={"source_sha256": digest(source.encode()), "grants": []},
    )
    return source, declarations, raw, issued, sentence_id


def test_activity_manifest_is_canonical_and_source_bound():
    source = "Owners may edit unsealed records. Members may edit sealed records."
    first, second = reader.sentence_inventory(source)
    declarations = {
        "source_sha256": digest(source.encode()),
        "grants": [
            {
                "sentence_id": second,
                "phrase": "sealed records",
                "action": "edit",
                "suspended": True,
            },
            {
                "sentence_id": first,
                "phrase": "unsealed records",
                "action": "edit",
                "suspended": False,
            },
        ],
    }
    checked = activity_review.checked_declarations(source, declarations)
    assert [item["sentence_id"] for item in checked["grants"]] == sorted([first, second])
    with pytest.raises(ValueError, match="different source"):
        activity_review.checked_declarations(source + " ", declarations)


def test_independent_grant_gets_a_diagnostic_without_changing_category_result():
    source, declarations, raw, issued, sentence_id = case()
    baseline, baseline_compiled = category_review.admit(raw, issued)
    result, compiled = activity_review.admit(raw, issued, declarations=declarations)

    assert {key: value for key, value in result.items() if key != "activity_diagnostic"} == baseline
    assert (compiled is None) == (baseline_compiled is None)
    diagnostic = result["activity_diagnostic"]
    assert diagnostic["status"] == "checked"
    assert diagnostic["declarations_sha256"] == digest(stable(declarations))
    observation = diagnostic["observations"][0]
    assert observation["sentence_id"] == sentence_id
    assert observation["action"] == "edit"
    assert observation["required_suspended"] is False
    assert observation["state"] == "omitted"
    assert observation["grant"] == "grant/1"
    assert observation["violating_profiles"]
    assert observation["witness"]["suspended"] is True
    assert len(observation["binding_sha256"]) == 64


def test_other_grant_can_preserve_aggregate_decision_while_route_omission_is_found():
    source = "Active owners may edit sealed records. Suspended owners may edit sealed records."
    first, second = reader.sentence_inventory(source)
    declarations = {
        "source_sha256": digest(source.encode()),
        "grants": [
            {"sentence_id": first, "phrase": "Active owners", "action": "edit", "suspended": False}
        ],
    }
    empty_categories = {"source_sha256": digest(source.encode()), "grants": []}
    issued = category_review.packet(source, "reviewer-1", "c" * 32, declarations=empty_categories)

    def terms(suspended=None):
        return {
            "approved": None,
            "member": None,
            "owner": True,
            "restricted": True,
            "suspended": suspended,
        }

    raw = stable(
        {
            "response": {
                "status": "reviewed",
                "frame": {
                    "grants": [
                        {"when": {"action": "edit", "terms": terms(), "sentence_ids": [first]}},
                        {
                            "when": {
                                "action": "edit",
                                "terms": terms(True),
                                "sentence_ids": [second],
                            }
                        },
                    ],
                    "barriers": [],
                    "waivers": [],
                    "unresolved": [],
                },
            }
        }
    )
    baseline, _ = category_review.admit(raw, issued)
    result, _ = activity_review.admit(raw, issued, declarations=declarations)

    repaired = json.loads(raw)
    repaired["response"]["frame"]["grants"][0]["when"]["terms"]["suspended"] = False
    repaired_result, _ = category_review.admit(stable(repaired), issued)

    assert result["status"] == baseline["status"] == "complete"
    assert result["enumeration"] == baseline["enumeration"]
    assert set(result["enumeration"]["alternatives"]) == set(
        repaired_result["enumeration"]["alternatives"]
    )
    observation = result["activity_diagnostic"]["observations"][0]
    assert observation["state"] == "omitted"
    assert observation["grant"] == "grant/1"


def test_scoped_barrier_alone_masks_omitted_activity_condition():
    source = "Active owners may read sealed records. Suspended owners are barred from that grant."
    grant_id, barrier_id = reader.sentence_inventory(source)

    def condition(action, sentence_id, **terms):
        values = {
            "approved": None,
            "member": None,
            "owner": None,
            "restricted": None,
            "suspended": None,
        }
        values.update(terms)
        return {"action": action, "terms": values, "sentence_ids": [sentence_id]}

    target = {
        "kind": "direct",
        "rules": [{"sentence_id": grant_id, "occurrence": None}],
        "evidence": {
            "sentence_ids": [barrier_id],
            "reason": "The restriction applies to the read grant.",
        },
    }
    frame = {
        "grants": [{"when": condition("read", grant_id, owner=True, restricted=True)}],
        "barriers": [
            {
                "when": condition("read", barrier_id, restricted=True, suspended=True),
                "scope": {"kind": "local", "target": target},
            }
        ],
        "waivers": [],
        "unresolved": [],
    }
    raw = stable({"response": {"status": "reviewed", "frame": frame}})
    activity = {
        "source_sha256": digest(source.encode()),
        "grants": [
            {
                "sentence_id": grant_id,
                "phrase": "Active owners",
                "action": "read",
                "suspended": False,
            }
        ],
    }
    categories = {"source_sha256": digest(source.encode()), "grants": []}
    issued = category_review.packet(source, "reviewer-1", "d" * 32, declarations=categories)

    result, _ = activity_review.admit(raw, issued, declarations=activity)
    assert result["status"] == "complete"
    observation = result["activity_diagnostic"]["observations"][0]
    assert observation["state"] == "masked_omitted"
    assert observation["violating_profiles"] == []
    assert observation["witness"] is None


def test_scoped_barrier_clearance_reopens_the_omitted_activity_route():
    source = (
        "Active owners may read sealed records. Suspended owners are barred from that grant. "
        "Temporary approval waives that restriction."
    )
    grant_id, barrier_id, clearance_id = reader.sentence_inventory(source)

    def condition(sentence_id, **terms):
        values = {
            "approved": None,
            "member": None,
            "owner": None,
            "restricted": None,
            "suspended": None,
        }
        values.update(terms)
        return {"action": "read", "terms": values, "sentence_ids": [sentence_id]}

    scope = {
        "kind": "direct",
        "rules": [{"sentence_id": grant_id, "occurrence": None}],
        "evidence": {
            "sentence_ids": [barrier_id],
            "reason": "The restriction applies to the read grant.",
        },
    }
    waiver_target = {
        "kind": "direct",
        "rules": [{"sentence_id": barrier_id, "occurrence": None}],
        "evidence": {
            "sentence_ids": [clearance_id],
            "reason": "Temporary approval waives that restriction.",
        },
    }
    frame = {
        "grants": [{"when": condition(grant_id, owner=True, restricted=True)}],
        "barriers": [
            {
                "when": condition(barrier_id, restricted=True, suspended=True),
                "scope": {"kind": "local", "target": scope},
            }
        ],
        "waivers": [{"when": condition(clearance_id, approved=True), "target": waiver_target}],
        "unresolved": [],
    }
    raw = stable({"response": {"status": "reviewed", "frame": frame}})
    activity = {
        "source_sha256": digest(source.encode()),
        "grants": [
            {
                "sentence_id": grant_id,
                "phrase": "Active owners",
                "action": "read",
                "suspended": False,
            }
        ],
    }
    categories = {"source_sha256": digest(source.encode()), "grants": []}
    issued = category_review.packet(source, "reviewer-1", "e" * 32, declarations=categories)

    result, _ = activity_review.admit(raw, issued, declarations=activity)
    assert result["status"] == "complete"
    observation = result["activity_diagnostic"]["observations"][0]
    assert observation["state"] == "omitted"
    assert observation["violating_profiles"]
    assert observation["witness"]["approved"] is True


def test_action_mismatch_and_explicit_opposite_are_reported():
    _, declarations, raw, issued, _ = case(action="read")
    result, _ = activity_review.admit(raw, issued, declarations=declarations)
    assert result["activity_diagnostic"]["observations"][0]["state"] == "action_mismatch"

    _, declarations, raw, issued, _ = case(restricted=False)
    response = json.loads(raw)
    response["response"]["frame"]["grants"][0]["when"]["terms"]["suspended"] = True
    result, _ = activity_review.admit(stable(response), issued, declarations=declarations)
    assert result["activity_diagnostic"]["observations"][0]["state"] == "conflicting"


def test_invalid_raw_preserves_original_failure_and_discloses_unavailable_diagnostic():
    _, declarations, _, issued, _ = case()
    raw = b'{"response":'
    baseline, _ = category_review.admit(raw, issued)
    result, compiled = activity_review.admit(raw, issued, declarations=declarations)
    assert compiled is None
    assert {key: value for key, value in result.items() if key != "activity_diagnostic"} == baseline
    assert result["activity_diagnostic"]["status"] == "unavailable"
    assert result["activity_diagnostic"]["observations"] == []


def test_empty_activity_declarations_are_explicitly_disclosed():
    source, _, raw, issued, _ = case()
    empty = {"source_sha256": digest(source.encode()), "grants": []}
    result, _ = activity_review.admit(raw, issued, declarations=empty)
    assert result["activity_diagnostic"]["status"] == "no_declarations"
    assert result["activity_diagnostic"]["declarations_sha256"] == digest(stable(empty))
