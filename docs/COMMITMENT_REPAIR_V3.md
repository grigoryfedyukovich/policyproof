# Quote-authored repair and prospective cohort admission

`commitment-repair-034-v3` is a separate successor. V1/v2 code, source profiles,
first replies, rejection records and scores stay unchanged. No model dispatch,
installation or interpreter/permission change is performed by this component.

## Authoring contract

The responder writes **only the schema-root semantic JSON object** to
`response.json`. There is no model-authored envelope, request hash, parent hash,
provider/model/settings, or `prior_disposition`. Extra fields fail validation.
The operator freezes provenance and request binding in `registration.json` and
adds them to the result. Requested model is recorded separately from actual
model/provider/settings, which remain explicitly unavailable when unexposed.

Every citation is `{ "source": "question", "quote": "exact source substring" }`.
Sources are `policy_text`, `question`, or `scenario`. Code finds the unique exact
substring and records Unicode character offsets. Missing quotes and repeated
quotes, including overlapping matches, fail; select more exact context for a
repeated quote. No whitespace, punctuation or Unicode normalization occurs.
Rules must cite policy; question evidence must cite the question; primitive
observations must cite question/scenario. Quotes prove location, not semantics.
Generated coordinates are preserved as path-specific quote receipts.

The operator computes transition categories using the frozen v2 taxonomy:
`withdrawn`, `unresolved`, `corrected`, `new`, or `retained`. A changed query
meaning is `corrected` even if its old answer was open; supported added facts
can make an unchanged target `new`. The author does not reproduce this taxonomy.
The receipt shows before/after answers, changed target, and material reading
uncertainty. This is deterministic classification, not trying tags until one
passes validation.

Semantic decisions remain explicit: action, defect and cited explanation,
grounded observations, target alternatives, factual reading branches, rationale
kinds and withdrawals. Every lost or meaning-changed prior assertion still needs
a cited withdrawal. The complete premise ledger, primitive-fact restrictions,
global consistency and logical retention checks are inherited unchanged.

An explicit `unresolved: true` withholds an otherwise decisive formula as
`NEEDS_SOURCE_REVIEW`. False cannot override material uncertainty already
encoded in target/factual alternatives. Rejected updates preserve the parent
artifact and diagnostics while reporting abstention. A retained parent verdict
is not silently counted as a freshly validated answer.

The parent and attempted formula execute for diagnosis before citation/schema
checks. Evidence stripped solely for that diagnostic execution can never activate
a candidate. Only fully resolved, checked evidence reaches the v2 validator.

## Prepare and collect

Use the existing environment with `-B`; do not install or repair Python.

```bash
python -B bench/policyproof_profiles.py materialize commitment-repair-034-v3 \
  --runtime /absolute/new/v3-runtime
python -B /absolute/new/v3-runtime/bench/commitment_repair_v3.py prepare \
  --public /absolute/public.json --parent /absolute/parent.json \
  --cohort /absolute/frozen-cohort --out /absolute/new/repair-job \
  --requested-model REQUESTED_IDENTIFIER
# The responder saves its first semantic object directly, then:
python -B /absolute/new/v3-runtime/bench/commitment_repair_v3.py collect \
  --out /absolute/new/repair-job
```

Use `--parent-target` to bind an existing structured target. A standalone local
development check must explicitly use `--development` instead of a cohort; this
bypass is recorded in its registration and does not establish benchmark admission.

Preparation checks all schema references before issuing a request. Collection
captures the first raw bytes, rejects duplicate JSON keys and trailing material,
and seals request/registration/response/result hashes. Completed collection is
idempotent without executing again. Changed artifacts or source/environment
identity fail; an interrupted collection stops for inspection. Source/environment
output paths and artifact symlinks are refused. No old transport exceptions apply.

## Source-only review and nonempty cohort gate

Each new case has exactly two separately identified, independently contextualized
review jobs. Their requests contain public policy/question/scenario only: no
parent, model verdict, dataset annotation or another review. Independence is an
operator attestation; it cannot be proved from the response content. The model
does not author reviewer identity or certify its own exposure history.

```bash
python -B /absolute/new/v3-runtime/bench/commitment_repair_v3.py prepare-review \
  --public /absolute/public.json --reviewer-id REVIEWER_A --independent \
  --requested-model REQUESTED_IDENTIFIER --out /absolute/new/review-a
# Prepare a second fresh reviewer, preserve each first response and collect both.
python -B /absolute/new/v3-runtime/bench/commitment_repair_v3.py freeze-cohort \
  --jobs /absolute/review-job-paths.json --minimum-cases 3 \
  --out /absolute/new/frozen-cohort
```

`review-job-paths.json` is a JSON array of absolute completed review-job paths.
The reference is an unconditional yes/no only when the supplied source/facts
decide the literal question, with exact question and policy quotes. Conditional,
ambiguous, unanswerable or non-Boolean judgments report abstention.

Admission requires two valid reviews, resolved targets, unconditional binary
answers, and agreement on answer and decision mode. Preserve full actor/scope/
meaning explanations for semantic review; prose equivalence and English truth
are not mechanically certified by matching categories. Reviewers using the same
model can share errors. This is a provisionally source-adjudicated reference,
not a claim of human certification or independence from model pretraining.
Dataset labels are not used to select the answer or rewritten to force agreement.

Freeze all agreements, exclusions and source bindings before generation. An
empty cohort, insufficient eligible count, repeated reviewer identity, incomplete
review, changed source input or changed completion seal stops admission. There
is no empty-cohort success artifact. Generation rechecks the admitted labels
against the sealed reviews; editing and resealing the cohort alone cannot
override their evidence.

```bash
python -B /absolute/new/v3-runtime/bench/commitment_repair_v3.py prepare-generation \
  --cohort /absolute/new/frozen-cohort --case CASE_ID \
  --requested-model REQUESTED_IDENTIFIER --out /absolute/new/initial-job
```

Only an admitted public case and cohort digest reach the generation request;
references and reviews remain evaluator-only. Initial collection exports the
encoded `formula.json` and diagnostic, without treating it as a validated source
commitment. No parent or repair experiment should start until the real cohort
passes admission. Synthetic preflight fixtures do not satisfy that requirement.

Keep live jobs, reports and generated evidence local and untracked. This change
does not retrospectively repair the 40 observed citation-offset errors, rescore
the old pilot, or establish a coverage/precision gain. Any new live comparison
needs a separate frozen registration and adequate independent reference review.
