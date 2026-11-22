"""Capture one scoped record reply for an existing qualified hold."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from bench import answer_specific_catalogue_records as catalogue
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as recovery
from bench import answer_specific_record_qa_v1 as record

PROTOCOL = "answer-specific-record-followup-v1"
RECORD_PROTOCOL = "answer-specific-record-followup-from-one-record-v1"
PAIR_PROTOCOL = "answer-specific-record-followup-first-of-two-records-v1"
SELECT_SECOND_PROTOCOL = "answer-specific-record-followup-select-second-v1"
COMPLETE_PLAN_PROTOCOL = "answer-specific-record-followup-complete-plan-v1"
_UNAVAILABLE_PROTOCOL = "answer-specific-record-followup-response-free-v1"
AcquisitionFailure = Literal["acquisition_timeout", "acquisition_failed", "no_response"]
_ACQUISITION_FAILURES: tuple[AcquisitionFailure, ...] = (
    "acquisition_timeout",
    "acquisition_failed",
    "no_response",
)
Extractor = Callable[[bytes, catalogue.CatalogueFact], catalogue.CatalogueFact | None]
RecordExtractor = Callable[
    [bytes, tuple[catalogue.CatalogueFact, ...]], tuple[catalogue.CatalogueFact | None, ...]
]


@dataclass(frozen=True)
class PendingFollowup:
    """Exact request ticket for the caller's only source operation."""

    question: str
    field_index: int
    reply_directory: Path
    request_sha256: str


@dataclass(frozen=True)
class PendingRecordFollowup:
    """One source operation and any permitted fields for its only successor."""

    field_indices: tuple[int, ...]
    facts: tuple[catalogue.CatalogueFact, ...]
    reply_directory: Path
    request_sha256: str
    next_fields: tuple[int, ...] = ()


@dataclass(frozen=True)
class RecordChain:
    """Verified progress through a follow-up with at most two captured records."""

    first: dict[str, Any]
    second_ticket: PendingRecordFollowup | None = None
    second: dict[str, Any] | None = None


def _unavailable_event(request_sha256: str, reason: AcquisitionFailure) -> bytes:
    return io._canonical(
        {"protocol": _UNAVAILABLE_PROTOCOL, "request_sha256": request_sha256, "reason": reason}
    )


def close_without_reply(
    ticket: PendingFollowup | PendingRecordFollowup, reason: AcquisitionFailure
) -> dict[str, Any]:
    """Capture an observed acquisition failure that produced no record bytes."""
    if reason not in _ACQUISITION_FAILURES:
        raise ValueError("invalid response-free acquisition reason")
    return io.capture_reply(
        ticket.reply_directory,
        ticket.request_sha256,
        _unavailable_event(ticket.request_sha256, reason),
    )


def _acquisition_failure(raw: bytes, request_sha256: str) -> AcquisitionFailure | None:
    return next(
        (
            reason
            for reason in _ACQUISITION_FAILURES
            if raw == _unavailable_event(request_sha256, reason)
        ),
        None,
    )


def _separate_directories(run_directory: Path, parent_directory: Path) -> tuple[Path, Path]:
    root = record._directory(run_directory)
    parent = record._directory(parent_directory)
    if root.is_relative_to(parent) or parent.is_relative_to(root):
        raise ValueError("follow-up capture and its parent require separate directories")
    return root, parent


def _no_offer(root: Path) -> None:
    if os.path.lexists(root / "offer.json"):
        raise ValueError("existing follow-up capture must keep its original reachable fields")


def _seal_offer(
    root: Path,
    request: dict[str, Any],
    reachable_fields: tuple[int, ...],
    *,
    record_budget: int = 1,
    adaptive_successor: bool = False,
    prefer_complete_coverage: bool = False,
) -> tuple[Path, str]:
    raw = io._canonical(request)
    digest = io._digest(raw)
    record._write_once(
        root / "offer.json",
        io._canonical(
            {
                "reachable_fields": sorted(set(reachable_fields)),
                "request_sha256": digest,
                **({"record_budget": record_budget} if record_budget == 2 else {}),
                **({"adaptive_successor": True} if adaptive_successor else {}),
                **({"prefer_complete_coverage": True} if prefer_complete_coverage else {}),
            }
        ),
    )
    reply = record._directory(root / f"j-{digest[:24]}", create=True)
    record._write_once(reply / "request.json", raw)
    return reply, digest


