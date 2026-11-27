import json
from copy import deepcopy

import httpx
import pytest

from bench.portfolio_budget import BudgetedResponses
from bench.portfolio_integrated import Refinements, answer_case, compile_policy, run_cases
from bench.portfolio_readiness import execute, qualification_gate
from bench.roadmap_full_inputs import batches

POLICY = (
    "Applicants must be at least 18. "
    "An adult applicant with a permit is eligible. "
    "The application requires a permit and proof of age."
)
CASES = {
    "q-a": {
        "url": "policy",
        "question": "Am I eligible?",
        "scenario": "I am 21 years old. I hold a permit.",
    },
    "q-b": {
        "url": "policy",
        "question": "May I apply at my age?",
        "scenario": "I am 17 years old.",
    },
    "q-c": {"url": "policy", "question": "What documents do I need?", "scenario": ""},
    "q-d": {
        "url": "policy",
        "question": "Is the route available if conditions are met?",
        "scenario": "I am 21 years old.",
    },
}
SOURCES = {"policy": POLICY}
AGE = {
    "id": "age",
    "meaning": "age at least 18",
    "quote": "Applicants must be at least 18.",
    "role": "requirement",
    "numeric": {"comparison": "ge", "unit": ""},
}
PERMIT = {
    "id": "permit",
    "meaning": "applicant holds a permit",
    "quote": "An adult applicant with a permit is eligible.",
    "role": "requirement",
}
RULES = {
    "rules": [
        {
            "id": "age",
            "direction": "necessary",
            "outcome": "eligibility",
            "conclusion": "Applicants must be adults.",
            "quote": AGE["quote"],
            "predicates": [AGE],
        },
        {
            "id": "eligible",
            "direction": "sufficient",
            "outcome": "eligibility",
            "conclusion": "Adults with a permit qualify.",
            "quote": PERMIT["quote"],
            "predicates": [AGE, PERMIT],
        },
        {
            "id": "docs",
            "direction": "criteria",
            "outcome": "required application documents",
            "conclusion": "Submit a permit and proof of age.",
            "quote": "The application requires a permit and proof of age.",
            "predicates": [],
        },
    ]
}
ABSTAIN = {
    "answer": "abstain",
    "evidence": None,
    "gap": "More information needed",
    "rationale": "The material is unclear.",
}


def binding(alias, key, relation="exact", bad_numeric=False):
    scenario = CASES[alias]["scenario"]
    findings = {}
    if key != "docs":
        age = "17" if alias == "q-b" else "21"
        findings["age"] = {
            "status": "failed" if alias == "q-b" or bad_numeric else "met",
            "fact": {"field": "scenario", "quote": f"I am {age} years old."},
            "before_value": "I am ",
            "after_value": " years old.",
        }
        if key == "eligible":
            findings["permit"] = (
                {"status": "met", "fact": {"field": "scenario", "quote": "I hold a permit."}}
                if "I hold a permit." in scenario
                else {"status": "unknown", "fact": None}
            )
    return {
        "target": (
            "criteria"
            if alias == "q-c"
            else "possible_qualification"
            if alias == "q-d"
            else "individual_eligibility"
        ),
        "proposition": CASES[alias]["question"],
        "gap": "none",
        "bindings": [{"rule_id": key, "relation": relation, "findings": findings}],
    }


def transport(job, wire, cap):
    payload = json.loads(wire.split(b"\nINPUT:\n", 1)[1])
    if job.startswith("j-"):
        return {"results": dict.fromkeys(payload["cases"], ABSTAIN)}
    if job.endswith("-interpret"):
        assert set(payload) == {"policy"}
        return RULES
    if job.startswith("p-") and job.endswith("-review"):
        assert set(payload) == {"policy", "proposed_rules"}
        return {
            "approved": ["age", "eligible", "docs"],
            "rationale": "Rules checked against policy.",
        }
    alias = job[:3]
    key = {"q-a": "eligible", "q-b": "age", "q-c": "docs", "q-d": "eligible"}[alias]
    if job.endswith("-bind"):
        assert set(payload) == {"question", "scenario", "approved_rules"}
        return binding(alias, key)
    return {"approved": [key], "rationale": "Rule and quoted facts match the target."}


