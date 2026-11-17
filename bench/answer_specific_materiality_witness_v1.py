"""Source-bound Boolean countermodels for materiality, without release authority.

The graph is trusted registration input, frozen before review, not reviewer output.
Only already source-qualified case predicates can be inputs. Structural derivation
is checked with Z3; semantic correctness/completeness of source authoring is not
proved by a graph digest, citations, or this module.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

import z3
from pydantic import Field, StrictBool, model_validator

from bench import answer_specific_caveat_review_v1 as caveat
from bench import answer_specific_original_target_v353 as native
from bench import answer_specific_review as legacy

PROTOCOL = "answer-specific-primitive-materiality-model-v1"
RULE = r"^r[0-9]{3}$"


class Rule(legacy.Record):
    rule_id: str = Field(pattern=RULE)
    operator: Literal["all_of", "any_of", "not"]
    inputs: tuple[str, ...] = Field(min_length=1, max_length=64)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def arity(self) -> Rule:
        if len(set(self.inputs)) != len(self.inputs):
            raise ValueError("duplicate rule input")
        if self.operator == "not" and len(self.inputs) != 1:
            raise ValueError("not requires exactly one input")
        return self


class Graph(legacy.Record):
    primitive_fact_ids: tuple[str, ...] = Field(min_length=1, max_length=64)
    rules: tuple[Rule, ...] = Field(min_length=1, max_length=128)
    target_rule_id: str = Field(pattern=RULE)
    constraint_rule_ids: tuple[str, ...] = Field(default=(), max_length=128)
    scope: Literal["exact_frozen_target"]
    scope_reason: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)
    context_evidence_ids: tuple[str, ...] = Field(min_length=1)


class Completion(legacy.Record):
    assignments: dict[str, StrictBool]
    answer: Literal["yes", "no"]


class Witness(legacy.Record):
    varied_fact_ids: tuple[str, ...] = Field(min_length=1, max_length=8)
    completions: tuple[Completion, Completion]

    @model_validator(mode="after")
    def opposite_answers(self) -> Witness:
        if {c.answer for c in self.completions} != {"yes", "no"}:
            raise ValueError("materiality requires opposite derived answers")
        if len(set(self.varied_fact_ids)) != len(self.varied_fact_ids):
            raise ValueError("duplicate varied primitive")
        return self


def _order(graph: Graph) -> list[Rule]:
    facts = set(graph.primitive_fact_ids)
    rules = {r.rule_id: r for r in graph.rules}
    if len(facts) != len(graph.primitive_fact_ids) or len(rules) != len(graph.rules):
        raise ValueError("duplicate graph identity")
    if facts & rules.keys() or not set(graph.constraint_rule_ids) <= rules.keys():
        raise ValueError("invalid graph namespace or constraint identity")
    if len(set(graph.constraint_rule_ids)) != len(graph.constraint_rule_ids):
        raise ValueError("duplicate graph constraint")
    if graph.target_rule_id not in rules:
        raise ValueError("target must be a derived rule, never an assignable primitive")
    done: set[str] = set()
    active: set[str] = set()
    used: set[str] = set()
    order = []

    def visit(identity: str) -> None:
        if identity in facts:
            used.add(identity)
            return
        if identity in done:
            return
        if identity not in rules or identity in active:
            raise ValueError("foreign reference or cyclic materiality graph")
        active.add(identity)
        rule = rules[identity]
        for ref in rule.inputs:
            visit(ref)
        active.remove(identity)
        done.add(identity)
        order.append(rule)

    for root in (graph.target_rule_id, *graph.constraint_rule_ids):
        visit(root)
    if used != facts or done != set(rules):
        raise ValueError("unused graph predicates or rules")
    return order


def freeze_model(bundle: dict[str, Any], graph: dict[str, Any]) -> dict[str, Any]:
    """Freeze explicitly supplied source authoring; never infer a target rule.

    The caller must separately retain the returned digest as trusted registration
    input. Recomputing a digest on a reviewer-supplied graph is not admission.
    The existing source qualification admits identities, not a proof that an
    author's purported primitive is semantically atomic or the graph complete.
    """
    native.verify_proposal_bundle(bundle)
    req = bundle["requests"]["original"]
    value = Graph.model_validate(graph)
    _order(value)
    catalog = legacy._citation_map(req)
    legacy._check_evidence(catalog, value.policy_evidence_ids, allowed_sources={"policy_text"})
    legacy._check_evidence(
        catalog, value.context_evidence_ids, allowed_sources={"question", "scenario"}
    )
    source = {
        r["fact_id"]: r
        for r in req["source_facts"]
        if r["origin"] == "source_applicability_condition" and r.get("predicate_id")
    }
    if not set(value.primitive_fact_ids) <= source.keys():
        raise ValueError("primitive input must be an existing source-qualified case predicate")
    for rule in value.rules:
        legacy._check_evidence(catalog, rule.policy_evidence_ids, allowed_sources={"policy_text"})
    body = {
        "protocol": PROTOCOL,
        "source_snapshot_identity": req["source_snapshot_identity"],
        "target_sha256": legacy.digest(req["lane_literal_target"]),
        "public_sha256": legacy.digest(req["public"]),
        "primitive_catalog": [copy.deepcopy(source[f]) for f in value.primitive_fact_ids],
        "graph": value.model_dump(mode="json"),
        "source_authoring_semantics_verified": False,
        "release_authority": False,
    }
    return {**body, "model_sha256": legacy.digest(body)}


def verify_model(bundle: dict[str, Any], model: dict[str, Any], expected_sha256: str) -> Graph:
    if not isinstance(model, dict) or not isinstance(expected_sha256, str):
        raise ValueError("trusted materiality model and digest are required")
    if model.get("model_sha256") != expected_sha256:
        raise ValueError("untrusted materiality model digest")
    if freeze_model(bundle, model["graph"]) != model:
        raise ValueError("materiality model is changed or belongs to another source/target")
    return cast(Graph, Graph.model_validate(model["graph"]))


def _compile(graph: Graph, prefix: str) -> tuple[z3.Solver, dict[str, z3.BoolRef]]:
    symbols = {f: z3.Bool(prefix + f) for f in graph.primitive_fact_ids}
    solver = z3.Solver()
    solver.set(timeout=2000)
    for rule in _order(graph):
        inputs = [symbols[i] for i in rule.inputs]
        rhs = (
            z3.And(*inputs)
            if rule.operator == "all_of"
            else z3.Or(*inputs)
            if rule.operator == "any_of"
            else z3.Not(inputs[0])
        )
        symbols[rule.rule_id] = z3.Bool(prefix + rule.rule_id)
        solver.add(symbols[rule.rule_id] == rhs)
    for identity in graph.constraint_rule_ids:
        solver.add(symbols[identity])
    return solver, symbols


def check_witness(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    model: dict[str, Any],
    expected_sha256: str,
    witness: dict[str, Any],
    *,
    native_review: tuple[dict[str, Any], dict[str, Any]],
) -> dict[str, Any]:
    """Check two compatible worlds with a minimal, genuinely unknown input change.

    Assignments are hypothetical. No fact, rule, native result, or raw reply is
    modified. An invalid witness does not turn an unresolved case into a binary.
    """
    graph = verify_model(bundle, model, expected_sha256)
    value = Witness.model_validate(witness)
    nr, nv = native_review
    if nr != caveat.prepare_review_request(bundle, proposal):
        raise ValueError("foreign native materiality review")
    caveat.verify_review_result(bundle, nr, nv)
    if nv["status"] != "valid":
        raise ValueError("materiality witness needs valid native fact assessments")
    statuses = nv["review"]["fact_assessments"]
    primitives = set(graph.primitive_fact_ids)
    varied = set(value.varied_fact_ids)
    if not varied <= primitives:
        raise ValueError("only admitted primitives may vary; outcomes/rules are not inputs")
    if any(statuses[f]["status"] != "unknown" for f in varied):
        raise ValueError("an established case fact cannot be varied")
    left, right = value.completions
    if set(left.assignments) != primitives or set(right.assignments) != primitives:
        raise ValueError("each completion must assign exactly the registered primitive inputs")
    if {f for f in primitives if left.assignments[f] != right.assignments[f]} != varied:
        raise ValueError("completions change undeclared facts or fail to change a varied fact")
    for completion in value.completions:
        for f in primitives:
            state = statuses[f]["status"]
            if state in {"established_true", "established_false"}:
                if completion.assignments[f] != (state == "established_true"):
                    raise ValueError("completion contradicts an established reported fact")
        solver, symbols = _compile(graph, completion.answer + "_")
        solver.add(*(symbols[f] == v for f, v in completion.assignments.items()))
        if solver.check() != z3.sat:
            raise ValueError("completion is inconsistent or solver compatibility is unknown")
        solver.add(symbols[graph.target_rule_id] != (completion.answer == "yes"))
        if solver.check() != z3.unsat:
            raise ValueError("claimed answer is not derived by the frozen rule graph")
    # Check minimality in the same fixed hypothetical context: if any claimed
    # varied input can instead be held equal while the answers still differ,
    # that input was unnecessary. Coupled inputs can be minimal under constraints.
    ls, lvars = _compile(graph, "minimal_left_")
    rs, rvars = _compile(graph, "minimal_right_")
    for f in primitives - varied:
        ls.add(lvars[f] == left.assignments[f])
        rs.add(rvars[f] == right.assignments[f])
    for held in varied:
        solver = z3.Solver()
        solver.set(timeout=2000)
        solver.add(*ls.assertions(), *rs.assertions())
        solver.add(lvars[held] == rvars[held])
        solver.add(lvars[graph.target_rule_id] == (left.answer == "yes"))
        solver.add(rvars[graph.target_rule_id] == (right.answer == "yes"))
        if solver.check() != z3.unsat:
            raise ValueError("varied set is nonminimal or minimality could not be checked")
    return {
        "status": "valid",
        "model_sha256": expected_sha256,
        "varied_fact_ids": list(value.varied_fact_ids),
        "derived_answers": [c.answer for c in value.completions],
        "fixed_hypothetical_fact_ids": sorted(
            f for f in primitives - varied if statuses[f]["status"] == "unknown"
        ),
        "checked_scope": "two countermodels of the explicitly registered Boolean model",
        "assignments_are_hypothetical": True,
        "semantic_truth_verified": False,
        "release_authority": False,
    }
