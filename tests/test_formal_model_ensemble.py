"""Offline controls for the independent-author experiment."""

from itertools import product

import pytest

from bench import formal_model_ensemble as ensemble
from bench.formal_model_ensemble import global_vote, majority, observed_author
from bench.formal_model_transport import command_from_call, tool_boundary
from bench.initial_comparison import _write


@pytest.mark.parametrize("votes", list(product(("yes", "no", None), repeat=3)))
def test_majority_uses_two_independent_binary_votes(votes):
    first, second, third = votes
    expected = (
        first
        if first is not None and first in (second, third)
        else (second if second is not None and second == third else None)
    )
    assert majority(votes) == expected


@pytest.mark.parametrize(("model", "effort"), [("gpt-6-luna", "low"), ("gpt-6.2-sol", "medium")])
def test_observed_author_must_match_exactly(model, effort):
    rows = [
        {"type": "session_meta", "payload": {"id": "native-1"}},
        {"type": "turn_context", "payload": {"model": model, "effort": effort}},
    ]
    with pytest.raises(ValueError, match="differs"):
        observed_author(rows, "native-1", "gpt-6.2-sol", "low")
    assert observed_author(rows, "native-1", model, effort)["model"] == model
    with pytest.raises(ValueError, match="differs"):
        observed_author([*rows, rows[-1]], "native-1", model, effort)
    with pytest.raises(ValueError, match="Unbound"):
        observed_author(rows, "native-2", model, effort)


def test_only_consistent_global_solver_results_vote():
    row = {
        "answer": "yes",
        "candidates": [
            {
                "basis": "global",
                "global": {"answer": "yes", "yes": {"status": "sat"}, "no": {"status": "unsat"}},
            }
        ],
    }
    assert global_vote(row) == "yes"
    candidate = row["candidates"][0]
    assert global_vote(row | {"candidates": [candidate | {"basis": "query_component"}]}) is None
    assert global_vote(row | {"candidates": [candidate, candidate]}) is None
    candidate["global"]["yes"]["status"] = "unsat"
    assert global_vote(row) is None


def test_unapproved_tool_activity_cannot_vote():
    rows = [
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "prompt\n"}],
            },
        }
    ]
    assert tool_boundary(rows, "prompt")
    command = {
        "type": "response_item",
        "payload": {
            "type": "function_call",
            "name": "functions.exec_command",
            "arguments": '{"cmd":"/bin/cat instruction.txt author-input.json"}',
        },
    }
    assert tool_boundary([*rows, command], "prompt")
    command["payload"]["arguments"] = '{"cmd":"cat another-candidate.json"}'
    assert not tool_boundary([*rows, command], "prompt")
    assert not tool_boundary(rows, "another request")


def test_native_exec_wrapper_exposes_the_same_single_literal_command():
    call = {
        "name": "exec",
        "input": 'text((await tools.exec_command({cmd:"/bin/cat instruction.txt author-input.json",max_output_tokens:20000})).output)',
    }
    assert command_from_call(call) == "/bin/cat instruction.txt author-input.json"
    assert (
        command_from_call(
            call | {"input": call["input"] + "; await tools.exec_command({cmd:'cat other'})"}
        )
        is None
    )


def test_explicit_native_workdir_must_be_the_assigned_workspace(tmp_path):
    call = {
        "name": "exec",
        "input": 'text(await tools.exec_command({cmd:"cat instruction.txt author-input.json",workdir:"."}))',
    }
    assert command_from_call(call, tmp_path) == "cat instruction.txt author-input.json"
    call["input"] = call["input"].replace('workdir:"."', 'workdir:".."')
    assert command_from_call(call, tmp_path) is None


def test_freeze_rejects_reused_sessions_before_solving(tmp_path, monkeypatch):
    jobs = {"first": {"files": {}}, "second": {"files": {}}}
    registry = {"jobs": jobs, "order": list(jobs), "base": str(tmp_path), "base_sha256": "base"}
    monkeypatch.setattr(ensemble, "load", lambda *_: registry)
    monkeypatch.setattr(ensemble, "Run", lambda *_: object())
    for key in jobs:
        _write(
            tmp_path / "jobs" / key / "terminal.json",
            {
                "registration_sha256": "registered",
                "session": "same-native-session",
                "failure": "interrupted",
                "pins": {},
            },
        )
    with pytest.raises(ValueError, match="session reused"):
        ensemble.freeze(tmp_path, "registered")
