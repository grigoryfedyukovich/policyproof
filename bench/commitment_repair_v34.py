#!/usr/bin/env python3
"""Ledger-authored repair with a frozen target and replayable release receipts.

Reuses historical semantic checks without modifying imported modules. Semantic
source interpretation remains a fallible hypothesis; receipts certify checks,
not English truth. No evaluator access, automatic model calls or old migration.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend"), str(ROOT / "bench")]

from pydantic import Field, TypeAdapter  # noqa: E402

from bench import commitment_repair_v32 as old  # noqa: E402
from bench import repair_evaluation_v2 as evaluation  # noqa: E402

v1, base, v31 = old.v1, old.base, old.v31
canonical, digest = old.canonical, old.digest
PROTOCOL = "ledger-authored-commitment-repair-v3.4"
POLICY = "ledger-and-bound-measurement-release-v2"


class Fact(v1.Record):
    origin: Literal["external_fact"]
    assertion: v1.Expr
    evidence: tuple[v31.ObservationQuote, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class FactReference(v1.Record):
    origin: Literal["validated_parent_fact"]
    fact_id: str = Field(pattern=r"^[a-f0-9]{64}$")


Observation = Annotated[Fact | FactReference, Field(discriminator="origin")]


class ReportedClaim(v1.Record):
    origin: Literal["reported_belief", "policy_conclusion"]
    evidence: tuple[v31.ObservationQuote, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class Domain(v1.Record):
    expression: v1.Expr
    policy_evidence: tuple[v31.PolicyQuote, ...] = Field(min_length=1)
    justification: str = Field(min_length=1)


class PrimitiveUncertainty(v1.Record):
    kind: Literal["primitive_fact"]
    uncertainty_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    issue: str = Field(min_length=1)
    affected_symbol_ids: tuple[str, ...] = Field(min_length=1)
    missingness: Literal["not_supplied", "conflicting_reports"]
    context: tuple[v31.ObservationQuote, ...] = ()
    policy_context: tuple[v31.PolicyQuote, ...] = ()
    domain: Domain | None = None


class SourceRuleUncertainty(v1.Record):
    kind: Literal["source_rule"]
    uncertainty_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    issue: str = Field(min_length=1)
    affected_rule_ids: tuple[str, ...] = Field(min_length=1)
    evidence: tuple[v31.PolicyQuote, ...] = Field(min_length=1)


class SourceScopeUncertainty(v1.Record):
    kind: Literal["source_scope"]
    uncertainty_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    issue: str = Field(min_length=1)
    evidence: tuple[v31.PolicyQuote, ...] = Field(min_length=1)


class TargetUncertainty(v1.Record):
    kind: Literal["target_meaning"]
    uncertainty_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    issue: str = Field(min_length=1)
    evidence: tuple[v31.QuestionQuote, ...] = Field(min_length=1)


Uncertainty = Annotated[
    PrimitiveUncertainty | SourceRuleUncertainty | SourceScopeUncertainty | TargetUncertainty,
    Field(discriminator="kind"),
]


class Add(v1.Record):
    operation: Literal["add"]
    declaration: old.FormulaSymbol
    reason: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = Field(min_length=1)


class Replace(Add):
    operation: Literal["replace"]


class Remove(v1.Record):
    operation: Literal["remove"]
    symbol_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    reason: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = Field(min_length=1)


Operation = Annotated[Add | Replace | Remove, Field(discriminator="operation")]


class RuleReason(v1.Record):
    component: Literal["rule"]
    component_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence: tuple[v31.PolicyQuote, ...] = Field(min_length=1)


class QueryReason(v1.Record):
    component: Literal["query"]
    component_id: Literal["query"]
    reason: str = Field(min_length=1)
    evidence: tuple[v31.QuestionQuote, ...] = Field(min_length=1)


Reason = Annotated[RuleReason | QueryReason, Field(discriminator="component")]


class QueryBinding(v1.Record):
    part_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    affirmative_query: v1.Expr


class Patch(v1.Record):
    action: Literal["patch"]
    intent: Literal["retain", "correct", "withdraw"]
    defect_kind: Literal[
        "none", "query_meaning", "source_semantics", "source_scope", "observation_support"
    ]
    reason: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = ()
    declaration_operations: tuple[Operation, ...] = ()
    rules: tuple[v31.Rule, ...] | None = None
    observations: tuple[Observation, ...]
    reported_claims: tuple[ReportedClaim, ...] = ()
    queries: tuple[QueryBinding, ...] = Field(min_length=1)
    outputs: tuple[str, ...] = ()
    interpretation: str = Field(min_length=1)
    reasons: tuple[Reason, ...] = ()
    withdrawals: tuple[old.Withdrawal, ...] = ()
    uncertainties: tuple[Uncertainty, ...] = ()


class Retain(v1.Record):
    action: Literal["retain"]
    certificate_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Initial(v1.Record):
    action: Literal["initial"]
    declarations: tuple[old.FormulaSymbol, ...] = Field(min_length=1)
    rules: tuple[v31.Rule, ...]
    observations: tuple[Fact, ...]
    reported_claims: tuple[ReportedClaim, ...] = ()
    queries: tuple[QueryBinding, ...] = Field(min_length=1)
    outputs: tuple[str, ...] = ()
    interpretation: str = Field(min_length=1)
    uncertainties: tuple[Uncertainty, ...] = ()


class Suspend(v1.Record):
    action: Literal["suspend"]
    reason: str = Field(min_length=1)
    defect_kind: Literal["query_meaning", "source_semantics", "source_scope", "observation_support"]
    evidence: tuple[base.Quote, ...] = Field(min_length=1)


REPLY = TypeAdapter(Annotated[Patch | Retain | Suspend, Field(discriminator="action")])


def source_identity():
    identity = old.source_identity()
    for name in ("commitment_repair_v34.py", "repair_evaluation_v2.py"):
        identity["files"]["bench/" + name] = hashlib.sha256(
            Path(__file__).with_name(name).read_bytes()
        ).hexdigest()
    return identity


def _unique(values, label):
    old._unique(list(values), label)


def _quote_rules(candidate):
    return [
        dict(
            rule_id=r["rule_id"],
            assertion=r["assertion"],
            evidence=[dict(source="policy_text", quote=q["quote"]) for q in r["evidence"]],
        )
        for r in candidate["rules"]
    ]


def _legacy_target(target):
    return dict(
        meaning=target.meaning,
        actor=target.actor_description,
        # The legacy checker has no outcome modality; it treats the formula as
        # a fact. The full v3.4 target, including approved_outcome, stays bound
        # in the request/certificate and is never rewritten to available_route.
        mode=(
            "fact"
            if target.identity.parts[0].mode == "approved_outcome"
            else target.identity.parts[0].mode
        ),
        scope=target.scope_description,
        alignment="exact",
        alternatives=[],
        question_evidence=[p.action.model_dump(mode="json") for p in target.identity.parts],
    )


def _query(target, bindings):
    _unique((q.part_id for q in bindings), "query part")
    by_id = {q.part_id: q.affirmative_query.model_dump(mode="json") for q in bindings}
    if set(by_id) != {p.part_id for p in target.identity.parts}:
        raise ValueError("bindings must cover every frozen target part exactly once")
    terms = [
        by_id[p.part_id] if p.polarity == "positive" else dict(op="not", arg=by_id[p.part_id])
        for p in target.identity.parts
    ]
    return (
        terms[0]
        if target.identity.composition == "single"
        else dict(op="and" if target.identity.composition == "all" else "or", args=terms)
    )


def _fact_id(parent, observation):
    return digest(dict(parent_sha256=digest(parent), observation=observation))


def _ledger(patch, parent, certificate):
    available = {}
    if certificate:
        available = {_fact_id(parent, f): f for f in certificate["body"]["observations"]}
    facts = []
    for item in patch.observations:
        if isinstance(item, FactReference):
            if item.fact_id not in available:
                raise ValueError("unknown or foreign validated fact ID")
            facts.append(available[item.fact_id])
        else:
            facts.append(
                dict(
                    assertion=item.assertion.model_dump(mode="json"),
                    evidence=[q.model_dump(mode="json") for q in item.evidence],
                    interpretation=item.interpretation,
                )
            )
    _unique((v1.fact_id(f["assertion"]) for f in facts), "observation")
    return facts


@dataclass
class RuntimeUncertainty:
    """Adapter after the v3.4 typed/context checks; never an authored old reply."""

    uncertainty_id: str
    kind: str
    issue: str
    affected_symbol_ids: tuple
    affected_rule_ids: tuple
    domain: object
    evidence: tuple
    factual_reading_ids: tuple = ()

    def model_dump(self, **_kwargs):
        return dict(
            uncertainty_id=self.uncertainty_id,
            kind=self.kind,
            issue=self.issue,
            affected_symbol_ids=list(self.affected_symbol_ids),
            affected_rule_ids=list(self.affected_rule_ids),
            domain=self.domain.model_dump(mode="json") if self.domain else None,
            evidence=[q.model_dump(mode="json") for q in self.evidence],
            factual_reading_ids=[],
        )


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
            # An omission has no quote proving its absence. Empty contextual
            # evidence is allowed; it never creates an asserted observation.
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
    receipts, quotes, blocking = old._uncertainty_receipts(
        public, child, reply, result["after"], [], timeout_ms, 64, timeout_ms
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
    legacy = dict(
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
        observations=facts,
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
    result = old.assess(public, parent, legacy, timeout_ms=timeout_ms)
    if result.get("errors") or not result.get("applied"):
        result["validation_stage"] = "ledger_source_delta_target"
        return result
    result["validation_stage"] = "uncertainty"
    receipts, quotes, blocking = _uncertainties(
        public, patch, result["candidate"], result, timeout_ms
    )
    result["uncertainty_receipts"] = receipts
    result["quote_receipts"].extend(quotes)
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
    # Flatten inheritance. Replaying this recipe requires no chain of prior
    # receipts and reproduces the complete ledger and exact candidate.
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
        formula=result["candidate"],
        formula_sha256=digest(result["candidate"]),
        observations=result["observations"],
        answer=result["answer"],
        recipe=recipe,
        timeout_ms=timeout_ms,
        qualification="Replays structural/source-quote/ledger/target/solver checks; semantic interpretation is not certified truth.",
    )
    return dict(body=body, sha256=digest(body))


def verify_certificate(public, parent, sealed_target, certificate, *, revoked=()):
    body = certificate["body"]
    if certificate["sha256"] in revoked:
        raise ValueError("parent release certificate is suspended")
    if certificate["sha256"] != digest(body) or body["format"] != POLICY:
        raise ValueError("release certificate binding changed")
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
    ):
        raise ValueError("release certificate replay failed")
    return replay


def _semantic_objection(public, raw):
    """A cited objection suspends publication for review; it is not proven true."""
    if not isinstance(raw, dict):
        return False
    evidence = raw.get("evidence", [])
    if raw.get("defect_kind") not in {None, "none"} and evidence:
        base.resolve_quotes(public, evidence)
        return True
    for uncertainty in raw.get("uncertainties", []):
        if (
            isinstance(uncertainty, dict)
            and uncertainty.get("kind") in {"source_rule", "source_scope", "target_meaning"}
            and uncertainty.get("evidence")
        ):
            base.resolve_quotes(public, uncertainty["evidence"])
            return True
    return False


def _preserve_release(result, certificate):
    result.update(
        answer=certificate["body"]["answer"],
        answer_origin="parent_preserved",
        newly_validated=False,
        applied=False,
        disposition="REJECTED_CHILD_VALIDATED_PARENT",
        certificate=certificate,
        candidate=certificate["body"]["formula"],
    )
    return result


def repair_agenda(result):
    """Public clues for one bounded owner-specific repair, without labels.

    Witness differences are encoded possibilities, not observations to assert.
    """
    stage = result.get("validation_stage", "unknown")
    blocking = [
        u
        for u in result.get("uncertainty_receipts", [])
        if u["result"] != "irrelevant_within_encoding"
    ]
    if result.get("errors"):
        owner = "authoring_contract" if stage == "structure" else "evidence_or_semantic_delta"
    elif blocking:
        kinds = {u["kind"] for u in blocking}
        owner = (
            "target"
            if "target_meaning" in kinds
            else "source"
            if kinds & {"source_rule", "source_scope"}
            else "factual_uncertainty"
        )
    elif result.get("answer") in {"yes", "no"}:
        owner = "retention_or_independent_semantic_audit"
    else:
        owner = "grounding_or_source_route"
    formula = result.get("candidate", result.get("parent"))
    diagnostic = result.get("after", result.get("before", {}))
    live, unobserved, differing = [], [], []
    if formula:
        component = v1.local_slice(formula)
        connected = v1.refs(component["query"]) | set().union(
            *(v1.refs(r["assertion"]) for r in component["rules"])
        )
        live = sorted(
            d["symbol_id"]
            for d in formula["declarations"]
            if d["role"] == "fact"
            and d["symbol_id"] in connected
            and d["symbol_id"] not in formula["outputs"]
        )
        unobserved = sorted(set(live) - v1.refs(formula["premise"]))
        yes, no = diagnostic.get("yes", {}), diagnostic.get("no", {})
        if yes.get("status") == no.get("status") == "sat":
            differing = [
                sid
                for sid in unobserved
                if sid in yes.get("model", {})
                and sid in no.get("model", {})
                and yes["model"][sid] != no["model"][sid]
            ]
    return dict(
        owner=owner,
        validation_stage=stage,
        live_input_ids=live,
        unobserved_live_input_ids=unobserved,
        witness_differing_input_ids=differing,
        blocking_uncertainties=blocking,
        qualification="Witness choices are not observations, source sufficiency proofs or necessarily minimal missing-fact sets.",
    )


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
            )
            return result
        assessed = _validate_patch(public, parent, reply, target, certificate, timeout_ms)
        result.update(assessed, protocol=PROTOCOL)
        if verified_parent and objection:
            result["revoked_certificate_sha256"] = certificate["sha256"]
        if not result.get("applied") and verified_parent and not objection:
            return _preserve_release(result, certificate)
        cert = _certificate(public, parent, reply, sealed_target, result, timeout_ms)
        if cert:
            # Do not issue a receipt that the exact-retain path cannot replay.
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


PROMPT = """Return one schema-root reply once. Use only the supplied historical
public policy, question, scenario and frozen target. No evaluator, outside
knowledge, other agents or feedback retries. Retain requires the supplied release
certificate; a bare parent formula is provisional. For patch, supply the complete
cited observations ledger: the operator constructs the premise. Include every
frozen target part with its affirmative query; operator applies polarity and
composition. Reported beliefs and asserted policy conclusions belong only in
reported_claims, never as external facts. Missing facts remain free. Policy
context explains relevance but does not prove a fact. Use the supplied symbol_roles
inventory: primitive uncertainties may name only fact symbols, never derived or
decision symbols. Declare an actually observed decision as a separately cited
external event only when the scenario supplies it; do not assert an approval
because an application route exists. Keep missing numeric domains unresolved.
Distinguish uncertainty in a rule's meaning from unknown individual circumstances.
For an explicit universal rule comparison, a source-established rule difference
can be decisive irrespective of individual use; ambiguous or nonexclusive source
wording still needs review. Do not assume that an example establishes exclusivity.
Unchanged declarations
are retained byte-for-byte; omit rules only with a validated parent certificate.
Genuine edits require cited semantic
reasons, exact withdrawals, and affected rule/query reasons. Express genuine
uncertainties, including not_supplied facts. Use exact unique quotes. A contact
route is not approval; need not is not may not; decide all parts of the question.
"""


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
        )


def prepare(
    public_path,
    parent_path,
    target_path,
    out,
    *,
    certificate_path=None,
    revoked=(),
    timeout_ms=2000,
    requested_model="unassigned",
    development=False,
):
    out = v1._safe(Path(out))
    if out.exists():
        raise ValueError("prepare needs a new job directory")
    if not development:
        raise ValueError("v3.4 is development-only until its prospective gate passes")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise ValueError("invalid timeout")
    public = v1.RepairInput.model_validate(v1._decode(Path(public_path).read_bytes())).model_dump(
        mode="json"
    )
    parent = v1._formula(v1._decode(Path(parent_path).read_bytes())) if parent_path else None
    target = v1._decode(Path(target_path).read_bytes())
    evaluation.verify_target(public, target)
    certificate = v1._decode(Path(certificate_path).read_bytes()) if certificate_path else None
    if certificate:
        if parent is None:
            raise ValueError("initial job cannot inherit a certificate")
        verify_certificate(public, parent, target, certificate, revoked=revoked)
    schema = REPLY.json_schema() if parent else Initial.model_json_schema()
    base.check_schema(schema)
    request = dict(
        protocol=PROTOCOL,
        kind="repair" if parent else "initial",
        prompt=PROMPT,
        schema=schema,
        payload=dict(
            public=public,
            parent=parent,
            sealed_target=target,
            certificate=certificate,
            revoked=list(revoked),
            diagnostics=base._diagnose(parent, timeout_ms) if parent else None,
            validated_facts=[
                dict(fact_id=_fact_id(parent, f), observation=f)
                for f in certificate["body"]["observations"]
            ]
            if certificate
            else [],
            prior_fact_inventory=old._inventory(parent)["prior_facts"] if parent else [],
            symbol_roles={
                role: [d["symbol_id"] for d in parent["declarations"] if d["role"] == role]
                for role in ("fact", "derived", "decision")
            }
            if parent
            else {},
            authoring_guidance={
                "primitive_uncertainty": "Only fact-role symbols; decisions/derived symbols are not primitive unknowns.",
                "source_uncertainty": "Meaning/existence/applicability of a source rule remains blocking; never suppress it merely to release an answer.",
                "scope_relevance": "Separate an individual's unknown circumstances from the rule comparison itself; examples do not prove exclusive scope.",
                "target_modes": "available_route asks what action can be taken; eligibility asks whether stated criteria hold; approved_outcome asks whether approval/outcome actually occurs.",
                "fact_origins": "Reported beliefs and policy conclusions are not executable circumstances. Origin tags require source review; tags do not prove their own correctness.",
            },
        ),
    )
    request["request_sha256"] = digest(request)
    registration = dict(
        protocol=PROTOCOL,
        source_identity=source_identity(),
        timeout_ms=timeout_ms,
        attempt_budget=1,
        development=True,
        request_bytes_sha256=hashlib.sha256(canonical(request)).hexdigest(),
        operator_metadata=dict(
            requested_model=requested_model, actual_model="unavailable", settings="unavailable"
        ),
    )
    out.mkdir(parents=True)
    v1._write(out / "request.json", canonical(request))
    v1._write(out / "registration.json", canonical(registration))
    return dict(job=str(out), request_sha256=request["request_sha256"])


def collect(out):
    out = v1._safe(Path(out))
    for name in (*old.ARTIFACTS, "certificate.json"):
        v1._file(out, name)
    with (out / "collect.lock").open("x"):
        try:
            return _collect(out)
        finally:
            (out / "collect.lock").unlink()


def _collect(out):
    reg = v1._decode((out / "registration.json").read_bytes())
    if reg["protocol"] != PROTOCOL or reg["source_identity"] != source_identity():
        raise ValueError("registered source/environment changed")
    request_bytes = (out / "request.json").read_bytes()
    if hashlib.sha256(request_bytes).hexdigest() != reg["request_bytes_sha256"]:
        raise ValueError("registered request changed")
    request = v1._decode(request_bytes)
    if request["request_sha256"] != digest(
        {k: v for k, v in request.items() if k != "request_sha256"}
    ):
        raise ValueError("request self binding changed")
    raw = (out / "response.json").read_bytes()
    binding = dict(
        request_sha256=request["request_sha256"],
        raw_response_sha256=hashlib.sha256(raw).hexdigest(),
        registration_sha256=hashlib.sha256((out / "registration.json").read_bytes()).hexdigest(),
    )
    if (out / "result.json").exists():
        done = v1._decode((out / "done.json").read_bytes())
        result = v1._decode((out / "result.json").read_bytes())
        if done != {**binding, "result_sha256": digest(result)}:
            raise ValueError("completed result or binding changed")
        if (out / "captured-response.json").read_bytes() != raw:
            raise ValueError("first capture changed")
        for name, expected in result["artifact_hashes"].items():
            if hashlib.sha256((out / name).read_bytes()).hexdigest() != expected:
                raise ValueError("intermediate artifact changed")
        for name in ("adapted-response.json", "parsed-response.json", "certificate.json"):
            if (out / name).exists() != (name in result["artifact_hashes"]):
                raise ValueError("unexpected intermediate artifact")
        return result
    if (out / "collection-start.json").exists():
        raise ValueError("interrupted collection; preserve first capture for inspection")
    v1._write(out / "captured-response.json", raw)
    v1._write(out / "collection-start.json", canonical(binding))
    artifacts = ["captured-response.json", "collection-start.json"]
    try:
        body, adapted, parsed, transport = old._decode_authored(raw)
    except (TypeError, UnicodeError, ValueError) as error:
        result = dict(
            protocol=PROTOCOL,
            answer="abstain",
            applied=False,
            newly_validated=False,
            disposition="TRANSPORT_REJECTED",
            errors=[str(error)],
        )
        result["transport_receipt"] = dict(
            status="rejected", raw_sha256=binding["raw_response_sha256"], error=str(error)
        )
        payload = request["payload"]
        if payload.get("certificate") and payload.get("parent"):
            try:
                verify_certificate(
                    payload["public"],
                    payload["parent"],
                    payload["sealed_target"],
                    payload["certificate"],
                    revoked=payload["revoked"],
                )
            except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as certificate_error:
                result["errors"].append(str(certificate_error))
            else:
                _preserve_release(result, payload["certificate"])
                result["validation_stage"] = "transport"
    else:
        v1._write(out / "adapted-response.json", adapted)
        v1._write(out / "parsed-response.json", parsed)
        artifacts.extend(["adapted-response.json", "parsed-response.json"])
        payload = request["payload"]
        if request["kind"] == "initial":
            result = assess_initial(
                payload["public"],
                body,
                sealed_target=payload["sealed_target"],
                timeout_ms=reg["timeout_ms"],
            )
        else:
            result = assess(
                payload["public"],
                payload["parent"],
                body,
                sealed_target=payload["sealed_target"],
                certificate=payload["certificate"],
                revoked=payload["revoked"],
                timeout_ms=reg["timeout_ms"],
            )
        result["transport_receipt"] = transport
    if result.get("certificate"):
        v1._write(out / "certificate.json", canonical(result["certificate"]))
        artifacts.append("certificate.json")
    result.update(
        **binding,
        public_sha256=digest(request["payload"]["public"]),
        target_sha256=request["payload"]["sealed_target"]["sha256"],
        operator_metadata=reg["operator_metadata"],
        new_dispatch_retry=False,
        artifact_hashes={
            name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in artifacts
        },
    )
    v1._write(out / "result.json", canonical(result))
    v1._write(out / "done.json", canonical({**binding, "result_sha256": digest(result)}))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("identity")
    p = sub.add_parser("prepare")
    for name in ("public", "target", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    inputs = p.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--parent", type=Path)
    inputs.add_argument("--initial", action="store_true")
    p.add_argument("--certificate", type=Path)
    p.add_argument("--revoked", action="append", default=[])
    p.add_argument("--development", action="store_true")
    p.add_argument("--requested-model", required=True)
    p.add_argument("--timeout-ms", type=int, default=2000)
    p = sub.add_parser("collect")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "identity":
        print(canonical(source_identity()).decode())
        return
    try:
        result = (
            collect(args.out)
            if args.command == "collect"
            else prepare(
                args.public,
                args.parent,
                args.target,
                args.out,
                certificate_path=args.certificate,
                revoked=args.revoked,
                development=args.development,
                requested_model=args.requested_model,
                timeout_ms=args.timeout_ms,
            )
        )
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(2, "error: " + str(error) + "\n")
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
