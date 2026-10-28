"""Prove source-derived conditional answers without inserting scenario facts."""
from __future__ import annotations

from itertools import product

import z3

from app.compiler.z3_compiler import compile_expr, compile_policy
from app.dsl.ast import Claim, Expr, ExprOp
from app.translation.decision import (
    PublicInput,
    Situation,
    build_claim,
    decide,
    fingerprint,
    refs,
)
from app.translation.route_compiler import all_of, any_of, compile_routes, negate
from app.translation.route_models import RouteGoal, RouteTheory
from app.verifier.verification import verify_claim


class RouteLogic:
    def __init__(self, public, goal, routes, situation, timeout_ms):
        self.routes = routes
        self.module, self.claim = build_claim(public, goal, routes.theory, situation,
                                              allow_numeric_bounds=True)
        self.compiled = compile_policy(self.module)
        self.context = self.compiled.context
        symbols = (*goal.symbols, *routes.theory.symbols)
        kinds = {s.symbol_id: s.kind for s in symbols}
        factual_constraints = [constraint for rule, constraint in zip(
            routes.theory.rules, self.compiled.rule_constraints, strict=True)
            if all(kinds[s] == "fact" for s in refs(rule.condition) | refs(rule.head))]
        substitutions = tuple((activation, z3.BoolVal(True))
                              for activation in self.compiled.activations.values())
        # Source-defined factual relations may legitimately constrain facts.
        # Normative requirements/grants must never do that reduction's work.
        self.base = z3.substitute(z3.And(*self.compiled.base_constraints, *factual_constraints),
                                  *substitutions)
        # Activations select rules; they are not free factual inputs. Remove
        # them before quantifier projection, particularly its negated totality
        # check, where a free false activation would fabricate a counterexample.
        self.theory = z3.substitute(z3.And(*self.compiled.all_constraints), *substitutions)
        self.observed = compile_expr(self.claim.premise, self.context)
        self.query = compile_expr(goal.query, self.context)
        self.outputs = {s.symbol_id for s in symbols if s.kind != "fact"} | set(routes.targets)
        self.norms = [self.context.symbols[s.symbol_id] for s in symbols if s.kind != "fact"]
        self.completion_outputs = [self.context.symbols[s] for s in sorted(self.outputs)]
        self.timeout_ms = timeout_ms

    def check(self, *conditions):
        solver = z3.Solver()
        solver.set(timeout=self.timeout_ms)
        solver.add(*conditions)
        result = solver.check()
        return str(result)

    def exists(self, expr):
        return z3.Exists(self.norms, expr) if self.norms else expr

    def completion_support(self, observed=False):
        theory = z3.And(self.theory, self.observed) if observed else self.theory
        existence = z3.Exists(self.completion_outputs, theory) if self.completion_outputs else theory
        result = {}
        for name, target in (("yes", self.query), ("no", z3.Not(self.query))):
            implication = z3.Implies(theory, target)
            forced = z3.ForAll(self.completion_outputs, implication) if self.completion_outputs else implication
            result[name] = self.check(existence, forced)
        return result

    def total_region(self, condition):
        # A branch must not hide factual counterexamples by making the policy
        # inconsistent there. Find a fact completion allowed by observations
        # for which NO output assignment satisfies the translated policy.
        return self.check(self.base, condition, self.exists(self.observed),
                          z3.Not(self.exists(z3.And(self.theory, self.observed))))

    def known(self, expr):
        term = compile_expr(expr, self.context)
        if self.check(self.base, self.observed, z3.Not(term)) == "unsat":
            return True
        if self.check(self.base, self.observed, term) == "unsat":
            return False
        return None

    def residual(self, expr):
        known = self.known(expr)
        if known is not None:
            return Expr.boolean(known)
        if expr.op == ExprOp.IMPLIES:
            return self.residual(any_of((negate(expr.antecedent), expr.consequent)))
        if expr.op == ExprOp.NOT:
            child = self.residual(expr.arg)
            return Expr.boolean(not child.bool_value) if child.op == ExprOp.BOOL else negate(child)
        if expr.op not in (ExprOp.AND, ExprOp.OR):
            return expr
        conjunction = expr.op == ExprOp.AND
        children = []
        for arg in expr.args:
            child = self.residual(arg)
            if child.op == ExprOp.BOOL:
                if child.bool_value != conjunction:
                    return child
                continue
            children.extend(child.args if child.op == expr.op else (child,))
        children = list({fingerprint(c): c for c in children}.values())
        # Drop redundant conjuncts using observations and factual declarations,
        # never using normative rules to turn an unknown prerequisite true.
        if conjunction:
            for child in tuple(children):
                others = all_of(x for x in children if x is not child)
                if self.check(self.base, self.observed, compile_expr(others, self.context),
                              z3.Not(compile_expr(child, self.context))) == "unsat":
                    children.remove(child)
        if len(children) == 1:
            return children[0]
        return all_of(children) if conjunction else any_of(children)


