"""Frozen source-owned observation qualification for repaired policy programs.

This module is deliberately separate from ``source_condition_contract``.  The
source-condition contract checks rules with scenario observations omitted so
that universal commitments and exception worlds can be tested counterfactually.
This contract checks the scenario observation ledger itself.  Both contracts are
fallible, cited source interpretations; neither proves English meaning.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from bench import commitment_repair_v39 as repair  # noqa: E402
from bench import source_condition_contract as conditions  # noqa: E402
from bench import source_fidelity_review_v3 as review  # noqa: E402

v1 = repair.v1
Record, Expr = v1.Record, v1.Expr
digest, expression = repair.digest, v1.expression
PROTOCOL = "frozen-source-observation-contract-v1"
QUALIFICATION = (
    "Fallible cited source-observation hypothesis; checks establish fidelity to "
    "this frozen observation contract, not the truth of its English interpretation."
)
Expectation = Literal["entailed", "undetermined"]
Uncertainty = TypeAdapter(repair.core.Uncertainty)


class ObservationCheck(Record):
    check_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    expression: Expr
    expectation: Expectation
    predicate_ids: tuple[str, ...] = Field(min_length=1)
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class RequiredPrimitiveUncertainty(Record):
    check_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    predicate_ids: tuple[str, ...] = Field(min_length=1)
    missingness: Literal["not_supplied", "conflicting_reports"] | None = None
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class DraftObservationContract(Record):
    predicates: tuple[conditions.PredicateBinding, ...] = Field(min_length=1)
    observation_checks: tuple[ObservationCheck, ...] = ()
    required_uncertainties: tuple[RequiredPrimitiveUncertainty, ...] = ()
    source_interpretation: str = Field(min_length=1)

    @model_validator(mode="after")
    def identities(self):
        def unique(values, label):
            if len(values) != len(set(values)):
                raise ValueError("duplicate " + label)

        unique([p.predicate_id for p in self.predicates], "predicate identity")
        unique([p.symbol_id for p in self.predicates], "predicate symbol binding")
        unique([c.check_id for c in self.observation_checks], "observation check")
        unique([c.check_id for c in self.required_uncertainties], "uncertainty check")
        if set(c.check_id for c in self.observation_checks) & set(
            c.check_id for c in self.required_uncertainties
        ):
            raise ValueError("observation and uncertainty check identities overlap")
        if not self.observation_checks and not self.required_uncertainties:
            raise ValueError("observation contract needs at least one executable check")
        return self


def _catalog(source_request):
    return {entry["citation_id"]: entry for entry in source_request["citation_catalog"]}


def _check_source_owned(ids, catalog):
    conditions._check_quote_ids(ids, catalog)
    if not any(catalog[q]["source"] in {"scenario", "question"} for q in ids):
        raise ValueError("source-observation check needs scenario/question evidence")


def _validate_draft(public, sealed_target, source_request, parent, draft_raw):
    conditions._verify_source_request(public, sealed_target, source_request)
    conditions.evaluation.verify_target(public, sealed_target)
    parent = conditions._formula(parent)
    draft = DraftObservationContract.model_validate(draft_raw)
    catalog = _catalog(source_request)
    predicates = {p.predicate_id: p for p in draft.predicates}
    symbol_to_predicate = {p.symbol_id: p.predicate_id for p in draft.predicates}

    for predicate in draft.predicates:
        conditions._check_quote_ids(predicate.source_quote_ids, catalog)

    def check_inventory(label, declared_ids, values):
        if len(declared_ids) != len(set(declared_ids)):
            raise ValueError("duplicate predicate identity in " + label)
        if not set(declared_ids) <= set(predicates):
            raise ValueError(label + " refers to an unknown predicate binding")
        used_symbols = v1.refs(expression(values.model_dump(mode="json")))
        used_ids = {symbol_to_predicate[s] for s in used_symbols if s in symbol_to_predicate}
        if set(declared_ids) != used_ids:
            raise ValueError(label + " predicate_ids do not exactly name its executable references")

    for check in draft.observation_checks:
        check_inventory("observation check " + check.check_id, check.predicate_ids, check.expression)
        _check_source_owned(check.source_quote_ids, catalog)
    for check in draft.required_uncertainties:
        if len(check.predicate_ids) != len(set(check.predicate_ids)):
            raise ValueError("duplicate predicate identity in uncertainty check " + check.check_id)
        if not set(check.predicate_ids) <= set(predicates):
            raise ValueError("uncertainty check refers to an unknown predicate binding")
        _check_source_owned(check.source_quote_ids, catalog)

    used = set().union(
        *(v1.refs(expression(c.expression.model_dump(mode="json"))) for c in draft.observation_checks),
        *(
            {p.symbol_id for p in draft.predicates if p.predicate_id in c.predicate_ids}
            for c in draft.required_uncertainties
        ),
    )
    missing = used - set(symbol_to_predicate)
    if missing:
        raise ValueError(
            "unbound executable source-observation predicate symbols: "
            + ", ".join(sorted(missing))
        )
    errors = conditions._validate_predicate_bindings(parent, draft, parent=True)
    if errors:
        raise ValueError("; ".join(errors))
    return parent, draft


def seal_contract(public, sealed_target, parent, source_request, draft_raw):
    parent, draft = _validate_draft(public, sealed_target, source_request, parent, draft_raw)
    normalized_public = v1.RepairInput.model_validate(public).model_dump(mode="json")
    body = dict(
        format=PROTOCOL,
        public_sha256=digest(normalized_public),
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
        raise ValueError("source-observation contract seal changed")
    expected = seal_contract(public, sealed_target, parent, source_request, body["contract"])
    if expected != sealed:
        raise ValueError("source-observation contract binding changed")
    return DraftObservationContract.model_validate(body["contract"])


def _solver_check(checks, check_id, expected, result, *, nonvacuity=False):
    status = result.get("status")
    passed = status == expected
    checks.append(
        dict(
            check_id=check_id,
            kind="solver",
            expected=expected,
            observed=status,
            passed=passed,
            nonvacuity=nonvacuity,
        )
    )
    return passed


def _structural_check(checks, check_id, passed, *, observed):
    checks.append(
        dict(
            check_id=check_id,
            kind="structural",
            expected=True,
            observed=observed,
            passed=bool(passed),
            nonvacuity=False,
        )
    )
    return bool(passed)


def _probe_formula(candidate):
    probe = copy.deepcopy(candidate)
    probe["rules"] = []
    probe["premise"] = dict(op="bool", bool_value=True)
    probe["query"] = dict(op="bool", bool_value=True)
    return probe


def normalize_observations(observations):
    """Read authored facts or the exact native projection of external facts.

    V3.9 omits the authoring-only origin tag from its validated Observation
    records. Restore that tag in the derived ledger, preserving assertions,
    evidence and interpretation. An explicit origin is always validated as-is.
    """
    normalized = []
    for item in observations:
        if "origin" in item:
            fact = repair.core.Fact.model_validate(item)
        else:
            projected = repair.v31.Observation.model_validate(item)
            fact = repair.core.Fact.model_validate(
                dict(origin="external_fact", **projected.model_dump(mode="json"))
            )
        normalized.append(fact.model_dump(mode="json"))
    return normalized


def qualify(
    public,
    sealed_target,
    parent,
    source_request,
    sealed,
    candidate,
    observations,
    uncertainties,
    *,
    timeout_ms=2000,
):
    """Qualify source-owned observations without using policy rules as evidence."""
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    draft = verify_contract(public, sealed_target, parent, source_request, sealed)
    candidate = conditions._formula(candidate)
    errors = conditions._validate_predicate_bindings(candidate, draft)

    try:
        normalized_observations = normalize_observations(observations)
        repair.base.resolve_quotes(public, normalized_observations)
        normalized_uncertainties = [
            Uncertainty.validate_python(item).model_dump(mode="json") for item in uncertainties
        ]
    except (KeyError, TypeError, ValueError) as error:
        errors.append("source-observation input validation failed: " + str(error))
        normalized_observations, normalized_uncertainties = [], []

    checks = []
    if not errors:
        try:
            logic = v1.Logic(_probe_formula(candidate), timeout_ms)
            observed = [logic.term(item["assertion"]) for item in normalized_observations]
            _solver_check(
                checks,
                "observation_ledger_consistent",
                "sat",
                logic.check(*observed, rules=False),
                nonvacuity=True,
            )
            for check in draft.observation_checks:
                term = logic.term(expression(check.expression.model_dump(mode="json")))
                if check.expectation == "entailed":
                    _solver_check(
                        checks,
                        "observation:" + check.check_id + ":entailed",
                        "unsat",
                        logic.check(*observed, v1.z3.Not(term), rules=False),
                    )
                else:
                    _solver_check(
                        checks,
                        "observation:" + check.check_id + ":positive_possible",
                        "sat",
                        logic.check(*observed, term, rules=False),
                        nonvacuity=True,
                    )
                    _solver_check(
                        checks,
                        "observation:" + check.check_id + ":negative_possible",
                        "sat",
                        logic.check(*observed, v1.z3.Not(term), rules=False),
                        nonvacuity=True,
                    )

            predicate_map = {p.predicate_id: p for p in draft.predicates}
            primitive = [u for u in normalized_uncertainties if u.get("kind") == "primitive_fact"]
            for check in draft.required_uncertainties:
                required_symbols = {
                    predicate_map[predicate_id].symbol_id for predicate_id in check.predicate_ids
                }
                matches = [
                    u
                    for u in primitive
                    if required_symbols <= set(u.get("affected_symbol_ids", []))
                    and (check.missingness is None or u.get("missingness") == check.missingness)
                ]
                _structural_check(
                    checks,
                    "uncertainty:" + check.check_id + ":represented",
                    bool(matches),
                    observed=sorted(u.get("uncertainty_id", "") for u in matches),
                )
        except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
            errors.append("source-observation execution failed: " + str(error))

    blocking = list(errors)
    blocking += [c["check_id"] for c in checks if not c["passed"]]
    all_solver_checks_nonvacuous = bool(checks) and all(
        c["observed"] == "sat" for c in checks if c["kind"] == "solver" and c["nonvacuity"]
    )
    if not all_solver_checks_nonvacuous:
        blocking.append("nonvacuity_check_failed")
    body = dict(
        format="source-observation-qualification-v1",
        contract_sha256=sealed["sha256"],
        candidate_sha256=digest(candidate),
        observations_sha256=digest(normalized_observations),
        uncertainties_sha256=digest(normalized_uncertainties),
        target_sha256=sealed_target["sha256"],
        source_request_sha256=source_request["request_sha256"],
        status="qualified" if not blocking else "blocked",
        checks=checks,
        all_solver_checks_nonvacuous=all_solver_checks_nonvacuous,
        blocking_reasons=blocking,
        semantic_truth_verified=False,
        qualification=QUALIFICATION,
    )
    return {**body, "sha256": digest(body)}


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("seal")
    for name in ("public", "target", "parent", "draft", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    p = sub.add_parser("qualify")
    for name in (
        "public",
        "target",
        "parent",
        "source-contract",
        "candidate",
        "observations",
        "uncertainties",
        "out",
    ):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--timeout-ms", type=int, default=2000)
    args = parser.parse_args()

    public = v1._decode(args.public.read_bytes())
    target = v1._decode(args.target.read_bytes())
    parent = v1._decode(args.parent.read_bytes())
    source = review.source_request(public, target)
    if args.command == "seal":
        draft = v1._decode(args.draft.read_bytes())
        result = seal_contract(public, target, parent, source, draft)
    else:
        sealed = v1._decode(args.source_contract.read_bytes())
        candidate = v1._decode(args.candidate.read_bytes())
        observations = v1._decode(args.observations.read_bytes())
        uncertainties = v1._decode(args.uncertainties.read_bytes())
        result = qualify(
            public,
            target,
            parent,
            source,
            sealed,
            candidate,
            observations,
            uncertainties,
            timeout_ms=args.timeout_ms,
        )
    v1._write(args.out, v1.canonical(result))


if __name__ == "__main__":
    main()
