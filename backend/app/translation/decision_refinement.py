"""Source-owned repairs using the existing finite controller.

One serializable snapshot contains the live generation, pending dependency
rebuild and controller state. No labels, filesystem access or provider calls.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.dsl.canonicalize import canonicalize_expr
from app.refinement.controller import (
    Budget,
    Controller,
    Reason,
    RefinementStopped,
    State,
    ValidationReceipt,
)
from app.refinement.planner import Owner
from app.translation.decision import (
    Goal,
    PublicInput,
    Record,
    Situation,
    Theory,
    build_claim,
    decide,
    fingerprint,
)
from app.translation.decision_service import request_for, validate_response

PHASES = ("goal", "policy", "scenario")
OWNERS = {"goal": Owner.QUESTION, "policy": Owner.CAR, "scenario": Owner.SCENARIO}


class Generation(Record):
    goal: Goal
    policy: Theory
    scenario: Situation


def semantic_view(phase, value):
    """Ignore ids/rephrased explanations, not facts, meanings or release state.

    This detects normalized repeats, not every logically equivalent theory.
    The controller's finite budget also bounds forms that evade normalization.
    """
    raw = value.model_dump(mode="json")

    def expression(expr):
        return canonicalize_expr(expr).model_dump(mode="json", exclude_none=True)

    def citations(items):
        return sorted((getattr(c, "source", ""), c.quote) for c in items)

    def diagnostics():
        return sorted(
            (d.owner, d.kind, tuple(sorted(d.symbols)), tuple(citations(d.evidence)))
            for d in value.diagnostics
        )

    common = {"diagnostics": diagnostics()}
    if phase == "goal":
        return {
            **common,
            "symbols": sorted(raw["symbols"], key=lambda s: s["symbol_id"]),
            "query": expression(value.query),
            "issues": sorted(set(value.issues)),
            "bindings": sorted(
                (b.mention.quote, b.referent, citations(b.evidence)) for b in value.bindings
            ),
        }
    if phase == "policy":
        rules = [
            {
                "relation": r.relation,
                "condition": expression(r.condition),
                "head": expression(r.head),
                "evidence": citations(r.evidence),
            }
            for r in value.rules
        ]
        gaps = [
            {
                "evidence": g.evidence.quote,
                "affects_query": g.affects_query,
                "applies_when": expression(g.applies_when) if g.applies_when else None,
                "scope_evidence": citations(g.scope_evidence),
            }
            for g in value.gaps
        ]
        return {
            **common,
            "symbols": sorted(raw["symbols"], key=lambda s: s["symbol_id"]),
            "rules": sorted(rules, key=fingerprint),
            "gaps": sorted(gaps, key=fingerprint),
        }
    return {
        **common,
        "issues": sorted(set(value.issues)),
        "observations": sorted(
            [
                {"assertion": expression(o.assertion), "evidence": citations(o.evidence)}
                for o in value.observations
            ],
            key=fingerprint,
        ),
    }


def generation_hash(generation: Generation) -> str:
    return fingerprint({p: semantic_view(p, getattr(generation, p)) for p in PHASES})


class Candidate(Record):
    owner_phase: Literal["goal", "policy", "scenario"]
    request_id: str
    focus: dict
    goal: Goal | None = None
    policy: Theory | None = None
    scenario: Situation | None = None


class Snapshot(Record):
    protocol: Literal["source-refinement-v1"] = "source-refinement-v1"
    public: PublicInput
    generation: Generation
    controller: State
    initial_budget: Budget = Budget()
    history: tuple[Generation, ...] = Field(min_length=1)
    candidate: Candidate | None = None
    receipts: tuple[dict, ...] = ()
    failure: dict | None = None

    @model_validator(mode="after")
    def bound(self):
        if fingerprint(self.public) != self.controller.context_hash:
            raise ValueError("refinement public inputs changed")
        if self.controller.budget != self.initial_budget:
            raise ValueError("repair budget changed after initialization")
        if generation_hash(self.generation) != self.controller.current_generation:
            raise ValueError("untracked source generation edit")
        if tuple(generation_hash(g) for g in self.history) != self.controller.seen_generations:
            raise ValueError("refinement history does not match controller generations")
        if self.controller.in_flight:
            raise ValueError("source snapshots commit generation and controller atomically")
        if self.candidate:
            if not any(
                r.request_id == self.candidate.request_id
                and r.status == "pending"
                and r.generation_hash == self.controller.current_generation
                and r.owner == OWNERS[self.candidate.owner_phase]
                and r.kind == "source_" + self.candidate.owner_phase
                and r.defect_hash == fingerprint(self.candidate.focus)
                for r in self.controller.requests
            ):
                raise ValueError("candidate is not bound to a current owner request")
        build_claim(
            self.public, self.generation.goal, self.generation.policy, self.generation.scenario
        )
        return self


class DecisionRefinement:
    def __init__(self, snapshot: Snapshot):
        self.snapshot = snapshot

    @classmethod
    def start(cls, public: PublicInput, generation: Generation, budget: Budget | None = None):
        controller = Controller.start(fingerprint(public), generation_hash(generation), budget)
        return cls(
            Snapshot(
                public=public,
                generation=generation,
                controller=controller.state,
                initial_budget=controller.state.budget,
                history=(generation,),
            )
        )

    def reject(self, phase, reason):
        controller = Controller(self.snapshot.controller)
        controller.reject()
        self._update(
            controller=controller.state, candidate=None, failure={"phase": phase, "reason": reason}
        )

    def _update(self, **changes):
        self.snapshot = Snapshot.model_validate({**self.snapshot.model_dump(), **changes})

    def result(self):
        g = self.snapshot.generation
        return decide(self.snapshot.public, g.goal, g.policy, g.scenario)

    def _route(self, result):
        g = self.snapshot.generation
        finding = result["verification"]["finding"]
        if finding == "IMPOSSIBLE_PREMISES":
            return None, {"stop": Reason.INCONSISTENT}
        if finding in {"TOO_COMPLEX", "NO_TRANSLATION"}:
            return None, {"stop": Reason.UNSUPPORTED}
        if finding not in {"VALID", "INVALID", "SATISFIABLE_BUT_NOT_ENTAILED"}:
            return None, {"stop": Reason.SOURCE_REVIEW}
        if g.goal.issues or any(d.kind != "missing_fact" for d in g.goal.diagnostics):
            return "goal", {
                "legacy_issues": list(g.goal.issues),
                "diagnostics": [d.model_dump(mode="json") for d in g.goal.diagnostics],
            }
        missing = result["query_coverage"]["absent_from_policy_rules"]
        active = [d["index"] for d in result["gap_dispositions"] if d["blocking"]]
        if (
            active
            or any(d.kind != "missing_fact" for d in g.policy.diagnostics)
            or (
                missing
                and result["answer"] == "abstain"
                and result["query_coverage"]["unconnected_nonfactual_symbols"]
            )
        ):
            return "policy", {
                "unconnected_query_symbols": missing,
                "active_gap_indices": active,
                "diagnostics": [d.model_dump(mode="json") for d in g.policy.diagnostics],
            }
        if g.scenario.issues or any(d.kind != "missing_fact" for d in g.scenario.diagnostics):
            return "scenario", {
                "legacy_issues": list(g.scenario.issues),
                "diagnostics": [d.model_dump(mode="json") for d in g.scenario.diagnostics],
            }
        return None, {
            "stop": Reason.VERIFIED if result["answer"] != "abstain" else Reason.UNKNOWN_INFORMATION
        }

    def next_request(self):
        # Revalidate nested JSON fields as well as immutable model attributes.
        self._update()
        snapshot = self.snapshot
        controller = Controller(snapshot.controller)
        stage = snapshot.candidate
        if stage is None:
            if controller.state.stop_reason is not None:
                return None
            phase, focus = self._route(self.result())
            if phase is None:
                controller.terminal(focus["stop"])
                self._update(controller=controller.state)
                return None
            try:
                ticket = controller.reserve(OWNERS[phase], "source_" + phase, fingerprint(focus))
            except RefinementStopped:
                self._update(controller=controller.state)
                return None
            g = snapshot.generation
            stage = Candidate(
                owner_phase=phase,
                request_id=ticket.request_id,
                focus=focus,
                goal=g.goal if phase != "goal" else None,
                policy=g.policy if phase == "scenario" else None,
            )
            self._update(controller=controller.state, candidate=stage)
        phase = "goal" if stage.goal is None else "policy" if stage.policy is None else "scenario"
        request = request_for(phase, snapshot.public, stage.goal, stage.policy)
        request.pop("request_sha256")
        if phase == stage.owner_phase:
            request["payload"] = {
                **request["payload"],
                "previous_response": getattr(snapshot.generation, phase).model_dump(mode="json"),
                "repair_focus": stage.focus,
                "repair_instruction": "Resolve only source-supported defects. Missing information stays unknown. An unchanged proposal is valid; never seek a preferred answer.",
            }
        request.update(
            owner_request_id=stage.request_id,
            base_generation_sha256=self.snapshot.controller.current_generation,
        )
        return {**request, "request_sha256": fingerprint(request)}

    def submit(self, receipt: dict):
        request = self.next_request()
        if request is None or receipt.get("request_sha256") != request["request_sha256"]:
            raise ValueError("response is not bound to the current source repair request")
        if not all(
            isinstance(receipt.get(k), str) and receipt[k].strip() for k in ("model", "provider")
        ):
            raise ValueError("actual filling model and provider required")
        snapshot = self.snapshot
        stage = snapshot.candidate
        phase = request["phase"]
        controller = Controller(snapshot.controller)
        try:
            value = validate_response(
                phase, snapshot.public, receipt["response"], stage.goal, stage.policy
            )
            records = (
                *snapshot.receipts,
                {**receipt, "phase": phase, "accepted_response": value.model_dump(mode="json")},
            )
            if phase == stage.owner_phase and semantic_view(phase, value) == semantic_view(
                phase, getattr(snapshot.generation, phase)
            ):
                controller.prepare(
                    (stage.request_id,),
                    ValidationReceipt(
                        context_hash=controller.state.context_hash,
                        candidate_hash=controller.state.current_generation,
                        schema_valid=True,
                        inputs_bound=True,
                        generation_valid=True,
                    ),
                )
                controller.finish(controller.state.current_generation)
                self._update(controller=controller.state, candidate=None, receipts=records)
                return "no_progress"
            stage = stage.model_copy(update={phase: value})
            if any(getattr(stage, p) is None for p in PHASES):
                self._update(candidate=stage, receipts=records)
                return "rebuilding_dependencies"
            candidate = Generation(goal=stage.goal, policy=stage.policy, scenario=stage.scenario)
            validation = decide(
                snapshot.public, candidate.goal, candidate.policy, candidate.scenario
            )
            if validation["verification"]["finding"] not in {
                "VALID",
                "INVALID",
                "SATISFIABLE_BUT_NOT_ENTAILED",
            }:
                raise ValueError("candidate consistency could not be established")
            digest = generation_hash(candidate)
            controller.prepare(
                (stage.request_id,),
                ValidationReceipt(
                    context_hash=controller.state.context_hash,
                    candidate_hash=digest,
                    schema_valid=True,
                    inputs_bound=True,
                    generation_valid=True,
                ),
            )
            controller.finish(digest)
            self._update(
                generation=candidate,
                controller=controller.state,
                candidate=None,
                history=(*snapshot.history, candidate)
                if digest != generation_hash(snapshot.generation)
                else snapshot.history,
                receipts=records,
            )
            return "accepted" if controller.state.stop_reason is None else "no_progress"
        except (ValueError, KeyError) as error:
            controller.reject()
            self._update(
                controller=controller.state,
                candidate=None,
                failure={"phase": phase, "reason": str(error)},
                receipts=(*snapshot.receipts, {**receipt, "phase": phase, "accepted": False}),
            )
            raise
        except RefinementStopped:
            self._update(controller=controller.state, candidate=None)
            raise
