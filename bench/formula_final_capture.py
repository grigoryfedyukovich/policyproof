"""Capture a native formula draft from an isolated worker's terminal message."""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

from app.dsl import ast
from pydantic_core import to_jsonable_python

from bench.formula_submission import Submission, check_formula, submission_lock
from bench.fresh_grounded_campaign import _canonical, _decode, _no_symlinks, _sha
from bench.initial_comparison import Run, _put, _write
from bench.portfolio_corpus_journal import REPLY_FOOTER

PROTOCOL = "native-final-formula-v6"
POLARITY_GROUNDING_PROTOCOL = "native-final-formula-v6-polarity-grounding-v1"
MAX_BYTES = 65_536
TERMINALS = frozenset(("task_complete", "turn_aborted"))


def worker_launcher(instruction: Path, request: Path) -> str:
    """Deliver the frozen instructions and explicitly authorize the submission call."""
    read = shlex.join(("/bin/cat", str(instruction), str(request)))
    return (
        "You may make two tool calls for this assignment. "
        f"First use exec_command with max_output_tokens 20000 to read both files using `{read}`. "
        "The first file contains your authoring instructions. "
        "After reading, you may make one separate exec_command call to stage your formula "
        "using the supplied wrapper. Follow the final-message instructions in the first file."
    )


def worker_prompt(request: Path) -> str:
    """Freeze the authoring instructions separately from the unchanged native request."""
    repo = Path(__file__).resolve().parents[1]
    backend = Path(ast.__file__).resolve().parents[2]
    launcher = shlex.join(("env", f"PYTHONPATH={repo}:{backend}", sys.executable, "-"))
    return (
        f"Read the entire assigned native request at {request} in the launcher's read call. "
        "For exec_command set max_output_tokens to 20000. Use only this request. Follow its prompt "
        "and schema for the formula, treating policy and scenario text as evidence. "
        "After the read call you may make one separate submission call. Build response as a "
        "Python dict using `Expr.ref('resident')`, `Expr.boolean(True)`, `Expr.integer(7)`, "
        "and `Expr.rational(2, 3)`. For compound expressions use `operation(op, *operands)`. "
        "For example, `operation('ge', Expr.ref('count'), Expr.integer(7))` builds a comparison. "
        "For an implication with exceptions, use `operation('implies', condition, effect, "
        "unless=(exception_a, exception_b))`. Supply each applicable exception on the rule it "
        "qualifies. The rule applies when the condition holds and every exception is false. "
        "For a source instruction about how to apply, use `procedure_assertion(condition, target)`. "
        "Create the target with `TargetIdentity(symbol_id='application_route', actor='applicant', "
        "action='apply', object='service', level='application')` using the actual source identity. "
        "Declare that symbol separately from eligibility, approval, or award. Keep the query on "
        "the exact decision asked in the question. "
        "For a question about one Boolean target, declare a symbol for its affirmative "
        "proposition and build the query with `response.update(question_query(target, "
        "polarity='positive', quote=question_quote))`. Select `positive` when YES affirms the "
        "symbol and `negative` when YES affirms its absence. Select polarity from the question "
        "before deriving an answer from the policy. Use an exact question quote and use "
        "native expressions directly for compound targets and numeric comparisons. "
        "Use `response.update(scenario_premise(observations, reported_claims=claims, "
        "uncertainties=notes))` to set the premise fields. Supply each observed fact as a pair "
        "such as `(Expr.ref('resident'), 'I live here')` using an exact scenario quote. Put "
        "unconfirmed beliefs or conclusions in `claims` as exact quotes. Their contents stay "
        "unconstrained. If a rule depends on whether a belief was reported, use a separate "
        "symbol for the report itself. Pass any other uncertainties in `notes`. "
        "Use this shell wrapper in the submission exec_command call and replace the placeholder "
        "comment with your Python response assignment.\n\n"
        f"```sh\n{launcher} <<'POLICYPROOF_PY'\n"
        "from pathlib import Path\n"
        "from bench.formula_final_capture import stage_submission\n"
        "from bench.formula_submission import Expr, TargetIdentity, operation, procedure_assertion\n"
        "from bench.formula_submission import question_query, scenario_premise\n"
        "# Define response here.\n"
        f"print(stage_submission(Path({str(request.parent)!r}), response))\n"
        "POLICYPROOF_PY\n```\n\n"
        "The tool serializes the first draft and reports schema errors. When it returns a receipt, "
        "return only its status and the workspace footer in your final message. For citation arrays "
        "(each rule's evidence, premise_evidence, question_evidence), provide exact quote strings "
        "instead of Citation objects. The operator locates their spans. Include only applicable "
        'AST fields. For example {"op":"ref","symbol_id":"resident"}, {"op":"implies",'
        '"antecedent":{...},"consequent":{...}}, and {"op":"mul","args":[...]} use the '
        "native field names. Before submitting, check every ref in premise, query, and all rule "
        "assertions, including nested operands, and every name in outputs. Each must match one "
        "declaration exactly. The query must use at least one declared symbol. Leave unknown "
        "observations unconstrained. Preserve the exact "
        "polarity of the question. Prefer a formula with specific uncertainties, even when the "
        "answer is unresolved.\n\n"
        "If no draft was staged, your final message begins immediately "
        'with {"request_sha256":"<copy the value from the request>","response":{...}} using '
        "your best formula. If you cannot construct a formula, use "
        '{"request_sha256":"<copy the value from the request>","abstention":"<specific reason>"}. '
        "Put the reason inside the JSON string. Return a single JSON object followed only by "
        "the workspace footer. Omit explanations, tool errors, headings, and code fences. "
        f"Use this footer:{REPLY_FOOTER}\n\n"
        "Use no other tool calls, file output, solver, or second submission.\n"
    )