def test_end_to_end_preserves_compact_bytes_and_reuses_policy():
    calls = {}

    def record(job, wire, cap):
        assert job not in calls
        calls[job] = wire
        return transport(job, wire, cap)

    result = run_cases(CASES, SOURCES, record, refinement_cap=1, augment_cap=4)
    compact, _ = batches("independent-job-name", "direct", CASES, SOURCES)
    assert set(compact.values()) == {raw for key, raw in calls.items() if key.startswith("j-")}
    assert len(result["policy_artifacts"]) == 1
    assert {key: row["final"]["answer"] for key, row in result["by_case"].items()} == {
        "q-a": "yes",
        "q-b": "no",
        "q-c": "criteria",
        "q-d": "conditional",
    }
    assert all(row["first_compact"]["answer"] == "abstain" for row in result["by_case"].values())
    assert result["by_case"]["q-d"]["final"]["obligations"] == ("applicant holds a permit",)


def test_number_in_quote_does_not_validate_stale_failure_and_route_cannot_exclude_all():
    artifact = compile_policy(POLICY, transport)
    packet = {**CASES["q-a"], "policy": POLICY}
    compact = {"answer": "yes"}

    def wrong_numeric(job, wire, cap):
        assert job.endswith("-bind")
        return binding("q-a", "age", bad_numeric=True)

    row = answer_case("q-a", packet, compact, artifact, wrong_numeric, Refinements(0))
    assert row["final"]["answer"] == "yes" and row["final"]["reason"] == "compact_preserved"

    def narrow(job, wire, cap):
        if job.endswith("-bind"):
            return binding("q-b", "age", relation="route")
        return {"approved": ["age"], "rationale": "Only covers the named route."}

    row = answer_case(
        "q-b", {**CASES["q-b"], "policy": POLICY}, ABSTAIN, artifact, narrow, Refinements(0)
    )
    assert row["final"]["answer"] == "unresolved"
    assert row["final"]["reason"] == "other_routes_unresolved"


def test_bounded_refinement_targets_named_obligation_and_keeps_attempts():
    artifact = compile_policy(POLICY, transport)
    refinements = Refinements(1)

    def blocked(job, wire, cap):
        data = json.loads(wire.split(b"\nINPUT:\n", 1)[1])
        if "refinement" in job:
            assert data["outstanding_obligation"] == "branch_unbound"
        return {
            "target": "individual_eligibility",
            "proposition": "Eligibility",
            "gap": "branch_unbound",
            "bindings": [],
        }

    for alias, attempts in [("q-a", 2), ("q-b", 1)]:
        row = answer_case(
            alias, CASES[alias] | {"policy": POLICY}, ABSTAIN, artifact, blocked, refinements
        )
        assert len(row["attempts"]) == attempts
    assert refinements.selected == {"q-a"}


def response(payload):
    return {
        "model": "test-model",
        "max_output_tokens": payload["max_output_tokens"],
        "status": "completed",
        "usage": {
            "input_tokens": 42,
            "output_tokens": 3,
            "total_tokens": 45,
            "input_tokens_details": {"cached_tokens": 12},
        },
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [
                    {"type": "output_text", "text": '{"answer":"yes"}'},
                ],
            }
        ],
    }


