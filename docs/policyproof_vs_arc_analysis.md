# PolicyProof vs. ARc Paper — Current 0.12 Comparison

> **Scope:** This document describes the active 0.12 research system only: the scientific kernel and `bench/arc_bench.py`. Earlier SaaS, web-review, tenant, database, authentication, and annotation architecture is retired and intentionally omitted from the current comparison.

## Executive summary

PolicyProof and ARc share the same core research idea: use LLMs for natural-language
formalization, then use a symbolic solver for the logical verification step. PolicyProof
differs in the formal representation and in how the current benchmark harness composes
policy rules.

The active PolicyProof path is:

```text
ConditionalQA evidence
  → discourse / CAR extraction (LLM)
  → deterministic vocabulary normalization
  → deterministic relation/rule composition
  → typed PolicyModule
  → scenario premise + question conclusion
  → Z3 verification
  → Finding / benchmark verdict
```

The canonical entry point is `bench/arc_bench.py`. Replay mode is the canonical
no-network execution path.

## 1. Core correspondence

| ARc concept | Current PolicyProof implementation |
|---|---|
| Policy formalization | `bench/arc_bench.py` Phase 1 plus `policy_builder.discourse` / `relation_rules` |
| Typed policy representation | `app.dsl.ast.PolicyModule` and related declarations/expressions |
| Claim formalization | `bench/arc_bench.py` Phase 2 premise/question compilers |
| SMT verification | `app.verifier.verification.verify_claim` using Z3 |
| Findings | `app.verifier.models.Finding` |
| Human-readable rule rendering | `app.dsl.renderer` and the offline HTML report |
| Reproducible artifacts | `bench/report.py`, `bench/experiment_store.py`, `bench/traces/` |

## 2. Main technical differences

### 2.1 Typed DSL instead of LLM-authored SMT-LIB

ARc describes LLM-generated formal logic at the SMT level. PolicyProof places a typed
PolicyDSL between the LLM and the solver. The LLM proposes schema-constrained objects;
deterministic typechecking and compilation produce the Z3/SMT representation.

This narrows the trust boundary: malformed operators, undeclared identifiers, and
wrong field shapes can be rejected before they reach the solver.

### 2.2 Discourse/CAR composition

The retained PolicyProof preprocess path does more than a single free-form policy call:

1. discourse splitting identifies clause structure and relation cues;
2. the LLM extracts short condition/action/relation labels;
3. vocabulary normalization assigns canonical symbol ids;
4. deterministic composition builds the rules.

`car_monolithic` keeps the single-call shape but still uses deterministic CAR composition.
`monolithic` is the freeform PolicyDSL mode, but its prompt still gives explicit guidance
for normative relations.

### 2.3 Necessity vs. sufficiency is explicit

The current deterministic composer deliberately separates the two:

- `need X before Y` / `Y only if X` → `¬X → ¬Y` (necessity only)
- `if X`, `because X`, `provided that X`, `as long as X` → `X → Y` (sufficiency only)

The system must not turn a necessity statement into a biconditional merely because the
condition is mentioned before the action. This distinction is part of the rule-construction
semantics in `app.policy_builder.relation_rules`.

### 2.4 Conservative benchmark verdicts

The bench treats only solver findings `VALID` and `INVALID` as direct yes/no commitments.
Other findings are abstentions. Held-out ConditionalQA gold answers are not supplied to
any LLM phase; they are used only after verification for external scoring.

### 2.5 Single-translator default

ARc emphasizes redundant translation. PolicyProof retains alignment/ensemble libraries,
but the canonical bench path is single-translator by default. Ensemble use should be
treated as an optional research configuration, not as the default 0.12 claim.

## 3. Current verification evidence

The verifier can expose logical evidence such as unsat-core rule ids, counterexamples,
and supporting assignments depending on the finding. The local bench additionally stores:

- raw LLM request/response traces;
- a semantic-hash-addressed `PolicyModule` JSON dump;
- an append-only `experiments/runs.jsonl` manifest;
- a self-contained `report.html`.

Early `DEFERRED` exits are recorded in the run manifest before process exit. They do not
claim a policy hash or Phase-3 report when no validated policy reached verification.

## 4. What is intentionally not claimed

The repository does not claim ARc-level soundness numbers for live models. The included
fixtures and replay traces are regression infrastructure. A new quantitative soundness
claim requires an explicit held-out evaluation with the relevant model/provider configuration.

The current tree also does not claim the retired product features from historical versions:
there is no active web review path, multi-tenant persistence, OIDC/RBAC deployment, or
annotation-governance workflow in the 0.12 system.

## 5. Useful comparison baseline

For research purposes, the strongest apples-to-apples comparison is therefore:

```text
ARc
  natural language → formal policy/claim → SMT verification

PolicyProof 0.12
  natural language → typed PolicyDSL / CAR rules → Z3 verification
                       ↑
                 deterministic composition
```

The important methodological difference is not the presence of a solver; both systems
use one. It is the amount of formal structure enforced between the LLM and that solver,
and the fact that the current PolicyProof benchmark makes that structure executable,
replayable, and locally inspectable through a single terminal entry point.