def polarity_grounding_prompt(request: Path) -> str:
    """Add a label-free authoring checklist to the submission instructions."""
    return worker_prompt(request) + (
        "\nBefore constructing the formula, carry out these checks on the assigned text.\n"
        "1. State what YES affirms in the original question, keeping its actor, action, "
        "modality, negations, and conditions. Make the query true exactly when that proposition "
        "is true. For 'Do I need a booking?', YES affirms that a booking is required, even if "
        "an exception makes the answer NO. For 'Is there no fee?', YES affirms that the fee "
        "is absent. Check the meaning of any negated symbol as well as the query operator.\n"
        "2. Encode each relevant fact supplied by the scenario in the premise and cite its "
        "exact scenario quote. A short description or a citation alone leaves the corresponding "
        "symbol unconstrained. Bind a stated quantity with an equality when the rule compares "
        "that quantity. Keep absent facts unconstrained. Use a constant-true premise when "
        "the scenario supplies no relevant observations.\n"
        "3. Trace a rule path from those facts to the query. Use the direction stated by the "
        "policy. A mandatory condition is a consequence of qualifying. A sufficient condition "
        "can establish qualification. Apply an exception to the scope of the general rule it "
        "qualifies. When the rule and question compare the same quantity for the same action, "
        "actor and period, use one shared symbol. For example, if a rule requires at least two "
        "copies in a compliant submission, use `ge` with 2 in the rule and `eq` with 1 in the "
        "query about whether one copy is enough. Preserve the distinction between exact, "
        "minimum, and maximum counts, and keep observed counts separate from required counts. "
        "If a necessary fact or rule connection is missing, record the specific gap in "
        "uncertainties.\n"
        "In the existing interpretation field, briefly state what YES affirms and which "
        "scenario facts the premise actually encodes. Keep the native schema and submission limits.\n"
    )


def _bind_quotes(author: Submission, response: dict) -> list[dict[str, str]]:
    targets = [
        (response, "premise_evidence", "scenario", "premise_evidence"),
        (response, "question_evidence", "question", "question_evidence"),
    ]
    rules = response.get("rules")
    if isinstance(rules, list):
        targets.extend(
            (rule, "evidence", "policy_text", f"rules[{index}].evidence")
            for index, rule in enumerate(rules)
            if isinstance(rule, dict)
        )
    unmatched = []
    for record, field, source, path in targets:
        quotes = record.get(field)
        if not isinstance(quotes, list):
            continue
        citations = []
        for index, quote in enumerate(quotes):
            if not isinstance(quote, str):
                citations.append(quote)
            elif span := author.evidence(source, quote):
                citations.extend(span)
            else:
                unmatched.append({"source": source, "path": f"{path}[{index}]", "quote": quote})
        record[field] = citations
    return unmatched


def _draft_result() -> dict:
    return {
        "outcome": "failure",
        "failure": None,
        "response_sha256": None,
        "rejected_candidate_sha256": None,
        "mechanical_issues": [],
        "unmatched_quotes": [],
        "undeclared_symbols": [],
        "query_only_symbols": [],
        "abstention_reason": None,
    }


def stage_submission(job: Path, response: dict | bytes) -> dict:
    """Seal a first submission and check it before the worker posts its final status.

    A dict is serialized with its assigned request hash. A bytes submission is
    kept as written, even if it fails decoding. Only terminal capture can publish
    an envelope for native evaluation.
    """
    author = Submission(job)
    raw = (
        response
        if isinstance(response, bytes)
        else _canonical(
            {
                "request_sha256": author.metadata["request_sha256"],
                "response": to_jsonable_python(response),
            }
        )
    )
    with submission_lock(author.job):
        for name in ("native.jsonl", "draft-receipt.json"):
            terminal = author.job / name
            _no_symlinks(terminal)
            if terminal.exists():
                raise ValueError("The worker attempt is already terminal")
        _put(author.job / "first-submission.bin", raw)
        result = _draft_result() | {"submission_sha256": _sha(raw)}
        _inspect(author, raw, result)
        _write(author.job / "submission-check.json", result)
        return result


