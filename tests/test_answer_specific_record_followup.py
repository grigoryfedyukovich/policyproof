"""Check the one-reply continuation against the actual sealed record runner."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from json import loads

import pytest

from bench import answer_specific_catalogue_records as catalogue
from bench import answer_specific_experiment_io as io
from bench import answer_specific_prediction_recovery as recovery
from bench import answer_specific_record_followup as followup
from bench import answer_specific_record_rule as rules
from bench import repair_evaluation_v2 as evaluation
from tests.test_answer_specific_complete_record import SCOPE, initial
from tests.test_answer_specific_prediction_recovery import forbid_dispatch
from tests.test_answer_specific_qualified_record_qa import register


def held(tmp_path, replies, *, direction=None, subjects=None, monkeypatch):
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    parent = tmp_path / "parent"
    parent.mkdir()
    pin, lookup = register(parent, replies, direction=direction, subjects=subjects)
    original = catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    assert original["outcome"]["answer"] == "abstain"
    child = tmp_path / "child"
    child.mkdir()
    return child, dict(
        parent_directory=parent, parent_registration_sha256=pin, parent_lookup=lookup
    )


def decode(raw, requested):
    return replace(requested, reply=loads(raw)["observed"], snapshot_sha256=io._digest(raw))


@pytest.mark.parametrize(
    ("raw", "answer", "reason"),
    [
        (b'{"observed":"yes"}', "yes", "qualified_record_rule_proved"),
        (b'{"observed":"no"}', "no", "qualified_record_rule_proved"),
        (b'{"observed":"unknown"}', "abstain", "record_unavailable"),
        (b'{"observed":"maybe"}', "abstain", "record_invalid"),
        (b"garbled", "abstain", "record_invalid"),
    ],
)
def test_one_exact_observation_is_captured_and_replayed(tmp_path, monkeypatch, raw, answer, reason):
    run, parent = held(tmp_path, ("no", "unknown"), monkeypatch=monkeypatch)
    original = {
        path: path.read_bytes() for path in parent["parent_directory"].rglob("*") if path.is_file()
    }
    pending = followup.prepare(run, **parent, reachable_fields=(0, 1))
    assert pending is not None and pending.field_index == 1
    request_raw = (pending.reply_directory / "request.json").read_bytes()
    request = loads(request_raw)
    assert request["question"] == pending.question
    assert set(request) == {
        "protocol",
        "parent_registration_sha256",
        "parent_result_sha256",
        "field_index",
        "question",
        "record_identity",
    }
    kwargs = {"request_sha256": pending.request_sha256, "extract": decode}
    assert followup.resume(run, **parent, **kwargs)["status"] == "waiting_for_reply"
    receipt = io.capture_reply(pending.reply_directory, pending.request_sha256, raw)
    with pytest.raises(FileExistsError):
        io.capture_reply(pending.reply_directory, pending.request_sha256, b'{"observed":"yes"}')
    result = followup.resume(run, **parent, **kwargs)
    assert result == followup.resume(run, **parent, **kwargs)
    assert result["receipt"] == receipt
    assert result["outcome"]["answer"] == answer and result["outcome"]["reason"] == reason
    if answer != "abstain":
        use = result["outcome"]["support"][-1]
        assert use["field_index"] == pending.field_index
        assert use["observation"]["snapshot_sha256"] == receipt["raw_sha256"]
    assert all(path.read_bytes() == body for path, body in original.items())


@pytest.mark.parametrize("mismatch", ["scope", "snapshot_sha256", "question", "field"])
def test_independently_extracted_reply_must_match_target_and_bytes(tmp_path, monkeypatch, mismatch):
    run, parent = held(tmp_path, ("no", "unknown"), monkeypatch=monkeypatch)
    pending = followup.prepare(run, **parent, reachable_fields=(1,))
    io.capture_reply(pending.reply_directory, pending.request_sha256, b'{"observed":"yes"}')

    def wrong(raw, requested):
        return replace(decode(raw, requested), **{mismatch: "wrong"})

    result = followup.resume(run, **parent, request_sha256=pending.request_sha256, extract=wrong)
    assert result["outcome"] == {"answer": "abstain", "reason": "record_invalid"}
    with pytest.raises(ValueError, match="frozen bytes changed"):
        followup.resume(run, **parent, request_sha256=pending.request_sha256, extract=decode)
    assert not (run / "proof").exists()


def test_unreachable_and_nondeciding_one_sided_replies_stay_open(tmp_path, monkeypatch):
    run, parent = held(tmp_path, ("no", "unknown"), direction="necessary", monkeypatch=monkeypatch)
    assert followup.prepare(run, **parent, reachable_fields=(0,)) is None
    assert not list(run.iterdir())
    pending = followup.prepare(run, **parent, reachable_fields=(1,))
    with pytest.raises(ValueError, match="reachable fields"):
        followup.prepare(run, **parent, reachable_fields=())
    io.capture_reply(pending.reply_directory, pending.request_sha256, b'{"observed":"yes"}')
    result = followup.resume(run, **parent, request_sha256=pending.request_sha256, extract=decode)
    assert result["outcome"]["answer"] == "abstain"
    assert result["outcome"]["reason"] == "qualified_record_rule_missing_converse"


@pytest.mark.parametrize(
    ("raw", "expected", "support"),
    [
        (b'["no","no"]', "no", [0, 1]),
        (b'["yes",null]', "yes", [0]),
        (b'[null,"yes"]', "yes", [1]),
        (b'["no",null]', "abstain", []),
        (b"[null,null]", "abstain", []),
        (b'["no","other"]', "abstain", []),
        (b'["no","no","no"]', "abstain", []),
    ],
)
def test_one_record_returns_multiple_independently_verified_fields(
    tmp_path, monkeypatch, raw, expected, support
):
    run, parent = held(tmp_path, ("unknown", "unknown"), monkeypatch=monkeypatch)
    parent_tree = {
        path: path.read_bytes() for path in parent["parent_directory"].rglob("*") if path.is_file()
    }
    pending = followup.prepare_record(run, **parent, reachable_fields=(0, 1))
    assert pending is not None and pending.field_indices == (0, 1)
    assert [
        row["field_index"]
        for row in loads((pending.reply_directory / "request.json").read_bytes())["fields"]
    ] == [0, 1]
    io.capture_reply(pending.reply_directory, pending.request_sha256, raw)

    def extract(body, facts):
        return tuple(
            replace(fact, reply=value, snapshot_sha256=io._digest(body))
            if value is not None
            else None
            for value, fact in zip(loads(body), facts, strict=True)
        )

    def replay():
        return followup.resume_record(
            run, **parent, request_sha256=pending.request_sha256, extract=extract
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(replay) for _ in range(2)]
        results = [task.result() for task in futures]
    assert results[0] == results[1]
    outcome = results[0]["outcome"]
    assert outcome["answer"] == expected
    assert [row["field_index"] for row in outcome.get("support", [])] == support
    assert all(
        row["observation"]["snapshot_sha256"] == io._digest(raw)
        for row in outcome.get("support", [])
    )
    if raw in (b'["no","other"]', b'["no","no","no"]'):
        assert outcome == {"answer": "abstain", "reason": "record_invalid"}
        assert not (run / "proof").exists()
    assert all(path.read_bytes() == previous for path, previous in parent_tree.items())


def test_one_lookup_rejects_an_observation_with_a_different_source_pin(tmp_path, monkeypatch):
    run, parent = held(tmp_path, ("unknown", "unknown"), monkeypatch=monkeypatch)
    pending = followup.prepare_record(run, **parent, reachable_fields=(0, 1))
    assert pending is not None
    raw = b'["yes","no"]'
    io.capture_reply(pending.reply_directory, pending.request_sha256, raw)

    def mixed(body, facts):
        return (
            replace(facts[0], reply="yes", snapshot_sha256=io._digest(body)),
            replace(facts[1], reply="no", snapshot_sha256=io._digest(b"other source bytes")),
        )

    result = followup.resume_record(
        run, **parent, request_sha256=pending.request_sha256, extract=mixed
    )
    assert result["outcome"] == {"answer": "abstain", "reason": "record_invalid"}
    assert not (run / "proof").exists()


@pytest.mark.parametrize(
    ("prepare", "resume"),
    [(followup.prepare, followup.resume), (followup.prepare_record, followup.resume_record)],
)
def test_response_free_acquisition_closes_without_a_second_lookup(
    tmp_path, monkeypatch, prepare, resume
):
    run, parent = held(tmp_path, ("unknown", "unknown"), monkeypatch=monkeypatch)
    pending = prepare(run, **parent, reachable_fields=(0, 1))
    assert pending is not None
    kwargs = {"request_sha256": pending.request_sha256, "extract": forbid_dispatch}
    assert resume(run, **parent, **kwargs)["status"] == "waiting_for_reply"
    receipt = followup.close_without_reply(pending, "acquisition_timeout")
    with pytest.raises(FileExistsError):
        io.capture_reply(pending.reply_directory, pending.request_sha256, b'["yes","yes"]')
    with pytest.raises(FileExistsError):
        followup.close_without_reply(pending, "no_response")
    result = resume(run, **parent, **kwargs)
    assert result == resume(run, **parent, **kwargs)
    assert result["outcome"] == {"answer": "abstain", "reason": "acquisition_timeout"}
    assert result["receipt"] == receipt
    assert not (run / "proof").exists()


@pytest.mark.parametrize(
    ("first_value", "needs_second"), [("no", True), ("yes", False), ("unknown", False)]
)
def test_opt_in_first_record_only_promotes_a_viable_exact_second(
    tmp_path, monkeypatch, first_value, needs_second
):
    run, parent = held(
        tmp_path,
        ("unknown", "unknown"),
        direction="necessary",
        subjects=("first", "second"),
        monkeypatch=monkeypatch,
    )
    assert followup.prepare_record(run, **parent, reachable_fields=(0, 1)) is None
    ticket = followup.prepare_record(run, **parent, reachable_fields=(0, 1), max_records=2)
    assert ticket is not None and ticket.field_indices == (0,) and ticket.next_fields == (1,)
    assert loads((ticket.reply_directory / "request.json").read_bytes())["next_fields"] == [1]
    raw = io._canonical(first_value)
    io.capture_reply(ticket.reply_directory, ticket.request_sha256, raw)

    def extract(body, expected):
        (field,) = expected
        return (replace(field, reply=loads(body), snapshot_sha256=io._digest(body)),)

    result = followup.resume_record(
        run, **parent, request_sha256=ticket.request_sha256, extract=extract
    )
    assert result["outcome"]["answer"] == "abstain"
    assert result.get("next_record_fields") == ([1] if needs_second else None)
    if not needs_second:
        return

    second = tmp_path / "second"
    second.mkdir()
    source = run / "proof"
    pin = result["proof_registration_sha256"]
    lookup = catalogue.reopen_catalogue_hold(source, registration_sha256=pin)
    new = followup.prepare_record(
        second,
        parent_directory=source,
        parent_registration_sha256=pin,
        parent_lookup=lookup,
        reachable_fields=tuple(result["next_record_fields"]),
    )
    assert new is not None and new.field_indices == (1,) and new.next_fields == ()
    raw2 = b'"no"\n'
    io.capture_reply(new.reply_directory, new.request_sha256, raw2)
    proved = followup.resume_record(
        second,
        parent_directory=source,
        parent_registration_sha256=pin,
        parent_lookup=lookup,
        request_sha256=new.request_sha256,
        extract=extract,
    )
    assert proved["outcome"]["answer"] == "no" and "next_record_fields" not in proved
    assert {item["observation"]["snapshot_sha256"] for item in proved["outcome"]["support"]} == {
        io._digest(raw),
        io._digest(raw2),
    }


def test_two_record_budget_cannot_offer_three_required_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    source, dest = tmp_path / "original", tmp_path / "lookup"
    source.mkdir()
    dest.mkdir()
    rule = rules.RecordRule(
        any_of=(tuple(rules.RecordLiteral(field_index=i, equals="yes") for i in range(3)),)
    )
    pin, lookup = register(
        source,
        ("unknown", "unknown", "unknown"),
        rule,
        condition="the room is open, the manager approved, and the certificate is present",
        direction="sufficient",
        subjects=("first", "second", "third"),
    )
    catalogue.resume_catalogue(source, registration_sha256=pin, lookup=lookup)
    assert (
        followup.prepare_record(
            dest,
            parent_directory=source,
            parent_registration_sha256=pin,
            parent_lookup=lookup,
            reachable_fields=(0, 1, 2),
            max_records=2,
        )
        is None
    )
    assert not list(dest.iterdir())


@pytest.mark.parametrize(
    ("direction", "first_value", "first_answer", "second_answer"),
    [
        (None, "yes", "yes", None),
        (None, "no", "abstain", "no"),
        ("sufficient", "no", "abstain", "yes"),
        ("sufficient", "unknown", "abstain", None),
    ],
)
def test_second_record_can_extend_a_one_record_plan(
    tmp_path, monkeypatch, direction, first_value, first_answer, second_answer
):
    run, parent = held(
        tmp_path,
        ("unknown", "unknown"),
        direction=direction,
        subjects=("first", "second"),
        monkeypatch=monkeypatch,
    )
    ticket = followup.prepare_record(run, **parent, reachable_fields=(0, 1), max_records=2)
    assert ticket.field_indices == (0,) and ticket.next_fields == (1,)
    assert loads((ticket.reply_directory / "request.json").read_bytes())["next_fields"] == [1]

    def extract(body, fields):
        (requested,) = fields
        return (decode(body, requested),)

    io.capture_reply(
        ticket.reply_directory, ticket.request_sha256, io._canonical({"observed": first_value})
    )
    result = followup.resume_record(
        run, **parent, request_sha256=ticket.request_sha256, extract=extract
    )
    assert result["outcome"]["answer"] == first_answer
    assert result.get("next_record_fields") == ([1] if second_answer is not None else None)
    if second_answer is None:
        return

    source = run / "proof"
    pin = result["proof_registration_sha256"]
    lookup = catalogue.reopen_catalogue_hold(source, registration_sha256=pin)
    second = tmp_path / "second"
    second.mkdir()
    kwargs = {
        "parent_directory": source,
        "parent_registration_sha256": pin,
        "parent_lookup": lookup,
    }
    next_ticket = followup.prepare_record(
        second, **kwargs, reachable_fields=tuple(result["next_record_fields"])
    )
    assert next_ticket.field_indices == (1,) and not next_ticket.next_fields
    io.capture_reply(
        next_ticket.reply_directory,
        next_ticket.request_sha256,
        io._canonical({"observed": second_answer}),
    )
    proof = followup.resume_record(
        second, **kwargs, request_sha256=next_ticket.request_sha256, extract=extract
    )
    assert proof["outcome"]["answer"] == second_answer


def test_sealed_single_lookup_stays_single_if_reopened_with_larger_budget(tmp_path, monkeypatch):
    run, parent = held(
        tmp_path, ("unknown", "unknown"), subjects=("first", "second"), monkeypatch=monkeypatch
    )
    ticket = followup.prepare_record(run, **parent, reachable_fields=(0, 1))
    assert ticket.field_indices == (0,) and not ticket.next_fields
    assert followup.prepare_record(run, **parent, reachable_fields=(0, 1), max_records=2) == ticket
    assert "next_fields" not in loads((ticket.reply_directory / "request.json").read_bytes())


def test_chain_restarts_the_same_second_ticket_and_replays_read_only(tmp_path, monkeypatch):
    run, parent = held(
        tmp_path, ("unknown", "unknown"), subjects=("first", "second"), monkeypatch=monkeypatch
    )
    first = followup.prepare_record(run, **parent, reachable_fields=(0, 1), max_records=2)

    def extract(body, fields):
        (requested,) = fields
        return (decode(body, requested),)

    def restart():
        lookup = catalogue.reopen_catalogue_hold(
            parent["parent_directory"], registration_sha256=parent["parent_registration_sha256"]
        )
        return followup.resume_record_chain(
            run,
            parent_directory=parent["parent_directory"],
            parent_registration_sha256=parent["parent_registration_sha256"],
            parent_lookup=lookup,
            request_sha256=first.request_sha256,
            extract=extract,
        )

    waiting = restart()
    assert waiting.first["status"] == "waiting_for_reply" and waiting.second_ticket is None
    assert not (run / "next-record").exists()
    raw_first = b'{"observed":"no"}'
    io.capture_reply(first.reply_directory, first.request_sha256, raw_first)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(restart) for _ in range(2)]
        pending, identical = [future.result() for future in futures]
    assert pending == identical
    assert pending.first["outcome"]["answer"] == "abstain"
    ticket = pending.second_ticket
    assert ticket.field_indices == (1,) and not ticket.next_fields
    assert ticket.reply_directory.parent == run / "next-record"
    assert pending.second["status"] == "waiting_for_reply"
    raw_second = b'{"observed":"no"}\n'
    io.capture_reply(ticket.reply_directory, ticket.request_sha256, raw_second)
    with pytest.raises(FileExistsError):
        io.capture_reply(ticket.reply_directory, ticket.request_sha256, b'{"observed":"yes"}')
    sealed = restart()
    assert sealed.second["outcome"]["answer"] == "no"
    assert "next_record_fields" not in sealed.second
    assert {
        entry["observation"]["snapshot_sha256"] for entry in sealed.second["outcome"]["support"]
    } == {
        io._digest(raw_first),
        io._digest(raw_second),
    }

    def deny_write(*args, **kwargs):
        pytest.fail("sealed chain attempted to write")

    monkeypatch.setattr(recovery, "_publish", deny_write)
    monkeypatch.setattr(type(run), "mkdir", deny_write)
    assert restart() == sealed


def test_chain_has_no_successor_after_decisive_first_record(tmp_path, monkeypatch):
    run, parent = held(
        tmp_path, ("unknown", "unknown"), subjects=("first", "second"), monkeypatch=monkeypatch
    )
    first = followup.prepare_record(run, **parent, reachable_fields=(0, 1), max_records=2)
    io.capture_reply(first.reply_directory, first.request_sha256, b'{"observed":"yes"}')
    settled = followup.resume_record_chain(
        run,
        **parent,
        request_sha256=first.request_sha256,
        extract=lambda body, fields: (decode(body, fields[0]),),
    )
    assert settled.first["outcome"]["answer"] == "yes"
    assert settled.second is None and settled.second_ticket is None
    assert not (run / "next-record").exists()


@pytest.mark.parametrize(
    ("failure", "direction", "reason", "offers_next"),
    [
        ("acquisition_timeout", None, "acquisition_timeout", True),
        ("acquisition_failed", None, "acquisition_failed", True),
        ("no_response", None, "no_response", True),
        ("unknown", None, "record_unavailable", True),
        ("wrong record", None, "record_invalid", False),
        ("acquisition_timeout", "necessary", "acquisition_timeout", False),
    ],
)
def test_independent_recovery_preserves_unavailable_first_record(
    tmp_path, monkeypatch, failure, direction, reason, offers_next
):
    run, parent = held(
        tmp_path,
        ("unknown", "unknown"),
        direction=direction,
        subjects=("first", "second"),
        monkeypatch=monkeypatch,
    )
    first = followup.prepare_record(run, **parent, reachable_fields=(0, 1), max_records=2)
    if failure in {"unknown", "wrong record"}:
        first_raw = io._canonical({"observed": "unknown", "wrong": failure == "wrong record"})
        receipt = io.capture_reply(first.reply_directory, first.request_sha256, first_raw)
    else:
        receipt = followup.close_without_reply(first, failure)

    def extract(body, fields):
        (requested,) = fields
        captured = decode(body, requested)
        if loads(body).get("wrong"):
            captured = replace(captured, subject="unrelated record")
        return (captured,)

    def resume():
        return followup.resume_record_chain(
            run, **parent, request_sha256=first.request_sha256, extract=extract
        )

    initial = resume()
    assert initial.first["outcome"] == {"answer": "abstain", "reason": reason}
    assert initial.first["receipt"] == receipt
    assert not (run / "proof").exists()
    assert bool(initial.second_ticket) == offers_next
    if not offers_next:
        assert not (run / "next-record").exists()
        return

    ticket = initial.second_ticket
    assert ticket.field_indices == (1,) and not ticket.next_fields
    assert loads((run / "next-record" / "first-result.json").read_bytes()) == {
        "first_request_sha256": first.request_sha256,
        "first_result_sha256": io._digest((run / "result.json").read_bytes()),
        "second_request_sha256": ticket.request_sha256,
    }
    raw = b'{"observed":"yes"}'
    io.capture_reply(ticket.reply_directory, ticket.request_sha256, raw)
    result = resume()
    assert result.first == initial.first and result.second_ticket == ticket
    assert result.second["outcome"]["answer"] == "yes"
    (observation,) = result.second["outcome"]["support"]
    assert observation["field_index"] == 1
    assert observation["observation"]["snapshot_sha256"] == io._digest(raw)
    assert resume() == result


@pytest.mark.parametrize(
    ("selector", "reachable", "next_field", "wrong_record"),
    [
        ("yes", (0, 1, 2), 1, False),
        ("no", (0, 1, 2), 2, False),
        ("no", (0, 1, 2), 2, True),
        ("no", (0, 1), None, False),
        ("unknown", (0, 1, 2), None, False),
    ],
)
def test_adaptive_successor_stays_within_the_resolved_branch_and_budget(
    tmp_path, monkeypatch, selector, reachable, next_field, wrong_record
):
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    parent, run = tmp_path / "original", tmp_path / "lookup"
    parent.mkdir()
    run.mkdir()
    rule = rules.RecordRule.model_validate(
        {
            "any_of": [
                [{"field_index": 0, "equals": "yes"}, {"field_index": 1, "equals": "yes"}],
                [{"field_index": 0, "equals": "no"}, {"field_index": 2, "equals": "yes"}],
            ]
        }
    )
    pin, lookup = register(
        parent,
        ("unknown", "unknown", "unknown"),
        rule,
        condition=(
            "the room is open and the manager approved, "
            "or the room is closed and a certificate is present"
        ),
        subjects=("selector register", "approval record", "certificate record"),
    )
    catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    binding = {
        "parent_directory": parent,
        "parent_registration_sha256": pin,
        "parent_lookup": lookup,
    }
    first = followup.prepare_record(
        run, **binding, reachable_fields=reachable, max_records=2, adaptive_successor=True
    )
    assert first.field_indices == (0,)
    assert first.next_fields == reachable[1:]
    raw_request = loads((first.reply_directory / "request.json").read_bytes())
    assert raw_request["protocol"] == (
        followup.SELECT_SECOND_PROTOCOL if len(reachable) == 3 else followup.PAIR_PROTOCOL
    )
    io.capture_reply(
        first.reply_directory, first.request_sha256, io._canonical({"observed": selector})
    )

    def extract(body, fields):
        (requested,) = fields
        captured = decode(body, requested)
        if loads(body).get("wrong"):
            captured = replace(captured, subject="unselected record")
        return (captured,)

    args = {"request_sha256": first.request_sha256, "extract": extract}
    opened = followup.resume_record_chain(run, **binding, **args)
    assert opened.first["outcome"]["answer"] == "abstain"
    if next_field is None:
        assert opened.second_ticket is None and not (run / "next-record").exists()
        return
    second = opened.second_ticket
    assert second.field_indices == (next_field,) and not second.next_fields
    assert opened.first["next_record_fields"] == [next_field]
    io.capture_reply(
        second.reply_directory,
        second.request_sha256,
        io._canonical({"observed": "yes", "wrong": wrong_record}),
    )
    terminal = followup.resume_record_chain(run, **binding, **args)
    assert terminal.first == opened.first and terminal.second_ticket == second
    if wrong_record:
        assert terminal.second["outcome"] == {"answer": "abstain", "reason": "record_invalid"}
    else:
        proof = terminal.second["outcome"]
        assert proof["answer"] == "yes"
        assert [item["field_index"] for item in proof["support"]] == [0, next_field]
    assert "next_record_fields" not in terminal.second
    assert list((run / "next-record").glob("j-*/response.json")) == [
        second.reply_directory / "response.json"
    ]


def test_adaptive_successor_collects_all_fields_of_only_the_selected_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    parent, run = tmp_path / "original", tmp_path / "lookup"
    parent.mkdir()
    run.mkdir()
    request = initial()
    policy = (
        "For an open room, reservation requires staff permission, two signatures and a valid time. "
        "For a closed room, a door pass suffices."
    )
    public = {**request["public"], "policy_text": policy}
    target = evaluation.seal_target(public, request["semantic_target"]["target"])
    scopes = ("room register", "room register", "reservation", "reservation", "door record")
    fields = ("open", "permission", "signed", "time", "door")
    required = tuple(
        (
            catalogue.CatalogueFact(
                "published record",
                scope,
                field,
                SCOPE,
                f"Is {field} recorded?",
                io._digest(b"unobserved"),
                "unknown",
            ),
            policy,
        )
        for scope, field in zip(scopes, fields, strict=True)
    )
    rule = rules.RecordRule(
        any_of=(
            tuple(rules.RecordLiteral(field_index=index, equals="yes") for index in range(4)),
            (
                rules.RecordLiteral(field_index=0, equals="no"),
                rules.RecordLiteral(field_index=4, equals="yes"),
            ),
        )
    )
    pin, lookup = catalogue.register_catalogue(
        parent,
        public,
        required=required,
        semantic_target=target,
        rule=rule,
        argv=["/usr/bin/false"],
        cwd=parent,
        timeout_seconds=1,
    )
    catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    binding = {
        "parent_directory": parent,
        "parent_registration_sha256": pin,
        "parent_lookup": lookup,
    }
    first = followup.prepare_record(
        run, **binding, reachable_fields=(0, 1, 2, 3, 4), max_records=2, adaptive_successor=True
    )
    assert first.field_indices == (0, 1) and first.next_fields == (2, 3, 4)

    def extract(body, facts):
        captured = loads(body)
        assert {fact.subject for fact in facts} == {captured["record"]}
        return tuple(
            replace(fact, reply=captured["observed"][fact.field], snapshot_sha256=io._digest(body))
            for fact in facts
        )

    source = b'{"record":"room register","observed":{"open":"yes","permission":"yes"}}'
    io.capture_reply(first.reply_directory, first.request_sha256, source)
    progress = followup.resume_record_chain(
        run, **binding, request_sha256=first.request_sha256, extract=extract
    )
    second = progress.second_ticket
    assert second.field_indices == (2, 3) and not second.next_fields
    assert {fact.subject for fact in second.facts} == {"reservation"}
    reply = b'{"record":"reservation","observed":{"signed":"yes","time":"yes"}}'
    io.capture_reply(second.reply_directory, second.request_sha256, reply)
    result = followup.resume_record_chain(
        run, **binding, request_sha256=first.request_sha256, extract=extract
    )
    assert result.second["outcome"]["answer"] == "yes"
    support = result.second["outcome"]["support"]
    assert [row["field_index"] for row in support] == [0, 1, 2, 3]
    assert [row["observation"]["snapshot_sha256"] for row in support] == [
        io._digest(source),
        io._digest(source),
        io._digest(reply),
        io._digest(reply),
    ]


@pytest.mark.parametrize(("selector", "second_field"), [("no", 0), ("yes", 2)])
def test_complete_plan_starts_with_selector_even_when_listed_later(
    tmp_path, monkeypatch, selector, second_field
):
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    parent, legacy, run = (tmp_path / name for name in ("original", "legacy", "complete"))
    for directory in (parent, legacy, run):
        directory.mkdir()
    rule = rules.RecordRule.model_validate(
        {
            "any_of": [
                [{"field_index": 1, "equals": "no"}, {"field_index": 0, "equals": "yes"}],
                [{"field_index": 1, "equals": "yes"}, {"field_index": 2, "equals": "yes"}],
            ]
        }
    )
    pin, lookup = register(
        parent,
        ("unknown", "unknown", "unknown"),
        rule,
        condition=(
            "the room is open and no manager override is recorded, "
            "or a manager override and a valid certificate are both recorded"
        ),
        subjects=("room register", "manager override register", "certificate record"),
    )
    catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    binding = {
        "parent_directory": parent,
        "parent_registration_sha256": pin,
        "parent_lookup": lookup,
    }
    options = {"reachable_fields": (0, 1, 2), "max_records": 2, "adaptive_successor": True}
    old_ticket = followup.prepare_record(legacy, **binding, **options)
    assert old_ticket.field_indices == (0,)
    old_request = (old_ticket.reply_directory / "request.json").read_bytes()
    assert (
        followup.prepare_record(legacy, **binding, **options, prefer_complete_coverage=True)
        == old_ticket
    )
    assert (old_ticket.reply_directory / "request.json").read_bytes() == old_request

    ticket = followup.prepare_record(run, **binding, **options, prefer_complete_coverage=True)
    assert ticket.field_indices == (1,) and ticket.next_fields == (0, 2)
    sealed = loads((ticket.reply_directory / "request.json").read_bytes())
    assert sealed["protocol"] == followup.COMPLETE_PLAN_PROTOCOL
    io.capture_reply(
        ticket.reply_directory, ticket.request_sha256, io._canonical({"observed": selector})
    )

    def extract(body, facts):
        return tuple(decode(body, fact) for fact in facts)

    args = {"request_sha256": ticket.request_sha256, "extract": extract}
    progress = followup.resume_record_chain(run, **binding, **args)
    second = progress.second_ticket
    assert second.field_indices == (second_field,) and not second.next_fields
    io.capture_reply(second.reply_directory, second.request_sha256, b'{"observed":"yes"}')
    terminal = followup.resume_record_chain(run, **binding, **args)
    assert terminal.second["outcome"]["answer"] == "yes"
    assert "next_record_fields" not in terminal.second


def test_complete_single_record_plan_can_close_without_reply(tmp_path, monkeypatch):
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    parent, run = tmp_path / "original", tmp_path / "lookup"
    parent.mkdir()
    run.mkdir()
    pin, lookup = register(parent, ("unknown", "unknown"))
    catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    binding = {
        "parent_directory": parent,
        "parent_registration_sha256": pin,
        "parent_lookup": lookup,
    }
    ticket = followup.prepare_record(
        run,
        **binding,
        reachable_fields=(0, 1),
        max_records=2,
        adaptive_successor=True,
        prefer_complete_coverage=True,
    )
    assert ticket.field_indices == (0, 1) and not ticket.next_fields
    followup.close_without_reply(ticket, "acquisition_timeout")
    result = followup.resume_record_chain(
        run, **binding, request_sha256=ticket.request_sha256, extract=forbid_dispatch
    )
    assert result.first["outcome"] == {"answer": "abstain", "reason": "acquisition_timeout"}
    assert result.second_ticket is None and not (run / "next-record").exists()