def test_transport_persists_reservations_and_budget_stop_without_duplicate_dispatch(tmp_path):
    requests = []

    def model(req):
        requests.append(req)
        payload = json.loads(req.content)
        if req.url.path.endswith("/input_tokens"):
            assert payload["input"] == "first prompt"
            return httpx.Response(200, json={"object": "response.input_tokens", "input_tokens": 42})
        return httpx.Response(200, json=response(payload))

    with httpx.Client(transport=httpx.MockTransport(model)) as client:
        engine = BudgetedResponses(tmp_path, client, model="test-model", token_cap=72, http_cap=10)
        assert engine("one", b"first prompt", 30) == {"answer": "yes"}
        engine = BudgetedResponses(tmp_path, client, model="test-model", token_cap=72, http_cap=10)
        assert engine("one", b"first prompt", 30) == {"answer": "yes"}
        assert engine("two", b"second prompt", 30) is None
        with pytest.raises(ValueError, match="sealed artifact differs"):
            engine("one", b"changed", 30)
        summary = engine.summary()
    assert len(requests) == 2
    assert summary["reserved_input_and_output"] == 72
    assert summary["usage"]["uncached_input_tokens"] == 30
    assert summary["stopped"]["reason"] == "dispatch_cap"


def test_unverified_inference_is_charged_and_stops(tmp_path):
    requests = []

    def model(req):
        requests.append(req)
        if req.url.path.endswith("/input_tokens"):
            return httpx.Response(200, json={"object": "response.input_tokens", "input_tokens": 42})
        bad = response(json.loads(req.content))
        bad["usage"]["input_tokens"] = 44
        return httpx.Response(200, json=bad)

    with httpx.Client(transport=httpx.MockTransport(model)) as client:
        engine = BudgetedResponses(tmp_path, client, model="test-model", token_cap=500, http_cap=10)
        assert engine("one", b"first", 24) is None
        assert engine("two", b"second", 24) is None
        assert engine.summary()["unverified_generation_attempts"] == 1
        assert engine.summary()["reserved_input_and_output"] == 66
    assert len(requests) == 2


def test_launch_gate_needs_all_48_and_counts_source_supported_changes():
    cases, rows, assessments = {}, {}, {}
    for index in range(48):
        key = f"q-{index:02x}"
        cases[key] = {
            "question": f"Question {key}",
            "scenario": "A case",
            "url": f"policy-{index // 2}",
        }
        rows[key] = {
            "first_compact": {"answer": "abstain" if index < 4 else "no"},
            "compact": {"answer": "abstain" if index < 4 else "no"},
            "final": {"answer": "yes" if index < 4 else "no", "support": ["reviewed rule"]},
            "policy_artifact": f"policy-{index // 2}",
        }
        assessments[key] = {
            "status": "agreed",
            "baseline": "unresolved" if index < 4 else "supported",
            "final": "supported",
            "baseline_binary": "none" if index < 4 else "supported_no",
            "final_binary": "supported_yes" if index < 4 else "supported_no",
            "baseline_partial_information": "none",
            "final_partial_information": "useful" if index < 4 else "none",
        }
    usage = {
        "stopped": None,
        "unverified_generation_attempts": 0,
        "reserved_input_and_output": 5000,
    }
    kwargs = {
        "engineering_passed": True,
        "full_budget_attested": True,
        "references": {key: {"answer": row["final"]["answer"]} for key, row in rows.items()},
    }
    result = qualification_gate(cases, rows, assessments, usage, **kwargs)
    assert result["checks"]["reuse"] and result["checks"]["binary_relevance"]
    assert not result["checks"]["useful_improvement"]
    assert result["definitive_binary"]["final"] == {"supported_yes": 4, "supported_no": 44}
    assert len(result["useful_partial_gains"]) == 4
    extra = deepcopy(assessments)
    extra["q-04"]["baseline"] = "unresolved"
    assert qualification_gate(cases, rows, extra, usage, **kwargs)["passed"]
    extra["q-01"]["status"] = "review_disagreement"
    assert not qualification_gate(cases, rows, extra, usage, **kwargs)["passed"]
    extra["q-01"] = assessments["q-01"] | {"final_binary": "unsupported_yes"}
    invalid = qualification_gate(cases, rows, extra, usage, **kwargs)
    assert "q-01" in invalid["new_unsupported_commitments"]
    assert "q-01" not in invalid["binary_gains"]


