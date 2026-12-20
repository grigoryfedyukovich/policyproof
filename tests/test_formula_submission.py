"""Regression coverage for native first-write authoring."""

import json
import shlex
import subprocess

import pytest
from app.dsl.ast import Expr
from app.translation.formula_models import FormulaReply
from app.translation.sat_diagnostics import probe

from bench.formula_final_capture import (
    capture,
    polarity_grounding_prompt,
    stage_submission,
    worker_launcher,
    worker_prompt,
)
from bench.formula_submission import (
    Submission,
    TargetIdentity,
    operation,
    preflight,
    procedure_assertion,
    question_query,
    scenario_premise,
)
from bench.fresh_grounded_campaign import _canonical, _sha
from bench.portfolio_corpus_journal import REPLY_FOOTER


@pytest.fixture
def assigned_job(tmp_path, request):
    public = {
        "policy_text": "Résidents may apply.",
        "scenario": "I am a résident. I have never applied. I think I received a waiver.",
        "question": getattr(request, "param", "Can I apply?"),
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
    "footer",
    (
        REPLY_FOOTER,
        "  \n**Next step** test.",
        " \n**Next step** test",
        " **Next step** test.",
        "**Next step** test",
    ),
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
        ("{invalid **Next step** test.", "task_complete", "malformed_response"),
        ("{} **Next step** test. **Next step** test.", "task_complete", "malformed_response"),
        ("{} different text **Next step** test.", "task_complete", "malformed_response"),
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
    reason = "The source refers to an undefined decision test. **Next step** test."
    raw = _canonical({"request_sha256": digest, "abstention": reason}).decode()
    with pytest.raises(ValueError, match="terminal event"):
        capture(job, native_journal((raw,), terminal=None))
    assert not (job / "native.jsonl").exists()
    result = capture(job, native_journal((raw,)))
    assert result["outcome"] == "worker_abstention"
    assert result["abstention_reason"] == reason
    assert result["failure"] is None
    assert not (job / "response.json").exists()


def test_capture_withholds_candidates_with_undeclared_symbols(assigned_job):
    job, _, digest = assigned_job
    response = formula()
    response["premise"] = {"op": "ref", "symbol_id": "missing_premise"}
    response["query"] = {"op": "ref", "symbol_id": "missing_query"}
    response["outputs"].append("missing_output")
    response["rules"][0]["evidence"] = ["this quote is absent"]
    response["rules"][0]["assertion"] = {
        "op": "and",
        "args": [
            {"op": "int", "int_value": 1},
            {"op": "not", "arg": {"op": "ref", "symbol_id": "missing_rule"}},
        ],
    }
    wire = _canonical({"request_sha256": digest, "response": response})
    replacement = _canonical({"request_sha256": digest, "response": formula()})
    journal = native_journal((wire.decode(),), (replacement.decode(),))

    result = capture(job, journal)

    assert result["outcome"] == "failure"
    assert result["failure"] == "undeclared_symbols"
    assert result["undeclared_symbols"] == [
        "missing_output",
        "missing_premise",
        "missing_query",
        "missing_rule",
    ]
    assert result["response_sha256"] is None
    assert result["unmatched_quotes"][0]["quote"] == "this quote is absent"
    assert not (job / "response.json").exists()
    assert (job / "first-final.bin").read_bytes() == wire
    rejected = (job / "rejected-candidate.json").read_bytes()
    assert result["rejected_candidate_sha256"] == _sha(rejected)
    expected = json.loads(wire)["response"]
    expected["rules"][0]["evidence"] = []
    assert json.loads(rejected)["response"] == expected
    assert capture(job, journal) == result


def test_unmatched_quotes_are_retained_outside_the_native_formula(assigned_job):
    job, public, digest = assigned_job
    response = formula()
    response["rules"][0]["evidence"] = ["this quote is absent", "may apply"]
    response["premise_evidence"] = ["a different scenario"]
    response["question_evidence"] = ["Can I apply?", "Can I appeal?"]
    raw = _canonical({"request_sha256": digest, "response": response})
    result = capture(job, native_journal((raw.decode(),)))

    assert result["outcome"] == "candidate"
    assert result["unmatched_quotes"] == [
        {"source": "scenario", "path": "premise_evidence[0]", "quote": "a different scenario"},
        {"source": "question", "path": "question_evidence[1]", "quote": "Can I appeal?"},
        {"source": "policy_text", "path": "rules[0].evidence[0]", "quote": "this quote is absent"},
    ]
    assert len(result["mechanical_issues"]) == 3
    assert (job / "first-final.bin").read_bytes() == raw
    envelope = json.loads((job / "response.json").read_bytes())
    start = public["policy_text"].index("may apply")
    response["rules"][0]["evidence"] = [
        {"start": start, "end": start + len("may apply"), "quote": "may apply"}
    ]
    response["premise_evidence"] = []
    response["question_evidence"] = [
        {"start": 0, "end": len("Can I apply?"), "quote": "Can I apply?"}
    ]
    assert envelope["response"] == response


def test_staged_formula_is_serialized_and_published_only_after_terminal_capture(assigned_job):
    job, _, digest = assigned_job
    response = formula()
    response["query"] = Expr.ref("allowed")
    staged = stage_submission(job, response)
    raw = (job / "first-submission.bin").read_bytes()
    assert staged["outcome"] == "candidate"
    assert staged["submission_sha256"] == _sha(raw)
    assert json.loads(raw)["request_sha256"] == digest
    assert not (job / "response.json").exists()

    journal = native_journal(("Submission staged.",))
    result = capture(job, journal)
    assert result["outcome"] == "candidate"
    assert result["submission_sha256"] == staged["submission_sha256"]
    assert (job / "first-final.bin").read_bytes() == b"Submission staged."
    query = json.loads((job / "response.json").read_bytes())["response"]["query"]
    assert query["op"] == "ref" and query["symbol_id"] == "allowed"
    assert capture(job, journal) == result
    with pytest.raises(ValueError, match="already terminal"):
        stage_submission(job, response)


@pytest.mark.parametrize(
    "make_prompt",
    (worker_prompt, polarity_grounding_prompt),
)
def test_worker_launcher_and_prompt_support_the_delivered_submission_wrapper(
    assigned_job, make_prompt
):
    job, _, digest = assigned_job
    request = job / "request.json"
    instruction = job / "instruction.txt"
    prompt = make_prompt(request)
    launcher = worker_launcher(instruction, request)
    instruction.write_text(prompt)
    assert "two tool calls" in launcher
    assert shlex.join(("/bin/cat", str(instruction), str(request))) in launcher
    assert prompt.startswith(worker_prompt(request))
    assert prompt.endswith("\n")
    assert "one separate exec_command call to stage your formula" in launcher
    assert 'begins immediately with {"request_sha256"' in prompt
    assert "Return a single JSON object followed only by the workspace footer" in prompt
    assert "Omit explanations, tool errors, headings, and code fences." in prompt

    wrapper = prompt.split("```sh\n", 1)[1].split("\n```", 1)[0]
    for example in (
        "Expr.ref('resident')",
        "Expr.boolean(True)",
        "Expr.integer(7)",
        "Expr.rational(2, 3)",
    ):
        assert example in prompt
    assignment = (
        f"response = {formula()!r}\n"
        "condition = operation('and', Expr.ref('resident'), Expr.boolean(True), "
        "operation('ge', Expr.integer(7), Expr.rational(2, 3)))\n"
        "response.update(scenario_premise([(condition, 'I am a résident.')]))\n"
        "target = TargetIdentity(symbol_id='allowed', actor='resident', action='apply', "
        "object='service', level='permission')\n"
        "response.update(question_query(target, polarity='positive', quote='Can I apply?'))"
    )
    command = wrapper.replace("# Define response here.", assignment)
    launched = subprocess.run(
        ["/bin/sh", "-c", command], capture_output=True, text=True, timeout=30, check=False
    )
    assert launched.returncode == 0, launched.stderr
    receipt = json.loads((job / "submission-check.json").read_bytes())
    raw = (job / "first-submission.bin").read_bytes()
    assert receipt["submission_sha256"] == _sha(raw)
    assert receipt["outcome"] == "candidate"
    assert receipt["mechanical_issues"] == []
    assert json.loads(raw)["request_sha256"] == digest
    assert capture(job, native_journal(("Submission staged.",)))["outcome"] == "candidate"


def test_malformed_staged_draft_cannot_be_replaced_by_another_submission(assigned_job):
    job, _, digest = assigned_job
    raw = b'{"response": {"rules": [}'
    staged = stage_submission(job, raw)
    assert staged["failure"] == "malformed_response"
    assert "line 1" in staged["mechanical_issues"][0]
    with pytest.raises(ValueError, match="Immutable artifact changed"):
        stage_submission(job, formula())
    later = _canonical({"request_sha256": digest, "response": formula()}).decode()
    result = capture(job, native_journal((later,)))
    assert result["failure"] == staged["failure"]
    assert result["submission_sha256"] == _sha(raw)
    assert (job / "first-submission.bin").read_bytes() == raw
    assert not (job / "response.json").exists()


@pytest.mark.parametrize("use_submission_tool", (False, True))
def test_capture_rejects_unsupported_operator_before_publishing_native_envelope(
    assigned_job, use_submission_tool
):
    job, _, digest = assigned_job
    response = formula()
    response["rules"][0]["assertion"]["consequent"]["op"] = "allowed"
    raw = _canonical({"request_sha256": digest, "response": response})
    if use_submission_tool:
        assert stage_submission(job, raw)["failure"] == "invalid_formula_schema"
        result = capture(job, native_journal(("Submission rejected.",)))
    else:
        result = capture(job, native_journal((raw.decode(),)))
    assert result["failure"] == "invalid_formula_schema"
    assert "rules.0.assertion.consequent.op" in result["mechanical_issues"][0]
    assert "input_value='allowed'" in result["mechanical_issues"][0]
    artifact = "first-submission.bin" if use_submission_tool else "first-final.bin"
    assert (job / artifact).read_bytes() == raw
    assert not (job / "response.json").exists()
    assert json.loads((job / "rejected-candidate.json").read_bytes())["response"] == response


def test_interruption_preserves_staged_draft_without_publishing_envelope(assigned_job):
    job, _, _ = assigned_job
    staged = stage_submission(job, formula())
    result = capture(job, native_journal(terminal="turn_aborted"))
    assert result["failure"] == "interrupted"
    assert result["submission_sha256"] == staged["submission_sha256"]
    assert result["draft_sha256"] is None
    assert not (job / "response.json").exists()


@pytest.mark.parametrize(
    "query",
    (
        Expr.boolean(False),
        Expr.boolean(True),
        operation("lt", Expr.integer(2), Expr.integer(3)),
    ),
)
def test_staged_query_without_references_is_preserved_and_withheld(assigned_job, query):
    job, _, _ = assigned_job
    response = formula() | {"query": query}
    staged = stage_submission(job, response)
    draft = (job / "first-submission.bin").read_bytes()
    assert not (job / "response.json").exists()

    result = capture(job, native_journal(("Submission rejected.",)))

    assert staged["failure"] == result["failure"] == "query_without_references"
    assert result["mechanical_issues"] == ["Query must reference at least one declared symbol"]
    assert result["submission_sha256"] == _sha(draft)
    assert result["response_sha256"] is None
    assert not (job / "response.json").exists()
    rejected = (job / "rejected-candidate.json").read_bytes()
    assert result["rejected_candidate_sha256"] == _sha(rejected)
    assert json.loads(rejected)["response"]["query"] == query.model_dump(mode="json")


def test_final_query_references_are_checked_under_nested_operators(assigned_job):
    job, _, digest = assigned_job
    response = formula() | {
        "premise": {"op": "bool", "bool_value": True},
        "query": {"op": "not", "arg": {"op": "ref", "symbol_id": "allowed"}},
    }
    raw = _canonical({"request_sha256": digest, "response": response})
    assert capture(job, native_journal((raw.decode(),)))["outcome"] == "candidate"


@pytest.mark.parametrize(
    ("exception_values", "expected"),
    (
        ((False, False), "REFUTED"),
        ((True, False), "OPEN"),
        ((False, True), "OPEN"),
        ((None, False), "OPEN"),
    ),
)
def test_submission_compiles_alternative_implication_exceptions(
    assigned_job, exception_values, expected
):
    job, _, _ = assigned_job
    response = formula()
    exceptions = ("exception_a", "exception_b")
    response["declarations"].extend({"symbol_id": name, "description": name} for name in exceptions)
    resident, allowed = Expr.ref("resident"), Expr.ref("allowed")
    observed = [
        Expr.ref(name) if value else operation("not", Expr.ref(name))
        for name, value in zip(exceptions, exception_values, strict=True)
        if value is not None
    ]
    response["premise"] = operation("and", resident, *observed)
    response["rules"][0]["assertion"] = operation(
        "implies",
        resident,
        operation("not", allowed),
        unless=tuple(Expr.ref(name) for name in exceptions),
    )
    assert stage_submission(job, response)["outcome"] == "candidate"
    assert capture(job, native_journal(("Submission staged.",)))["outcome"] == "candidate"
    submitted = json.loads((job / "response.json").read_bytes())["response"]
    native = FormulaReply.model_validate(submitted).model_dump(mode="json")
    assert probe(native, support=False)["finding"] == expected


def test_exception_arguments_require_an_implication():
    with pytest.raises(ValueError, match="Exceptions can only qualify an implication"):
        operation("not", Expr.ref("allowed"), unless=(Expr.ref("exception"),))


@pytest.mark.parametrize("level", ("eligibility", "approval", "award"))
def test_procedure_assertion_requires_a_procedural_target(level):
    target = TargetIdentity(
        symbol_id="destination", actor="applicant", action="apply", object="service", level=level
    )
    with pytest.raises(
        ValueError, match="A procedure requires an application or permission target"
    ):
        procedure_assertion(Expr.ref("resident"), target)


@pytest.mark.parametrize("level", ("application", "permission"))
def test_procedure_assertion_leaves_a_separate_eligibility_query_open(assigned_job, level):
    job, _, _ = assigned_job
    response = formula()
    target = TargetIdentity(
        symbol_id="application_route",
        actor="resident",
        action="apply online",
        object="service",
        level=level,
    )
    response["declarations"] = [
        {"symbol_id": "resident", "description": "Is a resident"},
        {"symbol_id": target.symbol_id, "description": "The online application route is available"},
        {"symbol_id": "eligible", "description": "Qualifies for the service", "role": "decision"},
    ]
    response["query"] = Expr.ref("eligible")
    response["outputs"] = ["eligible"]
    response["rules"][0]["assertion"] = procedure_assertion(Expr.ref("resident"), target)
    assert stage_submission(job, response)["outcome"] == "candidate"
    assert capture(job, native_journal(("Submission staged.",)))["outcome"] == "candidate"

    submitted = json.loads((job / "response.json").read_bytes())["response"]
    native = FormulaReply.model_validate(submitted).model_dump(mode="json")
    assert probe(native, support=False)["finding"] == "OPEN"
    native["query"] = Expr.ref(target.symbol_id).model_dump(mode="json")
    assert probe(native, support=False)["finding"] == "ENTAILED"


@pytest.mark.parametrize(
    ("assigned_job", "polarity", "expected"),
    (("Can I apply?", "positive", "ENTAILED"), ("Am I unable to apply?", "negative", "REFUTED")),
    indirect=["assigned_job"],
)
def test_question_query_preserves_polarity_and_binds_the_question(assigned_job, polarity, expected):
    job, public, _ = assigned_job
    target = TargetIdentity(
        symbol_id="allowed", actor="resident", action="apply", object="service", level="permission"
    )
    response = formula() | question_query(target, polarity=polarity, quote=public["question"])
    assert stage_submission(job, response)["outcome"] == "candidate"
    assert capture(job, native_journal(("Submission staged.",)))["outcome"] == "candidate"
    submitted = json.loads((job / "response.json").read_bytes())["response"]
    native = FormulaReply.model_validate(submitted)
    assert len(native.question_evidence) == 1
    native.question_evidence[0].check(public["question"])
    assert probe(native.model_dump(mode="json"), support=False)["finding"] == expected


def test_question_query_rejects_unknown_polarity():
    target = TargetIdentity(
        symbol_id="allowed", actor="resident", action="apply", object="service", level="permission"
    )
    with pytest.raises(ValueError, match="Question polarity must be positive or negative"):
        question_query(target, polarity="affirmative", quote="Can I apply?")


@pytest.mark.parametrize("include_observations", (False, True))
def test_scenario_premise_preserves_reports_without_asserting_them(
    assigned_job, include_observations
):
    job, public, _ = assigned_job
    response = formula()
    resident = Expr.ref("resident")
    never_applied = operation("not", Expr.ref("already_applied"))
    waiver = Expr.ref("received_waiver")
    response["declarations"].extend(
        [
            {"symbol_id": "already_applied", "description": "Has applied before"},
            {"symbol_id": "received_waiver", "description": "Has received a waiver"},
        ]
    )
    # Ask whether all three propositions are established in the scenario.
    response["query"] = operation("and", resident, never_applied, waiver)
    observations = (
        [(resident, "I am a résident."), (never_applied, "I have never applied.")]
        if include_observations
        else []
    )
    reported = "I think I received a waiver."
    note = "The dates of the program are unclear."
    response.update(
        scenario_premise(observations, reported_claims=[reported], uncertainties=[note])
    )
    staged = stage_submission(job, response)
    captured = capture(job, native_journal(("Submission staged.",)))
    assert staged["outcome"] == captured["outcome"] == "candidate"
    query_only = (
        ["received_waiver"] if include_observations else ["already_applied", "received_waiver"]
    )
    assert staged["query_only_symbols"] == captured["query_only_symbols"] == query_only

    submitted = json.loads((job / "response.json").read_bytes())["response"]
    reply = FormulaReply.model_validate(submitted)
    assert [citation.quote for citation in reply.premise_evidence] == [
        quote for _, quote in observations
    ]
    for citation in reply.premise_evidence:
        assert public["scenario"][citation.start : citation.end] == citation.quote
    assert list(reply.uncertainties) == [note, f"Reported claim: {reported}"]
    expected = (
        operation("and", resident, never_applied) if include_observations else Expr.boolean(True)
    )
    assert reply.premise == expected
    assert probe(reply.model_dump(mode="json"), support=False)["finding"] == "OPEN"
