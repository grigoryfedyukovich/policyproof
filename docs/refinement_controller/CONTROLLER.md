# Bounded refinement controller

The typed planner is `app.refinement.planner`; the pure persistent-state protocol
is `app.refinement.controller`; `bench/refinement_runtime.py` is the filesystem
adapter used by the canonical benchmark CLI. `app.verifier.refinement` remains a
separate free-text answer revision API.

## Algorithm in the running CLI

1. Bind the session to the original policy, scenario and question, and the
   normalized base CAR/scenario/question representation. Gold and corpus IDs
   are absent from the controller contract.
2. Verify using existing logic and gates. The extracted planner selects the
   existing owner/precedence using translation issues and solver localization.
3. Before a pack is written, reserve an owner request. Re-emitting that exact
   pending request is idempotent. New requests consume immutable budgets.
4. Apply a proposed repair in a temporary copy first. Recheck application-input
   fingerprints before touching live files. Validate CAR schema,
   source quotation for changed supported records/inherited scope, typed Phase-2
   expressions/group bindings and policy/premise consistency. Check the issued
   prompt hash and current request binding. No desired conclusion is checked as
   an acceptance criterion.
5. Refuse a previously visited normalized generation. Otherwise persist an
   exact candidate journal before the existing executor touches the live base.
   Finish only if the observed new base matches that candidate. Invalidate
   requests selected against the old generation.
6. Stop semantic no-ops with `no_progress`. Stop budget exhaustion, repeated
   completed work, invalid candidates, real information gaps, unsupported targets,
   inconsistent premises and unresolved source review with distinct reasons.
   The ordinary verifier result still prints when emission is stopped.

Source binding and exact quotes are provenance checks. They do not prove that
English interpretation or extraction completeness is correct. Phase-2 proposals
remain source-bound translator judgments under the existing gates. This change
adds no automatic release certificate or new semantic review phase.

## Budgets and attempts

Defaults: six newly issued review requests total, at most two for each of CAR,
scenario and question. This counts targeted review requests, including core and
materiality diagnostics assigned to their owner. It does not claim to measure
unobservable external model calls. Re-reading/re-emitting a pending pack spends
nothing. Mandatory scenario/question rebuilds after a CAR repair belong to that
CAR attempt rather than consuming independent targeted repair attempts.

For a new session, optional CLI flags are `--refinement-max-attempts N` and
`--refinement-max-per-owner N`. Zero disables new work while preserving ordinary
verification. Omit flags on later invocations to reuse stored values. Explicit
budget changes are refused. These defaults are engineering bounds, not measured
optima for accuracy.

Already-issued work can finish after an exhaustion stop. Unchanged reviewed CAR
can subsequently be archived without reopening the session. Pure core/materiality
reviews remain diagnostic and non-promotable; they can remain pending as source
review work. Completing a source annotation is not a base-generation change.
The controller does not autonomously call a model or repeatedly refill a pack.

## State and recovery

The mutable bundle owns `.refinement_controller.json`. Request IDs, normalized
representation fingerprints, statuses and the write-ahead candidate survive
process restarts. Fingerprints detect repeated normalized representations, not
all logically equivalent formulas. The finite budget still bounds distinct
representations that evade this normalization.

State writes use a temporary file plus atomic replacement and fsync of file
contents. A directory lock prevents concurrent controller edits. On a process
crash, verify the old process has exited before removing a leftover lock. The
next entry reconciles a fully installed journaled candidate; an unchanged base
can retry validation. A partially written or untracked generation fails closed
and requires restoration of an archived complete generation. This does not claim
power-loss atomicity for the executor's multiple base-file writes.

Restoring old base files does not silently reset controller budgets/history.
For another experiment, emit a fresh baseline or copy only the original declared
base inputs into a new work directory. Ordinary frozen replay excludes controller
state and does not refine. Existing pre-controller filled reviews must be
regenerated through the current request protocol; unissued applications are
refused rather than silently adopted.

The bulk next-pack helper records stopped sessions in `terminal_states.json` and
avoids reapplying their completed/no-op work. It is still a mutating orchestrator,
not a read-only inventory command.

## Compatibility

Solver, compiler, modal semantics, source guards, prompts and release gates are
unchanged. Stage 1 preserves pack-selection precedence; stages 2/3 deliberately
limit future repair issuance/application. Existing internal helper signatures
remain available for regression tests; supported CLI applications go through the
controller. The generic state-machine API can be used without the benchmark.

See `STAGE_1.md`, `STAGE_2.md` and `STAGE_3.md` in the final cumulative package.

The prior live/offline secondary-audit distinction remains. This controller binds
its declared base-generation and review inputs; it does not certify freshness or
natural-language truth of an independently supplied secondary model audit.
