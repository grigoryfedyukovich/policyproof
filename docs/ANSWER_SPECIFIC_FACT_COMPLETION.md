# Bounded clarification and evidence intake

`bench.answer_specific_fact_completion` implements one provider-free continuation
of a native-valid original-lane model abstention. It preserves the original answer,
raw bytes and denominator. A later YES or NO belongs to a **new case snapshot**;
it never corrects the original score. This is research workflow machinery, not an
automatic evidence retriever or a publication service.

## Contracts

The library accepts a verified V3.5.0-compatible proposal bundle and original A.
It uses the existing native qualification and V3.5.3 review implementations without
changing their gates. It does not import a provider SDK or read evaluator references.

1. `prepare_plan(bundle, proposal, specification)` binds one `ReviewedQuery` to
   original public/request/bundle/proposal hashes, source snapshot, exact target,
   scope, time, actual source-condition IDs, uncertainty indices, and policy/context
   citations. The specification records the question, evidence needed, separate
   true/false statements, relevance, supported correspondence and reviewer identity,
   record ID and timezone-aware timestamp. Source-meaning and target-meaning disputes
   defer to interpretation review. Unsupported correspondence remains unresolved.
   An answer-invariant question cannot start generation.
2. `record_evidence(plan, specification, document=optional_bytes)` validates
   `FactEvidence`: value `true`, `false` or `unknown`; origin `user_report` or
   `source_document`; status `supported`, `unsupported`, `conflicting` or
   `unverifiable`; record/reporter/reviewer IDs; observation and recording times;
   review reason. A document additionally requires an ID, SHA-256 of exact UTF-8
   bytes, and exact quote spans. Offsets count decoded Unicode characters, with
   an exclusive end. User reports cannot inherit document provenance. `false`
   means an explicitly reported negative fact; it is distinct from `unknown`.
3. `record_context_review(...)` requires a separate `ContextReview` bound to the
   plan, evidence and original public hash, with original question/scenario
   citations. Its status is `compatible`, `contradictory` or `unresolved`.
   An onsite-only licence contradicting “all licence conditions for this exact
   home use are complied with” requires context review; the old sentence is
   never overwritten or silently reinterpreted.
4. `prepare_draft(...)` appends a compatible, supported reported true/false fact
   to the scenario, preserving its original prefix and the full policy/question.
   It assigns a new opaque case ID, public hash and parent hash. Unsupported,
   unknown, conflicting or unverifiable evidence produces no new public input.
   Contradictory or unresolved context produces `context_review_required`.
5. `evaluate_continuation(draft, captures)` deterministically reconstructs the
   next request or terminal outcome. Each stage requires a newly request-bound
   first response: **target → interpretation → temporal anchor → source frame →
   generation → V3.5.3 review**. No later stage can run after failure. Generation
   A stops after five stages. A binary continuation requires native-valid retain;
   native-valid reject yields A. Invalid/missing responses remain operational
   failures with no continuation answer. The original A stays in every outcome.

The target stage wraps a freshly prepared native target request, adding the original
meaning fields as exact constants. Fresh citations must ground the unchanged
meaning against the new snapshot. Evaluation reconstructs the pristine native
request, validates the raw response, and checks unchanged meaning. The capture
binds the wrapper request; native bindings bind the reconstructed native request.
Temporal anchor, claim layer and target time must also remain unchanged.
Old qualification objects are never transplanted into the changed input.

Pydantic models forbid extra fields. Query indices, strings, evidence values and
capture attempts reject incompatible types. Export schemas with
`ReviewedQuery.model_json_schema()`, `FactEvidence.model_json_schema()`,
`ContextReview.model_json_schema()` and `FirstResponse.model_json_schema()`.

## Review and provenance limits

The query correspondence, relevance, evidence interpretation and context
compatibility are **reviewed attestations**, not inferred semantic proofs. In
particular, the workflow does not detect a natural-language contradiction by
itself. The operator must obtain and review the relevant evidence before marking
it supported or compatible. A licence-related availability condition may be
substantive; an uptime condition may matter to actual delivery while being
irrelevant to permission. There is no keyword-based classification rule.

