"""Prospective compact source authoring with code-derived inventories and IDs.

This is a new input grammar, never a permissive reader for historical replies.
Semantic expressions, bindings, citations and scope choices remain authored.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import sys
from pathlib import Path
from typing import Literal

from pydantic import Field, create_model

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from bench import source_observation_profile as profile  # noqa: E402

conditions = profile.native.contracts
observations = profile.observations
Record, digest = profile.v1.Record, profile.digest
FORMAT = "compact-source-authoring-v1"


def _compact(name, model, omit=(), replace=None):
    replace = replace or {}
    return create_model(
        name,
        __base__=Record,
        **{
            key: (replace.get(key, field.annotation), copy.deepcopy(field))
            for key, field in model.model_fields.items()
            if key not in omit
        },
    )


Part = _compact("CompactTargetPart", conditions.v1_contract.TargetPartBinding, ("predicate_ids",))
Condition = _compact(
    "CompactNecessaryCondition", conditions.v1_contract.NecessaryCondition, ("predicate_ids",)
)
World = _compact("CompactSourceWorld", conditions.v1_contract.WorldTest, ("predicate_ids",))
Alternative = _compact(
    "CompactInterpretationAlternative", conditions.InterpretationAlternative, ("predicate_ids",)
)
Alternatives = _compact(
    "CompactAlternativesRestriction",
    conditions.EnumeratedAlternativesRestriction,
    replace={"alternatives": tuple[Alternative, ...]},
)
Issue = _compact(
    "CompactSourceIssue",
    conditions.SourceIssue,
    replace={
        "restriction": conditions.AdditionalNecessaryConditionRestriction | Alternatives | None
    },
)
RuleDraft = _compact(
    "CompactRuleDraft",
    conditions.DraftContract,
    replace={
        "target_parts": tuple[Part, ...],
        "necessary_conditions": tuple[Condition, ...],
        "world_tests": tuple[World, ...],
        "source_issues": tuple[Issue, ...],
    },
)
Observation = _compact(
    "CompactObservationCheck", observations.ObservationCheck, ("check_id", "predicate_ids")
)


class Uncertainty(Record):
    symbol_ids: tuple[str, ...] = Field(min_length=1)
    missingness: Literal["not_supplied", "conflicting_reports"] | None = None
    source_quote_ids: tuple[str, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


ObservationDraft = _compact(
    "CompactObservationDraft",
    observations.DraftObservationContract,
    replace={
        "observation_checks": tuple[Observation, ...],
        "required_uncertainties": tuple[Uncertainty, ...],
    },
)


class ScopeReview(Record):
    observation_index: int = Field(strict=True, ge=0)
    reason: str = Field(min_length=1)


class SourceDraft(Record):
    format: Literal["compact-source-authoring-v1"]
    rule_draft: RuleDraft
    observation_draft: ObservationDraft
    scope_reviews: tuple[ScopeReview, ...] = ()


def source_identity():
    return dict(
        profile=profile.source_identity(),
        materializer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )


def _bindings(predicates):
    ids = [p["predicate_id"] for p in predicates]
    symbols = [p["symbol_id"] for p in predicates]
    if len(ids) != len(set(ids)) or len(symbols) != len(set(symbols)):
        raise ValueError("duplicate predicate identity or symbol binding")
    return {p["symbol_id"]: p for p in predicates}


def materialize(public, target, parent, source_request, raw):
    compact = SourceDraft.model_validate(raw)
    value = compact.model_dump(mode="json")
    rule, obs = copy.deepcopy(value["rule_draft"]), copy.deepcopy(value["observation_draft"])
    tables = [_bindings(rule["predicates"]), _bindings(obs["predicates"])]
    inventories, names = [], []
    # Type probes contain declarations only; candidate-authored rules are irrelevant.
    probe = copy.deepcopy(profile.v1._formula(parent))
    probe.update(
        rules=[], premise=dict(op="bool", bool_value=True), query=dict(op="bool", bool_value=True)
    )
    logic = profile.v1.Logic(probe, 2000)

    def inventory(entry, expressions, bindings, path, factual=False):
        used = set()
        for expression in expressions:
            used |= profile.v1.refs(expression)
            if not used <= set(bindings):
                raise ValueError("unknown executable source symbol: " + path)
            if not profile.v1.z3.is_bool(logic.term(expression)):
                raise ValueError("source check must be Boolean: " + path)
        if not used <= set(bindings):
            raise ValueError("unknown executable source symbol: " + path)
        if factual and any(bindings[s]["role"] != "fact" for s in used):
            raise ValueError("source circumstances must use primitive facts: " + path)
        entry["predicate_ids"] = sorted(bindings[s]["predicate_id"] for s in used)
        inventories.append(dict(path=path, predicate_ids=entry["predicate_ids"]))

    for i, part in enumerate(rule["target_parts"]):
        inventory(part, [part["positive_expression"]], tables[0], f"target_parts/{i}")
    for i, condition in enumerate(rule["necessary_conditions"]):
        inventory(
            condition,
            [condition["applicability"], condition["condition"]],
            tables[0],
            f"necessary_conditions/{i}",
            factual=True,
        )
    for i, world in enumerate(rule["world_tests"]):
        inventory(world, [world["world"]], tables[0], f"world_tests/{i}", factual=True)
    for i, issue in enumerate(rule["source_issues"]):
        restriction = issue.get("restriction")
        if restriction and restriction["kind"] == "enumerated_alternatives":
            for j, alternative in enumerate(restriction["alternatives"]):
                inventory(
                    alternative,
                    [alternative["assumption"]],
                    tables[0],
                    f"source_issues/{i}/alternatives/{j}",
                    factual=True,
                )
    for i, check in enumerate(obs["observation_checks"]):
        check["check_id"] = f"obs_{i:04d}"
        inventory(check, [check["expression"]], tables[1], f"observation_checks/{i}", factual=True)
        names.append(dict(path=f"observation_checks/{i}", check_id=check["check_id"]))
    for i, unknown in enumerate(obs["required_uncertainties"]):
        symbols = unknown.pop("symbol_ids")
        if len(symbols) != len(set(symbols)) or not set(symbols) <= set(tables[1]):
            raise ValueError("duplicate or unknown primitive uncertainty symbol")
        if any(tables[1][s]["role"] != "fact" for s in symbols):
            raise ValueError("uncertainties must name primitive facts")
        unknown["predicate_ids"] = sorted(tables[1][s]["predicate_id"] for s in symbols)
        unknown["check_id"] = f"unc_{i:04d}"
        names.append(dict(path=f"required_uncertainties/{i}", check_id=unknown["check_id"]))
    scope = []
    for review in compact.scope_reviews:
        if review.observation_index >= len(obs["observation_checks"]):
            raise ValueError("supplementary scope index is outside observation checks")
        scope.append(
            dict(
                check_id=obs["observation_checks"][review.observation_index]["check_id"],
                reason=review.reason,
            )
        )
    # Existing strict models and sealers remain the admission authority.
    rule = conditions.DraftContract.model_validate(rule).model_dump(mode="json")
    obs = observations.DraftObservationContract.model_validate(obs).model_dump(mode="json")
    sealed_rule = conditions.seal_contract(public, target, parent, source_request, rule)
    sealed_obs = observations.seal_contract(public, target, parent, source_request, obs)
    profile.seal_profile(public, target, parent, sealed_rule, sealed_obs, scope)
    receipt = dict(
        format=FORMAT,
        source_identity=source_identity(),
        compact_sha256=digest(value),
        public_sha256=digest(public),
        target_sha256=target["sha256"],
        source_request_sha256=source_request["request_sha256"],
        rule_draft_sha256=digest(rule),
        observation_draft_sha256=digest(obs),
        scope_reviews_sha256=digest(scope),
        derived_inventories=inventories,
        generated_check_ids=names,
        model_calls=0,
        qualification="Derived syntactic metadata only; semantic source interpretation remains fallible.",
    )
    return dict(
        rule_draft=rule,
        observation_draft=obs,
        scope_reviews=scope,
        receipt={**receipt, "sha256": digest(receipt)},
    )


def verify_materialization(public, target, parent, source_request, raw, materialized):
    if materialize(public, target, parent, source_request, raw) != materialized:
        raise ValueError("compact source materialization differs from replay")


def materialize_bytes(public, target, parent, source_request, raw):
    """Bind the actual first response bytes as well as the validated typed value."""
    result = materialize(public, target, parent, source_request, profile.v1._decode(raw))
    receipt = result["receipt"]
    receipt.pop("sha256")
    receipt["raw_response_sha256"] = hashlib.sha256(raw).hexdigest()
    receipt["sha256"] = digest(receipt)
    return result


def verify_materialization_bytes(public, target, parent, source_request, raw, materialized):
    if materialize_bytes(public, target, parent, source_request, raw) != materialized:
        raise ValueError("compact source byte materialization differs from replay")


def from_strict_drafts(rule_raw, observation_raw, scope_reviews=()):
    """Explicit offline migration helper; never use as a historical reply decoder."""
    rule, obs = copy.deepcopy(rule_raw), copy.deepcopy(observation_raw)
    for section in ("target_parts", "necessary_conditions", "world_tests"):
        for entry in rule.get(section, []):
            entry.pop("predicate_ids", None)
    for issue in rule.get("source_issues", []):
        restriction = issue.get("restriction")
        if restriction and restriction["kind"] == "enumerated_alternatives":
            for alternative in restriction["alternatives"]:
                alternative.pop("predicate_ids", None)
    bindings = {p["predicate_id"]: p["symbol_id"] for p in obs["predicates"]}
    index = {check["check_id"]: i for i, check in enumerate(obs["observation_checks"])}
    scope = [
        dict(observation_index=index[r["check_id"]], reason=r["reason"]) for r in scope_reviews
    ]
    for check in obs["observation_checks"]:
        check.pop("check_id")
        check.pop("predicate_ids")
    for unknown in obs["required_uncertainties"]:
        unknown.pop("check_id")
        unknown["symbol_ids"] = [bindings[pid] for pid in unknown.pop("predicate_ids")]
    return dict(format=FORMAT, rule_draft=rule, observation_draft=obs, scope_reviews=scope)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", action="store_true")
    for option in ("public", "target", "parent", "source-request", "response", "out"):
        parser.add_argument("--" + option, type=Path)
    args = parser.parse_args()
    if args.schema:
        print(profile.canonical(SourceDraft.model_json_schema()).decode())
        return
    if any(
        getattr(args, x) is None
        for x in ("public", "target", "parent", "source_request", "response", "out")
    ):
        parser.error("materialization requires all six input/output paths")
    if args.out.exists():
        raise ValueError("materialization output must be new")
    result = materialize_bytes(
        profile._read(args.public),
        profile._read(args.target),
        profile._read(args.parent),
        profile._read(args.source_request),
        args.response.read_bytes(),
    )
    profile.v1._write(args.out, profile.canonical(result))


if __name__ == "__main__":
    main()
