"""Exercise opt-in direct packets through the first-reply collector."""

import json

import pytest

from bench.portfolio_case_records import INSTRUCTION
from bench.portfolio_direct_contract import prepare, request
from bench.portfolio_fresh_selection import collect_batch
from bench.roadmap_full_inputs import canonical, digest, policy_id

POLICY = "Applications open on 1 May."
CASE = {
    "url": "primary",
    "question": "Can I apply in May?",
    "scenario": "I have filed the form.",
    "evidence": [{"candidate_id": "excerpt", "source_url": "supplement", "text": "Include the receipt."}],
}


def _reply(identity, source, quote):
    record = {"answer": "yes", "rationale": "The eligibility rule applies.", "gap": None,
              "evidence": {"source": source, "quote": quote}}
    return f"CASE {identity} ".encode() + canonical(record)


def test_packed_direct_contract_pins_each_citation_to_its_case():
    plain = CASE | {"evidence": []}
    batch, = prepare({"a": CASE, "b": CASE, "c": plain}, {"primary": POLICY})["batches"]
    wire, members = batch["wire"].encode(), batch["members"]
    supplemented, plain_id = (next(key for key, ids in members.items() if c in ids) for c in ("a", "c"))
    packed = json.loads(wire.removeprefix(INSTRUCTION))
    offered = {}
    for row in packed["rows"]:
        req = row["request"]
        schema = packed["schemas"][req["schema"]["$ref"]]
        offered[row["id"]] = schema["properties"]["evidence"]["anyOf"][0]["properties"]["source"]["enum"]
    assert offered == {supplemented: [policy_id(POLICY), "S", "excerpt"], plain_id: [policy_id(POLICY), "S"]}
    assert len(packed["policies"]) == 1
    assert "copy the exact policy_id value as source" in request(CASE, POLICY)["instruction"]

    reply = b"\n".join((_reply(supplemented, "excerpt", CASE["evidence"][0]["text"]),
                         _reply(plain_id, "excerpt", CASE["evidence"][0]["text"])))
    results = collect_batch("direct", members, wire, reply, rebind_citations=False)["cases"]
    assert results["a"] == results["b"]
    assert results["a"]["surface"]["evidence"]["source"] == "excerpt"
    assert results["c"] == {"status": "schema_invalid", "surface": None}

    reply = _reply(plain_id, "p" + digest(POLICY.encode()), POLICY)
    result = collect_batch("direct", members, wire, reply)["cases"]
    assert result["c"]["status"] == "schema_invalid"
    assert result["a"]["status"] == result["b"]["status"] == "missing"

    for source, quote in ((policy_id(POLICY), POLICY), ("S", CASE["scenario"])):
        result = collect_batch("direct", members, wire, _reply(plain_id, source, quote))["cases"]["c"]
        assert result["status"] == "valid"


def test_packed_direct_refuses_a_schema_from_another_case_or_incomplete_memberships():
    other = CASE | {"scenario": "The application is ready.", "evidence": []}
    batch, = prepare({"a": CASE, "b": other}, {"primary": POLICY})["batches"]
    wire, members = batch["wire"].encode(), batch["members"]
    with pytest.raises(ValueError, match="exact request IDs"):
        collect_batch("direct", {}, wire, None)
    packed = json.loads(wire.removeprefix(INSTRUCTION))
    first, second = packed["rows"]
    first["request"]["schema"] = second["request"]["schema"]
    with pytest.raises(ValueError, match="differs from its case contract"):
        collect_batch("direct", members, INSTRUCTION + canonical(packed), None)


@pytest.mark.parametrize("reserved", ["S", policy_id(POLICY), ""])
def test_packed_direct_rejects_ambiguous_source_ids(reserved):
    changed = CASE | {"evidence": [CASE["evidence"][0] | {"candidate_id": reserved}]}
    with pytest.raises(ValueError, match="nonempty and distinct"):
        prepare({"a": changed}, {"primary": POLICY})
