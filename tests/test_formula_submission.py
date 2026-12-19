"""Regression coverage for native first-write authoring."""

import json

import pytest
from app.dsl.ast import Expr

from bench.formula_final_capture import capture, worker_prompt
from bench.formula_submission import Submission, operation, preflight
from bench.fresh_grounded_campaign import _canonical, _sha
from bench.portfolio_corpus_journal import REPLY_FOOTER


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


def native_journal(*finals, terminal="task_complete"):
    rows = [
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "phase": "final_answer",
                "content": [{"type": "output_text", "text": part} for part in final],
            },
        }
        for final in finals
    ]
    if terminal is not None:
        rows.append({"type": "event_msg", "payload": {"type": terminal}})
    return b"".join(_canonical(row) + b"\n" for row in rows)


@pytest.mark.parametrize(
    "footer", (REPLY_FOOTER, "  \n**Next step** test.", " \n**Next step** test")
)
def test_first_final_capture_binds_quotes_and_preserves_original_bytes(assigned_job, footer):
    job, public, digest = assigned_job
    response = formula()
    response["rules"][0]["evidence"] = ["may apply"]
    response["premise_evidence"] = ["résident"]
    raw = _canonical({"request_sha256": digest, "response": response}).decode() + footer
    journal = native_journal((raw[:40], raw[40:]), ("a later replacement",))
    result = capture(job, journal)
    assert result["outcome"] == "candidate"
    assert result["mechanical_issues"] == []
    assert (job / "first-final.bin").read_text() == raw
    assert (job / "native.jsonl").read_bytes() == journal
    assert capture(job, journal) == result
    envelope = json.loads((job / "response.json").read_bytes())
    start = public["policy_text"].index("may apply")
    assert envelope["response"]["rules"][0]["evidence"] == [
        {"start": start, "end": start + len("may apply"), "quote": "may apply"}
    ]
    assert envelope["request_sha256"] == digest
    assert str(job / "request.json") in worker_prompt(job / "request.json")


@pytest.mark.parametrize(
    ("draft", "terminal", "failure"),
    [
        (None, "task_complete", "missing_response"),
        ("{invalid", "task_complete", "malformed_response"),
        ("{}\nAn extra sentence.\n**Next step** test.", "task_complete", "malformed_response"),
        ('{"value":1e999}', "task_complete", "malformed_response"),
        (
            '{"request_sha256":"wrong","abstention":"No formula"}',
            "task_complete",
            "unbound_response",
        ),
        ("{interrupted", "turn_aborted", "interrupted"),
    ],
)
def test_capture_preserves_terminal_failures(assigned_job, draft, terminal, failure):
    job, _, _ = assigned_job
    finals = ((draft,),) if draft is not None else ()
    result = capture(job, native_journal(*finals, terminal=terminal))
    assert result["outcome"] == "failure"
    assert result["failure"] == failure
    assert not (job / "response.json").exists()
    if draft is None:
        assert not (job / "first-final.bin").exists()
    else:
        assert (job / "first-final.bin").read_text() == draft


def test_live_worker_is_not_sealed_and_authored_abstention_stays_distinct(assigned_job):
    job, _, digest = assigned_job
    reason = "The source refers to an undefined decision test."
    raw = _canonical({"request_sha256": digest, "abstention": reason}).decode()
    with pytest.raises(ValueError, match="terminal event"):
        capture(job, native_journal((raw,), terminal=None))
    assert not (job / "native.jsonl").exists()
    result = capture(job, native_journal((raw,)))
    assert result["outcome"] == "worker_abstention"
    assert result["abstention_reason"] == reason
    assert result["failure"] is None
    assert not (job / "response.json").exists()


def test_unbound_evidence_stays_in_invalid_native_candidate(assigned_job):
    job, _, digest = assigned_job
    response = formula()
    response["rules"][0]["evidence"] = ["this quote is absent"]
    raw = _canonical({"request_sha256": digest, "response": response}).decode()
    result = capture(job, native_journal((raw,)))
    assert result["outcome"] == "candidate"
    assert result["mechanical_issues"][0] == "policy_text evidence[0] is not an exact source quote"
    envelope = json.loads((job / "response.json").read_bytes())
    assert envelope["response"] == response