def prepare(
    run_directory: Path,
    *,
    parent_directory: Path,
    parent_registration_sha256: str,
    parent_lookup: catalogue.CatalogueLookup,
    reachable_fields: tuple[int, ...],
) -> PendingFollowup | None:
    """Seal the best reachable question whose reply might settle the full target."""
    root, parent = _separate_directories(run_directory, parent_directory)
    if any(
        type(index) is not int or not 0 <= index < len(parent_lookup.facts)
        for index in reachable_fields
    ):
        raise ValueError("reachable record field index is out of range")
    reachable = set(reachable_fields)
    plan = catalogue.explain_catalogue_hold(
        parent, registration_sha256=parent_registration_sha256, lookup=parent_lookup
    )
    candidates = () if plan is None else plan.followups
    selected = next(
        (
            step
            for step in candidates
            if step.field_index in reachable
            and (step.outcome_if_yes is not None or step.outcome_if_no is not None)
        ),
        None,
    )
    if selected is None:
        _no_offer(root)
        return None

    field_index, fact = selected.field_index, selected.fact
    request = {
        "protocol": PROTOCOL,
        "parent_registration_sha256": parent_registration_sha256,
        "parent_result_sha256": io._digest(recovery._read(parent / "result.json")),
        "field_index": field_index,
        "question": fact.question,
        "record_identity": fact.identity(),
    }
    reply, digest = _seal_offer(root, request, reachable_fields)
    return PendingFollowup(fact.question, field_index, reply, digest)


def prepare_record(
    run_directory: Path,
    *,
    parent_directory: Path,
    parent_registration_sha256: str,
    parent_lookup: catalogue.CatalogueLookup,
    reachable_fields: tuple[int, ...] | None = None,
    reachable_records: tuple[catalogue.RecordScope, ...] | None = None,
    max_records: Literal[1, 2] = 1,
    adaptive_successor: bool = False,
    prefer_complete_coverage: bool = False,
) -> PendingRecordFollowup | None:
    """Seal one lookup within available scopes and optionally reserve a successor.

    A record inventory uses exact identities, so it remains valid when the
    qualification projects or reorders the offered fields.
    """
    if reachable_fields is None:
        if reachable_records is None:
            raise ValueError("provide reachable fields or record scopes")
        reachable_fields = parent_lookup.fields_for_records(reachable_records)
    elif reachable_records is not None:
        raise ValueError("provide one of reachable fields and record scopes")
    root, parent = _separate_directories(run_directory, parent_directory)
    if type(max_records) is not int or max_records not in (1, 2):
        raise ValueError("record lookup budget must be one or two")
    if type(adaptive_successor) is not bool or (adaptive_successor and max_records != 2):
        raise ValueError("adaptive successor selection requires a two-record budget")
    if type(prefer_complete_coverage) is not bool or (
        prefer_complete_coverage and not adaptive_successor
    ):
        raise ValueError("complete coverage preference requires adaptive successor selection")
    offer = root / "offer.json"
    prior = qa._strict(recovery._read(offer)) if os.path.lexists(offer) else None
    allow_pair = max_records == 2 and (prior is None or prior.get("record_budget") == 2)
    allow_selection = adaptive_successor and (
        prior is None or prior.get("adaptive_successor") is True
    )
    prefer_coverage = prefer_complete_coverage and (
        prior is None or prior.get("prefer_complete_coverage") is True
    )
    assessment = catalogue.assess_catalogue_acquisition(
        parent,
        registration_sha256=parent_registration_sha256,
        lookup=parent_lookup,
        reachable_fields=reachable_fields,
        plan_pair=allow_pair,
        prefer_complete_coverage=prefer_coverage,
    )
    next_fields: tuple[int, ...] = ()
    select_second = False
    if assessment.pair is not None:
        indices = assessment.pair.first_fields
        next_fields = assessment.pair.second_fields
        if allow_selection and len(assessment.second_options) > len(next_fields):
            next_fields = assessment.second_options
            select_second = True
    elif assessment.followups:
        indices = assessment.followups[0].field_indices
    else:
        _no_offer(root)
        return None
    facts = tuple(parent_lookup.facts[index] for index in indices)
    protocol = (
        COMPLETE_PLAN_PROTOCOL
        if prefer_coverage
        else SELECT_SECOND_PROTOCOL
        if select_second
        else PAIR_PROTOCOL
        if next_fields
        else RECORD_PROTOCOL
    )
    request = {
        "protocol": protocol,
        "parent_registration_sha256": parent_registration_sha256,
        "parent_result_sha256": io._digest(recovery._read(parent / "result.json")),
        "fields": [
            {"field_index": index, "question": fact.question, "record_identity": fact.identity()}
            for index, fact in zip(indices, facts, strict=True)
        ],
        **({"next_fields": next_fields} if next_fields else {}),
    }
    reply, digest = _seal_offer(
        root,
        request,
        reachable_fields,
        record_budget=2 if next_fields or prefer_coverage else 1,
        adaptive_successor=select_second or prefer_coverage,
        prefer_complete_coverage=prefer_coverage,
    )
    return PendingRecordFollowup(indices, facts, reply, digest, next_fields)


