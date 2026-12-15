import json

import pytest

from bench.portfolio_aggregate import Candidate, choose
from bench.portfolio_case_records import INSTRUCTION, parse_records, replay_legacy_records
from bench.portfolio_corpus_planning import pack
from bench.portfolio_fresh_selection import collect_batch, select
from bench.roadmap_full_inputs import batches, policy_id, validate


def test_frames_keep_independent_valid_siblings_and_quarantine_bad_rows():
    raw = (
        b'CASE a {"answer":"yes","rationale":"a literal } or \\n is not a boundary"}\n'
        b'CASE b {"answer":"no"\n'
        b'CASE c {"answer":"abstain"}\n'
        b'CASE c {"answer":\n'
        b'CASE e {"answer":"yes","answer":"no"}\n'
        b'CASE unknown {"answer":"no"}\n'
        b'CASE z {"answer":"no"}'
    )
    result = parse_records("abcdez", raw)
    assert {row["id"]: row["status"] for row in result["cases"]} == {
        "a": "present", "b": "invalid", "c": "ambiguous_duplicate",
        "d": "missing", "e": "invalid", "z": "present",
    }
    assert [row["id"] for row in result["quarantined"]] == ["unknown"]


def test_exact_escaped_footer_can_be_removed_only_from_the_last_review_frame():
    footer = rb"\n\nNext step test"
    first = b'CASE a {"valid":true}' + footer
    second = b'CASE b {"stage_dependency":"unsupported"}' + footer
    combined = first + b"\n" + second + b"\n"
    strict = parse_records(["a", "b"], combined)["cases"]
    assert [item["status"] for item in strict] == ["invalid", "invalid"]
    checked = parse_records(["a", "b"], combined, allow_escaped_review_footer=True)["cases"]
    assert [item["status"] for item in checked] == ["invalid", "present"]
    assert checked[1]["row"]["response"] == {"stage_dependency": "unsupported"}


@pytest.mark.parametrize("body", [
    rb'{"x":1}}\n\nNext step test',
    rb'{"x":1\n\nNext step test',
    rb'{"x":1,"x":2}\n\nNext step test',
    rb'{"x":1}{"x":2}\n\nNext step test',
    rb'{"x":1}\n\nNext step test.',
    rb'{"x":1}\n\nNext step test\nCASE other {"x":2}',
])
def test_footer_opt_in_keeps_other_trailing_data_and_bad_json_invalid(body):
    result, = parse_records(["a"], b"CASE a " + body, allow_escaped_review_footer=True)["cases"]
    assert result["status"] == "invalid"


def test_footer_text_inside_the_review_object_is_preserved():
    value = rb'{"reason":"the literal \\n\\nNext step test text"}'
    final, = parse_records(["a"], b"CASE a " + value + rb"\n\nNext step test",
                           allow_escaped_review_footer=True)["cases"]
    assert final["row"]["response"]["reason"] == r"the literal \n\nNext step test text"


def test_inline_reply_footer_repairs_only_the_final_complete_case_when_opted_in():
    first = b'CASE a {"answer":"yes"}**Next step** test'
    last = b'CASE b {"answer":"no"}**Next step** test.'
    strict = parse_records(["a", "b"], first + b"\n" + last)["cases"]
    assert [item["status"] for item in strict] == ["invalid", "invalid"]
    repaired = parse_records(["a", "b"], first + b"\n" + last, allow_inline_reply_footer=True)["cases"]
    assert [item["status"] for item in repaired] == ["invalid", "present"]
    assert repaired[1]["row"] == {"id": "b", "response": {"answer": "no"}, "framing_repair": "inline_reply_footer"}


@pytest.mark.parametrize("body", [
    b'{"x":1}}**Next step** test', b'{"x":1,"x":2}**Next step** test',
    b'{"x":1}{"x":2}**Next step** test', b'{"x":1}arbitrary**Next step** test',
])
def test_inline_footer_repair_does_not_salvage_malformed_or_ambiguous_contents(body):
    row, = parse_records(["a"], b"CASE a " + body, allow_inline_reply_footer=True)["cases"]
    assert row["status"] == "invalid"


def test_surplus_brace_repair_is_opt_in_and_preserves_valid_siblings():
    raw = 'CASE a {"detail":{"note":"text } é"}}} \t\nCASE b {"x":1}'.encode()
    assert [row["status"] for row in parse_records(["a", "b"], raw)["cases"]] == ["invalid", "present"]
    first, second = parse_records(["a", "b"], raw, allow_surplus_final_brace=True)["cases"]
    assert first["row"] == {
        "id": "a", "response": {"detail": {"note": "text } é"}}, "framing_repair": "surplus_final_brace",
    }
    assert second["row"] == {"id": "b", "response": {"x": 1}}


