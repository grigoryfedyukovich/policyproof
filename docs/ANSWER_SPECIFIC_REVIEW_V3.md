# Answer-specific review V3: qualified targets, claim-material blockers, and abstention recovery

Status: additive development implementation. V1/V2 proposal, challenge, comparison,
and frozen E1 replay remain unchanged. No V3 model experiment is run by these
modules, and no efficacy or publication claim is created.

## Why V3 exists

The completed answer-specific E1 V2 comparison showed that the challenge path
removed some wrong answers but rejected too many reference-correct commitments.
The successor therefore changes the development contract rather than rescoring
or adapting frozen V2 replies. Its goals are:

1. freeze the literal measurement target and reference polarity before dispatch;
2. decide materiality against the exact answer claimed instead of using a global
   `unknown`/uncertainty veto;
3. remove redundant model-authored scope judgments and reverse links; and
4. give valid first-pass abstentions one bounded recovery opportunity followed by
   independent validation of the exact recovered claim.

## Source-only target and polarity qualification

`bench.answer_specific_reference_v3` prepares
`answer-specific-reference-target-v1`. The request contains only the frozen
public policy/question/scenario, source snapshot identity, citation catalog and
strict target schema. It contains no dataset reference, model answer, arm, score,
or prior decision.

The source-only response freezes the literal YES proposition with:

- answer mode;
- quantifier;
- time;
- scope;
- explicit conditions;
- question/context citations; and
- policy-source justification.

Only after that target is sealed may `bind_reference` attach the original dataset
reference. The original reference is preserved verbatim. A separately versioned
`qualified_literal_reference` may be aligned, reversed, or unresolved. This is
intended to expose negative-question polarity and label/target conflicts without
rewriting historical scores. `build_reference_pack` seals the hidden evaluation
rows before dispatch.

The source-only target adjudicator does not see model answers. A later reference
mapping therefore cannot choose the literal reading to favor an experimental arm.

## V3 proposal claim frame

`bench.answer_specific_review_v3` uses `answer-specific-proposal-v3`. A proposal
now carries an explicit claim frame:

- `answer_mode`: route existence, permission, permission to apply, obligation,
  eligibility, likely outcome, approved outcome, guaranteed approval, guidance,
  fact, or unresolved;
- `quantifier`;
- `time`;
- `scope`; and
- `explicit_conditions`.

This distinction is deliberate. A route or permission to apply is not actual
eligibility; eligibility is not likely success; likely success is not an approved
or guaranteed outcome.

## Atomic review and code-derived judgments

`answer-specific-challenge-v3` removes the V2 response's three aggregate
judgments, their finding/concern reverse links, and reviewer-authored scope unions.
The reviewer authors each `AtomicIssue` once and supplies blocker assessments.
Code validates component/citation identities and derives target alignment,
scenario derivation, and included-commitment-fidelity status from the affected
components.

A target issue must explicitly affect the target component. A defect in a
decisive ground automatically affects the current derivation and included
commitment. A defect in an unused ground can remain visible without vetoing an
independently supported current answer.

## Claim-material blocker semantics

Every blocker carries the complete frozen claim frame. It cannot silently change
mode, quantifier, time, scope, or explicit conditions.

Four effects are available:

- `cannot_change_claim`: visible but nonblocking;
- `unknown`: visible and scope-sensitive, not a global veto;
- `decisive_source_gap`: blocking only when the exact unsupported decisive step
  is identified; and
- `defeating_completion`: blocking only with a concrete completion that preserves
  the fixed claim and every reported observed fact.

An `unknown` about an unrelated or unclaimed consequence therefore does not
automatically defeat the answer. Target uncertainty remains blocking because the
literal proposition itself is unresolved. A scenario-level unknown is retained as
an unresolved diagnostic unless the reviewer supplies a decisive source gap,
concrete defeating completion, or demonstrated defect.

The reducer still never flips polarity. Its only empirical outcomes are the
frozen proposal polarity or abstention.
It also checks the review's exact proposal request and first-response hashes;
a review of another parent cannot authorize the current answer.

## Bounded initial-abstention recovery

`bench.answer_specific_recovery_v3` is available only for a valid first-pass
abstention. It reserves at most two additional calls and no retries:

1. one recovery candidate; and
2. only for a binary candidate, one independent V3 challenge of that exact claim.

If the first pass already resolved the claim frame, a binary recovery must preserve
it and the literal YES proposition exactly. If the first pass left the mode unresolved, any newly introduced
explicit condition must be bound to the literal question rather than assumed from
missing scenario facts. A malformed, still-abstaining, unvalidated, or
independently rejected candidate leaves the final answer at abstain.

The final recovery record always preserves the original first pass and denominator.

## Failure-mix development gate

`bench.answer_specific_development_v3` freezes the next development selection
against a sealed reference pack before dispatch. The cohort must cover the observed
failure classes:

- lost correct commitments;
- initial abstentions;
- retained wrong answers;
- caught wrong answers;
- uncertainty controls; and
- reference/polarity flags.

Candidate and ordinary-recheck arms must have equal logical call caps for every
case. Initial-abstention cases reserve two calls per arm; other development cases
reserve one. The module does not prescribe or dispatch provider jobs.

Scoring reports separately:

- correct answers gained and lost;
- wrong answers retained and removed;
- clean semantic abstentions on uncertainty controls;
- false categorical control answers; and
- operational attrition for each arm.

Original-reference and qualified-literal-reference views are scored separately;
one never silently replaces the other.
Unresolved references remain in an explicit unscored denominator, separate from
genuinely undetermined uncertainty controls. Operational failures must withhold a
categorical answer and cannot be counted as successful predictions.

## Qualification boundary

All V3 modules are offline protocol/reducer machinery. They do not call a model,
change Python, or alter frozen E1 evidence. Before another broad experiment, run
the complete project test/static-check suite in the normal dependency-complete
environment and construct the actual frozen failure-mix/reference manifests from
the retained local evidence. Synthetic controls in the repository validate code
contracts only; they are not empirical performance evidence.

## Prospective atomic wire format V3.1

`bench.answer_specific_challenge_v31` provides a separate challenge protocol.
It never adapts or accepts an old V3 raw reply under a changed contract. Each
concern carries its materiality once, and proposal uncertainty assessments are
keyed by the exact required uncertainty IDs. The request schema enumerates those
keys. Code derives blocker IDs, source links, repeated component sets, claim
copies, reported-fact identities and scope judgments. Component attachment owns
scope; an issue's diagnostic kind is retained without becoming a second scope
gate. Missing assessments, foreign IDs, demonstrated defects and material source
gaps remain checked.

The compiler preserves the authored wire object alongside its derived internal
review. Copying fixed claim/fact identities in code establishes provenance; it
does not prove that a reviewer's natural-language completion is compatible with
the source or scenario. Empirical answers retain no formal publication authority.