def _load_offer(root: Path, request_sha256: str) -> dict[str, Any]:
    offer = qa._strict(recovery._read(root / "offer.json"))
    if offer["request_sha256"] != request_sha256:
        raise ValueError("reply belongs to another follow-up request")
    return offer


def _first_reply(
    root: Path, slot: Path, request_sha256: str
) -> tuple[bytes, dict[str, Any]] | None:
    response = slot / "response.json"
    if not os.path.lexists(response):
        if os.path.lexists(root / "result.json") or os.path.lexists(slot / "receipt.json"):
            raise ValueError("sealed follow-up reply is missing")
        return None
    raw = recovery._read(response)
    receipt = io._capture_receipt(request_sha256, raw)
    record._write_once(slot / "receipt.json", io._canonical(receipt))
    return raw, receipt


def _verify_observation(
    observed: catalogue.CatalogueFact | None, requested: catalogue.CatalogueFact, pin: str
) -> None:
    if observed is not None and (
        not isinstance(observed, catalogue.CatalogueFact)
        or observed.identity() != requested.identity()
        or observed.question != requested.question
        or observed.snapshot_sha256 != pin
        or observed.reply not in ("yes", "no", "unknown")
    ):
        raise ValueError("observed field, identity or snapshot does not match the receipt")


def _finish(
    root: Path,
    *,
    parent_directory: Path,
    parent_registration_sha256: str,
    parent_lookup: catalogue.CatalogueLookup,
    supplemental: dict[int, catalogue.CatalogueFact],
    receipt: dict[str, Any],
    reason: str,
    next_fields: tuple[int, ...] = (),
    prefer_complete_coverage: bool = False,
) -> dict[str, Any]:
    result: dict[str, Any] = {"status": "finished", "receipt": receipt}
    if not supplemental:
        result["outcome"] = {"answer": "abstain", "reason": reason}
    else:
        proof_directory = record._directory(root / "proof", create=True)
        pin, lookup = catalogue.register_catalogue_followup(
            proof_directory,
            parent_directory=parent_directory,
            parent_registration_sha256=parent_registration_sha256,
            parent_lookup=parent_lookup,
            supplemental=supplemental,
        )
        proof = catalogue.resume_catalogue(
            proof_directory, registration_sha256=pin, lookup=lookup, dispatch=False
        )
        result.update(outcome=proof["outcome"], proof_registration_sha256=pin)
        if next_fields and proof["outcome"]["answer"] == "abstain":
            candidates = catalogue.plan_catalogue_record_followups(
                proof_directory,
                registration_sha256=pin,
                lookup=lookup,
                reachable_fields=next_fields,
                prefer_complete_coverage=prefer_complete_coverage,
            )
            if candidates:
                result["next_record_fields"] = list(candidates[0].field_indices)
    record._write_once(root / "result.json", io._canonical(result))
    return result


