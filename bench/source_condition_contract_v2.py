"""Proof-backed source-issue relevance for source-condition qualification.

This is an additive successor to ``source_condition_contract`` (v1).  V1
contracts and qualifications remain byte-for-byte replayable.  V2 keeps the
same executable rule-scope checks, then treats every declared missing-source
issue as blocking unless the frozen source contract supplies one of two
restricted, auditable interpretations:

* an exhaustive finite set of executable alternatives under which the target
  keeps the same categorical truth value; or
* a cited assertion that the omitted material can only add necessary
  conditions and cannot waive named existing necessary conditions, together
  with a solver proof that one of those preserved conditions already gives a
  decisive categorical negative in the current scenario.

A model-written label such as ``irrelevant`` is never itself sufficient.
Unknown effects and possible overrides remain blocking.  The original issue
and the derived relevance proof are both retained in the qualification.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from bench import source_condition_contract as v1_contract  # noqa: E402

v1 = v1_contract.v1
Record, Expr = v1_contract.Record, v1_contract.Expr
digest, expression, refs = v1_contract.digest, v1_contract.expression, v1_contract.refs
review = v1_contract.review
PROTOCOL = "frozen-source-condition-contract-v2"
QUALIFICATION = (
    "Fallible cited source-condition hypothesis with proof-backed issue relevance; "
    "solver checks establish fidelity to this frozen contract and issue restrictions, "
    "not the truth or completeness of the English source interpretation."
)

EffectClass = Literal["unknown", "possible_override", "restricted"]
TargetStatus = Literal["categorical_positive", "categorical_negative", "undetermined"]


class AdditionalNecessaryConditionRestriction(Record):
    kind: Literal["additional_necessary_conditions_only"]
    decisive_condition_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    basis: str = Field(min_length=1)


class InterpretationAlternative(Record):
    alternative_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    assumption: Expr
    predicate_ids: tuple[str, ...] = ()
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class EnumeratedAlternativesRestriction(Record):
    kind: Literal["enumerated_alternatives"]
    alternatives: tuple[InterpretationAlternative, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    exhaustive: Literal[True] = True
    completeness_basis: str = Field(min_length=1)


Restriction = AdditionalNecessaryConditionRestriction | EnumeratedAlternativesRestriction


class SourceIssue(Record):
    issue_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    part_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    commitment_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    omitted_fragment: str = Field(min_length=1)
    possible_semantic_effect: str = Field(min_length=1)
    effect_class: EffectClass
    restriction: Restriction | None = None

    @model_validator(mode="after")
    def restriction_matches_effect(self):
        if self.effect_class == "restricted" and self.restriction is None:
            raise ValueError("restricted source issue requires an explicit restriction")
        if self.effect_class != "restricted" and self.restriction is not None:
            raise ValueError("unknown/possible-override issue cannot carry a clearing restriction")
        return self


class DraftContract(v1_contract.DraftContract):
    source_issues: tuple[SourceIssue, ...] = ()

    @model_validator(mode="after")
    def issue_identities(self):
        ids = [issue.issue_id for issue in self.source_issues]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate source issue identity")
        return self


def _base_raw(draft: DraftContract):
    raw = draft.model_dump(mode="json")
    raw.pop("source_issues", None)
    return raw


def _catalog(source_request):
    return v1_contract._catalog(source_request)


def _check_quote_ids(ids, catalog, *, policy_required=False):
    return v1_contract._check_quote_ids(ids, catalog, policy_required=policy_required)


def _check_expression_inventory(label, declared_ids, value, predicates):
    if len(declared_ids) != len(set(declared_ids)):
        raise ValueError("duplicate predicate identity in " + label)
    known = {p.predicate_id: p for p in predicates}
    if not set(declared_ids) <= set(known):
        raise ValueError(label + " refers to an unknown predicate binding")
    symbol_to_predicate = {p.symbol_id: p.predicate_id for p in predicates}
    used_symbols = refs(expression(value.model_dump(mode="json")))
    used_ids = {symbol_to_predicate[s] for s in used_symbols if s in symbol_to_predicate}
    unknown_symbols = used_symbols - set(symbol_to_predicate)
    if unknown_symbols:
        raise ValueError(
            label
            + " uses unbound executable source predicate symbols: "
            + ", ".join(sorted(unknown_symbols))
        )
    if set(declared_ids) != used_ids:
        raise ValueError(label + " predicate_ids do not exactly name its executable references")


def _validate_issues(source_request, draft: DraftContract):
    catalog = _catalog(source_request)
    parts = {part.part_id for part in draft.target_parts}
    condition_map = {c.condition_id: c for c in draft.necessary_conditions}
    commitments = {x.commitment_id for x in (*draft.necessary_conditions, *draft.world_tests)}
    for issue in draft.source_issues:
        if issue.part_id not in parts:
            raise ValueError("source issue refers to an unknown frozen target part")
        if len(issue.commitment_ids) != len(set(issue.commitment_ids)):
            raise ValueError("duplicate affected commitment identity")
        if not set(issue.commitment_ids) <= commitments:
            raise ValueError("source issue refers to an unknown source commitment")
        _check_quote_ids(issue.source_quote_ids, catalog, policy_required=True)
        restriction = issue.restriction
        if restriction is None:
            continue
        _check_quote_ids(restriction.source_quote_ids, catalog, policy_required=True)
        if isinstance(restriction, AdditionalNecessaryConditionRestriction):
            if len(restriction.decisive_condition_ids) != len(
                set(restriction.decisive_condition_ids)
            ):
                raise ValueError("duplicate decisive condition identity")
            missing = set(restriction.decisive_condition_ids) - set(condition_map)
            if missing:
                raise ValueError("source issue restriction names an unknown necessary condition")
            for condition_id in restriction.decisive_condition_ids:
                condition = condition_map[condition_id]
                if condition.part_id != issue.part_id:
                    raise ValueError("decisive condition belongs to a different target part")
                if condition.commitment_id not in set(issue.commitment_ids):
                    raise ValueError(
                        "decisive condition is outside the issue's affected commitments"
                    )
        else:
            alt_ids = [alt.alternative_id for alt in restriction.alternatives]
            if len(alt_ids) != len(set(alt_ids)):
                raise ValueError("duplicate source interpretation alternative identity")
            for alt in restriction.alternatives:
                _check_quote_ids(alt.source_quote_ids, catalog, policy_required=True)
                _check_expression_inventory(
                    "source issue alternative " + alt.alternative_id,
                    alt.predicate_ids,
                    alt.assumption,
                    draft.predicates,
                )


def seal_contract(public, sealed_target, parent, source_request, draft_raw):
    """Freeze a V2 source contract before candidate authoring."""
    draft = DraftContract.model_validate(draft_raw)
    # Reuse the complete V1 structural and executable binding validation.
    v1_contract._validate_draft(public, sealed_target, source_request, parent, _base_raw(draft))
    _validate_issues(source_request, draft)
    body = dict(
        format=PROTOCOL,
        public_sha256=digest(v1.RepairInput.model_validate(public).model_dump(mode="json")),
        parent_sha256=digest(v1._formula(parent)),
        target_sha256=sealed_target["sha256"],
        source_request_sha256=source_request["request_sha256"],
        citation_catalog_sha256=source_request["citation_catalog_sha256"],
        contract=draft.model_dump(mode="json"),
        qualification=QUALIFICATION,
    )
    return {**body, "sha256": digest(body)}


def verify_contract(public, sealed_target, parent, source_request, sealed):
    body = {k: v for k, v in sealed.items() if k != "sha256"}
    if sealed.get("sha256") != digest(body) or body.get("format") != PROTOCOL:
        raise ValueError("source-condition V2 contract seal changed")
    expected = seal_contract(public, sealed_target, parent, source_request, body["contract"])
    if expected != sealed:
        raise ValueError("source-condition V2 contract binding changed")
    return DraftContract.model_validate(body["contract"])


def _base_sealed(public, sealed_target, parent, source_request, draft: DraftContract):
    return v1_contract.seal_contract(
        public, sealed_target, parent, source_request, _base_raw(draft)
    )


def _solver_check(checks, check_id, expected, result, *, nonvacuity=False):
    status = result.get("status")
    passed = status == expected
    checks.append(
        dict(
            check_id=check_id,
            expected=expected,
            observed=status,
            passed=passed,
            nonvacuity=nonvacuity,
            rule_core=sorted(result.get("rule_core", [])),
        )
    )
    return passed


def _target_status(logic, positive):
    # Relevance is answer/scenario-specific.  Unlike the universal V1 rule-scope
    # checks, these probes must include the frozen candidate premise.
    positive_check = logic.check(logic.observed, positive)
    negative_check = logic.check(logic.observed, v1.z3.Not(positive))
    if positive_check.get("status") == "unsat":
        status: TargetStatus = "categorical_negative"
    elif negative_check.get("status") == "unsat":
        status = "categorical_positive"
    else:
        status = "undetermined"
    return status, positive_check, negative_check


def _source_proof_logic(candidate, draft, timeout_ms):
    """Use cited necessities and observed facts, never candidate-authored rules.

    The current restriction language provides necessities and factual alternatives,
    not alternative policy programs or sufficient grants. A positive candidate
    cannot establish source completeness through its own grant/denial rules.
    """
    roles = {p.symbol_id: p.role for p in draft.predicates}

    def factual(value):
        if any(roles.get(symbol) != "fact" for symbol in refs(expression(value))):
            raise ValueError("source relevance context must use primitive facts only")

    factual(candidate["premise"])
    parts = {p.part_id: p for p in draft.target_parts}
    rules = []
    for part in parts.values():
        used = refs(expression(part.positive_expression.model_dump(mode="json")))
        if not used or any(roles.get(symbol) != "decision" for symbol in used):
            raise ValueError("source relevance target must use decision predicates only")
    for index, condition in enumerate(draft.necessary_conditions):
        app = expression(condition.applicability.model_dump(mode="json"))
        needed = expression(condition.condition.model_dump(mode="json"))
        factual(app)
        factual(needed)
        positive = expression(parts[condition.part_id].positive_expression.model_dump(mode="json"))
        rules.append(
            dict(
                rule_id="source_necessity_" + str(index),
                assertion=dict(
                    op="implies", antecedent=dict(op="and", args=[app, positive]), consequent=needed
                ),
                evidence=[],
            )
        )
    for issue in draft.source_issues:
        if isinstance(issue.restriction, EnumeratedAlternativesRestriction):
            for alternative in issue.restriction.alternatives:
                factual(alternative.assumption.model_dump(mode="json"))
    formula = {**candidate, "rules": rules}
    return v1.Logic(formula, timeout_ms), digest(formula)


def _additional_relevance(logic, proof_logic, issue, restriction, part_map, condition_map):
    checks = []
    positive = logic.term(
        expression(part_map[issue.part_id].positive_expression.model_dump(mode="json"))
    )
    target_status, positive_check, negative_check = _target_status(logic, positive)
    _solver_check(
        checks,
        "issue:" + issue.issue_id + ":categorical_negative",
        "unsat",
        proof_logic.check(proof_logic.observed, positive),
    )
    decisive = []
    for condition_id in restriction.decisive_condition_ids:
        condition = condition_map[condition_id]
        app = logic.term(expression(condition.applicability.model_dump(mode="json")))
        needed = logic.term(expression(condition.condition.model_dump(mode="json")))
        app_result = proof_logic.check(proof_logic.observed, v1.z3.Not(app), rules=False)
        condition_result = proof_logic.check(proof_logic.observed, needed, rules=False)
        app_passed = _solver_check(
            checks,
            "issue:" + issue.issue_id + ":" + condition_id + ":applicability_entailed",
            "unsat",
            app_result,
        )
        condition_passed = _solver_check(
            checks,
            "issue:" + issue.issue_id + ":" + condition_id + ":condition_refuted",
            "unsat",
            condition_result,
        )
        if app_passed and condition_passed:
            decisive.append(condition_id)
    nonblocking = target_status == "categorical_negative" and bool(decisive) and checks[0]["passed"]
    return dict(
        issue_id=issue.issue_id,
        status="nonblocking" if nonblocking else "blocking",
        proof_kind=restriction.kind,
        target_status=target_status,
        decisive_condition_ids=decisive,
        solver_checks=checks,
        positive_probe=positive_check.get("status"),
        negative_probe=negative_check.get("status"),
        monotonicity_basis=(
            "Frozen source restriction permits only additional necessary conditions and "
            "forbids waiver/override of the named preserved condition(s); adding necessary "
            "conditions cannot create a positive model excluded by a preserved decisive condition."
        ),
        semantic_truth_verified=False,
    )


def _enumerated_relevance(logic, proof_logic, issue, restriction, part_map):
    checks = []
    positive = logic.term(
        expression(part_map[issue.part_id].positive_expression.model_dump(mode="json"))
    )
    target_status, positive_check, negative_check = _target_status(logic, positive)
    alternatives = [
        logic.term(expression(alt.assumption.model_dump(mode="json")))
        for alt in restriction.alternatives
    ]
    if len(alternatives) == 1:
        covered = alternatives[0]
    else:
        covered = v1.z3.Or(*alternatives)
    _solver_check(
        checks,
        "issue:" + issue.issue_id + ":alternatives_exhaust_candidate_theory",
        "unsat",
        proof_logic.check(proof_logic.observed, v1.z3.Not(covered), rules=False),
    )
    for alt, term in zip(restriction.alternatives, alternatives, strict=True):
        prefix = "issue:" + issue.issue_id + ":alternative:" + alt.alternative_id
        _solver_check(
            checks,
            prefix + ":nonempty",
            "sat",
            proof_logic.check(proof_logic.observed, term, rules=False),
            nonvacuity=True,
        )
        if target_status == "categorical_negative":
            _solver_check(
                checks,
                prefix + ":keeps_negative",
                "unsat",
                proof_logic.check(proof_logic.observed, term, positive),
            )
        elif target_status == "categorical_positive":
            _solver_check(
                checks,
                prefix + ":keeps_positive",
                "unsat",
                proof_logic.check(proof_logic.observed, term, v1.z3.Not(positive)),
            )
        else:
            checks.append(
                dict(
                    check_id=prefix + ":categorical_target_required",
                    expected="categorical",
                    observed="undetermined",
                    passed=False,
                    nonvacuity=False,
                    rule_core=[],
                )
            )
    nonblocking = (
        target_status != "undetermined"
        and bool(checks)
        and all(check["passed"] for check in checks)
    )
    return dict(
        issue_id=issue.issue_id,
        status="nonblocking" if nonblocking else "blocking",
        proof_kind=restriction.kind,
        target_status=target_status,
        solver_checks=checks,
        positive_probe=positive_check.get("status"),
        negative_probe=negative_check.get("status"),
        semantic_truth_verified=False,
    )


def qualify(public, sealed_target, parent, source_request, sealed, candidate, *, timeout_ms=2000):
    """Run V1 source checks plus proof-backed relevance for every V2 source issue."""
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    draft = verify_contract(public, sealed_target, parent, source_request, sealed)
    candidate = v1._formula(candidate)
    base_sealed = _base_sealed(public, sealed_target, parent, source_request, draft)
    base = v1_contract.qualify(
        public,
        sealed_target,
        parent,
        source_request,
        base_sealed,
        candidate,
        timeout_ms=timeout_ms,
    )

    relevance = []
    issue_blocking = []
    try:
        logic = v1.Logic(candidate, timeout_ms)
        part_map = {p.part_id: p for p in draft.target_parts}
        condition_map = {c.condition_id: c for c in draft.necessary_conditions}
        proof_logic = None
        proof_sha256 = None
        if any(issue.effect_class == "restricted" for issue in draft.source_issues):
            proof_logic, proof_sha256 = _source_proof_logic(candidate, draft, timeout_ms)
            if proof_logic.check(proof_logic.observed).get("status") != "sat":
                raise ValueError("source relevance observation context is not nonempty")
        for issue in draft.source_issues:
            if issue.effect_class == "unknown":
                record = dict(
                    issue_id=issue.issue_id,
                    status="blocking",
                    proof_kind="none",
                    target_status="undetermined",
                    blocking_reason="source issue has unknown semantic effect",
                    solver_checks=[],
                    semantic_truth_verified=False,
                )
            elif issue.effect_class == "possible_override":
                record = dict(
                    issue_id=issue.issue_id,
                    status="blocking",
                    proof_kind="none",
                    target_status="undetermined",
                    blocking_reason="source issue may waive or override an accepted condition",
                    solver_checks=[],
                    semantic_truth_verified=False,
                )
            elif isinstance(issue.restriction, AdditionalNecessaryConditionRestriction):
                record = _additional_relevance(
                    logic, proof_logic, issue, issue.restriction, part_map, condition_map
                )
            elif isinstance(issue.restriction, EnumeratedAlternativesRestriction):
                record = _enumerated_relevance(
                    logic, proof_logic, issue, issue.restriction, part_map
                )
            else:  # Defensive: model validation should make this unreachable.
                record = dict(
                    issue_id=issue.issue_id,
                    status="blocking",
                    proof_kind="none",
                    target_status="undetermined",
                    blocking_reason="source issue restriction was not executable",
                    solver_checks=[],
                    semantic_truth_verified=False,
                )
            if issue.effect_class == "restricted":
                record["proof_context"] = "cited_necessary_conditions_and_frozen_fact_premise"
                record["proof_formula_sha256"] = proof_sha256
            relevance.append(record)
            if record["status"] != "nonblocking":
                issue_blocking.append("source_issue:" + issue.issue_id)
    except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        issue_blocking.append("source_issue_execution_failed: " + str(error))

    blocking = list(base["blocking_reasons"]) + issue_blocking
    body = dict(
        format="source-condition-qualification-v2",
        contract_sha256=sealed["sha256"],
        base_contract_sha256=base_sealed["sha256"],
        base_qualification_sha256=base["sha256"],
        candidate_sha256=digest(candidate),
        target_sha256=sealed_target["sha256"],
        source_request_sha256=source_request["request_sha256"],
        status="qualified" if not blocking else "blocked",
        solver_checks=base["solver_checks"],
        all_solver_checks_nonvacuous=base["all_solver_checks_nonvacuous"],
        unresolved_interpretations=base["unresolved_interpretations"],
        source_issues=[issue.model_dump(mode="json") for issue in draft.source_issues],
        issue_relevance=relevance,
        blocking_reasons=blocking,
        semantic_truth_verified=False,
        qualification=QUALIFICATION,
    )
    return {**body, "sha256": digest(body)}


def commitment_ids(sealed):
    draft = DraftContract.model_validate(sealed["contract"])
    return sorted({x.commitment_id for x in (*draft.necessary_conditions, *draft.world_tests)})


def condition_ids(sealed):
    draft = DraftContract.model_validate(sealed["contract"])
    return sorted(
        {x.condition_id for x in draft.necessary_conditions}
        | {x.world_id for x in draft.world_tests}
    )


def unresolved_ids(sealed):
    draft = DraftContract.model_validate(sealed["contract"])
    return sorted(x.interpretation_id for x in draft.unresolved_interpretations)


def source_issue_ids(sealed):
    draft = DraftContract.model_validate(sealed["contract"])
    return sorted(issue.issue_id for issue in draft.source_issues)


def main():
    """Offline CLI for V2 source-contract authoring and qualification."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("source-request")
    p.add_argument("--public", type=Path, required=True)
    p.add_argument("--target", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("seal")
    for name in ("public", "target", "parent", "draft", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    p = sub.add_parser("qualify")
    for name in ("public", "target", "parent", "source-contract", "candidate", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--timeout-ms", type=int, default=2000)
    args = parser.parse_args()

    public = v1._decode(args.public.read_bytes())
    target = v1._decode(args.target.read_bytes())
    source = review.source_request(public, target)
    if args.command == "source-request":
        v1._write(args.out, v1.canonical(source))
        return
    parent = v1._decode(args.parent.read_bytes())
    if args.command == "seal":
        draft = v1._decode(args.draft.read_bytes())
        result = seal_contract(public, target, parent, source, draft)
    else:
        sealed = v1._decode(args.source_contract.read_bytes())
        candidate = v1._decode(args.candidate.read_bytes())
        result = qualify(
            public,
            target,
            parent,
            source,
            sealed,
            candidate,
            timeout_ms=args.timeout_ms,
        )
    v1._write(args.out, v1.canonical(result))


if __name__ == "__main__":
    main()
