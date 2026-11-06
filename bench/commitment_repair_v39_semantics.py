#!/usr/bin/env python3
"""Versioned v3.9 validator for proof-irrelevant numeric uncertainty.

A domainless numeric primitive may range over its complete mathematical sort,
even when executable rules reference it, only when consistent-extension and
answer-invariance checks succeed individually and jointly over all primitive
unknowns. Conjunctive observation linkage, owned ledgers and all nonprimitive
uncertainty gates retain v3.8 behavior.
Historical modules and their registered profiles are not modified.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace

from bench import commitment_repair_v34 as legacy
from bench import commitment_repair_v38_semantics as historical

v1, base, old, v31 = legacy.v1, legacy.base, legacy.old, legacy.v31
evaluation = legacy.evaluation
canonical, digest = legacy.canonical, legacy.digest

# Re-export the v3.4 authoring contract.  Only the internal validation policy is
# changed in this successor.
Fact = legacy.Fact
FactReference = legacy.FactReference
Observation = legacy.Observation
ReportedClaim = legacy.ReportedClaim
Domain = legacy.Domain
PrimitiveUncertainty = legacy.PrimitiveUncertainty
SourceRuleUncertainty = legacy.SourceRuleUncertainty
SourceScopeUncertainty = legacy.SourceScopeUncertainty
TargetUncertainty = legacy.TargetUncertainty
Uncertainty = legacy.Uncertainty
Add = legacy.Add
Replace = legacy.Replace
Remove = legacy.Remove
Operation = legacy.Operation
RuleReason = legacy.RuleReason
QueryReason = legacy.QueryReason
Reason = legacy.Reason
QueryBinding = legacy.QueryBinding
Patch = legacy.Patch
Retain = legacy.Retain
Initial = legacy.Initial
Suspend = legacy.Suspend
REPLY = legacy.REPLY
RuntimeUncertainty = legacy.RuntimeUncertainty

PROTOCOL = "ledger-authored-commitment-repair-v3.9-engine"
POLICY = "ledger-and-bound-measurement-release-v5"


@dataclass(frozen=True)
class ValidationPolicy:
    policy_id: str
    allow_unused_numeric_full_sort: bool
    allow_referenced_numeric_full_sort: bool
    require_joint_primitive_robustness: bool
    full_sort_domain_kind: str
    full_sort_qualification: str


VALIDATION_POLICY = ValidationPolicy(
    policy_id="referenced-numeric-full-sort-robustness-v1",
    allow_unused_numeric_full_sort=True,
    allow_referenced_numeric_full_sort=True,
    require_joint_primitive_robustness=True,
    full_sort_domain_kind="full_declared_sort",
    full_sort_qualification=(
        "Conservative complete mathematical sort used only for proof; no physical or "
        "source-supplied numeric domain is claimed."
    ),
)


def validation_policy_identity():
    return asdict(VALIDATION_POLICY)


def source_identity():
    identity = historical.source_identity()
    identity["files"]["bench/commitment_repair_v39_semantics.py"] = hashlib.sha256(
        Path(__file__).read_bytes()
    ).hexdigest()
    identity["validation_policy"] = validation_policy_identity()
    return identity


def _unique(values, label):
    legacy._unique(values, label)


def _quote_rules(candidate):
    return legacy._quote_rules(candidate)


def _legacy_target(target):
    return legacy._legacy_target(target)


def _query(target, bindings):
    return legacy._query(target, bindings)


def _fact_id(parent, observation):
    return legacy._fact_id(parent, observation)


def _ledger(patch, parent, certificate):
    return legacy._ledger(patch, parent, certificate)


def _observation_projection(public, facts):
    """Project only conjunctions for inherited atom membership, retaining owners.

    A conjunction proves each of its conjuncts with the same cited evidence. This
    is a validation view, not a replacement source ledger. Non-conjunctions stay
    indivisible; constant-only observations remain present for fail-closed checks.
    """
    projected, entries = [], []
    for index, fact in enumerate(facts):
        atoms = list(v1.atoms(fact["assertion"]).values())
        if not atoms:
            atoms = [v1.expression(fact["assertion"])]
        first = len(projected)
        projected.extend(dict(fact, assertion=atom) for atom in atoms)
        entries.append(
            dict(
                observation_index=index,
                observation_sha256=digest(fact),
                assertion_sha256=v1.fact_id(fact["assertion"]),
                evidence_sha256=digest(fact["evidence"]),
                projected_indices=list(range(first, len(projected))),
                atom_sha256=[v1.fact_id(atom) for atom in atoms],
            )
        )
    receipt = dict(
        format="conjunctive-observation-validation-projection-v1",
        validation_policy=validation_policy_identity(),
        public_sha256=digest(public),
        original_observations_sha256=digest(facts),
        projected_observations_sha256=digest(projected),
        quote_receipt_observation_path_basis="validation_projection",
        entries=entries,
        qualification=(
            "Conjunctive atoms inherit their original observation's exact evidence and "
            "interpretation for validation only; the complete original ledger is retained."
        ),
    )
    return projected, receipt


def _full_executable_refs(child):
    refs = set(v1.refs(child["premise"])) | set(v1.refs(child["query"]))
    for rule in child["rules"]:
        refs |= set(v1.refs(rule["assertion"]))
    return refs


def _uncertainty_receipts(
    public,
    child,
    reply,
    after,
    checked_readings,
    timeout_ms,
    robustness_check_budget,
    robustness_timeout_ms,
    *,
    validation_policy=VALIDATION_POLICY,
):
    """Full-sort numeric admission with shared-budget joint primitive proof."""

    resolved, quote_receipts = base.resolve_quotes(
        public, [uncertainty.model_dump(mode="json") for uncertainty in reply.uncertainties]
    )
    declarations = {item["symbol_id"]: item for item in child["declarations"]}
    rules = {item["rule_id"] for item in child["rules"]}
    readings = {reading.reading_id: reading for reading in reply.factual_readings}
    checked = {
        reading.reading_id: result
        for reading, result in zip(reply.factual_readings, checked_readings, strict=True)
    }
    budget = old._RobustnessBudget(robustness_check_budget, robustness_timeout_ms)
    executable_refs = _full_executable_refs(child)
    receipts, blocking = [], []
    primitive_domains, new_numeric_receipts = [], []
    for authored, uncertainty in zip(reply.uncertainties, resolved, strict=True):
        receipt = dict(
            uncertainty_id=authored.uncertainty_id,
            kind=authored.kind,
            public_sha256=digest(public),
            formula_sha256=digest(child),
            result="unassessed",
            reason="semantic source/target uncertainty remains blocking",
            affected_symbol_ids=list(authored.affected_symbol_ids),
            affected_rule_ids=list(authored.affected_rule_ids),
            factual_reading_sha256=[
                digest(readings[reading_id].model_dump(mode="json"))
                for reading_id in authored.factual_reading_ids
            ],
            factual_reading_checks=[
                {
                    "reading_id": reading_id,
                    "diagnostic": checked.get(reading_id, {}).get("diagnostic"),
                    "change_receipts": checked.get(reading_id, {}).get("change_receipts"),
                }
                for reading_id in authored.factual_reading_ids
            ],
            evidence=uncertainty["evidence"],
            robustness_budget=budget.receipt(),
            validation_policy=asdict(validation_policy),
        )
        if any(symbol not in declarations for symbol in authored.affected_symbol_ids):
            receipt.update(result="check_failed", reason="uncertainty names an unknown symbol")
        elif any(rule not in rules for rule in authored.affected_rule_ids):
            receipt.update(result="check_failed", reason="uncertainty names an unknown rule")
        elif authored.kind != "primitive_fact":
            pass
        elif any(declarations[symbol]["role"] != "fact" for symbol in authored.affected_symbol_ids):
            receipt.update(result="check_failed", reason="uncertainty names a non-fact symbol")
        elif set(authored.affected_symbol_ids) & v1.refs(child["premise"]):
            receipt.update(
                result="check_failed",
                reason="an uncertain primitive fact remains asserted in the candidate premise",
            )
        else:
            material_readings = [
                item
                for item in receipt["factual_reading_checks"]
                if not isinstance(item["diagnostic"], dict)
                or item["diagnostic"].get("answer") != after.get("answer")
                or item["diagnostic"].get("answer") not in {"yes", "no"}
            ]
            if material_readings:
                receipt.update(
                    result="material",
                    reason="a validated factual reading changes or opens the candidate answer",
                    material_factual_reading_ids=[item["reading_id"] for item in material_readings],
                )
                receipts.append(receipt)
                blocking.append(receipt)
                continue
            sorts = {declarations[symbol]["sort"] for symbol in authored.affected_symbol_ids}
            if authored.domain is None:
                if sorts == {"Bool"}:
                    domain = {"op": "bool", "bool_value": True}
                    domain_kind = "complete_boolean_domain"
                elif (
                    sorts
                    and sorts <= {"Int", "Real"}
                    and (
                        validation_policy.allow_referenced_numeric_full_sort
                        or (
                            validation_policy.allow_unused_numeric_full_sort
                            and not (set(authored.affected_symbol_ids) & executable_refs)
                        )
                    )
                ):
                    # References do not establish materiality: inactive policy
                    # relations may mention the fact without changing the answer.
                    # True denotes the complete mathematical product sort of the
                    # affected primitive facts. Declaration/base constraints are
                    # intentionally *not* folded into this term: the existing
                    # pointwise-extension check must detect bounded or inconsistent
                    # declarations as holes rather than silently narrowing the proof.
                    domain = {"op": "bool", "bool_value": True}
                    domain_kind = validation_policy.full_sort_domain_kind
                    receipt["proof_domain_qualification"] = (
                        validation_policy.full_sort_qualification
                    )
                    if set(authored.affected_symbol_ids) & executable_refs:
                        new_numeric_receipts.append(receipt)
                else:
                    receipt.update(
                        result="unassessed",
                        reason="numeric primitive uncertainty needs a complete encoded domain",
                    )
                    receipts.append(receipt)
                    blocking.append(receipt)
                    continue
            else:
                domain = v1.expression(authored.domain.model_dump(mode="json"))
                domain_refs = v1.refs(domain)
                if not domain_refs or not domain_refs <= set(authored.affected_symbol_ids):
                    receipt.update(
                        result="check_failed",
                        reason="encoded domain must constrain only and at least one affected fact",
                    )
                    receipts.append(receipt)
                    blocking.append(receipt)
                    continue
                domain_kind = "source_cited_encoded_domain"
            receipt.update(domain_kind=domain_kind, domain_sha256=digest(domain))
            primitive_domains.append((authored, domain))
            if after.get("answer") not in {"yes", "no"}:
                receipt.update(result="unassessed", reason="candidate itself is not decisive")
            else:
                outcome, reason, checks = old._robustness_check(
                    child, authored, after, domain, budget, timeout_ms
                )
                receipt.update(result=outcome, reason=reason, robustness_checks=checks)
        receipt["robustness_budget"] = budget.receipt()
        receipts.append(receipt)
        if receipt["result"] != "irrelevant_within_encoding":
            blocking.append(receipt)
    if (
        new_numeric_receipts
        and not blocking
        and not validation_policy.require_joint_primitive_robustness
    ):
        for receipt in new_numeric_receipts:
            receipt.update(
                individual_robustness_result=receipt["result"],
                individual_robustness_reason=receipt["reason"],
                result="check_failed",
                reason="referenced numeric full-sort admission requires joint primitive robustness",
            )
            blocking.append(receipt)
    if new_numeric_receipts and not blocking:
        # Separate forall-X/exists-Y checks can each pass while correlations
        # exclude some joint X,Y valuations. Freeze every primitive unknown in
        # one shared check, including Boolean and source-domain groups, instead
        # of existentially filling one unknown to conceal another's domain hole.
        joint_groups = sorted(primitive_domains, key=lambda item: item[0].uncertainty_id)
        joint_symbols = sorted(
            {symbol for authored, _ in joint_groups for symbol in authored.affected_symbol_ids}
        )
        joint_domain = v1.expression({"op": "and", "args": [domain for _, domain in joint_groups]})
        outcome, reason, checks = old._robustness_check(
            child,
            SimpleNamespace(affected_symbol_ids=tuple(joint_symbols)),
            after,
            joint_domain,
            budget,
            timeout_ms,
        )
        joint_receipt = dict(
            format="joint-primitive-uncertainty-robustness-v1",
            public_sha256=digest(public),
            formula_sha256=digest(child),
            uncertainty_ids=[authored.uncertainty_id for authored, _ in joint_groups],
            affected_symbol_ids=joint_symbols,
            domain=joint_domain,
            domain_sha256=digest(joint_domain),
            result=outcome,
            reason=reason,
            robustness_checks=checks,
            robustness_budget=budget.receipt(),
            validation_policy=asdict(validation_policy),
            qualification=(
                "Joint proof over all primitive unknowns and the conjunction of their "
                "validated domains; no unknown is existentially filled to hide correlations."
            ),
        )
        for receipt in receipts:
            if receipt["kind"] == "primitive_fact":
                receipt["joint_primitive_robustness"] = joint_receipt
                receipt["robustness_budget"] = budget.receipt()
        if outcome != "irrelevant_within_encoding":
            for receipt in new_numeric_receipts:
                receipt.update(
                    individual_robustness_result=receipt["result"],
                    individual_robustness_reason=receipt["reason"],
                    result="check_failed",
                    reason="joint primitive robustness failed: " + reason,
                )
                blocking.append(receipt)
    return receipts, quote_receipts, blocking


def _uncertainties(public, patch, child, result, timeout_ms):
    _unique((u.uncertainty_id for u in patch.uncertainties), "uncertainty")
    runtime = []
    primitive_symbols = []
    for u in patch.uncertainties:
        if isinstance(u, PrimitiveUncertainty):
            _unique(u.affected_symbol_ids, "uncertainty symbol")
            primitive_symbols.extend(u.affected_symbol_ids)
            evidence = (
                *u.context,
                *u.policy_context,
                *(u.domain.policy_evidence if u.domain else ()),
            )
            runtime.append(
                RuntimeUncertainty(
                    u.uncertainty_id,
                    u.kind,
                    u.issue,
                    u.affected_symbol_ids,
                    (),
                    u.domain.expression if u.domain else None,
                    evidence,
                )
            )
        else:
            runtime.append(
                RuntimeUncertainty(
                    u.uncertainty_id,
                    u.kind,
                    u.issue,
                    (),
                    getattr(u, "affected_rule_ids", ()),
                    None,
                    u.evidence,
                )
            )
    _unique(primitive_symbols, "primitive uncertainty symbol")
    reply = SimpleNamespace(uncertainties=runtime, factual_readings=())
    receipts, quotes, blocking = _uncertainty_receipts(
        public,
        child,
        reply,
        result["after"],
        [],
        timeout_ms,
        64,
        timeout_ms,
        validation_policy=VALIDATION_POLICY,
    )
    for receipt in receipts:
        u = next(x for x in patch.uncertainties if x.uncertainty_id == receipt["uncertainty_id"])
        if isinstance(u, PrimitiveUncertainty):
            receipt["missingness"] = u.missingness
            receipt["dependent_rule_ids"] = [
                r["rule_id"]
                for r in child["rules"]
                if v1.refs(r["assertion"]) & set(u.affected_symbol_ids)
            ]
            receipt["evidence_role"] = "context/domain justification; not an observation"
    return receipts, quotes, blocking


def _validate_patch(public, parent, patch, target, certificate, timeout_ms):
    facts = _ledger(patch, parent, certificate)
    projected, projection_receipt = _observation_projection(public, facts)
    base.resolve_quotes(public, [c.model_dump(mode="json") for c in patch.reported_claims])
    rules = patch.rules
    if rules is None:
        if not certificate:
            raise ValueError("uncertified parent rules must be supplied with policy evidence")
        rules = tuple(v31.Rule.model_validate(r) for r in _quote_rules(parent))
    operations = []
    for o in patch.declaration_operations:
        sid = o.symbol_id if isinstance(o, Remove) else o.declaration.symbol_id
        operations.append(
            dict(
                operation=o.operation,
                symbol_id=sid,
                declaration=None
                if isinstance(o, Remove)
                else o.declaration.model_dump(mode="json"),
                reason=o.reason,
                evidence=[q.model_dump(mode="json") for q in o.evidence],
                acknowledgements=[]
                if o.operation == "add"
                else [dict(component="symbol", component_id=sid)],
            )
        )
    legacy_reply = dict(
        action=patch.intent,
        defect_kind=patch.defect_kind,
        reason=patch.reason,
        evidence=[q.model_dump(mode="json") for q in patch.evidence],
        formula=dict(
            declaration_operations=operations,
            rules=[r.model_dump(mode="json") for r in rules],
            premise=dict(op="and", args=[f["assertion"] for f in facts]),
            query=_query(target, patch.queries),
            outputs=list(patch.outputs),
            interpretation=patch.interpretation,
        ),
        observations=projected,
        target=_legacy_target(target),
        rationales=[
            dict(
                acknowledgements=[dict(component=r.component, component_id=r.component_id)],
                reason=r.reason,
                evidence=[q.model_dump(mode="json") for q in r.evidence],
            )
            for r in patch.reasons
        ],
        withdrawals=[w.model_dump(mode="json") for w in patch.withdrawals],
        uncertainties=[],
    )
    result = old.assess(public, parent, legacy_reply, timeout_ms=timeout_ms)
    result["observation_projection_receipt"] = projection_receipt
    if result.get("errors") or not result.get("applied"):
        result["validation_stage"] = "ledger_source_delta_target"
        return result
    result["validation_stage"] = "uncertainty"
    receipts, quotes, blocking = _uncertainties(
        public, patch, result["candidate"], result, timeout_ms
    )
    result["uncertainty_receipts"] = receipts
    result["quote_receipts"].extend(quotes)
    result["validation_policy"] = validation_policy_identity()
    if blocking:
        result.update(
            applied=False,
            newly_validated=False,
            answer="abstain",
            answer_origin="withheld",
            disposition="NEEDS_SEMANTIC_REVIEW",
        )
    else:
        result["validation_stage"] = "complete"
    result["reported_claims"] = [c.model_dump(mode="json") for c in patch.reported_claims]
    result["observations"] = facts
    return result


def _certificate(public, parent, patch, sealed_target, result, timeout_ms):
    if result.get("answer") not in {"yes", "no"} or not result.get("applied"):
        return None
    recipe = patch.model_dump(mode="json")
    recipe.update(
        intent="retain",
        defect_kind="none",
        evidence=[],
        reasons=[],
        withdrawals=[],
        declaration_operations=[],
        rules=_quote_rules(result["candidate"]),
        observations=[dict(origin="external_fact", **f) for f in result["observations"]],
    )
    body = dict(
        format=POLICY,
        public_sha256=digest(public),
        target_sha256=sealed_target["sha256"],
        source_identity=source_identity(),
        validation_policy=validation_policy_identity(),
        formula=result["candidate"],
        formula_sha256=digest(result["candidate"]),
        observations=result["observations"],
        observation_projection_receipt=result["observation_projection_receipt"],
        answer=result["answer"],
        recipe=recipe,
        timeout_ms=timeout_ms,
        qualification=(
            "Replays structural/source-quote/ledger/target/solver checks under the exact "
            "versioned validation policy; semantic interpretation is not certified truth."
        ),
    )
    return dict(body=body, sha256=digest(body))


def verify_certificate(public, parent, sealed_target, certificate, *, revoked=()):
    body = certificate["body"]
    if certificate["sha256"] in revoked:
        raise ValueError("parent release certificate is suspended")
    if certificate["sha256"] != digest(body) or body["format"] != POLICY:
        raise ValueError("release certificate binding changed")
    if body.get("validation_policy") != validation_policy_identity():
        raise ValueError("release certificate validation policy changed")
    if (
        body["source_identity"] != source_identity()
        or body["public_sha256"] != digest(public)
        or body["target_sha256"] != sealed_target["sha256"]
    ):
        raise ValueError("stale release certificate context/source")
    if body["formula"] != parent or body["formula_sha256"] != digest(parent):
        raise ValueError("release certificate is for another parent")
    target = evaluation.verify_target(public, sealed_target)
    patch = Patch.model_validate(body["recipe"])
    replay = _validate_patch(public, parent, patch, target, None, body["timeout_ms"])
    if (
        not replay.get("applied")
        or replay.get("answer") != body["answer"]
        or replay.get("answer") not in {"yes", "no"}
        or replay.get("candidate") != parent
        or replay.get("observations") != body["observations"]
        or replay.get("observation_projection_receipt")
        != body.get("observation_projection_receipt")
        or replay.get("validation_policy") != body["validation_policy"]
    ):
        raise ValueError("release certificate replay failed")
    return replay


_semantic_objection = legacy._semantic_objection


def _preserve_release(result, certificate):
    receipt = result.get("observation_projection_receipt")
    if receipt is not None:
        result["attempted_observation_projection_receipt"] = receipt
    legacy._preserve_release(result, certificate)
    result["observations"] = certificate["body"]["observations"]
    result["observation_projection_receipt"] = certificate["body"]["observation_projection_receipt"]
    return result


repair_agenda = legacy.repair_agenda
PROMPT = legacy.PROMPT


def assess(
    public_raw, parent_raw, raw, *, sealed_target, certificate=None, revoked=(), timeout_ms=2000
):
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise ValueError("invalid formula/robustness timeout")
    public = v1.RepairInput.model_validate(public_raw).model_dump(mode="json")
    parent = v1._formula(parent_raw)
    result = dict(
        protocol=PROTOCOL,
        public_sha256=digest(public),
        target_sha256=sealed_target.get("sha256"),
        parent=parent,
        parent_sha256=digest(parent),
        parent_preserved=True,
        before=base._diagnose(parent, timeout_ms),
        answer="abstain",
        answer_origin="withheld",
        applied=False,
        newly_validated=False,
        disposition="REJECTED_PARENT_PRESERVED",
        errors=[],
        validation_stage="structure",
        validation_policy=validation_policy_identity(),
    )
    verified_parent = False
    objection = False
    try:
        target = evaluation.verify_target(public, sealed_target)
        if certificate:
            verify_certificate(public, parent, sealed_target, certificate, revoked=revoked)
            verified_parent = True
        objection = _semantic_objection(public, raw)
        reply = REPLY.validate_python(raw)
        if isinstance(reply, Suspend):
            base.resolve_quotes(public, reply.model_dump(mode="json"))
            result.update(
                disposition="SUSPENDED_FOR_REVIEW",
                validation_stage="semantic_objection",
                objection=reply.model_dump(mode="json"),
                revoked_certificate_sha256=certificate["sha256"] if certificate else None,
            )
            return result
        if isinstance(reply, Retain):
            if not certificate or reply.certificate_sha256 != certificate["sha256"]:
                raise ValueError("retain requires the exact replayable parent release certificate")
            result.update(
                answer=certificate["body"]["answer"],
                answer_origin="parent_preserved",
                disposition="RETAINED_VALIDATED_PARENT",
                validation_stage="complete",
                certificate=certificate,
                candidate=parent,
                observations=certificate["body"]["observations"],
                observation_projection_receipt=certificate["body"][
                    "observation_projection_receipt"
                ],
            )
            return result
        assessed = _validate_patch(public, parent, reply, target, certificate, timeout_ms)
        result.update(assessed, protocol=PROTOCOL, validation_policy=validation_policy_identity())
        if verified_parent and objection:
            result["revoked_certificate_sha256"] = certificate["sha256"]
        if not result.get("applied") and verified_parent and not objection:
            return _preserve_release(result, certificate)
        cert = _certificate(public, parent, reply, sealed_target, result, timeout_ms)
        if cert:
            if cert["sha256"] in revoked or cert["sha256"] == result.get(
                "revoked_certificate_sha256"
            ):
                result.pop("certificate", None)
                result.update(
                    answer="abstain",
                    answer_origin="withheld",
                    applied=False,
                    newly_validated=False,
                    disposition="SUSPENDED_REVOKED_RELEASE",
                    validation_stage="revoked_release",
                    revoked_certificate_sha256=(
                        result.get("revoked_certificate_sha256") or cert["sha256"]
                    ),
                    withheld_certificate_sha256=cert["sha256"],
                    errors=[
                        *result.get("errors", []),
                        "successor certificate is explicitly revoked",
                    ],
                )
                return result
            verify_certificate(public, result["candidate"], sealed_target, cert)
            result["certificate"] = cert
        return result
    except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        result.update(
            answer="abstain",
            answer_origin="withheld",
            applied=False,
            newly_validated=False,
            disposition="REJECTED_PARENT_PRESERVED",
            errors=[str(error)],
        )
        if verified_parent and not objection:
            return _preserve_release(result, certificate)
        if verified_parent and objection:
            result["revoked_certificate_sha256"] = certificate["sha256"]
        return result


def assess_initial(public_raw, raw, *, sealed_target, timeout_ms=2000):
    public = v1.RepairInput.model_validate(public_raw).model_dump(mode="json")
    try:
        initial = Initial.model_validate(raw)
        _unique((d.symbol_id for d in initial.declarations), "declaration")
        target = evaluation.verify_target(public, sealed_target)
        ledger = [
            dict(
                assertion=f.assertion.model_dump(mode="json"),
                evidence=[q.model_dump(mode="json") for q in f.evidence],
                interpretation=f.interpretation,
            )
            for f in initial.observations
        ]
        authored = dict(
            declarations=[d.model_dump(mode="json") for d in initial.declarations],
            rules=[r.model_dump(mode="json") for r in initial.rules],
            premise=dict(op="and", args=[f["assertion"] for f in ledger]),
            query=_query(target, initial.queries),
            outputs=list(initial.outputs),
            interpretation=initial.interpretation,
            premise_evidence=[],
            question_evidence=_legacy_target(target)["question_evidence"],
            uncertainties=[],
        )
        candidate = old._executable_formula(public, authored)
        patch = dict(
            action="patch",
            intent="retain",
            defect_kind="none",
            reason="Validate the initial ledger-authored encoding.",
            rules=authored["rules"],
            observations=[f.model_dump(mode="json") for f in initial.observations],
            reported_claims=[c.model_dump(mode="json") for c in initial.reported_claims],
            queries=[q.model_dump(mode="json") for q in initial.queries],
            outputs=list(initial.outputs),
            interpretation=initial.interpretation,
            uncertainties=[u.model_dump(mode="json") for u in initial.uncertainties],
        )
        result = assess(
            public, candidate, patch, sealed_target=sealed_target, timeout_ms=timeout_ms
        )
        result.update(kind="initial", parent_preserved=False)
        return result
    except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        return dict(
            protocol=PROTOCOL,
            kind="initial",
            applied=False,
            newly_validated=False,
            answer="abstain",
            disposition="INITIAL_REJECTED",
            validation_stage="structure_or_encoding",
            errors=[str(error)],
            validation_policy=validation_policy_identity(),
        )