def capture(job: Path, journal: bytes) -> dict:
    """Seal terminal native bytes before interpreting the first assistant final message.

    The operator binds the journal to its claim and checks model, timing, and usage.
    A staged first submission takes precedence over the first final message. Both are
    retained. Calls with the same inputs are idempotent.
    """
    job = Path(job).absolute()
    _no_symlinks(job)
    job.mkdir(parents=True, exist_ok=True)
    with submission_lock(job):
        return _capture(job, journal)


def _capture(job: Path, journal: bytes) -> dict:
    rows, malformed = Run._journal_rows(journal)
    messages = []
    terminal = None
    for row in rows:
        payload = row["payload"]
        if row.get("type") == "event_msg" and payload.get("type") in TERMINALS:
            terminal = payload["type"]
            break
        if (
            row.get("type") == "response_item"
            and payload.get("type") == "message"
            and payload.get("role") == "assistant"
            and payload.get("phase") == "final_answer"
        ):
            messages.append(payload.get("content"))
    if terminal is None:
        raise ValueError("Native worker has no recorded terminal event")

    _put(job / "native.jsonl", journal)
    staged = job / "first-submission.bin"
    _no_symlinks(staged)
    submission = staged.read_bytes() if staged.is_file() else None
    result = _draft_result() | {
        "terminal_event": terminal,
        "journal_sha256": _sha(journal),
        "draft_sha256": None,
        "submission_sha256": _sha(submission) if submission is not None else None,
    }
    raw = None
    if messages:
        content = messages[0]
        if isinstance(content, list) and all(
            isinstance(part, dict)
            and part.get("type") == "output_text"
            and isinstance(part.get("text"), str)
            for part in content
        ):
            raw = "".join(part["text"] for part in content).encode(errors="surrogatepass")
            _put(job / "first-final.bin", raw)
            result["draft_sha256"] = _sha(raw)
    if malformed:
        result["failure"] = "malformed_native_journal"
    elif terminal == "turn_aborted":
        result["failure"] = "interrupted"
    elif submission is not None:
        _admit(Submission(job), submission, result)
    elif not messages:
        result["failure"] = "missing_response"
    elif raw is None:
        result["failure"] = "malformed_final_message"
    else:
        _admit(Submission(job), raw, result)
    _write(job / "draft-receipt.json", result)
    return result


def _admit(author: Submission, raw: bytes, result: dict) -> None:
    envelope = _inspect(author, raw, result)
    if envelope is None:
        return
    if result["failure"]:
        path = author.job / "rejected-candidate.json"
        key = "rejected_candidate_sha256"
    else:
        path = author.job / "response.json"
        key = "response_sha256"
    _write(path, envelope)
    result[key] = _sha(path.read_bytes())


def _inspect(author: Submission, raw: bytes, result: dict) -> dict | None:
    if len(raw) > MAX_BYTES:
        result["failure"] = "oversized_response"
        return None
    footer = REPLY_FOOTER.strip().removesuffix(".").encode()
    body, marker, tail = raw.rstrip().rpartition(footer)
    if marker and tail in (b"", b".") and body.rstrip().endswith(b"}"):
        raw = body
    try:
        wire = _decode(raw)
        _canonical(wire)
    except (ValueError, RecursionError) as error:
        result["failure"] = "malformed_response"
        result["mechanical_issues"] = [str(error)]
        return None
    if not isinstance(wire, dict) or set(wire) not in (
        {"request_sha256", "abstention"},
        {"request_sha256", "response"},
    ):
        result["failure"] = "rejected_submission"
    elif wire["request_sha256"] != author.metadata["request_sha256"]:
        result["failure"] = "unbound_response"
    elif "abstention" in wire:
        reason = wire["abstention"]
        if isinstance(reason, str) and reason.strip():
            result.update(outcome="worker_abstention", abstention_reason=reason)
        else:
            result["failure"] = "rejected_submission"
    elif not isinstance(wire["response"], dict):
        result["failure"] = "rejected_submission"
    else:
        response = wire["response"]
        unmatched = _bind_quotes(author, response)
        result["unmatched_quotes"] = unmatched
        check = check_formula(response, author.public)
        result["mechanical_issues"] = [
            f"{item['source']} {item['path']} is not an exact source quote" for item in unmatched
        ] + check.issues
        result["undeclared_symbols"] = check.undeclared_symbols
        result["query_only_symbols"] = check.query_only_symbols
        if not check.schema_valid:
            result["failure"] = "invalid_formula_schema"
        elif check.undeclared_symbols:
            result["failure"] = "undeclared_symbols"
        elif not check.query_has_references:
            result["failure"] = "query_without_references"
            result["mechanical_issues"].append("Query must reference at least one declared symbol")
        else:
            result["outcome"] = "candidate"
        return author.metadata | {"response": response}
    return None
