# Answer-specific V3.2: fixed-policy counterexamples

V3.2 is prospective and additive. V1, V2, V3 and V3.1 source files, request
formats and frozen response interpretations are not changed. No existing model
reply is upgraded, adapted or rescored by this protocol.

## Source-policy boundary

`answer_specific_counterexample_v32.freeze_policy(public, spec)` accepts only the
public policy, question and scenario plus a source-only `PolicySpec`. There is no
reference label, model answer, arm or score in its input contract. The policy
snapshot must be fixed before the challenge is dispatched. Its literal target,
case-fact vocabulary, observations, rule directions and incompatibility constraints
must be independently source-qualified before a live evaluation uses it.

**This is not an automatic natural-language policy compiler.** Exact quotations
check provenance, not whether a formal rule is entailed by the prose. Missing
constraints or misclassified policy propositions in an upstream abstraction are
not solved by a certificate checker. An operator must not call a policy rule a
case fact simply to permit it as a completion. The APIs expose this trust boundary
and always leave `semantic_truth_verified` and publication authority unset/false.
A contract seal establishes content identity, not an authenticated adjudication.

Every case-fact slot is tied to exact policy text. Reported values additionally
need exact question/scenario spans. Reviewers cannot create slots or overwrite
observations. Policy rules have signed premises and signed conclusions, each
anchored to exact policy spans. They may derive intermediate atoms or the frozen
literal-YES proposition, never assign case-fact slots. All polarity is explicit:
missing premises never become false by default.

## Counterexample admission

A completion contains only assignments to **all** unknown frozen case-fact slots
and an ordered sequence of existing rule IDs. Its opposite conclusion is computed,
not supplied by the reviewer. Admission checks the exact target meaning, answer
mode, quantifier, time, scope, conditions, every proof premise and all reported
observations. It also closes **all** frozen rules and checks every incompatibility
constraint, so omitting a conflicting rule cannot manufacture a consistent world.
The proof fragment is finite and bounded; cyclic traces cannot introduce premises.

New rule IDs, invented slots, incomplete worlds, changed observations, unsupported
proof steps and inconsistent worlds yield **unproven completions**. They remain
visible in `wire_challenge` and `completion_admission`, but do not become hard
vetoes. This also applies to a failed counterexample attached to `target`: that
failed certificate is not independent evidence of target ambiguity. An original
target uncertainty or a separate target defect still blocks normally.

A single possible opposing world is not a refutation of an existential route,
likelihood statement, guarantee, universal or comparison. This implementation
leaves those modalities unproven instead of applying Boolean case semantics to
them. A genuine decisive source gap can still withhold without any counterexample.

## Prospective review API

```python
from bench import answer_specific_review_v3 as proposal
from bench import answer_specific_counterexample_v32 as policy
from bench import answer_specific_challenge_v32 as review

request = proposal.prepare_proposal(public)
# Independently source-qualified spec, frozen before challenge dispatch.
contract = policy.freeze_policy(public, spec)
parent = proposal.validate_proposal(request, first_proposal_bytes)
challenge = review.prepare_challenge(request, parent, contract)
result = review.validate_challenge(challenge, first_review_bytes)
decision = review.reduce_answer(parent, result, request=challenge)
```

Raw first-response storage and model dispatch remain the experiment operator's
responsibility. The API does not dispatch, retry or load reference labels. Review
reduction reconstructs code-derived judgments and checks exact parent/request
lineage before trusting a validated artifact.

## Controls and experimental interpretation

The synthetic tests pair the report's failure mechanisms: a supposedly mandatory
Scottish representative rule absent from the frozen policy is unproven, whereas
an actual contract-incorporation fact under an existing contractual rule still
admits a counterexample. These fixtures are **not** original live case replays,
source adjudications or measurements of recovered empirical accuracy.

Run `pytest tests/test_answer_specific_challenge_v32.py` in the normal
project environment. Existing native controls still require real Z3. Do not
expand or rescore the closed V3.1 diagnostic as though this implementation had
been used there. Fresh development dispatch requires its own frozen source
contracts, both reference views, budgets and first-response evidence.

## Final cumulative stage: bounded local repair

`answer_specific_repair_v32` adds one candidate and one independent validation
packet for a valid binary proposal withheld because of an identified local defect.
It does not resample initial abstentions or override a genuine counterexample or
a decisive source gap. Those remain separate terminal/withholding paths.