def test_qualification_seals_blind_references_before_candidate(tmp_path):
    call_order = []

    def model(job, wire, cap):
        call_order.append(job)
        if "source-reference" in job:
            data = json.loads(wire.split(b"\nINPUT:\n", 1)[1])
            assert data.keys() == {"question", "scenario", "policy"}
            return {
                "answer": "unresolved",
                "rationale": "Fixture source review.",
                "policy_quote": None,
            }
        if "paired-assessment" in job:
            return {
                direction: {
                    "answer": "unresolved",
                    "binary": "none",
                    "partial_information": "none",
                    "rationale": "Fixture assessment.",
                }
                for direction in ("first", "second")
            }
        assert (tmp_path / "references.json").is_file()
        return transport(job, wire, cap)

    plan = {
        "cases": CASES,
        "parameters": {"augment_cap": 4, "refinement_cap": 1, "recovery_cap": 0},
    }
    first = execute(tmp_path, plan, SOURCES, model)
    assert all(job.endswith("source-reference") for job in call_order[:4])
    assert sum("second-paired-assessment" in job for job in call_order) == 4
    assert all(result["status"] == "agreed" for result in first["assessments"].values())
    assert first == execute(tmp_path, plan, SOURCES, model)


def test_transport_interrupted_count_cannot_dispatch_on_resume(tmp_path):
    requests = []

    def interrupted(req):
        requests.append(req)
        raise KeyboardInterrupt

    with httpx.Client(transport=httpx.MockTransport(interrupted)) as client:
        engine = BudgetedResponses(tmp_path, client, model="test-model", token_cap=500, http_cap=10)
        with pytest.raises(KeyboardInterrupt):
            engine("one", b"first", 24)
        assert engine("one", b"first", 24) is None
        assert engine("two", b"second", 24) is None
        assert engine.summary()["stopped"]["reason"] == "interrupted_first_attempt"
    assert len(requests) == 1


def test_unresolved_answer_keeps_compact_explanation_separate_from_proof():
    packet = CASES["q-a"] | {"policy": POLICY}
    compact = ABSTAIN | {"evidence": {"source": "S", "quote": "I hold a permit."}}
    row = answer_case("q-a", packet, compact, None, transport, Refinements(0))
    assert row["final"]["answer"] == "unresolved"
    assert row["final"]["support"] == ()
    assert row["final"]["retained_compact_context"] == {
        key: compact[key] for key in ("rationale", "evidence", "gap")
    }


def test_ambiguous_target_refines_without_assuming_personal_qualification():
    artifact = compile_policy(POLICY, transport)
    refinements = Refinements(1)
    packet = CASES["q-d"] | {"policy": POLICY}

    def model(job, wire, cap):
        if job.endswith("-bind"):
            proposed = binding("q-d", "eligible")
            if "refinement" not in job:
                return proposed | {"gap": "target_ambiguous", "bindings": []}
            data = json.loads(wire.split(b"\nINPUT:\n", 1)[1])
            assert data["outstanding_obligation"] == "target_ambiguous"
            assert "available route, personal applicability" in data["refinement"]
            return proposed
        return {
            "approved": ["eligible"],
            "rationale": "The conditional route matches the question.",
        }

    row = answer_case("q-d", packet, ABSTAIN, artifact, model, refinements)
    assert row["final"]["answer"] == "conditional"
    assert row["final"]["obligations"] == ("applicant holds a permit",)
    assert [attempt["stage"] for attempt in row["attempts"]] == ["initial", "refinement"]

    # A verified rule for this case does not imply the person meets its
    # conditions when the original target is current eligibility.
    def personal(job, wire, cap):
        if job.endswith("-bind"):
            return binding("q-d", "eligible") | {"target": "individual_eligibility"}
        return {"approved": ["eligible"], "rationale": "The policy supports the conditional route."}

    result = answer_case("q-d", packet, ABSTAIN, artifact, personal, Refinements(0))
    assert result["final"]["answer"] == "unresolved"
    assert result["final"]["reason"] == "missing_personal_fact"
    assert result["final"]["target"]["proposed_reading"]["kind"] == "individual_eligibility"
    assert result["final"]["consequences"][0]["remaining"] == ("applicant holds a permit",)
    assert ABSTAIN["rationale"] in result["final"]["text"]


