"""One target-preserving local repair and one independent V3.2 recheck.

Only identified source/inference grounds and extra explicit conditions may be
edited. Literal YES meaning, polarity, modality, quantifier, time, scope, observed
facts, uncertainty inventory and decisive-ground membership remain fixed. A
candidate alone never authorizes an answer. All historical protocols are intact.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import Field, model_validator

from bench import answer_specific_challenge_v32 as challenge
from bench import answer_specific_counterexample_v32 as policy
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-local-repair-v3.2"
BUNDLE_FORMAT = "answer-specific-local-repair-bundle-v3.2"
VALIDATION_FORMAT = "answer-specific-local-repair-validation-v3.2"
PROMPT = """Make at most one local repair of the identified substantiated claim defect.
Use only the frozen policy, question, scenario and local citation IDs. You may replace
only allowed ground claims and their evidence, and remove only the listed extra conditions.
You may replace one compound condition only with its exact listed source-qualified
replacement; do not discard a legitimate conjunct along with the defective one.
Do not edit observations, the YES proposition, polarity, mode, quantifier, time, scope,
decisive-ground membership or uncertainty inventory. Do not invent missing case facts or
policy rules. Do not replace an actual-outcome question with a mere possibility or route.
Return only the changed ground claims, removed conditions and updated rationale. Code
constructs the candidate from the unchanged original proposal. A later independent review
will see the corrected claim, not this repair request or the earlier review. A candidate is
not an answer until that review accepts it. Return disposition abstain with no edits when
the defect cannot be repaired within this exact edit scope. No retries or second repairs.
Return one LocalRepairResponse schema-root JSON object, without references or metadata."""


class GroundRepair(Record):
    component_id: str = Field(pattern=r"^g[0-9]{3}$")
    claim: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ConditionRepair(Record):
    original_condition: str = Field(min_length=1)
    replacement_condition: str = Field(min_length=1)


class LocalRepairResponse(Record):
    disposition: Literal["repair", "abstain"]
    ground_repairs: tuple[GroundRepair, ...] = Field(default=(), max_length=2)
    remove_conditions: tuple[str, ...] = Field(default=(), max_length=16)
    condition_repairs: tuple[ConditionRepair, ...] = Field(default=(), max_length=1)
    rationale: str | None = None
    explanation: str = Field(min_length=1)

    @model_validator(mode="after")
    def bounded_edit_shape(self) -> LocalRepairResponse:
        legacy._unique(tuple(item.component_id for item in self.ground_repairs), "repair component")
        legacy._unique(self.remove_conditions, "removed condition")
        if set(self.remove_conditions) & {r.original_condition for r in self.condition_repairs}:
            raise ValueError("one condition cannot be removed and replaced")
        edited = bool(self.ground_repairs or self.remove_conditions or self.condition_repairs)
        if self.disposition == "repair":
            if not edited or not self.rationale or not self.rationale.strip():
                raise ValueError("repair needs a local edit and an updated rationale")
        elif edited or self.rationale is not None:
            raise ValueError("an abstaining repair cannot carry edits")
        return self


def _sealed(body: dict[str, Any]) -> dict[str, Any]:
    return {**copy.deepcopy(body), "sha256": legacy.digest(body)}


def _edit_scope(
    request: dict[str, Any], result: dict[str, Any]
) -> tuple[list[str], list[str], dict[str, str], dict[str, Any]]:
    proposal = request["frozen_proposal"]
    target = policy.target_interpretation(request["policy_contract"])
    interpretation = proposal["interpretation"]
    for key, value in target.items():
        if key != "explicit_conditions" and interpretation[key] != value:
            raise ValueError(
                "nonlocal target mismatch cannot be repaired by weakening the question"
            )
    old_conditions = interpretation["explicit_conditions"]
    expected_conditions = target["explicit_conditions"]
    replacements: dict[str, str] = {}
    if [value for value in old_conditions if value in expected_conditions] == expected_conditions:
        removable = [value for value in old_conditions if value not in expected_conditions]
    elif len(old_conditions) == len(expected_conditions):
        changed = [
            (old, new)
            for old, new in zip(old_conditions, expected_conditions, strict=True)
            if old != new
        ]
        if len(changed) != 1:
            raise ValueError("local repair cannot add, reorder or invent target conditions")
        replacements = dict(changed)
        removable = []
    else:
        raise ValueError("local repair cannot add, reorder or invent target conditions")
    canonical = result["challenge"]
    if any(
        row["effect"] in {"defeating_completion", "decisive_source_gap"}
        for row in canonical["blocker_assessments"]
    ):
        raise ValueError("a substantive hard blocker is not a repairable local claim defect")
    defects = [issue for issue in canonical["issues"] if issue["severity"] == "defect"]
    if not defects:
        raise ValueError("repair requires an identified demonstrated defect")
    components = request["component_catalog"]
    allowed: set[str] = set()
    target_affected = False
    citations = legacy._citation_map(request)
    for issue in defects:
        # A defect asserted with only case facts is insufficient to authorize a
        # source-rule rewrite. The independent final review remains necessary.
        if not any(citations[eid]["source"] == "policy_text" for eid in issue["evidence_ids"]):
            raise ValueError("local repair defect lacks policy-source support")
        for component_id in issue["affected_component_ids"]:
            if component_id == "target":
                target_affected = True
                if not (removable or replacements):
                    raise ValueError("target defect has no removable local condition")
                continue
            component = components[component_id]
            if (
                component["component_kind"] != "ground"
                or component["ground_kind"] == "observed_fact"
            ):
                raise ValueError("local repair must not edit observations or uncertainty inventory")
            allowed.add(component_id)
    if len(allowed) > 2:
        raise ValueError("local repair exceeds its two-ground edit bound")
    if (removable or replacements) and not target_affected:
        raise ValueError("unidentified target-condition defect cannot be silently repaired")
    return (
        sorted(allowed),
        removable if target_affected else [],
        replacements if target_affected else {},
        target,
    )


def prepare_repair_bundle(
    proposal_request: dict[str, Any],
    proposal_result: dict[str, Any],
    challenge_request: dict[str, Any],
    challenge_result: dict[str, Any],
) -> dict[str, Any]:
    """Prepare one model-visible repair packet; parent evidence stays outside it."""

    review.verify_proposal_binding(proposal_request, proposal_result)
    decision = challenge.reduce_answer(proposal_result, challenge_result, request=challenge_request)
    if challenge_result.get("status") != "valid" or decision["primary_reason"] not in {
        "target_mismatch",
        "answer_defect",
    }:
        raise ValueError("local repair requires a valid review withholding for a local defect")
    if (
        challenge.prepare_challenge(
            proposal_request, proposal_result, challenge_request["policy_contract"]
        )
        != challenge_request
    ):
        raise ValueError("local repair parent challenge differs from its original request")
    grounds, removable, replacements, target = _edit_scope(challenge_request, challenge_result)
    lineage = {
        "proposal_request_sha256": proposal_request["request_sha256"],
        "proposal_raw_sha256": proposal_result["raw_sha256"],
        "review_request_sha256": challenge_request["request_sha256"],
        "review_raw_sha256": challenge_result["raw_sha256"],
        "policy_contract_sha256": challenge_request["policy_contract"]["request_sha256"],
    }
    model_request = legacy._seal(
        {
            "protocol": PROTOCOL,
            "stage": "local_repair",
            "prompt": PROMPT,
            "public": copy.deepcopy(proposal_request["public"]),
            "citation_catalog": copy.deepcopy(proposal_request["citation_catalog"]),
            "source_snapshot_identity": proposal_request["source_snapshot_identity"],
            "frozen_original_proposal": copy.deepcopy(proposal_result["proposal"]),
            "defect_issues": [
                copy.deepcopy(issue)
                for issue in challenge_result["challenge"]["issues"]
                if issue["severity"] == "defect"
            ],
            "allowed_ground_ids": grounds,
            "removable_conditions": removable,
            "allowed_condition_replacements": replacements,
            "target_lock": target,
            "lineage": lineage,
            "maximum_candidate_calls": 1,
            "maximum_independent_validation_calls": 1,
            "retries": 0,
            "response_schema": LocalRepairResponse.model_json_schema(),
        }
    )
    return _sealed(
        {
            "format": BUNDLE_FORMAT,
            "parent": {
                "proposal_request": copy.deepcopy(proposal_request),
                "proposal_result": copy.deepcopy(proposal_result),
                "challenge_request": copy.deepcopy(challenge_request),
                "challenge_result": copy.deepcopy(challenge_result),
            },
            "request": model_request,
        }
    )


def verify_repair_bundle(bundle: dict[str, Any]) -> None:
    try:
        if bundle.get("format") != BUNDLE_FORMAT:
            raise ValueError("foreign repair format")
        parent = bundle["parent"]
        rebuilt = prepare_repair_bundle(
            parent["proposal_request"],
            parent["proposal_result"],
            parent["challenge_request"],
            parent["challenge_result"],
        )
        if rebuilt != bundle:
            raise ValueError("repair scope or lineage changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("local repair bundle binding or reconstruction changed") from error


def _apply(bundle: dict[str, Any], reply: LocalRepairResponse) -> dict[str, Any]:
    request = bundle["request"]
    if reply.disposition == "abstain":
        return {"candidate": None, "edits": [], "disposition": "abstain"}
    original = request["frozen_original_proposal"]
    candidate = copy.deepcopy(original)
    by_id = {ground["component_id"]: ground for ground in candidate["grounds"]}
    edits: list[dict[str, Any]] = []
    for replacement in reply.ground_repairs:
        component_id = replacement.component_id
        if component_id not in request["allowed_ground_ids"]:
            raise ValueError("repair edits an unapproved component")
        current = by_id[component_id]
        change = replacement.model_dump(mode="json", exclude={"component_id"})
        if all(current[key] == value for key, value in change.items()):
            raise ValueError("ground replacement is a no-op")
        edits.append(
            {"component_id": component_id, "before": copy.deepcopy(current), "after": change}
        )
        current.update(change)
    if not set(reply.remove_conditions) <= set(request["removable_conditions"]):
        raise ValueError("repair removes a condition outside the exact approved scope")
    if reply.remove_conditions:
        old = candidate["interpretation"]["explicit_conditions"]
        updated = [condition for condition in old if condition not in reply.remove_conditions]
        candidate["interpretation"]["explicit_conditions"] = updated
        edits.append({"component_id": "target", "before": old, "after": updated})
    for replacement in reply.condition_repairs:
        old = replacement.original_condition
        new = replacement.replacement_condition
        if request["allowed_condition_replacements"].get(old) != new:
            raise ValueError("condition replacement differs from the exact source-qualified edit")
        current_conditions = candidate["interpretation"]["explicit_conditions"]
        candidate["interpretation"]["explicit_conditions"] = [
            new if value == old else value for value in current_conditions
        ]
        edits.append({"component_id": "target", "before": old, "after": new})
    if any(
        candidate["interpretation"][key] != value for key, value in request["target_lock"].items()
    ):
        raise ValueError("repaired candidate does not preserve the source-qualified literal target")
    candidate["rationale"] = reply.rationale
    unbound = copy.deepcopy(candidate)
    unbound["grounds"] = [
        {key: value for key, value in ground.items() if key != "component_id"}
        for ground in candidate["grounds"]
    ]
    unbound["uncertainties"] = [
        {key: value for key, value in row.items() if key != "uncertainty_id"}
        for row in candidate["uncertainties"]
    ]
    parsed = review.AnswerProposalV3.model_validate(unbound)
    review._validate_proposal_semantics(bundle["parent"]["proposal_request"], parsed)
    rebuilt = review._bound_semantic(parsed)
    if rebuilt != candidate:
        raise ValueError("candidate reconstruction changed component identity")
    return {"candidate": rebuilt, "edits": edits, "disposition": "repair"}


def validate_repair_candidate(bundle: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    verify_repair_bundle(bundle)
    base = {
        "request_sha256": bundle["request"]["request_sha256"],
        "repair_bundle_sha256": bundle["sha256"],
        "raw_sha256": legacy._bytes_digest(raw_bytes),
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "local repair response")
        reply = LocalRepairResponse.model_validate(value)
        payload = _apply(bundle, reply)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "repair_invalid",
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "wire_reply": reply.model_dump(mode="json"),
        **payload,
    }


def _verify_candidate(bundle: dict[str, Any], candidate: dict[str, Any]) -> None:
    verify_repair_bundle(bundle)
    if (
        candidate.get("request_sha256") != bundle["request"]["request_sha256"]
        or candidate.get("repair_bundle_sha256") != bundle["sha256"]
    ):
        raise ValueError("candidate belongs to a different local repair")
    if candidate.get("status") == "valid":
        reply = LocalRepairResponse.model_validate(candidate["wire_reply"])
        payload = _apply(bundle, reply)
        if any(candidate.get(key) != value for key, value in payload.items()):
            raise ValueError("candidate semantic payload changed")


def _candidate_parent(
    bundle: dict[str, Any], candidate: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    request = bundle["parent"]["proposal_request"]
    bound = {
        "status": "valid",
        "request_sha256": request["request_sha256"],
        "citation_catalog_sha256": request["citation_catalog_sha256"],
        "raw_sha256": candidate["raw_sha256"],
        "proposal": copy.deepcopy(candidate["candidate"]),
    }
    return request, bound


def prepare_validation_bundle(bundle: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    _verify_candidate(bundle, candidate)
    if candidate.get("status") != "valid" or candidate.get("candidate") is None:
        raise ValueError("independent validation requires a valid repaired candidate")
    proposal_request, bound = _candidate_parent(bundle, candidate)
    policy_contract = bundle["parent"]["challenge_request"]["policy_contract"]
    request = challenge.prepare_challenge(proposal_request, bound, policy_contract)
    return _sealed(
        {
            "format": VALIDATION_FORMAT,
            "repair_bundle_sha256": bundle["sha256"],
            "candidate_request_sha256": candidate["request_sha256"],
            "candidate_raw_sha256": candidate["raw_sha256"],
            "candidate_semantic_sha256": legacy.digest(candidate["candidate"]),
            "request": request,
            "maximum_calls": 1,
            "retries": 0,
        }
    )


def verify_validation_bundle(
    bundle: dict[str, Any], candidate: dict[str, Any], validation: dict[str, Any]
) -> None:
    if prepare_validation_bundle(bundle, candidate) != validation:
        raise ValueError("independent validation bundle lineage changed")


def validate_repair_review(
    bundle: dict[str, Any],
    candidate: dict[str, Any],
    validation: dict[str, Any],
    raw_bytes: bytes,
) -> dict[str, Any]:
    verify_validation_bundle(bundle, candidate, validation)
    return challenge.validate_challenge(validation["request"], raw_bytes)


def reduce_repair(
    bundle: dict[str, Any],
    candidate: dict[str, Any] | None = None,
    validation: dict[str, Any] | None = None,
    validation_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Never fall back to the uncorrected answer or release an unreviewed edit."""

    verify_repair_bundle(bundle)
    final_answer = "abstain"
    reason = "repair_missing"
    status = "operational"
    reviewed_decision = None
    final_proposal = None
    if candidate is not None:
        _verify_candidate(bundle, candidate)
        if candidate["status"] != "valid":
            reason = "repair_invalid"
        elif candidate["candidate"] is None:
            reason, status = "repair_abstained", "semantic"
        elif validation is None or validation_result is None:
            reason = "repair_validation_missing"
        else:
            verify_validation_bundle(bundle, candidate, validation)
            _, bound = _candidate_parent(bundle, candidate)
            reviewed_decision = challenge.reduce_answer(
                bound, validation_result, request=validation["request"]
            )
            if validation_result.get("status") != "valid":
                reason = "repair_validation_invalid"
            else:
                status = "semantic"
                remaining_defects = any(
                    issue["severity"] == "defect"
                    for issue in validation_result["challenge"]["issues"]
                )
                if reviewed_decision["empirical_answer"] in {"yes", "no"} and not remaining_defects:
                    final_answer = reviewed_decision["empirical_answer"]
                    final_proposal = copy.deepcopy(candidate["candidate"])
                    reason = "repaired_and_independently_validated"
                else:
                    reason = "repair_not_validated"
    return {
        "repair_bundle_sha256": bundle["sha256"],
        "original_proposal_answer": bundle["request"]["frozen_original_proposal"]["answer"],
        "original_review_answer": "abstain",
        "final_answer": final_answer,
        "final_proposal": final_proposal,
        "repaired": final_answer in {"yes", "no"},
        "primary_reason": reason,
        "result_status": status,
        "validation_decision": reviewed_decision,
        "maximum_additional_calls": 2,
        "maximum_repair_attempts": 1,
        "retries": 0,
        "initial_first_pass_preserved": True,
        "denominator_preserved": True,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
