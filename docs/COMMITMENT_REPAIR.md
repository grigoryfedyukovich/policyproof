# Source-cited commitment repair

The [quote-authored v3 successor](COMMITMENT_REPAIR_V3.md) moves provenance,
citation coordinates and transition classification into the operator and adds
prospective nonempty-cohort admission. The v1/v2 contracts below remain frozen.

`bench/commitment_repair.py` implements a **new**, offline repair protocol. It
addresses unacknowledged premise loss, silent target changes and unresolved
competing readings. It does not change historical methods, frozen responses,
scores or the paused round-3 campaign. No model or evaluator is called by it.

Use the separately registered `commitment-repair-034-v1` profile. It composes
the preserved formula representation with the new repair controller; it is not
a reproduction of a historical release or the complete proposed .39/.34 merge.
The ten existing profile definitions and effective inventories stay unchanged.

## First focused pilot — 3 November 2026

Seven fresh isolated reviews produced two accepted retentions, one target-review
disposition and four rejected proposals; **zero corrective changes passed
validation**. All seven reported answers match their initial parents, including
the rejected-parent fallbacks. This is not a benchmark improvement.

The pilot exposed an authoring gap: question-citation requirements for reading
alternatives and exact delta ownership were not fully described in the filling
request/schema. New-fact declarations, changed existing symbol descriptions and
transitive rule-meaning explanations collided with the strict computed delta
set. Those rejections do not establish that the interpretations are wrong;
removing the bookkeeping errors would not establish that they are right.

Keep v1 and its first results intact. Before more model work, register a
successor with operator-computed change receipts, a complete author-facing
contract, separate factual/target reading branches and independent target
adjudication. Parent artifacts must survive rejection; fallback answers must
not be counted as newly validated commitments. Detailed case results remain in
local `evidence/commitment-repair-2026-11-03/FOCUSED_REVIEWS.md`.

## Successor v2

`bench/commitment_repair_v2.py` and profile `commitment-repair-034-v2` implement
the successor. V1 code, profile, first replies and results remain unchanged.
V2 changes the response contract; old replies are not silently reinterpreted.

- The operator computes exact structural receipts. Authors supply cited
  `rationales` covering changed kinds (`symbol`, `rule`, `query`); additional
  relevant kinds remain in a provenance journal. They do not guess component IDs.
- Every lost or meaning-changed prior fact still requires an explicit
  `withdrawals` entry containing the prior assertion, reason and exact citations.
  The operator hashes it. Missing, duplicate and unrelated withdrawals fail.
  Supported additions belong in the complete observation ledger.
- Target alternatives vary queries under the same premises and must cite the
  actual question. `factual_readings` vary premises under the same rules/query;
  each has its own complete observation ledger, source evidence and withdrawals
  relative to the main candidate. Material unresolved factual readings yield
  `NEEDS_FACT_REVIEW`; target uncertainty remains separately visible.
- Rejection yields `REJECTED_PARENT_PRESERVED` and abstention. The preserved
  parent's answer remains diagnostic, never a newly validated commitment.
  `applied` validates an encoded candidate; `newly_validated` additionally
  requires a decisive answer. Neither certifies English-source correctness.

All v1 rule, observation, whole-premise equivalence, fact-retention, global SAT,
exact-citation and first-response transport checks remain in force. The actual
request explains the constraints, including question citations for alternatives.

### Source-only adjudication before repair

`prepare-target` emits **only public input**, a source-only prompt and an
adjudication schema. An independent reviewer binds meaning, mode, actor and
scope, cites the question, records alternatives, and declares that parent and
reference were unseen. That declaration cannot be mechanically proven. Someone
already exposed to the old answers must not certify independence.

```bash
python -B bench/policyproof_profiles.py materialize commitment-repair-034-v2 \
  --runtime /absolute/new/v2-runtime
python -B /absolute/new/v2-runtime/bench/commitment_repair_v2.py prepare-target \
  --public /absolute/public.json --out /absolute/new/target-job
# Save the first five-field response envelope, then seal it:
python -B /absolute/new/v2-runtime/bench/commitment_repair_v2.py collect \
  --out /absolute/new/target-job
python -B /absolute/new/v2-runtime/bench/commitment_repair_v2.py prepare \
  --public /absolute/public.json --parent /absolute/parent.json \
  --adjudication-job /absolute/new/target-job --out /absolute/new/repair-job
```

