"""Capture sealed PolicyProof replies and recover eligible pre-response timeouts."""

from __future__ import annotations

import fcntl
import math
import os
import re
import stat
import subprocess
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Literal, cast

from bench import answer_specific_affirmative_support as affirmative
from bench import answer_specific_cfr_selection as cfr
from bench import answer_specific_challenge_v31 as challenge_v31
from bench import answer_specific_commitment_verification as verification
from bench import answer_specific_denial_support as denial_support
from bench import answer_specific_experiment_io as io
from bench import answer_specific_fact_batch as batch
from bench import answer_specific_paired_reading as paired_reading
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_reading_inventory as reading_inventory
from bench import answer_specific_review_v3 as review_v3
from bench import answer_specific_source_audit as source
from bench import answer_specific_source_premise as source_premise

FirstAttemptStage = Literal[
    "prediction", "source-adjudication", "commitment-verification", "proposal-v3", "cfr-clause-review"
]
_FACT_REVIEW_STAGE = "fact-scope-review"
_INITIAL_CHALLENGE_STAGE = "initial-challenge"
_V3_CHALLENGE_STAGE: Literal["challenge-v3"] = "challenge-v3"
_V3_CHALLENGE_VALIDATORS = {
    **dict.fromkeys(review_v3.CHALLENGE_PROTOCOLS, review_v3.validate_challenge),
    **{protocol: challenge_v31.validate_challenge for protocol in challenge_v31.PROTOCOLS},
}
_SOURCE_RULE_REVIEW_STAGE: Literal["source-rule-review"] = "source-rule-review"
_SOURCE_RULE_REVIEW_ANSWER = "source_rule_review"
_DIRECTIONAL_SOURCE_RULE_REVIEW_PROTOCOLS = frozenset(
    {
        "answer-specific-source-rule-review-v3",
        "answer-specific-source-rule-review-v4",
    }
)
_SOURCE_RULE_REVIEW_PROTOCOLS = _DIRECTIONAL_SOURCE_RULE_REVIEW_PROTOCOLS | {
    "answer-specific-source-rule-review-v1",
    "answer-specific-source-rule-review-v2",
}
SOURCE_RULE_REVIEW_PREFIX = (
    b"Review the supplied text only. Return one JSON response and do not use tools.\n"
)
_FACT_REVIEW_PROTOCOLS = frozenset(
    {
        qa.FACT_SCOPE_REVIEW_PROTOCOL,
        qa.FACT_SCOPE_REVIEW_PROTOCOL_V3,
        qa.FACT_SCOPE_REVIEW_PROTOCOL_V4,
        qa.FACT_SCOPE_REVIEW_PROTOCOL_V5,
        qa.FACT_SCOPE_REVIEW_PROTOCOL_V6,
        qa.FACT_SCOPE_REVIEW_PROTOCOL_V7,
        qa.FACT_SCOPE_REVIEW_PROTOCOL_V8,
        qa.FACT_SCOPE_REVIEW_PROTOCOL_V9,
        qa.ALTERNATE_FACT_REVIEW_PROTOCOL,
        batch.BATCH_REVIEW_PROTOCOL,
    }
)


@dataclass(frozen=True)
class RecoveryJob:
    original: Path
    request_sha256: str
    stdin_sha256: str
    terminal_sha256: str


@dataclass(frozen=True)
class FirstFactReviewInputs:
    """Frozen parents for a first scope review or an alternate after unknown."""

    request: dict[str, Any]
    prediction: dict[str, Any]
    reply: qa.FactReply
    trusted_prediction_receipt: dict[str, Any]
    followup_raw: bytes | None = None
    trusted_followup_receipt: dict[str, Any] | None = None
    allow_second_fact: bool = False
    attested_reply_receipt_sha256: str | None = None

    def prepare(self) -> dict[str, Any] | None:
        return qa.prepare_fact_scope_review(
            self.request,
            self.prediction,
            self.reply,
            trusted_prediction_receipt=self.trusted_prediction_receipt,
            followup_raw=self.followup_raw,
            trusted_followup_receipt=self.trusted_followup_receipt,
            allow_second_fact=self.allow_second_fact,
            attested_reply_receipt_sha256=self.attested_reply_receipt_sha256,
        )


@dataclass(frozen=True)
class SecondFactReviewInputs:
    """Frozen parents for a second scope review."""

    exchange: qa.FirstFactExchange
    reply: qa.FactReply
    followup_raw: bytes
    trusted_followup_receipt: dict[str, Any]

    def prepare(self) -> dict[str, Any] | None:
        return qa.prepare_second_fact_scope_review(
            self.exchange,
            self.reply,
            followup_raw=self.followup_raw,
            trusted_followup_receipt=self.trusted_followup_receipt,
        )


@dataclass(frozen=True)
class BatchFactReviewInputs:
    """Frozen parents for the independent review of one three-fact reply."""

    exchange: batch.FactBatchExchange
    followup_raw: bytes
    trusted_followup_receipt: dict[str, Any]

    def prepare(self) -> dict[str, Any] | None:
        return batch.prepare_scope_review(
            self.exchange,
            followup_raw=self.followup_raw,
            trusted_followup_receipt=self.trusted_followup_receipt,
        )


FactReviewInputs = FirstFactReviewInputs | SecondFactReviewInputs | BatchFactReviewInputs


@dataclass(frozen=True)
class InitialChallengeInputs:
    """Frozen initial binary for an independent V2 challenge."""

    request: dict[str, Any]
    prediction: dict[str, Any]
    trusted_prediction_receipt: dict[str, Any]

    def prepare(self) -> dict[str, Any]:
        return qa.prepare_challenge(
            self.request,
            self.prediction,
            protocol=qa.CHALLENGE_PROTOCOL_V2,
            trusted_prediction_receipt=self.trusted_prediction_receipt,
        )


