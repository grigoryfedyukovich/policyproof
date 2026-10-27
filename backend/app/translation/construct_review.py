"""Bounded, source-wide review before grounding or making a commitment.

Review is an explicit model proposal, not a proof of English fidelity. This
controller has no labels, benchmark IDs, score thresholds or unbounded retries.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.translation import construct_service as service
from app.translation.condition_sources import project_source_answers, units_from_contents
from app.translation.construct_compiler import lower_constructs, source_units
from app.translation.construct_diagnostics import binding_key, diagnose_goal, diagnose_policy
from app.translation.construct_models import ConstructTheory
from app.translation.decision import Record, fingerprint

PROTOCOL = "construct-review-v1"
BUDGETS = {"goal_repair": 1, "policy_repair": 1, "policy_review": 1}
ROLES = {
    "sufficient": "grant",
    "negative": "grant",
    "discretionary": "discretion",
    "necessary": "necessary",
    "exhaustive": "exhaustive",
    "prerequisite": "condition",
    "scope": "scope",
    "exception": "exception",
    "definition": "definition",
    "fact": "fact",
    "gap": "unsupported",
    "diagnostic": "unsupported",
}


class UnitAssessment(Record):
    unit_ids: tuple[str, ...] = Field(min_length=1)
    target_ids: tuple[str, ...] = Field(min_length=1)
    relevance: Literal["applies", "excluded", "unresolved"]
    roles: tuple[
        Literal[
            "grant",
            "necessary",
            "exhaustive",
            "condition",
            "scope",
            "exception",
            "definition",
            "fact",
            "procedure",
            "discretion",
            "unsupported",
            "context",
            "structural",
        ],
        ...,
    ] = Field(min_length=1)
    owner_ids: tuple[str, ...] = ()
    exclusion_basis: (
        Literal["actor", "action", "object", "decision_facet", "scope", "background", "structural"]
        | None
    ) = None
    source_description: str = Field(min_length=4)
    target_description: str = Field(min_length=4)
    rationale: str = Field(min_length=12)


class ReviewFinding(Record):
    kind: Literal[
        "omitted_condition",
        "omitted_exception",
        "omitted_scope",
        "omitted_definition",
        "wrong_force",
        "procedure_as_eligibility",
        "wrong_target",
        "unsupported_meaning",
        "structural",
    ]
    unit_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=12)
    resolved: bool


class PolicyReview(Record):
    candidate_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: Literal["approved", "revised", "unsupported", "ambiguous_target"]
    assessments: tuple[UnitAssessment, ...] = ()
    findings: tuple[ReviewFinding, ...] = ()
    policy: ConstructTheory | None = None
    summary: str = Field(min_length=12)


REVIEW_PROMPT = (
    service.route_service.COMMON
    + """
Perform a separate completeness and fidelity review of the WHOLE supplied policy
against the frozen question target. The candidate is untrusted. Do not predict an
answer, infer scenario facts or optimize for an evaluator. No earlier solver
answer or evaluator reference is supplied.

Look beyond an affirmative sentence: find every applicable necessary condition,
exception, scope, definition, temporal qualification, discretionary clause,
alternative route and instruction that affects the SAME actor/action/object and
decision facet. An application procedure alone does not grant eligibility.
Preserve 'only if', 'unless', 'usually', 'may' and discretionary qualifications.
Unknown facts remain unknown. Do not alter the frozen target to make a proof work.

Assess EVERY supplied unit exactly once. Group units only when their roles,
owners and relevance explanation actually match. For excluded units, state a
specific source_description, target_description, exclusion_basis and rationale.
A generic 'background or other procedures' reason does not establish relevance.
Unit IDs refer to exact supplied citations; do not invent IDs. Applicable roles
must be represented by the returned policy's bindings. Review source-defined
classifications and numeric units as well as grants. Do not add empty constructs
or exhaustive closure merely to improve coverage.