def resume(
    run_directory: Path,
    *,
    parent_directory: Path,
    parent_registration_sha256: str,
    parent_lookup: catalogue.CatalogueLookup,
    request_sha256: str,
    extract: Extractor,
) -> dict[str, Any]:
    """Verify captured first bytes using the caller's exact source extractor.

    The extractor must be deterministic on the captured bytes and the requested
    fact, and verify record provenance and scope. A return value of None means
    the source did not provide the observation. Use experiment_io.capture_reply
    to submit the bytes to the ticket returned by prepare.
    """
    root = record._directory(run_directory)
    pending = prepare(
        root,
        parent_directory=parent_directory,
        parent_registration_sha256=parent_registration_sha256,
        parent_lookup=parent_lookup,
        reachable_fields=tuple(_load_offer(root, request_sha256)["reachable_fields"]),
    )
    if pending is None or pending.request_sha256 != request_sha256:
        raise ValueError("follow-up request no longer matches the qualified hold")

    captured = _first_reply(root, pending.reply_directory, request_sha256)
    if captured is None:
        return {"status": "waiting_for_reply", "request_sha256": request_sha256}
    raw, receipt = captured
    reply = parent_lookup.facts[pending.field_index]

    observed = None
    failure = _acquisition_failure(raw, request_sha256)
    reason: str = failure or "record_unavailable"
    if failure is None:
        try:
            observed = extract(raw, reply)
            _verify_observation(observed, reply, receipt["raw_sha256"])
        except ValueError:
            observed = None
            reason = "record_invalid"

    record._write_once(
        root / "observation.json",
        io._canonical(
            {
                "reply_sha256": receipt["raw_sha256"],
                "observation": observed.observation() if observed is not None else None,
                "reason": reason if observed is None or observed.reply == "unknown" else None,
            }
        ),
    )
    supplemental = (
        {pending.field_index: observed}
        if observed is not None and observed.reply != "unknown"
        else {}
    )
    return _finish(
        root,
        parent_directory=parent_directory,
        parent_registration_sha256=parent_registration_sha256,
        parent_lookup=parent_lookup,
        supplemental=supplemental,
        receipt=receipt,
        reason=reason,
    )


def resume_record(
    run_directory: Path,
    *,
    parent_directory: Path,
    parent_registration_sha256: str,
    parent_lookup: catalogue.CatalogueLookup,
    request_sha256: str,
    extract: RecordExtractor,
) -> dict[str, Any]:
    """Verify and apply definite fields from one captured record response.

    Return each exact observation in request order, with None or unknown for
    unavailable fields. Every observation must bind the same raw source bytes.
    """
    root = record._directory(run_directory)
    offer = _load_offer(root, request_sha256)
    pending = prepare_record(
        root,
        parent_directory=parent_directory,
        parent_registration_sha256=parent_registration_sha256,
        parent_lookup=parent_lookup,
        reachable_fields=tuple(offer["reachable_fields"]),
        max_records=offer.get("record_budget", 1),
        adaptive_successor=offer.get("adaptive_successor", False),
        prefer_complete_coverage=offer.get("prefer_complete_coverage", False),
    )
    if pending is None or pending.request_sha256 != request_sha256:
        raise ValueError("follow-up request no longer matches the qualified hold")
    captured = _first_reply(root, pending.reply_directory, request_sha256)
    if captured is None:
        return {"status": "waiting_for_reply", "request_sha256": request_sha256}

    raw, receipt = captured
    observed: tuple[catalogue.CatalogueFact | None, ...] = (None,) * len(pending.facts)
    failure = _acquisition_failure(raw, request_sha256)
    reason: str = failure or "record_unavailable"
    if failure is None:
        try:
            candidate = extract(raw, pending.facts)
            if not isinstance(candidate, tuple):
                raise ValueError("record extractor must return an ordered tuple of fields")
            for fact, expected in zip(candidate, pending.facts, strict=True):
                _verify_observation(fact, expected, receipt["raw_sha256"])
            observed = candidate
        except ValueError:
            reason = "record_invalid"
    supplemental = {
        index: fact
        for index, fact in zip(pending.field_indices, observed, strict=True)
        if fact is not None and fact.reply != "unknown"
    }
    record._write_once(
        root / "observation.json",
        io._canonical(
            {
                "reply_sha256": receipt["raw_sha256"],
                "observations": [
                    fact.observation() if fact is not None else None for fact in observed
                ],
                "reason": None if supplemental else reason,
            }
        ),
    )
    return _finish(
        root,
        parent_directory=parent_directory,
        parent_registration_sha256=parent_registration_sha256,
        parent_lookup=parent_lookup,
        supplemental=supplemental,
        receipt=receipt,
        reason=reason,
        next_fields=pending.next_fields,
        prefer_complete_coverage=offer.get("prefer_complete_coverage", False),
    )


