"""Fact-only counterexample certificates under a frozen source-policy abstraction.

The checker proves a finite signed-rule derivation, NOT the correctness of the
natural-language policy abstraction. Source-only qualification of the vocabulary,
observations, rules, constraints and literal target is an upstream obligation.
Reviewers can assign case-fact slots and cite rule IDs; they cannot add policy.
"""

from __future__ import annotations

import copy
from typing import Annotated, Any, Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

FORMAT = "answer-specific-source-policy-v3.2"
GOAL = "literal_yes"
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")]


class SourceSpan(Record):
    source: Literal["policy_text", "question", "scenario"]
    start: StrictInt = Field(ge=0)
    quote: str = Field(min_length=1)


class Atom(Record):
    atom_id: Identifier
    value: StrictBool


class CaseFact(Record):
    fact_id: Identifier
    description: str = Field(min_length=1)
    policy_spans: tuple[SourceSpan, ...] = Field(min_length=1)
    observed_value: StrictBool | None = None
    observation_spans: tuple[SourceSpan, ...] = ()

    @model_validator(mode="after")
    def observation_shape(self) -> CaseFact:
        if (self.observed_value is not None) != bool(self.observation_spans):
            raise ValueError("observed values need source observations; unknown facts have none")
        return self


class DerivedFact(Record):
    fact_id: Identifier
    description: str = Field(min_length=1)


class PolicyRule(Record):
    rule_id: Identifier
    premises: tuple[Atom, ...] = Field(max_length=64)
    conclusion: Atom
    policy_spans: tuple[SourceSpan, ...] = Field(min_length=1)


class ForbiddenWorld(Record):
    constraint_id: Identifier
    all_of: tuple[Atom, ...] = Field(min_length=1, max_length=64)
    evidence: tuple[SourceSpan, ...] = Field(min_length=1)


class PolicySpec(Record):
    target: reference.LiteralTarget
    case_facts: tuple[CaseFact, ...] = Field(default=(), max_length=128)
    derived_facts: tuple[DerivedFact, ...] = Field(default=(), max_length=256)
    rules: tuple[PolicyRule, ...] = Field(default=(), max_length=256)
    forbidden_worlds: tuple[ForbiddenWorld, ...] = Field(default=(), max_length=256)


class FactCompletion(Record):
    """A complete assignment to unknown slots and an ordered opposite proof."""

    assignments: tuple[Atom, ...] = Field(default=(), max_length=128)
    rule_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=256)
    derived_values: tuple[Atom, ...] = Field(default=(), max_length=256)


def _span(public: dict[str, Any], span: SourceSpan, allowed: set[str]) -> None:
    if span.source not in allowed:
        raise ValueError("source span comes from the wrong domain")
    text = public[span.source]
    if text[span.start : span.start + len(span.quote)] != span.quote:
        raise ValueError("source span is not an exact occurrence in the frozen source")


