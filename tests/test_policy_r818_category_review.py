"""Explicit operator declarations fill only matching Cedar grant categories."""

import json
import shutil

import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r818_category_capture as category_capture
from bench.policy_disagreement import r818_category_review as category_review
from bench.policy_disagreement.study import digest, stable


def case(*, declarations=None, restricted=None):
    source = "Owners may read unsealed records. Members may read sealed records."
    first, second = reader.sentence_inventory(source)
    if declarations is None:
        declarations = {
            "source_sha256": digest(source.encode()),
            "grants": [
                {"sentence_id": first, "phrase": "unsealed records", "restricted": False},
                {"sentence_id": second, "phrase": "sealed records", "restricted": True},
            ],
        }

    def response_terms(attribute, reviewed_restricted):
        return {
            "approved": None,
            "member": True if attribute == "member" else None,
            "owner": True if attribute == "owner" else None,
            "restricted": reviewed_restricted,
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
                                "action": "read",
                                "terms": response_terms("owner", restricted),
                                "sentence_ids": [first],
                            }
                        },
                        {
                            "when": {
                                "action": "read",
                                "terms": response_terms("member", None),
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
    issued = category_review.packet(source, "reviewer-1", "a" * 32, declarations=declarations)
    return source, declarations, raw, issued


def test_explicit_declarations_fill_only_the_cited_grants_and_bind_original_hashes():
    source, declarations, raw, issued = case()
    result, compiled = category_review.admit(raw, issued)

    assert result["status"] == "complete"
    assert compiled is not None
    assert result["response_sha256"] == digest(raw)
    assert result["packet_sha256"] == digest(stable(issued))
    assert result["category_declarations_sha256"] == digest(stable(declarations))
    grounding = result["category_grounding"]
    assert grounding["original_status"] == "complete"
    assert grounding["grounded_response_sha256"] != digest(raw)
    assert grounding["bindings"] == [
        {
            "grant": "grant/1",
            "sentence_ids": ["source:p0001.s01"],
            "restricted": False,
            "reviewed_restricted": None,
        },
        {
            "grant": "grant/2",
            "sentence_ids": ["source:p0001.s02"],
            "restricted": True,
            "reviewed_restricted": None,
        },
    ]


@pytest.mark.parametrize("restricted", [True, False])
def test_explicit_reviewed_category_must_agree_with_operator_declaration(restricted):
    _, _, raw, issued = case(restricted=restricted)
    result, compiled = category_review.admit(raw, issued)

    if restricted:
        assert result["status"] == "incomplete"
        assert result["enumeration"]["alternatives"] == {}
        assert result["category_grounding"]["issues"][0]["reason"] == (
            "review_conflicts_with_category_declaration"
        )
        assert compiled is None
    else:
        assert result["status"] == "complete"
        assert compiled is not None
        assert result["category_grounding"]["bindings"][0]["reviewed_restricted"] is False


def test_category_declaration_requires_exact_source_hash_and_phrase_boundary():
    source, declarations, _, _ = case()
    with pytest.raises(ValueError, match="different source"):
        category_review.checked_declarations(source + " ", declarations)

    declarations["grants"][0]["phrase"] = "sealed"
    with pytest.raises(ValueError, match="phrase is absent"):
        category_review.checked_declarations(source, declarations)


def test_duplicate_and_non_boolean_declarations_fail_closed():
    source, declarations, _, _ = case()
    declarations["grants"].append(declarations["grants"][0])
    with pytest.raises(ValueError, match="duplicate category declaration"):
        category_review.checked_declarations(source, declarations)

    declarations["grants"] = [
        {"sentence_id": "policy.s01", "phrase": "unsealed records", "restricted": 0}
    ]
    with pytest.raises(ValueError):
        category_review.checked_declarations(source, declarations)


def test_missing_declared_grant_anchor_holds_without_alternatives():
    source, declarations, raw, issued = case()
    declarations["grants"] = [
        {
            "sentence_id": "source:p0001.s02",
            "phrase": "sealed records",
            "restricted": True,
        }
    ]
    response = json.loads(raw)
    response["response"]["frame"]["grants"] = response["response"]["frame"]["grants"][:1]
    raw = stable(response)
    issued = category_review.packet(source, "reviewer-1", "a" * 32, declarations=declarations)
    result, compiled = category_review.admit(raw, issued)

    assert result["status"] == "incomplete"
    assert result["enumeration"]["alternatives"] == {}
    assert result["category_grounding"]["issues"] == [
        {"reason": "declared_grant_missing", "sentence_ids": ["source:p0001.s02"]}
    ]
    assert compiled is None


def test_category_declaration_cited_by_multiple_grants_is_ambiguous():
    source, declarations, raw, _ = case()
    declarations["grants"] = declarations["grants"][:1]
    response = json.loads(raw)
    response["response"]["frame"]["grants"][1]["when"]["sentence_ids"] = [
        "source:p0001.s01",
        "source:p0001.s02",
    ]
    issued = category_review.packet(source, "reviewer-1", "a" * 32, declarations=declarations)
    result, compiled = category_review.admit(stable(response), issued)

    assert result["status"] == "incomplete"
    assert result["enumeration"]["alternatives"] == {}
    assert any(
        issue["reason"] == "declared_grant_ambiguous"
        for issue in result["category_grounding"]["issues"]
    )
    assert compiled is None


def test_category_declaration_on_secondary_grant_citation_is_held():
    source, declarations, raw, _ = case()
    declarations["grants"] = declarations["grants"][:1]
    response = json.loads(raw)
    response["response"]["frame"]["grants"][0]["when"]["sentence_ids"] = [
        "source:p0001.s02",
        "source:p0001.s01",
    ]
    issued = category_review.packet(source, "reviewer-1", "a" * 32, declarations=declarations)
    result, compiled = category_review.admit(stable(response), issued)

    assert result["status"] == "incomplete"
    assert result["enumeration"]["alternatives"] == {}
    assert any(
        issue["reason"] == "category_declaration_requires_unique_grant_anchor"
        for issue in result["category_grounding"]["issues"]
    )
    assert compiled is None


def test_packet_declaration_tampering_is_rejected_and_invalid_raw_is_retained():
    _, _, raw, issued = case()
    with pytest.raises(ValueError, match="packet changed"):
        category_review.admit(raw, issued | {"instructions": issued["instructions"] + " changed"})

    result, compiled = category_review.admit(b'{"response":', issued)
    assert result["status"] == "invalid_json"
    assert result["response_sha256"] == digest(b'{"response":')
    assert compiled is None
    assert "category_grounding" not in result


def test_registered_capture_allows_replay_relocation_but_rejects_sidecar_tampering(tmp_path):
    source, declarations, _, _ = case()
    capture = tmp_path / "capture"
    category_capture.prepare(capture, source, declarations)
    category_capture.registered(capture)

    relocated = tmp_path / "relocated"
    shutil.copytree(capture, relocated)
    category_capture.registered(relocated)
    with pytest.raises(ValueError, match="dispatch requires"):
        category_capture.registered(relocated, dispatch=True)

    declaration_path = relocated / category_capture.DECLARATIONS_FILE
    declaration_path.write_bytes(declaration_path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="sidecar changed"):
        category_capture.registered(relocated)


def test_registered_capture_rejects_a_missing_slot_packet(tmp_path):
    source, declarations, _, _ = case()
    capture = tmp_path / "capture"
    category_capture.prepare(capture, source, declarations)
    slot = sorted(capture.glob("reviewer-*"))[0]
    (slot / "packet.json").unlink()

    with pytest.raises((FileNotFoundError, ValueError)):
        category_capture.registered(capture)


def test_category_grounding_composes_with_certified_direct_waiver_normalization():
    source = (
        "Owners may read sealed records. Reading a sealed record is prohibited. "
        "Temporary approval waives that restriction."
    )
    grant_id, barrier_id, waiver_id = reader.sentence_inventory(source)

    def condition(action, terms, sentence_id):
        values = {
            "approved": None,
            "member": None,
            "owner": None,
            "restricted": None,
            "suspended": None,
        }
        values.update(terms)
        return {"action": action, "terms": values, "sentence_ids": [sentence_id]}

    def direct_target(rule_id, evidence_id, reason):
        return {
            "kind": "direct",
            "rules": [{"sentence_id": rule_id, "occurrence": None}],
            "evidence": {"sentence_ids": [evidence_id], "reason": reason},
        }

    raw = stable(
        {
            "response": {
                "status": "reviewed",
                "frame": {
                    "grants": [{"when": condition("read", {"owner": True}, grant_id)}],
                    "barriers": [
                        {
                            "when": condition(
                                "read", {"restricted": True, "approved": False}, barrier_id
                            ),
                            "scope": {
                                "kind": "local",
                                "target": direct_target(
                                    grant_id,
                                    barrier_id,
                                    "The restriction applies to the read grant.",
                                ),
                            },
                        }
                    ],
                    "waivers": [
                        {
                            "when": condition("read", {"approved": True}, waiver_id),
                            "target": direct_target(
                                barrier_id,
                                waiver_id,
                                "Temporary approval waives the restriction.",
                            ),
                        }
                    ],
                    "unresolved": [],
                },
            }
        }
    )
    declarations = {
        "source_sha256": digest(source.encode()),
        "grants": [
            {
                "sentence_id": grant_id,
                "phrase": "sealed records",
                "restricted": True,
            }
        ],
    }
    issued = category_review.packet(source, "reviewer-1", "b" * 32, declarations=declarations)

    result, compiled = category_review.admit(raw, issued)

    assert result["status"] == "complete"
    assert result["response_sha256"] == digest(raw)
    assert result["category_grounding"]["grounded_response_sha256"] != digest(raw)
    assert result["normalization"]["original_status"] == "empty"
    assert result["normalization"]["original_semantic_reply_sha256"]
    assert result["normalization"]["normalized_response_sha256"]
    assert result["normalization"]["certificates"]
    assert compiled is not None
    assert compiled.frame.model_dump(mode="json")["grants"][0]["when"]["terms"]["restricted"]