def resume_record_chain(
    run_directory: Path,
    *,
    parent_directory: Path,
    parent_registration_sha256: str,
    parent_lookup: catalogue.CatalogueLookup,
    request_sha256: str,
    extract: RecordExtractor,
) -> RecordChain:
    """Resume the sealed first lookup and its sole authorized successor.

    The extractor handles both exact record identities. If the first answer
    requires the reserved record, its ticket lives at a fixed path inside
    the first run. Capture that reply there and call with the same inputs.
    """
    root = record._directory(run_directory)
    first = resume_record(
        root,
        parent_directory=parent_directory,
        parent_registration_sha256=parent_registration_sha256,
        parent_lookup=parent_lookup,
        request_sha256=request_sha256,
        extract=extract,
    )
    fields = first.get("next_record_fields")
    unavailable = first.get("outcome", {}).get("reason") in (
        *_ACQUISITION_FAILURES,
        "record_unavailable",
    )
    if fields:
        parent = root / "proof"
        pin = first["proof_registration_sha256"]
        lookup = catalogue.reopen_catalogue_hold(parent, registration_sha256=pin)
    elif unavailable:
        offer = _load_offer(root, request_sha256)
        if offer.get("record_budget") != 2:
            return RecordChain(first)
        original = root / f"j-{request_sha256[:24]}" / "request.json"
        fields = qa._strict(recovery._checked(original, request_sha256)).get("next_fields", ())
        parent, pin, lookup = parent_directory, parent_registration_sha256, parent_lookup
        options = catalogue.plan_catalogue_record_followups(
            parent,
            registration_sha256=pin,
            lookup=lookup,
            reachable_fields=tuple(fields),
            prefer_complete_coverage=offer.get("prefer_complete_coverage", False),
        )
        if not options:
            return RecordChain(first)
        if offer.get("prefer_complete_coverage") is True:
            fields = options[0].field_indices
    else:
        return RecordChain(first)

    successor = record._directory(root / "next-record", create=True)
    ticket = prepare_record(
        successor,
        parent_directory=parent,
        parent_registration_sha256=pin,
        parent_lookup=lookup,
        reachable_fields=tuple(fields),
    )
    if ticket is None:
        raise ValueError("reserved second record no longer matches the first result")
    if unavailable:
        record._write_once(
            successor / "first-result.json",
            io._canonical(
                {
                    "first_request_sha256": request_sha256,
                    "first_result_sha256": io._digest(io._canonical(first)),
                    "second_request_sha256": ticket.request_sha256,
                }
            ),
        )
    second = resume_record(
        successor,
        parent_directory=parent,
        parent_registration_sha256=pin,
        parent_lookup=lookup,
        request_sha256=ticket.request_sha256,
        extract=extract,
    )
    return RecordChain(first, ticket, second)