def _unique(values: list[str], description: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError("duplicate " + description)


def _atoms(atoms: tuple[Atom, ...], allowed: set[str]) -> None:
    _unique([atom.atom_id for atom in atoms], "premise/constraint atom")
    if not {atom.atom_id for atom in atoms} <= allowed:
        raise ValueError("unknown atom in the policy abstraction")


def freeze_policy(
    public_case: dict[str, Any],
    spec: dict[str, Any] | PolicySpec,
    *,
    source_snapshot_identity: str | None = None,
) -> dict[str, Any]:
    """Freeze source-only input before challenge dispatch, without labels/answers.

    Callers must qualify the source abstraction independently. Exact source spans
    and a sealed contract establish identity, not semantic entailment of prose.
    """

    request = review.prepare_proposal(
        public_case, source_snapshot_identity=source_snapshot_identity
    )
    parsed = PolicySpec.model_validate(spec)
    public = request["public"]
    catalog = legacy._citation_map(request)
    legacy._check_evidence(
        catalog, parsed.target.question_evidence_ids, allowed_sources={"question"}
    )
    legacy._check_evidence(
        catalog, parsed.target.context_evidence_ids, allowed_sources={"question", "scenario"}
    )
    facts = [fact.fact_id for fact in parsed.case_facts]
    derived = [fact.fact_id for fact in parsed.derived_facts]
    _unique(facts + derived + [GOAL], "policy atom")
    _unique([rule.rule_id for rule in parsed.rules], "policy rule")
    _unique([row.constraint_id for row in parsed.forbidden_worlds], "policy constraint")
    all_atoms = set(facts + derived + [GOAL])
    for fact in parsed.case_facts:
        for span in fact.policy_spans:
            _span(public, span, {"policy_text"})
        for span in fact.observation_spans:
            _span(public, span, {"question", "scenario"})
    for rule in parsed.rules:
        _atoms(rule.premises, all_atoms)
        if rule.conclusion.atom_id not in set(derived + [GOAL]):
            raise ValueError("rules may derive only derived atoms or the fixed literal target")
        for span in rule.policy_spans:
            _span(public, span, {"policy_text"})
    for constraint in parsed.forbidden_worlds:
        _atoms(constraint.all_of, all_atoms)
        for span in constraint.evidence:
            _span(public, span, {"policy_text", "question", "scenario"})
    return legacy._seal(
        {
            "format": FORMAT,
            "public": copy.deepcopy(public),
            "public_sha256": request["public_sha256"],
            "source_snapshot_identity": request["source_snapshot_identity"],
            "citation_catalog_sha256": request["citation_catalog_sha256"],
            "spec": parsed.model_dump(mode="json"),
            "proof_scope": "frozen_signed_rule_abstraction_only",
            "source_qualification_required": True,
            "semantic_truth_verified": False,
            "publication_authority": "none",
        }
    )


def verify_policy(contract: dict[str, Any]) -> None:
    try:
        if contract.get("format") != FORMAT:
            raise ValueError("foreign policy format")
        rebuilt = freeze_policy(
            contract["public"],
            contract["spec"],
            source_snapshot_identity=contract["source_snapshot_identity"],
        )
        if rebuilt != contract:
            raise ValueError("policy binding changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("invalid frozen source-policy contract") from error


def target_interpretation(contract: dict[str, Any]) -> dict[str, Any]:
    target = contract["spec"]["target"]
    return {
        key: copy.deepcopy(target[key])
        for key in (
            "yes_means",
            "answer_mode",
            "quantifier",
            "time",
            "scope",
            "explicit_conditions",
        )
    }


def _holds(atoms: tuple[Atom, ...], known: dict[str, bool]) -> bool:
    return all(known.get(atom.atom_id) is atom.value for atom in atoms)


def check_completion(
    contract: dict[str, Any],
    proposal: dict[str, Any],
    completion: FactCompletion | dict[str, Any],
) -> dict[str, Any]:
    """Admit only a fixed-policy opposite derivation in a consistent fact world.

    Unsupported certificates are unproven, not evidence that the answer is true
    or that no other counterexample exists. No negation-as-failure is used.
    """

    verify_policy(contract)
    base: dict[str, Any] = {
        "policy_contract_sha256": contract["request_sha256"],
        "status": "unproven",
        "derived_answer": None,
        "checked_rule_ids": [],
        "semantic_truth_verified": False,
        "proof_scope": "frozen_signed_rule_abstraction_only",
    }

    def unproven(reason: str) -> dict[str, Any]:
        return {**base, "reason": reason}

    parsed = FactCompletion.model_validate(completion)
    spec = PolicySpec.model_validate(contract["spec"])
    target = target_interpretation(contract)
    if any(proposal["interpretation"].get(key) != value for key, value in target.items()):
        return unproven("claim_differs_from_frozen_source_target")
    # A possible opposing case is not a refutation of a probability judgment,
    # an existential route, a universal or a comparison. Such proofs require a
    # richer, explicitly qualified modality-aware kernel, not a Boolean shortcut.
    if target["quantifier"] != "individual" or target["answer_mode"] in {
        "route_exists",
        "likely_outcome",
        "guaranteed_approval",
        "guidance",
    }:
        return unproven("unsupported_counterexample_modality")
    if proposal["answer"] not in {"yes", "no"}:
        return unproven("nonbinary_parent")
    facts = {fact.fact_id: fact for fact in spec.case_facts}
    assignment_ids = [atom.atom_id for atom in parsed.assignments]
    if len(assignment_ids) != len(set(assignment_ids)):
        return unproven("duplicate_fact_assignment")
    if not set(assignment_ids) <= set(facts):
        return unproven("completion_invents_policy_or_unknown_fact")
    if any(facts[atom.atom_id].observed_value is not None for atom in parsed.assignments):
        return unproven("completion_reassigns_reported_fact")
    unknown = {key for key, fact in facts.items() if fact.observed_value is None}
    if set(assignment_ids) != unknown:
        return unproven("incomplete_fact_world")
    known: dict[str, bool] = {
        key: fact.observed_value for key, fact in facts.items() if fact.observed_value is not None
    }
    known.update({atom.atom_id: atom.value for atom in parsed.assignments})
    rules = {rule.rule_id: rule for rule in spec.rules}
    if len(parsed.rule_ids) != len(set(parsed.rule_ids)):
        return unproven("duplicate_derivation_step")
    for rule_id in parsed.rule_ids:
        if rule_id not in rules:
            return unproven("completion_invents_policy_rule")
        rule = rules[rule_id]
        if not _holds(rule.premises, known):
            return unproven("unsupported_or_out_of_order_derivation")
        conclusion = rule.conclusion
        if conclusion.atom_id in known and known[conclusion.atom_id] is not conclusion.value:
            return unproven("inconsistent_derivation")
        known[conclusion.atom_id] = conclusion.value
        base["checked_rule_ids"].append(rule_id)
    opposite = proposal["answer"] == "no"
    if known.get(GOAL) is not opposite:
        return unproven("trace_does_not_derive_opposite_literal_answer")
    # Check ALL frozen rules, not just the chosen proof: an omitted conflicting
    # rule must not turn an inconsistent world into a purported counterexample.
    changed = True
    while changed:
        changed = False
        for rule in spec.rules:
            if not _holds(rule.premises, known):
                continue
            conclusion = rule.conclusion
            if conclusion.atom_id in known:
                if known[conclusion.atom_id] is not conclusion.value:
                    return unproven("completion_conflicts_with_frozen_policy")
            else:
                known[conclusion.atom_id] = conclusion.value
                changed = True
        if any(_holds(row.all_of, known) for row in spec.forbidden_worlds):
            return unproven("completion_violates_frozen_constraint")
    # Signed forward closure alone is not a total Boolean model. For example,
    # (!d -> d) and (d -> !d) hide an inconsistency when d remains unassigned.
    # Residual model values are checked only AFTER the opposite proof, and can
    # never serve as assumptions in that proof. Every frozen rule must hold in
    # the resulting total valuation, including rules in disconnected cycles.
    residual = {fact.fact_id for fact in spec.derived_facts} - set(known)
    model_ids = [atom.atom_id for atom in parsed.derived_values]
    if len(model_ids) != len(set(model_ids)) or set(model_ids) != residual:
        return unproven("incomplete_or_foreign_derived_model")
    known.update({atom.atom_id: atom.value for atom in parsed.derived_values})
    if any(
        _holds(rule.premises, known) and known[rule.conclusion.atom_id] is not rule.conclusion.value
        for rule in spec.rules
    ):
        return unproven("derived_model_violates_frozen_policy")
    if any(_holds(row.all_of, known) for row in spec.forbidden_worlds):
        return unproven("derived_model_violates_frozen_constraint")
    return {
        **base,
        "status": "admitted",
        "reason": "fact_only_opposite_derivation_checked",
        "derived_answer": "yes" if known[GOAL] else "no",
        "assignments": [atom.model_dump(mode="json") for atom in parsed.assignments],
        "reported_facts_preserved": True,
        "all_frozen_rules_checked": True,
        "total_boolean_model_checked": True,
        "derived_values": [atom.model_dump(mode="json") for atom in parsed.derived_values],
    }
