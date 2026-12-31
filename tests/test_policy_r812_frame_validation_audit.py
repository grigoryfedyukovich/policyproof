from collections import Counter

import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as legacy
from bench.policy_disagreement import r812_frame_validation_audit as audit

SOURCE = (
    "Members may edit. "
    "Owners may edit. "
    "Suspension disables one editing grant. "
    "Approval clears that restriction. "
    "The security committee reviews access."
)
INVENTORY = reader.sentence_inventory(SOURCE)
MEMBERS, OWNERS, SUSPENSION, APPROVAL, CONTEXT = INVENTORY
UNKNOWN = "source:p0050.s01"


def condition(anchor, *, action="edit", **terms):
    return {"action": action, "terms": terms, "sentence_ids": [anchor]}


def proof(*anchors):
    return {"sentence_ids": list(anchors), "reason": "The cited phrase limits the target."}


def basic_frame():
    return {
        "grants": [
            {"key": "member", "when": condition(MEMBERS, member=True)},
            {"key": "owner", "when": condition(OWNERS, owner=True)},
        ],
        "barriers": [
            {
                "key": "suspension",
                "when": condition(SUSPENSION, suspended=True),
                "scope": {"kind": "reference", "reference": "restricted-grant"},
            }
        ],
        "waivers": [{"when": condition(APPROVAL, approved=True), "reference": "cleared-barrier"}],
        "references": {
            "restricted-grant": {
                "kind": "grant",
                "sentence_ids": [SUSPENSION],
                "single_target": proof(SUSPENSION),
                "excludes": {legacy.GLOBAL: proof(SUSPENSION)},
            },
            "cleared-barrier": {"kind": "barrier", "sentence_ids": [APPROVAL]},
        },
    }


def test_collects_every_namespace_problem_and_retains_source_graph():
    data = basic_frame()
    data["grants"].extend(
        [
            {"key": "member", "when": condition(MEMBERS, member=True)},
            {"key": legacy.GLOBAL, "when": condition(OWNERS, owner=True)},
        ]
    )
    data["barriers"].append(
        {
            "key": "member",
            "when": condition(SUSPENSION, suspended=True),
            "scope": {"kind": "reference", "reference": "absent"},
        }
    )
    data["waivers"].extend(
        [
            {"when": condition(APPROVAL, approved=True), "reference": "restricted-grant"},
            {"when": condition(APPROVAL, approved=True), "reference": "absent"},
        ]
    )
    data["references"]["cleared-barrier"]["kind"] = "grant"
    data["references"]["unused"] = {
        "kind": "barrier",
        "sentence_ids": [APPROVAL],
        "excludes": {"owner": proof(APPROVAL), "absent-key": proof(APPROVAL)},
    }
    data["unresolved"] = {UNKNOWN: "An unissued clause was cited."}
    report = audit.inspect(legacy.SourceFrame.model_validate(data), INVENTORY)
    assert Counter(finding["kind"] for finding in report["findings"]) == {
        "duplicate_rule_key": 1,
        "reserved_rule_key": 1,
        "cross_kind_rule_key": 1,
        "missing_reference_declaration": 1,
        "mixed_reference_kinds": 2,
        "wrong_reference_kind": 1,
        "unused_reference": 1,
        "invalid_exclusion_target": 2,
        "unresolved_source": 1,
        "unknown_sentence_id": 1,
        "missing_source_coverage": 1,
    }
    reference = report["references"]["restricted-grant"]
    assert reference["required_kinds"] == ["barrier", "grant"]
    assert reference["declaration"]["excludes"] == {legacy.GLOBAL: proof(SUSPENSION)}
    assert reference["sites"] == [
        {
            "path": ["barriers", 0, "scope", "reference"],
            "required_kind": "grant",
            "rule_key": "suspension",
            "rule_sentence_ids": [SUSPENSION],
        },
        {
            "path": ["waivers", 1, "reference"],
            "required_kind": "barrier",
            "rule_sentence_ids": [APPROVAL],
        },
    ]
    assert report["references"]["absent"]["declared_kind"] is None
    assert report["unresolved"] == {UNKNOWN: "An unissued clause was cited."}
    assert report["missing_sentences"] == [CONTEXT]
    assert report["binding_domains"] is None


