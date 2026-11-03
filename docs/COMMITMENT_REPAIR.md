# Source-cited commitment repair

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

## Repair contract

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