@dataclass(frozen=True)
class V3ChallengeInputs:
    """The exact first proposal bytes and trusted capture receipt."""

    request_bytes: bytes
    reply_bytes: bytes
    receipt: dict[str, Any]
    protocol: str = review_v3.CHALLENGE_PROTOCOL

    def prepare(self) -> dict[str, Any]:
        request = qa._strict(self.request_bytes)
        _check_reply_schema(request, self.reply_bytes, self.receipt, self.request_bytes)
        proposal = review_v3.validate_proposal(request, self.reply_bytes)
        if isinstance(self.protocol, str) and self.protocol in review_v3.CHALLENGE_PROTOCOLS:
            return review_v3.prepare_challenge(request, proposal, protocol=self.protocol)
        if isinstance(self.protocol, str) and self.protocol in challenge_v31.PROTOCOLS:
            return challenge_v31.prepare_challenge(request, proposal, protocol=self.protocol)
        raise ValueError("unsupported V3 challenge protocol")


BoundReviewInputs = FactReviewInputs | InitialChallengeInputs | V3ChallengeInputs


class _UnverifiedOwner(ValueError):
    pass


def _read(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"regular evidence file required: {path.name}")
    return path.read_bytes()


def _checked(path: Path, digest: str) -> bytes:
    raw = _read(path)
    if io._digest(raw) != digest:
        raise ValueError(f"frozen bytes changed: {path.name}")
    return raw