@pytest.mark.parametrize("branch_status", ["unknown", "failed"])
def test_unknown_selecting_condition_survives_local_rejections(branch_status):
    rules = deepcopy(RULES)
    rules["rules"][1]["predicates"][1]["role"] = "branch"
    rules["rules"][2]["quote"] = "missing quotation"

    def formation(job, wire, cap):
        if job.endswith("-interpret"):
            return rules
        if job.startswith("p-"):
            payload = json.loads(wire.split(b"\nINPUT:\n", 1)[1])
            assert {rule["id"] for rule in payload["proposed_rules"]} == {"age", "eligible"}
            return {"approved": ["age", "eligible", "docs"], "rationale": "Review."}
        if job.endswith("-bind"):
            raw = binding("q-d", "eligible") | {"target": "individual_eligibility"}
            raw["bindings"].append({"rule_id": "docs", "relation": "route", "findings": {}})
            if branch_status == "failed":
                raw["bindings"][0]["findings"]["permit"] = {
                    "status": "failed",
                    "fact": {"field": "scenario", "quote": "I have no permit."},
                }
            return raw
        assert branch_status == "unknown" and "refinement" not in job
        return {"approved": ["eligible", "docs"], "rationale": "A narrower route."}

    artifact = compile_policy(POLICY, formation)
    assert artifact is not None
    assert dict(artifact.rejected_rules) == {"docs": "unbound_rule_citation"}
    assert set(artifact.rules) == {"age", "eligible"}
    packet = CASES["q-d"] | {"policy": POLICY}
    if branch_status == "failed":
        packet["scenario"] += " I have no permit."
    result = answer_case("q-d", packet, ABSTAIN, artifact, formation, Refinements(1))
    final = result["final"]
    assert final["answer"] == "unresolved"
    assert dict(final["rejected_bindings"]) == {"docs": "rule_unavailable"}
    if branch_status == "unknown":
        (consequence,) = final["consequences"]
        assert consequence["remaining"] == ("applicant holds a permit",)
        assert len(result["attempts"]) == 1
    else:
        assert not final["consequences"]


@pytest.mark.parametrize(
    ("claim", "expected"),
    [("Being an adult is sufficient.", "unresolved"), ("invented commitment", "yes")],
)
def test_compact_concern_requires_actual_words_and_keeps_reviewed_conditional(claim, expected):
    artifact = compile_policy(POLICY, transport)
    compact = {"answer": "yes", "rationale": "Being an adult is sufficient."}

    def model(job, wire, cap):
        if job.endswith("-bind"):
            return binding("q-d", "eligible") | {"target": "individual_eligibility"}
        payload = json.loads(wire.split(b"\nINPUT:\n", 1)[1])
        assert payload["compact_commitment"]["rationale"] == compact["rationale"]
        return {
            "approved": ["eligible"],
            "rationale": "The remaining premise must hold.",
            "compact_concern": {
                "commitment_quote": claim,
                "policy_quote": PERMIT["quote"],
                "explanation": "The rule also requires a permit.",
            },
        }

    row = answer_case(
        "q-d", CASES["q-d"] | {"policy": POLICY}, compact, artifact, model, Refinements(0)
    )
    json.dumps(row)
    assert row["compact"] == compact
    final = row["final"]
    assert final["answer"] == expected
    assert final["consequences"][0]["remaining"] == ("applicant holds a permit",)
    assert final["support"] == ()
    if expected == "unresolved":
        assert final["reason"] == "compact_challenged"
        assert "The rule also requires a permit." in final["text"]
    else:
        assert final["assurance"] == "compact_only"
        assert dict(final["rejected_bindings"]) == {"compact_concern": "unbound_compact_challenge"}