def support_preflight(public: PublicInput, goal: RouteGoal, proposal: RouteTheory,
                      *, timeout_ms=2000) -> dict:
    if timeout_ms <= 0:
        raise ValueError("positive solver timeout required")
    routes = compile_routes(public, goal, proposal)
    logic = RouteLogic(public, goal, routes, Situation(), timeout_ms)
    support = logic.completion_support()
    problems = []
    obligations = []
    if "unknown" in support.values():
        problems.append({"kind": "solver_unknown", "owner": None})
    query_heads = refs(goal.query) & {r.target.symbol_id for r in proposal.routes}
    descriptive_input = all(s.kind == "fact" for s in goal.symbols) and not query_heads
    if support == {"yes": "unsat", "no": "unsat"} and not descriptive_input:
        problems.append({"kind": "no_query_proof_route", "owner": "policy",
                         "reason": "No consistent factual completion can prove either query polarity. Review the decision binding and source routes before scenario grounding."})
    for route in proposal.routes:
        if route.force != "sufficient":
            continue
        condition = compile_expr(routes.guards[route.route_id], logic.context)
        consistent = logic.check(logic.theory, condition)
        totality = logic.total_region(condition)
        obligations.append({"route_id": route.route_id, "consistent": consistent,
                            "inconsistent_factual_completion": totality})
        if consistent == "unknown" or totality == "unknown":
            problems.append({"kind": "solver_unknown", "owner": None, "route_id": route.route_id})
        elif consistent != "sat" or totality != "unsat":
            problems.append({"kind": "inconsistent_source_route", "owner": "policy",
                             "route_id": route.route_id,
                             "reason": "The source route has no consistent completion or excludes some factual completions in its guard. Review guards and source scope before observing scenarios."})
    # A discretionary route contributes no grant. Its existence is not a proof.
    return {"support": support, "problems": problems,
            "route_obligations": obligations,
            "next_owner": "policy" if any(p["owner"] == "policy" for p in problems) else None,
            "ready_for_scenario": not problems,
            "sufficient_routes": sum(r.force == "sufficient" for r in proposal.routes),
            "discretionary_routes": sum(r.force == "discretionary" for r in proposal.routes)}


def _candidates(query, supports, limit):
    truncated = False

    def merge(items):
        return {"condition": all_of(x["condition"] for x in items),
                "rule_ids": tuple(dict.fromkeys(r for x in items for r in x["rule_ids"])),
                "evidence": tuple(dict.fromkeys(c for x in items for c in x["evidence"]))}

    def visit(expr, positive):
        nonlocal truncated
        if expr.op == ExprOp.NOT:
            return visit(expr.arg, not positive)
        if expr.op == ExprOp.IMPLIES:
            return visit(any_of((negate(expr.antecedent), expr.consequent)), positive)
        if expr.op in (ExprOp.EQ, ExprOp.NE):
            equivalent = any_of((all_of((expr.left, expr.right)),
                                 all_of((negate(expr.left), negate(expr.right)))))
            return visit(equivalent, positive if expr.op == ExprOp.EQ else not positive)
        if expr.op == ExprOp.BOOL:
            return [{"condition": Expr.boolean(True), "rule_ids": (), "evidence": ()}] if expr.bool_value == positive else []
        if expr.op == ExprOp.REF:
            signed_query = expr if positive else negate(expr)
            matches = [s for s in supports if s["head"] == signed_query]
            truncated |= len(matches) > limit
            return matches[:limit]
        if expr.op not in (ExprOp.AND, ExprOp.OR):
            return []
        children = [visit(c, positive) for c in expr.args]
        joint = (expr.op == ExprOp.AND) == positive
        results = []
        sequence = (merge(xs) for xs in product(*children)) if joint else (
            item for child in children for item in child)
        for item in sequence:
            if len(results) == limit:
                truncated = True
                break
            results.append(item)
        return results

    result = {name: visit(query, positive) for name, positive in (("yes", True), ("no", False))}
    return result, truncated