The edit scope is derived in code from the original defect components. At most
two source/inference grounds may be replaced. Extra explicit conditions may be
removed only when the defect identifies the target and the already frozen,
source-qualified literal target has exactly the remaining conditions. One compound
condition may instead be replaced in place by its exact source-qualified
replacement, preserving legitimate conjuncts such as an earnings limit while
removing a defective annual-allowance restriction. The model cannot invent the
replacement or remove both conjuncts. No arbitrary new
conditions, polarity change, observed-fact rewrite, uncertainty deletion, changed
YES proposition, time, scope, quantifier or modality is permitted. A nonlocal
mismatch between the proposal and literal source target is not repairable here.

The model authors only the permitted replacements, removed conditions and updated
rationale. Code reconstructs the corrected proposal and revalidates its original
identities and citation domains. Merely producing a valid candidate cannot release
an answer. The independent V3.2 validation packet contains the corrected proposal,
complete source and same policy contract, **not** the earlier review or repair
instructions. The caller must use an isolated reviewer context. Remaining defects,
including defects in unused included grounds, prevent release of repaired text.

```python
from bench import answer_specific_repair_v32 as repair
from bench import answer_specific_repair_run_v32 as collection

bundle = repair.prepare_repair_bundle(request, parent, challenge, result)
# An evidence directory, outside the source repository. This operation does not
# dispatch models. Freeze source/target qualification and experiment budgets first.
collection.initialize(run_dir, bundle, requested_model=registered_selector)
packet = collection.reserve_call(run_dir, "repair", job_id=registered_repair_job)
# Dispatch exactly packet in the registered isolated author context, then:
collection.capture_first_response(
    run_dir, "repair", job_id=registered_repair_job, raw_bytes=first_repair_bytes
)
# Only a valid corrected candidate can open the independent validation slot.
validation_packet = collection.prepare_validation(run_dir)
if validation_packet is not None:
    packet = collection.reserve_call(
        run_dir, "validation", job_id=registered_validation_job
    )
    # Dispatch exactly packet in a fresh reviewer context, then:
    collection.capture_first_response(
        run_dir, "validation", job_id=registered_validation_job,
        raw_bytes=first_validation_bytes,
    )
final = collection.finalize(run_dir)
```

`capture_first_response(..., raw_bytes=None, failure_reason="timeout")` records a
transport failure without fabricating a semantic abstention. Reserve **before**
dispatch: reservation consumes the slot even when no response arrives. Exclusive
files enforce one attempt per stage, unique job identities, immutable first bytes
and closure after finalization. A valid author abstention opens no validation
slot. Missing or malformed responses withhold operationally. Replaying `finalize`
revalidates the original bytes and must reproduce the identical terminal result.
The low-level packet factories do not themselves dispatch or enforce global
cross-experiment budgets; use one registered run directory per parent repair.

## Final-stage certificate consistency hardening

The final cumulative stage also checks a complete Boolean model for counterexample
admission. Signed forward closure by itself can miss an inconsistent disconnected
cycle, for example `not d -> d` together with `d -> not d` when neither sign of `d`
has been derived. `FactCompletion.derived_values` supplies values only for residual
derived atoms not fixed by full rule closure. These values are never available as
premises in the opposite proof. After that proof succeeds, code verifies every
frozen rule and constraint against the resulting total valuation. Missing,
foreign, reassigned or inconsistent residual values remain unproven. Prefer the
final cumulative ZIP over the earlier Stage-1 milestone for this additional guard.

## Qualification and budgets

Run all affected tests in the normal dependency-complete environment:

```sh
python -m pytest tests/test_answer_specific*.py
ruff check bench/answer_specific_*v32.py tests/test_answer_specific*v32.py
ruff format --check bench/answer_specific_*v32.py tests/test_answer_specific*v32.py
mypy --follow-imports=silent bench/answer_specific_counterexample_v32.py bench/answer_specific_challenge_v32.py bench/answer_specific_repair_v32.py bench/answer_specific_repair_run_v32.py
```

No broad experiment or model dispatch is performed by these modules. The existing
V3 development-manifest cap is intentionally not weakened: a binary case that
uses review plus local repair can spend **three** candidate follow-up calls after
the shared proposal. The two-slot local branch is additional to that first review.
A fresh comparison must preregister the complete candidate/baseline budget and
allocation rule rather than put this branch under the old one-call binary cap,
recycle unused slots, or call the closed unequal-budget diagnostic a fresh paired
comparison. Preserve original and qualified reference views, unresolved/control
denominators, original first passes and operational attrition separately.

All new tests are deterministic synthetic mechanism controls, including the
allowance-style correction, invented-policy rejection, retained genuine
fact-sensitive blocker and disconnected-cycle checks. They establish no empirical
coverage gain, held-out efficacy or source-semantic truth. Qualification outcomes
for the current delivery are recorded separately from the source repository.