@pytest.mark.parametrize("body", [
    b'{"x":1', b'{"x":1}}}', b'{"x":1,"x":2}}', b'{"x":1}{"x":2}}', b'[]}',
    b'{"x":1}} suffix', b'{"x":1}}**Next step** test',
])
def test_surplus_brace_repair_does_not_salvage_other_damage(body):
    row, = parse_records(["a"], b"CASE a " + body,
                         allow_surplus_final_brace=True, allow_inline_reply_footer=True)["cases"]
    assert row["status"] == "invalid"


def test_surplus_brace_repair_does_not_resolve_duplicate_or_unregistered_ids():
    raw = b'CASE a {"x":1}}\nCASE a {"x":2}\nCASE other {"x":3}}'
    batch = parse_records(["a", "b"], raw, allow_surplus_final_brace=True)
    assert [row["status"] for row in batch["cases"]] == ["ambiguous_duplicate", "missing"]
    assert [row["id"] for row in batch["quarantined"]] == ["other"]


def test_legacy_recovery_keeps_literal_records_without_repairing_bad_content():
    raw = (b'{"rows":[{"id":"a","response":{"x":"}"}},'
           b'{"id":"b","response":{"conditions":["trailing bracket"]]}},'
           b'{"id":"c","response":{"x":"complete"}}]}"}**Next step** test.')
    result = replay_legacy_records("abcd", raw, direct=False)
    assert [item["status"] for item in result["cases"]] == ["present", "invalid", "present", "missing"]
    assert result["cases"][2]["row"]["response"] == {"x": "complete"}
    raw = b'{"results":{"a":{"answer":"yes"},"b":{"answer":"abstain"}}}}'
    result = replay_legacy_records("ab", raw, direct=True)
    assert [item["row"]["response"] for item in result["cases"]] == [
        {"answer": "yes"}, {"answer": "abstain"},
    ]


def test_collector_validates_citations_and_preserves_answer_fields():
    source = "You may apply after an appointment."
    jobs, _ = batches("test", "direct", {"a": {"question": "May I apply?", "scenario": "", "url": "p"}},
                      {"p": source}, groups=[["a"]])
    request, = jobs.values()
    surface = {"answer": "yes", "gap": None, "rationale": "The appointment must come first.",
               "evidence": {"source": policy_id(source), "quote": source}}
    good = collect_batch("direct", ["a"], request, b"CASE a " + json.dumps(surface).encode())
    assert good["cases"]["a"] == {"surface": surface, "status": "valid"}
    surface["evidence"]["quote"] += " Wrong."
    bad = collect_batch("direct", ["a"], request, b"CASE a " + json.dumps(surface).encode())
    assert bad["cases"]["a"] == {"surface": None, "status": "schema_invalid"}
    assert collect_batch("direct", ["a"], request, None)["cases"]["a"]["status"] == "capture_failed"


def test_direct_citation_rebind_restores_the_original_source_bytes():
    source = "Applications open in May.\nYou may apply:\r\n  after your\tappointment."
    case = {"question": "May I apply?", "scenario": "", "url": "p"}
    jobs, _ = batches("test", "direct", {"a": case}, {"p": source}, groups=[["a"]])
    request, = jobs.values()
    quote = "You may apply: after your appointment."
    surface = {"answer": "yes", "gap": None, "rationale": "The appointment must come first.",
               "evidence": {"source": policy_id(source), "quote": quote}}
    reply = b"CASE a " + json.dumps(surface).encode()
    current = collect_batch("direct", ["a"], request, reply)["cases"]["a"]
    exact = "You may apply:\r\n  after your\tappointment."
    assert current["surface"] == surface | {"evidence": {"source": policy_id(source), "quote": exact}}
    assert current["status"] == "valid"
    assert current["citation_rebind"] == {"method": "whitespace_only", "submitted_quote": quote}
    assert collect_batch("direct", ["a"], request, reply, rebind_citations=False)["cases"]["a"]["status"] == "schema_invalid"
    assert validate("direct", case, surface, source) is None