Only a completed, sealed adjudication for the exact public input can be bound.
The repair request freezes its record and seal hash. The repair must copy the
selected target fields; an independently ambiguous target cannot become exact
by assertion. This records target meaning, not a replacement reference label.
Official annotations remain unchanged. `--adjudication-job` is optional for
development and comparisons that withhold adjudications from both arms.

### Frozen evaluation design

Treat the seven known cases as development regressions only. Do not count
adapted old replies as fresh responses or a benchmark gain. Before a new-policy
comparison, freeze the source profile inventories, public/parent bytes, model
identifier/settings, order, token cap and all requests before dispatch.

Use policy-disjoint new material: reject policies already in the original
campaign or development pilot, including near duplicates identified by manual
review. Freeze source-only target adjudications and independent answer labels
before exposing parent answers. Keep disagreements as disputed rather than
forcing an existing reference. Score only the prespecified adjudicated cohort;
publish exclusions and disputed counts alongside it.

The primary comparison is frozen v1 versus v2, each with the same initial
parent, public information, one model response, token cap, model/settings and
2000 ms per solver check. Keep independent adjudications evaluator-only for
both arms; supplying them only to v2 would change the information budget.
Count all model calls, tokens, probes and elapsed time: equal response budgets
do not imply equal solver work. A separately bound-adjudication arm must report
its extra review cost and information explicitly. No retries or score-selected
parent/child merges. Freeze all first replies before any scoring.

Report correct answers retained, correct answers lost, errors corrected, new
errors, abstentions, transport/proposal failures, coverage and selective
accuracy on the same denominator. Count rejected-parent fallback separately;
v2's abstention policy must not masquerade as a correction. Advance only if
correct commitments increase without increasing wrong commitments on the
prespecified cohort; report uncertainty and cost even when that gate passes.
New-policy input and independent adjudication are still required before this
comparison can establish a gain. The paused original round 3 is not this test.

## Repair contract

The sections below describe frozen **v1**. V2 differences are listed above.

The public input has exactly `id`, `policy_text`, `question` and `scenario`.
The parent is an explicit `FormulaReply`, not a verdict or an evaluator-selected
collection of cases. The request supplies its canonical hash, prior fact IDs,
global SAT diagnostics and the complete `RepairReply` JSON schema.

| Action | Meaning |
| --- | --- |
| `retain` | Keep source/query meaning and all prior premises; add only cited connected primitive observations. |
| `correct` | Propose a complete replacement with a named semantic defect, exact public evidence and an explicit delta for every affected component. |
| `withdraw` | Explicitly withdraw a commitment with a cited defect; preserve its parent artifact and diagnostic. |

Every reply also declares the prior commitment `retained`, `corrected`,
`withdrawn`, `unresolved` or `new`. The controller checks that disposition
against the actual formal transition. An erroneous old query can be corrected;
an old answer is not made immutable merely because it was once decisive.

### Facts and deltas

Every observation names primitive fact symbols and has source-aware citations
to **question or scenario**. Policy instructions cannot serve as observations.
Decision/derived outputs are rejected even when omitted from `outputs`.
New observations must connect to the source/query component. Existing supported
off-component facts can remain; lack of connectivity does not delete them.

The conjunction of the cited observations must be logically equivalent to the
complete proposed premise **without using policy rules to manufacture facts**.
The controller separately checks whether those observations still imply each
prior premise. Equivalent encodings are accepted; `unknown` is not proof of
equivalence or retention. Contradictory old/new observations are never blindly
unioned to preserve an answer.

Every real removal/change needs exactly one cited delta:

