import json

import pytest
from app.dsl.ast import BOOL, SymbolDecl

from bench.policy_disagreement.authoring import (
    Citation,
    Contract,
    admit,
    clauses_for,
    correction_packet,
    recover_json,
    resolve,
    retain_correction,
)

PACKET = "a" * 64
AUTHOR = "isolated-test"
SOURCE = {"section": "α first paragraph.\r\n\r\nAccess depends on membership.\nRepeated xx xx.\n"}


def submission(expression, excerpt="Access depends on membership."):
    return json.dumps(
        {
            "author": AUTHOR,
            "packet_sha256": PACKET,
            "status": "translated",
            "fragment": {
                "decision": {
                    "target": "allowed",
                    "expression": expression,
                    "citations": [{"clause_id": "section:p0002", "excerpt": excerpt}],
                }
            },
        }
    ).encode()


def test_citations_resolve_in_the_named_clause_at_original_character_offsets():
    clauses = clauses_for(SOURCE)
    offset = resolve(Citation(clause_id="section:p0002", excerpt="Access depends"), clauses, SOURCE)
    assert SOURCE["section"][offset.start : offset.end] == "Access depends"
    assert offset.start == SOURCE["section"].index("Access")
    with pytest.raises(ValueError, match="ambiguous"):
        resolve(Citation(clause_id="section:p0002", excerpt="xx"), clauses, SOURCE)
    with pytest.raises(ValueError, match="absent"):
        resolve(Citation(clause_id="section:p0001", excerpt="Access"), clauses, SOURCE)


@pytest.mark.parametrize(
    ("raw", "operation"),
    [
        (b'{"test":true}}', "single_extra_object_close"),
        (b'{"test":true,}', "single_trailing_comma"),
        (b'```json\n{"test":true}\n```', "single_json_code_fence"),
    ],
)
def test_one_formatting_correction_preserves_the_object(raw, operation):
    repaired, observed = recover_json(raw)
    assert json.loads(repaired) == {"test": True}
    assert observed == operation


@pytest.mark.parametrize(
    "raw",
    [
        b'{"test":true} {"test":false}',
        b'{"test":true',
        b'{"test":true,"test":false}',
        b'{"test":[1,],}',
        b'{"test":NaN}',
    ],
)
def test_ambiguous_or_multi_edit_json_is_rejected(raw):
    with pytest.raises(ValueError):
        recover_json(raw)


def test_host_binds_target_and_retains_one_separate_correction():
    contract = Contract(
        "demo",
        SOURCE,
        (SymbolDecl(symbol_id="member", name="member", description="Membership", sort=BOOL),),
        "allowed",
        "Access decision",
    )
    first = admit(contract, submission({"op": "ref", "symbol_id": "suspended"}), PACKET, AUTHOR)
    assert first["status"] == "invalid"
    feedback = correction_packet(contract.packet(), first)
    assert feedback["correction"]["first_response_sha256"] == first["original"]["sha256"]
    assert "suspended" in feedback["correction"]["validation_error"]

    second = admit(
        contract, submission({"op": "ref", "symbol_id": "member"}) + b"}", PACKET, AUTHOR
    )
    assert second["status"] == "accepted"
    assert second["syntax_repair"]["operation"] == "single_extra_object_close"
    completed = retain_correction(first, second)
    assert completed["original"] == first["original"]
    assert completed["correction"]["original"] != first["original"]
    assert completed["correction"]["module"]["rules"][0]["rule_id"] == "rule_001"
    assert completed["final_status"] == "accepted"
    with pytest.raises(ValueError, match="one correction"):
        correction_packet(contract.packet(), completed)
