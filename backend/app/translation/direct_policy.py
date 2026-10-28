"""A shared source theory, a question binding and primitive observations.

This frontend reuses the existing signed SourceRule, typed target and answer
kernel. It has no catalog/plan/program copies of the same source meaning.
Quotes and type checks constrain proposals; they do not certify English fidelity.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.dsl.ast import Expr, ExprOp
from app.translation.conditional_answers import RouteLogic, decide_compiled
from app.translation.decision import (
    Citation,
    DecisionIssue,
    DecisionSymbol,
    Goal,
    PublicInput,
    Record,
    Situation,
    SourceGap,
    SourceRule,
    Theory,
    _literal,
    build_module,
    fingerprint,
    refs,
)
from app.translation.route_compiler import (
    CompiledRoutes,
    _validate_target,
    all_of,
    identity,
    negate,
    validate_route_goal,
)
from app.translation.route_models import RouteGoal, TargetIdentity


class DocumentGap(Record):
    gap_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    evidence: Citation
    reason: str = Field(min_length=1)
    # None means unknown scope, never "irrelevant". A nonempty list is an
    # explicit source interpretation claiming complete affected target scope.
    affected_targets: tuple[str, ...] | None = None
    scope_evidence: tuple[Citation, ...] = ()
    applies_when: Expr | None = None

    @model_validator(mode="after")
    def scoped(self):
        if self.affected_targets is not None and (
            not self.affected_targets or not self.scope_evidence
        ):
            raise ValueError("known gap scope needs nonempty targets and source evidence")
        if self.applies_when is not None and not self.scope_evidence:
            raise ValueError("factual gap scope needs source evidence")
        return self


class DocumentPolicy(Record):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    symbols: tuple[DecisionSymbol, ...] = ()
    targets: tuple[TargetIdentity, ...] = ()
    rules: tuple[SourceRule, ...] = ()
    gaps: tuple[DocumentGap, ...] = ()
    diagnostics: tuple[DecisionIssue, ...] = ()
    interpretation: str = Field(min_length=1)


class QuestionProposal(Record):
    status: Literal["supported", "missing_target", "unsupported"]
    goal: RouteGoal | None = None
    evidence: tuple[Citation, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    missing_target: TargetIdentity | None = None

    @model_validator(mode="after")
    def missing_identity(self):
        if (self.status == "missing_target") != (self.missing_target is not None):
            raise ValueError("only missing_target status requires a proposed typed target identity")
        return self


def source_hash(text):
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def _unique(values, field):
    result = {getattr(v, field): v for v in values}
    if len(result) != len(values):
        raise ValueError("duplicate " + field)
    return result


def _rename(expr):
    # Typed permissions use signed heads, not legacy may_/must_not_ ID guesses.
    # Alpha-renaming prevents spelling of a proposal ID from adding modal axioms.
    changes = {"symbol_id": "v_" + expr.symbol_id} if expr.symbol_id else {}
    for name in ("arg", "left", "right", "antecedent", "consequent"):
        if getattr(expr, name) is not None:
            changes[name] = _rename(getattr(expr, name))
    if expr.args:
        changes["args"] = tuple(_rename(a) for a in expr.args)
    return expr.model_copy(update=changes)


def _issue(issue):
    return issue.model_copy(update={"symbols": tuple("v_" + s for s in issue.symbols)})


def _symbols(policy):
    return tuple(s.model_copy(update={"symbol_id": "v_" + s.symbol_id}) for s in policy.symbols)


def _kernel_rules(policy):
    """Attach shared necessary restrictions to sufficient normative grants.

    Every original necessary constraint remains. No failed open grant becomes
    a negative rule. Exceptions already occur in the ONE condition expression;
    this compiler never guesses or negates an English exception a second time.
    """
    by_id = {s.symbol_id: s for s in policy.symbols}
    requirements = {}
    for r in policy.rules:
        if r.relation in ("necessary", "equivalent") and by_id[_literal(r.head)].kind != "fact":
            requirements.setdefault(fingerprint(r.head), []).append(r)
    result = []
    for r in policy.rules:
        condition, evidence = r.condition, r.evidence
        head = r.head
        if (
            r.relation == "equivalent"
            and by_id[_literal(head)].kind == "fact"
            and head.op == ExprOp.NOT
        ):
            # Exact Boolean equivalence: (C <=> not F) == (not C <=> F).
            condition, head = negate(condition), head.arg
        if r.relation == "sufficient" and by_id[_literal(r.head)].kind != "fact":
            necessary = requirements.get(fingerprint(r.head), ())
            condition = all_of((condition, *(n.condition for n in necessary)))
            evidence = tuple(
                dict.fromkeys((*evidence, *(c for n in necessary for c in n.evidence)))
            )
        result.append(
            r.model_copy(
                update={
                    "condition": _rename(condition),
                    "head": _rename(head),
                    "evidence": evidence,
                }
            )
        )
    # A SOURCE-FORCED prohibition excludes a duty for the same typed act.
    # Merely failing to prove permission is not a prohibition. In particular,
    # this does not add obligation=>permission or infer a ban from silence.
    targets = {t.symbol_id: t for t in policy.targets}
    taken = {r.rule_id for r in result}
    for r in tuple(result):
        sid = _literal(r.head)[2:]
        if (
            r.relation not in ("sufficient", "equivalent")
            or r.head.op != ExprOp.NOT
            or by_id[sid].kind != "permission"
        ):
            continue
        target = targets[sid]
        for other in policy.targets:
            if other.level != "obligation" or (other.actor, other.action, other.object) != (
                target.actor,
                target.action,
                target.object,
            ):
                continue
            rid = "coherence_" + r.rule_id + "_" + other.symbol_id
            while rid in taken:
                rid += "_"
            taken.add(rid)
            result.append(
                SourceRule(
                    rule_id=rid,
                    relation="sufficient",
                    condition=r.condition,
                    head=negate(Expr.ref("v_" + other.symbol_id)),
                    evidence=r.evidence,
                    interpretation="Typed coherence: source-forced prohibition excludes a duty for the same act.",
                )
            )
    return tuple(result)


def _source_module(text, policy):
    by_id = {s.symbol_id: s for s in policy.symbols}
    # Validate without a question, scenario, evaluator or invented domain rule.
    question = "Structural source validation"
    dummy_id = "validation_placeholder"
    while dummy_id in by_id:
        dummy_id += "_"
    dummy = DecisionSymbol(
        symbol_id=dummy_id,
        kind="fact",
        description="validation placeholder",
        actor="validator",
        object="validation",
    )
    goal = Goal(
        symbols=(dummy,),
        query=Expr.ref(dummy_id),
        question_evidence=(Citation(start=0, end=len(question), quote=question),),
        interpretation=question,
    )
    theory = Theory(
        symbols=_symbols(policy),
        rules=_kernel_rules(policy),
        gaps=tuple(
            SourceGap(
                evidence=g.evidence,
                reason=g.reason,
                affects_query=True,
                applies_when=_rename(g.applies_when) if g.applies_when is not None else None,
                scope_evidence=g.scope_evidence,
            )
            for g in policy.gaps
        ),
        diagnostics=tuple(_issue(d) for d in policy.diagnostics),
    )
    public = PublicInput(policy_text=text, question=question, scenario="")
    return build_module(public, goal, theory)


def source_fitness(text, policy, *, timeout_ms=2000, limit=128):
    """Source-only feasibility diagnostics; no answer or scenario is consulted.

    A dead condition is a review finding to inspect, not permission to reverse
    a literal or remove a source restriction. Final proofs keep every rule.
    """
    import z3

    from app.compiler.z3_compiler import compile_expr, compile_policy

    compiled = compile_policy(_source_module(text, policy))
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(*compiled.all_constraints, *compiled.activations.values())
    full_status = str(solver.check())
    entries = []
    sufficient = [r for r in _kernel_rules(policy) if r.relation in ("sufficient", "equivalent")]
    for r in sufficient[:limit]:
        solver.push()
        solver.add(compile_expr(r.condition, compiled.context))
        status = str(solver.check())
        solver.pop()
        if status != "sat":
            entries.append(
                {
                    "rule_id": r.rule_id,
                    "condition_with_full_source": status,
                    "condition": r.condition.model_dump(mode="json"),
                }
            )
    return {
        "full_source_consistency": full_status,
        "conditions_needing_review": entries,
        "conditions_checked": min(limit, len(sufficient)),
        "truncated": len(sufficient) > limit,
        "qualification": "Feasibility diagnostics, not English-source certification or an answer gate.",
    }


def validate_policy(text, response):
    policy = DocumentPolicy.model_validate(response)
    if policy.source_sha256 != source_hash(text):
        raise ValueError("policy is bound to a different complete document")
    by_id = _unique(policy.symbols, "symbol_id")
    targets = _unique(policy.targets, "symbol_id")
    _unique(policy.rules, "rule_id")
    _unique(policy.gaps, "gap_id")
    meanings = set()
    for target in policy.targets:
        _validate_target(target, by_id)
        meaning = (target.actor, target.action, target.object, target.level)
        if meaning in meanings:
            raise ValueError("two target IDs repeat the same typed identity; use signed heads")
        meanings.add(meaning)
    if any(s.kind != "fact" and s.symbol_id not in targets for s in policy.symbols):
        raise ValueError("every normative symbol needs an actor/action/object/level target")
    factual = {s.symbol_id for s in policy.symbols if s.kind == "fact"}
    heads = set()
    for r in policy.rules:
        head = _literal(r.head)
        heads.add(head)
        if head not in targets:
            raise ValueError("every source head needs a typed target")
        if not refs(r.condition) <= factual:
            raise ValueError("source conditions must be factual, never normative conclusions")
    for gap in policy.gaps:
        gap.evidence.check(text)
        for c in gap.scope_evidence:
            c.check(text)
        if gap.affected_targets is not None and (
            len(set(gap.affected_targets)) != len(gap.affected_targets)
            or not set(gap.affected_targets) <= targets.keys()
        ):
            raise ValueError("gap scope names duplicate or undeclared targets")
        if gap.applies_when is not None and (
            not refs(gap.applies_when) or not refs(gap.applies_when) <= factual - heads
        ):
            raise ValueError("gap factual scope must use primitive facts")
    _source_module(text, policy)
    # Definition cycles would turn observations into ungrounded circular facts.
    definitions = {
        _literal(r.head): r
        for r in policy.rules
        if r.relation == "equivalent" and by_id[_literal(r.head)].kind == "fact"
    }
    if len(definitions) != sum(
        r.relation == "equivalent" and by_id[_literal(r.head)].kind == "fact" for r in policy.rules
    ):
        raise ValueError("a factual definition needs a single explicit equivalence")
    visiting, done = set(), set()

    def visit(sid):
        if sid in visiting:
            raise ValueError("cycle in factual definitions")
        if sid in done:
            return
        visiting.add(sid)
        for dependency in refs(definitions[sid].condition) & definitions.keys():
            visit(dependency)
        visiting.remove(sid)
        done.add(sid)

    for sid in definitions:
        visit(sid)
    return policy


def validate_question(public, policy, response, *, answer_mode):
    proposal = QuestionProposal.model_validate(response)
    for c in proposal.evidence:
        c.check(public.question)
    if proposal.status != "supported":
        if proposal.goal is not None:
            raise ValueError("unsupported questions must not smuggle a usable goal")
        return proposal
    if proposal.goal is None:
        raise ValueError("supported question needs a typed goal")
    goal = proposal.goal
    if goal.contract.answer_mode != answer_mode:
        raise ValueError("question changed the requested answer mode")
    validate_route_goal(public, goal)
    by_id = {s.symbol_id: s for s in policy.symbols}
    targets = {t.symbol_id: t for t in policy.targets}
    for s in goal.symbols:
        if by_id.get(s.symbol_id) != s:
            raise ValueError("question cannot invent or redefine source symbols")
    for t in goal.contract.targets:
        if targets.get(t.symbol_id) != identity(t):
            raise ValueError("question cannot change source actor/action/object/decision level")
    return proposal


def primitive_cards(policy, query_symbols=()):
    heads = {_literal(r.head) for r in policy.rules}
    used = set(query_symbols)
    used |= set().union(*(refs(r.condition) for r in policy.rules))
    used |= set().union(*(refs(g.applies_when) for g in policy.gaps if g.applies_when is not None))
    return tuple(
        s
        for s in policy.symbols
        if s.kind == "fact" and s.symbol_id not in heads and s.symbol_id in used
    )


def _binding(public, policy, question):
    goal = question.goal
    selected = refs(goal.query)
    by_id = {s.symbol_id: s for s in policy.symbols}
    # Undirected dependency closure is conservative for gaps: it includes
    # shared facts and both implication directions, including negatives.
    relevant = set(selected)
    while True:
        before = len(relevant)
        for r in policy.rules:
            used = refs(r.condition) | refs(r.head)
            if relevant & used:
                relevant |= used
        if len(relevant) == before:
            break
    gaps = tuple(
        SourceGap(
            evidence=g.evidence,
            reason=g.reason,
            affects_query=g.affected_targets is None or bool(relevant & set(g.affected_targets)),
            applies_when=_rename(g.applies_when) if g.applies_when is not None else None,
            scope_evidence=g.scope_evidence,
        )
        for g in policy.gaps
    )
    renamed_goal = goal.model_copy(
        update={
            "symbols": tuple(
                by_id[s].model_copy(update={"symbol_id": "v_" + s}) for s in sorted(selected)
            ),
            "query": _rename(goal.query),
            "diagnostics": tuple(_issue(d) for d in goal.diagnostics),
            "contract": goal.contract.model_copy(
                update={
                    "targets": tuple(
                        t.model_copy(update={"symbol_id": "v_" + t.symbol_id})
                        for t in goal.contract.targets
                    )
                }
            ),
        }
    )
    theory = Theory(
        symbols=tuple(s for s in _symbols(policy) if s.symbol_id[2:] not in selected),
        rules=_kernel_rules(policy),
        gaps=gaps,
        diagnostics=tuple(_issue(d) for d in policy.diagnostics),
    )
    build_module(public, renamed_goal, theory)
    return renamed_goal, theory, sorted(relevant)


def decide_document(public, policy, question, situation, *, timeout_ms=2000):
    if question.status != "supported":
        return {
            "status": "ABSTAIN",
            "answer": "abstain",
            "stop": question.status,
            "reason": question.reason,
            "policy_sha256": fingerprint(policy),
        }
    allowed = {s.symbol_id for s in primitive_cards(policy, refs(question.goal.query))}
    for observation in situation.observations:
        if not refs(observation.assertion) <= allowed:
            raise ValueError("observations may assert requested primitive facts only")
    goal, theory, relevant = _binding(public, policy, question)
    renamed = situation.model_copy(
        update={
            "observations": tuple(
                o.model_copy(update={"assertion": _rename(o.assertion)})
                for o in situation.observations
            ),
            "diagnostics": tuple(_issue(d) for d in situation.diagnostics),
        }
    )
    supports = []
    # Expand only explicit factual equivalences for presentation of primitive
    # branch conditions. The original full theory remains the proof authority.
    definitions = {
        r.head.symbol_id: r
        for r in theory.rules
        if r.relation == "equivalent"
        and r.head.op == ExprOp.REF
        and next(s for s in policy.symbols if "v_" + s.symbol_id == r.head.symbol_id).kind == "fact"
    }

    def expand(expr, depth=0):
        if depth > 128:
            raise ValueError("factual support expansion exceeds 128 levels")
        if expr.op == ExprOp.REF and expr.symbol_id in definitions:
            definition = definitions[expr.symbol_id]
            value, evidence, rule_ids, size = expand(definition.condition, depth + 1)
            return value, (*definition.evidence, *evidence), (definition.rule_id, *rule_ids), size
        changes, evidence, rule_ids, size = {}, [], [], 1
        for name in ("arg", "left", "right", "antecedent", "consequent"):
            if getattr(expr, name) is not None:
                value, cites, ids, count = expand(getattr(expr, name), depth + 1)
                changes[name] = value
                evidence.extend(cites)
                rule_ids.extend(ids)
                size += count
        args = []
        for child in expr.args:
            value, cites, ids, count = expand(child, depth + 1)
            args.append(value)
            evidence.extend(cites)
            rule_ids.extend(ids)
            size += count
        if args:
            changes["args"] = tuple(args)
        if size > 4096:
            raise ValueError("factual support expansion exceeds 4096 nodes")
        return expr.model_copy(update=changes), tuple(evidence), tuple(rule_ids), size

    primitive_ids = {"v_" + s for s in allowed}
    for r in theory.rules:
        condition, evidence, ids, _ = expand(r.condition)
        if not refs(condition) <= primitive_ids:
            continue  # A non-equivalence derived fact cannot be assumed.
        cites = tuple(dict.fromkeys((*r.evidence, *evidence)))
        rule_ids = tuple(dict.fromkeys((r.rule_id, *ids)))
        if r.relation in ("sufficient", "equivalent"):
            supports.append(
                {"head": r.head, "condition": condition, "rule_ids": rule_ids, "evidence": cites}
            )
        if r.relation in ("necessary", "equivalent"):
            supports.append(
                {
                    "head": negate(r.head),
                    "condition": negate(condition),
                    "rule_ids": rule_ids,
                    "evidence": cites,
                }
            )
    targets = {
        "v_" + t.symbol_id: t.model_copy(update={"symbol_id": "v_" + t.symbol_id})
        for t in policy.targets
    }
    compiled = CompiledRoutes(theory, {}, tuple(supports), targets)
    # Absence of a proof before observing a scenario is a diagnostic, not a
    # gate. Missing facts remain free; retain the entire source for consistency.
    logic = RouteLogic(public, goal, compiled, Situation(), timeout_ms)
    preflight = {
        "support": logic.completion_support(),
        "next_owner": None,
        "ready_for_scenario": True,
        "problems": [],
        "qualification": "diagnostic support; final consistency/totality remain mandatory",
    }
    result = decide_compiled(
        public,
        goal,
        compiled,
        renamed,
        symbols=_symbols(policy),
        proposal_sha256=fingerprint(policy),
        preflight=preflight,
        timeout_ms=timeout_ms,
    )
    return {
        **result,
        "protocol": "direct-policy-v1",
        "status": (
            "COMMITTED"
            if result["answer"] in ("yes", "no")
            else "CONDITIONAL"
            if result["answer"] == "conditional"
            else "ABSTAIN"
        ),
        "policy_sha256": fingerprint(policy),
        "question_sha256": fingerprint(question),
        "relevant_symbols": relevant,
        "retained_rules": [r.rule_id for r in policy.rules],
        "generated_coherence_rule_ids": [
            r.rule_id for r in theory.rules if r.rule_id not in {s.rule_id for s in policy.rules}
        ],
        "source_symbol_map": {"v_" + s.symbol_id: s.symbol_id for s in policy.symbols},
    }
