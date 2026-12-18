"""Regression coverage for native first-write authoring."""

import json

import pytest
from app.dsl.ast import Expr

from bench.formula_submission import Submission, operation, preflight
from bench.fresh_grounded_campaign import _canonical, _sha


@pytest.fixture
def assigned_job(tmp_path):
    public = {
        "policy_text": "Résidents may apply.",
        "scenario": "I am a résident.",
        "question": "Can I apply?",
    }
    packet = {"protocol": "solver-first-v1", "phase": "sat_calibration", "payload": public}
    request_hash = _sha(_canonical(packet))
    request = packet | {"request_sha256": request_hash}
    (tmp_path / "request.json").write_bytes(_canonical(request))
    (tmp_path / "submission.json").write_bytes(
        _canonical(
            {
                "provider": "test",
                "model": "fixture",
                "settings": "fixture",
                "request_sha256": request_hash,
            }
        )
    )
    return tmp_path, public, request_hash


def formula():
    resident, allowed = (Expr.ref(name) for name in ("resident", "allowed"))
    return {
        "declarations": [
            {"symbol_id": "resident", "description": "Is a resident"},
            {"symbol_id": "allowed", "description": "May apply", "role": "decision"},
        ],
        "rules": [
            {
                "rule_id": "grant",
                "assertion": operation("implies", resident, allowed).model_dump(
                    mode="json", exclude_none=True
                ),
            }
        ],
        "premise": {"op": "ref", "symbol_id": "resident"},
        "query": {"op": "ref", "symbol_id": "allowed"},
        "outputs": ["allowed"],
        "interpretation": "Residents have permission to apply.",
    }


def test_first_write_uses_native_binding_and_exact_codepoint_offsets(assigned_job):
    job, public, request_hash = assigned_job
    author = Submission(job)
    response = formula()
    response["query"] = Expr.ref("allowed")
    response["rules"][0]["evidence"] = author.evidence("policy_text", "may apply")
    response["premise_evidence"] = author.evidence("scenario", "résident")
    assert author.evidence("scenario", "wording absent from the scenario") == []
    assert response["rules"][0]["evidence"][0]["start"] == public["policy_text"].index("may")
    assert author.submit(response)["published"]
    path = job / "response.json"
    assert path.read_bytes() == (job / "draft-1.json").read_bytes()
    assert json.loads(path.read_bytes())["request_sha256"] == request_hash
    assert json.loads(path.read_bytes())["response"]["query"]["symbol_id"] == "allowed"
    assert author.seal_last_draft() == path
    with pytest.raises(ValueError, match="already been published"):
        author.submit(formula())


def test_preflight_detects_regressed_schema_identity_and_sort(assigned_job):
    _, public, _ = assigned_job
    response = formula()
    response["rules"][0]["assertion"] = {
        "op": "implies",
        "left": {"op": "ref", "symbol_id": "resident"},
        "right": {"op": "ref", "symbol_id": "allowed"},
    }
    assert "implies requires antecedent and consequent" in preflight(response, public)[0]
    assert operation("mul", Expr.integer(4), Expr.integer(5)).args == (
        Expr.integer(4),
        Expr.integer(5),
    )
    response = formula()
    response["declarations"].append(response["declarations"][0])
    response["premise"] = {"op": "ref", "symbol_id": "missing"}
    response["query"] = {"op": "int", "int_value": 4}
    response["question_evidence"] = [{"start": 0, "end": 2, "quote": "wrong"}]
    assert preflight(response, public) == [
        "Duplicate declaration: resident",
        "premise: unknown symbol: missing",
        "query: Boolean expression required",
        "question_evidence[0]: citation does not match its bound input",
    ]


def test_one_mechanical_correction_retains_both_original_drafts(assigned_job):
    job, _, _ = assigned_job
    author = Submission(job)
    malformed = formula() | {"query": {"op": "ref", "symbol": "allowed"}}
    assert not author.submit(malformed)["published"]
    first = (job / "draft-1.json").read_bytes()
    assert not (job / "response.json").exists()
    fixed = author.submit(formula())
    assert fixed["draft"] == 2 and fixed["published"]
    assert (job / "draft-1.json").read_bytes() == first
    assert (job / "response.json").read_bytes() == (job / "draft-2.json").read_bytes()


def test_terminal_unrevised_draft_is_preserved_and_empty_job_stays_empty(assigned_job):
    job, _, _ = assigned_job
    author = Submission(job)
    assert author.seal_last_draft() is None
    wrong = formula() | {"query": {"op": "ref", "symbol_id": "unknown"}}
    assert not author.submit(wrong)["published"]
    target = author.seal_last_draft()
    assert target.read_bytes() == (job / "draft-1.json").read_bytes()
    assert json.loads(target.read_bytes())["response"] == wrong


def test_invalid_second_draft_is_published_unchanged(assigned_job):
    job, _, _ = assigned_job
    author = Submission(job)
    first = formula() | {"query": {"op": "ref", "symbol": "allowed"}}
    second = formula() | {"query": {"op": "ref", "symbol_id": "missing"}}
    assert not author.submit(first)["published"]
    result = author.submit(second)
    assert result["published"] and result["mechanical_issues"] == ["query: unknown symbol: missing"]
    assert json.loads((job / "draft-1.json").read_bytes())["response"] == first
    assert json.loads((job / "response.json").read_bytes())["response"] == second
    with pytest.raises(ValueError, match="already been published"):
        author.submit(formula())


def test_corrupted_request_fails_before_recording_a_draft(assigned_job):
    job, _, _ = assigned_job
    path = job / "request.json"
    packet = json.loads(path.read_bytes())
    packet["payload"]["question"] = "A different question"
    path.write_bytes(_canonical(packet))
    with pytest.raises(ValueError, match="request hash"):
        Submission(job)
    assert not (job / "draft-1.json").exists()
