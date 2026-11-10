"""Prospective V3.2 atomic review with fact-only counterexample admission.

V3.1 requests, validators and frozen replies are untouched. V3.2 compiles its own
wire format. Rejected completion attempts remain visible as unproven findings;
they do not become hard vetoes merely by being attached to the target component.
Independent target ambiguities, demonstrated defects and decisive gaps remain.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import Field, model_validator

from bench import answer_specific_challenge_v31 as atomic
from bench import answer_specific_counterexample_v32 as facts
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-challenge-v3.2"
PROMPT = """Independently review the frozen proposal against the complete policy, literal
question and scenario. Author each atomic finding once using the original component and
citation identities. Assess exactly the required uncertainty IDs, once each. Do not author
aggregate judgments, reverse links, claim copies, or replacement answers.
A defeating completion may ONLY assign every unknown case-fact slot in the frozen source
policy contract and provide an ordered derivation using its existing rule IDs. Supply
model values for any derived atoms left unassigned by full rule closure; these values are
checked only for total-world consistency and never count as proof premises. Do not add rules, external exceptions, fact slots, new meanings or assumed policy obligations. A
statement that rules may differ does not supply any particular alternative rule. Preserve
all reported facts and the exact YES proposition, mode, quantifier, time, scope and conditions.
Code checks all frozen rules and constraints, not only the selected proof. A failed or
unsupported certificate is recorded as unproven, not as a hard veto. Do not relabel an
invented exception as a demonstrated defect or a source gap. A decisive source gap must
identify the exact unsupported step required by this answer, not an unclaimed consequence.
For a genuine local defect identify the affected target/ground component and cite the
source, so a later bounded repair can correct that component. Do not repair in this response.
The source abstraction itself is empirical, not a proof of the natural-language policy.
Return one AnswerChallengeV32 schema-root JSON object, without labels or bookkeeping."""


class Materiality(Record):
    effect: review.BlockerEffect
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    unsupported_step: str | None = None
    defeating_completion: facts.FactCompletion | None = None

    @model_validator(mode="after")
    def proof_shape(self) -> Materiality:
        if self.effect == "decisive_source_gap":
            if not self.unsupported_step or self.defeating_completion is not None:
                raise ValueError("source gap needs its exact unsupported step and no completion")
        elif self.effect == "defeating_completion":
            if self.defeating_completion is None or self.unsupported_step is not None:
                raise ValueError("completion effect requires its fact-only certificate")
        elif self.unsupported_step is not None or self.defeating_completion is not None:
            raise ValueError("nondecisive assessment cannot carry decisive proof fields")
        return self


class Issue(review.AtomicIssue):
    materiality: Materiality | None = None

    @model_validator(mode="after")
    def own_materiality(self) -> Issue:
        if (self.severity == "concern") != (self.materiality is not None):
            raise ValueError("each concern needs one assessment; defects have none")
        return self


class AnswerChallengeV32(Record):
    issues: tuple[Issue, ...] = ()
    uncertainty_assessments: dict[atomic.UncertaintyId, Materiality]


def prepare_challenge(
    proposal_request: dict[str, Any],
    bound: dict[str, Any],
    policy_contract: dict[str, Any],
) -> dict[str, Any]:
    facts.verify_policy(policy_contract)
    if policy_contract["public"] != proposal_request.get("public") or policy_contract[
        "source_snapshot_identity"
    ] != proposal_request.get("source_snapshot_identity"):
        raise ValueError("policy contract belongs to a different public source snapshot")
    base = atomic.prepare_challenge(proposal_request, bound)
    body = {key: value for key, value in base.items() if key != "request_sha256"}
    schema = AnswerChallengeV32.model_json_schema()
    ids = base["required_uncertainty_ids"]
    schema["properties"]["uncertainty_assessments"] = {
        "type": "object",
        "properties": {uid: {"$ref": "#/$defs/Materiality"} for uid in ids},
        "required": ids,
        "additionalProperties": False,
    }
    body.update(
        protocol=PROTOCOL,
        prompt=PROMPT,
        response_schema=schema,
        policy_contract=copy.deepcopy(policy_contract),
    )
    return legacy._seal(body)


def _parent(request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    proposal_request = review.prepare_proposal(
        request["public"],
        semantic_target=request["semantic_target"],
        source_snapshot_identity=request["source_snapshot_identity"],
    )
    bound = {
        "status": "valid",
        "request_sha256": request["proposal_request_sha256"],
        "raw_sha256": request["proposal_raw_sha256"],
        "citation_catalog_sha256": request["citation_catalog_sha256"],
        "proposal": copy.deepcopy(request["frozen_proposal"]),
    }
    return proposal_request, bound


def verify_challenge_request(request: dict[str, Any]) -> None:
    try:
        if request.get("protocol") != PROTOCOL:
            raise ValueError("foreign challenge protocol")
        proposal_request, bound = _parent(request)
        # Reuse the original proposal-content reconstruction, not just its hash.
        atomic.verify_challenge_request(atomic.prepare_challenge(proposal_request, bound))
        if prepare_challenge(proposal_request, bound, request["policy_contract"]) != request:
            raise ValueError("V3.2 request reconstruction changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("V3.2 challenge request binding or reconstruction changed") from error


def _compile(
    request: dict[str, Any], reply: AnswerChallengeV32
) -> tuple[review.AnswerChallengeV3, dict[str, Any]]:
    components = set(request["component_catalog"])
    catalog = legacy._citation_map(request)
    legacy._unique(tuple(issue.issue_id for issue in reply.issues), "issue identity")
    if {issue.issue_id for issue in reply.issues} & components:
        raise ValueError("issue identity collides with an original component")
    # Validate original identities even for findings whose certificate fails.
    # An unproven certificate is not a normalization escape for malformed links.
    for issue in reply.issues:
        legacy._unique(issue.affected_component_ids, "issue component identity")
        if not set(issue.affected_component_ids) <= components:
            raise ValueError("issue references an unknown component")
        legacy._check_evidence(catalog, issue.evidence_ids)
    diagnostics: dict[str, Any] = {}

    def materiality(source_id: str, value: Materiality) -> dict[str, Any]:
        legacy._check_evidence(catalog, value.evidence_ids)
        result: dict[str, Any] = value.model_dump(mode="json")
        completion = value.defeating_completion
        if completion is None:
            return result
        checked = facts.check_completion(
            request["policy_contract"], request["frozen_proposal"], completion
        )
        diagnostics[source_id] = checked
        if checked["status"] != "admitted":
            result.update(effect="unknown", defeating_completion=None)
            return result
        assignments = [
            atom.atom_id + "=" + str(atom.value).lower() for atom in completion.assignments
        ]
        result["defeating_completion"] = {
            "additional_assumptions": assignments
            or ["No additional facts; reported facts suffice."],
            "opposite_result_reason": "Checked frozen-rule trace: "
            + ", ".join(completion.rule_ids),
            "evidence_ids": list(value.evidence_ids),
        }
        return result

    uncertainties = {
        uid: materiality(uid, value) for uid, value in reply.uncertainty_assessments.items()
    }
    issues: list[dict[str, Any]] = []
    for issue in reply.issues:
        value = issue.model_dump(mode="json", exclude={"materiality"})
        if issue.materiality is not None:
            value["materiality"] = materiality(issue.issue_id, issue.materiality)
            if diagnostics.get(issue.issue_id, {}).get("status") == "unproven":
                # It is a failed counterexample, not an independent demonstration
                # of target ambiguity. Keep it in wire_challenge and diagnostics.
                continue
        issues.append(value)
    canonical = atomic._compile(
        request,
        atomic.AnswerChallengeV31.model_validate(
            {"issues": issues, "uncertainty_assessments": uncertainties}
        ),
    )
    review._validate_challenge_semantics(request, canonical)
    return canonical, diagnostics


def _semantic_payload(request: dict[str, Any], reply: AnswerChallengeV32) -> dict[str, Any]:
    canonical, diagnostics = _compile(request, reply)
    return {
        "wire_challenge": reply.model_dump(mode="json"),
        "challenge": canonical.model_dump(mode="json"),
        "derived_judgments": review._scope_statuses(request, canonical),
        "completion_admission": diagnostics,
        "policy_contract_sha256": request["policy_contract"]["request_sha256"],
        "semantic_truth_verified": False,
    }


def validate_challenge(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    verify_challenge_request(request)
    base = {
        "request_sha256": request["request_sha256"],
        "proposal_request_sha256": request["proposal_request_sha256"],
        "proposal_raw_sha256": request["proposal_raw_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_bytes),
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "V3.2 challenge response")
        reply = AnswerChallengeV32.model_validate(value)
        payload = _semantic_payload(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "review_invalid",
            "error": str(error),
        }
    return {**base, "status": "valid", "operational_reason": None, **payload}


def reduce_answer(
    proposal_result: dict[str, Any],
    challenge_result: dict[str, Any] | None,
    *,
    request: dict[str, Any],
) -> dict[str, Any]:
    """Recheck mechanical results and lineage before using the existing reducer."""

    verify_challenge_request(request)
    if (
        proposal_result.get("request_sha256") != request["proposal_request_sha256"]
        or proposal_result.get("raw_sha256") != request["proposal_raw_sha256"]
        or proposal_result.get("proposal") != request["frozen_proposal"]
    ):
        raise ValueError("review parent payload or lineage changed")
    if challenge_result is not None:
        if any(
            challenge_result.get(key) != request[key]
            for key in ("request_sha256", "proposal_request_sha256", "proposal_raw_sha256")
        ):
            raise ValueError("review belongs to a different V3.2 request or parent")
        if challenge_result.get("status") == "valid":
            reply = AnswerChallengeV32.model_validate(challenge_result["wire_challenge"])
            rebuilt = _semantic_payload(request, reply)
            if any(challenge_result.get(key) != value for key, value in rebuilt.items()):
                raise ValueError("review validation payload changed")
    result = review.reduce_answer(proposal_result, challenge_result)
    result["completion_admission"] = (
        {}
        if challenge_result is None
        else copy.deepcopy(challenge_result.get("completion_admission", {}))
    )
    result["policy_contract_sha256"] = request["policy_contract"]["request_sha256"]
    result["protocol"] = PROTOCOL
    return result
