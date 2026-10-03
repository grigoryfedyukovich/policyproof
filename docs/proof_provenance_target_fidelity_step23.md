# Step 23: Deterministic Proof Provenance + Target Fidelity

_Last updated: 2026-10-02_

## Goal

Step 23 decides whether a Step-21 materiality release is safe enough to preview
without conflating compiler provenance with natural-language semantics.

The release condition is:

```text
materiality_gate_released
AND deterministic_provenance_trusted
AND target_fidelity == faithful
```

The branch is dry-run only.

## Why Step 22 was insufficient

Step 22 blocked `dev-132`, but still trusted `dev-28` and rejected several otherwise
correct TP opportunities. The combined LLM audit was solving two different problems:

- reconstructing whether a solver-core rule really came from a CAR atom;
- deciding whether the natural-language question really asks the selected target.

The first problem is compiler provenance and should be deterministic. Only the
second requires semantic review.

## Deterministic provenance

For each load-bearing verifier rule Step 23 checks:

- deterministic rule-id -> CAR atom position;
- full compiler rule name equality;
- CAR relation vs `Rule.source_relation`;
- CAR action modality vs `Rule.source_outcome`;
- compiler `source_condition` and `source_outcome` metadata;
- source provenance references.

Any missing or inconsistent mapping fails closed.

A prior audit bug truncated expected rule names to 80 characters even though the
compiler stores full names. This is fixed in Step 23.

## Target fidelity

The new phase is:

```text
refine_target_fidelity.prompt.txt
refine_target_fidelity.json
```

The reviewer compares:

- actor / decision-maker;
- action predicate;
- object / recipient / beneficiary / counterparty;
- temporal, amount, eligibility and procedural qualifiers;
- restriction and exception scope;
- modality / speech act.

Generated modal siblings are not rejected automatically, but the *base action* must
be the same source-governed action. The review receives structural `scope_cues` for
clauses introduced by punctuation and words such as `only`, `unless`, `except`,
`because`, `if`, `when`, `before`, `after`, `subject to`, and `provided that`.
These cues are diagnostic rather than automatic rejection rules.

Non-uncertain reviews require exact evidence from both the question and policy text.

## Outputs

The runner reports:

```text
Proof provenance:
  core_rules=N
  mapped=N
  trusted_rules=N
  failures=N
  trusted=true|false

Target fidelity review:
  verdict=faithful|mismatch|uncertain
  scope_cues=N
  downgraded=N

Materiality + Step-23 trust dry-run:
  provenance_trusted=true|false
  target=faithful|mismatch|uncertain
  release_allowed=true|false
  preview_verdict=yes|no|abstain
```

It writes `target_fidelity_preview.json`. No persistent gate release occurs.

## Experimental controls

The next run should preserve these controls:

```text
block:
  dev-132
  dev-28

retain if source-faithful:
  dev-6
  dev-204
  dev-244
  dev-245
```

Only after a dry run shows no unsafe FP/FN exposure should a persistent query-local
release mechanism be considered.

## Superseded by Step 24 consolidation

The Step-23 release design is retained here for experiment history, but it is no
longer the current runtime acceptance rule. An independent audit found that its
provenance check was mostly self-consistency rather than source faithfulness, that
core semantic faithfulness had dropped out of the release rule, and that the named
controls had become development examples. Current behavior is documented in
`step24_consolidation_and_heldout_protocol.md`; no persistent Step-23 release was
implemented.
