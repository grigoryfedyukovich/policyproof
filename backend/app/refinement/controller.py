"""Finite, result-independent refinement state machine. No I/O or model calls."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.refinement.planner import Frozen, Owner

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


class Budget(Frozen):
    total: int = Field(default=6, ge=0, le=10000)
    per_owner: int = Field(default=2, ge=0, le=10000)


class Reason(StrEnum):
    NO_PROGRESS = "no_progress"
    REPEATED_DEFECT = "repeated_defect"
    CYCLE = "cycle"
    EXHAUSTED = "exhausted"
    REJECTED = "rejected"
    VERIFIED = "verified"
    UNKNOWN_INFORMATION = "unknown_information"
    UNSUPPORTED = "unsupported_fragment"
    NO_TARGET = "no_target"
    INCONSISTENT = "inconsistent_premises"
    SOURCE_REVIEW = "source_review_required"


class Request(Frozen):
    request_id: Digest
    owner: Owner
    kind: str = Field(min_length=1, max_length=100)
    defect_hash: Digest
    generation_hash: Digest
    status: Literal["pending", "accepted", "noop", "rejected", "invalidated"] = "pending"


class ValidationReceipt(Frozen):
    """Adapter checks bound to an exact candidate and public-input context.

    Input binding is provenance, not a natural-language entailment certificate.
    No finding, score, or desired answer participates in acceptance.
    """

    context_hash: Digest
    candidate_hash: Digest
    schema_valid: bool
    inputs_bound: bool
    generation_valid: bool


class Transition(Frozen):
    candidate_hash: Digest
    request_ids: tuple[Digest, ...]


class State(Frozen):
    schema_version: Literal["1"] = "1"
    context_hash: Digest
    current_generation: Digest
    seen_generations: tuple[Digest, ...]
    budget: Budget = Budget()
    requests: tuple[Request, ...] = ()
    stop_reason: Reason | None = None
    in_flight: Transition | None = None
    revision: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def coherent(self):
        if len(set(self.seen_generations)) != len(self.seen_generations):
            raise ValueError("duplicate generation fingerprint")
        if self.current_generation not in self.seen_generations:
            raise ValueError("current generation not in history")
        ids = [r.request_id for r in self.requests]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate request")
        if len(ids) > self.budget.total or any(
            n > self.budget.per_owner for n in Counter(r.owner for r in self.requests).values()
        ):
            raise ValueError("stored attempts exceed immutable budget")
        if self.in_flight:
            pending = {r.request_id for r in self.requests if r.status == "pending"}
            if not self.in_flight.request_ids or not set(self.in_flight.request_ids) <= pending:
                raise ValueError("transition has no current pending requests")
        return self


class RefinementStopped(RuntimeError):
    def __init__(self, reason: Reason):
        self.reason = reason
        super().__init__(reason.value)


class Controller:
    def __init__(self, state: State):
        self.state = state

    @classmethod
    def start(cls, context_hash: str, generation_hash: str, budget: Budget | None = None):
        return cls(
            State(
                context_hash=context_hash,
                current_generation=generation_hash,
                seen_generations=(generation_hash,),
                budget=budget or Budget(),
            )
        )

    def _update(self, **fields):
        # Revalidate every mutation, including round-tripped persisted state.
        self.state = State.model_validate(
            {**self.state.model_dump(), **fields, "revision": self.state.revision + 1}
        )

    def _stop(self, reason: Reason):
        self._update(stop_reason=reason)
        raise RefinementStopped(reason)

    def reserve(self, owner: Owner, kind: str, defect_hash: str) -> Request:
        if self.state.in_flight:
            raise ValueError("reconcile interrupted transition before planning")
        request_id = fingerprint([owner.value, kind, defect_hash, self.state.current_generation])
        for request in self.state.requests:
            if request.request_id == request_id:
                if request.status == "pending":
                    if self.state.stop_reason not in {None, Reason.EXHAUSTED}:
                        raise RefinementStopped(self.state.stop_reason)
                    return request  # idempotent re-emission never spends another attempt
                self._stop(Reason.REPEATED_DEFECT)
        if self.state.stop_reason is not None:
            raise RefinementStopped(self.state.stop_reason)
        counts = Counter(r.owner for r in self.state.requests)
        if (
            len(self.state.requests) >= self.state.budget.total
            or counts[owner] >= self.state.budget.per_owner
        ):
            self._stop(Reason.EXHAUSTED)
        request = Request(
            request_id=request_id,
            owner=owner,
            kind=kind,
            defect_hash=defect_hash,
            generation_hash=self.state.current_generation,
        )
        self._update(requests=(*self.state.requests, request))
        return request

    def prepare(self, request_ids: tuple[str, ...], receipt: ValidationReceipt):
        if self.state.in_flight:
            raise ValueError("an application is already in flight")
        if self.state.stop_reason not in {None, Reason.EXHAUSTED}:
            raise RefinementStopped(self.state.stop_reason)
        pending = {r.request_id: r for r in self.state.requests if r.status == "pending"}
        if (
            not request_ids
            or len(set(request_ids)) != len(request_ids)
            or not set(request_ids) <= pending.keys()
        ):
            raise ValueError("application must consume unique issued requests")
        if any(pending[r].generation_hash != self.state.current_generation for r in request_ids):
            raise ValueError("request belongs to a stale generation")
        if (
            receipt.context_hash != self.state.context_hash
            or not receipt.schema_valid
            or not receipt.inputs_bound
            or not receipt.generation_valid
        ):
            self._stop(Reason.REJECTED)
        if (
            receipt.candidate_hash != self.state.current_generation
            and receipt.candidate_hash in self.state.seen_generations
        ):
            self._stop(Reason.CYCLE)
        self._update(
            in_flight=Transition(candidate_hash=receipt.candidate_hash, request_ids=request_ids)
        )

    def finish(self, actual_hash: str):
        transaction = self.state.in_flight
        if transaction is None or actual_hash != transaction.candidate_hash:
            raise ValueError("application does not match the prepared candidate")
        changed = actual_hash != self.state.current_generation
        requests = []
        for request in self.state.requests:
            status = request.status
            if request.request_id in transaction.request_ids:
                status = "accepted" if changed else "noop"
            elif status == "pending":
                status = "invalidated"  # changed dependency or global no-progress stop
            requests.append(request.model_copy(update={"status": status}))
        self._update(
            current_generation=actual_hash,
            seen_generations=(*self.state.seen_generations, actual_hash)
            if changed
            else self.state.seen_generations,
            requests=tuple(requests),
            in_flight=None,
            stop_reason=None if changed else Reason.NO_PROGRESS,
        )

    def reconcile(self, actual_hash: str):
        if self.state.in_flight:
            if actual_hash == self.state.in_flight.candidate_hash:
                self.finish(actual_hash)
                return
            if actual_hash == self.state.current_generation:
                self._update(
                    in_flight=None
                )  # interrupted before any live semantic write; retry may validate again
                return
            raise ValueError(
                "partial/untracked generation after interrupted application; restore archived base"
            )
        if actual_hash != self.state.current_generation:
            raise ValueError(
                "untracked base edit; use a fresh baseline or restore the recorded generation"
            )

    def terminal(self, reason: Reason):
        if (
            not any(r.status == "pending" for r in self.state.requests)
            and self.state.stop_reason is None
        ):
            self._update(stop_reason=reason)

    def reject(self):
        """Mark a failed semantic candidate terminal without changing the base."""
        self._update(stop_reason=Reason.REJECTED)
