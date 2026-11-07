"""Frozen source-condition qualification for repaired policy programs.

This module adds a release boundary that is deliberately separate from native
mathematical certificate replay.  A contract is a fallible, cited source
interpretation frozen *before* repair authoring.  Qualification checks only that
an edited executable program still satisfies those bound conditions; it does not
claim to prove English meaning from quotation hashes.

Historical repair/review protocols remain unchanged.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from bench import commitment_repair_v39 as repair  # noqa: E402
from bench import source_fidelity_review_v3 as review  # noqa: E402

v1 = repair.v1
Record, Expr = v1.Record, v1.Expr
digest, expression = repair.digest, v1.expression
refs = v1.refs
evaluation = review.evaluation
PROTOCOL = "frozen-source-condition-contract-v1"
QUALIFICATION = (
    "Fallible cited source-condition hypothesis; solver checks establish only "
    "fidelity to this frozen contract, not the truth of its English interpretation."
)

TargetMode = Literal[
    "permission",
    "obligation",
    "eligibility",
    "available_route",
    "approved_outcome",
    "guidance",
    "fact",
]
Role = Literal["fact", "derived", "decision"]
Sort = Literal["Bool", "Int", "Real"]
Expectation = Literal["admit_positive", "refute_positive"]


class PredicateBinding(Record):
    predicate_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    symbol_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    role: Role
    sort: Sort
    interpretation: str = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    parent_presence: Literal["required", "may_be_introduced"] = "required"


class TargetPartBinding(Record):
    part_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    mode: TargetMode
    polarity: Literal["positive", "negative"]
    positive_expression: Expr
    predicate_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class NecessaryCondition(Record):
    condition_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    part_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    commitment_id: str = Field(min_length=1)
    applicability: Expr
    condition: Expr
    predicate_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class WorldTest(Record):
    world_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    part_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    commitment_id: str = Field(min_length=1)
    world: Expr
    expectation: Expectation
    predicate_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class UnresolvedInterpretation(Record):
    interpretation_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    part_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class DraftContract(Record):
    candidate_query: Expr
    predicates: tuple[PredicateBinding, ...] = Field(min_length=1)
    target_parts: tuple[TargetPartBinding, ...] = Field(min_length=1)
    necessary_conditions: tuple[NecessaryCondition, ...] = ()
    world_tests: tuple[WorldTest, ...] = ()
    unresolved_interpretations: tuple[UnresolvedInterpretation, ...] = ()
    source_interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self):
        def unique(values, label):
            if len(values) != len(set(values)):
                raise ValueError("duplicate " + label)

        unique([p.predicate_id for p in self.predicates], "predicate identity")
        unique([p.symbol_id for p in self.predicates], "predicate symbol binding")
        unique([p.part_id for p in self.target_parts], "target-part binding")
        unique([c.condition_id for c in self.necessary_conditions], "necessary condition")
        unique([w.world_id for w in self.world_tests], "world test")
        unique(
            [u.interpretation_id for u in self.unresolved_interpretations],
            "unresolved interpretation",
        )
        if not self.necessary_conditions and not self.world_tests:
            raise ValueError("source contract needs at least one executable semantic test")
        return self


def _copy(value):
    return v1._decode(v1.canonical(value))


def _formula(value):
    return v1._formula(value)


def _verify_source_request(public, sealed_target, source_request):
    expected = review.source_request(public, sealed_target)
    if source_request != expected:
        raise ValueError("source request binding or citation catalog changed")
    return expected


def _catalog(source_request):
    return {entry["citation_id"]: entry for entry in source_request["citation_catalog"]}


def _check_quote_ids(ids, catalog, *, policy_required=False):
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate source quote identity")
    missing = set(ids) - set(catalog)
    if missing:
        raise ValueError("unknown or foreign source quote identity: " + ", ".join(sorted(missing)))
    if policy_required and not any(catalog[q]["source"] == "policy_text" for q in ids):
        raise ValueError("source condition needs at least one policy_text citation")


def _validate_draft(public, sealed_target, source_request, parent, draft_raw):
    _verify_source_request(public, sealed_target, source_request)
    target = evaluation.verify_target(public, sealed_target)
    parent = _formula(parent)
    draft = DraftContract.model_validate(draft_raw)
    catalog = _catalog(source_request)

    target_parts = {part.part_id: part for part in target.identity.parts}
    bound_parts = {part.part_id: part for part in draft.target_parts}
    if set(bound_parts) != set(target_parts):
        raise ValueError("source contract must bind every frozen target part exactly once")
    for part_id, binding in bound_parts.items():
        frozen = target_parts[part_id]
        if binding.mode != frozen.mode or binding.polarity != frozen.polarity:
            raise ValueError("source contract target part mode or polarity changed")
        _check_quote_ids(binding.source_quote_ids, catalog)

    predicates = {p.predicate_id: p for p in draft.predicates}
    for predicate in draft.predicates:
        _check_quote_ids(predicate.source_quote_ids, catalog)

    known_parts = set(bound_parts)
    symbol_to_predicate = {p.symbol_id: p.predicate_id for p in draft.predicates}

    def check_predicate_inventory(label, declared_ids, *values):
        if len(declared_ids) != len(set(declared_ids)):
            raise ValueError("duplicate predicate identity in " + label)
        if not set(declared_ids) <= set(predicates):
            raise ValueError(label + " refers to an unknown predicate binding")
        used_symbols = set().union(*(refs(expression(v.model_dump(mode="json"))) for v in values))
        used_ids = {symbol_to_predicate[s] for s in used_symbols if s in symbol_to_predicate}
        if set(declared_ids) != used_ids:
            raise ValueError(label + " predicate_ids do not exactly name its executable references")

    for part in draft.target_parts:
        check_predicate_inventory("target part " + part.part_id, part.predicate_ids, part.positive_expression)
    for record in draft.necessary_conditions:
        if record.part_id not in known_parts:
            raise ValueError("source condition refers to an unknown frozen target part")
        check_predicate_inventory(
            "necessary condition " + record.condition_id,
            record.predicate_ids,
            record.applicability,
            record.condition,
        )
        _check_quote_ids(record.source_quote_ids, catalog, policy_required=True)
    for record in draft.world_tests:
        if record.part_id not in known_parts:
            raise ValueError("source condition refers to an unknown frozen target part")
        check_predicate_inventory("world test " + record.world_id, record.predicate_ids, record.world)
        _check_quote_ids(record.source_quote_ids, catalog, policy_required=True)
    for record in draft.unresolved_interpretations:
        if record.part_id not in known_parts:
            raise ValueError("unresolved interpretation refers to an unknown frozen target part")
        _check_quote_ids(record.source_quote_ids, catalog, policy_required=True)

    # Every executable reference is named explicitly by the contract.  This keeps
    # a repair from satisfying a source test by silently redirecting an unbound atom.
    expressions = [draft.candidate_query]
    expressions += [p.positive_expression for p in draft.target_parts]
    expressions += [x for c in draft.necessary_conditions for x in (c.applicability, c.condition)]
    expressions += [w.world for w in draft.world_tests]
    used = set().union(*(refs(expression(x.model_dump(mode="json"))) for x in expressions))
    missing = used - set(symbol_to_predicate)
    if missing:
        raise ValueError("unbound executable source predicate symbols: " + ", ".join(sorted(missing)))

    # Contract creation is tied to the pre-repair parent and refuses stale symbol
    # bindings immediately.  The same check is repeated on every child release.
    parent_errors = _validate_predicate_bindings(parent, draft, parent=True)
    if parent_errors:
        raise ValueError("; ".join(parent_errors))
    return parent, draft


def _validate_predicate_bindings(candidate, draft, *, parent=False):
    declarations = {d["symbol_id"]: d for d in candidate["declarations"]}
    errors = []
    for predicate in draft.predicates:
        declaration = declarations.get(predicate.symbol_id)
        if declaration is None:
            if not parent or predicate.parent_presence == "required":
                errors.append(f"missing predicate symbol {predicate.symbol_id}")
            continue
        if declaration["role"] != predicate.role:
            errors.append(
                f"predicate {predicate.predicate_id} role changed: "
                f"{declaration['role']} != {predicate.role}"
            )
        sort = declaration["sort"] if isinstance(declaration["sort"], str) else declaration["sort"]["kind"]
        if sort != predicate.sort:
            errors.append(
                f"predicate {predicate.predicate_id} sort changed: {sort} != {predicate.sort}"
            )
    return errors


def seal_contract(public, sealed_target, parent, source_request, draft_raw):
    """Freeze source conditions before dispatching any repair author."""
    parent, draft = _validate_draft(public, sealed_target, source_request, parent, draft_raw)
    body = dict(
        format=PROTOCOL,
        public_sha256=digest(v1.RepairInput.model_validate(public).model_dump(mode="json")),
        parent_sha256=digest(parent),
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
        raise ValueError("source-condition contract seal changed")
    expected = seal_contract(public, sealed_target, parent, source_request, body["contract"])
    if expected != sealed:
        raise ValueError("source-condition contract binding changed")
    return DraftContract.model_validate(body["contract"])


def _check_record(checks, check_id, expected, result, *, nonvacuity=False):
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


def qualify(public, sealed_target, parent, source_request, sealed, candidate, *, timeout_ms=2000):
    """Check one child program against a previously sealed source contract.

    This is intentionally not a source adjudicator.  It proves only the supplied
    executable conditions against the child's own theory.
    """
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    draft = verify_contract(public, sealed_target, parent, source_request, sealed)
    candidate = _formula(candidate)
    errors = _validate_predicate_bindings(candidate, draft)
    if expression(candidate["query"]) != expression(draft.candidate_query.model_dump(mode="json")):
        errors.append("candidate query differs from the frozen source-condition query")

    checks = []
    if not errors:
        try:
            logic = v1.Logic(candidate, timeout_ms)
            _check_record(checks, "theory_consistent", "sat", logic.check(), nonvacuity=True)
            part_map = {p.part_id: p for p in draft.target_parts}
            for condition in draft.necessary_conditions:
                app = logic.term(expression(condition.applicability.model_dump(mode="json")))
                needed = logic.term(expression(condition.condition.model_dump(mode="json")))
                positive = logic.term(
                    expression(part_map[condition.part_id].positive_expression.model_dump(mode="json"))
                )
                _check_record(
                    checks,
                    "condition:" + condition.condition_id + ":applicability_nonempty",
                    "sat",
                    logic.check(app),
                    nonvacuity=True,
                )
                _check_record(
                    checks,
                    "condition:" + condition.condition_id + ":violation_rejected",
                    "unsat",
                    logic.check(app, positive, v1.z3.Not(needed)),
                )
            for world in draft.world_tests:
                assertion = logic.term(expression(world.world.model_dump(mode="json")))
                positive = logic.term(
                    expression(part_map[world.part_id].positive_expression.model_dump(mode="json"))
                )
                _check_record(
                    checks,
                    "world:" + world.world_id + ":nonempty",
                    "sat",
                    logic.check(assertion),
                    nonvacuity=True,
                )
                expected = "sat" if world.expectation == "admit_positive" else "unsat"
                _check_record(
                    checks,
                    "world:" + world.world_id + ":" + world.expectation,
                    expected,
                    logic.check(assertion, positive),
                )
        except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
            errors.append("source-condition execution failed: " + str(error))

    blocking = list(errors)
    blocking += [c["check_id"] for c in checks if not c["passed"]]
    blocking += [
        "unresolved:" + item.interpretation_id for item in draft.unresolved_interpretations
    ]
    all_solver_checks_nonvacuous = bool(checks) and all(
        c["observed"] == "sat" for c in checks if c["nonvacuity"]
    )
    if not all_solver_checks_nonvacuous:
        blocking.append("nonvacuity_check_failed")
    body = dict(
        format="source-condition-qualification-v1",
        contract_sha256=sealed["sha256"],
        candidate_sha256=digest(candidate),
        target_sha256=sealed_target["sha256"],
        source_request_sha256=source_request["request_sha256"],
        status="qualified" if not blocking else "blocked",
        solver_checks=checks,
        all_solver_checks_nonvacuous=all_solver_checks_nonvacuous,
        unresolved_interpretations=[
            item.model_dump(mode="json") for item in draft.unresolved_interpretations
        ],
        blocking_reasons=blocking,
        semantic_truth_verified=False,
        qualification=QUALIFICATION,
    )
    return {**body, "sha256": digest(body)}


def commitment_ids(sealed):
    draft = DraftContract.model_validate(sealed["contract"])
    return sorted(
        {x.commitment_id for x in (*draft.necessary_conditions, *draft.world_tests)}
    )


def condition_ids(sealed):
    draft = DraftContract.model_validate(sealed["contract"])
    return sorted(
        {x.condition_id for x in draft.necessary_conditions}
        | {x.world_id for x in draft.world_tests}
    )


def unresolved_ids(sealed):
    draft = DraftContract.model_validate(sealed["contract"])
    return sorted(x.interpretation_id for x in draft.unresolved_interpretations)


def main():
    """Small offline CLI for source-first contract authoring and replay."""
    import argparse
    from pathlib import Path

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