Use outcome=approved only if the complete candidate is faithful and no relevant
meaning is omitted; leave policy=null. Use revised for a complete corrected
ConstructTheory, list resolved findings, and assess the corrected policy. Its
target must remain identical. Use unsupported or ambiguous_target with findings
when meaning cannot be faithfully preserved. Never certify unresolved findings.
Return candidate_sha256 unchanged. A structured review is still a model proposal.
"""
)

REPAIR_PROMPT = """
Repair this single invalid translation attempt using the exact supplied public
inputs and structural diagnostics. Return a complete object under the schema.
Preserve the question's actual meaning; never mechanically change a proposition
kind or decision facet just to satisfy validation. Keep source qualifications,
citations, explicit gaps and factual input/output roles. Expected binding IDs
explain structural relationships; they are not new source evidence. Do not make
an unsupported unit irrelevant to evade its coverage obligation. One repair is
allowed. Missing scenario information cannot be invented. No answer or evaluator
reference is available.
"""


def custom_request(phase, payload, schema, prompt):
    value = {
        "protocol": PROTOCOL,
        "phase": phase,
        "prompt": prompt,
        "payload": payload,
        "schema": schema.model_json_schema(),
    }
    return {**value, "request_sha256": fingerprint(value)}


def repair_request(phase, public, previous, diagnostics, goal=None, *, answer_mode="conditional"):
    owner = "goal" if phase == "goal_repair" else "policy"
    base = service.request_for(owner, public, goal, answer_mode=answer_mode)
    return custom_request(
        phase,
        {**base["payload"], "previous_proposal": previous, "structural_diagnostics": diagnostics},
        service.SCHEMAS[owner],
        base["prompt"] + REPAIR_PROMPT,
    )


def review_request(public, goal, candidate):
    base = service.request_for("policy", public, goal, answer_mode=goal.contract.answer_mode)
    return custom_request(
        "policy_review",
        {
            **base["payload"],
            "candidate": candidate.model_dump(mode="json"),
            "candidate_sha256": fingerprint(candidate),
            "review_checklist": [
                "necessary conditions",
                "exceptions",
                "scope and time",
                "definitions",
                "procedure versus eligibility",
                "discretion",
                "alternative routes",
            ],
        },
        PolicyReview,
        REVIEW_PROMPT,
    )


def validate_review(public, goal, candidate, response):
    review = PolicyReview.model_validate(response)
    if review.candidate_sha256 != fingerprint(candidate):
        raise ValueError("review does not bind the exact candidate")
    units = {u["unit_id"] for u in source_units(public.policy_text)}
    targets = {t.symbol_id for t in goal.contract.targets}
    for finding in review.findings:
        if not set(finding.unit_ids) <= units:
            raise ValueError("review finding names an unknown source unit")
    if review.outcome in {"unsupported", "ambiguous_target"}:
        if not review.findings or review.policy is not None:
            raise ValueError("stopped review requires findings and cannot adopt a replacement")
        return review, candidate
    if any(not f.resolved for f in review.findings):
        raise ValueError("unresolved findings cannot approve a policy")
    if review.outcome == "approved":
        if review.policy is not None or review.findings:
            raise ValueError("approval cannot hide a correction or a finding")
        accepted = candidate
    else:
        if review.policy is None or not review.findings:
            raise ValueError("revision requires a complete replacement and resolved findings")
        accepted = service.validate_response(
            "policy",
            public,
            review.policy.model_dump(mode="json"),
            goal,
            answer_mode=goal.contract.answer_mode,
        )
        if fingerprint(accepted) == fingerprint(candidate):
            raise ValueError("no progress: revised policy is identical to the candidate")
    dispositions = {uid: d for d in accepted.units for uid in d.unit_ids}
    seen = set()
    for assessment in review.assessments:
        ids = set(assessment.unit_ids)
        if len(ids) != len(assessment.unit_ids) or seen & ids or not ids <= units:
            raise ValueError("review must assess each known source unit exactly once")
        seen |= ids
        if set(assessment.target_ids) != targets or len(set(assessment.target_ids)) != len(
            assessment.target_ids
        ):
            raise ValueError("review must assess each unit against every distinct frozen target")
        if len(set(assessment.roles)) != len(assessment.roles) or len(
            set(assessment.owner_ids)
        ) != len(assessment.owner_ids):
            raise ValueError("review roles and owners must be distinct")
        if assessment.relevance == "unresolved":
            # A named, cited gap is an honest source account, not an omission
            # or a grant. Keep it in the policy so query-local scope checking
            # can block it or establish that observations place it out of scope.
            if assessment.exclusion_basis is not None or "unsupported" not in assessment.roles:
                raise ValueError("unresolved source units require explicit unsupported coverage")
            for uid in ids:
                item = dispositions[uid]
                if (
                    item.disposition != "unsupported"
                    or not item.bindings
                    or any(b.kind not in {"gap", "diagnostic"} for b in item.bindings)
                    or {b.owner_id for b in item.bindings} != set(assessment.owner_ids)
                ):
                    raise ValueError(
                        "unresolved source units must bind their exact named gap or diagnostic"
                    )
            continue
        if assessment.relevance == "excluded":
            if assessment.exclusion_basis is None or assessment.owner_ids:
                raise ValueError(
                    "excluded units require an explicit relevance boundary and no construct owners"
                )
            if (
                assessment.source_description.strip().casefold()
                == assessment.target_description.strip().casefold()
            ):
                raise ValueError("exclusion must distinguish the source from the frozen target")
            if any(dispositions[uid].disposition != "irrelevant" for uid in ids):
                raise ValueError("review exclusion disagrees with the policy inventory")
        else:
            if assessment.exclusion_basis is not None:
                raise ValueError("applicable units cannot also have an exclusion basis")
            for uid in ids:
                item = dispositions[uid]
                if item.disposition != "structured":
                    raise ValueError("applicable meaning needs an executable source binding")
                if {b.owner_id for b in item.bindings} != set(assessment.owner_ids):
                    raise ValueError(
                        "review owners must match every assessed unit's actual bindings"
                    )
                if not {ROLES[binding_key(b)[0]] for b in item.bindings} <= set(assessment.roles):
                    raise ValueError("review roles must account for every bound source relation")
                if "procedure" in assessment.roles and "grant" in assessment.roles:
                    for route in accepted.routes:
                        if (
                            "route:" + route.route_id in assessment.owner_ids
                            and route.target.level in {"eligibility", "approval", "award"}
                        ):
                            raise ValueError(
                                "a procedural instruction cannot certify an eligibility or award grant"
                            )
    if seen != units:
        raise ValueError("completeness review omitted source units")
    return review, accepted


def validate_envelope(request, receipt):
    if receipt.get("request_sha256") != request["request_sha256"]:
        raise ValueError("response does not bind the exact request")
    if not all(
        isinstance(receipt.get(k), str) and receipt[k].strip() for k in ("provider", "model")
    ):
        raise ValueError("record the actual filling provider and model")
    if receipt.get("response") is None:
        raise ValueError("a submitted response cannot be empty")


class Pending(Exception):
    def __init__(self, phase, request_sha256):
        self.phase = phase
        self.request_sha256 = request_sha256


def run_reviewed(public, take, *, seeds=None, answer_mode="conditional", projection_units=None):
    """Replay a finite dependency graph; take(name, bound_request) returns an envelope.

    Seeds are original {request, receipt} pairs. Reuse requires complete request
    equality, not just similar text, model names or a response hash.
    """
    if answer_mode not in {"conditional", "determinate"}:
        raise ValueError("unknown answer mode")
    seeds = seeds or {}
    events, attempts = [], {k: 0 for k in BUDGETS}
    review_record = None
    owner = "goal"

    def record(name, request, receipt, origin):
        validate_envelope(request, receipt)
        events.append(
            {
                "phase": name,
                "origin": origin,
                "request_sha256": request["request_sha256"],
                "receipt_sha256": fingerprint(receipt),
                "provider": receipt["provider"],
                "model": receipt["model"],
            }
        )
        return receipt["response"]

    def obtain(name, request):
        if name in attempts:
            attempts[name] += 1
            if attempts[name] > BUDGETS[name]:
                raise ValueError("review budget exhausted")
        receipt = take(name, request)
        if receipt is None:
            if name in attempts:
                attempts[name] -= 1
            raise Pending(name, request["request_sha256"])
        return record(name, request, receipt, "new_bound_reply")

    def initial(phase, goal=None):
        request = service.request_for(phase, public, goal, answer_mode=answer_mode)
        original = seeds.get(phase)
        if original and original["request"] == request:
            return record(phase, request, original["receipt"], "identical_parent_request")
        return obtain(phase, request)

    def finish(result):
        return {
            **result,
            "refinement": {
                "protocol": PROTOCOL,
                "budgets": BUDGETS,
                "attempts": attempts,
                "events": events,
                "source_review": review_record,
                "qualification": "bounded model review of source fidelity; not an English-semantics proof",
            },
        }

    def stop(code, next_owner, reason):
        return finish(
            {
                "status": "completed",
                "answer": "abstain",
                "stop_code": code,
                "reason": reason,
                "repair_plan": {"owner": next_owner, "action": "stop_after_bounded_review"},
                "source_projection": {
                    "answers": [],
                    "complete": True,
                    "groups": [],
                    "unmapped": [],
                },
            }
        )

    try:
        raw_goal = initial("goal")
        try:
            goal = service.validate_response("goal", public, raw_goal, answer_mode=answer_mode)
        except ValueError:
            request = repair_request(
                "goal_repair",
                public,
                raw_goal,
                diagnose_goal(public, raw_goal, answer_mode=answer_mode),
                answer_mode=answer_mode,
            )
            repaired = obtain("goal_repair", request)
            if fingerprint(repaired) == fingerprint(raw_goal):
                return stop(
                    "no_progress", "goal", "The single goal repair repeated the invalid proposal."
                )
            goal = service.validate_response("goal", public, repaired, answer_mode=answer_mode)
        owner = "policy"
        raw_policy = initial("policy", goal)
        try:
            policy = service.validate_response(
                "policy", public, raw_policy, goal, answer_mode=answer_mode
            )
        except ValueError:
            request = repair_request(
                "policy_repair",
                public,
                raw_policy,
                diagnose_policy(public, goal, raw_policy, answer_mode=answer_mode),
                goal,
                answer_mode=answer_mode,
            )
            repaired = obtain("policy_repair", request)
            if fingerprint(repaired) == fingerprint(raw_policy):
                return stop(
                    "no_progress",
                    "policy",
                    "The single structural repair repeated the invalid proposal.",
                )
            policy = service.validate_response(
                "policy", public, repaired, goal, answer_mode=answer_mode
            )
        request = review_request(public, goal, policy)
        response = obtain("policy_review", request)
        review, policy = validate_review(public, goal, policy, response)
        review_record = {
            "request_sha256": request["request_sha256"],
            "review_sha256": fingerprint(review),
            "outcome": review.outcome,
            "assessed_units": sum(len(a.unit_ids) for a in review.assessments),
        }
        if review.outcome in {"unsupported", "ambiguous_target"}:
            return stop(
                review.outcome,
                "goal" if review.outcome == "ambiguous_target" else "policy",
                review.summary,
            )
        unconditional = [g for g in policy.gaps if g.affects_query and g.applies_when is None]
        if unconditional:
            # These gaps block the kernel for every possible observation.
            # Requesting facts cannot repair unsupported source interpretation.
            result = stop(
                "unconditional_source_gap",
                "policy",
                "Unconditional query-relevant source gaps require source interpretation, not more scenario observations.",
            )
            result["source_gaps"] = [
                {
                    "gap_id": g.gap_id,
                    "reason": g.reason,
                    "evidence": g.evidence.model_dump(mode="json"),
                }
                for g in unconditional
            ]
            result["repair_plan"]["action"] = "stop_unresolved_source_semantics"
            return result
        preflight = service.support_preflight(public, goal, policy)
        if not preflight["ready_for_scenario"]:
            result = service.review_result(preflight, [])
            return finish(
                {
                    **result,
                    "status": "completed",
                    "stop_code": "source_support_stop",
                    "source_projection": {
                        "answers": [],
                        "complete": True,
                        "groups": [],
                        "unmapped": [],
                    },
                }
            )
        owner = "scenario"
        request = service.request_for("scenario", public, goal, policy, answer_mode=answer_mode)
        original = seeds.get("scenario")
        if original and original["request"] == request:
            raw_scenario = record(
                "scenario", request, original["receipt"], "identical_parent_request"
            )
        else:
            raw_scenario = obtain("scenario", request)
        scenario = service.validate_response(
            "scenario", public, raw_scenario, goal, policy, answer_mode=answer_mode
        )
        result = service.decide_routes(public, goal, policy, scenario)
        lowered = lower_constructs(public, goal, policy)
        projection = (
            project_source_answers(
                public,
                goal,
                lowered.theory,
                scenario,
                result,
                projection_units
                if projection_units is not None
                else units_from_contents(public.policy_text.split("\n")),
            )
            if result.get("answer") in {"yes", "no", "conditional"}
            else {"answers": [], "complete": True, "groups": [], "unmapped": []}
        )
        return finish({**result, "status": "completed", "source_projection": projection})
    except Pending as pending:
        return finish(
            {"status": "pending", "phase": pending.phase, "request_sha256": pending.request_sha256}
        )
    except (ValueError, KeyError) as error:
        return finish(
            {
                "status": "error",
                "answer": "abstain",
                "reason": str(error),
                "repair_plan": {"owner": owner, "action": "stop_invalid_attempt"},
            }
        )


def schema_for(phase):
    return (
        PolicyReview if phase == "policy_review" else service.SCHEMAS[phase.removesuffix("_repair")]
    )


def run_live(public, provider, *, answer_mode="conditional", max_output_tokens=12000):
    from app.llm.provider import ProviderCallError

    receipts = []

    def take(name, request):
        value = provider.generate(
            schema=schema_for(name),
            system_prompt=request["prompt"],
            payload=request["payload"],
            max_output_tokens=max_output_tokens,
        )
        receipt = {
            "request_sha256": request["request_sha256"],
            "provider": value.provider,
            "model": value.model_name,
            "response": value.parsed.model_dump(mode="json"),
        }
        receipts.append({"phase": name, **receipt})
        return receipt

    try:
        return {**run_reviewed(public, take, answer_mode=answer_mode), "receipts": receipts}
    except ProviderCallError as error:
        return {"status": "error", "answer": "abstain", "reason": str(error), "receipts": receipts}
