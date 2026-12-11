from copy import deepcopy

import pytest

from bench import portfolio_interpretation_trial as trial
from bench.portfolio_case_records import parse_records
from bench.portfolio_ordinary_producer import execute, request
from bench.portfolio_question_interpreter import build_packet
from bench.roadmap_full_inputs import canonical, read, seal


def example():
    inputs = {
        "question": "Can I apply for a grant?",
        "scenario": "I live in the district.",
        "policy": "District residents can apply for a grant if they have a permit and are students.",
        "supplemental_evidence": [],
    }
    baseline = {
        "aggregate_decision": {"answer": "abstain"},
        "selected_response": {"answer": "abstain", "rationale": "Keep a copy of your application."},
        "qualified_or_criteria": [],
    }
    source = build_packet(inputs, baseline)["primary_source_id"]
    reply = {"result": {
        "status": "bound",
        "target": {"wording": {"quote": inputs["question"]}, "actor": "I", "action": "apply",
                   "object": "grant", "applicability": "district grant", "kind": "permission",
                   "negated": False, "ambiguous": False},
        "facts": [{"kind": "reported", "description": "resides in the district", "value": "true",
                   "evidence": {"quote": inputs["scenario"]}},
                  {"kind": "unknown", "description": "has a permit"},
                  {"kind": "unknown", "description": "is a student"}],
        "rules": [{"source": [{"source": source, "quote": inputs["policy"]}], "scope": "target",
                   "binding": "The rule grants the requested permission to applicants meeting all three conditions.",
                   "direction": "sufficient", "result": "yes", "applicability": [[1]],
                   "requirements": [[2, 3]]}],
        "proposed": {"answer": "conditional", "support": [1]},
    }}
    return inputs, baseline, reply


def test_ordinary_packet_capture_execution_and_paired_score():
    inputs, baseline, reply = example()
    wire = request(inputs, baseline)
    assert wire["inputs"]["question"] == inputs["question"]
    assert '"obligation"' not in str(wire["schema"])
    assert '"missing_fact"' not in str(wire["schema"])
    case, = parse_records(["case"], b"CASE case " + canonical(reply))["cases"]
    row = execute(inputs, baseline, case["row"]["response"], case["status"])
    assert row["execution"]["material_unknowns"] == ["f2", "f3"]
    assert row["structurally_admitted"] and row["reached_executor"]
    assert row["admission"] == "admitted"
    assert row["arms"]["integrated"]["selected_response"]["interpretation_conditions"] == [
        "has a permit", "is a student",
    ]
    assert row["arms"]["p0"] == baseline
    assert row["arms"]["integrated"]["selected_response"]["rationale"].startswith(
        baseline["selected_response"]["rationale"]
    )
    row = execute(inputs, baseline, reply | {"result": reply["result"] | {
        "proposed": {"answer": "no", "support": [1]},
    }})
    assert row["arms"]["raw_proposal"]["aggregate_decision"]["answer"] == "no"
    assert row["arms"]["integrated"] == baseline
    score = trial._report({"stage": "ordinary"}, {"case": {"published": "yes"}}, {"case": row}, {})
    assert score["published"]["integrated"]["abstain"] == 1
    assert score["published"]["raw_proposal"]["FN"] == 1
    assert score["checks"]["verification"] is False


@pytest.mark.parametrize("defect", ["empty", "duplicate", "ambiguous", "reference", "source"])
def test_bad_binding_cannot_reach_executor(defect):
    inputs, baseline, reply = example()
    body = reply["result"]
    if defect == "empty":
        body["rules"].clear()
    elif defect == "duplicate":
        body["rules"].append(deepcopy(body["rules"][0]))
    elif defect == "ambiguous":
        body["rules"][0]["scope"] = "ambiguous"
    elif defect == "reference":
        body["rules"][0]["requirements"] = [[9]]
    else:
        inputs["policy"] += "\n" + inputs["policy"]
        body["rules"][0]["source"][0]["source"] = build_packet(inputs, baseline)["primary_source_id"]
    row = execute(inputs, baseline, reply)
    assert row["structurally_admitted"] is (defect != "empty")
    assert not row["reached_executor"]
    assert all(arm == baseline for arm in row["arms"].values())


def test_no_binding_is_structural_admission_only():
    inputs, baseline, _ = example()
    row = execute(inputs, baseline, {"result": {
        "status": "no_supported_binding", "answer": "abstain", "reason": "Scope is uncertain.",
    }})
    assert row["structurally_admitted"] and not row["reached_executor"]
    assert row["arms"]["integrated"] == baseline


def test_ordinary_checkpoint_failure_keeps_complete_enrollment(tmp_path):
    inputs, baseline, _ = example()
    rows = {}
    for i, answer in enumerate(["yes"] * 54 + ["no"] * 36 + ["abstain"] * 16):
        rows[f"case-{i}"] = {"inputs": inputs | {"question": f"Question {i}?"},
                             "baseline": baseline | {"aggregate_decision": {"answer": answer}}}
    labels = {cid: {"published": "yes"} for cid in rows}
    history = tmp_path / "history.json"
    seal(history, {"delivered_bytes": 25000, "observed_tokens": 41000})
    out = tmp_path / "study"
    trial.freeze(out, rows, labels, "ordinary", histories=[history])
    reg = read(out / "registration.json")
    first = set(reg["checkpoint_cases"])
    assert len(first) == 16
    forecast = read(out / "forecast.json")
    assert forecast["maximum_followups"]["assessment-1"]["jobs"] == 106
    assert trial.ordinary_checkpoint(out)["decision"] == "pending"
    for job in read(out / "queue/interpretation.json")["jobs"]:
        members = {cid for cases in job["members"].values() for cid in cases}
        if members & first:
            assert members <= first
            seal(out / "attempts" / job["key"] / "terminal.json", {"status": "delivery_failure"})
    assert trial.ordinary_checkpoint(out)["decision"] == "fail"
    trial.execute(out)
    score = trial.score(out)
    assert score["enrolled"] == 106
    assert score["status"] == {"delivery_failure": 16, "not_dispatched": 90}
    assert score["decision"] == "producer_checkpoint_failed"
    assert score["complete_106"] is False
    assert not (out / "queue/assessment-1.json").exists()
