"""Exercise opt-in direct packets through the first-reply collector."""

import json

import pytest

from bench.portfolio_case_records import INSTRUCTION
from bench.portfolio_corpus_planning import pack
from bench.portfolio_direct_contract import APPLICABILITY_CHECK_PROMPT, DECOMPOSITION_ROLE, POLARITY_CHECK_PROMPT, SCOPE_CHECK_PROMPT, prepare, request, unpack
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


def test_decomposition_changes_only_the_checked_components_and_instruction():
    components = ["When an application opens", "Which form is required"]
    plain = request(CASE, POLICY)
    treated = request(CASE, POLICY, question_components=components)
    assert treated["schema"] == plain["schema"]
    assert treated["inputs"] == plain["inputs"] | {"question_components": components}
    batch, = pack([{"role": DECOMPOSITION_ROLE, "case_id": "a", "request": treated}], 1,
                  30_000, case_records=True)["batches"]
    wire = batch["wire"].encode()
    rid, = batch["members"]
    raw = _reply(rid, policy_id(POLICY), POLICY)
    assert collect_batch("direct", batch["members"], wire, raw)["cases"]["a"]["status"] == "valid"
    packed = json.loads(wire.removeprefix(INSTRUCTION))
    del packed["rows"][0]["request"]["inputs"]["question_components"]
    with pytest.raises(ValueError, match="missing its question components"):
        unpack(INSTRUCTION + canonical(packed))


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


@pytest.mark.parametrize(("source", "quote", "scenario", "repaired"), [
    ("p-incorrect", POLICY, CASE["scenario"], True),
    ("p-incorrect", "Applications  open on 1 May.", CASE["scenario"], False),
    ("p-incorrect", POLICY, POLICY, False),
    ("p-incorrect", "Include the receipt.", CASE["scenario"], False),
    ("excerpt", POLICY, CASE["scenario"], False),
    ("unknown", POLICY, CASE["scenario"], False),
])
def test_unknown_primary_id_repair_requires_an_exclusive_exact_primary_span(source, quote, scenario, repaired):
    batch, = prepare({"a": CASE | {"scenario": scenario}}, {"primary": POLICY})["batches"]
    wire, members = batch["wire"].encode(), batch["members"]
    identity, = members
    reply = _reply(identity, source, quote)
    assert collect_batch("direct", members, wire, reply)["cases"]["a"]["status"] == "schema_invalid"
    row = collect_batch("direct", members, wire, reply, rebind_primary_id=True)["cases"]["a"]
    if repaired:
        assert row["status"] == "valid"
        assert row["surface"]["answer"] == "yes"
        assert row["surface"]["evidence"] == {"source": policy_id(POLICY), "quote": quote}
        assert row["citation_rebind"] == {"method": "unique_primary_source", "submitted_source": source}
    else:
        assert row == {"status": "schema_invalid", "surface": None}


def test_unknown_primary_id_repair_refuses_two_overlapping_exact_spans():
    policy = "bananana"
    batch, = prepare({"a": CASE}, {"primary": policy})["batches"]
    identity, = batch["members"]
    reply = _reply(identity, "p-incorrect", "anana")
    rows = collect_batch("direct", batch["members"], batch["wire"].encode(), reply,
                         rebind_primary_id=True)["cases"]
    assert rows["a"] == {"status": "schema_invalid", "surface": None}


@pytest.mark.parametrize(("option", "prompt"), [
    ("with_scope_check", SCOPE_CHECK_PROMPT), ("with_applicability_check", APPLICABILITY_CHECK_PROMPT),
    ("with_polarity_check", POLARITY_CHECK_PROMPT),
])
def test_optional_check_prompt_is_pinned_inside_the_ordinary_direct_packet(option, prompt):
    usual = request(CASE, POLICY)
    flags = {option: True}
    checked = request(CASE, POLICY, **flags)
    assert checked == usual | {"instruction": usual["instruction"] + "\n\n" + prompt}
    batch, = prepare({"a": CASE}, {"primary": POLICY}, **flags)["batches"]
    wire, members = batch["wire"].encode(), batch["members"]
    identity, = members
    assert unpack(wire)[identity] == usual["inputs"]
    reply = _reply(identity, policy_id(POLICY), POLICY)
    assert collect_batch("direct", members, wire, reply)["cases"]["a"]["status"] == "valid"
    payload = json.loads(wire.removeprefix(INSTRUCTION))
    instruction_id = payload["rows"][0]["request"]["instruction"]["$ref"]
    payload["instructions"][instruction_id] = usual["instruction"]
    with pytest.raises(ValueError, match="differs from its case contract"):
        unpack(INSTRUCTION + canonical(payload))
    with pytest.raises(ValueError, match="ordinary direct response schema"):
        request(CASE, POLICY, with_route_status=True, **flags)


def test_direct_check_prompts_cannot_be_combined():
    with pytest.raises(ValueError, match="choose one direct check prompt"):
        request(CASE, POLICY, with_scope_check=True, with_applicability_check=True)