def test_reports_duplicates_and_unknown_ids_in_each_independent_evidence_field():
    data = basic_frame()
    data["barriers"].append(
        {
            "key": "other",
            "when": condition(SUSPENSION, suspended=True),
            "scope": {"kind": "global", "sentence_ids": [SUSPENSION]},
        }
    )
    fields = {
        ("grants", 0, "when", "sentence_ids"): data["grants"][0]["when"],
        ("barriers", 0, "when", "sentence_ids"): data["barriers"][0]["when"],
        ("barriers", 1, "scope", "sentence_ids"): data["barriers"][1]["scope"],
        ("waivers", 0, "when", "sentence_ids"): data["waivers"][0]["when"],
        ("references", "restricted-grant", "sentence_ids"): data["references"]["restricted-grant"],
        ("references", "restricted-grant", "single_target", "sentence_ids"): data["references"][
            "restricted-grant"
        ]["single_target"],
        ("references", "restricted-grant", "excludes", legacy.GLOBAL, "sentence_ids"): data[
            "references"
        ]["restricted-grant"]["excludes"][legacy.GLOBAL],
    }
    for field in fields.values():
        field["sentence_ids"] *= 2
        field["sentence_ids"].append(UNKNOWN)
    frame = legacy.SourceFrame.model_validate(data)
    report = audit.inspect(frame, INVENTORY)
    paths = set(fields)
    assert {
        tuple(issue["path"])
        for issue in report["findings"]
        if issue["kind"] == "duplicate_citation"
    } == paths
    assert {
        tuple(issue["path"])
        for issue in report["findings"]
        if issue["kind"] == "unknown_sentence_id"
    } == paths
    normalized, changes = audit.deduplicate(frame)
    assert {tuple(change["path"]) for change in changes} == paths
    for change in changes:
        assert change["after"] == [change["before"][0], UNKNOWN]
    assert frame.model_dump(mode="json") == legacy.SourceFrame.model_validate(data).model_dump(
        mode="json"
    )
    remaining = audit.inspect(normalized, INVENTORY)
    assert Counter(issue["kind"] for issue in remaining["findings"]) == {
        "unknown_sentence_id": len(fields),
        "missing_source_coverage": 1,
    }
    assert audit.deduplicate(normalized) == (normalized, [])


def test_deduplicates_locally_without_resolving_a_dangling_link_or_open_clause():
    data = basic_frame()
    data["waivers"][0]["reference"] = "absent"
    data["waivers"][0]["when"]["sentence_ids"] = [APPROVAL, SUSPENSION, APPROVAL, SUSPENSION]
    data["unresolved"] = {SUSPENSION: "The identity is unknown."}
    frame = legacy.SourceFrame.model_validate(data)
    normalized, changes = audit.deduplicate(frame)
    assert changes == [
        {
            "path": ["waivers", 0, "when", "sentence_ids"],
            "before": [APPROVAL, SUSPENSION, APPROVAL, SUSPENSION],
            "after": [APPROVAL, SUSPENSION],
        },
    ]
    assert normalized.waivers[0].reference == "absent"
    assert normalized.references == frame.references
    assert normalized.unresolved == frame.unresolved
    assert normalized.waivers[0].when.sentence_ids == (APPROVAL, SUSPENSION)
    assert frame.waivers[0].when.sentence_ids == (APPROVAL, SUSPENSION, APPROVAL, SUSPENSION)


def test_normalization_revalidates_without_changing_executable_bindings():
    source = SOURCE.removesuffix(" The security committee reviews access.")
    clean = legacy.SourceFrame.model_validate(basic_frame())
    data = basic_frame()
    data["references"]["restricted-grant"]["sentence_ids"] = [SUSPENSION, SUSPENSION]
    duplicate = legacy.SourceFrame.model_validate(data)
    with pytest.raises(ValueError, match="target evidence must cite distinct source sentences"):
        legacy.enumerate_readings(source, duplicate)
    normalized, changes = audit.deduplicate(duplicate)
    assert len(changes) == 1
    assert normalized == clean
    assert legacy.enumerate_readings(source, normalized) == legacy.enumerate_readings(source, clean)


@pytest.mark.parametrize(
    ("exclude_barrier", "cause", "raw", "searched"),
    [
        (True, "empty_target_domains", 0, 0),
        (False, "jointly_incompatible_assignments", 2, 2),
    ],
)
def test_distinguishes_empty_target_domains_from_incompatible_joint_bindings(
    exclude_barrier, cause, raw, searched
):
    data = basic_frame()
    data["waivers"][0]["when"] = condition(APPROVAL, action="read", approved=True)
    if exclude_barrier:
        data["references"]["cleared-barrier"]["excludes"] = {"suspension": proof(APPROVAL)}
    frame = legacy.SourceFrame.model_validate(data)
    source = SOURCE.removesuffix(" The security committee reviews access.")
    diagnostics = audit.inspect(frame, reader.sentence_inventory(source))
    result = legacy.enumerate_readings(source, frame)
    summary = audit.binding_summary(diagnostics, result)
    assert summary["status"] == "empty"
    assert summary["empty_cause"] == cause
    assert summary["raw_assignments"] == raw
    assert summary["searched"] == searched
    assert summary["incompatible_assignments"] == searched
    if exclude_barrier:
        assert summary["empty_domains"] == ["cleared-barrier"]
        assert summary["incompatibilities"] == []
    else:
        assert summary["empty_domains"] == []
        assert summary["incompatibilities"] == [
            {
                "reference": "cleared-barrier",
                "target": "suspension",
                "reason": "waiver and barrier do not overlap on an eligible affected grant",
                "count": 2,
            }
        ]


def test_proof_only_citation_does_not_discharge_a_source_clause():
    data = basic_frame()
    data["references"]["restricted-grant"]["single_target"] = proof(SUSPENSION, CONTEXT)
    frame = legacy.SourceFrame.model_validate(data)
    result = audit.inspect(frame, INVENTORY)
    assert result["missing_sentences"] == [CONTEXT]
    assert result["findings"] == [
        {"kind": "missing_source_coverage", "path": [], "sentence_id": CONTEXT}
    ]
