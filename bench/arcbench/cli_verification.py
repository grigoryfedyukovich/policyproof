"""Primary theory verification and confirmatory support checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import (
    answer_gates,
    cli_context,
    console,
    deontic_axioms,
    formalize,
    sat_diagnostics,
    workfiles,
)


def verify_theory(ctx: cli_context.RunContext) -> None:
    """Run the primary solver check and collect actionable SAT diagnostics."""
    # ── PHASE 3 — Verify  Rules ∧ Scenario ⊨ Answer(Question) ────────────────
    console.header("PHASE 3 — Verify  Rules ∧ Scenario ⊨ Answer(Question)")
    print()

    ctx.smt_dump_session = None
    if ctx.args.smt_dump_dir:
        ctx.smt_dump_session = ctx.SmtDumpSession(
            directory=Path(ctx.args.smt_dump_dir),
            stem=ctx.args.item,
        )

    # Verification-only module: the policy plus deontic exclusion axioms
    # (may/must/must_not of the same action). `module` itself stays untouched
    # for sink inference, the semantic audit and the report -- see the block
    # comment above build_deontic_axiom_rules.
    ctx.verify_module, deontic_axiom_ids = deontic_axioms.with_deontic_axioms(
        ctx.module, rule_cls=ctx.Rule, expr_cls=ctx.Expr,
    )
    if deontic_axiom_ids:
        console.field("Deontic axioms", f"{len(deontic_axiom_ids)} added for verification "
              "(ban excludes permission/obligation of the same action)")

    from app.policy_builder.b0plus import apply_exception_default_to_claim, assumption_tag
    exception_default = getattr(ctx.args, "exception_default", "classical")
    ctx.claim, assumed_absent = apply_exception_default_to_claim(
        ctx.claim, ctx.verify_module, mode=exception_default,
    )
    ctx.assumption_line = assumption_tag(exception_default, assumed_absent)
    console.field("Assumptions", ctx.assumption_line)

    ctx.result = ctx.verify_claim(
        claim=ctx.claim,
        module=ctx.verify_module,
        timeout_ms=ctx.args.solver_timeout_ms,
        smt_dump_session=ctx.smt_dump_session,
    )

    if ctx.result.finding == ctx.Finding.IMPOSSIBLE_PREMISES:
        axiom_hits = [
            rid for rid in (getattr(ctx.result.evidence, "sufficient_rule_ids", ()) or ())
            if str(rid).startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)
        ]
        if axiom_hits:
            console.warn(
                "The scenario triggers both a ban and a permission/obligation for "
                f"the same action (via {', '.join(axiom_hits)}). The policy as "
                "formalized contradicts itself on this scenario (typically a "
                "general ban plus an exception encoded as a separate rule with no "
                "priority). Abstaining rather than picking a side."
            )

    console.field("  Claim",   ctx.claim.claim_id)
    console.field("Finding",  ctx.result.finding.value)
    solver_statuses = dict(getattr(ctx.result.evidence, "solver_statuses", {}) or {})
    if solver_statuses:
        console.field(
            "Solver checks",
            "; ".join(f"{key}={value}" for key, value in solver_statuses.items()),
        )
        if ctx.result.finding == ctx.Finding.VALID:
            console.field("Proof query", "Rules ∧ Scenario ∧ ¬Conclusion = UNSAT")
        elif ctx.result.finding == ctx.Finding.INVALID:
            console.field("Proof query", "Rules ∧ Scenario ∧ Conclusion = UNSAT")
        elif ctx.result.finding == ctx.Finding.SATISFIABLE_BUT_NOT_ENTAILED:
            console.field("Proof query", "both Conclusion and ¬Conclusion are SAT")
        elif ctx.result.finding == ctx.Finding.IMPOSSIBLE_PREMISES:
            console.field("Proof query", "Rules ∧ Scenario = UNSAT")

    ctx.actionable_sat_suspect_ids: tuple[str, ...] = ()
    ctx.actionable_sat_suspect_reasons: dict[str, str] = {}
    ctx.sat_scenario_near_miss_diagnostics: list[dict[str, str]] = []
    suppressed_sat_suspects: dict[str, str] = {}
    if ctx.result.evidence:
        ev = ctx.result.evidence
        sat_raw_atoms: Any = None
        if ctx.consume_bundle is not None:
            try:
                sat_fc_payload = workfiles._read_json_maybe_fenced(Path(ctx.consume_bundle) / "formalize_car.json")
                if isinstance(sat_fc_payload, dict):
                    sat_raw_atoms = sat_fc_payload.get("atoms")
            except Exception:
                # Refinement routing is diagnostic-only. Failure to recover raw CAR
                # provenance must never change the verifier result.
                sat_raw_atoms = None
        (
            ctx.actionable_sat_suspect_ids,
            ctx.actionable_sat_suspect_reasons,
            ctx.sat_scenario_near_miss_diagnostics,
            suppressed_sat_suspects,
        ) = sat_diagnostics._sat_suspect_refinement_route(
            ctx.module,
            ctx.premise_expr,
            ctx.scenario_text,
            tuple(
                rid for rid in (getattr(ev, "suspect_rule_ids", ()) or ())
                if not str(rid).startswith(deontic_axioms._DEONTIC_AXIOM_PREFIX)
            ),
            name_map=ctx.name_map,
            raw_atoms=sat_raw_atoms,
        )
        if suppressed_sat_suspects:
            console.field(
                "SAT non-CAR suspects suppressed/rerouted",
                str(len(suppressed_sat_suspects)),
            )
        if ctx.sat_scenario_near_miss_diagnostics:
            console.field(
                "SAT scenario-mapping near misses",
                str(len(ctx.sat_scenario_near_miss_diagnostics)),
            )
        if ev.sufficient_rule_ids:
            console.field("Rules", ", ".join(ev.sufficient_rule_ids))
        if ev.supports_conclusion:
            console.field("Satisfying", "")
            for k, v in ev.supports_conclusion.items():
                print(f"    {k} = {v}")
        if ev.refutes_conclusion:
            console.field("Counter-ex", "")
            for k, v in ev.refutes_conclusion.items():
                print(f"    {k} = {v}")
        if ctx.actionable_sat_suspect_ids:
            print()
            console.warn("CAR rules with independent structural risk on the SAT frontier:")
            rules_by_id = {rule.rule_id: rule for rule in ctx.verify_module.rules}
            for rule_id in ctx.actionable_sat_suspect_ids:
                rule = rules_by_id.get(rule_id)
                if rule is None:
                    print(f"    {rule_id}")
                    continue
                antecedent = rule.assertion.antecedent if rule.assertion.op.value == "implies" else None
                antecedent_text = ctx.render_expr(antecedent, name_map=ctx.name_map) if antecedent is not None else "<no explicit premise>"
                print(f"    {rule_id}: {rule.name}")
                print(f"      premise = {antecedent_text}  [FALSE in SAT model]")


def check_support(ctx: cli_context.RunContext) -> None:
    """Run confirmatory support checks and the existing heuristic branch."""
    # ── soundness-fix-plan.md Issue 1b: confirmatory re-verify ────────────────
    # Only fires when there's actually something to downgrade (a PASS or a
    # FAIL) and a reason to distrust it (an unwarranted sink survived Phase
    # 2a's repair pass). Checks whether the fact was actually load-bearing
    # rather than downgrading on presence alone -- a scenario can state
    # other, real facts alongside an ungrounded one, and those should still
    # earn whichever result they honestly support. Covers both directions:
    # a bare positive sink ref can force a false VALID (premise directly
    # contains the conclusion), and a bare negative sink ref can just as
    # easily force a false INVALID (premise directly contains the negated
    # conclusion). Same mechanism, opposite polarity,
    # equally an active wrong answer rather than a missed one -- so this
    # checks "did the finding change at all when the unwarranted fact(s)
    # are removed", not "is it still VALID specifically".
    ctx.sink_load_bearing = False
    if ctx.result.finding in (ctx.Finding.VALID, ctx.Finding.INVALID) and ctx.unwarranted_sink_symbols:
        stripped_premise = ctx.Expr.model_validate(
            answer_gates._strip_symbols_from_expr(ctx.premise_expr.model_dump(), ctx.unwarranted_sink_symbols)
        )
        confirmatory_claim = ctx.claim.model_copy(update={"premise": stripped_premise})
        confirmatory_result = ctx.verify_claim(
            claim=confirmatory_claim,
            module=ctx.verify_module,
            timeout_ms=ctx.args.solver_timeout_ms,
            smt_dump_session=ctx.smt_dump_session,
        )
        if confirmatory_result.finding != ctx.result.finding:
            ctx.sink_load_bearing = True
            console.warn(
                f"{ctx.result.finding.value} depends on the unwarranted sink "
                f"fact(s) flagged during Phase 2a ({', '.join(ctx.unwarranted_sink_symbols)}): "
                "a confirmatory re-verify with those fact(s) removed found "
                f"{confirmatory_result.finding.value} instead. Downgrading "
                f"to abstain rather than accepting this {ctx.result.finding.value}."
            )
        else:
            console.ok(
                "Unwarranted sink fact(s) flagged during Phase 2a "
                f"({', '.join(ctx.unwarranted_sink_symbols)}) were not actually "
                f"load-bearing for this {ctx.result.finding.value} -- a "
                f"confirmatory re-verify without them still found "
                f"{ctx.result.finding.value}."
            )

    # ── Heuristic (Option 3) second pass ────────────────────────────────────
    # Only attempted when the PRIMARY (sound) pass was inconclusive, and only
    # ever used to potentially add a "yes" -- never to change a VALID or
    # INVALID primary finding, and never silently merged into a plain PASS.
    # See build_heuristic_sufficiency_rules for what's being added and why.
    heuristic_result = None
    heuristic_rule_ids: list[str] = []
    if ctx.args.allow_heuristic and ctx.result.finding == ctx.Finding.SATISFIABLE_BUT_NOT_ENTAILED:  # P1 quarantined
        heuristic_rules = formalize.build_heuristic_sufficiency_rules(ctx.module)
        if heuristic_rules:
            heuristic_module = ctx.module.model_copy(
                update={"rules": [*ctx.module.rules, *heuristic_rules]},
            )
            candidate_result = ctx.verify_claim(
                claim=ctx.claim,
                module=heuristic_module,
                timeout_ms=ctx.args.solver_timeout_ms,
                smt_dump_session=ctx.smt_dump_session,
            )
            if candidate_result.finding == ctx.Finding.VALID:
                heuristic_result = candidate_result
                heuristic_rule_ids = [r.rule_id for r in heuristic_rules]
                print()
                console.warn(
                    "Primary (sound) verification was inconclusive. Retrying "
                    f"with {len(heuristic_rules)} heuristic sufficiency rule(s) "
                    "that treat a stated 'must:' criteria list as complete -- "
                    "NOT a sound proof. Reported as a separate verdict tier, "
                    "never merged into a plain PASS."
                )
                console.field("Heuristic Finding", heuristic_result.finding.value)
                console.field("Heuristic rules", ", ".join(heuristic_rule_ids))