| Component | `component_id` |
| --- | --- |
| Lost/changed old premise | Its supplied canonical SHA-256 in `prior_facts` |
| Added, changed or removed rule | Rule ID |
| Changed query/target contract | `query` |
| Changed/removed symbol identity | Symbol ID |

Symbol descriptions, sorts and roles are part of identity. Rephrasing an
existing symbol is conservatively a declared change, not presumed equivalent
English. Rule changes must cite policy input; target changes must cite the
question. All proposed rules need their own exact policy citations.

### Meaning and execution

The target states meaning, actor, scope and mode: permission, obligation,
eligibility, an available route, guidance or fact. `alignment` distinguishes
exact, narrower, broader and ambiguous readings. Each alternative reading has
its own query, public citations and unresolved flag.

Alternatives are executed independently under the same theory/premises. They
are not presumed mutually exclusive. Unresolved alternatives that change the
decision or leave it open require target review. Narrower/broader/ambiguous
alignment also withholds a new commitment. A compatible pair of decisive
readings need not trigger a manufactured XOR conflict.

The parent and proposed formula execute **before** metadata/citation checks.
Non-executable attempts remain visible. Global inconsistency cannot be hidden
by a query-component answer. Solver uncertainty cannot activate a corrected
child. Rejected updates preserve the parent; target/solver review and explicit
withdrawal keep it as an artifact while reporting abstention. All answers remain
provisional formula results, not English-source certificates.

These checks make a proposed interpretation accountable; they cannot determine
whether its author selected the correct English reading or genuinely cited a
supporting proposition. Structured mode and exact quotations do not replace
independent semantic adjudication. Precision/coverage gains require measurement.

## Prepare, fill and collect one immutable job

Keep one Python environment for preparation and collection. Existing
environments are used as installed; no interpreter or permission repair is part
of this workflow.

```bash
python -B bench/policyproof_profiles.py materialize commitment-repair-034-v1 \
  --runtime /absolute/new/repair-runtime
python -B bench/policyproof_profiles.py run commitment-repair-034-v1 \
  --runtime /absolute/new/repair-runtime --command repair -- \
  prepare --public /absolute/public.json --parent /absolute/parent-formula.json \
  --out /absolute/new/job --timeout-ms 2000
```

For a subsequent repair of this protocol's own accepted result, pass its saved
`target` separately using `--parent-target /absolute/parent-target.json`.
This binds mode/actor/scope changes even when the formula's query tree is
unchanged. A legacy parent has no such prior structured target; its first binding
must be reviewed explicitly rather than treated as authenticated history.

Preparation freezes public/parent inputs, prompt, schema, first-attempt budget,
timeout and source inventory plus Python/Pydantic/Z3 version identities. This is
a new 2000 ms default budget; it changes no historical 500 ms probe. Versions
are recorded, not an assertion of identical installed dependency binary bytes.

Give the responder only the complete `request.json`. It returns an object with
exactly `request_sha256`, `provider`, `model`, `settings`, `response`; the response
is `RepairReply`. Preserve the first serialized submission at `job/response.json`,
including mistakes. No solver/schema feedback retry or evaluator input is allowed.

```bash
python -B bench/policyproof_profiles.py run commitment-repair-034-v1 \
  --runtime /absolute/new/repair-runtime --command repair -- \
  collect --out /absolute/new/job
```

Collection captures exact raw bytes before validation, then seals the result
and bindings. Invalid JSON/envelopes are recorded as transport failures; no
special outer fields or literal backslash-newline correction is inherited from
the older campaign. A completed collection is idempotent and does not rerun
SAT. Changed replies/results/source versions fail. Interrupted collection stops
for inspection rather than silently recomputing a preferred result.

Source/environment directories and artifact symlinks are refused as output
targets. No `chmod`, environment installation or executable rewrite occurs.
Reports and raw jobs belong in ignored local storage, outside the source runtime.

This is a one-case, one-proposal repair component, ready for review and bounded
development trials. It does not automatically reopen a whole-cohort campaign,
dispatch models, change old annotations, or establish an accuracy improvement.
After selecting a successor, use equal-budget registered comparisons and new
policies for generalization claims.