def decide_routes(public: PublicInput, goal: RouteGoal, proposal: RouteTheory,
                  situation: Situation, *, timeout_ms=2000, max_candidates=128) -> dict:
    if timeout_ms <= 0 or not 1 <= max_candidates <= 1024:
        raise ValueError("positive timeout and 1..1024 candidates required")
    routes = compile_routes(public, goal, proposal)
    return decide_compiled(
        public, goal, routes, situation,
        symbols=(*goal.symbols, *proposal.symbols),
        proposal_sha256=fingerprint(proposal),
        preflight=lambda: support_preflight(public, goal, proposal, timeout_ms=timeout_ms),
        timeout_ms=timeout_ms, max_candidates=max_candidates,
    )


def decide_compiled(public, goal, routes, situation, *, symbols, proposal_sha256,
                    preflight, timeout_ms=2000, max_candidates=128):
    """Shared answer logic for checked source compilers, without a model call.

    ``routes`` contains the complete retained theory and explicit source
    supports. Callers own structural validation; this function owns the same
    consistency, totality and branch proof checks for every frontend.
    """
    if timeout_ms <= 0 or not 1 <= max_candidates <= 1024:
        raise ValueError("positive timeout and 1..1024 candidates required")
    result = decide(public, goal, routes.theory, situation, timeout_ms=timeout_ms,
                    allow_numeric_bounds=True)
    logic = RouteLogic(public, goal, routes, situation, timeout_ms)
    preflight = preflight() if callable(preflight) else preflight
    branches = []
    rejected = []
    candidates, truncated = _candidates(goal.query, routes.supports, max_candidates)
    observed_status = logic.check(logic.base, logic.observed)
    healthy = observed_status == "sat"
    finding = result["verification"]["finding"]
    if healthy and not result["blockers"] and finding in {"VALID", "INVALID", "SATISFIABLE_BUT_NOT_ENTAILED"}:
        for answer, items in candidates.items():
            for item in items:
                condition = logic.residual(item["condition"])
                if condition == Expr.boolean(False):
                    continue
                if refs(condition) & logic.outputs:
                    raise ValueError("conditional answer cannot assume a decision conclusion")
                term = compile_expr(condition, logic.context)
                target = logic.query if answer == "yes" else z3.Not(logic.query)
                consistent = logic.check(logic.theory, logic.observed, term)
                proof = logic.check(logic.theory, logic.observed, term, z3.Not(target))
                totality = logic.total_region(term)
                if (consistent, proof, totality) != ("sat", "unsat", "unsat"):
                    rejected.append({"answer": answer, "condition": condition.model_dump(mode="json"),
                                     "consistency": consistent, "counterexample": proof,
                                     "inconsistent_completion": totality})
                    continue
                checked = verify_claim(logic.module, Claim(
                    claim_id="conditional-" + answer,
                    premise=all_of((logic.claim.premise, condition)),
                    conclusion=goal.query if answer == "yes" else negate(goal.query),
                    source_text=public.question), timeout_ms=timeout_ms)
                if checked.finding != "VALID":
                    rejected.append({"answer": answer, "condition": condition.model_dump(mode="json"),
                                     "kernel_finding": checked.finding})
                    continue
                branch = {"answer": answer, "condition": condition.model_dump(mode="json"),
                          "required_facts": sorted(refs(condition)),
                          "condition_symbols": [s.model_dump(mode="json") for s in symbols
                                                if s.symbol_id in refs(condition)],
                          "source_rule_ids": list(item["rule_ids"]),
                          "source_evidence": [c.model_dump(mode="json") for c in item["evidence"]],
                          "proof": {"consistent": True, "entails_branch": True,
                                    "all_factual_completions_consistent": True},
                          "verification": checked.model_dump(mode="json")}
                if not any(b["answer"] == answer and b["condition"] == branch["condition"] for b in branches):
                    branches.append(branch)
    total_observed_region = logic.total_region(z3.BoolVal(True)) if healthy else "unknown"
    if result["answer"] in ("yes", "no") and total_observed_region == "unsat" and not any(
            b["answer"] == result["answer"] and Expr.model_validate(b["condition"]) == Expr.boolean(True)
            for b in branches):
        unconditional_check = verify_claim(logic.module, Claim(
            claim_id="conditional-" + result["answer"], premise=logic.claim.premise,
            conclusion=goal.query if result["answer"] == "yes" else negate(goal.query),
            source_text=public.question), timeout_ms=timeout_ms)
        if unconditional_check.finding == "VALID":
            branches.append({"answer": result["answer"], "condition": Expr.boolean(True).model_dump(mode="json"),
                             "required_facts": [], "condition_symbols": [],
                             "source_rule_ids": [r["rule_id"] for r in result["proof_source"]],
                             "source_evidence": [c for r in result["proof_source"] for c in r["evidence"]],
                             "proof": {"consistent": True, "entails_branch": True,
                                       "all_factual_completions_consistent": True},
                             "verification": unconditional_check.model_dump(mode="json")})
        else:
            rejected.append({"answer": result["answer"], "kernel_finding": unconditional_check.finding})
    # Eliminate a narrower condition only when a proved branch of the SAME
    # polarity covers it. Opposite conditional branches are both preserved.
    for branch in tuple(branches):
        if branch not in branches:
            continue
        condition = compile_expr(Expr.model_validate(branch["condition"]), logic.context)
        for other in branches:
            if other is branch or other["answer"] != branch["answer"]:
                continue
            broader = compile_expr(Expr.model_validate(other["condition"]), logic.context)
            if logic.check(logic.base, logic.observed, condition, z3.Not(broader)) == "unsat":
                branches.remove(branch)
                break
    if result["answer"] in ("yes", "no") and total_observed_region != "unsat":
        result["answer"] = "abstain"
        result["blockers"].append("Policy rules exclude an unobserved factual completion; review governing guards.")
    if result["answer"] == "abstain" and goal.contract.answer_mode == "conditional" and branches and not result["blockers"]:
        unconditional = [b for b in branches if Expr.model_validate(b["condition"]) == Expr.boolean(True)]
        result["answer"] = unconditional[0]["answer"] if unconditional else "conditional"
    cover = any_of(Expr.model_validate(b["condition"]) for b in branches)
    covered = bool(branches) and healthy and logic.check(
        logic.base, logic.observed, z3.Not(compile_expr(cover, logic.context))) == "unsat"
    issues = result["issue_dispositions"]
    active_gaps = [g for g in result["gap_dispositions"] if g["blocking"]]
    if observed_status == "unsat":
        plan = {"owner": "scenario", "action": "review_contradictory_observations"}
    elif finding == "IMPOSSIBLE_PREMISES":
        plan = {"owner": "policy", "action": "review_inconsistent_routes"}
    elif observed_status == "unknown" or finding not in {"VALID", "INVALID", "SATISFIABLE_BUT_NOT_ENTAILED"}:
        plan = {"owner": None, "action": "stop_solver_unknown_or_unsupported"}
    elif any(d["owner"] == "goal" and d["blocking"] for d in issues) or goal.issues:
        plan = {"owner": "goal", "action": "review_decision_contract"}
    elif active_gaps or any(d["owner"] == "policy" and d["blocking"] for d in issues):
        plan = {"owner": "policy", "action": "review_source_semantics"}
    elif preflight["next_owner"]:
        plan = {"owner": "policy", "action": "repair_query_support"}
    elif rejected or result["blockers"] and not any(d["owner"] == "scenario" for d in issues):
        plan = {"owner": "policy", "action": "review_conflicting_or_incomplete_guards"}
    elif any(d["owner"] == "scenario" and d["blocking"] for d in issues) or situation.issues:
        plan = {"owner": "scenario", "action": "review_stated_observation"}
    elif result["answer"] in ("yes", "no", "conditional"):
        plan = {"owner": None, "action": "complete"}
    elif "unknown" in preflight["support"].values():
        plan = {"owner": None, "action": "stop_solver_unknown"}
    else:
        inputs = {s.symbol_id for s in symbols if s.kind == "fact"}
        needed = sorted({s for items in candidates.values() for item in items
                         for s in refs(logic.residual(item["condition"]))} & inputs)
        if not needed:
            needed = sorted(refs(goal.query) & inputs)
        plan = {"owner": None, "action": "stop_missing_information", "missing_symbols": needed,
                "reason": "Missing observations require new information, not another scenario rewrite."}
    return {**result, "protocol": "source-routes-v1", "contract": goal.contract.model_dump(mode="json"),
            "route_theory_sha256": proposal_sha256, "proof_support": preflight,
            "conditional_branches": branches if goal.contract.answer_mode == "conditional" else [],
            "conditional_coverage_complete": covered if goal.contract.answer_mode == "conditional" else False,
            "conditional_search_truncated": truncated, "rejected_conditions": rejected,
            "repair_plan": plan}
