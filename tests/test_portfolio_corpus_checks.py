"""Fixture checks for corpus production without any live model calls."""

import json

import pytest

from bench.portfolio_corpus_checks import Capture, run_case
from bench.portfolio_corpus_transport import DispatchBlocked, JournalTransport, MeteredReply, NativeWindow, native_ledger
from bench.roadmap_full_inputs import canonical, digest


def case(conflict=False):
    question = "If my appeal is successful do I have to pay anything?"
    scenario = "I filed the appeal."
    rule = "If your appeal is successful, the penalty is cancelled and you pay nothing."
    rationale = "The penalty is cancelled and nothing is payable."
    if conflict:
        question, scenario = "Do I have to register?", "I live in the United Kingdom."
        rule = "Residents of England must register. Different rules apply in Wales."
        rationale = "The supplied rule does not settle your duty."
    candidate = {"answer": "yes", "rationale": rationale, "criteria": None, "conditions": [], "uncertain": False}
    supplement = {"candidate_id": "archive-1", "text": "The authority received a notice."}
    response = {
        "selected_response": candidate | {"gap": "The processing date is unspecified.",
                                         "evidence": {"source": "archive-1", "quote": supplement["text"]}},
        "aggregate_decision": {"answer": "yes", "findings": ["evaluator-secret"]},
        "qualified_or_criteria": [{"answer": "abstain", "conditions": ["Timing is unspecified."]}],
    }
    return {"inputs": {"question": question, "scenario": scenario, "policy": rule,
                       "supplemental_evidence": [supplement]},
            "response": response, "candidate": candidate, "published": "evaluator-secret"}


def fixture_transport(row, calls, *, conflict=False, scope="whole", same_assessor=False):
    def transport(role, wire):
        request = json.loads(wire)
        assert b"evaluator-secret" not in wire
        assert request["inputs"]["supplemental_evidence"] == row["inputs"]["supplemental_evidence"]
        assert request["inputs"]["baseline_response"] == {
            "answer": row["response"]["aggregate_decision"]["answer"],
            "selected_response": row["response"]["selected_response"],
            "qualified_or_criteria": row["response"]["qualified_or_criteria"],
        }
        q, s, p = (row["inputs"][key] for key in ("question", "scenario", "policy"))
        rationale = row["candidate"]["rationale"]
        rule = p.split(". Different")[0] + "." if conflict else p
        calls.append(role)
        if role.startswith("proposal/source/"):
            reply = {"target": q, "decision": "abstain" if conflict else "no", "rule": rule,
                     "rationale": None if conflict else rationale, "context": s if conflict else None}
        elif role.startswith("proposal/polarity/"):
            reply = {"target": q, "correction": {"answer": "no", "rationale_quote": rationale,
                     "policy_quotes": [rule], "case_fact": {"source": "scenario", "quote": s}, "condition_quotes": []}}
        else:
            assert request["original"]["gap"] == row["response"]["selected_response"]["gap"]
            assert request["original"]["evidence"] == row["response"]["selected_response"]["evidence"]
            assert request["original"]["qualified_or_criteria"] == row["response"]["qualified_or_criteria"]
            reply = {"scope": scope, "original_support": "unsupported", "proposed_support": "definitive",
                     "conditions_retained": True, "independent_route_resolved": True}
        session = "same" if same_assessor and role.startswith("admission") else str(len(calls))
        return Capture(session, digest(wire), canonical(reply), "gpt-6-luna")
    return transport


def test_delivery_and_admission_preserve_all_baseline_fields_and_deduplicate():
    row, calls = case(), []
    result = run_case(row, fixture_transport(row, calls))
    assert result["status"] == "changed_normalization"
    assert result["response"] == row["response"] | {
        "selected_response": row["response"]["selected_response"] | {"answer": "no"},
        "aggregate_decision": row["response"]["aggregate_decision"] | {"answer": "no"},
    }
    assert calls == ["proposal/source/1", "proposal/source/2", "proposal/polarity/1",
                     "proposal/polarity/2", "admission/1", "admission/2"]


@pytest.mark.parametrize("controls,status", [
    ({"scope": "partial"}, "unchanged_rejected"),
    ({"same_assessor": True}, "preserved_after_check_failure"),
    ({"conflict": True}, "unchanged_conflict"),
])
def test_rejection_session_collision_and_conflict_preserve_p0(controls, status):
    row = case(conflict=controls.get("conflict", False))
    result = run_case(row, fixture_transport(row, [], **controls))
    assert result["status"] == status
    assert result["response"] == row["response"]


def test_journal_transport_blocks_low_cap_and_restores_exact_capture(tmp_path):
    main = {"name": "main", "role": "coordination", "session": "m",
            "status": "observed", "observed_tokens": 10}
    ledger = {"validated": True, "status": "active",
              "budget": {"cap_tokens": 15, "observed_tokens": 10, "next_dispatch_tokens": 10},
              "main": main, "registered_workers": [], "workers": [],
              "role_caps": {"coordination": 50}, "session_caps": {"m": 50}}
    launches = []

    def launch(role, wire):
        launches.append(role)
        return MeteredReply(Capture("fixture-1", digest(wire), b"{}", "gpt-6-luna"), 7)

    transport = JournalTransport(tmp_path, lambda: ledger, launch)
    with pytest.raises(DispatchBlocked):
        transport("proposal/source/1", b"{}")
    assert not launches and not list(tmp_path.glob("*/attempt.marker"))
    ledger["budget"]["cap_tokens"] = 100
    first = transport("proposal/source/1", b"{}")
    assert transport("proposal/source/1", b"{}") == first
    assert launches == ["proposal/source/1"]
    with pytest.raises(DispatchBlocked, match="missing from observed usage"):
        transport("proposal/source/2", b"{}")
    assert launches == ["proposal/source/1"]


def test_native_ledger_counts_registered_worker_and_rejects_window_without_meter(tmp_path):
    def journal(name, before, after):
        path = tmp_path / name
        meta = {"type": "session_meta", "payload": {"id": name}}
        rows = [meta]
        for label, tokens in [("before", before), ("after", after)]:
            if label == "after":
                rows.append({"timestamp": "start", "payload": {}})
            if tokens is not None:
                rows.append({"timestamp": label, "payload": {
                    "type": "token_count", "info": {"total_token_usage": {"total_tokens": tokens}}}})
        path.write_bytes(b"\n".join(canonical(v) for v in rows))
        return path

    main = NativeWindow("main", "coordination", "a", journal("a", 100, 114), "start")
    worker = NativeWindow("reader", "production", "b", journal("b", None, 17))
    options = {"cap": 100, "reservation": 10, "role_caps": {}, "session_caps": {}}
    snapshot = native_ledger(main, [worker], **options)
    assert snapshot["budget"]["observed_tokens"] == 31
    assert snapshot["registered_workers"] == ["reader"]
    missing = NativeWindow("unobserved", "production", "c", journal("c", None, None))
    with pytest.raises(DispatchBlocked, match="unavailable"):
        native_ledger(main, [worker, missing], **options)