def _save(path: Path, raw: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(raw)


def _publish(path: Path, raw: bytes) -> None:
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}-", delete=False
    ) as stream:
        staged = Path(stream.name)
        try:
            stream.write(raw)
            stream.close()
            os.link(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def _save_terminal(slot: Path, terminal: dict[str, Any]) -> None:
    _publish(slot / "terminal.json", io._canonical(terminal))


@contextmanager
def _slot_lock(slot: Path, binding: bytes, *, first_attempt: bool = False) -> Iterator[bool]:
    # Acquire ownership before publishing a claim. Keep the lock inode stable
    # across restarts so workers cannot acquire different locks for one slot.
    path = slot.with_suffix(".lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("regular recovery lock required")
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        recorded = stream.read()
        if not recorded:
            if os.path.lexists(slot) and (not first_attempt or _first_attempt_started(slot)):
                # A completed legacy slot can still be read. Its missing lock
                # cannot prove that an incomplete legacy slot is abandoned.
                if slot.is_symlink() or not slot.is_dir() or not (slot / "terminal.json").is_file():
                    raise _UnverifiedOwner("recovery ownership could not be verified")
                terminal = qa._strict(_read(slot / "terminal.json"))
                if not first_attempt and terminal.get("status") not in {"recovered", "failure"}:
                    raise ValueError("unrecognized legacy recovery terminal")
                expected = qa._strict(binding)
                attempt = qa._strict(_read(slot / "attempt.json"))
                if attempt.get("argv") != expected["argv"]:
                    raise ValueError("legacy attempt command differs from the frozen run")
                if not first_attempt and (
                    any(
                        attempt.get(name) != expected[name]
                        for name in ("request_sha256", "stdin_sha256", "timeout_seconds")
                    )
                    or attempt.get("original_terminal_sha256") != expected["terminal_sha256"]
                ):
                    raise ValueError("legacy recovery does not match frozen inputs")
            stream.write(binding)
            stream.flush()
        elif recorded != binding:
            raise ValueError("recovery ownership or frozen inputs could not be verified")
        yield True


def _close_existing_slot(
    slot: Path,
    request: dict[str, Any],
    binding: dict[str, Any],
    *,
    native_first_attempt: bool = False,
) -> dict[str, Any]:
    if slot.is_symlink() or not slot.is_dir():
        raise ValueError("regular recovery slot required")
    path = slot / "terminal.json"
    if os.path.lexists(path):
        raw = _read(path)
        terminal = qa._strict(raw)
        if native_first_attempt and terminal.get("status") in {"recovered", "failure"}:
            _checked(slot / "request.json", binding["request_sha256"])
            _checked(slot / "stdin.txt", binding["stdin_sha256"])
            _check_attempt_binding(qa._strict(_read(slot / "attempt.json")), binding)
        if terminal.get("status") == "recovered":
            if (
                request["protocol"] == source.SOURCE_REVIEW_PROTOCOL
                or request["protocol"] == review_v3.PROPOSAL_PROTOCOL
                or request["protocol"] in _V3_CHALLENGE_VALIDATORS
                or _review_answer(request["protocol"]) is not None
            ):
                request_bytes = _checked(slot / "request.json", binding["request_sha256"])
                _checked(slot / "stdin.txt", binding["stdin_sha256"])
                _check_bound_review_capture(
                    slot, request, request_bytes, terminal, _check_terminal_logs(slot, terminal)
                )
            else:
                replay_recovered_prediction(
                    slot, request_sha256=binding["request_sha256"], terminal_sha256=io._digest(raw)
                )
        elif terminal.get("status") == "interrupted":
            if terminal.get("original_terminal_sha256") != binding["terminal_sha256"]:
                raise ValueError("interruption belongs to a different original attempt")
            _verify_interruption(slot, terminal)
        elif terminal.get("status") == "failure":
            _check_terminal_logs(slot, terminal)
            if "receipt" in terminal:
                io.verify_capture_receipt(
                    terminal["receipt"],
                    request_bytes=_checked(slot / "request.json", binding["request_sha256"]),
                    reply_bytes=_read(slot / "response.json"),
                )
        else:
            raise ValueError("unknown recovery terminal status")
        return terminal
    return _finish_abandoned_attempt(slot, request, binding)


_PROCESS_FILES = (
    "attempt.json",
    "completion.json",
    "response.json",
    "events.jsonl",
    "stderr.log",
)
_ATTEMPT_FILES = ("request.json", "stdin.txt", *_PROCESS_FILES)
_COMPLETION_PROTOCOL = "policy-qa-process-completion-v1"
_ATTEMPT_BINDING_FIELDS = ("argv", "cwd", "timeout_seconds", "request_sha256", "stdin_sha256")


def _verify_interruption(slot: Path, terminal: dict[str, Any]) -> None:
    for name, digest in terminal["recorded_files"].items():
        if name not in _ATTEMPT_FILES:
            raise ValueError("unexpected interrupted evidence filename")
        _checked(slot / name, digest)


def _check_terminal_logs(slot: Path, terminal: dict[str, Any]) -> bytes:
    events = _checked(slot / "events.jsonl", terminal["event_sha256"])
    _checked(slot / "stderr.log", terminal["stderr_sha256"])
    if "completion_sha256" in terminal:
        completion = qa._strict(_checked(slot / "completion.json", terminal["completion_sha256"]))
        _checked(slot / "attempt.json", completion["attempt_sha256"])
    return events


def _launcher_failed_before_thread(slot: Path, terminal: dict[str, Any], events: bytes) -> bool:
    if (
        events
        or terminal.get("status") != "failure"
        or terminal.get("accepted_transport") is not False
        or terminal.get("quota") is not False
        or "receipt" in terminal
        or "completion_sha256" not in terminal
    ):
        return False
    completion = qa._strict(_checked(slot / "completion.json", terminal["completion_sha256"]))
    if completion.get("exit_code") != terminal["exit_code"]:
        raise ValueError("launcher failure exit code differs from its process completion")
    if completion.get("launch_error") is not None:
        return terminal["exit_code"] is None
    if terminal.get("error") != "prediction_transport_failure":
        return False
    stderr = _checked(slot / "stderr.log", terminal["stderr_sha256"]).splitlines()
    if terminal["exit_code"] == 1:
        return bool(stderr) and stderr[-1].startswith(
            b"Error: failed to initialize in-process app-server client: "
        )
    if terminal["exit_code"] == 2:
        return b"Usage: codex exec [OPTIONS] [PROMPT]" in stderr and any(
            line.startswith(b"error: unexpected argument ") for line in stderr
        )
    return False


def _events(raw: bytes) -> list[dict[str, Any]]:
    return [qa._strict(line) for line in raw.splitlines() if line.strip()]


def _agent_messages(events: list[dict[str, Any]]) -> list[str]:
    return [
        event["item"]["text"]
        for event in events
        if event.get("type") == "item.completed" and event["item"].get("type") == "agent_message"
    ]


def _verify_bound_review_request(parents: BoundReviewInputs, request_bytes: bytes) -> None:
    expected = parents.prepare()
    if expected is None or io._canonical(expected) != request_bytes:
        raise ValueError("review request does not match its frozen dialogue inputs")
    io.check_model_request(expected)


def _source_rule_module(protocol: str) -> ModuleType:
    # Rule qualification registers catalogue runs, which use this runner.
    if protocol in _DIRECTIONAL_SOURCE_RULE_REVIEW_PROTOCOLS:
        from bench import answer_specific_directional_rule_qualification

        return answer_specific_directional_rule_qualification
    from bench import answer_specific_rule_qualification

    return answer_specific_rule_qualification


def _verify_source_rule_request(
    request: dict[str, Any], request_bytes: bytes, payload: bytes, slot_name: str
) -> None:
    if request.get("protocol") not in _SOURCE_RULE_REVIEW_PROTOCOLS:
        raise ValueError("expected a source-rule review request")
    if (
        request.get("review_id") != slot_name
        or payload != SOURCE_RULE_REVIEW_PREFIX + request_bytes
    ):
        raise ValueError("source-rule review request does not bind its slot and exact prompt")
    module = _source_rule_module(request["protocol"])
    try:
        coverage = [
            {key: value for key, value in field.items() if key != "field_index"}
            for field in request["fields"]
        ]
        expected = module.prepare_review(
            request["public"],
            semantic_target=request["semantic_target"],
            record_coverage=coverage,
            review_id=slot_name,
            protocol=request["protocol"],
        )
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("malformed source-rule review request") from exc
    if io._canonical(expected) != request_bytes:
        raise ValueError("source-rule review request does not match its frozen inputs")


def _review_answer(protocol: str) -> str | None:
    if protocol == cfr.CLAUSE_REVIEW_PROTOCOL:
        return "cfr_clause_review"
    if protocol == qa.CHALLENGE_PROTOCOL_V2:
        return "challenge_review"
    if protocol in _FACT_REVIEW_PROTOCOLS:
        return "scope_review"
    if protocol in _SOURCE_RULE_REVIEW_PROTOCOLS:
        return _SOURCE_RULE_REVIEW_ANSWER
    return None


def _check_bound_review_capture(
    slot: Path,
    request: dict[str, Any],
    request_bytes: bytes,
    terminal: dict[str, Any],
    events: bytes,
) -> None:
    reply = _read(slot / "response.json")
    if _agent_messages(_events(events)) != [reply.decode()]:
        raise ValueError(
            "review no longer matches its terminal record because the reply does not bind to events"
        )
    if (
        terminal.get("exit_code") != 0
        or "receipt" not in terminal
        or _validated_answer(request, reply, terminal["receipt"], request_bytes)
        != terminal.get("answer")
    ):
        raise ValueError("review no longer matches its terminal record")


def _validate(
    request: dict[str, Any], raw: bytes, receipt: dict[str, Any], request_bytes: bytes
) -> dict[str, Any]:
    _check_reply_schema(request, raw, receipt, request_bytes)
    return qa.validate_prediction(
        request,
        raw,
        trusted_prediction_receipt=(
            receipt if request["protocol"] in qa._CAPTURE_BOUND_PREDICTIONS else None
        ),
    )


def _check_reply_schema(
    request: dict[str, Any], raw: bytes, receipt: dict[str, Any], request_bytes: bytes
) -> None:
    io.verify_capture_receipt(receipt, request_bytes=request_bytes, reply_bytes=raw)
    # Match the original CLI transport's response-schema check as well as the
    # native policy-QA validator, including for protocols without receipt input.
    from jsonschema import Draft202012Validator

    if not Draft202012Validator(request["response_schema"]).is_valid(qa._strict(raw)):
        raise ValueError("recovered response violates the frozen schema")


def _verify_source_adjudication_request(request: dict[str, Any]) -> None:
    if request["protocol"] in paired_reading.PROTOCOLS:
        paired_reading.verify_request(request)
    elif request["protocol"] == source_premise.PROTOCOL:
        source_premise.verify_request(request)
    elif request["protocol"] in reading_inventory.PROTOCOLS:
        reading_inventory.verify_request(request)
    elif request["protocol"] in denial_support.PROTOCOLS:
        denial_support.verify_request(request)
    elif request["protocol"] in affirmative.PROTOCOLS:
        affirmative.verify_request(request)
    else:
        source.verify_source_review_request(request)


def _validated_answer(
    request: dict[str, Any], raw: bytes, receipt: dict[str, Any], request_bytes: bytes
) -> str:
    if request["protocol"] == review_v3.PROPOSAL_PROTOCOL:
        _check_reply_schema(request, raw, receipt, request_bytes)
        proposal = review_v3.validate_proposal(request, raw)
        if proposal["status"] != "valid":
            raise ValueError(str(proposal["error"]))
        return cast(str, proposal["proposal"]["answer"])
    challenge_validator = _V3_CHALLENGE_VALIDATORS.get(request["protocol"])
    if challenge_validator is not None:
        _check_reply_schema(request, raw, receipt, request_bytes)
        challenge = challenge_validator(request, raw)
        if challenge["status"] != "valid":
            raise ValueError(str(challenge["error"]))
        return _V3_CHALLENGE_STAGE
    review_answer = _review_answer(request["protocol"])
    if review_answer is not None:
        _check_reply_schema(request, raw, receipt, request_bytes)
        if request["protocol"] == cfr.CLAUSE_REVIEW_PROTOCOL:
            cfr.validate_clause_reply(request, raw)
        if review_answer == _SOURCE_RULE_REVIEW_ANSWER:
            module = _source_rule_module(request["protocol"])
            module.verify_review(module.Capture(request_bytes, raw, receipt))
        return review_answer
    if request["protocol"] in verification.PROTOCOLS:
        _check_reply_schema(request, raw, receipt, request_bytes)
        return verification.validate_reply(request, raw).decision
    if request["protocol"] == source_premise.PROTOCOL:
        _check_reply_schema(request, raw, receipt, request_bytes)
        return source_premise.validate_reply(request, raw).answer
    if request["protocol"] in paired_reading.PROTOCOLS:
        _check_reply_schema(request, raw, receipt, request_bytes)
        return paired_reading.reduce_pair(paired_reading.validate_reply(request, raw))[0]
    if request["protocol"] in reading_inventory.PROTOCOLS:
        _check_reply_schema(request, raw, receipt, request_bytes)
        reading_inventory.validate_reply(request, raw)
        return reading_inventory.CAPTURE_KIND
    if request["protocol"] in denial_support.PROTOCOLS:
        _check_reply_schema(request, raw, receipt, request_bytes)
        denial = denial_support.validate_reply(request, raw)
        return "no" if denial.blocker is not None else "abstain"
    if request["protocol"] in affirmative.PROTOCOLS:
        _check_reply_schema(request, raw, receipt, request_bytes)
        proof = affirmative.validate_reply(request, raw)
        return "yes" if affirmative.supports_affirmative(proof) else "abstain"
    if request["protocol"] == source.SOURCE_REVIEW_PROTOCOL:
        _check_reply_schema(request, raw, receipt, request_bytes)
        review = source._check_review(
            source.SourceReviewCapture(request_bytes, raw, receipt),
            source.PublicCase.model_validate(request["public"]),
            {},
        )
        return cast(str, review["answer"])
    checked = _validate(request, raw, receipt, request_bytes)
    if checked["status"] != "valid":
        raise ValueError(str(checked["error"]))
    return cast(str, checked["proposal"]["answer"])


def recover_prediction(
    original: Path,
    recovery_root: Path,
    *,
    request_sha256: str,
    stdin_sha256: str,
    terminal_sha256: str,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    resume: bool = False,
) -> dict[str, Any]:
    """Spend at most one recovery slot for this original job in the run's recovery root.

    The caller supplies hashes and command from its sealed run. Keep the same
    recovery root across restarts. An interrupted or existing slot is consumed.
    The original attempt, including its timeout, stays available for scoring.
    With resume enabled, report live ownership, replay completed slots or seal
    abandoned slots from their completed process records when available. Only
    untouched slots can launch.
    """
    return _recover_job(
        RecoveryJob(original, request_sha256, stdin_sha256, terminal_sha256),
        recovery_root,
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        resume=resume,
    )


def _recover_job(
    job: RecoveryJob,
    recovery_root: Path,
    *,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    resume: bool,
    review_inputs: BoundReviewInputs | None = None,
    native_first_attempt: bool = False,
    dispatch: bool = True,
    native_stage: Literal["source-rule-review", "source-adjudication", "proposal-v3", "challenge-v3"] | None = None,
) -> dict[str, Any]:
    original = job.original
    if (
        original.is_symlink()
        or not original.is_dir()
        or not re.fullmatch(io.JOB_PATTERN, original.name)
    ):
        raise ValueError("regular opaque original job directory required")
    if recovery_root.is_symlink() or not recovery_root.is_dir():
        raise ValueError("regular recovery root required")
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("positive recovery timeout required")
    request_bytes = _checked(original / "request.json", job.request_sha256)
    payload = _checked(original / "stdin.txt", job.stdin_sha256)
    first = qa._strict(_checked(original / "terminal.json", job.terminal_sha256))
    if first.get("status") == "interrupted":
        return {"status": "ineligible"}
    events = _check_terminal_logs(original, first)
    attempt = qa._strict(_read(original / "attempt.json"))
    if attempt.get("argv") != argv:
        raise ValueError("recovery command differs from the first attempt")
    try:
        event_types = [event.get("type") for event in _events(events)]
    except ValueError:
        return {"status": "ineligible"}
    if not (
        "exit_code" in first
        and first["exit_code"] is None
        and first.get("quota") is False
        and first.get("accepted_transport") is False
        and first.get("tool_activity") == []
        and "receipt" not in first
        and not os.path.lexists(original / "response.json")
        and event_types == ["thread.started", "turn.started"]
    ):
        return {"status": "ineligible"}

    binding = {
        "request_sha256": job.request_sha256,
        "stdin_sha256": job.stdin_sha256,
        "terminal_sha256": job.terminal_sha256,
        "argv": argv,
        "cwd": str(cwd),
        "timeout_seconds": timeout_seconds,
    }
    request = qa._strict(request_bytes)
    if native_stage == _SOURCE_RULE_REVIEW_STAGE:
        _verify_source_rule_request(request, request_bytes, payload, original.name)
    elif native_stage in ("source-adjudication", "proposal-v3", _V3_CHALLENGE_STAGE):
        if native_stage == "source-adjudication":
            _verify_source_adjudication_request(request)
        elif native_stage == "proposal-v3":
            review_v3.verify_proposal_request(request)
        else:
            if not isinstance(review_inputs, V3ChallengeInputs):
                raise ValueError("V3 challenge recovery requires its captured proposal")
            _verify_bound_review_request(review_inputs, request_bytes)
        first_binding = {
            "stage": native_stage,
            **{name: binding[name] for name in _ATTEMPT_BINDING_FIELDS},
        }
        if _read(original.with_suffix(".lock")) != io._canonical(first_binding):
            raise ValueError(f"{native_stage} recovery requires its frozen first-stage binding")
    elif review_inputs is not None:
        _verify_bound_review_request(review_inputs, request_bytes)
    else:
        qa.verify_prediction_request(request)
    if native_first_attempt:
        if not payload.endswith(request_bytes):
            raise ValueError("frozen prompt does not end with its request")
        if any(attempt.get(name) != binding[name] for name in _ATTEMPT_BINDING_FIELDS):
            raise ValueError("recovery differs from the frozen first attempt")
        if (
            first.get("status") != "failure"
            or first.get("error") != "request_timeout"
            or "completion_sha256" not in first
            or "original_terminal_sha256" in attempt
        ):
            return {"status": "ineligible"}
        completion = qa._strict(_checked(original / "completion.json", first["completion_sha256"]))
        if (
            completion.get("protocol") != _COMPLETION_PROTOCOL
            or any(
                completion.get(name) != first[name]
                for name in ("exit_code", "event_sha256", "stderr_sha256")
            )
            or completion.get("launch_error") is not None
        ):
            return {"status": "ineligible"}
    slot = recovery_root / original.name
    if not dispatch and not os.path.lexists(slot):
        return {"status": "untouched"}
    with _slot_lock(slot, io._canonical(binding)) as owned:
        if not owned:
            if resume:
                return {"status": "active"}
            raise FileExistsError(slot)
        if resume and os.path.lexists(slot):
            return _close_existing_slot(
                slot, request, binding, native_first_attempt=native_first_attempt
            )
        slot.mkdir()  # An interrupted claim is never reused for dispatch.
        _save(slot / "request.json", request_bytes)
        _save(slot / "stdin.txt", payload)
        return _run_attempt(slot, request, payload, binding)


def _run_attempt(
    slot: Path,
    request: dict[str, Any],
    payload: bytes,
    binding: dict[str, Any],
) -> dict[str, Any]:
    attempt = {name: binding[name] for name in _ATTEMPT_BINDING_FIELDS}
    attempt["started_at_epoch"] = time.time()
    if "terminal_sha256" in binding:
        attempt["original_terminal_sha256"] = binding["terminal_sha256"]
    attempt_bytes = io._canonical(attempt)
    _save(slot / "attempt.json", attempt_bytes)
    launch_error = None
    try:
        child = subprocess.run(
            binding["argv"],
            cwd=binding["cwd"],
            input=payload,
            capture_output=True,
            timeout=binding["timeout_seconds"],
        )
        code, stdout, stderr = child.returncode, child.stdout, child.stderr
    except subprocess.TimeoutExpired as error:
        code, stdout, stderr = None, error.stdout or b"", error.stderr or b""
    except OSError as error:
        code, stdout, stderr = None, b"", b""
        launch_error = str(error)
    _save(slot / "events.jsonl", stdout)
    _save(slot / "stderr.log", stderr)
    completion = {
        "protocol": _COMPLETION_PROTOCOL,
        "attempt_sha256": io._digest(attempt_bytes),
        "exit_code": code,
        "launch_error": launch_error,
        "finished_at_epoch": time.time(),
        "event_sha256": io._digest(stdout),
        "stderr_sha256": io._digest(stderr),
    }
    _publish(slot / "completion.json", io._canonical(completion))
    return _finish_attempt(slot, request, binding)


def _check_attempt_binding(attempt: dict[str, Any], binding: dict[str, Any]) -> None:
    if any(attempt.get(name) != binding[name] for name in _ATTEMPT_BINDING_FIELDS) or attempt.get(
        "original_terminal_sha256"
    ) != binding.get("terminal_sha256"):
        raise ValueError("process completion does not bind the frozen attempt")


def _finish_attempt(slot: Path, request: dict[str, Any], binding: dict[str, Any]) -> dict[str, Any]:
    completion_bytes = _read(slot / "completion.json")
    completion = qa._strict(completion_bytes)
    code = completion["exit_code"]
    launch_error = completion["launch_error"]
    finished_at = completion["finished_at_epoch"]
    if (
        completion["protocol"] != _COMPLETION_PROTOCOL
        or (code is not None and type(code) is not int)
        or (launch_error is not None and (code is not None or not isinstance(launch_error, str)))
        or type(finished_at) is not float
        or not math.isfinite(finished_at)
    ):
        raise ValueError("invalid process completion record")
    attempt = qa._strict(_checked(slot / "attempt.json", completion["attempt_sha256"]))
    _check_attempt_binding(attempt, binding)
    request_sha256 = binding["request_sha256"]
    request_bytes = _checked(slot / "request.json", request_sha256)
    _checked(slot / "stdin.txt", binding["stdin_sha256"])
    stdout = _checked(slot / "events.jsonl", completion["event_sha256"])
    stderr = _checked(slot / "stderr.log", completion["stderr_sha256"])
    terminal: dict[str, Any] = {
        "exit_code": code,
        "finished_at_epoch": finished_at,
        "completion_sha256": io._digest(completion_bytes),
        "event_sha256": completion["event_sha256"],
        "stderr_sha256": completion["stderr_sha256"],
        "status": "failure",
    }
    first_attempt = "terminal_sha256" not in binding
    reply_path = slot / "response.json"
    if first_attempt:
        tail = (stdout[-6000:] + stderr[-6000:]).lower()
        terminal.update(
            accepted_transport=False,
            tool_activity=[],
            quota=code != 0
            and any(
                marker in tail
                for marker in (
                    b"usage limit",
                    b"quota exceeded",
                    b"rate limit exceeded",
                    b"insufficient_quota",
                )
            ),
        )
    try:
        recovered_events = _events(stdout)
        items = [
            e["item"]
            for e in recovered_events
            if e.get("type") in {"item.started", "item.updated", "item.completed"}
        ]
        messages = _agent_messages(recovered_events)
        if messages:
            raw = messages[0].encode()
            if os.path.lexists(reply_path):
                if _read(reply_path) != raw:
                    raise ValueError("saved reply differs from the completed event stream")
            else:
                # The slot is locked and the request has been checked above.
                # Publish the literal first message atomically, without replacing it.
                _publish(reply_path, raw)
            terminal["receipt"] = io._capture_receipt(request_sha256, raw)
        if first_attempt:
            terminal["tool_activity"] = sorted(
                {
                    item["type"]
                    for item in items
                    if item.get("type") not in {"agent_message", "reasoning"}
                }
            )
        if launch_error is not None:
            raise ValueError(launch_error)
        if code is None:
            raise ValueError("request_timeout" if first_attempt else "recovery_timeout")
        if (
            code != 0
            or len(messages) != 1
            or sum(e.get("type") == "turn.completed" for e in recovered_events) != 1
            or any(item.get("type") not in {"agent_message", "reasoning"} for item in items)
            or any(e.get("type") in {"error", "turn.failed"} for e in recovered_events)
        ):
            raise ValueError(
                "prediction_transport_failure" if first_attempt else "recovery_transport_failure"
            )
        terminal["answer"] = _validated_answer(request, raw, terminal["receipt"], request_bytes)
        terminal["status"] = "completed" if first_attempt else "recovered"
        if first_attempt:
            terminal["accepted_transport"] = True
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        terminal["error"] = str(error)
    if "receipt" not in terminal and os.path.lexists(reply_path):
        raise ValueError("saved reply does not bind to the completed event stream")
    _save_terminal(slot, terminal)
    return terminal


def _finish_abandoned_attempt(
    slot: Path, request: dict[str, Any], binding: dict[str, Any]
) -> dict[str, Any]:
    if os.path.lexists(slot / "completion.json"):
        try:
            return _finish_attempt(slot, request, binding)
        except (KeyError, ValueError):
            # Preserve inconsistent or incomplete evidence without crediting a reply.
            pass
    terminal: dict[str, Any] = {
        "status": "interrupted",
        "finished_at_epoch": time.time(),
        "recorded_files": {
            name: io._digest(_read(slot / name))
            for name in _ATTEMPT_FILES
            if os.path.lexists(slot / name)
        },
    }
    if "terminal_sha256" in binding:
        terminal.update(
            error="recovery_interrupted", original_terminal_sha256=binding["terminal_sha256"]
        )
    else:
        terminal.update(
            error=f"{binding['stage']}_interrupted",
            exit_code=None,
            accepted_transport=False,
            tool_activity=[],
            quota=False,
        )
    _save_terminal(slot, terminal)
    return terminal


def replay_recovered_prediction(
    slot: Path, *, request_sha256: str, terminal_sha256: str
) -> dict[str, Any]:
    """Read a frozen successful recovery through the normal QA validator."""
    if slot.is_symlink() or not slot.is_dir():
        raise ValueError("regular recovery slot required")
    terminal = qa._strict(_checked(slot / "terminal.json", terminal_sha256))
    if terminal.get("status") != "recovered" or terminal.get("exit_code") != 0:
        raise ValueError("recovery did not produce a valid reply")
    request_bytes = _checked(slot / "request.json", request_sha256)
    _check_terminal_logs(slot, terminal)
    checked = _validate(
        qa._strict(request_bytes), _read(slot / "response.json"), terminal["receipt"], request_bytes
    )
    if checked["status"] != "valid" or checked["proposal"]["answer"] != terminal["answer"]:
        raise ValueError("recovered prediction no longer matches its terminal record")
    return checked


def resume_recovery_batch(
    jobs: Sequence[RecoveryJob],
    recovery_root: Path,
    *,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Visit each registered slot once, leaving a batch open if any owner is active."""
    if len({job.original.name for job in jobs}) != len(jobs):
        raise ValueError("duplicate recovery job in batch")
    results = {}
    for job in jobs:
        try:
            result = recover_prediction(
                job.original,
                recovery_root,
                request_sha256=job.request_sha256,
                stdin_sha256=job.stdin_sha256,
                terminal_sha256=job.terminal_sha256,
                argv=argv,
                cwd=cwd,
                timeout_seconds=timeout_seconds,
                resume=True,
            )
        except _UnverifiedOwner:
            result = {"status": "ownership_unverified"}
        results[job.original.name] = result
    return {
        "complete": all(
            row["status"] not in {"active", "ownership_unverified"} for row in results.values()
        ),
        "slots": results,
    }


@dataclass(frozen=True)
class PredictionJob:
    original: Path
    request_sha256: str
    stdin_sha256: str


@dataclass(frozen=True)
class FactReviewJob(PredictionJob):
    """A sealed review with the dialogue inputs needed to reconstruct it."""

    parents: FactReviewInputs


@dataclass(frozen=True)
class InitialChallengeJob(PredictionJob):
    """A challenge with the capture-bound initial prediction as its parent."""

    parents: InitialChallengeInputs


@dataclass(frozen=True)
class V3ChallengeJob(PredictionJob):
    """A V3 challenge bound to the captured first proposal."""

    parents: V3ChallengeInputs


@dataclass(frozen=True)
class SourceRuleReviewJob(PredictionJob):
    """One value-free, exactly sealed source-rule review in an opaque slot."""


def recover_first_prediction(
    job: PredictionJob,
    recovery_root: Path,
    *,
    terminal_sha256: str,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    dispatch: bool = True,
) -> dict[str, Any]:
    """Recover a sealed native prediction timeout once in the registered recovery root.

    Use the original launch settings and evidence hashes. With dispatch disabled,
    report eligibility for an untouched slot or replay the existing capture.
    """
    return _recover_job(
        RecoveryJob(job.original, job.request_sha256, job.stdin_sha256, terminal_sha256),
        recovery_root,
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        resume=True,
        native_first_attempt=True,
        dispatch=dispatch,
    )


def recover_fact_review(
    job: FactReviewJob | InitialChallengeJob,
    recovery_root: Path,
    *,
    terminal_sha256: str,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    dispatch: bool = True,
) -> dict[str, Any]:
    """Recover one pre-response bound review timeout, or replay its recovery."""
    return _recover_job(
        RecoveryJob(job.original, job.request_sha256, job.stdin_sha256, terminal_sha256),
        recovery_root,
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        resume=True,
        review_inputs=job.parents,
        native_first_attempt=True,
        dispatch=dispatch,
    )


def recover_v3_timeout(
    job: PredictionJob,
    recovery_root: Path,
    *,
    terminal_sha256: str,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    dispatch: bool = True,
) -> dict[str, Any]:
    """Replay or spend one registered recovery slot after a response-free V3 timeout.

    A proposal must retain its exact first-stage request. A challenge also
    requires the original proposal bytes and capture receipt in its job.
    The caller owns the separate recovery registration and original score.
    """
    parents = job.parents if isinstance(job, V3ChallengeJob) else None
    return _recover_job(
        RecoveryJob(job.original, job.request_sha256, job.stdin_sha256, terminal_sha256),
        recovery_root,
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        resume=True,
        review_inputs=parents,
        native_first_attempt=True,
        dispatch=dispatch,
        native_stage=_V3_CHALLENGE_STAGE if parents is not None else "proposal-v3",
    )


def _first_attempt_started(slot: Path) -> bool:
    return any(os.path.lexists(slot / name) for name in ("terminal.json", *_PROCESS_FILES))


def recover_source_rule_review(
    job: SourceRuleReviewJob,
    recovery_root: Path,
    *,
    terminal_sha256: str,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    dispatch: bool = True,
) -> dict[str, Any]:
    """Recover one response-free source-rule timeout in the sealed recovery root."""
    return _recover_job(
        RecoveryJob(job.original, job.request_sha256, job.stdin_sha256, terminal_sha256),
        recovery_root,
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        resume=True,
        native_first_attempt=True,
        dispatch=dispatch,
        native_stage=_SOURCE_RULE_REVIEW_STAGE,
    )


def recover_source_adjudication(
    job: PredictionJob,
    recovery_root: Path,
    *,
    terminal_sha256: str,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    dispatch: bool = True,
) -> dict[str, Any]:
    """Recover one native source-adjudication timeout, or replay its recovery."""
    return _recover_job(
        RecoveryJob(job.original, job.request_sha256, job.stdin_sha256, terminal_sha256),
        recovery_root,
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        resume=True,
        native_first_attempt=True,
        dispatch=dispatch,
        native_stage="source-adjudication",
    )


def _first_slot(
    job: PredictionJob,
    *,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    dispatch: bool,
    stage: FirstAttemptStage,
) -> dict[str, Any]:
    slot = job.original
    if slot.is_symlink() or not slot.is_dir() or not re.fullmatch(io.JOB_PATTERN, slot.name):
        raise ValueError("regular opaque first-attempt job directory required")
    request_bytes = _checked(slot / "request.json", job.request_sha256)
    payload = _checked(slot / "stdin.txt", job.stdin_sha256)
    if not payload.endswith(request_bytes):
        raise ValueError("frozen prompt does not end with its request")
    request = qa._strict(request_bytes)
    job_stage: str = stage
    if isinstance(job, InitialChallengeJob):
        job_stage = _INITIAL_CHALLENGE_STAGE
    elif isinstance(job, V3ChallengeJob):
        job_stage = _V3_CHALLENGE_STAGE
    elif isinstance(job, FactReviewJob):
        job_stage = _FACT_REVIEW_STAGE
    if isinstance(job, SourceRuleReviewJob):
        job_stage = _SOURCE_RULE_REVIEW_STAGE
        _verify_source_rule_request(request, request_bytes, payload, slot.name)
    elif request.get("protocol") in _SOURCE_RULE_REVIEW_PROTOCOLS:
        raise ValueError("source-rule review requires a source-rule review job")
    elif isinstance(job, (FactReviewJob, InitialChallengeJob, V3ChallengeJob)):
        _verify_bound_review_request(job.parents, request_bytes)
    elif stage == "source-adjudication":
        _verify_source_adjudication_request(request)
    elif stage == "commitment-verification":
        verification.verify_request(request)
    elif stage == "cfr-clause-review":
        cfr.verify_clause_request(request)
    elif stage == "proposal-v3":
        review_v3.verify_proposal_request(request)
    else:
        qa.verify_prediction_request(request)
    io.check_model_request(request)
    binding = {
        "stage": job_stage,
        "request_sha256": job.request_sha256,
        "stdin_sha256": job.stdin_sha256,
        "argv": argv,
        "cwd": str(cwd),
        "timeout_seconds": timeout_seconds,
    }
    try:
        with _slot_lock(slot, io._canonical(binding), first_attempt=True) as owned:
            if not owned:
                return {"status": "active"}
            terminal_path = slot / "terminal.json"
            if not os.path.lexists(terminal_path):
                if _first_attempt_started(slot):
                    _finish_abandoned_attempt(slot, request, binding)
                elif not dispatch:
                    return {"status": "untouched"}
                else:
                    _run_attempt(slot, request, payload, binding)
            raw = _read(terminal_path)
            terminal = qa._strict(raw)
            launcher_failed = False
            if terminal.get("status") == "interrupted":
                _verify_interruption(slot, terminal)
            else:
                events = _check_terminal_logs(slot, terminal)
                launcher_failed = _launcher_failed_before_thread(slot, terminal, events)
                if terminal.get("status") == "completed" and job_stage != "prediction":
                    if terminal.get("accepted_transport") is not True:
                        raise ValueError("review transport was not accepted")
                    _check_bound_review_capture(slot, request, request_bytes, terminal, events)
                elif "receipt" in terminal:
                    io.verify_capture_receipt(
                        terminal["receipt"],
                        request_bytes=request_bytes,
                        reply_bytes=_read(slot / "response.json"),
                    )
            result = {
                "status": terminal.get(
                    "status", "completed" if terminal["accepted_transport"] else "failure"
                ),
                "terminal_sha256": io._digest(raw),
                "quota": terminal["quota"],
            }
            if launcher_failed:
                result["launcher_failed"] = True
            return result
    except _UnverifiedOwner:
        return {"status": "ownership_unverified"}


def resume_first_attempt_batch(
    jobs: Sequence[PredictionJob],
    *,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    dispatch: bool = True,
    stage: FirstAttemptStage = "prediction",
) -> dict[str, Any]:
    """Resume a sealed wave, stopping new dispatches on a pre-thread launcher failure.

    A later call can continue untouched positions after the launcher is fixed.
    The failed position stays terminal and is never relaunched by this entry point.
    """
    return _resume_first_attempt_batch(
        jobs,
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        stage=stage,
        dispatch=dispatch,
    )


def _resume_first_attempt_batch(
    jobs: Sequence[PredictionJob],
    *,
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    stage: FirstAttemptStage,
    dispatch: bool = True,
) -> dict[str, Any]:
    if stage not in ("prediction", "source-adjudication", "commitment-verification", "proposal-v3",
                     "cfr-clause-review"):
        raise ValueError("unsupported first-attempt stage")
    if len({job.original.name for job in jobs}) != len(jobs):
        raise ValueError("duplicate first-attempt job in batch")
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("positive first-attempt timeout required")
    results = {
        job.original.name: _first_slot(
            job, argv=argv, cwd=cwd, timeout_seconds=timeout_seconds, dispatch=False, stage=stage
        )
        for job in jobs
    }
    quota = any(row.get("quota") for row in results.values())
    startup_blocked = False
    for job in jobs:
        if quota or startup_blocked or not dispatch:
            break
        if results[job.original.name]["status"] == "untouched":
            row = _first_slot(
                job, argv=argv, cwd=cwd, timeout_seconds=timeout_seconds, dispatch=True, stage=stage
            )
            results[job.original.name] = row
            quota = bool(row.get("quota"))
            startup_blocked = bool(row.get("launcher_failed"))
    return {
        "complete": all("terminal_sha256" in row for row in results.values()),
        "quota": quota,
        "startup_blocked": startup_blocked,
        "slots": results,
    }