def test_citation_rebind_requires_a_unique_whitespace_only_match_in_the_named_source():
    source = "You may apply\nafter your appointment."
    case = {"scenario": "You may apply after your appointment."}
    row = {"answer": "yes", "gap": None, "rationale": "The appointment must come first.",
           "evidence": {"source": policy_id(source), "quote": "You may apply before your appointment."}}
    assert validate("direct", case, row, source, rebind_citations=True) is None
    row["evidence"] = {"source": "S", "quote": source}
    assert validate("direct", case, row, source, rebind_citations=True)["evidence"] == {
        "source": "S", "quote": case["scenario"],
    }
    assert validate("structured", case, row | {"possibilities": ["yes"], "direction": "sufficient"},
                    source, rebind_citations=True) is None
    repeated = "Fee is waived.\nFee is waived."
    row["evidence"] = {"source": policy_id(repeated), "quote": "Fee  is waived."}
    assert validate("direct", case, row, repeated, rebind_citations=True) is None
    overlapping = "A\nA\nA"
    row["evidence"] = {"source": policy_id(overlapping), "quote": "A A"}
    assert validate("direct", case, row, overlapping, rebind_citations=True) is None
    row["evidence"] = {"source": "unknown", "quote": case["scenario"]}
    assert validate("direct", case, row, source, rebind_citations=True) is None


def test_framed_packer_uses_one_response_contract_and_counts_the_prefix():
    request = {"instruction": "Check the source.", "schema": {"type": "object"},
               "inputs": {"policy": "évidence"}}
    cases = [{"role": "compact", "case_id": "a", "request": request}]
    framed, = pack(cases, 3, 24000, case_records=True)["batches"]
    legacy, = pack(cases, 3, 24000)["batches"]
    encoded = framed["wire"].encode()
    assert encoded.startswith(INSTRUCTION)
    body = json.loads(encoded.removeprefix(INSTRUCTION))
    old_body = json.loads(legacy["wire"])
    assert "response object in each case record" in body["instruction"]
    assert '"rows"' in old_body["instruction"]
    assert dict(body, instruction=old_body["instruction"]) == old_body
    assert framed["members"] == legacy["members"]
    assert pack(cases, 3, len(encoded), case_records=True)["batches"] == [framed]
    assert pack(cases, 3, len(encoded) - 1, case_records=True)["oversized"] == [
        {"role": "compact", "case_ids": ["a"]},
    ]


def test_new_compact_packets_recover_only_an_exact_single_row():
    request = {"instruction": "Check the source.", "schema": {"type": "object"},
               "inputs": {"policy": "Policy text"}}
    cases = [{"role": "compact", "case_id": cid, "request": request} for cid in ("a", "b")]
    framed, = pack(cases, 3, 24000, case_records=True)["batches"]
    legacy, = pack(cases, 3, 24000)["batches"]
    wire, members = framed["wire"].encode(), framed["members"]
    identity, = members
    surface = {"answer": "abstain", "rationale": "Appointment status unknown",
               "conditions": ["Prior appointment is required"], "uncertain": True, "criteria": "Check status"}
    prefix = f"CASE {identity} ".encode()
    row = {"id": identity, "response": surface}
    wrapped = prefix + json.dumps({"rows": [row]}).encode()
    expected = {"surface": surface, "status": "valid", "encoding": "redundant_envelope"}
    assert collect_batch("compact", members, wire, wrapped)["cases"] == {"a": expected, "b": expected}
    assert collect_batch("compact", members, INSTRUCTION + legacy["wire"].encode(), wrapped)["cases"]["a"] == {
        "surface": None, "status": "schema_invalid",
    }
    for rows in ([dict(row, id="unknown")], [row, row], [dict(row, response={"answer": "yes"})]):
        reply = prefix + json.dumps({"rows": rows}).encode()
        assert collect_batch("compact", members, wire, reply)["cases"]["a"]["status"] == "schema_invalid"
    duplicate = wrapped + b"\n" + wrapped
    assert collect_batch("compact", members, wire, duplicate)["cases"]["a"]["status"] == "ambiguous_duplicate"


def test_failure_only_preserves_valid_abstentions_and_recovers_secondary_abstentions():
    direct = {"answer": "abstain", "rationale": "Appointment status unknown", "gap": "Appointment?"}
    compact = {"answer": "yes", "rationale": "The route exists", "conditions": ["Prior appointment"]}
    arms = select({"direct": direct, "compact": compact})
    assert arms["direct_failure_only"] == {"answer": "abstain", "lane": "direct", "surface": direct}
    assert arms["compact_failure_only"]["surface"] is compact
    assert arms["direct_then_compact"]["surface"] is compact
    assert select({"compact": None, "direct": direct})["compact_failure_only"]["surface"] is direct
    assert select({"compact": None, "direct": None})["direct_failure_only"]["answer"] == "failure"
    assert choose({"a": Candidate("completed", "abstain"), "b": Candidate("failed", "yes", compact)},
                  ("a", "b"), failure_only=True) == ("failure", None)
