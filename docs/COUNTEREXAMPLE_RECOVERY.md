# Source-counterexample-guided recovery

This development workflow tests whether a concrete opposing policy route helps
repair an answer or remove an irrelevant uncertainty. It reuses native v3.9
assessment and certificate replay. It does not establish English-source truth
from reviewer agreement or from a mathematical certificate.

The challenger receives the public policy, question, scenario, frozen target,
current proposed answer and declared uncertainties. It identifies a cited route
that could contradict the answer, or explains why an uncertainty might not affect
the fixed question. The repair author then supplies a minimal edit and handles
every finding explicitly. Neither stage receives evaluator labels.

For example, a policy may distinguish a new application from continuation of an
existing award. A restriction stated for a new application must not become a
universal restriction when the question leaves claim status unspecified. An
explicit new-application case can still support a negative answer. Approximate
measurements do not receive invented numeric bounds.

## Authoring

The recovery interface accepts typed `edit`, certified `retain`, or `suspend`.
Full-program `patch` remains available through the historical native interface;
it is excluded from this workflow. Code materializes edits and computes the
required receipts. Invalid or surplus acknowledgements are not silently removed.

An edit that changes semantic meaning uses `intent: correct` with a cited,
non-`none` defect. A structural completion preserving the meaning can use
`intent: retain`, `defect_kind: none`; for example, declare an unknown Boolean
already named by the uncertainty ledger without asserting its value. Adding a
declaration does not establish a fact or grant an uncertified parent authority.
The retain-edit schema permits only `null` for `uncertainties` and
`uncertainty_reason`, preserving the existing ledger. Revising uncertainty uses
an explicit correction with the matching defect and owned evidence.

A `source_scope` correction may use `scope_guards`: each entry names an existing
rule, a Boolean circumstance expression, a reason and exact policy evidence.
The collector replaces the rule with `condition -> original_assertion`, retaining
the original assertion and citations and adding the guard's citations. It never
observes the guard as a fact. A new guard symbol needs a declaration; its value
stays unknown unless separately supported. Duplicate guards, simultaneous rule
replacement/removal, constant guards and guards on the target output are rejected.
Both the guard and its negation must be satisfiable over the declared domains,
without scenario observations or policy rules. A guard may be false in the
current case; a tautology or contradiction cannot serve as a scope condition.
Complete native validation still applies. A guard does not establish that the
English source authorizes that scope; that remains a cited interpretation.

For a care rule, a temporary continuation exception should change the rule's
applicability, not merely remove the current below-threshold observation. A
guarded rule must still refute an explicit new claim below the threshold and
admit a source-supported continuation world without contradiction. This does not
by itself establish overall eligibility or invent the missing claim status.

Every challenge finding needs an explicit resolution. A relevant unresolved
opposing route prevents automatic parent retention. An author may rebut a
fallible challenge with cited source support, or correct the candidate and
submit it for native assessment. A challenge alone never licenses an answer.
Reported resolutions are fallible semantic claims; their structure and citation
ownership can be checked, but their English meaning is not mechanically proven.

## Replay

Authoring views bind the public packet, target, candidate, initial content,
observation identities and assessment. Solver witnesses are concrete satisfying
assignments, not canonical descriptions of a formula. A fresh solver run may
choose a different valid pair without changing the repair problem.

The native replay check validates the stored witness pair against the unchanged
formula and opposite query polarities, and derives its witness-difference hint
from that pair. It continues checking deterministic agenda fields, uncertainty,
source identity and fact bindings. Forged assignments, changed premises and
changed targets remain invalid.

## Evaluation

Keep source challenges, edits, native results and evaluator references in distinct
artifacts. Freeze one first response per stage; preserve failed responses and
withhold on malformed or mismatched context. Count native validation failures
separately from clean uncertainty abstentions. Direct reasoning and challenge
approval do not count as certified releases.

Use existing scope controls to check new claims, continuing awards, applicable
exceptions and missing claim status. Verify that irrelevant doubts can be
removed without guessed observations, while relevant unknowns remain explicit.
An offline authored control or replay is an engineering check, not a measured
improvement in model accuracy.

Historical jobs remain tied to their original source identity. Replaying them
after a source change requires their pinned runtime; new code does not silently
upgrade or rescore an older experiment.

## Running the workflow

Start with an error-free initial job collected under the current native source
identity. A valid OPEN job may enter without a certificate; a foreign or invalid
initial must be reconstructed separately.

```sh
.venv/bin/python -B bench/counterexample_recovery.py prepare \
  --public /path/to/public.json --target /path/to/target.json \
  --initial-job /path/to/current-initial --out /tmp/source-recovery \
  --requested-model gpt-6-sol
```

Give `challenge/request.json` to one isolated responder and save its first schema
object as `challenge/response.json`. Then prepare the second stage:

```sh
.venv/bin/python -B bench/counterexample_recovery.py prepare-repair \
  --out /tmp/source-recovery
```

Give `repair/request.json` to one isolated responder and save its first schema
object as `repair/response.json`. Collect with:

```sh
.venv/bin/python -B bench/counterexample_recovery.py collect \
  --out /tmp/source-recovery
```

The repair reply contains a native proposal and explicit challenge resolutions.
The outer response stays intact. The collector derives and hashes a separate
inner native response before using the existing native collector. The commands
do not dispatch models, retry rejected replies or access evaluation labels.

`result.json` reports whether a clean native binary release was obtained.
Command failures count as execution failures in an evaluation; they must not be
dropped from the cohort or described as successful uncertainty handling.
