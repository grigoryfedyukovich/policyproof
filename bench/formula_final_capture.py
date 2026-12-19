"""Capture a native formula draft from an isolated worker's terminal message."""

from __future__ import annotations

from pathlib import Path

from bench.formula_submission import Submission, preflight
from bench.fresh_grounded_campaign import _canonical, _decode, _sha
from bench.initial_comparison import Run, _put, _write
from bench.portfolio_corpus_journal import REPLY_FOOTER

PROTOCOL = "native-final-formula-v1"
MAX_BYTES = 65_536
TERMINALS = frozenset(("task_complete", "turn_aborted"))


def worker_prompt(request: Path) -> str:
    """Freeze the authoring instructions separately from the unchanged native request."""
    return (
        f"Read the entire assigned native request at {request} using one read-only tool call. "
        "For exec_command set max_output_tokens to 20000. Use only this request. Follow its prompt "
        "and schema for the formula, treating policy and scenario text as evidence. "
        "Make no further tool calls. Your first final message is the submission. "
        'Return exactly one JSON object of the form {"request_sha256":"<copy the value from the '
        'request>","response":{...}}. Put your FormulaReply inside response. For citation arrays '
        "(each rule's evidence, premise_evidence, question_evidence), provide exact quote strings "
        "instead of Citation objects. The operator locates their spans. Include only applicable "
        'AST fields. For example {"op":"ref","symbol_id":"resident"}, {"op":"implies",'
        '"antecedent":{...},"consequent":{...}}, and {"op":"mul","args":[...]} use the '
        "native field names. Declare each symbol once. Preserve unknown facts and the exact "
        "polarity of the question. Prefer a formula with specific uncertainties, even when the "
        "answer is unresolved. If you genuinely cannot construct a formula, submit "
        '{"request_sha256":"<copy the same value>","abstention":"<specific reason>"}. '
        f"Append only the required workspace footer after the JSON:{REPLY_FOOTER} "
        "No other prose, shell or Python authoring, file output, solver, or second response."
    )


def _bind_quotes(author: Submission, response: dict) -> list[str]:
    targets = [
        (response, "premise_evidence", "scenario"),
        (response, "question_evidence", "question"),
    ]
    rules = response.get("rules")
    if isinstance(rules, list):
        targets.extend(
            (rule, "evidence", "policy_text") for rule in rules if isinstance(rule, dict)
        )
    issues = []
    for record, field, source in targets:
        quotes = record.get(field)
        if not isinstance(quotes, list):
            continue
        for index, quote in enumerate(quotes):
            if isinstance(quote, str) and (span := author.evidence(source, quote)):
                quotes[index] = span[0]
            else:
                issues.append(f"{source} {field}[{index}] is not an exact source quote")
    return issues


def capture(job: Path, journal: bytes) -> dict:
    """Seal terminal native bytes before interpreting the first assistant final message.

    The operator binds the journal to its claim and checks model, timing, and usage.
    This function handles the first reply only. Calls with the same journal are idempotent.
    """
    job = Path(job)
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
    result = {
        "outcome": "failure",
        "failure": None,
        "terminal_event": terminal,
        "journal_sha256": _sha(journal),
        "draft_sha256": None,
        "response_sha256": None,
        "mechanical_issues": [],
        "abstention_reason": None,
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
    elif not messages:
        result["failure"] = "missing_response"
    elif raw is None:
        result["failure"] = "malformed_final_message"
    elif len(raw) > MAX_BYTES:
        result["failure"] = "oversized_response"
    else:
        _admit(Submission(job), raw, result)
    _write(job / "draft-receipt.json", result)
    return result


def _admit(author: Submission, raw: bytes, result: dict) -> None:
    body, newline, last_line = raw.rstrip().rpartition(b"\n")
    footer = REPLY_FOOTER.strip().removesuffix(".").encode()
    if newline and last_line.strip().removesuffix(b".") == footer:
        raw = body
    try:
        wire = _decode(raw)
        _canonical(wire)
    except (ValueError, RecursionError):
        result["failure"] = "malformed_response"
        return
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
        result["mechanical_issues"] = _bind_quotes(author, response)
        result["mechanical_issues"].extend(preflight(response, author.public))
        # Keep a decoded but invalid candidate for native admission and diagnostics.
        # Native admission remains authoritative.
        envelope = author.metadata | {"response": response}
        target = author.job / "response.json"
        _write(target, envelope)
        result.update(outcome="candidate", response_sha256=_sha(target.read_bytes()))
