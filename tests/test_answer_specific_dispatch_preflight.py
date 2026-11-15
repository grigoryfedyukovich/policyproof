"""Preflight failures never create a send reservation or call the fixture transport."""

import copy
import hashlib

import pytest
from test_answer_specific_fact_completion import raw
from test_answer_specific_fact_completion_v2 import advance, prepared

from bench import answer_specific_dispatch_preflight as D
from bench import answer_specific_experiment_io as IO
from bench import answer_specific_review as L
from bench import answer_specific_schema_presentation as S

ARGS = {
    "task_name": "review_a_001",
    "model": "gpt-6-sol",
    "fork_turns": "none",
    "message": "Read only the frozen request and capture one first response.",
}


def request(**changes):
    return L._seal(
        {
            "public": {
                "id": "c-" + "a" * 24,
                "question": "Is this allowed?",
                "policy_text": "An explicit permission is required.",
                "scenario": "Unknown.",
            },
            "response_schema": {"$schema": S.DIALECT, "type": "object"},
            **changes,
        }
    )


def job(tmp_path, req):
    d = tmp_path / ("j-" + "a" * 24)
    d.mkdir()
    (d / "request.json").write_bytes(raw(req) + b"\n")
    return d, hashlib.sha256((d / "request.json").read_bytes()).hexdigest()


@pytest.mark.parametrize("name", ["Review_A", "x-y", "x/y", "", "a b", "a\n", None])
def test_invalid_task_identifiers_fail_before_argument_freeze(tmp_path, name):
    d, h = job(tmp_path, request())
    with pytest.raises(ValueError, match="task_name"):
        D.freeze_dispatch(d, h, {**ARGS, "task_name": name})
    assert [p.name for p in d.iterdir()] == ["request.json"]


@pytest.mark.parametrize(
    "schema",
    [{"allOf": []}, {"enum": []}, {"oneOf": []}, {"$schema": "https://example.com/schema"}, None],
)
def test_invalid_schema_is_not_corrected_by_dispatch_boundary(tmp_path, schema):
    d, h = job(tmp_path, request(response_schema=schema))
    with pytest.raises(ValueError):
        D.freeze_dispatch(d, h, ARGS)
    assert [p.name for p in d.iterdir()] == ["request.json"]


def test_reservation_checks_actual_frozen_bytes_and_is_exclusive(tmp_path):
    req = request()
    d, h = job(tmp_path, req)
    before = (d / "request.json").read_bytes()
    record = D.freeze_dispatch(d, h, ARGS)
    assert record["provider_dispatch"] is False
    assert not (d / "dispatch.json").exists()
    calls = []
    frozen_args = D.reserve_dispatch(d, record["record_sha256"])
    assert frozen_args == ARGS
    calls.append(copy.deepcopy(frozen_args))  # fixture transport, no provider
    with pytest.raises(FileExistsError):
        D.reserve_dispatch(d, record["record_sha256"])
    with pytest.raises(FileExistsError):
        D.freeze_dispatch(d, h, ARGS)
    assert len(calls) == 1
    assert (d / "request.json").read_bytes() == before
    assert not (d / "response.json").exists()


@pytest.mark.parametrize("mutation", ["request", "arguments", "preflight", "request-whitespace"])
def test_changed_frozen_artifacts_prevent_even_a_reserved_send(tmp_path, mutation):
    d, h = job(tmp_path, request())
    record = D.freeze_dispatch(d, h, ARGS)
    if mutation == "request":
        (d / "request.json").write_bytes(raw(request(extra="resealed but different")))
    elif mutation == "request-whitespace":
        with (d / "request.json").open("ab") as f:
            f.write(b"\n")
    elif mutation == "arguments":
        (d / "spawn-arguments.json").write_bytes(raw({**ARGS, "task_name": "other_valid_name"}))
    else:
        changed = IO._canonical({**record, "provider_dispatch": True})
        (d / "dispatch-preflight.json").write_bytes(changed)
    with pytest.raises(ValueError):
        D.reserve_dispatch(d, record["record_sha256"])
    assert not (d / "dispatch.json").exists()


def test_dynamic_legacy_review_fails_and_new_profile_passes_preflight(tmp_path):
    old = advance(prepared()[-1], {}, until="review")["next_request"]
    d, h = job(tmp_path, old)
    with pytest.raises(ValueError, match="invalid response schema"):
        D.freeze_dispatch(d, h, ARGS)
    assert not (d / "spawn-arguments.json").exists()
    new = advance(
        prepared(basis_changes={"schema_presentation_profile": S.PROFILE})[-1], {}, until="review"
    )["next_request"]
    (d / "request.json").write_bytes(raw(new))
    h = hashlib.sha256((d / "request.json").read_bytes()).hexdigest()
    frozen = D.freeze_dispatch(d, h, ARGS)
    assert D.reserve_dispatch(d, frozen["record_sha256"]) == ARGS


def test_schema_validation_is_mandatory_again_at_reservation(tmp_path, monkeypatch):
    d, h = job(tmp_path, request())
    frozen = D.freeze_dispatch(d, h, ARGS)

    def unavailable(_):
        raise S.SchemaDependencyError("formal validator became unavailable")

    monkeypatch.setattr(S, "check_schema", unavailable)
    with pytest.raises(S.SchemaDependencyError):
        D.reserve_dispatch(d, frozen["record_sha256"])
    assert not (d / "dispatch.json").exists()
    assert not (d / "response.json").exists()


@pytest.mark.parametrize(
    "change",
    [
        {"fork_turns": "all"},
        {"model": ""},
        {"message": ""},
        {"extra": 1},
        {"reasoning_effort": "unsupported"},
    ],
)
def test_other_dispatch_contract_errors_do_not_write_or_send(tmp_path, change):
    d, h = job(tmp_path, request())
    with pytest.raises(ValueError):
        D.freeze_dispatch(d, h, {**ARGS, **change})
    assert [p.name for p in d.iterdir()] == ["request.json"]


def test_stale_seals_leakage_symlinks_and_missing_dependency_fail_closed(tmp_path, monkeypatch):
    req = request()
    req["public"]["scenario"] = "changed after sealing"
    d, h = job(tmp_path, req)
    with pytest.raises(ValueError, match="seal"):
        D.freeze_dispatch(d, h, ARGS)
    leaked = request(private_mapping={"answer": "yes"})
    (d / "request.json").write_bytes(raw(leaked))
    h = hashlib.sha256((d / "request.json").read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="evaluator-only"):
        D.freeze_dispatch(d, h, ARGS)
    target = tmp_path / "request-copy"
    (d / "request.json").rename(target)
    (d / "request.json").symlink_to(target)
    with pytest.raises(ValueError, match="regular"):
        D.freeze_dispatch(d, h, ARGS)
    (d / "request.json").unlink()
    (d / "request.json").write_bytes(raw(request()))
    h = hashlib.sha256((d / "request.json").read_bytes()).hexdigest()
    import builtins

    original = builtins.__import__

    def no_schema(name, *args, **kwargs):
        if name == "jsonschema":
            raise ImportError("test dependency unavailable")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_schema)
    with pytest.raises(RuntimeError, match="declared jsonschema"):
        D.freeze_dispatch(d, h, ARGS)
    assert [p.name for p in d.iterdir()] == ["request.json"]