Document hashing and quote checks locate bytes; they do not authenticate a
publisher, validate a licence's legal meaning or independently establish a fact.
All evidence retains its declared origin. The addendum explicitly labels reported
provenance and unverified source authenticity. Native acceptance is not semantic
truth verification. Every outcome has `publication_authority: none`.

## CLI workflow

Run from the repository with its existing dependency-complete environment:

```sh
PYTHONPATH=backend .venv/bin/python -B -m bench.answer_specific_fact_completion \
  start --session evidence/my-continuation \
  --bundle original-bundle.json --proposal original-abstention.json \
  --spec reviewed-query.json
```

`start` creates a new directory exclusively. The query file contains the fields of
`ReviewedQuery`; use the original proposal's uncertainty positions and the original
request's actual source fact/citation IDs. Then use the same module with:

```text
status   --session SESSION
evidence --session SESSION --spec fact-evidence.json [--document licence.txt]
context  --session SESSION --spec context-review.json
draft    --session SESSION
next     --session SESSION
```

The evidence specification's `plan_sha256` comes from `plan.json.record_sha256`.
The context specification also binds `evidence.json.record_sha256` and the plan's
`original_public_sha256`. A fact and context review are recorded once, even when
unresolved. No automatic evidence re-query occurs. `status` identifies incomplete
intake as well as terminal outcomes.

`next` freezes `request-STAGE.json`; it never sends it. A separately registered
operator must freeze the continuation budget before dispatching any request and
obtain one first response only. Record that response without editing or adapting it:

```text
capture --session SESSION --stage target --reply first-response.bin \
        --capture-id unique-job-id --at 2026-11-13T12:00:00-05:00
```

Use `--missing` instead of `--reply` for a missing first response. Call `next` again
only when the preceding capture native-validates. At most six stage attempts are
possible in one session. Duplicate stage/capture identities, out-of-order captures,
foreign request hashes, changed artifacts, duplicate JSON keys and nonfinite JSON
numbers fail. Raw response bytes, including invalid replies, are preserved in
`capture-STAGE.json` as hexadecimal with their SHA-256. No retry, cross-lane fallback,
transport adapter or loop is available. Existing artifact paths are never overwritten.

```text
export --session SESSION --output new-outcome.json
```

The outcome contains original and continuation identities/statuses, parent draft
hash, each attempted stage and validation reason, and separate counts:
`original_cases`, `continuation_attempts`, `prepared_new_cases`,
`recorded_stage_attempts`, `received_model_responses`, `binary_continuations`.
Missing replies consume a stage attempt without increasing received responses;
malformed replies increase both. All original and continuation failures remain
in the denominator. Retain the **whole session directory** for replay: the exported
outcome alone is a summary, not a standalone evidence archive.

Files are exclusive-create and verified by replay when read; this prevents
accidental overwrite through this CLI. Hashes are integrity bindings, not
signatures or an adversarial tamper-proof store. Capture freshness is explicitly
operator-declared: this provider-free module cannot prove external execution or
prevent an operator from creating another session. One clarification and six-stage
limits are per registered session; family budgets and authorization remain the
operator's responsibility. Register a separate operation for source-policy or
target changes.

## Offline validation and next experiment

`tests/test_answer_specific_fact_completion.py` uses authored responses for both
home-authorized YES and onsite-only NO, unknown/conflicting intake, context review,
fresh qualification, target/capture binding, all failed/missing stage boundaries,
native review rejection and append-only CLI replay. These controls establish code
behavior, not model performance or improved precision/coverage.

Before a live check, freeze the small cohort, evidence provenance, budget, protocol
and first request. Freeze later requests before their dispatch. Report original
abstentions, evidence obtained/unresolved/conflicting, qualification failures,
retained continuations, unsafe releases and operational failures separately.
Closed experiments and original scores must remain unchanged. Keep generated
session files and validation reports locally under ignored `evidence/`.
